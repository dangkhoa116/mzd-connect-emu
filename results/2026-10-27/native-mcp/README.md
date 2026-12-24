# Native MCP control-plane validation

The native server is `native_mcp/server.py`, backed by the existing QEMU
software-system runner, not Chromium/mock MMUI. [validation.json](validation.json)
separates the checks performed from missing firmware validation.

Eight native unit cases passed, including the guest shell reply protocol under
BusyBox and interception of the helper's emitted Linux input records. The helper
also cross-compiled to an ARM EABI5 object. Real MCP stdio checks and two labelled
socket/runner test-double sessions passed. Actual QEMU ARM 10.0.13 passed QMP and
serial socket setup, CPU resume/pause and cleanup with no kernel/firmware loaded.

The supplied `mazda-extras.tar` contains the original `/jci` tree and browser HMI
copies, but no prepared kernel/initrd/disk images or complete `/lib`, `/usr`,
`/etc` native runtime. Therefore this session did **not** boot original Opera/MMUI
or verify native HomeScreen, pointer/Commander response, original-libc linking,
MCU integration or physical behavior. No old screenshot is presented as a new
native run. Use the full prepared inputs and [native MCP guide](../../../docs/NATIVE-MCP.md)
to run that validation.
