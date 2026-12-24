# Original-driver GPU control flow and original VIP CPU execution

The MCU capture below is historical, from commit `57011f7`. Its initial board
context hooks contained errors subsequently corrected. See the newer
[MCU-system experiment](../mcu-system/) for scheduler and live VIM/SPI evidence.

[GPU result](gpu.json): QEMU i.MX6 executes original galcore's WAIT/LINK loop
from guest DRAM, observes the CPU replacing WAIT with END, and stops after
183 control instructions without a completion IRQ. Device probe still fails
-22 and original init does not complete. No Vivante graphics is rendered.
The previous reset-only behavior and synthetic VIP framing pass their qtests;
the FE interpreter passes address/flow/fault checks with ASan/UBSan.

[MCU result](mcu.json): original update image, GNU M16C/60 execution, clean
SHA-pinned source build and CPU conformance checks. With no GPIO scenario,
execution stops at the first unconnected input after 9,017 instruction attempts.
CAN-mode modeling permits initialization to progress; without the optional
TA0 instruction ticks it remains in a polled wait at the 500,000-attempt bound.
With the explicit CAN/GPIO/TA0 scenario it enters original application code
at **0xC607E on attempt 681,036**, dispatches original software interrupts,
then stops at **682,019 attempts / 953 distinct instruction PCs**. The first
LDCTX attempts an unsupported read at **0x008D** with an invalid stack/context.
Both all-low and all-high synthetic GPIO cases reach that same boundary.

Earlier experiments identified three GNU CPU gaps: a 16-bit mask on a 20-bit
indirect operand trapped the dispatcher at 0xC64D7; incorrect interrupt stack
nibbles returned to 0x061D3; LDCTX/STCTX were unimplemented. The supplied
corrections have synthetic instruction conformance tests. A valid CPU unit
test does not prove the original scheduler starts correctly.

These are separate experiments. The MCU CPU is **not connected** to the
Linux CMU guest or to the existing software GUI. Timer ticks are diagnostic
instruction ticks, SFRs mostly use byte latches, and no real bus frames,
watchdog handshake or physical timing is validated. The GUI still uses Mesa
and a synthetic VIP peer. Neither result diagnoses the physical RAM reboot.

See [GPU-MCU.md](../../../docs/GPU-MCU.md) for commands, primary sources,
licensing, hardware boundaries and continuation. No firmware bytes, S-records,
accounts, instruction traces, generated binaries or disk images are included.
