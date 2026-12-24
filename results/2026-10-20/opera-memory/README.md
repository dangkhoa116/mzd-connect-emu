# Original ARM Opera and JCI GUI memory results

All routes use map-derived **synthetic GPS**, not a recorded QL13 drive. The application was 1.3.9 (`f0c50be`); original Opera SHA256 and workload hashes are in the JSON metadata. llvmpipe software rendering is not Vivante. Original GUI JavaScript runs against an external mock MMUI backend; native C MMUI is not ready.

| Workload | Result | Feed updates | Maximum telemetry gap | JavaScript errors |
| --- | --- | ---: | ---: | ---: |
| llvmpipe, widget, layout/Home/CarPlay-context cycling, repeated warnings, 11 min | PASS | 628 / 522 required | 4.3 s | 0 |
| llvmpipe, original JCI HomeScreen + widget, repeated warnings/layout changes, 6 min | PASS | at least 309 / 283 required | 7.8 s overall; 4.0 s after warmup | 0 |
| softpipe, glow disabled, context cycling, 11 min | FAIL: feed throughput | 470 at completion | 9.3 s | 0 |

| Allocator measurement window | Allocated-byte change | Anonymous-resident change |
| --- | ---: | ---: |
| Widget replay, after 180 s warmup, 8 min | +1.28 MiB | +1.29 MiB |
| Original JCI GUI + widget, after 90 s warmup, 4.5 min | +0.68 MiB | +2.33 MiB |

These small positive changes **do not establish an unbounded leak**, and do not establish its absence. Allocator values fluctuate with warning/layout phases and caches. The sampler covers Opera's exported allocator plus dependent allocations, not isolated JavaScript heap or every direct mapping. Anonymous host memory also includes QEMU/JIT. PSS changed as concurrent diagnostics shared/unshared libraries, so no PSS-based leak attribution or comparative CPU percentage is made.

Widget replay script nodes stayed at 3–4, threads at 11, and descriptors at 8–9 after warmup. Original-GUI values are recorded separately in its JSON. No raw firmware, fonts, maps, vehicle logs or binaries are included.

![Traffic Alert warning over original JCI HomeScreen](warning-on-original-home.png)

This is an actual capture from the original ARM Opera engine: original JCI GUI JavaScript, mock MMUI backend, repeated synthetic camera warning, unchanged glow and slow badge blink. Black text and numeric distance are visible. The backend provenance is in `backend-provenance.json`; its source is external, not bundled.

`variants.json` also records failed font and `--noHWAccel` experiments. `native-mmui-probes.json` distinguishes original C service failures from the working GUI JavaScript/backend simulation. See [method and reproduction](../../../docs/MEMORY.md).
