/* Explicit diagnostic SD/ext2 mappings for init_cmu's three non-root mounts.
 * Each mapping performs a real mount and propagates its actual result/errno.
 * Root storage, input firmware and other mount requests are unchanged.
 */
#include <sys/mount.h>
#include <sys/syscall.h>
#include <unistd.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
#include <sys/stat.h>

int mount(const char *source, const char *target, const char *type,
          unsigned long flags, const void *data)
{
    const char *replacement = NULL;
    if (source && target && type) {
        if (!strcmp(source, "/dev/ffx01p4") &&
            !strcmp(target, "/tmp/mnt/data") && !strcmp(type, "relfs"))
            replacement = "/dev/mmcblk0p3";
        else if (!strcmp(source, "/dev/mmcblk0p2") &&
                 !strcmp(target, "/tmp/mnt/data_persist") && !strcmp(type, "relfs"))
            replacement = "/dev/mmcblk0p2";
        else if (!strcmp(source, "/dev/mtdblock5") &&
                 !strcmp(target, "/config-mfg") && !strcmp(type, "squashfs"))
            replacement = "/dev/mmcblk0p4";
    }
    if (replacement) {
        /* The original filesystem-specific option string is empty for these
         * three mounts. Refuse an unfamiliar option instead of dropping it. */
        if (data && *(const char *)data)
            return syscall(SYS_mount, source, target, type, flags, data);
        fprintf(stderr, "CMUEMU SD mount %s -> %s at %s flags=%lx\n",
                source, replacement, target, flags);
        /* init_cmu may remount /dev and only recreate its original p2 node.
         * These nodes refer to actual partitions detected by the MMC driver. */
        if (access(replacement, F_OK) && errno == ENOENT) {
            unsigned minor = replacement[strlen(replacement) - 1] - '0';
            if (syscall(SYS_mknod, replacement, S_IFBLK | 0600,
                        (179u << 8) | minor))
                return -1;
        }
        int rc = syscall(SYS_mount, replacement, target, "ext2", flags, "");
        int saved_errno = errno;
        fprintf(stderr, "CMUEMU SD mount result=%d errno=%d\n", rc,
                rc ? saved_errno : 0);
        errno = saved_errno;
        return rc;
    }
    return syscall(SYS_mount, source, target, type, flags, data);
}
