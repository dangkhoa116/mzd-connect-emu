# HMI lab workbench and MCP agent tools

This is an optional fast browser test mode inside **mzd-connect-emu**. It runs
the owner's original `/jci/gui` HTML/JS in **Chromium with mock MMUI/DBAPI/AppSDK**.
It does **not** run the original ARM Opera executable or the native services;
use the existing [setup](../docs/SETUP.md) and
[software-system guest](../docs/SOFTWARE-SYSTEM.md) for those paths.

The lab provides the workbench at `/simulator/` and 16 standard MCP tools for
agent tests. Each MCP server process owns a backend, five ports and browser
storage. Tools include Commander, click, wait, screenshot, event logs, synthetic
vehicle/GPS/TPMS/FM data, add-on switches, clean reset and owned-process cleanup.
Read [MCP.md](MCP.md) for setup, configuration, recipes and test commands.

## Stock menus

Use this mode to exercise the original Settings and Entertainment screens in
Chromium. It models saved settings, group and factory resets, vehicle equipment,
FM/AM, CD, AUX, and both USB music sources with fixture data. The control panel
beside the screen inserts/ejects discs, plugs/unplugs media, and changes the
simulated phone and display temperature.

```sh
node hmi_lab/stock_lab.cjs --firmware-root /path/to/extracted/firmware
# Open http://127.0.0.1:8801/ and keep the terminal open.
```

Requires Git, Node.js 20.19+, npm and the full extracted firmware root containing
`jci/gui`, `jci/version.ini` and `jci/settings`. Use a full tree with
`CMU_FIRMWARE_ROOT` or `--firmware-root`. The HMI-only extraction below lacks
the Settings registry. The first launch installs the pinned
[ScorpAL backend](https://github.com/ScorpAL/mzd-emu/tree/57e3cc28b5e61771f032cb96c359847f407e77e3)
and its locked runtime dependencies into ignored `local/stock-lab/`.

Use `--profile /path/to/car.json` with the upstream
[vehicle profile fields](https://github.com/ScorpAL/mzd-emu/blob/57e3cc28b5e61771f032cb96c359847f407e77e3/docs/vehicle-configuration-reference.md)
to vary model, destination, equipment, Bose or HUD. Without a file, the supplied
J72A profile is used. The region comes from the supplied firmware. The model
and Settings tables are based on 74.00.324 EU. For region 4A, the radio lab
selects the ADR Australia branch in the Mazda GUI with mock FM at 87.5–108 MHz
and AM at 531–1602 kHz. This is a lab profile for 4A firmware. The radio fixtures
come from the upstream sample stations, with AM entries outside the ADR grid
excluded.

User settings and media state persist in separate JSON files, scoped by default
to the firmware path and profile path. Use a separate `--state-dir` for each
concurrent run. `--port 0` selects a free HTTP port and prints the address.
Use one HMI tab per server because the simulated head unit shares its state.
FM/CD/USB model the UI and playback state with fixtures. Use the ARM guest for
audio output, USB installation, Opera 12 and native services. Use the workbench
below for add-on injection, TPMS, Traffic Alert input and MCP controls.

### FM scenarios

Add `--fm-test` to the Stock HMI launch command. Use a separate
`--state-dir` if you want independent tuning and Auto Memory settings.
Open Entertainment → FM.
The test interface at `/api/fm` on that server supports a read-only snapshot
and three JSON POST commands. Each request sets one field.

```powershell
$fm = 'http://127.0.0.1:8801/api/fm'
Invoke-RestMethod $fm -Method Post -ContentType 'application/json' -Body '{"stations":[{"frequency":90.1,"stationName":"FM LAB A","piCode":4097,"genre":"News","radioText":"Test bulletin"},{"frequency":104.5,"stationName":"FM LAB B"}]}'
Invoke-RestMethod $fm -Method Post -ContentType 'application/json' -Body '{"frequency":90.1}'
Invoke-RestMethod $fm
```

Use `{"stations":[]}` to simulate no receivable stations. The tuned frequency
stays where it is, and the tuner sends empty station metadata. Use
`{"stations":null}` to load the built-in stations again. Changing stations
also affects seek, scan, and FM Auto Memory. Auto Memory stores the detected
frequencies and persists the list in emulator state. The ADR GUI shows the
station name. RadioText and genre are available through the OEM GUI DBAPI
envelope even where the stock screen does not show those fields.

A station may have a `signal` (0 to 100, 100 when absent). With AF on, a station
under 30 is left for its strongest frequency with the same PI code; with REG
off a regional variant is accepted too. The level 30 is a lab choice.
`{"announcement":true}` starts a traffic announcement and `false` ends it. The
radio service takes one only in region EU, with FM playing and TA on [fw], so
these functions need `--test-region EU` with ADR firmware. That switch replaces
the region the backend reads; the GUI files stay those of the image.

```sh
python hmi_lab/check_stock_fm.py --firmware-root /path/to/extracted/firmware
```

The check uses Chromium with private temporary settings. It exercises the
ADR screen, seek, Auto Memory, removal and restoration of station metadata,
and a background station notification. It also adds, plays, moves and deletes
favorites, then restarts the backend to check that they were saved. AF, REG and
the traffic announcement dialogs run in region EU. Use `--only fm`, `--only
favorites` or `--only europe` for one part. Use `--chromium` with a local
Chromium-based browser and `--artifacts hmi_lab/out/fm` to save screenshots.

The FM backend models decoded station data and uses lab seek and scan timing.
FM and AM favorites use one list of up to 50 stations. The limit, the duplicate
rule and the alerts come from the 74.00.333 libraries [fw]; returning to the
Radio tab after a move, delete or replacement is a lab choice. The phone and
navigation tabs of the favorites are not modelled. TA audio, RF, native TAU and native
radio PCM remain outside this check. A recording of the corresponding
behavior on the target CMU is needed to compare exact timing and priorities.

### Phone calls

`--phone-test` adds `/api/phone`, the other end of the mock phone. The call
buttons stay in the GUI (Communication → Call History or Dial Phone).

```powershell
$phone = 'http://127.0.0.1:8801/api/phone'
Invoke-RestMethod $phone -Method Post -ContentType 'application/json' -Body '{"action":"incoming","number":"5550102"}'
Invoke-RestMethod $phone -Method Post -ContentType 'application/json' -Body '{"action":"end"}'
Invoke-RestMethod $phone
```

The actions are `incoming`, `cancel` (the caller gives up), `answer` and `fail`
(a call from the car), and `end`. `{"connected":false}` takes the phone away.
An outgoing call is answered after 3 seconds; `{"answerMs":null}` leaves that to
`answer`. Run `python hmi_lab/check_stock_phone.py` for the whole scenario.

The screens follow the decision table of `libjciuiaphone.so` [fw]. The contacts
are fake, and an ignored call counts as missed (lab choice). Call audio, voice
control and a third call are not modelled.

### Navigation

`--navi-test` adds `/api/navi`. Without a map card, Navigation opens the
compass. Each request sets one field:

```powershell
$navi = 'http://127.0.0.1:8801/api/navi'
Invoke-RestMethod $navi -Method Post -ContentType 'application/json' -Body '{"location":{"latitude":10.8,"longitude":106.7,"altitude":9,"heading":"NE"}}'
Invoke-RestMethod $navi -Method Post -ContentType 'application/json' -Body '{"card":"valid"}'
Invoke-RestMethod $navi -Method Post -ContentType 'application/json' -Body '{"turn":{"type":"Far","distance":3000,"unit":"Meter","streetName":"Test Street","diriconID":3}}'
```

`card` is `none`, `valid` or `invalid`. The GUI shows a tenth of `distance`;
`"turn":null` ends the guidance, `"addressNotFound":true` opens that dialog.
Run `python hmi_lab/check_stock_navi.py` for the whole scenario.

The screens follow the decision table of `libjciuiaemnavi.so` [fw]; the load
times are lab choices. The NNG program is not run, so the map area is empty.

### CarPlay and Android Auto

`--projection-test` adds `/api/projection`, a phone on the USB hub, and gives
the car a hub that carries CarPlay and Android Auto. Each request sets one field:

```powershell
$phone = 'http://127.0.0.1:8801/api/projection'
Invoke-RestMethod $phone -Method Post -ContentType 'application/json' -Body '{"connect":{"kind":"carplay","name":"Test iPhone"}}'
Invoke-RestMethod $phone -Method Post -ContentType 'application/json' -Body '{"display":true}'
Invoke-RestMethod $phone -Method Post -ContentType 'application/json' -Body '{"disconnect":true}'
```

`kind` is `carplay` or `androidauto`. The first connection of a phone opens the
dialog; Agree starts the session. `display` shows or releases the phone's
screen, `statusBar` shows or hides the car's status bar over it, `"play":true`
makes the phone the audio source and `"fail":true` stops it answering. Home and
Back on the phone's screen go to the phone (`keys` in the answer). Run
`python hmi_lab/check_stock_projection.py` for the whole scenario.

The screens follow the decision tables of `libjciuiacarplay.so` and
`libjciuiaandroidauto.so` [fw]. The start time and the audio source after the
phone leaves are lab choices. The phone's protocol, picture and sound are not
run, so its screen is black. Wireless CarPlay, a change between two phones and
the dialogs of a moving car are not modelled.

## Interactive workbench

```sh
python -m pip install -r hmi_lab/requirements-mcp.txt
python -m playwright install chromium
# Reuse an existing extracted firmware root:
export CMU_FIRMWARE_ROOT=/absolute/path/to/firmware
python hmi_lab/fake_mmui.py --carplay --mute
# Open http://127.0.0.1:8800/simulator/
```

Alternatively, `python hmi_lab/setup_gui.py /path/to/jci-full.tar` extracts only
HMI/font files into private `hmi_lab/rootfs/`. The Windows `run.bat` and Linux/macOS
`run.sh` launch the lab. `--tools-only` serves tools without an HMI and shows a
missing-HMI placeholder. Workbench controls include N/M rotation, directional
pushes, Enter/Back/Home, add-on reload, log filters/export and mock-data controls.
The direct HMI URL is `/jci/gui/index.html` at the same port.

## External workloads

`addons/hello/` is an included ES5 example, discovered through `addon.json`.
Copy it to start a test add-on. Add-ons must still support the car's Opera 12
when shipped to the car; Chromium passing does not establish that compatibility.

TPMS UI is **not bundled**. Set `CMU_TPMS_ROOT` to an external application's
`tpms/` directory with `hmi/` and `install/tpms-loader.js`. The lab serves its
files and adapts its command-service port in isolated sessions. Without that
workload, synthetic TPMS decoder/state APIs still work; UI warning tests do not.
The runtime reports the mode and workload availability explicitly.

Vehicle/GPS is an add-on feed (`GET/POST /api/vehicle`, `mzd:vehicle` browser
notification), not an implementation of OEM vehicle DBAPI. FM/Bluetooth are
synthetic fixtures. This mode does not provide CarPlay video or native navigation.

The add-on workbench sources are derived from the simulator/workbench developed in
`mzd-connect-tpms-research`, adapted here to work without that checkout. It needs
no sibling repository at runtime; proprietary inputs remain external. Lab input
files and session screenshots/logs are gitignored. Existing native launchers and
recorded native results are untouched.
