#!/bin/sh
set -e
mkdir -p /tmp/speedmap /tmp/emu
cp /emu/cfg /tmp/emu/cfg
busybox ifconfig lo 127.0.0.1 up
uname -a
lua -v
lua /emu/daemon-harness.lua feed >/tmp/emu/feed.log 2>&1 &
echo $! >/tmp/emu/feeder.pid
lua /emu/speedmapd.lua --db /emu/speedmap.bin --cfg /tmp/emu/cfg --cmd 'cat /tmp/emu/gps' --tester none >/tmp/emu/daemon.log 2>&1 &
echo $! >/tmp/emu/daemon.pid
busybox tcpsvd -E 127.0.0.1 8767 lua /emu/speedmap-cmd.lua --cfg /tmp/emu/cfg >/tmp/emu/http.log 2>&1 &
echo $! >/tmp/emu/http.pid
lua /emu/daemon-harness.lua monitor
kill "$(cat /tmp/emu/daemon.pid)" "$(cat /tmp/emu/feeder.pid)" "$(cat /tmp/emu/http.pid)"
lua /emu/daemon-module.lua
echo CMUEMU_DAEMON_DONE
