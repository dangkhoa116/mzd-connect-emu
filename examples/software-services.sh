#!/bin/sh
# Generic-kernel software graphics path; original init_cmu is not PID 1.
ulimit -c 0
if [ -f /tmp/agent-control ] || [ -f /tmp/usb-ready ]; then
 /usr/sbin/udevd --daemon >/tmp/udev.log 2>&1 || exit 1
fi
if [ -f /tmp/libjciuiasystem-intro-fix.so ]; then
 cp /tmp/libjciuiasystem-intro-fix.so /jci/mmui/uia/libjciuiasystem.so || exit 1
 echo CMUEMU_INTRO_RACE_FIX_ENABLED
fi
/tmp/input-devices >/tmp/input.log 2>&1 &
sleep 2
if [ -f /tmp/agent-control ] || [ -f /tmp/usb-ready ]; then
 /usr/sbin/udevadm settle --timeout=5 >>/tmp/udev.log 2>&1 || exit 1
fi
cat /tmp/input.log
for event in /sys/class/input/event*; do
    name=$(cat "$event/device/name")
    case "$name" in
        'CMU emulator keyboard')
            ln -s "$(basename "$event")" /dev/input/keyboard0
            ln -s "$(basename "$event")" /dev/input/filtered-keyboard0 ;;
        'CMU emulator mouse') ln -s "$(basename "$event")" /dev/input/emu-mouse ;;
        'CMU compositor pointer') ln -s "$(basename "$event")" /dev/input/emu-pointer ;;
    esac
done
mkdir -p /tmp/wayland /tmp/plugins
chmod 700 /tmp/wayland
export XDG_RUNTIME_DIR=/tmp/wayland
for name in /usr/lib/libwlxs-*.so; do ln -s "$name" /tmp/plugins/; done
cp /tmp/libwlxs-software.so /tmp/plugins/
plugins='ivi, software, xkb'
if [ -f /tmp/agent-control ] || [ -f /tmp/usb-ready ]; then
 plugins="$plugins, udev"
 # Use the stock parser's numbered input entries. A comma-separated input
 # string is a single pathname in this Winston build. Exclude these devices
 # from udev's later discovery to avoid duplicate registration.
 printf 'input.0 = /dev/input/keyboard0\ninput.1 = /dev/input/emu-pointer\nignore-evdev.0 = /dev/input/keyboard0\nignore-evdev.1 = /dev/input/emu-mouse\nignore-evdev.2 = /dev/input/emu-pointer\n' >/tmp/compositor.conf
else
 printf 'input = /dev/input/keyboard0, /dev/input/emu-mouse\n' >/tmp/compositor.conf
fi
printf 'plugin = %s\nxkbmap = /usr/share/wayland/evdev-pc105-us.xkm\n' "$plugins" >>/tmp/compositor.conf
export WL_COMPOSITOR_CONFIG=/tmp/compositor.conf
export MAZDA_SOFTWARE_FRAME=/tmp/software-frame.ppm
LD_PRELOAD=/tmp/component-fault.so /usr/bin/winston -l 7 -S /tmp/plugins >/tmp/winston.log 2>&1 &
compositor=$!
sleep 3
busybox grep '^SOFTWARE_OUTPUT_READY ' /tmp/winston.log
ls -l /tmp/wayland
/tmp/shm-pattern /tmp/wayland/wayland-0 >/tmp/client.log 2>&1 &
client=$!
i=0
while [ "$i" -lt 15 ]; do
    if busybox grep -q '^SOFTWARE_CLIENT_FRAME_OK$' /tmp/client.log; then
        kill -STOP "$compositor"
        cp /tmp/software-frame.ppm /tmp/retained.ppm
        break
    fi
    sleep 1
    i=$((i+1))
done
cat /tmp/client.log
md5sum /tmp/retained.ppm
cat /proc/$compositor/status
if [ -f /tmp/retained.ppm ]; then
    echo CMUEMU_FRAME_GZIP_BASE64_BEGIN
    gzip -c /tmp/retained.ppm | busybox base64
    echo CMUEMU_FRAME_GZIP_BASE64_END
fi
kill -CONT "$compositor"
mkdir -p /tmp/var/run/dbus /tmp/var/lib/dbus /tmp/var/log /tmp/mnt/data /tmp/mnt/data_persist /dev/shm
mount -t tmpfs -o mode=1777,nosuid,nodev tmpfs /dev/shm
cp /jci/integration/config-mfg-bak/passwd /config-mfg/passwd
chown cmu /tmp/mnt/data /tmp/mnt/data_persist

busybox ifconfig lo 127.0.0.1 up
busybox syslogd -s 0 -O /tmp/sm-syslog.log
/usr/bin/dbus start
. /tmp/dbus.env
if [ -f /tmp/lab-nvram-persist ]; then
 /bin/sh /tmp/lab-nvram-persist >/tmp/lab-nvram.log 2>&1 &
 sleep 1
 busybox grep -q CMU_LAB_LIGHTING_NVRAM_READY /tmp/lab-nvram.log || { cat /tmp/lab-nvram.log; exit 1; }
fi
if [ -x /tmp/lab-suspend ] && [ ! -c /dev/rtc0 ]; then
 rtc_device=$(cat /sys/class/rtc/rtc0/dev) || exit 1
 case "$rtc_device" in ''|*[!0-9:]*) exit 1 ;; esac
 mknod /dev/rtc0 c "${rtc_device%:*}" "${rtc_device#*:}" || exit 1
 chmod 600 /dev/rtc0 || exit 1
fi
if [ -f /tmp/lab-vehicle ]; then
 /usr/bin/dbus-monitor --address unix:path=/tmp/dbus_service_socket \
  "type='signal',interface='com.jci.vbs.settings',member='HECIlluminationStatus'" \
  "type='signal',interface='com.jci.vbs.settings',member='RevLampResp'" \
  >/tmp/lab-vbs-signals.log 2>&1 &
 lab_vbs_monitor=$!
 sleep 1
 kill -0 "$lab_vbs_monitor" || { cat /tmp/lab-vbs-signals.log; exit 1; }
fi
if [ -f /tmp/lab-network ]; then
 busybox ifconfig eth0 10.0.2.15 netmask 255.255.255.0 up || exit 1
 echo CMUEMU_LAB_NETWORK_FIXTURE_ONLY
fi
if [ -x /tmp/lab-location ]; then
 /tmp/lab-location "$(cat /tmp/lab-epoch)" >/tmp/lab-location.log 2>&1 &
 sleep 1
 cat /tmp/lab-location.log
 busybox grep -q CMUEMU_LAB_LOCATION_READY /tmp/lab-location.log || exit 1
fi


/tmp/display-service >/tmp/display.log 2>&1 &
sleep 1
cat /tmp/display.log
if [ -f /tmp/vip-service ]; then
 /tmp/vip-service --tau-state connected >/tmp/vip.log 2>&1 &
 vip=$!
 /jci/vim/vim_app >/tmp/vim.log 2>&1 &
 vim=$!
 attempts=0
 while ! busybox grep -Eq '^(VIP_HELLO_ACKED|MCU_HELLO_ACKED)$' /tmp/vip.log; do
  if ! kill -0 "$vip" || ! kill -0 "$vim" || [ "$attempts" -ge 10 ]; then
   cat /tmp/vip.log /tmp/vim.log
   echo CMUEMU_VIP_HANDSHAKE_FAILED
   exit 1
  fi
  sleep 1
  attempts=$((attempts+1))
 done
 busybox grep -E '^(VIP_HELLO_ACKED|MCU_HELLO_ACKED)$' /tmp/vip.log
 echo CMUEMU_VIP_HANDSHAKE_OK
 if [ -f /tmp/lab-vip-keyboard ]; then
  attempts=0
  while :; do
   count=0
   vip_keyboard_event=
   for event in /sys/class/input/event*; do
    [ "$(cat "$event/device/name")" != 'Virtual Keyboard' ] || {
     count=$((count+1)); vip_keyboard_event=$(basename "$event")
    }
   done
   [ "$count" -le 1 ] || { echo CMUEMU_VIP_KEYBOARD_AMBIGUOUS; exit 1; }
   if [ "$count" -eq 1 ]; then
    ln -s "$vip_keyboard_event" /dev/input/cmu-vip-keyboard || exit 1
    printf 'ORIGINAL_VIM_KEYBOARD_READY event=%s\n' "$vip_keyboard_event" >/tmp/lab-input-routing.log
    break
   fi
   [ "$attempts" -lt 10 ] || { echo CMUEMU_VIP_KEYBOARD_MISSING; exit 1; }
   sleep 1; attempts=$((attempts+1))
  done
 fi
 /bin/sh /jci/am/audioconfigupdate.sh >/tmp/audio-config.log 2>&1 || exit 1
 cat /data/asound.conf >/tmp/mazda-asound-stock.conf || exit 1
 cat /tmp/mazda-asound-stock.conf /tmp/audio-adapter.conf >/tmp/mazda-asound.conf || exit 1
 ln -sf /tmp/mazda-asound.conf /data/asound.conf
 for card in 0 1; do
  /usr/bin/amixer -c "$card" sset Master 100% unmute >>/tmp/audio-config.log 2>&1 || exit 1
  /usr/bin/amixer -c "$card" sset Capture cap >>/tmp/audio-config.log 2>&1 || exit 1
 done
 /usr/bin/amixer -c 0 sset 'MIC Level' 100% >>/tmp/audio-config.log 2>&1 || exit 1
 /usr/bin/amixer -c 1 sset Capture 100% >>/tmp/audio-config.log 2>&1 || exit 1
 if [ -x /tmp/lab-audio-mixer ]; then
  /tmp/lab-audio-mixer prepare >/tmp/lab-audio-mixer.log 2>&1 || { cat /tmp/lab-audio-mixer.log; exit 1; }
 fi
 if [ -x /tmp/lab-beep-output ]; then
  /tmp/lab-beep-output >/tmp/lab-beep-output.log 2>&1 &
  sleep 1
  busybox grep -q '^LAB_BEEP_OUTPUT_READY ' /tmp/lab-beep-output.log || { cat /tmp/lab-beep-output.log; exit 1; }
 fi
 cat /proc/asound/cards
fi
cp /usr/bin/splashplayer /tmp/splashplayer-vendor
cp /tmp/splashplayer /usr/bin/splashplayer
/jci/nativegui/svcjcinativeguictrl >/tmp/nativegui.log 2>&1 &
nativegui=$!
sm_preload=
[ ! -f /tmp/lab-lighting-compat.so ] || sm_preload=/tmp/lab-lighting-compat.so
[ ! -f /tmp/lab-input-trace.so ] || sm_preload="$sm_preload /tmp/lab-input-trace.so"
[ ! -f /tmp/lab-beep-trace.so ] || sm_preload="$sm_preload /tmp/lab-beep-trace.so"
[ ! -f /tmp/lab-audioplayer-trace.so ] || sm_preload="$sm_preload /tmp/lab-audioplayer-trace.so"
LD_PRELOAD="$sm_preload" /jci/sm/sm -f /tmp/sm-minimal.conf -e /tmp/smevents.log >/tmp/sm.log 2>&1 &
sm_pid=$!
if [ -f /tmp/usb-ready ] && [ -f /tmp/startup-diagnostics ]; then
 /usr/bin/strace -f -e trace=kill,tgkill,reboot -o /tmp/usb-signals.log -p "$sm_pid" >/tmp/usb-strace.log 2>&1 &
fi
mkdir -p /tmp/opera-home
cp -a /jci/opera/opera_home/. /tmp/opera-home/
printf '{"file_format_version":"1.0.0","ICD":{"library_path":"/tmp/runtime/usr/lib/arm-linux-gnueabi/libEGL_mesa.so.0"}}' >/tmp/mesa.json
export WAYLAND_DISPLAY=wayland-0 EGL_PLATFORM=wayland LIBGL_ALWAYS_SOFTWARE=1 GALLIUM_DRIVER=llvmpipe LP_NUM_THREADS=1
export LIBGL_DRIVERS_PATH=/tmp/runtime/usr/lib/arm-linux-gnueabi/dri
export __EGL_VENDOR_LIBRARY_FILENAMES=/tmp/mesa.json
export OPERA_HOME=/tmp/opera-home OPERA_DIR=/jci/opera/opera_dir FREETYPE_FONT_SET=YES OPERA_FONTS=/jci/fonts
export WAYLAND_IVI_SURFACE_ID=2
if [ -r /emu/traffic/start.sh ]; then /bin/sh /emu/traffic/start.sh start || exit 1; fi
LD_LIBRARY_PATH=/tmp/runtime/lib/arm-linux-gnueabi:/tmp/runtime/usr/lib/arm-linux-gnueabi:/jci/lib:/jci/opera/3rdpartylibs/freetype:/usr/lib/imx-mm/audio-codec:/usr/lib/imx-mm/parser:/usr/lib:/lib /tmp/runtime/lib/arm-linux-gnueabi/ld-linux.so.3 /jci/opera/opera -u /jci/gui/index.html >/tmp/opera.log 2>&1 &
opera=$!
if [ -r /emu/traffic/start.sh ]; then /bin/sh /emu/traffic/start.sh monitor "$opera" "$compositor"; fi
if [ -f /tmp/agent-control ]; then
 export CMU_AGENT_OPERA_PID="$opera" CMU_AGENT_COMPOSITOR_PID="$compositor" CMU_AGENT_SM_PID="$sm_pid"
 agent_console=/dev/console
 if busybox grep -q ' cmu_agent_virtio=1\( \|$\)' /proc/cmdline; then
  agent_console=
  for port in /sys/class/virtio-ports/*; do
   [ "$(cat "$port/name" 2>/dev/null)" = cmu.agent ] || continue
   agent_console="/dev/$(basename "$port")"
  done
  [ -n "$agent_console" ] && [ -c "$agent_console" ] || exit 1
 fi
 exec 3<>"$agent_console" || exit 1
 /bin/sh /tmp/agent-control <&3 >&3 2>&1 &
 agent_control=$!
 exec 3>&-
fi
if [ -n "$agent_control" ]; then
 remaining=$(cat /tmp/seconds)
 opera_exit_reported=
 while [ "$remaining" -gt 0 ]; do
  if [ -z "$opera_exit_reported" ] && ! kill -0 "$opera" 2>/dev/null; then
   wait "$opera"
   echo "CMUEMU_OPERA_EXIT_CODE $?"
   opera_exit_reported=1
  fi
  sleep 1
  remaining=$((remaining-1))
 done
 kill "$agent_control" 2>/dev/null
else
 sleep "$(cat /tmp/seconds)"
fi
if [ -r /emu/traffic/start.sh ]; then /bin/sh /emu/traffic/start.sh collect; fi
echo CMUEMU_OPERA_LOG_BEGIN
busybox tail -n 100 /tmp/opera.log
echo CMUEMU_OPERA_LOG_END
if kill -0 "$opera"; then echo CMUEMU_OPERA_ALIVE; cat /proc/$opera/status; fi
if kill -0 "$compositor"; then
 kill -STOP "$compositor"
 echo CMUEMU_UI_FRAME_BEGIN
 gzip -c /tmp/software-frame.ppm | busybox base64
 echo CMUEMU_UI_FRAME_END
 kill -CONT "$compositor"
fi
echo CMUEMU_SM_EVENTS_BEGIN
cat /tmp/sm.log /tmp/smevents.log
echo CMUEMU_SM_EVENTS_END
busybox tail -n 130 /tmp/sm-syslog.log
echo CMUEMU_STARTUP_LOG_BEGIN
busybox grep -E 'NormalState|Standby|Still waiting|Tau is|ShowDisclaimer|HomeScreen|IntroAnimation|OnFinishIntro|HMIReady|Health check response counter|assert|Assertion|semaphore|SMDB' /tmp/sm-syslog.log | busybox tail -n 140
echo CMUEMU_STARTUP_LOG_END
if [ -f /tmp/vip.log ]; then busybox tail -n 30 /tmp/vip.log; fi
if [ -f /tmp/vim.log ]; then busybox tail -n 20 /tmp/vim.log; fi
busybox tail -n 25 /tmp/nativegui.log
cat /tmp/display.log
cat /proc/meminfo
ps
for pid in $(busybox pidof sm_svclauncher); do cat /proc/$pid/status; done
if [ -f /tmp/startup-diagnostics ]; then /bin/sh /tmp/startup-diagnostics; fi
if [ -r /emu/traffic/start.sh ]; then /bin/sh /emu/traffic/start.sh stop; fi
kill "$compositor" "$client" "$opera" 2>/dev/null
