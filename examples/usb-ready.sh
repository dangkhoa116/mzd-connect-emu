#!/bin/sh
# Generic-kernel adapter for the original USB service's driver-ready dependency.
# Drivers are built into the kernel; do not load incompatible CMU3.0 modules.
[ -d /sys/bus/usb/devices/usb1 ] || exit 1
[ -d /sys/bus/scsi ] || exit 1
grep -q '[[:space:]]vfat$' /proc/filesystems || exit 1
busybox pidof udevd >/dev/null || exit 1
/usr/sbin/udevadm trigger --action=add --subsystem-match=usb >>/tmp/udev.log 2>&1 || exit 1
/usr/sbin/udevadm trigger --action=add --subsystem-match=block >>/tmp/udev.log 2>&1 || exit 1
touch /var/run/usb_driver_ready || exit 1
echo CMUEMU_USB_KERNEL_READY
