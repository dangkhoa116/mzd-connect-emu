---
name: mzd-usb-install-test
description: Test Mazda Connect USB add-on installation, saved settings, reinstall and removal in the native QEMU emulator using the supplied kit and original firmware UI. Use for plug-in USB behavior and installer lifecycle checks; this does not install on a physical car or validate a Chromium mock.
---

# Native USB installation tests

For GPS/network/OTA checks after a successful install, follow
[the isolated Traffic Alert lab](../../docs/TRAFFIC-LAB.md). Clone the stopped
installed state, preserve app bytes, use default LDS input and the real CGI/
updater. Synthetic network input does not establish native Wi-Fi menu fidelity.

For HUD output after installation, use the [native HUD lab](../../docs/HUD-LAB.md).
Wait for original VBS/MMUI before probing, verify equipment selection with
`GetHUDStatus`, then compare the app's OEM wire output and the modeled HUD.
Keep synthetic `native_hud_probe` results distinct from installed-app guidance.

For original VIM/VBS vehicle inputs, encoder delivery, virtual audio and LVDS
blank/restore checks after installation, follow [the vehicle lab](../../docs/VEHICLE-LAB.md).
Use its hash-checked `--lab-vehicle` profile and compare queue/ACK, original
consumer readback, then UI or PCM evidence. Keep physical CAN, Commander
buttons, audio ducking and deep sleep separate from these tested subsets.
For the extended GPIO lighting, VIM switch, RTC suspend and original audio-focus
tests, read [device lab](../../docs/DEVICE-LAB.md). Its PCM fixture is separate
from the unchanged installed app; generic s2idle does not establish i.MX6 deep
sleep. Physical CAN needs an actual adapter/trace beyond decoder fixtures.
For native VIP Home checks, prepare `--lab-vip-keyboard` so MMUI reads the
original VIM `Virtual Keyboard`; the host lab keyboard is a different device.
Optional `--lab-input-trace` distinguishes actual reader events from VIP ACKs.
Enter/Back reaching JavaScript alone does not prove the native Home route.
For the original named-source audio path, add `--lab-audio-mixer` (requires
`--lab-audio-pcm`) and use `audio_focus_probe` with `mode: "stock"`. Compare
generic names on the same profile, ALSA readback and both PCM channels. Keep
owned tones separate from the installed app's actual playback/focus behavior.
The tested G01 release disables automatic beep/spoken alerts. Use
`--lab-traffic-beep` and `audio_focus_probe` mode `traffic_beep` to observe
automatic requests, with a complete `voice=off` configuration and `SAY=none`
in a stopped clone. Enable Notifications through the original UI, wait for
valid GPS and verify Home before supplying controlled camera/counter inputs.
`traffic_sound_test` uses `/say?test` and does not test that HMI beep path.
For the original D-Bus WAV backend, read [AudioPlayer lab](../../docs/AUDIOPLAYER-LAB.md).
Prepare `--lab-audio-player` and use `audioplayer_probe` or
`native_audioplayer_probe`. OpenByName accepts ALSA PCM names, not AudioManager
stream names. Compare raw/parsed replies with captured PCM and original mixer
gains. `media=true` compares playback during the owned stock USB focus fixture;
it adds no focus session for the WAV player. Virtual HDA is not real DSP/Bose.
Use a manual widget touch as a separate observer control. Its counter
controls must remain separate from touch requests; disabled beep
does not prove enabled-beep deduplication. Require a working original beep
service/output before claiming sound, mixing or call suppression.
Use a profile without `--startup-diagnostics` for the controlled Traffic feed
probe; strace stops can trigger its producer-state guard. Record any refusal
and do not count it as a completed warning scenario.
For an opt-in original AudioSettings service plus a modeled MCU transducer,
prepare `--lab-beep-output` and run `audio_focus_probe` mode `beep`. Compare
accepted VBS/VIM MCU commands with virtual PCM and the stock focus phases.
Keep this explicit service fixture separate from Traffic automatic warnings;
its waveform is uncalibrated against physical hardware.

Work from this repository's root. Read [USB setup](../../docs/USB-INSTALL.md)
and [native controls](../../docs/NATIVE-MCP.md) for the prepared profile and
available MCP tools. The user chooses the kit; keep its ZIP unchanged and hash
it. Do not substitute another trigger or invoke its installer directly on the
host/guest and call that a USB installation.

Read [MCP coverage](../../docs/MCP-COVERAGE.md) when checking tool availability.
The native server exposes `native_sync`, stopped `native_installed_audit` and
`native_audio_tones`; an owned `native_start(lab_fixture=...)` adds HTTPS modes
and safe response counters. Stop the guest before disk inventory or finalized
tone analysis. An owned fixture restarts with fresh history on `native_reset`
and closes on stop/disconnect. Verify that the client actually loaded the MCP:
server source, tool counts and prepared flags alone do not establish that.
Use the fixed `vietnav_cp` audit spec for VIETNAV CarPlay kits. Read the kit's
rollback semantics: 0.9.2 retains inert payloads and WCP `reset_board`, so
successful removal is not an assertion of complete filesystem restoration.

## Prepare an isolated run

- Use the actual ARM Opera/MMUI guest, not `hmi_lab` or a browser recreation.
  Original firmware and generated images remain private, outside Git.
- Inspect the supplied kit's entry route and action semantics. An empty
  `jci-autoupdate` marker or `tweaks.sh` filename does not prove autorun.
  TouchTune validation and rooted FMOnOff autorun are different routes.
- Reuse a suitable USB/MTD-capable kernel/guest, or prepare one with
  `--vehicle-services --agent-control --agent-virtio --usb-services` and the
  chosen graphics/intro options. Use `--firmware-reboot` to model the original
  init's PID1 SIGTERM reset semantics; record this platform adaptation.
  If an observed TCG startup exceeds the selected SM MMUI deadline, diagnose
  its lifecycle before selecting `--mmui-start-timeout-ms`; retain that explicit
  override and require actual STARTED/UI evidence afterward.
- Select an explicit private `state_dir` in a copied generated profile. For a
  destructive lifecycle test of an existing install, copy its complete state
  only while QEMU is stopped and its state lock is released. Preserve the
  original installed state. Do not clone/modify mounted backing files.
  A generated guest profile may omit `state_dir`: locate the successful
  session's profile/state manifest rather than choosing a nearby directory by
  name. Keep the installed state's exact original root base path and hash when
  preparing newer control instrumentation; rebuilding that base breaks its
  binding.
- Create a fresh raw FAT32 image with
  `python3 scripts/prepare-usb-image.py --kit KIT.zip --out NEW.img`.
  Its manifest must report exact filename/byte readback. Special trigger
  filenames are data on the host; never interpolate them into a shell.
- On Windows, run the native backend through WSL. A Linux filesystem for
  `CMU_NATIVE_RUNS` avoids growing-log DrvFS failures. Keep firmware, disk
  overlays and raw diagnostic logs out of commits.

Prefer the native MCP tools. When that server is not registered, use the
[interactive driver](scripts/native-usb-session.py); it calls the same
`NativeSession` backend. It needs `native_mcp/requirements.txt`. Run it with
an open stdin/PTY; EOF deliberately stops the owned session.

```sh
python3 skills/mzd-usb-install-test/scripts/native-usb-session.py \
  --profile /private/usb-profile.json --usb-image /private/kit.img \
  --runs /private/native-runs --seconds 1800
```

Send one JSON line per action, inspect each returned image before choosing
the next action, and leave stdin open:

```json
{"op":"wait","timeout":60}
{"op":"frame","label":"before-usb"}
{"op":"usb_insert"}
{"op":"frame","label":"usb-dialog"}
{"op":"key","action":"cw"}
{"op":"pointer","dx":10,"dy":0,"click":true}
{"op":"log","source":"lifecycle"}
{"op":"usb_remove"}
{"op":"firmware_reboot"}
{"op":"status"}
{"op":"stop"}
```

These illustrate supported operations, not a fixed sequence of UI choices.
`log` saves private snapshots and returns their paths/hashes without dumping
credentials. `settle` accepts a bounded delay; it does not assert UI readiness.

## Exercise the actual path

1. Boot without USB. Wait for the control agent and original services, then
   inspect a fresh framebuffer. A STARTED event, nonblack frame or input ACK
   does not establish Home or a completed UI transition. Dismiss the original
   disclaimer only when observed.
2. Insert through `native_usb_insert`, then inspect `native_usb_status` and
   screenshots. Observe the actual block/mount/notification path and supplied
   dialog. Record whether the original update validation itself starts the
   launcher; do not claim a native INSTALL button was selected if it was not.
3. Select the supplied action with native input. Lab Commander shortcuts are
   real Linux key events interpreted by stock xkb/Opera; the dedicated relative
   pointer reaches the compositor/Cairo dialogs. This does not establish
   physical MCU Commander delivery.
   Inspect each resulting screen. Let transitions settle before the next
   action. If a newly created Cairo dialog ignores a zero-motion click, move
   the pointer slightly before clicking and record what was observed.
4. Observe the real install outcome and installed state. Do not infer success
   from USB attachment, a spinner or an install script's exit code alone.
   Check selected payload bytes against the kit, executable modes, and one
   app-owned hook/loader block. Inspect shared files for unintended changes.
5. Remove USB when the installer permits it. Await the matching QMP
   `DEVICE_DELETED` before backend cleanup. Preserve the USB overlay and
   confirm the source raw image hash did not change.
   If reset happens before ejection, record that order and check the reopened
   launcher before canceling it. Do not claim USB was removed before reset.
   Installer logs written into the detached USB overlay can establish its
   outcome when a short success popup was not captured. Convert that released
   overlay to a fresh raw readback and read only known log paths with mtools;
   keep the raw logs private and retain nonsecret outcomes/hashes.
6. For automatic reboot, require the original request path, QMP RESET and a
   new kernel `boot_id` in the **same QEMU session**. A black screen, service
   SAVE, D-Bus reply, or explicit host `native_reset` is not proof of this.
   The PID1 adapter must sync and call generic Linux reboot; do not trigger
   reset from success-message matching or bypass failed native services.
7. After restart without USB, observe fresh services and open the installed
   app through Applications. Review its settled screen and daemon output.
   Keep absent GPS/map/network capabilities distinct from app startup.

If a step fails, retain its actual result and investigate that boundary.
Avoid retry loops that repeatedly install/remove or reset without diagnosing
the previous outcome. Never turn a failed observation into a pass flag.

## Saved settings, reinstall and remove

- Change a visible setting through the installed app. Wait for its canonical
  persistent file and fresh daemon response to agree. A changed toggle or
  Opera localStorage alone is insufficient. Reboot through the firmware,
  then verify the file, daemon echo and UI show the saved value.
- Reinsert the same kit and reinstall through its real menu. Compare settings
  and shared hooks before/after. Inspect kit-specific overwrite rules first:
  an installer can intentionally replace a server configuration or map.
- Remove through the kit's actual menu, then reboot and verify no app entry,
  boot hook, loader or active app services remain. Distinguish ordinary remove,
  disable and purge; retaining settings/code may be the intended removal.
- Preserve the user's installed state by doing these tests on its isolated
  copy. Test another installed add-on only when it is actually in scope;
  an unrelated marker surviving is not proof of TPMS/AIO functionality.

For the Traffic Alert kit's exact menu routes and preservation rules, read
[Traffic Alert reference](references/traffic-alert.md). For a different kit,
derive those expectations from its own supplied code and runtime evidence.

## Retain and report

Save reviewed screenshots and sanitized JSON under a fresh `results/DATE/`
directory. Include kit/image/kernel/initrd/QEMU hashes, session and boot IDs,
actual removal/reset events, checked payload hashes/modes, setting roundtrips,
and explicit platform adaptations. Link claims to the corresponding run;
identify an earlier control when reusing its evidence.

After stopping QEMU, use [audit-state.py](scripts/audit-state.py) for reproducible
file/mode/marker checks. It requires the released state lock, verifies the base
binding, converts only to a temporary read-only inspection copy, and emits no
file contents. For Traffic Alert:

```sh
python3 skills/mzd-usb-install-test/scripts/audit-state.py \
  --state-dir /private/test-state --kit /private/KIT.zip \
  --spec skills/mzd-usb-install-test/references/traffic-audit.json \
  --out /private/fresh-audit.json
```

For another kit, supply an explicit path/member/marker spec derived from that
kit. Compare pre/post reports and interpret ordinary removal against its own
contract. Hash inventory alone does not prove UI behavior. The interactive
driver also retains its request/observation transcript privately.

Raw `ps`/update logs may contain credentials. Keep them private and retain
only bounded nonsecret observations/hashes. Do not commit firmware, kit source,
configured keys, GPS coordinates, raw backing disks or USB overlays.

Run checks appropriate to changed code (`test_native*.py`, MCP protocol and
lifecycle fixture). A labelled double or empty-QEMU QMP smoke test does not
prove firmware/UI installation. Report actual native results separately.
If commit/push is requested, review the staged files and push the reviewable
skill, source and sanitized evidence to the intended repository.
