#!/busybox sh
# Diagnostic shell entry; never hand PID 1 to the production vehicle services.
set -e
/busybox mount --bind /proc /newroot/proc
/busybox mount --bind /dev /newroot/dev
/busybox mount --bind /sys /newroot/sys
/busybox mount -t tmpfs -o size=32m tmpfs /newroot/tmp
export PATH=/bin:/sbin:/usr/bin:/usr/sbin
export LD_LIBRARY_PATH=/lib:/:/usr/lib:/jci/lib
/busybox chroot /newroot /bin/sh /emu/start.sh
