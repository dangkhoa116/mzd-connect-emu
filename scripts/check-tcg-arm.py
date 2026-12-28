"""Check ARM jump cache lookups, remapping and icount I/O without firmware."""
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


# At the same address, ARM executes a MOV followed by ADD and BX LR.
# Thumb sees BX LR (0x4770) immediately. A cache hit keyed only by PC
# would change the count. Next call two ARM functions at different offsets
# sharing one sabrelite jump-cache slot. Then time indirect ARM/Thumb jumps
# between distinct addresses with warm cache entries.
LOOKUP_SOURCE = """
    .syntax unified
    .arm
    .global _start
_start:
    adr r8, dual
    add r5, r8, #1
    mov r0, #0
    mov r6, #512
switch:
    blx r8
    blx r5
    subs r6, r6, #1
    bne switch
    cmp r0, #512
    bne failed

    ldr r4, =first
    ldr r5, =second
    mov r0, #0
    mov r6, #512
collision:
    blx r4
    blx r5
    subs r6, r6, #1
    bne collision
    cmp r0, #1536
    bne failed

    adr r4, thumb_loop
    add r4, r4, #1
    adr r5, arm_loop
    mov r0, #0
    ldr r6, =5000000
    mov r7, r6
    bx r4
    .thumb
    .balign 4
thumb_loop:
    adds r0, #1
    bx r5
    .arm
    .balign 4
arm_loop:
    subs r6, r6, #1
    bxne r4
    cmp r0, r7
    bne failed
    ldr r1, =0x20026
    b exit
failed:
    ldr r1, =0x20023
exit:
    mov r0, #0x18
    svc 0x123456
dual:
    .word 0xe3a04770
    add r0, r0, #1
    bx lr
    .ltorg
    .balign 1024
first:
    add r0, r0, #1
    bx lr
    .space 0x124 - 8
second:
    add r0, r0, #2
    bx lr
"""


# Read back each write to the GPT compare register. Fold every counter
# sample into a signature so a change to virtual timing is visible too.
IO_SOURCE = """
    .syntax unified
    .arm
    .global _start
_start:
    ldr r4, =0x02098000
    ldr r0, =0x289
    str r0, [r4]
    mov r5, #128
    mov r6, #0
    mov r7, #0
loop:
    add r7, r7, #1
    str r7, [r4, #16]
    ldr r1, [r4, #16]
    cmp r1, r7
    bne failed
    ldr r0, [r4, #36]
    eor r6, r0, r6, ror #7
    subs r5, r5, #1
    bne loop
    cmp r6, #0
    beq failed
    mov r5, #8
    adr r1, signature
encode:
    and r2, r6, #15
    add r2, r2, #65
    strb r2, [r1], #1
    lsr r6, r6, #4
    subs r5, r5, #1
    bne encode
    adr r1, signature
    mov r0, #4
    svc 0x123456
    ldr r1, =0x20026
    b exit
failed:
    ldr r1, =0x20023
exit:
    mov r0, #0x18
    svc 0x123456
signature:
    .space 12
"""


def build(elf, source):
    subprocess.run(['arm-linux-gnueabi-gcc', '-mcpu=cortex-a9', '-nostdlib', '-static',
                    '-Wl,--build-id=none,-Ttext=0x10010000', '-x', 'assembler', '-', '-o', elf],
                   input=source, text=True, check=True)


def check_io(cmd, folder):
    replays = []
    signatures = []
    for mode in ('0', '1'):
        trace = Path(folder) / f'exec-{mode}.log'
        result = subprocess.run([*cmd, '-d', 'exec', '-D', trace], timeout=15,
                                env=dict(os.environ, CMU_TCG_IO=mode, CMU_TCG_LOOKUP='1'),
                                stderr=subprocess.PIPE, text=True, check=True)
        signature = result.stderr.splitlines()[-1]
        if len(signature) != 8 or not set(signature) <= set('ABCDEFGHIJKLMNOP'):
            raise SystemExit(f'Missing GPT signature: {result.stderr}')
        signatures.append(signature)
        replays.append(trace.read_bytes().count(b'cpu_io_recompile:'))
    if signatures[0] != signatures[1] or not 0 < replays[1] < replays[0]:
        raise SystemExit(f'GPT signatures {signatures}, I/O replays {replays}')
    print(f'GPT {signatures[0]}: PASS, I/O replays {replays[0]} -> {replays[1]}')


def child_cpu():
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime


def check_modes(cmd, option, **settings):
    # Interleave modes. Report timings without a host-dependent pass threshold.
    times = {'0': [], '1': []}
    for mode in '011001':
        env = {**os.environ, **settings, option: mode}
        start = child_cpu()
        result = subprocess.run(cmd, env=env, stderr=subprocess.PIPE, text=True, timeout=15)
        if result.returncode:
            raise SystemExit(f'{option}={mode} failed ({result.returncode})\n{result.stderr}')
        times[mode].append(child_cpu() - start)
    for mode, values in times.items():
        print(f'{option}={mode}: PASS, median CPU {statistics.median(values):.3f} s')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        elf = Path(folder) / 'test.elf'
        build(elf, SOURCE)
        cmd = [args.qemu, '-M', 'sabrelite', '-smp', '1', '-m', '1G', '-display', 'none',
               '-serial', 'none', '-monitor', 'none', '-nic', 'none', '-semihosting',
               '-icount', 'shift=3,align=off,sleep=off', '-device', f'loader,file={elf},cpu-num=0']
        check_modes(cmd, 'CMU_TCG_LAZY', CMU_TCG_LOOKUP='1')
        build(elf, LOOKUP_SOURCE)
        check_modes(cmd, 'CMU_TCG_LOOKUP', CMU_TCG_LAZY='1')
        build(elf, IO_SOURCE)
        check_io(cmd, folder)


if __name__ == '__main__':
    main()
