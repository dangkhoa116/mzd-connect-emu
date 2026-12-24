#!/busybox sh
# Bootstrap: original kernel, SD copy of the original root file system and the
# original galcore. The workload comes from /emu-lab-* in this initramfs.
export PATH=/bin:/sbin:/usr/bin:/usr/sbin LD_LIBRARY_PATH=/lib:/
/busybox mount -t devtmpfs devtmpfs /dev
exec </dev/console >/dev/console 2>&1
/busybox mount -t proc proc /proc
/busybox mount -t sysfs sysfs /sys
/busybox mkdir -p /newroot
for name in com_jci com_jci_cpp_nvram; do
    /busybox insmod "/lib/modules/3.0.35/kernel/jci/$name.ko"
done
[ -e /proc/deferred_init ] && echo 1 > /proc/deferred_init
for name in mmc_core sdhci sdhci-platform mmc_block ext2; do /busybox insmod "/emu-$name.ko"; done
for i in 1 2 3 4 5 6 7 8 9 10; do
    # The add-on lab's card has partitions; its first is the root file system.
    for name in mmcblk0p1 mmcblk0 mmcblk1 mmcblk2 mmcblk3; do
        [ -b /dev/$name ] && /busybox mount -t ext2 /dev/$name /newroot && break 2
    done
    /busybox sleep 1
done
if [ ! -d /newroot/jci ]; then
    echo "CMUEMU_LAB_DONE rc=90"
    while :; do /busybox sleep 60; done
fi
/busybox mkdir -p /newroot/dev /newroot/proc /newroot/sys /newroot/tmp
/busybox mount --bind /dev /newroot/dev
/busybox mkdir -p /newroot/dev/pts /newroot/dev/shm
/busybox mount -t devpts devpts /newroot/dev/pts
/busybox mount -t proc proc /newroot/proc
/busybox mount -t sysfs sysfs /newroot/sys
/busybox mount -t tmpfs tmpfs /newroot/tmp
/busybox mkdir -p /newroot/tmp/lab
for path in /emu-lab-*; do /busybox cp "$path" "/newroot/tmp/lab/${path#/emu-lab-}"; done
/busybox insmod /newroot/lib/modules/3.0.35/kernel/drivers/mxc/gpu-viv/galcore.ko
echo "CMUEMU_GALCORE_INSMOD rc=$?"
export LD_LIBRARY_PATH=/lib:/
/busybox chroot /newroot /bin/sh /tmp/lab/run.sh
echo "CMUEMU_LAB_DONE rc=$?"
while :; do /busybox sleep 60; done
