# Contributing

- **Never commit** firmware, files taken from it, fonts, maps, keys, vehicle logs or
  third-party apps. Keep them in the ignored `local/` and `runs/`.
- Original programs run unmodified. When a lab needs a stand-in, say so in its document.
- A model refuses what it does not know. It never reports success for unknown work.
- Show the check that fails without your change and passes with it.
- Run `bash scripts/run-tests.sh`. For guest changes also run the matching
  `scripts/check-*.py` with your firmware and give the numbers.
- A new QEMU patch gets the next number, is off by default and has a line in
  [patches/README.md](patches/README.md).
- Keep documents short.
