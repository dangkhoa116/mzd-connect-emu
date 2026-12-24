# Coefficient oracle and initialized command captures

[Interpretation and reproduction](../../../docs/FILTER-KERNELS.md).

- `manifest.json`: sanitized coefficient-run identity, three separate modes,
  matching13005 coefficients across85 cases, original dependencies/source
  hashes and two direct-generator cache-collision observations.
- `original.jsonl`: generated numeric coefficient rows from the original
  function,85 records. This is mathematical output, not firmware code. Its
  hash is bound by the manifest; it can serve as a matrix coefficient reference.
- `filter-captures.json`:43 initialized public-API first-kick captures,
  including35 ramp and8 zero/impulse cases. Source/destination backing,
  first-pass geometry and6579 uploaded coefficient slots match their checks.
  Every job remains `unsupported-command`, with zero filter writes.
- `host-checks.json`: six strict C11 ASan/UBSan suites.
- `filter-qtest.json`: nine QEMU checks, including arbitrary upload padding
  recognized without executing/completing the kick.
- `primitive-regression.json`: current-probe original CLEAR/BLIT, full128-pixel
  match and clean exit0, without the historical captured preset.
- `source-boundary.json`: recovered vendor manual identity and bounded
  primary-source search; exact GPU phase/edge/pixel rounding remain unresolved.

Raw UART/ioctl data, command pages, original binaries and the vendor PDF are
excluded. These results do not validate GPU filtered pixels or full native HMI.
