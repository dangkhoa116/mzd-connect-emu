#!/busybox sh
export PATH=/bin:/sbin:/usr/bin:/usr/sbin
export LD_LIBRARY_PATH=/lib:/
/busybox mount -t devtmpfs devtmpfs /dev
exec </dev/console >/dev/console 2>&1
/busybox mount -t proc proc /proc
/busybox mount -t sysfs sysfs /sys
echo 'CMUEMU: diagnostic SD init, original kernel; NAND boot is not reproduced'
/busybox uname -a
for name in mmc_core sdhci sdhci-platform mmc_block ext2; do
 echo "CMUEMU: loading $name"
 /busybox insmod "/emu-$name.ko"
done
/busybox sleep 3
/busybox cat /proc/partitions
for name in mmcblk0 mmcblk1 mmcblk2 mmcblk3; do
 if /busybox mount -t ext2 "/dev/$name" /newroot; then
  echo "CMUEMU: original rootfs mounted from /dev/$name"
  /busybox ls /newroot/jci/opera
  break
 fi
done
if /busybox test -x /newroot/sbin/init_cmu; then
 case " $(/busybox cat /proc/cmdline) " in
  *" emu_native=1 "*)
   echo 'CMUEMU: adapted storage, loading original JCI modules before native init'
   for name in com_jci com_jci_cpp_nvram; do
    /busybox insmod "/lib/modules/3.0.35/kernel/jci/$name.ko"
   done
   if /busybox test -e /proc/deferred_init; then
    echo 1 > /proc/deferred_init
   fi
   case " $(/busybox cat /proc/cmdline) " in
    *" emu_monitor=1 "*)
     (
      /busybox sleep 2
      for stream in stdout stderr; do
       if /busybox test -p "/newroot/tmp/redirlogs/$stream"; then
        /busybox cat "/newroot/tmp/redirlogs/$stream" >/dev/console 2>&1 &
       fi
      done
      while /busybox sleep 5; do
       echo CMUEMU_GUEST_PS_BEGIN
       /busybox ps
       /busybox cat /proc/modules
       /busybox cat /proc/1/maps
       for proc in /proc/[0-9]*; do
        if read name < "$proc/comm"; then
         case "$name" in
          init|cat|sh|vim_app)
           echo "CMUEMU_WAIT $proc $name"
           /busybox cat "$proc/wchan"
           if /busybox test -r "$proc/syscall"; then
            /busybox cat "$proc/syscall"
           fi
           if [ "$name" = init ]; then
            for task in "$proc"/task/*; do
             echo "CMUEMU_THREAD $task"
             /busybox cat "$task/stat"
             /busybox cat "$task/wchan"
             echo
            done
           fi
           if [ "$name" = vim_app ] || [ "$name" = init ]; then
            /busybox ls -l "$proc/fd"
            /busybox cat "$proc/stack"
           fi
           ;;
         esac
        fi
       done
       echo CMUEMU_GUEST_PS_END
      done
     ) </dev/null >/dev/console 2>&1 &
     ;;
   esac
   echo 'CMUEMU: handing PID 1 to original init_cmu through SD storage adaptation'
   unset LD_PRELOAD
   case " $(/busybox cat /proc/cmdline) " in
    *" emu_native_trace=1 "*)
     /busybox cp /emu-inittrace.so /newroot/emu-inittrace.so
     export LD_PRELOAD=/emu-inittrace.so
     ;;
   esac
   export LD_LIBRARY_PATH=/lib:/:/usr/lib:/jci/lib
   exec /busybox chroot /newroot /sbin/init
   echo 'CMUEMU: native init exec failed'
   ;;
 esac
fi
echo 'CMUEMU: diagnostic shell ready; no native GUI or Vivante claim'
exec /busybox sh
