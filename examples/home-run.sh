#!/bin/sh
# Original drivers, D-Bus, VIM, NativeGUI, service manager, MMUI and Opera on the
# modelled GPU, up to HomeScreen. Started by compositor-run.sh with cmuemu.home.
export PATH=/bin:/sbin:/usr/bin:/usr/sbin XDG_RUNTIME_DIR=/tmp HOME=/tmp LD_LIBRARY_PATH=/lib:/usr/lib
modules=/lib/modules/3.0.35/kernel
for name in jci/com.jci.cpp.drivers.Log jci/com.jci.cpp.drivers.GpioChip drivers/input/evdev \
    drivers/input/misc/uinput drivers/spi/spidev drivers/misc/cmu_io net/ipv6/ipv6; do
    insmod $modules/$name.ko || echo "CMUEMU_INSMOD_FAILED $name"
done
# Loopback cards in place of the codec, Bluetooth and mixer cards. The first two have one
# stream, like real chips: with more, the stock mixer (dmix) refuses a second program.
insmod $modules/sound/drivers/snd-aloop.ko index=0,1,2,3,4 enable=1,1,1,1,1 \
    id=CMU,Bluetooth,Loopback0,Loopback1,Loopback2 pcm_substreams=1,1,8,8,8
mkdir -p /tmp/var/run/dbus /tmp/var/lib/dbus /tmp/var/log /tmp/mnt/data /tmp/mnt/data_persist /tmp/root
mount -t tmpfs tmpfs /dev/shm
cp /jci/integration/config-mfg-bak/passwd /config-mfg/passwd
if grep -q cmuemu.video /proc/cmdline && ! grep -q cmuemu.addon /proc/cmdline; then
    # The stock page loads this file if it exists. It runs /tmp/screen.js later.
    mkdir -p /tmp/mnt/data/integration
    cp /tmp/lab/video-page.js /tmp/mnt/data/integration/developer_mode_GuiConfig.js
fi
grep -q cmuemu.nofilm /proc/cmdline || cp /tmp/lab/film.sh /usr/bin/splashplayer
profile=/tmp/lab/sm.conf
if grep -q cmuemu.addon /proc/cmdline; then
    # The card keeps /data_persist and /data over a restart; / is read-only, as in the car.
    profile=/tmp/lab/sm-addon.conf
    if grep -q cmuemu.bluetooth /proc/cmdline; then
        profile=/tmp/lab/sm-bluetooth.conf
        mkdir -p /tmp/inbox/telecom /dev/mqueue
        mount -t mqueue none /dev/mqueue        # ready flags of dmserver and dsp
    fi
    mount -t ext2 /dev/mmcblk0p2 /tmp/mnt/data_persist
    mount -t ext2 /dev/mmcblk0p3 /tmp/mnt/data
    [ -L /tmp/mnt/data/navi ] || ln -fs /jci/nng /tmp/mnt/data/navi     # as start_normal_mode.sh does
    mount -o remount,ro / || echo CMUEMU_ROOT_STILL_WRITABLE
    # Another add-on's file is there first: it runs /tmp/screen.js for the CarPlay screen.
    mkdir -p /tmp/mnt/data/integration
    [ -f /tmp/mnt/data/integration/developer_mode_GuiConfig.js ] ||
        cp /tmp/lab/video-page.js /tmp/mnt/data/integration/developer_mode_GuiConfig.js
    insmod $modules/drivers/usb/storage/usb-storage.ko
    # The car's USB manager gets its events from here and mounts the stick itself.
    mkdir -p /dev/.udev
    /usr/sbin/udevd --daemon
    # The GPS chip's port. The host sends one fix for each line on the other port.
    ln -s ttymxc2 /dev/gps
    while :; do cut -d' ' -f1 /proc/uptime; sleep 1; done > /dev/ttymxc4 &
fi
sleep 1

/tmp/lab/input-devices > /tmp/input.log 2>&1 &
sleep 1
for event in /sys/class/input/event*; do
    case "$(cat "$event/device/name")" in
        'CMU emulator keyboard') ln -s "${event##*/}" /dev/input/filtered-keyboard0
            ln -s "${event##*/}" /dev/input/keyboard0 ;;
        'CMU emulator mouse') ln -s "${event##*/}" /dev/input/filtered-mouse0
            ln -s "${event##*/}" /dev/input/emu-pointer ;;
        'CMU compositor pointer') ln -s "${event##*/}" /dev/input/filtered-touchscreen0 ;;
    esac
done
grep -v '^input ' /etc/wayland/compositor.conf > /tmp/compositor.conf
printf 'input.0 = /dev/input/filtered-keyboard0\ninput.1 = /dev/input/filtered-mouse0\n' >> /tmp/compositor.conf
WL_COMPOSITOR_CONFIG=/tmp/compositor.conf winston > /tmp/winston.log 2>&1 &
compositor=$!
n=0
while [ ! -S /tmp/wayland-0 ] && [ "$n" -lt 20 ]; do sleep 1; n=$((n+1)); done

ifconfig lo 127.0.0.1 up
syslogd -s 0 -O /tmp/syslog.log
export LD_LIBRARY_PATH=/jci/lib:/usr/lib:/lib WAYLAND_DISPLAY=wayland-0
/usr/bin/dbus start
. /tmp/dbus.env
/jci/vim/vim_app > /tmp/vim.log 2>&1 &
sleep 2
/jci/nativegui/svcjcinativeguictrl > /tmp/nativegui.log 2>&1 &
/tmp/lab/car-limits /jci/sm/sm -f $profile -e /tmp/smevents.log > /tmp/sm.log 2>&1 &
cp -a /jci/opera/opera_home /tmp/opera-home
export OPERA_HOME=/tmp/opera-home/ OPERA_DIR=/jci/opera/opera_dir OPERA_FONTS=/jci/fonts
export FREETYPE_FONT_SET=YES WAYLAND_IVI_SURFACE_ID=2
export LD_LIBRARY_PATH=/jci/lib:/jci/opera/3rdpartylibs/freetype:/usr/lib/imx-mm/audio-codec:/usr/lib/imx-mm/parser:/usr/lib:/lib
cd /jci/opera || exit 1
./opera --noWatchdogs -u /jci/gui/index.html > /tmp/opera.log 2>&1 &
browser=$!
export LD_LIBRARY_PATH=/lib:/usr/lib

states() {
    grep -o 'Recv ctxtChg:.*' /tmp/syslog.log
    grep -o 'system_smm_StateEnter.*' /tmp/syslog.log
}
context() {
    n=0
    while ! grep -q "Recv ctxtChg:$1" /tmp/syslog.log && [ "$n" -lt 160 ]; do sleep 1; n=$((n+1)); done
    grep -q "Recv ctxtChg:$1" /tmp/syslog.log && return
    states
    echo "CMUEMU_CONTEXT_MISSING $1"
    return 1
}
# The host takes the picture, then sends one line.
shot() { echo "CMUEMU_LAB_SHOT"; read -r answer; }
key() { /tmp/lab/agent-input key "$1" > /dev/null; sleep 2; }
entered() { grep -c "Context Change \"[a-zA-Z0-9_]*\" to \"$1\"" /tmp/syslog.log; }
# screen NAME KEY...: press the keys, wait until MMUI enters NAME, take a picture.
screen() {
    name=$1
    before=$(entered "$name")
    shift
    for code in "$@"; do key "$code"; done
    n=0
    while [ "$(entered "$name")" = "$before" ] && [ "$n" -lt 20 ]; do sleep 1; n=$((n+1)); done
    if [ "$(entered "$name")" = "$before" ]; then
        echo "CMUEMU_SCREEN_MISSING $name"
        grep -o 'Context Change "[a-zA-Z0-9_]*" to "[a-zA-Z0-9_]*"' /tmp/syslog.log | tail -n 5
    else
        echo "CMUEMU_SCREEN $name"
    fi
    sleep 4
    shot
}

context HomeScreen || { sleep 60; exit 1; }
# Guest time of the first Home message, from the system log.
echo "CMUEMU_HOME_AT $(grep 'Recv ctxtChg:HomeScreen' /tmp/syslog.log | sed -n '1s/.*\[000\.\([0-9:]*\).*/\1/p')"
sleep 6
shot
# One key code a line from the host. The answer names the application on screen,
# or the system's own screen.
if grep -q cmuemu.keys /proc/cmdline; then
    while read -r code; do
        key "$code"
        sleep 3
        name=$(sed -n 's/.*Context Change "[a-zA-Z0-9_]*" to "\([a-zA-Z0-9_]*\)".*/\1/p' /tmp/syslog.log | tail -n 1)
        [ "$name" = system ] && name=$(sed -n 's/.*Recv ctxtChg:\([a-zA-Z0-9_]*\).*/\1/p' /tmp/syslog.log | tail -n 1)
        echo "CMUEMU_KEY_DONE $name"
    done
fi
# Shell lines from the host, each "NUMBER COMMAND", until "0".
if grep -q cmuemu.shell /proc/cmdline; then
    while read -r number line && [ "$number" != 0 ]; do
        echo "CMUEMU_BEGIN $number"
        ( eval "$line" ) 2>&1
        echo "CMUEMU_END $number $?"
    done
fi
# Live window: no answers. A tap moves the pointer to the corner, then to its place.
if grep -q cmuemu.live /proc/cmdline; then
    while read -r kind x y; do
        case "$kind" in
            key) /tmp/lab/agent-input key "$x" > /dev/null ;;
            tap) /tmp/lab/agent-input pointer -2000 -2000 0 > /dev/null
                /tmp/lab/agent-input pointer "$x" "$y" 1 > /dev/null ;;
        esac
    done
fi
if grep -q cmuemu.first /proc/cmdline; then
    echo CMUEMU_LAB_END
    sleep 60
    exit
fi
if grep -q cmuemu.video /proc/cmdline; then
    . /tmp/lab/video-run.sh
else
    key 105             # one step left: Entertainment
    sleep 2
    shot
    key 105
    key 28              # and one more, then Enter: Applications
    context Applications
    sleep 4
    shot
    screen ecoenergy 28
    # Back on Home the focus is on Communication again.
    key 102
    key 28              # no phone
    context NoConnectionNotify
    sleep 4
    shot
    key 105
    key 28              # No
    screen emnavi 102 106 28
    screen syssettings 102 106 106 28
    screen fmradio 102 105 28
fi
kill -0 "$compositor" && echo CMUEMU_COMPOSITOR_ALIVE
kill -0 "$browser" && echo CMUEMU_BROWSER_ALIVE
states
echo CMUEMU_LAB_END
sleep 60
