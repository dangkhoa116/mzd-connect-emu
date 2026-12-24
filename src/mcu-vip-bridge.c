/* SPDX-License-Identifier: MIT
 * Byte forwarding between the lab SPI kernel backend and a virtio serial port.
 * Responses come only from the separate original-MCU instruction simulator.
 */
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>

/* The external kernel module's documented lab ABI, not a vehicle wire header. */
struct packet { uint32_t sequence, length, speed_hz, mode; uint8_t data[4096]; };
#define OFFER_SLOT _IO('V', 0)

static long milliseconds(void)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now)) return -1;
    return now.tv_sec * 1000L + now.tv_nsec / 1000000;
}

static int exact(int fd, uint8_t *bytes, int sending)
{
    unsigned offset = 0;
    long deadline = milliseconds() + 1500;
    while (offset < 20) {
        long remaining = deadline - milliseconds();
        struct pollfd item = {.fd = fd, .events = sending ? POLLOUT : POLLIN};
        if (remaining <= 0) { errno = ETIMEDOUT; return -1; }
        int ready = poll(&item, 1, remaining);
        if (ready < 0 && errno == EINTR) continue;
        if (ready <= 0) { if (!ready) errno = ETIMEDOUT; return -1; }
        ssize_t count = sending ? write(fd, bytes + offset, 20 - offset) :
                                  read(fd, bytes + offset, 20 - offset);
        if (count < 0 && (errno == EINTR || errno == EAGAIN)) continue;
        if (count <= 0) { if (!count) errno = EPIPE; return -1; }
        offset += count;
    }
    return 0;
}

static int message_id(const uint8_t *data)
{
    unsigned id = data[0] | data[1] << 8;
    if (id == 0x3c1 || id == 0x3c2) return id;
    unsigned sum = 0;
    for (unsigned i = 0; i < 19; i++) sum += data[i];
    if (data[2] > 16 || (sum & 255) != data[19]) return -1;
    return id;
}

int main(int argc, char **argv)
{
    /* Keep the existing startup wrapper's CLI; no TAU state is synthesized. */
    if (argc != 1 && (argc != 3 || strcmp(argv[1], "--tau-state"))) return 64;
    int backend = open("/dev/mazda_vip_transport", O_RDWR | O_NONBLOCK);
    int port = open("/dev/vport0p1", O_RDWR | O_NONBLOCK);
    if (backend < 0 || port < 0) { perror("MCU bridge open"); return 1; }
    setvbuf(stdout, NULL, _IOLBF, 0);
    puts("MCU_BRIDGE_READY: original MCU CPU peer; synthetic 100ms transfer slots");
    long next_slot = 0;
    unsigned frames = 0;
    int host_hello = 0, device_hello = 0, host_acked = 0, device_acked = 0, reported = 0;
    for (;;) {
        if (milliseconds() >= next_slot) {
            if (ioctl(backend, OFFER_SLOT) && errno != ENOTCONN && errno != ESRCH) {
                perror("MCU slot"); return 1;
            }
            next_slot = milliseconds() + 100;
        }
        struct pollfd item = {.fd = backend, .events = POLLIN};
        int ready = poll(&item, 1, 20);
        if (ready < 0 && errno == EINTR) continue;
        if (ready < 0) { perror("MCU backend poll"); return 1; }
        if (!ready) continue;
        struct packet packet;
        ssize_t count = read(backend, &packet, sizeof(packet));
        if (count < 0 && errno == EAGAIN) continue;
        if (count != 36 || packet.length != 20 || packet.mode != 3) {
            fputs("Unsupported MCU transfer shape\n", stderr); return 1;
        }
        printf("MCU_HOST_FRAME sequence=%u data=", packet.sequence);
        for (unsigned i = 0; i < 20; i++) printf("%02x", packet.data[i]);
        puts("");
        int host_id = message_id(packet.data);
        if (host_id == 2 && !packet.data[2]) host_hello = 1;
        if (host_id == 0x3c1 && device_hello) device_acked = 1;
        if (exact(port, packet.data, 1) || exact(port, packet.data, 0)) {
            perror("MCU serial transfer"); return 1;
        }
        printf("MCU_DEVICE_FRAME sequence=%u data=", packet.sequence);
        for (unsigned i = 0; i < 20; i++) printf("%02x", packet.data[i]);
        puts("");
        int device_id = message_id(packet.data);
        if (device_id == 2 && !packet.data[2]) device_hello = 1;
        if (device_id == 0x3c1 && host_hello) host_acked = 1;
        if (write(backend, &packet, count) != count) { perror("MCU reply"); return 1; }
        frames++;
        if (host_hello && device_hello && host_acked && device_acked && !reported) {
            puts("MCU_HELLO_ACKED");
            reported = 1;
        }
        if ((packet.data[0] | packet.data[1] << 8) == 0x3c1) {
            printf("MCU_TRANSPORT_ACK frames=%u\n", frames);
        }
    }
}
