#!/bin/sh
# Opt-in disposable lab workload; never runs a production installer.
case "$1" in
 start)
  mkdir -p /tmp/speedmap /tmp/traffic
  chmod 777 /tmp/speedmap /tmp/traffic
  cp /emu/traffic/cfg /tmp/speedmap/cfg
  if [ -f /emu/traffic/speedmap-memory.lua ]; then
   mkdir -p /data_persist/speedmap
   lua /emu/traffic/speedmap-memory.lua --dir /data_persist/speedmap --run /tmp/speedmap >/tmp/traffic/recorder.log 2>&1 &
   echo $! >/tmp/traffic/recorder.pid
  fi
  if [ -f /emu/traffic/pressure.lua ]; then
   lua /emu/traffic/pressure.lua >/tmp/traffic/pressure.log 2>&1 &
   echo $! >/tmp/traffic/pressure.pid
  fi
  lua /emu/traffic/harness.lua feed >/tmp/traffic/feed.log 2>&1 &
  echo $! >/tmp/traffic/feed.pid
  lua /emu/traffic/speedmapd.lua --db /emu/traffic/speedmap.bin --cfg /tmp/speedmap/cfg --cmd 'cat /tmp/traffic/gps' --tester none >/tmp/traffic/daemon.log 2>&1 &
  echo $! >/tmp/traffic/daemon.pid
  busybox tcpsvd -E 127.0.0.1 8767 lua /emu/traffic/speedmap-cmd.lua --cfg /tmp/speedmap/cfg >/tmp/traffic/http.log 2>&1 &
  echo $! >/tmp/traffic/http.pid
  busybox tcpsvd -E 127.0.0.1 8768 lua /emu/traffic/harness.lua http >/tmp/traffic/telemetry-http.log 2>&1 &
  echo $! >/tmp/traffic/telemetry-http.pid
  echo CMUEMU_TRAFFIC_STARTED
  ;;
 monitor)
  lua /emu/traffic/harness.lua monitor "$2" >/tmp/traffic/monitor.log 2>&1 &
  echo $! >/tmp/traffic/monitor.pid
  /bin/sh /emu/traffic/start.sh frames "$3" >/tmp/traffic/frames.log 2>&1 &
  echo $! >/tmp/traffic/frames.pid
  ;;
 frames)
  previous=0
  for second in 60 120 300 600; do
   sleep "$((second-previous))"
   if kill -STOP "$2"; then
    cp /tmp/software-frame.ppm "/tmp/traffic/frame-$second.ppm"
    kill -CONT "$2"
   fi
   previous=$second
  done
  ;;
 collect)
  if [ -f /emu/traffic/speedmap-memory.lua ]; then
   touch /data_persist/speedmap/disabled
   sleep 6
  fi
  for name in monitor frames telemetry-http; do
   if [ -r "/tmp/traffic/$name.pid" ]; then kill "$(cat "/tmp/traffic/$name.pid")" 2>/dev/null; fi
  done
  sleep 1
  lua /emu/traffic/harness.lua sample
  # Keep kernel warning writes from corrupting encoded artifacts on the UART.
  # The kernel ring and host MCU log remain intact; this changes export only.
  CONSOLE_LEVEL=$(cut -f1 /proc/sys/kernel/printk)
  dmesg -n 1
  echo CMUEMU_TRAFFIC_SAMPLES_BEGIN
  cat /tmp/traffic/samples.jsonl
  echo CMUEMU_TRAFFIC_SAMPLES_END
  echo CMUEMU_TRAFFIC_TELEMETRY_BEGIN
  cat /tmp/traffic/telemetry.jsonl
  echo CMUEMU_TRAFFIC_TELEMETRY_END
  for frame in /tmp/traffic/frame-*.ppm; do
   [ -f "$frame" ] || continue
   label=$(basename "$frame" .ppm)
   echo "CMUEMU_TRAFFIC_FRAME_BEGIN $label"
   gzip -c "$frame" | busybox base64
   echo "CMUEMU_TRAFFIC_FRAME_END $label"
  done
  echo CMUEMU_TRAFFIC_LOG_BEGIN
  cat /tmp/traffic/daemon.log /tmp/traffic/monitor.log /tmp/traffic/feed.log
  cat /tmp/speedmap/hmi.log
  echo CMUEMU_TRAFFIC_LOG_END
  if [ -f /emu/traffic/speedmap-memory.lua ]; then
   echo CMUEMU_MEMORY_RECORDER_BEGIN
   cat /data_persist/speedmap/memory.jsonl.* /data_persist/speedmap/memory.jsonl 2>/dev/null
   echo CMUEMU_MEMORY_RECORDER_END
   echo CMUEMU_MEMORY_STATUS_BEGIN
   cat /tmp/speedmap/memory-status.json
   echo CMUEMU_MEMORY_STATUS_END
   echo CMUEMU_MEMORY_PRESSURE_BEGIN
   cat /tmp/traffic/pressure-result.json /tmp/traffic/recorder.log /tmp/traffic/pressure.log 2>/dev/null
   echo CMUEMU_MEMORY_PRESSURE_END
  fi
  echo CMUEMU_TRAFFIC_COLLECTED
  dmesg -n "$CONSOLE_LEVEL"
  ;;
 stop)
  for name in daemon feed http; do
   if [ -r "/tmp/traffic/$name.pid" ]; then kill "$(cat "/tmp/traffic/$name.pid")" 2>/dev/null; fi
  done
  ;;
 *) exit 64 ;;
esac
