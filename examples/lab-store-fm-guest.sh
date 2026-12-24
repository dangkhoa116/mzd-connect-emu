#!/bin/sh
# SPDX-License-Identifier: MIT
# Runs only inside the disposable diagnostic profile.
set -eu
export PATH=/bin:/sbin:/usr/bin:/usr/sbin
export RT_ROOT=/tmp/store-fm
export RT_DEBUG=1
base="$RT_ROOT/data_persist/radio-toggle"
watcher="$base/radio-toggle.sh"
log=/tmp/store-fm-watcher.log

http() {
    busybox wget -T 3 -O - "http://127.0.0.1:17323/cgi-bin/$1?cb=cb741" 2>&1 || true
    echo
}

case "$1" in
    setup)
        [ -x /tmp/lab-audio-mixer ] && [ -S /tmp/dbus_service_socket ]
        mkdir -p "$base"
        cp /tmp/store-fm-watcher "$watcher"
        cp /tmp/store-fm-handler "$base/radio-toggle-handler.sh"
        chmod 755 "$base"/*.sh
        uid=$(id -u cmu 2>/dev/null || echo 0)
        gid=$(id -g cmu 2>/dev/null || echo 0)
        # Some guest images alias cmu to root. Keep the non-root Store path.
        [ "$uid" != 0 ] || uid=65534
        [ "$gid" != 0 ] || gid=65534
        chown -R "$uid:$gid" "$RT_ROOT"
        echo "Watcher uid=$uid gid=$gid"
        chmod 755 /tmp/store-fm-user
        /tmp/store-fm-user </dev/null >"$log" 2>&1 &
        busybox usleep 250000
        cat "$log"
        ;;
    state|off|on)
        http "$1"
        ;;
    FM|USB|BTA|CPMedia)
        [ ! -f /tmp/store-fm-client.pid ]
        rm -f /tmp/store-fm-stop /tmp/store-fm-pcm.log
        /usr/bin/lua /tmp/store-fm-focus.lua "$1" </dev/null >/tmp/store-fm-client.log 2>&1 &
        echo "$!" >/tmp/store-fm-client.pid
        ;;
    source-stop)
        pid=$(cat /tmp/store-fm-client.pid)
        touch /tmp/store-fm-stop
        for attempt in 1 2 3 4 5 6 7 8; do
            if [ ! -r "/proc/$pid/cmdline" ] || ! tr '\000' ' ' <"/proc/$pid/cmdline" | grep -q '/tmp/store-fm-focus.lua'; then
                rm -f /tmp/store-fm-client.pid
                exit 0
            fi
            busybox usleep 250000
        done
        exit 1
        ;;
    logs)
        echo '=== source ==='
        cat /tmp/store-fm-client.log 2>/dev/null || true
        echo '=== pcm ==='
        cat /tmp/store-fm-pcm.log 2>/dev/null || true
        echo '=== watcher ==='
        tail -n 80 "$log"
        ;;
esac
