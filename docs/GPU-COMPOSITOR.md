# Original compositor and Opera on the modelled GPU

The original 3.0.35 kernel, galcore 4.6.9.9754, libGAL, EGL/GLESv2, Winston and
Opera now draw the lab's screen without Mesa. Opera renders on the
[GC2000 subset](GPU-3D.md), Winston combines the surfaces with a GC320 subset,
and an IPU refresh model shows the frame buffer. The original MMUI reaches Home
in the same guest, its menu works, and the original video sink plays a film under
the stock CarPlay screen. All evidence here is [pc];
none is from a car or a real GPU.

Default off (patch `0024`):

- `cmu-gpu-2d-raster-probe`: GC320 identity and a PE2.0 2D engine for core 1,
  shared header `src/gpu-2d-raster.h`. The strict `gpu-2d.h` subset is unchanged.
- `cmu-ipu-refresh-probe` (needs `cmu-ipu-scanout-probe`): IPU1 register store,
  60 Hz buffer flips, end-of-frame interrupts and triple buffering. Patch `0025`
  adds the write-one-to-clear mode the driver uses when it restarts a channel.
- `cmu-ipu-overlay-probe` (patch `0026`, needs the refresh probe, header
  `src/ipu-overlay.h`): the foreground channel in the picture, and the image
  converter of both IPUs.
- `cmu.vip-stub` property `peer` (patch `0027`): the stand-in VIP also answers
  "VBS ready" and "tuner connected". No other request is answered.
- `cmu.vip-stub` property `tuner` (patch `0031`, needs `peer`): [a radio tuner](RADIO.md).
- `cmu.vip-stub` property `hud` (patch `0034`, needs `peer`): [a head-up display](ADDON-LAB.md#reading-sound-and-hud).
  Patch `0035` gives the peer the original controller program's pace.

## From an update file

```sh
python3 scripts/run-firmware.py --up FIRMWARE.up --out DIR [--qemu QEMU] [--window | --keys]
```

Reads the kernel, start-up image and root file system out of the update, checks
all files against the update's own MD5 list, builds the lab image and starts the
guest. `DIR/run-N/home.png` shows Home.

`--window` shows the live screen from the start, in an Edge or Chrome window on
Windows, else at the address it prints. Use the buttons, the arrow keys, Enter,
Backspace (back), H (home), the wheel or M/N (rotate), or click on the screen as
a touch. The guest stops with the button on the page, with Ctrl+C, or two
minutes after the page is closed. The page is served to this computer only.
A change of screen takes 4 to 14 seconds on a 16-thread PC
([speed](GPU-3D.md#speed)): the guest is much slower than the car, so do not judge speed or animations here.

With `--keys` type `up`, `down`, `left`, `right`, `enter`, `back`, `home`, `cw`
or `ccw` in the terminal, and `quit` to stop;
`DIR/run-N/screen.png` is the newest picture. Later runs use `DIR` again.

- Needs a Linux file system for `DIR` (in WSL not `/mnt/c`), about 1.3 GB, and
  `mke2fs`, `debugfs` and `arm-linux-gnueabi-gcc`. Keep `DIR` out of Git.
- Preparation takes about 15 seconds, Home two to three minutes.
- This runs the software in the update. It does not run the update's scripts or
  emulate installing from USB, so what they add later (`/resources`: voice
  recognition and speech data) is absent.
- Only 74.00.333A was tried; another version gives a warning. An update with a
  password (33.00.500A) is refused.

`python3 tests/test_run_firmware.py` tries damaged and hostile made-up updates,
`python3 tests/test_firmware_window.py` the window's local server.

## Run

```sh
python3 scripts/prepare-compositor-lab.py --firmware-root ROOTFS --initrd GALCORE_INITRAMFS --out LAB
python3 scripts/check-compositor.py --qemu QEMU --kernel ZIMAGE --lab LAB --out RESULT
python3 scripts/check-home.py --qemu QEMU --kernel ZIMAGE --lab LAB --out RESULT2
python3 scripts/check-video.py --qemu QEMU --kernel ZIMAGE --lab LAB --out RESULT3
python3 scripts/check-h264.py --qemu QEMU --kernel ZIMAGE --lab LAB --out RESULT4
python3 scripts/check-carplay.py --qemu QEMU --kernel ZIMAGE --lab LAB --out RESULT5
```

`ROOTFS` must keep its symbolic links. `GALCORE_INITRAMFS` is the image from
[the libGAL workload](LIBGAL-WORKLOAD.md). `LAB` holds the whole firmware root:
keep it and the results out of Git. The checks take about one,
eight, five, five and five minutes.

## Result, 23 December 2026

- **Lab page.** Opaque and translucent boxes, a border, a gradient, text and
  the compositor background: 362,550 pixels checked against computed colours,
  0 wrong, largest error 0.75 of 255.
- **HMI start page** (`/jci/gui/index.html`): the original background, status bar
  and clock appear. Nothing was refused by the models.
- **Control.** With the strict 2D subset, Winston and Opera run but the first
  full-screen copy is refused and the check fails, as it must.
- **Against Mesa**, one manual comparison with the same Opera under qemu-user:
  outside text, the HMI start page is identical and a page with rounded corners,
  a rotated border and scaled, rotated, translucent images differs by at most 2
  of 255.

## Home, 23 December 2026

`check-home.py` starts the original drivers, D-Bus, VIM, NativeGUI, service
manager, MMUI and Opera. MMUI goes through IntroAnimation, Disclaimer and
HomeScreen, and the system service reaches `SYSTEM_NormalState`. Keys then open
Applications, Fuel Economy Monitor, FM Radio, the "No Phone Connected" question,
the Compass (no navigation card) and Settings. The check needs MMUI's own report
of each screen, eight different pictures, the red focus in the first three and
no refused GPU command.

- **Control.** Without the IPU refresh model Home does not appear.
- The stand-in intro film no longer decides anything: with these services Home came
  after 95 s of guest time without it and 77 to 102 s with it. With `jciVideoctrl`
  also started at boot and no film, it took over 140 s.
- Before `0025` the driver logged 17 buffer update errors in the same run.
  Before the fix to 3D fills, which have no source to check, Home froze while
  fading in.

Stand-ins and changes, all inside the guest:

- `splashplayer` is a script (`examples/home-film.sh`): no video unit is modelled.
- Keyboard and pointer come from `uinput`; sound cards are `snd-aloop`.
- The service manager uses the caller's own `sm.conf`, cut to 45 services (one,
  `jciVideoctrl`, started only for the film), without its watchdog and board
  resets, on the first of two CPUs. With one CPU the original `ipu_task_thread`
  reads its state before it is written and faults.
- The boot stub passes the i.MX 6Quad chip number, as a boot loader does. Without
  it `/proc/cpuinfo` has revision 0 and the video sink takes another layer. No
  copy of the car's own `/proc/cpuinfo` was at hand to compare.

Left out: Bluetooth (`bds`, phone book, calls), storage and update scripts, Wi-Fi
and voice recognition. `jciPA` and `jciVUI` stop by themselves; with the storage,
USB and update scripts added, one of them killed every process in the guest.
`check-home.py` has no tuner, so the radio screen stays empty there; see [Radio](RADIO.md).

## Video under the HMI, 23 December 2026

`check-video.py` plays `videotestsrc` through the original `mfw_v4lsink` with its
default device, as the CarPlay and Android Auto players use it: 400x240 NV12,
converted to 800x480 UYVY by the modelled converter.

- `jciVideoctrl` switches the display processor to per-pixel alpha. The film is
  then hidden by Home and shows wherever the HMI is transparent.
- The stock `CarPlayUI` screen, opened with the messages MMUI sends, is fully
  transparent. The seven bars have the computed BT.601 colours: 229,136
  pixels checked, 0 wrong, largest error 3.4 of 255, the same in four more guests.
- A half transparent box drawn by a page script lies over the film, as add-ons
  do over CarPlay on the car. Its red is darker than on Home: Winston stores
  colours multiplied by alpha and the display processor multiplies them again.
  That follows the IPU's formula; it was not compared with a car.
- The camera program uses the same video layer until it finds no camera, and is
  then started again. The second one held the layer 10 s later in 16 of 16 guests. A
  film started then gets no buffers (`offset invalid` in the kernel log) and its
  player crashes or shows nothing, so the lab ends that program first. Whether a car
  without a camera signal does the same is not known.
- **Control.** Without `0026` the driver's converter times out and the screen stays black.

`tests/ipu-overlay.c` checks layouts, scaling, colour key, both kinds of alpha
and the refusals alone.

## H.264 on the modelled VPU, 23 December 2026

Patch `0028` (`cmu-vpu-probe`, default off) models the video decoder the way the
original `libvpu` drives it. `check-h264.py` uses the CarPlay player's elements,
`vpudec low-latency=1 frame-plus=1 ! mfw_v4lsink`, with a synthetic stream from a
file in place of the phone.

- **Decoder.** The guest's `vpudec` output for a 400x240 High profile stream has
  the same MD5 as ffmpeg's: 30 of 30 pictures.
- **Screen.** 800x480 bars under the stock CarPlay screen: 229,136 pixels checked, 0 wrong,
  largest error 3.4 of 255, no picture refused.
- **Control.** Without the VPU model `gst-launch` ends with an error and the screen
  stays black.

The model (`src/h264-decoder.h`, `src/vpu-bit.h`) decodes progressive 4:2:0 I and P
pictures, CAVLC and CABAC, 8x8 transform, weighted prediction and up to 16
references. It refuses B pictures, interlace, slice groups and data partitioning
with `CMU VPU refused`. `tests/vpu-bit.c` compares eight streams with ffmpeg's
hashes, drives the registers with a small ring (data cut inside start codes
included), and feeds damaged streams. The streams are synthetic, made by
`scripts/make-h264-fixtures.py`; no phone picture is in the repo.

The firmware that `libvpu` downloads to the VPU is not run. Assumed: version 3.1.1,
buffer count (references + 2), output without reorder delay, 4 ms per picture. Not
tested: long-term references, frame number gaps, and what the VPU shows for a
damaged picture.

## The original CarPlay player, 23 December 2026

`check-carplay.py` sends the film over a local TCP connection to the car's own
receiver and player. `src/carplay-screen.c` is both ends of that connection:

- **Phone's end (new code).** An H.264 file as the frames `libAirPlay.so` reads:
  128-byte header, decoder configuration, then pictures at 30 per second,
  encrypted with AES-CTR and a fixed lab key.
- **Car's end (original code).** It loads carplayd's libraries and calls their
  exports in a session's order. `libAirPlay.so` receives and decrypts,
  `libAirPlaySupport.so` prepares the stream and `libCarPlayPlatformScreen.so`
  plays it with `vpudec` and `mfw_v4lsink`.
- **Permission.** The player refuses every picture until the original `jciVideoctrl`
  allows it. The lab sends the call that MMUI's CarPlay part makes,
  `SelectVideoDevice(4)` on the HMI bus, and `DeselectDevice(4)` to leave.

| Stream | Pictures sent | Screen |
| --- | --- | --- |
| Before the controller allows it (control) | 90 | no film; the receiver asks for a new key frame |
| Allowed | 300, none refused | film, 230,048 pixels checked, 0 wrong, largest error 3.4 of 255 |
| Stopped by the controller while it plays (control) | 300, the rest refused | no film |
| Allowed again | 300, none refused | film, 0 wrong |

Not original here: `carplayd` itself does not run. Pairing, authentication (it needs a
phone and Apple's chip), discovery, the control connection, sound and touch are left
out. The three session members that the picture code reads are filled in by the lab
at offsets read from the library [fw].

### Android Auto

`check-carplay.py --android` does the same with the car's own Android Auto player,
`libaap_vdplayer.so`, called in the order of `aap_service`, with device 5 of the controller.

- The film shows with 0 wrong pixels. After `DeselectDevice(5)` the player refuses the
  rest and no film shows; after `SelectVideoDevice(5)` it shows again.
- Unlike CarPlay's, this player starts allowed. It reads the reverse gear pin when it
  starts and waits for the controller only if the car is in reverse [fw].
- `aap_service` does not run. It holds the session with the phone, which needs Google's
  certificates. The stream enters after its decryption.

`tests/gpu-2d-raster.c` checks the 2D engine alone, including its refusals.

## Implemented

- 2D: what the compositor needs and more, listed in [GPU-3D.md](GPU-3D.md).
- 3D additions: vertically flipped resolve. Unsplit surfaces use the first
  address and the pipe offset for both pipes; the second address may be stale.

Work the 2D core does not know stops with `CMU GPU1 2D raster stopped`.
Rotation and colour conversion in the IPU converter, gamma, the cursor and a YUV
background stop with `CMU IPU convert stopped` or `CMU IPU overlay stopped`.

## Changed in the lab

The compositor file is the stock one except for the input devices and the
background. Winston starts surfaces hidden; on the car MMUI shows them, here the
original `ivi-shell` tool does. Opera aborts without a Wayland keyboard, so the
lab creates one with `uinput`.

## Not proven

- **Much of the HMI.** One screen per menu was opened. Sound was checked only for
  [add-ons](ADDON-LAB.md).
- **CarPlay and Android Auto.** Both players, the decoder and the screen run
  with a lab stream: no phone, no full session, no stream from a real phone.
- **Glyphs** are compared only in the manual Mesa comparison.
- **Chip identity** comes from public GC2000 r5108 and GC320 r5007 tables.
- **Rounding, filter phase and edges** of the 2D core are assumptions.
- **Time.** GPU commands finish at once and 60 Hz is assumed: no speed or tearing.
- **IPU.** Conversions finish at once; the scaler's filter is bilinear by assumption.
  One "Error updating SDC buf" line per start of `jciVideoctrl` or a film remains.

## Sources

etnaviv [rnndb](https://github.com/etnaviv/etna_viv/tree/master/rnndb) for the
2D registers and feature words; the Linux 3.0.35 `drivers/mxc/ipu3` driver for
the IPU. Where these left a choice, the original driver's commands decided it.
