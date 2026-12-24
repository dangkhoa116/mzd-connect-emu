#!/bin/sh
# SPDX-License-Identifier: MIT
# Fixed readback from original consumers, not values mirrored by the injector.
for method in GetCarSpeed GetPrkBrkActv GetGearPos GetBrkPedalDepressedStatus GetIgnitionStatus; do
    echo "VBS_QUERY $method"
    if [ "$method" = GetCarSpeed ]; then
        /usr/bin/dbus-send --address=unix:path=/tmp/dbus_service_socket --print-reply --reply-timeout=1000 --type=method_call --dest=com.jci.vbs.bcm /com/jci/vbs/bcm com.jci.vbs.bcm.GetCarSpeed uint32:0
    else
        /usr/bin/dbus-send --address=unix:path=/tmp/dbus_service_socket --print-reply --reply-timeout=1000 --type=method_call --dest=com.jci.vbs.bcm /com/jci/vbs/bcm "com.jci.vbs.bcm.$method"
    fi
done
# This firmware implements the value reply for selector 1. Selectors 2/3
# only log; their zero output arguments are not illumination/reverse state.
for type in 1; do
    echo "HEC_QUERY $type"
    /usr/bin/dbus-send --address=unix:path=/tmp/dbus_service_socket --print-reply --reply-timeout=1000 --type=method_call --dest=com.jci.vbs.settings /com/jci/vbs/settings com.jci.vbs.settings.GetHECIlluminationStatus "byte:$type" uint32:0
done
echo SETTINGS_QUERY GetRevLampResp
/usr/bin/dbus-send --address=unix:path=/tmp/dbus_service_socket --print-reply --reply-timeout=1000 --type=method_call --dest=com.jci.vbs.settings /com/jci/vbs/settings com.jci.vbs.settings.GetRevLampResp
echo GPIO_QUERY CAN_Day_Mode
cat /sys/class/gpio/CAN_Day_Mode/value
for key in DisplayDayNight DisplayDayNight_VBS; do
    echo DISPLAY_QUERY "$key"
    actions=64
    [ "$key" != DisplayDayNight_VBS ] || actions=65536
    /usr/bin/dbus-send --address=unix:path=/tmp/dbus_hmi_socket --print-reply --reply-timeout=1000 --type=method_call --dest=com.jci.settings /com/jci/settings com.jci.settings.Get_Settings_S16 string:com/jci/blm/settings string:Display "string:$key" uint32:0 "uint32:$actions"
done
/tmp/lab-lighting-readback
[ ! -f /tmp/lab-lighting-compat.log ] || cat /tmp/lab-lighting-compat.log
[ ! -f /tmp/lab-input-trace.log ] || cat /tmp/lab-input-trace.log
[ ! -f /tmp/lab-input-routing.log ] || cat /tmp/lab-input-routing.log
[ ! -x /tmp/lab-audio-mixer ] || /tmp/lab-audio-mixer status
[ ! -f /tmp/lab-beep-trace.log ] || cat /tmp/lab-beep-trace.log
[ ! -f /tmp/lab-beep-output.log ] || cat /tmp/lab-beep-output.log
busybox grep '^ORIGINAL_MCU_BEEP ' /tmp/vip.log || :
[ ! -f /tmp/lab-beep-probe.log ] || cat /tmp/lab-beep-probe.log
if [ -x /tmp/lab-beep-output ]; then
 busybox grep -iE 'beep|AUDIOSETTINGS|focus|Navi' /tmp/sm-syslog.log | busybox tail -n 80
fi
