#!/usr/bin/env bash
set -euo pipefail
repo_dir=$(cd "$(dirname "$0")/.." && pwd)
mkdir -p "$repo_dir/build"
if [[ -n "${WAYLAND_INCLUDE:-}" ]]; then
 cc -O2 -Wall -I"$WAYLAND_INCLUDE" "$repo_dir/src/bridge.c" -Wl,-l:libwayland-server.so.0 -o "$repo_dir/build/bridge"
else
 read -r -a wayland_flags <<< "$(pkg-config --cflags --libs wayland-server)"
 cc -O2 -Wall "$repo_dir/src/bridge.c" "${wayland_flags[@]}" -o "$repo_dir/build/bridge"
fi
