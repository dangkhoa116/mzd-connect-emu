# Installed Traffic Alert: synthetic LDS and isolated HTTPS

This opt-in lab supplies input to an add-on already installed through the
[original USB workflow](USB-INSTALL.md). It does not replace its daemon, CGI,
JavaScript or updater. Keep the successful installed state; use an offline
clone for these tests. Firmware, map outputs, credentials and raw logs stay
outside Git. This is an application behavior test, not GPS receiver, Wi-Fi
radio, pairing, native Wi-Fi settings or physical CMU validation.

The [2026-11-12 native validation](../results/2026-11-12/traffic-lab/) covers
successful HTTPS update, map retention under failures, GPS loss/recovery,
overspeed/camera UI and firmware reboot with the installed map retained.

## Preparation

Use Linux/WSL and the firmware/Mesa/base image inputs from
[SOFTWARE-SYSTEM.md](SOFTWARE-SYSTEM.md). Build the current software kernel,
which includes `CONFIG_VIRTIO_NET=y`. Keep the old kernel/package available;
external modules must use a build tree matching the new package exactly.

The minimal QEMU build normally omits user networking. Install `libslirp-dev`
and build into a separate directory:

```sh
CMU_QEMU_BUILD="$PRIVATE/qemu-net" scripts/build-qemu.sh --enable-slirp
python3 scripts/prepare-traffic-lab.py \
  --source-state "$INSTALLED_STATE" --state "$PRIVATE/lab-state" \
  --fixture "$PRIVATE/fixture"
```

The preparer holds the source state lock while cloning it. It writes a small
invented SPDMAP1 road, private Basic-auth credentials, a private HTTPS server
certificate and an explicit app-owned CA configuration **only to the clone**.
It neither executes an installer nor edits app code. It requires `debugfs`
and `openssl`; choose fresh output directories. Preserve the clone's original
root backing path/hash. It is not interchangeable with a rebuilt base image.

Add `--lab-network --lab-location-epoch EPOCH` to the existing
`prepare-software-system.py` command, alongside its vehicle/USB/control options.
Use `lab_epoch` from preparation output, captured after certificate creation.
Use a fresh guest output directory. The epoch must be 2025..2036 and the
selected service subset must not already own the LDS/time bus names. The
adapter fails on ownership collisions. The profile records both opt-ins.

```sh
python skills/mzd-usb-install-test/scripts/native-usb-session.py \
  --profile "$PRIVATE/lab-guest/guest.json" --state-dir "$PRIVATE/lab-state" \
  --qemu "$PRIVATE/qemu-net/qemu-system-arm" \
  --lab-fixture "$PRIVATE/fixture" --runs "$PRIVATE/runs" --seconds 3600
```

Keep stdin open. The driver starts a TLS server on an ephemeral **127.0.0.1**
port and passes that port to the owned QEMU. SLIRP uses `restrict=on` with one
guest forward, `10.0.2.100:8443` to that loopback port. An on-demand fixed
Python stream bridge opens one host socket per guest connection. A persistent
socket chardev is unsuitable here: it connects before the guest boots and
cannot represent the updater's separate TLS connections reliably. Guest Ethernet is
`10.0.2.15/24`, without a default route. No guest inbound/control listener is
exposed to the host network. No production update endpoint is contacted.

## Input and observations

The LDS adapter owns a deliberately small D-Bus contract:

- `com.jci.lds.data.GetPosition`: accuracy, UTC, latitude, longitude, altitude,
  heading, velocity and DOPs in the installed daemon's expected types/order.
- LDS control `ReadControl(0|1)` and `GetReadStatus_sync`: start/stop reading.
- `com.jci.time.GetDatetimeComponents`: synchronized UTC and zero offsets for
  the updater's clock correction. This is not the complete firmware time API.

The default daemon still invokes its original tester and `dbus-send`; it is
not started with `--cmd` or `--tester none`. GPS fixes change once per second;
all reads with the same UTC see the same position. This matters because the
consumer detects moving coordinates with a constant clock and changes its
stale-fix policy. Mode changes advance the synthetic GPS generation to avoid
a same-UTC position jump. The separate time-service UTC stays monotonic.

Driver JSON lines extend the USB skill's operations:

```json
{"op":"gps_mode","mode":"normal"}
{"op":"gps_mode","mode":"fast"}
{"op":"gps_mode","mode":"lost"}
{"op":"gps_mode","mode":"frozen"}
{"op":"network_link","up":false}
{"op":"network_link","up":true}
{"op":"fixture","mode":"bad_hash","version":20261114}
{"op":"fixture","mode":"ok","version":20261113}
{"op":"ota_check"}
{"op":"log","source":"lab"}
```

Normal/fast supply 60/85 km/h. Lost returns invalid UTC zero; frozen holds a
valid fix indefinitely. Allow the daemon's stale threshold and polling time
before observing loss. Recover to normal and inspect fresh data plus the real
framebuffer. `native_gps_mode`, `native_network_link`, `native_ota_check` and
`native_log(source="lab")` expose the same fixed controls through MCP. ACKs
are explicitly not pass assertions. Lab logs contain coordinates: retain
them privately and publish only selected speed/fix/road/status observations.
`scripts/collect-traffic-lab.py --run PRIVATE_SESSION --out NEW.json` collects
those fields and raw snapshot hashes without coordinates, camera keys,
non-synthetic road names, credentials or raw updater logs. Review the output
before publishing; copy only explicitly selected native screenshots.

Use the actual Applications → Traffic Alert → Map update → Check now button
for the UI path. `ota_check` invokes that same installed loopback CGI endpoint
for repeated failure cases. It never calls the updater script directly.
Fixture modes are `ok`, `auth` (401), `closed` (403), `limit` (429), `bad_hash`,
`slow` and `truncate`. Even/odd server versions have 60/50 km/h road limits,
so the new database can be observed in the daemon after replacement.

Require actual updater state, installed version, map SHA and new daemon data.
Check success, up-to-date, bad SHA, authorization refusal, link loss/recovery
and interrupted download retention. The real curl must verify TLS with the
fixture CA; no `-k`, protocol downgrade or global Linux clock change is used.
The shipped updater may correct curl's 1970 clock using the lab time service.
On failure, confirm the previous map hash/version still survives. Finally stop
the owned guest, audit app bytes against the supplied kit and preserve the
original installed state. A passing synthetic fixture is not production-server
or physical flash/power-loss certification.
