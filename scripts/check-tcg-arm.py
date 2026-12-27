"""Exercise A32 instruction remapping and time TLB flushes without firmware."""
import argparse
import os
from pathlib import Path
import resource
import statistics
import subprocess
import tempfile

# The identity-mapped test alternates two section mappings for one function.
# Every other flush leaves its mapping intact. Also invalidate by address
# once per eight iterations. The functions return different integers, so
# executing stale translated code fails the test. The second loop changes
# only the second page of a Thumb-2 instruction crossing a section boundary.
SOURCE = """
    .syntax unified
    .arm
    .global _start
_start:
    ldr r4, =0x10004000
    ldr r5, =0x10000c02
    str r5, [r4, #0x400]
    ldr r6, =0x10100000
    ldr r7, =0x10200000
    ldr r8, =0x20000000
    adr r0, functions
    ldm r0, {r1-r3}
    str r1, [r6]
    str r2, [r7]
    str r3, [r6, #4]
    str r3, [r7, #4]
    adr r0, thumb_code
    ldr r6, =0x101ffffe
    ldrh r1, [r0]
    strh r1, [r6]
    ldr r6, =0x10300000
    ldr r7, =0x10400000
    ldrh r1, [r0, #2]
    ldrh r2, [r0, #6]
    ldrh r3, [r0, #8]
    strh r1, [r6]
    strh r2, [r7]
    strh r3, [r6, #2]
    strh r3, [r7, #2]
    mov r0, #3
    mcr p15, 0, r0, c3, c0, 0
    mcr p15, 0, r4, c2, c0, 0
    dsb
    mrc p15, 0, r0, c1, c0, 0
    orr r0, r0, #1
    mcr p15, 0, r0, c1, c0, 0
    isb
    ldr r9, =40000
again:
    tst r9, #2
    moveq r10, #1
    movne r10, #2
    add r0, r5, r10, lsl #20
    str r0, [r4, #0x800]
    dsb
    and r1, r9, #7
    cmp r1, #7
    mcreq p15, 0, r8, c8, c7, 1
    mcrne p15, 0, r0, c8, c7, 0
    dsb
    isb
    blx r8
    cmp r0, r10
    bne failed
    subs r9, r9, #1
    bne again
    add r0, r5, #0x100000
    str r0, [r4, #0x800]
    ldr r8, =0x200fffff
    mov r9, #64
cross:
    tst r9, #1
    moveq r10, #3
    movne r10, #4
    add r0, r5, r10, lsl #20
    str r0, [r4, #0x804]
    dsb
    mcr p15, 0, r0, c8, c7, 0
    dsb
    isb
    blx r8
    cmp r0, r10
    bne failed
    subs r9, r9, #1
    bne cross
    ldr r1, =0x20026
    b exit
failed:
    ldr r1, =0x20023
exit:
    mov r0, #0x18
    svc 0x123456
functions:
    mov r0, #1
    mov r0, #2
    bx lr
    .thumb
thumb_code:
    movw r0, #3
    movw r0, #4
    bx lr
"""


def child_cpu():
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        elf = Path(folder) / 'remap.elf'
        subprocess.run(['arm-linux-gnueabi-gcc', '-mcpu=cortex-a9', '-nostdlib', '-static',
                        '-Wl,--build-id=none,-Ttext=0x10010000', '-x', 'assembler', '-', '-o', elf],
                       input=SOURCE, text=True, check=True)
        cmd = [args.qemu, '-M', 'sabrelite', '-smp', '1', '-m', '1G', '-display', 'none',
               '-serial', 'none', '-monitor', 'none', '-nic', 'none', '-semihosting',
               '-icount', 'shift=3,align=off,sleep=off', '-device', f'loader,file={elf},cpu-num=0']
        # Interleave modes. Report timings without a host-dependent pass threshold.
        times = {'0': [], '1': []}
        for mode in '011001':
            start = child_cpu()
            result = subprocess.run(cmd, env=dict(os.environ, CMU_TCG_LAZY=mode),
                                    stderr=subprocess.PIPE, text=True, timeout=15)
            if result.returncode:
                raise SystemExit(f'CMU_TCG_LAZY={mode} failed ({result.returncode})\n{result.stderr}')
            times[mode].append(child_cpu() - start)
        for mode, values in times.items():
            print(f'CMU_TCG_LAZY={mode}: PASS, median CPU {statistics.median(values):.3f} s')


if __name__ == '__main__':
    main()
