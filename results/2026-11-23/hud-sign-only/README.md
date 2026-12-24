# Sign-only and original jcinavi HUD settings

**Correction (settings assertions superseded):** the original validator mislabeled
native fields 4/5 as display/Navigation. Field 5 is brightness. Those numerical
transitions did not establish the original UI switches. See
[the corrected contract](../../../config/hud-oem-contract.json).

The original ARM `jcinavi`/LDS/time dependency chain, both original equipment
getters, and fresh clear-to-sign-only VBS/VIM forwarding remain valid.
The validator exercised the real Native MCP stdio server (40 tools).

![Received sign-only pair](hud-sign.png)

The received sign pair is icon 0, raw distance 0/unit 1, speed limit 60/unit 1,
sync 5 and text `EMU SIGN ONLY`. Both OEM setter callbacks returned 100.
The receiver first observed a clear pair, then a later cursor with this
complete sign pair; an old screenshot was not counted as fresh forwarding.

The historical validator labeled these transitions display OFF, Navigation OFF,
display ON, Navigation ON; these labels were incorrect. Original getter values were respectively `(1,0)`, `(1,1)`,
`(2,1)`, `(2,2)`: the second number was native brightness, not Navigation. HUD presence
true/false reached both original `GetHUDIsInstalled` and VBS `GetHUDStatus`.
`GetHUDControlAllowed` remained 0 and is preserved in the evidence.

See [typed values and source/input hashes](summary.json). Firmware, raw guest
logs, account databases, images and private paths are excluded. The screenshot
uses the modeled host renderer, not the physical ECU's glyph atlas or font.

Host checks: 32 HUD tests including the original embedded firmware contract,
6 native HUD API tests, and the 40-tool MCP protocol check passed. A separate
broader native unit run passed 39 tests with 8 missing host-tool skips; those
skips are not counted as guest validation.

Reproduce with the profile in [HUD-LAB.md](../../../docs/HUD-LAB.md#original-navigation-settings):

```sh
CMU_NATIVE_CONFIG=/private/hud-settings-guest/guest.json \
python scripts/check-native-hud-settings.py --out /private/hud-settings-check
```

The guest uses a generic 2 GiB-boundary ARM kernel and software graphics,
the explicit 10-second TAU wait and 180-second MMUI startup deadline.
It retains the original navigation dependency graph; NNG is not impersonated
and remains optional/non-autorun. This is a synthetic guidance-client control,
not an installed Traffic Alert measurement. The exact A–F request and Traffic
HUD sender build are absent from the supplied/fetched sources. Physical HUD
photographs and calibration remain pending.
