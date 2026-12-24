#!/bin/bash
# Every test that needs no firmware: Python unit tests, C model tests, syntax.
set -u
cd "$(dirname "$0")/.."
out=$(mktemp -d); trap 'rm -rf "$out"' EXIT
export PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 out
fail=0
one() { # name command...
    name=$1; shift
    if timeout 300 "$@" >"$out/$name.log" 2>&1; then echo "ok   $name"; else echo "FAIL $name"; tail -25 "$out/$name.log"; return 1; fi
}
model() { gcc -O1 -w -Isrc -o "$out/$1" "tests/$1.c" -lm && "$out/$1" tests/fixtures/h264; }
export -f one model
{
    for t in tests/test_*.py; do n=$(basename "$t" .py); echo "one $n python3 -m unittest tests.$n"; done
    for t in gpu-2d gpu-2d-raster gpu-3d gpu-fe gpu-filter gpu-filter-approx gpu-filter-copy \
             gpu-mmu gpu-vg ipu-overlay ipu-scanout mcu-can mcu-can-live camera tuner vpu-bit; do echo "one $t bash -c 'model $t'"; done
} | xargs -P "$(nproc | awk '{print ($1 > 6) ? 6 : $1}')" -d '\n' -I{} bash -c '{}' || fail=1
for s in scripts/*.sh examples/*.sh; do bash -n "$s" || fail=1; done
[ $fail = 0 ] && echo "All tests passed" || echo "Some tests failed"
exit $fail
