# MCP coverage of emulator work

The repository provides three separate stdio servers. **Native has 41 tools**
for the original ARM guest. **HMI lab has 16 tools** for Chromium/mock MMUI.
**The control desk has 21 tools** for the guest that runs from an update file on the modelled
i.MX6 ([DESK](DESK.md#for-an-agent-mcp)); it is the one to use for installing and trying an add-on.
The tables below are about the other two.
Tool counts and successful schema checks do not establish native firmware,
UI or physical-hardware behavior.
See the [2026-11-13 stdio and ARM audit evidence](../results/2026-11-13/mcp-coverage/).
The later [native HUD evidence](../results/2026-11-13/native-hud/) adds the
HUD tools, `native://hud` guide and `vietnav_cp` inventory specification.

| Implemented area | Native MCP access | Boundary |
| --- | --- | --- |
| Boot, services, frames, logs and memory samples | `native_start/status/wait/screenshot/log/collect/stop` | Inspect actual frames; status does not infer HomeScreen |
| USB insertion/removal and persistent state | `native_usb_insert/remove/status`, `native_sync`, `native_firmware_reboot/reset` | Attachment, UI selection and installed bytes are separate checks |
| Installed kit hashes/modes/markers | `native_installed_audit` | Stopped disks only, fixed Traffic/VIETNAV CP specs, explicit kit ZIP, exclusive lock |
| Original VIM encoder/switch input | `native_vip_input`, `native_vip_button` | Host `native_key/pointer` are separate; physical wiring/timing unverified |
| Speed, gear, brake, reverse, ignition and illumination | `native_vehicle_event`, `native_log(vehicle_status)` | Synthetic VIP inputs and original VBS readback; not physical CAN |
| Day/night and display blank/restore | `native_display_setting/mode`, vehicle event and readback | Does not establish ACC or deep sleep |
| Generic-kernel RTC s2idle and suspend to RAM | `native_suspend_cycle` | `mem` needs a QEMU with patch `0021`; QMP pause is separate |
| Original focus, driver-side mix and native short beep | `native_audio_focus_probe`: `generic`, `stock`, `traffic_beep`, `beep` | Original consumers plus declared synthetic clients/output; no automatic acoustic pass |
| Captured PCM and known tone/beep measurements | `native_audio_summary`, `native_audio_tones` | Stopped finalized tone analysis, bounded slices; raw audio stays private |
| Installed Traffic raw sound backend | `native_traffic_sound_test` | `/say?test` is separate from HMI beep |
| Original D-Bus WAV player | `native_audioplayer_probe(device, file, media)` | `--lab-audio-player`; real ALSA PCM names, D-Bus results and captured PCM; `media=true` compares with an owned stock USB focus client. No automatic focus/ducking claim. |
| Synthetic GPS and network loss | `native_gps_mode`, `native_network_link` | LDS/virtio fixture inputs, not GPS/Wi-Fi silicon |
| HTTPS map/update server | `native_start(lab_fixture=...)`, `native_fixture_select/status`, `native_ota_check` | Owned loopback fixture, seven response modes; no credentials returned |
| Profile readiness and coverage | `native_doctor`, `native_capabilities`, `native://coverage` | Prepared flags are not observed guest behavior |
| Original VBS/VIM HUD output | `native_hud_device/probe/status/events/screenshot`, `native_wait(hud_guidance)` | OEM wire plus modeled receiver/host rendering; no physical ECU/font/phone claim |
| Original navigation HUD settings | `native_hud_settings` | Opt-in original jcinavi dependency graph and D-Bus readback; setter acceptance alone is insufficient |

The HMI lab exposes `sim_doctor/start/status/goto/commander/click/wait/screenshot/events`,
synthetic vehicle/TPMS/radio inputs, add-on toggles, explicit socket messages,
reset and stop. See [HMI MCP](../hmi_lab/MCP.md). Its TPMS presets and direct
navigation do not become native vehicle/Commander evidence.

## Work that remains CLI-only

| Area | Existing entry point |
| --- | --- |
| Firmware/runtime preparation and kernel builds | `scripts/prepare-software-system.py`, `scripts/build-software-kernel.py` |
| USB image construction and installed-state cloning | `scripts/prepare-usb-image.py`, `scripts/prepare-vehicle-lab.py` |
| Original-kernel and GPU/VG/MMU/2D/IPU diagnostics | [graphics control](GRAPHICS-CONTROL.md), [native boot](NATIVE-BOOT.md) |
| Standalone original MCU execution and CAN capture/replay preparation | [MCU/CAN](MCU-CAN.md) |
| Long memory/allocator and coefficient-oracle workloads | [memory](MEMORY.md), [filter kernels](FILTER-KERNELS.md) |

Prepared original-MCU guests can still be started/observed through Native MCP;
standalone CPU/CAN diagnostic controls are CLI workflows. MCP does not silently
build firmware, start physical CAN capture or run arbitrary host/guest commands.
Offline HUD request-preview/render CLIs remain available; the [live HUD lab](HUD-LAB.md)
is now accessible through Native MCP.

## Audit correction

The audio tool previously passed a second argument to a one-argument `invoke`
wrapper. Valid `native_audio_focus_probe` calls could fail before guest
dispatch, even though enum/schema and expected-error tests passed. It now
uses the same deferred-call pattern as other tools. Valid calls for all four
modes are checked through real MCP stdio with a labelled socket double;
native firmware validation remains a separate test layer.

An active slow-transfer regression also caught a Python 3.12 shutdown ordering
issue: `Server.wait_closed()` can wait for connections while their handlers are
still active. The fixture now cancels/joins those handlers before awaiting
server closure, and aborts a connection if its bounded TLS shutdown expires.

Sync, stopped kit inventory, known-tone analysis, owned HTTPS fixture lifecycle
and prepared capability reporting are now exposed. Client validation uses a
150-second deadline so the bounded 120-second beep probe is not preempted.

These two servers do not complete physical CAN, calibrated DSP/call suppression,
real Wi-Fi/Bluetooth, CarPlay, i.MX6 deep sleep or full vendor GPU rendering.

## Client availability

This inventory describes repository servers, not automatically registered
tools in every client. All of them are exercised as real stdio subprocesses.
Register the desired server using [Native MCP](NATIVE-MCP.md) or
[HMI MCP](../hmi_lab/MCP.md), then check its advertised tools in that client.
