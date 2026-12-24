#!/bin/sh
# Original Winston and original Opera on the original galcore. Runs inside the
# lab root file system only. cmuemu.page= selects the page.
export PATH=/bin:/sbin:/usr/bin:/usr/sbin XDG_RUNTIME_DIR=/tmp HOME=/tmp
export LD_LIBRARY_PATH=/lib:/usr/lib
page=file://localhost/tmp/lab/page.html
wait=10
for word in $(cat /proc/cmdline); do
    case "$word" in
        cmuemu.page=*) page=${word#cmuemu.page=} ;;
        cmuemu.wait=*) wait=${word#cmuemu.wait=} ;;
        cmuemu.home) exec /bin/sh /tmp/lab/home-run.sh ;;
    esac
done

# Winston needs a seat: without a keyboard Opera aborts in set_keyboard_focus.
insmod /lib/modules/3.0.35/kernel/drivers/input/evdev.ko
insmod /lib/modules/3.0.35/kernel/drivers/input/misc/uinput.ko
sleep 1
/tmp/lab/input-devices > /tmp/input.log 2>&1 &
sleep 1
for event in /sys/class/input/event*; do
    case "$(cat "$event/device/name")" in
        'CMU emulator keyboard') ln -s "${event##*/}" /dev/input/filtered-keyboard0 ;;
        'CMU emulator mouse') ln -s "${event##*/}" /dev/input/filtered-mouse0 ;;
    esac
done

# The stock file with this lab's input devices and a known background.
grep -v '^input ' /etc/wayland/compositor.conf |
    sed 's,^background.*,background = /tmp/lab/background.png,' > /tmp/compositor.conf
printf 'input.0 = /dev/input/filtered-keyboard0\ninput.1 = /dev/input/filtered-mouse0\n' >> /tmp/compositor.conf
WL_COMPOSITOR_CONFIG=/tmp/compositor.conf winston > /tmp/winston.log 2>&1 &
compositor=$!
n=0
while [ ! -S /tmp/wayland-0 ] && [ "$n" -lt 20 ]; do sleep 1; n=$((n+1)); done
sleep 1

ifconfig lo 127.0.0.1 up
cp -a /jci/opera/opera_home /tmp/opera-home
export OPERA_HOME=/tmp/opera-home/ OPERA_DIR=/jci/opera/opera_dir OPERA_FONTS=/jci/fonts
export FREETYPE_FONT_SET=YES WAYLAND_IVI_SURFACE_ID=2
export LD_LIBRARY_PATH=/jci/lib:/jci/opera/3rdpartylibs/freetype:/usr/lib/imx-mm/audio-codec:/usr/lib/imx-mm/parser:/usr/lib:/lib
cd /jci/opera || exit 1
./opera --noWatchdogs -u "$page" > /tmp/opera.log 2>&1 &
browser=$!
sleep "$wait"

# Surfaces start hidden. On the car MMUI shows them; here the original tool does.
ivi-shell -p JCI_OPERA_PRIMARY:0,0 -a JCI_OPERA_PRIMARY:255 -z JCI_OPERA_PRIMARY:5 > /tmp/ivi.log 2>&1 &
sleep 4
kill -0 "$compositor" && echo CMUEMU_COMPOSITOR_ALIVE
kill -0 "$browser" && echo CMUEMU_BROWSER_ALIVE
for name in winston opera ivi; do echo "--- $name"; tail -5 /tmp/$name.log; done
echo CMUEMU_LAB_SHOT
sleep 60
