#!/bin/sh
# SPDX-License-Identifier: MIT
# Bounded HMI feed-boundary test. Original installed app/firmware bytes stay intact.
set -u
work=/tmp/cmu-lab-traffic-beep
run=/tmp/speedmap
fail() { echo "TRAFFIC_BEEP_REFUSED $*" >&2; exit 1; }
[ "$#" -eq 0 ] || fail arguments
[ "$(/usr/bin/openssl dgst -sha256 /data_persist/speedmap/hmi/speedmap.js | busybox sed -n 's/^.*= //p')" = a19c8a689350e8541d3a9443dbf20b30943e5badd0eabc42c8633e20bd5948f9 ] || fail app_identity
busybox grep -q '^voice=off$' /data_persist/speedmap/cfg || fail release_beep_policy
busybox grep -q '^SAY=none$' /data_persist/speedmap/say.cfg || fail raw_player_must_be_disabled
[ -f "$run/data.json" ] && [ -f "$run/data.js" ] || fail feed_missing
producer=$(cat "$run/speedmapd.pid") || fail producer_pid
case "$producer" in ''|*[!0-9]*) fail producer_pid ;; esac
[ "$producer" -gt 1 ] && busybox grep -Fq '/data_persist/speedmap/speedmapd.lua' "/proc/$producer/cmdline" || fail producer_identity
busybox grep -q '^State:.*[Tt]' "/proc/$producer/status" && fail producer_already_stopped
mkdir "$work" || fail concurrent_probe
paused=0
restore=0
probe=
cleanup() {
 [ -z "$probe" ] || { kill -TERM "$probe" 2>/dev/null; wait "$probe" 2>/dev/null; }
 if [ "$paused" -eq 1 ]; then
  if [ "$restore" -eq 1 ]; then
   restored=1
   for name in data.json data.js; do
    cat "$work/$name" >"$run/$name.new" && chmod 644 "$run/$name.new" && mv "$run/$name.new" "$run/$name" && busybox cmp -s "$work/$name" "$run/$name" || restored=0
   done
   [ "$restored" -eq 1 ] && echo TRAFFIC_BEEP_FEED_RESTORED || echo TRAFFIC_BEEP_RESTORE_FAILED >&2
  fi
  kill -CONT "$producer"
  echo TRAFFIC_BEEP_PRODUCER_RESUMED
 fi
 rm -f "$work/data.json" "$work/data.js"
 rmdir "$work"
}
trap cleanup EXIT
trap 'exit 143' TERM HUP INT
kill -STOP "$producer" || fail producer_pause
paused=1
cat "$run/data.json" >"$work/data.json" && cat "$run/data.js" >"$work/data.js" || fail backup
restore=1
busybox timeout -t 45 /usr/bin/lua /tmp/lab-traffic-beep.lua &
probe=$!
result=0
wait "$probe" || result=$?
probe=
exit "$result"
