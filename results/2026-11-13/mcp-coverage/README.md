# MCP coverage audit

The repository now advertises **34 Native tools** and **16 HMI tools**.
[Tool inventory](tool-inventory.json) records actual stdio inventories and
schema hashes. [Coverage](../../../docs/MCP-COVERAGE.md) maps implemented work
to tools and lists workflows that remain CLI-only.

The audit fixed valid `native_audio_focus_probe` dispatch, which previously
passed two arguments to a one-argument wrapper. It added capabilities, guest
sync, stopped kit inventory, stopped tone analysis and owned HTTPS fixture
selection/status. An active slow-TLS test also caught shutdown ordering that
could block `Server.wait_closed()` on Python 3.12; handlers now close first.

## Validation

| Layer | Result | Limit |
| --- | --- | --- |
| Native Python tests | 33 passed | Includes labelled doubles and host/disk contracts |
| Traffic fixture tests | 3 passed | Real local TLS/auth/range/corruption and active slow-handler shutdown; synthetic server |
| HMI workbench tests | 8 passed | Host workbench contracts, no OEM browser runtime |
| Native MCP protocol | 34 tools passed | Actual stdio schemas/resources/prompt, no guest launched |
| HMI MCP protocol | 16 tools passed | Actual stdio schemas/resources/prompt, no browser launched |
| Native MCP labelled peer | Passed | Valid dispatch for all four audio modes, sync, tone analysis, isolation/reset/disconnect; not firmware proof |
| Native MCP original ARM guest | Passed, check exit 0 | Explicit isolated installed-state clone; measurements below |
| USB-test skill validation | Passed | Narrow documentation update |

The final original-guest session was `0a7d16d8a09e43b6bbccf233e199d1a5`.
[Sanitized observations](native-observations.json) and
[input/source identities](identity.json) record its evidence:

- Four original AudioSettings/VBS/VIM short-beep commands and four modeled
  stereo 3 kHz bursts, across before/USB/BTHF/released-BTHF phases. Two original
  focus sessions closed. This is an explicit service probe; the supplied G01
  Traffic release still disables automatic beep/spoken alerts.
- The installed updater reached the MCP-owned loopback HTTPS fixture and
  received one manifest 403. All seven fixture modes were selectable; only
  the 403 case was requested by this guest check. No update success claimed.
- Exact guest sync ACK, QMP link down/up calls, fresh framebuffer and private
  service evidence. The final frame was visually reviewed as original Home
  with Communication selected and the Traffic speed/limit overlay.
- After `native_stop`, fixture ownership/listener ended and the stopped-disk
  auditor acquired the exclusive state lock, verified the base binding and
  found eight installed files identical to the supplied kit ZIP.

The launcher records exit 2 because the client explicitly stopped the run;
this is not a claim that its full-duration completion experiment passed.
The MCP validation process itself exited 0. No USB installation, automatic
firmware reboot or HMI Chromium runtime test was repeated in this audit.
Physical audio calibration, PCM ducking and call suppression remain unverified.

![Reviewed original Home and Traffic overlay](native-home-traffic-overlay.png)

The current chat did not advertise either `native_*` or `sim_*` tools. These
servers were tested as real stdio subprocesses; user client configuration was
not changed. A repository tool inventory does not establish client registration.

Raw service/GPS logs, audio, configured credentials, kits, firmware and backing
disks remain private. GPU/VG/MMU/IPU, standalone MCU/CAN, HUD, preparation/builds
and long memory/oracle workloads remain documented CLI workflows.
