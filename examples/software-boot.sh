#!/busybox sh
export PATH=/bin:/sbin:/usr/bin:/usr/sbin LD_LIBRARY_PATH=/lib:/
/busybox mount -t devtmpfs devtmpfs /dev
exec </dev/console >/dev/console 2>&1
/busybox mount -t proc proc /proc
/busybox mount -t sysfs sysfs /sys
/busybox sh /emu-modules || exit 1
/busybox sleep 2
/busybox mount -t ext4 "$(/busybox findfs UUID=@ROOT_UUID@)" /newroot || exit 1
/busybox mkdir -p /newroot/dev /newroot/proc /newroot/sys || exit 1
for name in dev proc sys; do /busybox mount --bind /$name /newroot/$name || exit 1; done
/busybox mount -t tmpfs -o size=192m tmpfs /newroot/tmp || exit 1
if /busybox grep -q ' cmu_state=1\( \|$\)' /proc/cmdline; then
 /busybox mkdir -p /newroot/tmp/cmu-state /newroot/tmp/mnt/data /newroot/tmp/mnt/data_persist
 state=$(/busybox findfs LABEL=CMUSTATE) || exit 1
 if /busybox grep -q ' cmu_discard=1\( \|$\)' /proc/cmdline &&
    /busybox test "$(/busybox cat /sys/class/block/${state##*/}/queue/discard_max_bytes)" -gt 0; then
  /busybox mount -t ext4 -o discard "$state" /newroot/tmp/cmu-state ||
   /busybox mount -t ext4 "$state" /newroot/tmp/cmu-state || exit 1
 else
  /busybox mount -t ext4 "$state" /newroot/tmp/cmu-state || exit 1
 fi
 for name in data data_persist; do
  /busybox test -d "/newroot/tmp/cmu-state/$name" || exit 1
  /busybox mount --bind "/newroot/tmp/cmu-state/$name" "/newroot/tmp/mnt/$name" || exit 1
 done
 /busybox echo CMUEMU_PERSISTENT_STATE_MOUNTED
fi
/busybox mkdir -p /newroot/tmp/runtime
/busybox mount -t ext4 -o ro,noload "$(/busybox findfs UUID=@RUNTIME_UUID@)" /newroot/tmp/runtime || exit 1
for name in virt-services libwlxs-software.so shm-pattern input-devices sm-minimal.conf component-fault.so display-service splashplayer seconds; do
 /busybox cp /emu-$name /newroot/tmp/$name || exit 1
done
/busybox insmod /emu-mazda-gpio.ko || exit 1
 if /busybox test -f /emu-lab-nvram.ko; then /busybox insmod /emu-lab-nvram.ko || exit 1; fi
if /busybox test -f /emu-mazda-vip.ko; then
 /busybox insmod /emu-mazda-vip.ko || exit 1
 for name in vip-service audio-adapter.conf; do
  /busybox cp "/emu-$name" "/newroot/tmp/$name" || exit 1
 done
 /busybox sleep 2
 /busybox insmod /emu-mazda-hda-mic.ko || exit 1
fi
for name in libjciuiasystem-intro-fix.so startup-diagnostics agent-control agent-input usb-ready lab-location lab-epoch lab-network lab-vehicle lab-display lab-vbs-query lab-suspend lab-audio-focus.lua lab-audio-pcm lab-audio-mixer lab-nvram-persist lab-lighting-readback lab-lighting-compat.so lab-input-trace.so lab-vip-keyboard lab-beep-trace.so lab-traffic-beep lab-traffic-beep.lua lab-beep-output lab-beep-focus.lua lab-hud-client lab-hud-settings lab-hud-navigation lab-audioplayer-trace.so lab-audioplayer-probe.lua; do
 if /busybox test -f "/emu-$name"; then /busybox cp "/emu-$name" "/newroot/tmp/$name"; fi
done
export LD_LIBRARY_PATH=/lib:/:/usr/lib:/jci/lib
if /busybox test -f /emu-reflash-virt.ini; then
 /busybox cat /emu-reflash-virt.ini >/newroot/jci/reflash/um_app.ini || exit 1
 /busybox echo CMUEMU_UPDATE_FLASH_GEOMETRY_ADAPTER
fi
if /busybox grep -q ' cmu_pid1_reboot=1\( \|$\)' /proc/cmdline; then
 # Original SYSTEM_HSRM_BoardReset signals PID 1 with SIGTERM. The original
 # init translates that into a reboot; Linux PID 1 ignores the default action.
 # A background child plus wait lets ash run the trap while services are live.
 cmu_firmware_reboot() {
  trap '' TERM
  /busybox echo CMUEMU_PLATFORM_REBOOT_REQUEST pid1_sigterm
  /busybox sync || { /busybox echo CMUEMU_PLATFORM_REBOOT_SYNC_FAILED; exit 1; }
  if /busybox test -f /newroot/tmp/usb-signals.log; then
   /busybox grep 'kill(1,' /newroot/tmp/usb-signals.log | /busybox tail -n 4
  fi
  /busybox reboot -f
  /busybox echo CMUEMU_PLATFORM_REBOOT_FAILED
  exit 1
 }
 trap cmu_firmware_reboot TERM
 /busybox echo CMUEMU_PID1_REBOOT_ADAPTER_READY
 /busybox chroot /newroot /bin/sh /tmp/virt-services </dev/console &
 wait "$!"
else
 /busybox chroot /newroot /bin/sh /tmp/virt-services
fi
cmu_service_rc=$?
/busybox echo CMUEMU_VIRT_SERVICES_EXIT "$cmu_service_rc"
if [ "$cmu_service_rc" -ne 0 ]; then
 /busybox tail -n 80 /newroot/tmp/sm.log /newroot/tmp/smevents.log /newroot/tmp/sm-syslog.log /newroot/tmp/opera.log /newroot/tmp/usb-signals.log /newroot/tmp/usb-strace.log
fi
/busybox echo CMUEMU_VIRT_SERVICES_DONE
/busybox poweroff -f
while :; do /busybox sleep 60; done
