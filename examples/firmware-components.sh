#!/busybox sh
# Bounded diagnostic component startup, inside a disposable SD snapshot only.
if [ "$1" != guest ]; then
    set -e
    /busybox mount --bind /proc /newroot/proc
    /busybox mount --bind /dev /newroot/dev
    /busybox mount --bind /sys /newroot/sys
    /busybox mount -t tmpfs -o size=64m tmpfs /newroot/tmp
    /busybox cp /emu-firmware-components /newroot/tmp/firmware-components.sh
    /busybox cp /emu-component-fault.so /newroot/tmp/component-fault.so
    export PATH=/bin:/sbin:/usr/bin:/usr/sbin
    export LD_LIBRARY_PATH=/lib:/:/usr/lib:/jci/lib
    /busybox chroot /newroot /bin/sh /tmp/firmware-components.sh guest
    echo CMUEMU_FIRMWARE_COMPONENTS_DONE
    exit
fi
ulimit -c 0
mkdir -p /tmp/var/run/dbus /tmp/var/lib/dbus /tmp/mnt/data /tmp/mnt/data_persist /tmp/wayland
chmod 700 /tmp/wayland
export XDG_RUNTIME_DIR=/tmp/wayland
if [ ! -e /config-mfg/passwd ]; then
    cp /jci/integration/config-mfg-bak/passwd /config-mfg/passwd
fi
echo CMUEMU_IPV6_MODULE
insmod /lib/modules/3.0.35/kernel/net/ipv6/ipv6.ko
busybox ifconfig lo 127.0.0.1 up
echo CMUEMU_COMPONENT_VERSIONS
uname -a
/usr/bin/winston --help
echo CMUEMU_COMPOSITOR_START
LD_PRELOAD=/tmp/component-fault.so /usr/bin/winston -l 7 >/dev/console 2>&1 &
pid=$!
sleep 8
if kill -0 "$pid" 2>/dev/null; then
    echo "CMUEMU_COMPOSITOR_ALIVE pid=$pid"
    kill "$pid"
else
    wait "$pid"
    echo "CMUEMU_COMPOSITOR_EXIT status=$?"
fi
echo CMUEMU_DBUS_START
/usr/bin/dbus start
if [ -f /tmp/dbus.env ]; then . /tmp/dbus.env; fi
ls -l /tmp/dbus* /var/run/dbus
echo CMUEMU_COMPONENT_PS
ps
