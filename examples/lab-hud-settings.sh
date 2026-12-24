#!/bin/sh
# SPDX-License-Identifier: MIT
# Disposable guest only. Original navi2IHU methods, with actual readback.
# ADR 74.00.333A UIA: display is navi setting 0 (0 ON, 1 OFF).
# Navigation is settings/HUD/NavigationSignal (1 ON, 2 OFF), not navi 5
# (brightness). See config/hud-oem-contract.json and the firmware ABI test.
set -eu
# Keep the method separate from its typed arguments (no eval).
method() {
    name=$1; shift
    /usr/bin/dbus-send --address=unix:path=/tmp/dbus_hmi_socket --print-reply \
        --reply-timeout=3000 --type=method_call --dest=com.jci.navi2IHU \
        /com/jci/navi2IHU "com.jci.navi2IHU.HUDSettings.$name" "$@"
}
setting() {
    original_reply=$(method GetHUDSetting "int32:$1") || return 1
    printf '%s\n' "$original_reply" | busybox awk '$1=="int32" {print $2}'
}
navigation_value() {
    original_reply=$(/tmp/lab-hud-navigation status) || return 1
    printf '%s\n' "$original_reply" | busybox awk '$1=="HUD_NAVIGATION_VALUE" {print $2}'
}
variant_value() {
    original_reply=$(/tmp/lab-hud-navigation status) || return 1
    printf '%s\n' "$original_reply" | busybox awk '$1=="HUD_VARIANT_VALUE" {print $2}'
}
integer() {
    case "$1" in 0|[1-9]|[1-9][0-9]|-[1-9]|-[1-9][0-9]) ;; *) exit 64 ;; esac
    [ "$1" -ge "$2" ] && [ "$1" -le "$3" ] || exit 64
}
type=
case "${1:-}" in
    status) [ "$#" -eq 1 ] || exit 64 ;;
    reset) [ "$#" -eq 1 ] || exit 64; method ResetHUDSettings ;;
    variant) [ "$#" -eq 2 ] || exit 64; integer "$2" 0 2; type=variant;value=$2 ;;
    display|navigation)
        [ "$#" -eq 2 ] || exit 64
        case "$1:$2" in display:on) type=0;value=0 ;; display:off) type=0;value=1 ;;
            navigation:on) type=navigation;value=1 ;; navigation:off) type=navigation;value=2 ;; *) exit 64 ;; esac
        ;;
    height) [ "$#" -eq 2 ] || exit 64; integer "$2" -13 13; type=1;value=$((14 - $2)) ;;
    brightness_mode)
        [ "$#" -eq 2 ] || exit 64; type=2
        case "$2" in auto) value=0 ;; manual) value=1 ;; *) exit 64 ;; esac ;;
    calibration) [ "$#" -eq 2 ] || exit 64; integer "$2" -2 2; type=3;value=$(($2 + 2)) ;;
    brightness) [ "$#" -eq 2 ] || exit 64; integer "$2" -20 20; type=5;value=$(($2 + 20)) ;;
    rotation) [ "$#" -eq 2 ] || exit 64; integer "$2" -3 3; type=6;value=$(($2 + 3)) ;;
    *) exit 64 ;;
esac
if [ -n "$type" ]; then
    if [ "$type" = navigation ] || [ "$type" = variant ]; then
        word=$2;[ "$type" != variant ] || word="variant$value"
        navigation_reply=$(/tmp/lab-hud-navigation "$word") || exit 1
        printf '%s\n' "$navigation_reply"
    else
        method SetHUDSetting "int32:$type" "int32:$value"
    fi
    confirmed=0
    for attempt in 1 2 3 4 5; do
        if [ "$type" = navigation ]; then observed=$(navigation_value)
        elif [ "$type" = variant ]; then observed=$(variant_value)
        else observed=$(setting "$type"); fi
        if [ "$observed" = "$value" ]; then confirmed=1; break; fi
        busybox usleep 200000
    done
    printf 'HUD_SETTING_READBACK type=%s requested=%s observed=%s confirmed=%s\n' \
        "$type" "$value" "$observed" "$confirmed"
    [ "$confirmed" -eq 1 ] || exit 1
fi
installed_reply=$(method GetHUDIsInstalled) || exit 1
installed=$(printf '%s\n' "$installed_reply" | busybox awk '$1=="boolean" {print $2}')
case "$installed" in true|false) ;; *) exit 1 ;; esac
control_reply=$(method GetHUDControlAllowed) || exit 1
control=$(printf '%s\n' "$control_reply" | busybox awk '$1=="int32" {print $2}')
case "$control" in 0|1) ;; *) exit 1 ;; esac
printf 'HUD_SETTINGS_INSTALLED\n%s\nHUD_SETTINGS_INSTALLED_VALUE %s\n' "$installed_reply" "$installed"
printf 'HUD_SETTINGS_CONTROL\n%s\nHUD_SETTINGS_CONTROL_VALUE %s\n' "$control_reply" "$control"
for index in 0 1 2 3 4 5 6; do
    raw=$(setting "$index") || exit 1
    case "$raw" in ''|*[!0-9]*) exit 1 ;; esac
    printf 'HUD_SETTINGS_RAW_%s %s\n' "$index" "$raw"
    [ "$index" != 0 ] || display=$raw
done
navigation_reply=$(/tmp/lab-hud-navigation status) || exit 1
navigation=$(printf '%s\n' "$navigation_reply" | busybox awk '$1=="HUD_NAVIGATION_VALUE" {print $2}')
variant=$(printf '%s\n' "$navigation_reply" | busybox awk '$1=="HUD_VARIANT_VALUE" {print $2}')
case "$display" in 0|1) ;; *) exit 1 ;; esac
case "$navigation" in 1|2) ;; *) exit 1 ;; esac
case "$variant" in 0|1|2) ;; *) exit 1 ;; esac
printf 'HUD_SETTINGS_DISPLAY %s\n' "$display"
printf 'HUD_SETTINGS_NAVIGATION %s\n' "$navigation"
printf 'HUD_SETTINGS_VARIANT %s\n' "$variant"
