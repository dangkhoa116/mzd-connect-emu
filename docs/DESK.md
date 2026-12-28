# Control desk

One page to use the emulated car by hand: its live screen and commander, speed and GPS, reverse
gear, a USB stick, WiFi, sound recording, a command line, a phone, radio events and what the
head-up display is told.
The page is in English or Vietnamese: it follows the browser, and the EN/VI button changes it. It is made of the same models as the checks; it proves nothing by itself.

Build QEMU first ([quick start](../README.md#quick-start)). Then, on Linux or in WSL:

```sh
python3 scripts/desk.py --out DIR --up FIRMWARE.up    # the first time
python3 scripts/desk.py --out DIR                     # later
```

From Windows, double-click `desk.cmd`; the first time drop the `.up` file on it. It uses
`$HOME/cmu` in the default WSL distribution unless `CMU_WORK` and `CMU_WSL` say otherwise.
Its black window is the desk itself: closing it turns the car off. Turn the car off on the page
first, so that its card is surely written.

For the optional [ARM translation optimizations](GPU-3D.md#speed), rebuild
QEMU through patch `0047` and open `desk-fast.cmd` on Windows. On Linux or
WSL use `CMU_FAST_DISK=1 CMU_TCG_LAZY=1 CMU_TCG_IO=1 CMU_TCG_LOOKUP=1 python3 scripts/desk.py --out DIR`.
Both launchers use the same card. Turn off the car and close the previous
desk before switching. The regular launcher leaves all three options off unless
you set them yourself. Set just `CMU_TCG_LOOKUP=1` to try faster ARM block lookup alone.
Both launchers use the updated 2D and 3D renderer after rebuilding.

The original firmware uses the i.MX6 SD controller and ext2. The fast launcher
keeps the sparse raw card, requests unmap for zero writes and tries `aio=io_uring`
on a temporary file in the same directory. Install `liburing-dev` before building
for this option. Unsupported hosts use threads. Set `CMU_FAST_DISK=0` for the
original disk settings. Temporary test images retain their write overlays.

## Repeatable FM tests

Open `desk-home.cmd` or add `CMU_HOME_CACHE=1 CMU_MTTCG=1` to the fast command
above. The first start boots a new car, syncs the card and saves an idle Home.
Each subsequent start restores the same RAM and makes a writable copy of its card.
**Session changes are discarded at the next start.** Use the regular or fast
launcher for persistent installations. **Start a new car** rebuilds the checkpoint.
Keep `DIR/desk-disposable` private. Its files contain guest memory and firmware.
Only load checkpoints created locally. Allow about 1.3 GiB extra on Linux.

MTTCG runs each Cortex-A9 on a separate thread with periodic kernel ticks.
It uses QEMU's virtual clock without instruction counting. Set `CMU_MTTCG=0`
for the original clock, especially when testing timing. Changing the clock,
firmware or QEMU binary rebuilds the checkpoint.

To check a prepared lab, run `scripts/check-home-cache.py` with Python 3
and the same `--qemu`, `--kernel` and `--lab` as the compositor check.
It uses a temporary car and compares Home and FM across two processes.
Set `CMU_MTTCG=1` to check the two-thread configuration.

Optional `CMU_GL=1` uses OpenGL 4.3 for IPU pixel conversion only. The Vivante
renderer stays on CPU. Install `libepoxy-dev` before building. The guest's
`device` log identifies the renderer. WSL tries D3D12 and prefers NVIDIA.
Readback can cost more than CPU conversion, so this option defaults to off.
Check the converter with `EGL_PLATFORM=surfaceless python3 scripts/check-ipu-gl.py local/qemu-build/cmu-ipu-gl.so`
on a hardware-backed EGL system.

## Install and try an add-on

1. **Start**. Home takes two to four minutes.
2. **USB**: the folder whose files belong on the stick, for example `C:\kits\my-addon`, then **Put in**.
3. **Command line**: `sh /tmp/mnt/sda1/install.sh --yes`.
4. **Turn off**, then **Start** again. `/data` and `/data_persist` stay, and changes to `/` too.
5. Set the place, heading and speed. **Start a new car** starts over with an empty car.

## A route

**Follow route** takes a GPX track or route, or a text file with lines `latitude,longitude`. The car jumps
to the first point, drives from point to point at the speed you set and stops at the last. Times in the
file are not used. Setting a place or heading by hand leaves the route. Between two points it is a
straight line, so points far apart cut the curves.

## Phone

On the car's screen: Communication, Yes, Add New Device. Then **Connect** on the page and Yes on
the car. **Call the car** rings; **Other side answers** picks up a call the car made.

**Play music** plays on the phone; the car is heard when Entertainment, Bluetooth is chosen. **Send message**
writes to the phone, and the car asks whether to read it. An answer from the car is shown on the page.

## Network and sound

**WiFi** gives the car `wlan0` with this computer's own Internet access; `10.0.2.2` in the car is this
computer, also its servers that listen on localhost only. It is off at every start. The card is a USB
network adapter behind QEMU's own router: the car's WiFi chip, WiFi screens and passwords are not
emulated. Off means that no card is there.

**Record sound** takes what leaves the car's sound card, two minutes at most. Stop it to listen on the
page. While WiFi is off a card `lab0` carries the recording: it reaches the recorder and nothing else.
The recording runs on the car's clock, so it plays at the right speed although the guest is slow.

## For an agent (MCP)

`scripts/desk-mcp.py` gives an agent the same car through 21 tools. It needs Python 3.10+ and no
package, and it runs where the agent runs, Windows included:

```json
{"mcpServers": {"cmu-desk": {"command": "python", "args": ["/absolute/repo/scripts/desk-mcp.py"]}}}
```

The agent and the page share one car: what one does, the other sees. `desk_open` starts the desk if
it is closed: `desk.cmd` on Windows, or the file named in `CMU_DESK`; on Linux it needs `CMU_WORK`.
`CMU_DESK_PORT` changes the port.

- `desk_open`, `desk_status`, `car_start`, `car_stop`, `car_wait`. `car_start_new` erases the saved car, so it wants a written confirmation.
- `screenshot` (also into a new PNG file), `press`, `touch`, `drive`, `route`, `reverse`, `hud`.
- `usb_plug`, `usb_unplug`, `run`, `command_stop`, `phone`, `radio`, `wifi`.
- `sound`: start, stop, get. It says when each side was not silent, and can save the WAV file.

No call takes much more than a minute; `car_wait` is called again until it says `reached`.

## Limits

- One guest at a time, 1 GB of memory, one to two processors. It goes on when the page is closed.
- No CarPlay or Android Auto here: `check-carplay.py` has the players. Radio and calls are silent.
- Without a route file the road is a straight line. The add-on needs a map that covers the place you set.
- The stick is a copy: what the car writes to it is not written back to the folder, and is gone when it is pulled out.
- Commands run as root in the guest only. The page is served to this computer only, at port 8796.
- The guest's clock starts in 1970 until something sets it, and it is much slower than the car.
