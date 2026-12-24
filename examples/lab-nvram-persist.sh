#!/bin/sh
# SPDX-License-Identifier: MIT
# Fixed lab lighting key; saves only in this guest's private persistent disk.
file=/data_persist/cmu-lab/lighting
key=/sys/class/nvram/nv-config/keys/lvds_bright_mode
mkdir -p /data_persist/cmu-lab || exit 1
if [ -f "$file" ]; then
    saved=$(cat "$file")
    case "$saved" in auto|day|night) printf '%s' "$saved" >"$key" || exit 1 ;; *) exit 1 ;; esac
fi
echo CMU_LAB_LIGHTING_NVRAM_READY
remaining=$(cat /tmp/seconds)
while [ "$remaining" -gt 0 ]; do
    value=$(cat "$key") || exit 1
    case "$value" in auto|day|night) ;; *) exit 1 ;; esac
    saved=$(cat "$file" 2>/dev/null)
    if [ "$saved" != "$value" ]; then
        printf '%s\n' "$value" >"$file.new" && mv "$file.new" "$file" || exit 1
    fi
    sleep 1
    remaining=$((remaining-1))
done
