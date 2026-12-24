# Original libGAL CLEAR/BLIT functional probes

Both original-library stages verify all128 pixels and exit0, including cleanup.
An actual modeled DRAW_2D is correlated with the requested destination,
operation, rectangle and12 written pixels. Raw ARGB rows are independently
checked on the host. PPM/PNG files are generated16x8 API surfaces, not HMI.

The result is **passed-captured-setup**: a default-off compatibility preset is
still needed for original0x1324/DESTbit31 setup whose hardware semantics remain
unresolved. Synthetic2D identity/features and partial VG are declared. This
does not validate the physical GPU, FilterBlit warm-up,3D or full native boot.

The strict, warm-up and zero-feature failures are retained beside successes.
The earlier successful pixels with a failing process shutdown are separate.
Final UART/device logs are separated; summaries omit unused ioctl union data.
No firmware or raw serial payloads are included.

[Scope and reproduction](../../../docs/LIBGAL-WORKLOAD.md),
[outcomes and source hashes](summary.json).
