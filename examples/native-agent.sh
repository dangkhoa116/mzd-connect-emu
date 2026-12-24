#!/bin/sh
# SPDX-License-Identifier: MIT
# Opt-in guest control over the already-isolated QEMU serial console.
# No eval, arbitrary shell commands, filenames, or network listener.
export LC_ALL=C
reply=/tmp/cmu-agent-reply
error=/tmp/cmu-agent-error
frozen=
trap '[ -z "$frozen" ] || kill -CONT "$frozen" 2>/dev/null' EXIT
trap 'exit 143' TERM HUP INT
printf 'CMUEMU_AGENT_BOOT %s\n' "$(cat /proc/sys/kernel/random/boot_id)"
printf 'CMUEMU_AGENT_READY 1\n'
while IFS=' ' read -r id op a b c extra; do
    case "$id" in ''|*[!a-zA-Z0-9]*) continue ;; esac
    [ "${#id}" -le 32 ] || continue
    : >"$reply"; : >"$error"
    rc=0
    case "$op" in
        audioplayer_probe)
            [ -f /tmp/lab-audioplayer-probe.lua ] && [ -z "$extra" ] || rc=2
            case "$c" in '') ;; media) [ -x /tmp/lab-audio-mixer ] && [ "$b" = fixture ] || rc=2 ;; *) rc=2 ;; esac
            if [ "$rc" -eq 0 ]; then
                if [ "$c" = media ]; then
                    /usr/bin/lua /tmp/lab-audio-focus.lua --audioplayer-pcm "$a" "$b" >"$reply" 2>"$error" || rc=$?
                else
                    /usr/bin/lua /tmp/lab-audioplayer-probe.lua "$a" "${b:-fixture}" >"$reply" 2>"$error" || rc=$?
                fi
            fi
            ;;
        audio_focus_probe)
            case "$a" in ''|generic) ;; stock) [ -x /tmp/lab-audio-mixer ] || rc=2 ;; traffic_beep) [ -f /tmp/lab-traffic-beep ] || rc=2 ;; beep) [ -x /tmp/lab-beep-output ] || rc=2 ;; *) rc=2 ;; esac
            [ -f /tmp/lab-vehicle ] && [ -z "$b$c$extra" ] || rc=2
            if [ "$rc" -eq 0 ]; then
                if [ "$a" = beep ]; then
                    /usr/bin/lua /tmp/lab-audio-focus.lua --beep-pcm >"$reply" 2>"$error" || rc=$?
                    cat "$reply" "$error" >/tmp/lab-beep-probe.log
                elif [ "$a" = traffic_beep ]; then
                    /bin/sh /tmp/lab-traffic-beep >"$reply" 2>"$error" || rc=$?
                elif [ "$a" = stock ]; then
                    /usr/bin/lua /tmp/lab-audio-focus.lua --stock-pcm >"$reply" 2>"$error" || rc=$?
                elif [ -f /tmp/lab-audio-pcm ]; then
                    /usr/bin/lua /tmp/lab-audio-focus.lua --pcm >"$reply" 2>"$error" || rc=$?
                else
                    /usr/bin/lua /tmp/lab-audio-focus.lua >"$reply" 2>"$error" || rc=$?
                fi
            fi
            ;;
        vip_button)
            case "$a" in enter|back|home) ;; *) rc=2 ;; esac
            [ -f /tmp/lab-vehicle ] && [ -z "$b$c$extra" ] || rc=2
            if [ "$rc" -eq 0 ]; then
                /tmp/vip-service --send "switch_$a" 1 >"$reply" 2>"$error" || rc=$?
                busybox usleep 400000
                /tmp/vip-service --send "switch_$a" 0 >>"$reply" 2>>"$error" || rc=$?
            fi
            ;;
        display_setting)
            case "$a" in auto) value=1 ;; day) value=2 ;; night) value=3 ;; *) rc=2 ;; esac
            [ -f /tmp/lab-vehicle ] && [ -z "$b$c$extra" ] || rc=2
            if [ "$rc" -eq 0 ]; then
                /usr/bin/dbus-send --address=unix:path=/tmp/dbus_hmi_socket --print-reply --reply-timeout=3000 --type=method_call --dest=com.jci.settings /com/jci/settings com.jci.settings.Set_Settings_S16 string:com/jci/blm/settings string:Display string:DisplayDayNight "int16:$value" uint32:0 uint32:67 >"$reply" 2>"$error" || rc=$?
                if [ "$rc" -eq 0 ] && ! busybox tail -n 1 "$reply" | busybox grep -qx '   uint32 100'; then
                    echo 'Original settings rejected the display request' >"$error"; rc=1
                fi
            fi
            ;;
        suspend_cycle)
            case "$a" in freeze|mem) ;; *) rc=2 ;; esac
            case "$b" in 3|4|5|6|7|8|9|10) ;; *) rc=2 ;; esac
            [ -x /tmp/lab-suspend ] && [ -z "$c$extra" ] || rc=2
            if [ "$rc" -eq 0 ]; then
                /tmp/lab-display blank >"$reply" 2>"$error" || rc=$?
                if [ "$rc" -eq 0 ]; then /tmp/lab-suspend "$a" "$b" >>"$reply" 2>>"$error" || rc=$?; fi
                /tmp/lab-display normal >>"$reply" 2>>"$error" || rc=$?
            fi
            ;;
        vehicle_event)
            [ -f /tmp/lab-vehicle ] && [ -z "$c$extra" ] || rc=2
            if [ "$rc" -eq 0 ]; then /tmp/vip-service --send "$a" "$b" >"$reply" 2>"$error" || rc=$?; fi
            ;;
        display_mode)
            case "$a" in normal|blank|status) ;; *) rc=2 ;; esac
            [ -x /tmp/lab-display ] && [ -z "$b$c$extra" ] || rc=2
            if [ "$rc" -eq 0 ]; then /tmp/lab-display "$a" >"$reply" 2>"$error" || rc=$?; fi
            ;;
        vehicle_status)
            [ -f /tmp/lab-vehicle ] && [ -z "$a$b$c$extra" ] || rc=2
            if [ "$rc" -eq 0 ]; then
                for path in /tmp/vip.log /tmp/display.log; do
                    echo "FILE $path" >>"$reply"
                    if [ "$path" = /tmp/vip.log ]; then
                        busybox grep '^LAB_VIP_' "$path" | busybox tail -n 80 >>"$reply"
                    else
                        busybox tail -n 80 "$path" >>"$reply" 2>/dev/null
                    fi
                done
                echo VBS_SIGNAL_OBSERVATIONS >>"$reply"
                busybox tail -n 120 /tmp/lab-vbs-signals.log >>"$reply" 2>/dev/null
                /bin/sh /tmp/lab-vbs-query >>"$reply" 2>>"$reply"
                for path in /sys/power/state /sys/power/mem_sleep /sys/power/suspend_stats/success /sys/power/suspend_stats/fail; do
                    [ -f "$path" ] || continue
                    echo "POWER_QUERY $path" >>"$reply"; cat "$path" >>"$reply"
                done
                busybox dmesg | busybox grep -E 'PM:|rtc-pl031|suspend' | busybox tail -n 40 >>"$reply"
            fi
            ;;
        traffic_sound_test)
            [ -f /tmp/lab-vehicle ] && [ -z "$a$b$c$extra" ] || rc=2
            if [ "$rc" -eq 0 ]; then
                busybox wget -T 5 -q -O "$reply" 'http://127.0.0.1:8767/say?test' 2>"$error" || rc=$?
            fi
            ;;
        hud)
            [ -x /tmp/lab-hud-client ] && [ -z "$a$b$c$extra" ] || rc=2
            if [ "$rc" -eq 0 ]; then
                printf '{"snapshot":' >"$reply"
                if [ -f /tmp/lab-hud-wire.json ]; then cat /tmp/lab-hud-wire.json >>"$reply";
                else echo '{"schema":1,"source":"original-vim-vip","events":[]}' >>"$reply"; fi
                clock_ms=$(busybox awk '{printf "%.0f", $1 * 1000}' /proc/uptime)
                printf ',"clock_ms":%s}\n' "$clock_ms" >>"$reply"
            fi
            ;;
        hud_probe)
            [ -x /tmp/lab-hud-client ] && [ -z "$b$c$extra" ] || rc=2
            case "$a" in right|left|long|clear|mismatch|status|unicode|roundabout|invalid_sync|sign|display_only|text_only|partial|destination|uturn_left|uturn_right|straight) ;; *) rc=2 ;; esac
            if [ "$rc" -eq 0 ]; then
                /tmp/lab-hud-client "$a" >"$reply" 2>"$error" || rc=$?
                [ "$rc" -eq 0 ] || cat "$reply" >>"$error"
            fi
            ;;
        hud_diagnostics)
            [ -x /tmp/lab-hud-navigation ] && [ -z "$a$b$c$extra" ] || rc=2
            if [ "$rc" -eq 0 ]; then
                echo HUD_SETTINGS_SERVICE_DIAGNOSTICS >"$reply"
                cat /tmp/dbus.env >>"$reply"
                HUD_NAV_DEBUG=1 /usr/bin/strace -f -s 160 -o /tmp/lab-hud-settings.strace /tmp/lab-hud-navigation status >>"$reply" 2>>"$reply"
                busybox tail -n 140 /tmp/lab-hud-settings.strace >>"$reply"
                busybox grep -iE 'settings|dbus.*(error|fail|connect)' /tmp/sm-syslog.log | busybox tail -n 160 >>"$reply"
                busybox tail -n 40 /tmp/sm.log >>"$reply"
                echo HUD_SETTINGS_IPC >>"$reply"
                busybox netstat -ant >>"$reply" 2>>"$reply"
                busybox id >>"$reply"
                busybox ls -l /tmp/dbus* /dev/mqueue >>"$reply" 2>>"$reply"
            fi
            ;;
        hud_settings)
            [ -x /tmp/lab-hud-settings ] && [ -z "$c$extra" ] || rc=2
            case "$a:$b" in status:|reset:|display:on|display:off|navigation:on|navigation:off|brightness_mode:auto|brightness_mode:manual) ;;
                height:*|calibration:*|brightness:*|rotation:*|variant:*) [ -n "$b" ] || rc=2 ;; *) rc=2 ;; esac
            if [ "$rc" -eq 0 ]; then
                if [ "$a" = status ] || [ "$a" = reset ]; then
                    /bin/sh /tmp/lab-hud-settings "$a" >"$reply" 2>"$error" || rc=$?
                else
                    /bin/sh /tmp/lab-hud-settings "$a" "$b" >"$reply" 2>"$error" || rc=$?
                fi
                [ "$rc" -eq 0 ] || cat "$reply" >>"$error"
            fi
            ;;
        gps_mode)
            case "$a" in 0|1|2|3) ;; *) rc=2 ;; esac
            [ -f /tmp/lab-epoch ] && [ -z "$b$c$extra" ] || rc=2
            if [ "$rc" -eq 0 ]; then
                echo "$a" >/tmp/cmu-lab-gps-mode.new && mv /tmp/cmu-lab-gps-mode.new /tmp/cmu-lab-gps-mode
                echo LAB_GPS_MODE_REQUESTED >"$reply"
            fi
            ;;
        ota_check)
            [ -f /tmp/lab-network ] && [ -z "$a$b$c$extra" ] || rc=2
            if [ "$rc" -eq 0 ]; then
                busybox wget -q -O "$reply" http://127.0.0.1:8767/update 2>"$error" || rc=$?
            fi
            ;;
        lab)
            [ -f /tmp/lab-network ] && [ -z "$a$b$c$extra" ] || rc=2
            if [ "$rc" -eq 0 ]; then
                for path in /tmp/lab-location.log /tmp/cmu-lab-gps-mode /tmp/speedmap/data.json /tmp/speedmap/update.json /tmp/speedmap/update.log /data_persist/speedmap/version /sys/class/net/eth0/carrier /proc/net/route; do
                    [ -f "$path" ] || continue
                    echo "FILE $path" >>"$reply"
                    busybox tail -n 20 "$path" >>"$reply"
                done
                echo MAP_SHA256 >>"$reply"
                OPENSSL_CONF=/dev/null openssl dgst -sha256 /data_persist/speedmap/speedmap.bin >>"$reply" 2>/dev/null
            fi
            ;;
        safe_reboot)
            [ -z "$a$b$c$extra" ] || rc=2
            if [ "$rc" -eq 0 ]; then
                /usr/bin/dbus-send --address=unix:path=/tmp/dbus_service_socket --print-reply --reply-timeout=5000 \
                    --type=method_call --dest=com.jci.blm.system /com/jci/blm/system \
                    com.jci.blmsystem.Interface.SafeReboot >"$reply" 2>"$error" || rc=$?
            fi
            ;;
        sync)
            [ -z "$a$b$c$extra" ] || rc=2
            if [ "$rc" -eq 0 ]; then busybox sync && echo CMUEMU_SYNC_COMPLETED >"$reply" || rc=1; fi
            ;;
        status)
            if kill -0 "$CMU_AGENT_OPERA_PID" 2>/dev/null; then echo OPERA_ALIVE=1; else echo OPERA_ALIVE=0; fi >"$reply"
            if kill -0 "$CMU_AGENT_COMPOSITOR_PID" 2>/dev/null; then echo COMPOSITOR_ALIVE=1; else echo COMPOSITOR_ALIVE=0; fi >>"$reply"
            if kill -0 "$CMU_AGENT_SM_PID" 2>/dev/null; then echo SM_ALIVE=1; else echo SM_ALIVE=0; fi >>"$reply"
            echo SERVICE_EVENTS_BEGIN >>"$reply"
            busybox tail -n 100 /tmp/smevents.log >>"$reply" 2>/dev/null
            echo SERVICE_EVENTS_END >>"$reply"
            busybox grep -E '^(MemTotal|MemAvailable|MemFree):' /proc/meminfo >>"$reply"
            busybox sed -n 's/^VmRSS:[[:space:]]*\([0-9]*\) kB/RSS_OPERA_KIB=\1/p' "/proc/$CMU_AGENT_OPERA_PID/status" >>"$reply" 2>/dev/null
            busybox sed -n 's/^VmRSS:[[:space:]]*\([0-9]*\) kB/RSS_COMPOSITOR_KIB=\1/p' "/proc/$CMU_AGENT_COMPOSITOR_PID/status" >>"$reply" 2>/dev/null
            busybox sed -n 's/^VmRSS:[[:space:]]*\([0-9]*\) kB/RSS_SM_KIB=\1/p' "/proc/$CMU_AGENT_SM_PID/status" >>"$reply" 2>/dev/null
            ;;
        frame)
            if kill -STOP "$CMU_AGENT_COMPOSITOR_PID" 2>"$error"; then
                frozen=$CMU_AGENT_COMPOSITOR_PID
                cp /tmp/software-frame.ppm /tmp/cmu-agent-frame.ppm 2>"$error" || rc=1
                kill -CONT "$CMU_AGENT_COMPOSITOR_PID" 2>>"$error" || rc=1
                frozen=
                if [ "$rc" -eq 0 ]; then gzip -c /tmp/cmu-agent-frame.ppm >"$reply" 2>"$error" || rc=1; fi
            else rc=1; fi
            ;;
        key)
            case "$a" in ''|*[!0-9]*) rc=2 ;; esac
            [ -z "$b$c$extra" ] || rc=2
            if [ "$rc" -eq 0 ]; then /tmp/agent-input key "$a" >"$reply" 2>"$error" || rc=$?; fi
            ;;
        pointer)
            [ -z "$extra" ] || rc=2
            if [ "$rc" -eq 0 ]; then /tmp/agent-input pointer "$a" "$b" "$c" >"$reply" 2>"$error" || rc=$?; fi
            ;;
        logs)
            busybox tail -n 100 /tmp/opera.log /tmp/sm.log /tmp/nativegui.log /tmp/winston.log >"$reply" 2>"$error" || rc=1
            printf '\nNATIVE_PROCESS_IDS opera=%s compositor=%s sm=%s\n' "$CMU_AGENT_OPERA_PID" "$CMU_AGENT_COMPOSITOR_PID" "$CMU_AGENT_SM_PID" >>"$reply"
            busybox ps >>"$reply"
            busybox ls -l /tmp/runtime/lib/arm-linux-gnueabi/ld-linux.so.3 /tmp/opera-home/opera.ini >>"$reply" 2>>"$error"
            ;;
        usb_status)
            [ -z "$a$b$c$extra" ] || rc=2
            if [ "$rc" -eq 0 ]; then
                cat /proc/partitions /proc/mounts >"$reply"
                ls -ld /sys/bus/usb/devices/usb* /sys/block/sd* /tmp/mnt/sd* >>"$reply" 2>/dev/null
                echo USB_SERVICE_LOGS_BEGIN >>"$reply"
                busybox grep -E 'UPDATES|UPDATEA|REFLASH|CPP_USBMGR|usb_driver' /tmp/sm-syslog.log | busybox tail -n 100 >>"$reply"
                [ ! -f /tmp/udev.log ] || busybox tail -n 30 /tmp/udev.log >>"$reply"
                echo CMUEMU_USB_STATUS_END >>"$reply"
            fi
            ;;
        lifecycle)
            [ -z "$a$b$c$extra" ] || rc=2
            if [ "$rc" -eq 0 ]; then
                for path in /tmp/vip.log /tmp/usb-signals.log /tmp/speedmap/boot.log /tmp/speedmap/hmi.log /tmp/speedmap/data.json /data_persist/speedmap/cfg /data_persist/speedmap/cfg.js; do
                    [ -f "$path" ] || continue
                    echo "FILE $path" >>"$reply"
                    busybox tail -n 50 "$path" >>"$reply"
                done
                echo LIFECYCLE_SERVICE_EVENTS >>"$reply"
                busybox tail -n 100 /tmp/smevents.log >>"$reply" 2>/dev/null
                busybox grep -iE 'SafeReboot|reset|reboot|saving|saved|Shutdown|PowerOff' /tmp/sm-syslog.log | busybox tail -n 80 >>"$reply"
                echo LIFECYCLE_FAILURE_DIAGNOSTICS >>"$reply"
                busybox grep -iE 'assert|SIGSEGV|SIGABRT|MMUI.*(Error|destroy|stop)|health check.*(fail|timeout)' /tmp/sm-syslog.log | busybox tail -n 40 >>"$reply"
                [ ! -f /tmp/usb-signals.log ] || busybox grep -E 'SIG(SEGV|ABRT)|kill\(1,' /tmp/usb-signals.log | busybox tail -n 20 >>"$reply"
            fi
            ;;
        *) rc=2; echo 'Unsupported control operation' >"$error" ;;
    esac
    if [ "$rc" -ne 0 ]; then cat "$error" >"$reply"; fi
    printf 'CMUEMU_AGENT %s BEGIN\n' "$id"
    busybox base64 "$reply" | busybox sed "s/^/CMUEMU_AGENT $id DATA /"
    printf 'CMUEMU_AGENT %s END %s\n' "$id" "$rc"
done
