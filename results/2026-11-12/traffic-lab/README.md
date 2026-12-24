# Installed Traffic Alert GPS / HTTPS update validation

The unchanged USB-installed **Traffic Alert 1.5.2** ran in the original ARM
Opera/MMUI software-system guest. Synthetic input reached its default LDS
D-Bus command; updates used its installed CGI, updater and curl/mbedTLS binary.
The successful original installed state was preserved. Only an offline clone
received the invented map, private fixture credentials and explicit test CA.
No production server or physical car was used.

[Reproduction and controls](../../../docs/TRAFFIC-LAB.md) ·
[USB test skill](../../../skills/mzd-usb-install-test/SKILL.md) ·
[Metadata](metadata.json) · [Selected observations](observations.json) ·
[Stopped-state audit](installed-audit.json) · [Fixture requests](fixture-requests.json).

| Case | Actual observation |
| --- | --- |
| Default LDS GPS | 60 km/h, valid fix, invented road limit 60 and camera ahead; no `--cmd` or tester override |
| Successful update from native Check now button | `updated/ok`, database 20261112 → 20261113; restarted daemon reads new limit 50 |
| TLS / wrong Linux clock | curl/mbedTLS first rejects future certificate; original updater obtains synchronized UTC through time D-Bus and retries with its clock preload; verification remains enabled |
| Same version | `uptodate/ok`; map unchanged |
| Wrong unpacked SHA | `error/hash-mismatch`; map unchanged |
| HTTP 401 / 403 / 429 | `error/auth`, `error/closed`, `error/limit`; map unchanged |
| Ethernet carrier down | Actual carrier 0; `offline/offline`; GPS/road matching continues using saved map |
| Truncated gzip download | `error/download-failed`; map unchanged |
| Link restored | Carrier 1, next manual check returns `uptodate/ok` |
| Frozen valid fix | Unchanged GPS timestamp/position becomes `gps.ok=false` after the stale threshold |
| Invalid GPS time | `gps.ok=false`, widget shows waiting for GPS |
| GPS recovery / overspeed | Valid 85 km/h, `over=true`, red native widget and camera warning against new 50 limit |
| Firmware SafeReboot | One QMP RESET and two distinct kernel boot IDs in the same QEMU session; new daemon reads database 20261113 and identical installed map SHA |
| Manual-only after reboot | Updater waits for Check now; no update status until a new manual request, which succeeds as up-to-date |

The initial synthetic map SHA is
`40ddfbf0ddb2e39dd3967e86e658ef2a5634e7582cf5f3cdbbba825229b0290a`.
After the successful update, **every captured failure and recovery** retains
`8e9fed5082799645e38db3f6a8a9b8e93d7a64aa4740c29e41b567c1ab2d7f26`
and version 20261113. The server payload includes a deterministic 1 MiB ignored
tail to make transfer truncation observable; this is a fixture, not map data
for use on a vehicle. Seven installed program/runtime files match the supplied
ZIP byte-for-byte. The audit also confirms no disabled/installing marker.

The successful session is `048b41a5beaa4bdfb5eabf36e7e4f21f`. Its kernel is
`6.1.176-cmu-soft`, with built-in virtio networking; QEMU 10.0.13 uses libslirp
4.7.0. Network access is restricted to one on-demand stream bridge to a private
loopback HTTPS fixture. All 17 captured route observations have no default
route. The source baseline, kernel, initramfs, QEMU and generated helper hashes
are retained in metadata. Guest/profile images, private keys, auth config,
firmware and raw GPS/updater logs are not published.

During development, continuous synthetic coordinates within the same UTC
second triggered the daemon's receiver-clock fallback and invalidated the
first frozen-fix experiment. The final adapter publishes consistent 1 Hz
fixes and advances a synthetic generation at mode changes. The final run
passes frozen/invalid/recovery cases. A persistent socket guest forward also
timed out; it was replaced by a per-connection bridge. The selected successful
session uses the corrected implementations. A snapshot immediately after
reboot lacks app data while the original boot hook is still starting; later
fresh data and framebuffer establish retention. An in-flight control request
was invalidated by the new kernel boot, then readiness was observed again.

Validation: 18 native control/storage/USB tests and 3 fixture/privacy tests
pass. MCP protocol validation exposes 19 tools; its labelled double and the
actual empty ARM QMP smoke pass. The updated skill validates. Those checks are
separate from the live firmware observations above.

This validates application behavior with synthetic inputs. It does not
emulate Wi-Fi silicon, SSID scanning/pairing or original Wi-Fi settings, GPS
hardware, the complete LDS/time API, original MCU execution, Vivante rendering,
physical flash/power-loss safety or spoken/audio output. The guest uses the
documented generic kernel, software graphics, synthetic VIP and PID1 reboot
adapter; it is not a complete physical CMU emulation.

![Native updater completed](ota-success.png)

![Updated map remains after firmware reset](map-after-reboot.png)

![Native 85 km/h overspeed and camera warning](gps-overspeed-camera.png)

![Native loss of GPS](gps-no-fix.png)
