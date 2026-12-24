#!/usr/bin/env bash
set -euo pipefail
repo_dir=$(cd "$(dirname "$0")/.." && pwd)
output=${1:-"$repo_dir/build/heap-sampler.so"}
mkdir -p "$(dirname "$output")"
"${ARM_CC:-arm-linux-gnueabi-gcc}" -marm -nostdlib -shared -fPIC -O2 \
 "$repo_dir/src/heap-sampler.c" -o "$output"
printf 'Built optional ARM allocator sampler: %s\n' "$output"
