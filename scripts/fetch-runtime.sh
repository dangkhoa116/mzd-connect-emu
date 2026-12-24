#!/usr/bin/env bash
# Rootless package download/extraction; package maintainer scripts are not run.
set -euo pipefail
repo_dir=$(cd "$(dirname "$0")/.." && pwd)
cache_dir="$repo_dir/local/debian"
mkdir -p "$cache_dir/lists/partial" "$cache_dir/archives/partial" "$cache_dir/empty" "$repo_dir/local/mesa-root"
touch "$cache_dir/status"
printf '%s\n' 'deb [arch=armel signed-by=/usr/share/keyrings/debian-archive-keyring.gpg] https://archive.debian.org/debian bullseye main' > "$cache_dir/sources.list"
cat > "$cache_dir/apt.conf" <<EOF
Dir::Etc::parts "$cache_dir/empty";
Dir::Etc::sourcelist "$cache_dir/sources.list";
Dir::Etc::sourceparts "$cache_dir/empty";
Dir::State::lists "$cache_dir/lists";
Dir::State::status "$cache_dir/status";
Dir::Cache::archives "$cache_dir/archives";
APT::Architecture "armel";
APT::Architectures { "armel"; };
APT::Sandbox::User "$(id -un)";
Acquire::Check-Valid-Until "false";
EOF
apt-get -c "$cache_dir/apt.conf" update
apt-get -c "$cache_dir/apt.conf" --download-only -y --no-install-recommends install libc6 libegl1 libegl-mesa0 libgl1-mesa-dri libgles2 libwayland-client0 libwayland-egl1
for package in "$cache_dir"/archives/*.deb; do
 dpkg-deb -x "$package" "$repo_dir/local/mesa-root"
done
printf '%s\n' 'Runtime extracted. Set CMU_MESA_ROOT to local/mesa-root, then run scripts/prepare.py.'
