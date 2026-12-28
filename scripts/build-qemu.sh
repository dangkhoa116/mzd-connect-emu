#!/usr/bin/env bash
# Native host build. Firmware is never needed at build time.
set -euo pipefail
repo_dir=$(cd "$(dirname "$0")/.." && pwd)
source_dir=${CMU_QEMU_SOURCE:-"$repo_dir/local/qemu-src"}
build_dir=${CMU_QEMU_BUILD:-"$repo_dir/local/qemu-build"}
if [[ ! -d "$source_dir/.git" ]]; then
 git clone --depth 1 --branch v10.0.13 https://github.com/qemu/qemu.git "$source_dir"
fi
if [[ $(git -C "$source_dir" rev-parse HEAD) != 98f88efe8f07067667b8d9b1a5ce9551d34036c1 ]]; then
 printf '%s\n' 'Expected upstream QEMU v10.0.13 commit; select a matching source tree.' >&2
 exit 1
fi
python3 "$repo_dir/scripts/apply-qemu-patches.py" --source "$source_dir"
mkdir -p "$build_dir"
cd "$build_dir"
optional=()
if pkg-config --exists 'liburing >= 0.3'; then
 optional+=(--enable-linux-io-uring)
fi
"$source_dir/configure" --target-list=arm-softmmu --without-default-features \
 --enable-fdt --enable-pixman --enable-slirp --enable-lto -Doptimization=3 --disable-docs --disable-werror --disable-tools --disable-user "${optional[@]}" "$@"
ninja -j "${CMU_BUILD_JOBS:-4}" qemu-system-arm
if pkg-config --exists epoxy; then
 cc -O3 -shared -fPIC "$repo_dir/src/ipu-gl.c" -o cmu-ipu-gl.so.tmp $(pkg-config --cflags --libs epoxy)
 mv -f cmu-ipu-gl.so.tmp cmu-ipu-gl.so
fi
printf 'Built: %s/qemu-system-arm\n' "$build_dir"
