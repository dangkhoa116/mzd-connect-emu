/* SPDX-License-Identifier: MIT
 * Live CAN frames for the MCU probe, over a connected SOCK_SEQPACKET socket.
 * One message: the bus (0 or 1), then one 16-byte Linux struct can_frame.
 */
#ifndef CMU_MCU_CAN_LIVE_H
#define CMU_MCU_CAN_LIVE_H
#include <errno.h>
#include <sys/socket.h>
#include "mcu-can.h"

enum { CMU_CAN_LIVE_BYTES = 17, CMU_CAN_LIVE_STEPS = 2048 };

/* 1: a frame, 0: none waiting, -1: the other side is gone or sent something else. */
static inline int cmu_can_live_receive(int fd, unsigned *bus, CmuCanFrame *frame)
{
    unsigned char m[CMU_CAN_LIVE_BYTES + 1];
    ssize_t count = recv(fd, m, sizeof m, MSG_DONTWAIT);

    if (count < 0) return errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR ? 0 : -1;
    uint32_t id = count == CMU_CAN_LIVE_BYTES ? cmu_can_get32(m + 1) : 0;
    *bus = m[0];
    *frame = (CmuCanFrame){.id = id & 0x1fffffff, .length = m[5], .extended = id >> 31, .remote = id >> 30 & 1};
    memcpy(frame->data, m + 9, 8);
    if (count != CMU_CAN_LIVE_BYTES || *bus > 1 || id & 0x20000000 || frame->length > 8 ||
        (!frame->extended && frame->id > 0x7ff)) return -1;
    return 1;
}

static inline bool cmu_can_live_send(int fd, unsigned bus, const CmuCanFrame *frame)
{
    unsigned char m[CMU_CAN_LIVE_BYTES] = {bus};

    cmu_can_put32(m + 1, frame->id | (frame->extended ? 0x80000000u : 0) | (frame->remote ? 0x40000000u : 0));
    m[5] = frame->length;
    memcpy(m + 9, frame->data, frame->length);
    return send(fd, m, sizeof m, MSG_DONTWAIT | MSG_NOSIGNAL) == sizeof m;
}
#endif
