/* SPDX-License-Identifier: MIT
 * Read-only observation of original CMU libGAL's ioctl/mmap ABI.
 * No device replies, status changes, address remapping or command injection.
 * Reads through /proc/self/mem so bad ioctl pointers retain kernel EFAULT.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdint.h>
#include <stddef.h>
#include <sys/mman.h>
#include <sys/types.h>
#include <unistd.h>

static unsigned sequence, emitted;
static int memory_fd = -1;
typedef struct Line { char bytes[1600]; size_t length; } Line;
static void string(Line *l, const char *s)
{
    while (*s && l->length < sizeof l->bytes - 1) l->bytes[l->length++] = *s++;
}
static void hex(Line *l, uint32_t value)
{
    static const char digits[] = "0123456789abcdef";
    string(l, "0x");
    for (int n = 7; n >= 0; n--) {
        if (l->length < sizeof l->bytes - 1) l->bytes[l->length++] = digits[(value >> (n * 4)) & 15];
    }
}
static void field(Line *l, const char *name, uint32_t value)
{ string(l, " "); string(l, name); string(l, "="); hex(l, value); }
static void output(Line *l)
{
    size_t offset = 0;
    string(l, "\n");
    while (offset < l->length) {
        long rc = syscall(4, 2, l->bytes + offset, l->length - offset);
        if (rc < 0) {
            if (errno == EINTR) continue;
            break;
        }
        if (!rc) break;
        offset += (size_t)rc;
    }
}
static int snapshot(uint32_t pointer, void *target, size_t bytes)
{
    if (memory_fd < 0) memory_fd = (int)syscall(5, "/proc/self/mem", O_RDONLY | O_CLOEXEC, 0);
    return memory_fd >= 0 && pread64(memory_fd, target, bytes, (off64_t)pointer) == (ssize_t)bytes;
}
static void words(Line *l, const uint32_t *data, unsigned count)
{
    string(l, " words=");
    for (unsigned i = 0; i < count; i++) {
        if (i) string(l, ",");
        hex(l, data[i]);
    }
}

int ioctl(int fd, unsigned long request, ...)
{
    va_list ap;
    uint32_t outer[8], before[62], after[62];
    unsigned id = ++sequence;
    int valid = 0, saved_errno = errno;
    void *argument;
    va_start(ap, request);
    argument = va_arg(ap, void *);
    va_end(ap);
    if ((request == 30000 || request == 30001) && emitted++ < 512) {
        Line l = {{0}, 0};
        string(&l, "CMUEMU_LIBGAL_IOCTL_BEGIN");
        field(&l, "seq", id); field(&l, "fd", fd); field(&l, "request", request);
        if (snapshot((uint32_t)(uintptr_t)argument, outer, sizeof outer) &&
            !outer[1] && outer[2] == 248 && !outer[3] && !outer[5] &&
            outer[6] == 248 && !outer[7] && snapshot(outer[0], before, sizeof before)) {
            valid = 1;
            field(&l, "input", outer[0]); field(&l, "output", outer[4]);
            words(&l, before, 62);
        } else string(&l, " snapshot=unavailable");
        output(&l);
    }
    errno = saved_errno;
    long rc = syscall(54, fd, request, argument);
    saved_errno = errno;
    if (valid) {
        Line l = {{0}, 0};
        string(&l, "CMUEMU_LIBGAL_IOCTL_END");
        field(&l, "seq", id); field(&l, "result", (uint32_t)rc);
        field(&l, "errno", rc < 0 ? saved_errno : 0);
        if (snapshot(outer[4], after, sizeof after)) words(&l, after, 62);
        else string(&l, " snapshot=unavailable");
        output(&l);
    }
    errno = saved_errno;
    return (int)rc;
}

void *mmap(void *address, size_t length, int prot, int flags, int fd, off_t offset)
{
    void *result;
    int saved_errno;
    if ((uint32_t)offset & 4095) {
        errno = EINVAL;
        result = MAP_FAILED;
    } else {
        result = (void *)syscall(192, address, length, prot, flags, fd, (uint32_t)offset >> 12);
    }
    saved_errno = errno;
    if (emitted++ < 512) {
        Line l = {{0}, 0};
        string(&l, "CMUEMU_LIBGAL_MMAP");
        field(&l, "address", (uint32_t)(uintptr_t)address); field(&l, "length", length);
        field(&l, "prot", prot); field(&l, "flags", flags); field(&l, "fd", fd);
        field(&l, "offset", (uint32_t)offset); field(&l, "result", (uint32_t)(uintptr_t)result);
        field(&l, "errno", result == MAP_FAILED ? saved_errno : 0);
        output(&l);
    }
    errno = saved_errno;
    return result;
}
