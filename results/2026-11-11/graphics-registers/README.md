# Documented walker fields and filter decoding

Current results supersede the earlier captured-preset requirement; older
`libgal-workload/` reports are preserved unchanged as historical evidence.
See [analysis and limits](../../../docs/FILTER-BLIT.md).

- `original-libgal.json`: original CLEAR/BLIT via direct public constructor,
  no captured preset, all128 ARGB pixels matched, process exit0. The normal
  wrapper's first VR kick is decoded and remains unsupported with0 pixels.
- `clear.ppm`, `blit.ppm`: exact16x8 generated readbacks; not HMI screenshots.
- `host-checks.json`: six C11 ASan/UBSan suites, including decode-only filter.
- `vg-checks.json`, `ipu-checks.json`, `filter-checks.json`:15,19 and8 QEMU
  checks respectively; command transcripts excluded.
- `source-check.json`: hash/count from a separate private read-only source
  snapshot;17 nonzero bytes, no memory contents included.
- `sources.json`: pinned register definitions and original library identity.

Synthetic identity/features, partial VG, restricted CPU2D and generic event
controls remain diagnostic inputs. No firmware binaries, raw UART/ioctl union
data, command-page dumps or full GPU/physical timing claims are included.
