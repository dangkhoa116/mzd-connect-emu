# Native USB lifecycle and reusable test skill

The [USB install test skill](../../../skills/mzd-usb-install-test/SKILL.md)
includes a native interactive driver, private action transcript and stopped-disk
inventory helper. It uses original ARM Opera/MMUI and the supplied kit, with
separate UI, disk and reset observations. The original successful installed
state is preserved; lifecycle actions run on its offline clone.

## Reset contract

[Static provenance](reset-static-provenance.json) follows the original
SafeReboot method through service saving/stopping to `kill(1,SIGTERM)` and
the original init's reboot handler. The opt-in generic boot adapter implements
that PID1 signal contract using sync and actual Linux reboot. It does not
patch the supplied installer or reset from success-text matching.

The control run `04017a0b6b12404d91985a705002f58f` observed one QMP RESET
and two distinct kernel boot IDs after the original D-Bus call, without a
host stop/start. Its UI did not complete MMUI startup, so that control alone
does not establish app behavior. The subsequent lifecycle run uses an explicit
120000 ms MMUI start deadline: the selected 45000 ms limit had stopped the
original service before its slow TCG/instrumented initialization completed.
Success still requires the actual service's STARTED event and reviewed UI.

The input configuration uses original Winston's numbered `input.0`/`.1`
entries and device-number exclusions for later udev discovery. Its parser
treats a comma-separated `input` as a single pathname. The dedicated pointer
avoids injecting pointer movement into MMUI's separate mouse. Lab key shortcuts
are interpreted by stock xkb/Opera; physical MCU Commander delivery is untested.

The [initial install evidence](../usb-install/) remains separate: it established
installation and persistence after explicit stop/start, not automatic reset.
Firmware, kit payloads, raw logs and disk overlays remain private.

## Lifecycle verification

The setting was changed from Halo to Full through the original HMI. The
canonical preference file, fresh daemon JSON and reviewed settings screen
retained Full after firmware reboot and USB reinstall. The stopped-disk audit
after reinstall found matching kit payload hashes/modes and exactly one hook
and loader block. A later explicit stop/start was used only to inspect the
offline disks; it is not included in the firmware-reset count.

Reinstall completed with the supplied USB log outcome `rc=0 ok=1 reboot=1`.
The stick remained attached through reset and the shared launcher appeared
again. It was then ejected through QMP and canceled. A short success popup
was not captured; its absence is not replaced with a fabricated image.

The normal remove action was selected through THEM → GO BO in the supplied
USB dialog. It also returned `rc=0 ok=1 reboot=1` and caused a real firmware
reset. After restart without USB the app processes and Applications entry were
absent. The original successful installed state was kept separately; only
its test clone was removed. Normal removal intentionally retains preferences
and program files under a `disabled` marker, while removing its loader/hook.
Existing map/voice deletion was not exercised because this kit/state had none.

[Runtime validation](runtime-validation.json) contains the three observed
firmware resets, distinct boot IDs, preference roundtrips, source-image
integrity, payload/mode/marker audits and screenshot hashes. GPS/road matching,
live warnings, WiFi/OTA, physical MCU input and coexistence with another actual
add-on remain unverified. Protocol checks and the labelled fixture are separate
from these original-firmware observations.
