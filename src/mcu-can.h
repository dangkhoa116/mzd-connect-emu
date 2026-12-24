/* SPDX-License-Identifier: MIT
 * M16C/5M classical CAN mailbox/FIFO subset, R01UH0099EJ0110 section 25.
 * Register transactions are atomic; instruction ticks are not CAN bit timing.
 * No bus error counters, bus-off recovery or arbitration timing is modeled.
 */
#ifndef CMU_MCU_CAN_H
#define CMU_MCU_CAN_H
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

enum { CMU_CAN_RX = 1, CMU_CAN_TX = 2, CMU_CAN_RF = 4, CMU_CAN_TF = 8 };
typedef struct CmuCanFrame {
    uint32_t id;
    uint8_t length, data[8];
    bool extended, remote;
} CmuCanFrame;
typedef struct CmuCan {
    uint8_t *r, rx[4][16], tx[4][16], rx_head, rx_count, tx_head, tx_count;
    bool one_shot_received[32], ack_peer;
    unsigned events, ticks;
    uint64_t received, filtered, lost, transmitted;
} CmuCan;

static inline uint32_t cmu_can_get32(const uint8_t *p)
{
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static inline void cmu_can_put32(uint8_t *p, uint32_t value)
{
    for (unsigned i = 0; i < 4; i++) p[i] = value >> (i * 8);
}
static inline bool cmu_can_active(const CmuCan *s)
{
    return (s->r[0x2c0] & 0x87) == 0x80 && !(s->r[0x2c2] & 0x10);
}
static inline void cmu_can_status(CmuCan *s)
{
    uint8_t *r = s->r;
    bool fifo = r[0x2c1] & 1;
    r[0x2c8] = (r[0x2c8] & 0x11) | s->rx_count << 1 |
        (s->rx_count == 0 ? 0x80 : s->rx_count == 3 ? 0x40 : s->rx_count == 4 ? 0x20 : 0);
    r[0x2ca] = (r[0x2ca] & 1) | s->tx_count << 1 |
        (s->tx_count == 0 ? 0x80 : s->tx_count == 4 ? 0x40 : 0);
    unsigned status = fifo ? ((s->rx_count ? 4 : 0) | (s->tx_count < 4 ? 8 : 0)) : 0;
    for (unsigned i = 0; i < (fifo ? 24u : 32u); i++) {
        unsigned c = r[0x2a0 + i];
        if (c & 0x40) status |= (c & 1 ? 1 : 0) | (c & 4 ? 0x10 : 0);
        if (c & 0x80) status |= (c & 1 ? 2 : 0) | (c & 4 ? 0x40 : 0);
    }
    if (r[0x2c8] & 0x10) status |= 0x20;
    r[0x2c3] = status;
    unsigned mode = r[0x2d3] & 3, found = 0x80;
    for (unsigned i = 0; i < (mode == 3 ? 8u : fifo ? 24u : 32u); i++) {
        unsigned c = r[0x2a0 + i];
        bool match = mode == 0 ? (c & 0x41) == 0x41 :
                     mode == 1 ? (c & 0x81) == 0x81 :
                     mode == 2 ? (c & 0x44) == 0x44 : !!(r[0x2d1] & (1u << i));
        if (match) { found = i; break; }
    }
    if (found == 0x80 && fifo && ((mode == 0 && s->rx_count) ||
                                               (mode == 2 && (r[0x2c8] & 0x10)))) found = 28;
    r[0x2d2] = found;
    if (s->rx_count) memcpy(r + 28 * 16, s->rx[s->rx_head], 16);
}
static inline uint8_t cmu_can_read(CmuCan *s, unsigned offset)
{
    uint8_t value = s->r[offset];
    if (offset == 0x2d2 && (s->r[0x2d3] & 3) == 3 && value != 0x80) {
        s->r[0x2d1] &= ~(1u << value);
        cmu_can_status(s);
    }
    return value;
}
static inline void cmu_can_init(CmuCan *s, uint8_t *registers)
{
    *s = (CmuCan){.r = registers};
    /* Only documented reset fields. Other backing bytes retain their latches. */
    registers[0x2c0] = registers[0x2c2] = 5;
    registers[0x2c1] = registers[0x2c3] = 0;
    registers[0x2c8] = registers[0x2ca] = registers[0x2d2] = 0x80;
    memset(registers + 0x2a0, 0, 32);
}
static inline bool cmu_can_format(const CmuCan *s, uint32_t configured, const CmuCanFrame *frame)
{
    unsigned format = (s->r[0x2c1] >> 1) & 3;
    return format != 3 && (format == 2 ? !!(configured & 0x80000000) == frame->extended :
                          !!format == frame->extended) &&
           !!(configured & 0x40000000) == frame->remote;
}
static inline bool cmu_can_id_match(uint32_t configured, uint32_t mask, const CmuCanFrame *frame)
{
    uint32_t id = frame->extended ? frame->id : frame->id << 18;
    mask &= frame->extended ? 0x1fffffff : 0x1ffc0000;
    return !((configured ^ id) & mask);
}
static inline bool cmu_can_match(const CmuCan *s, uint32_t configured, uint32_t mask, const CmuCanFrame *frame)
{
    return cmu_can_format(s, configured, frame) && cmu_can_id_match(configured, mask, frame);
}
static inline void cmu_can_encode(uint8_t *out, const CmuCanFrame *frame, uint16_t timestamp)
{
    memset(out, 0, 16);
    cmu_can_put32(out, (frame->extended ? frame->id | 0x80000000 : frame->id << 18) |
                       (frame->remote ? 0x40000000 : 0));
    out[5] = frame->length;
    if (!frame->remote) memcpy(out + 6, frame->data, frame->length);
    out[14] = timestamp; out[15] = timestamp >> 8;
}
static inline bool cmu_can_receive(CmuCan *s, const CmuCanFrame *frame, uint16_t timestamp)
{
    if (!cmu_can_active(s) || frame->length > 8 ||
        frame->id > (frame->extended ? 0x1fffffffu : 0x7ffu)) return false;
    uint8_t *r = s->r;
    bool fifo = r[0x2c1] & 1;
    uint32_t enabled = cmu_can_get32(r + 0x22c);
    uint32_t mask_invalid = cmu_can_get32(r + 0x228);
    for (unsigned i = 0; i < (fifo ? 24u : 32u); i++) {
        unsigned c = r[0x2a0 + i];
        if (!(c & 0x40) || (c & 0x80) || s->one_shot_received[i]) continue;
        uint32_t mask = mask_invalid & (1u << i) ? 0x1fffffff : cmu_can_get32(r + 0x200 + i / 4 * 4);
        if (!cmu_can_match(s, cmu_can_get32(r + i * 16), mask, frame)) continue;
        if (c & 1) { r[0x2a0 + i] |= 4; s->lost++; }
        if (!(c & 1) || !(r[0x2c1] & 8)) cmu_can_encode(r + i * 16, frame, timestamp);
        r[0x2a0 + i] |= 1;
        if (c & 0x10) s->one_shot_received[i] = true;
        if (enabled & (1u << i)) s->events |= CMU_CAN_RX;
        s->received++;
        cmu_can_status(s);
        return true;
    }
    bool matched = false;
    if (fifo && (r[0x2c8] & 1)) {
        /* Two ID/mask sets; IDE/RTR selection is evaluated independently. */
        unsigned format = (r[0x2c1] >> 1) & 3;
        uint32_t a = cmu_can_get32(r + 0x220), b = cmu_can_get32(r + 0x224);
        bool ide = format == 2 ? (!!(a & 0x80000000) == frame->extended ||
                                 !!(b & 0x80000000) == frame->extended) : !!format == frame->extended;
        bool remote = !!(a & 0x40000000) == frame->remote || !!(b & 0x40000000) == frame->remote;
        for (unsigned i = 0; i < 2; i++) {
            matched |= format != 3 && ide && remote &&
                cmu_can_id_match(cmu_can_get32(r + 0x220 + i * 4),
                                 cmu_can_get32(r + 0x218 + i * 4), frame);
        }
    }
    if (!matched) { s->filtered++; return false; }
    if (s->rx_count == 4) {
        s->lost++; r[0x2c8] |= 0x10;
        if (r[0x2c1] & 8) { cmu_can_status(s); return false; }
        s->rx_head = (s->rx_head + 1) & 3;
        s->rx_count--;
    }
    cmu_can_encode(s->rx[(s->rx_head + s->rx_count) & 3], frame, timestamp);
    s->rx_count++; s->received++;
    if ((enabled & (1u << 28)) && (!(enabled & (1u << 29)) || s->rx_count == 3)) s->events |= CMU_CAN_RF;
    cmu_can_status(s);
    return true;
}
static inline bool cmu_can_write(CmuCan *s, unsigned offset, uint8_t value)
{
    uint8_t *r = s->r;
    if (offset >= 0x300 || offset == 0x2c2 || offset == 0x2c3 || offset == 0x2d2) return false;
    unsigned old = r[offset];
    if (offset == 0x2c0) {
        if ((value & 3) == 3) return false;
        r[offset] = value & ~0x20;
        if (value & 4) r[0x2c2] = (r[0x2c2] & 3) | 4;
        else r[0x2c2] = value & 3;
    } else if (offset >= 0x2a0 && offset < 0x2c0) {
        unsigned i = offset - 0x2a0;
        if ((value & 0xc0) == 0xc0) return false;
        r[offset] = (value & 0xd0) | (old & value & 5);
        if ((value & 0x80) && !(old & 0x80)) s->ticks = 0;
        if (!(value & 0x40)) s->one_shot_received[i] = false;
    } else if (offset == 0x2c8) {
        r[offset] = (value & 1) | (old & value & 0x10);
        if (!(value & 1)) s->rx_head = s->rx_count = 0;
    } else if (offset == 0x2c9) {
        if (!(r[0x2c8] & 1) || value != 255) return false;
        if (s->rx_count && !(r[0x2c8] & 0x10)) {
            s->rx_head = (s->rx_head + 1) & 3; s->rx_count--;
        }
    } else if (offset == 0x2ca) {
        r[offset] = value & 1;
        if (!(value & 1)) s->tx_head = s->tx_count = 0;
    } else if (offset == 0x2cb) {
        if (!(r[0x2c1] & 1) || !(r[0x2ca] & 1) || value != 255 || s->tx_count == 4) return false;
        memcpy(s->tx[(s->tx_head + s->tx_count) & 3], r + 24 * 16, 16);
        if (!s->tx_count) s->ticks = 0;
        s->tx_count++;
    } else if (offset == 0x2d7) {
        /* Word write contains SID in bits 12..2. The read value is table
         * row in byte 0 and a one-hot column in byte 1 (figure 25.23).
         */
        unsigned sid = ((unsigned)value << 8 | r[0x2d6]) >> 2 & 0x7ff;
        r[0x2d6] = sid >> 3; r[0x2d7] = 1u << (sid & 7);
    } else r[offset] = value;
    cmu_can_status(s);
    return true;
}
static inline uint32_t cmu_can_arbitration_key(const CmuCan *s, const uint8_t *message)
{
    uint32_t id = cmu_can_get32(message), sid = (id >> 18) & 0x7ff;
    unsigned format = (s->r[0x2c1] >> 1) & 3;
    bool extended = format == 1 || (format == 2 && (id & 0x80000000));
    bool remote = id & 0x40000000;
    /* SID, SRR/RTR, IDE, EID, RTR in wire arbitration order. */
    return sid << 21 | (extended ? 0x180000 | (id & 0x3ffff) << 1 | remote : (uint32_t)remote << 20);
}
/* An explicit virtual bus peer acknowledges valid frames. With no peer, queued
 * transmissions never become successful. This omits error/retry bit timing.
 */
static inline bool cmu_can_tick(CmuCan *s, CmuCanFrame *emitted)
{
    if (!cmu_can_active(s) || !s->ack_peer || ++s->ticks < 32) return false;
    s->ticks = 0;
    uint8_t *r = s->r, *message = NULL;
    unsigned selected = 32;
    if ((r[0x2c1] & 1) && (r[0x2ca] & 1) && s->tx_count) message = s->tx[s->tx_head];
    for (unsigned i = 0; i < ((r[0x2c1] & 1) ? 24u : 32u); i++) {
        if ((r[0x2a0 + i] & 0xc1) != 0x80) continue;
        uint32_t candidate_key = cmu_can_arbitration_key(s, r + i * 16);
        uint32_t current_key = message ? cmu_can_arbitration_key(s, message) : 0;
        unsigned current_number = selected == 32 ? 24u : selected;
        bool earlier = r[0x2c1] & 0x10 ? i < current_number : message &&
            (candidate_key < current_key || (candidate_key == current_key && i < current_number));
        if (!message || earlier) { selected = i; message = r + i * 16; }
    }
    if (!message || message[5] > 8) return false;
    uint32_t id = cmu_can_get32(message);
    *emitted = (CmuCanFrame){.id = id & 0x1fffffff, .length = message[5],
        .extended = ((r[0x2c1] >> 1) & 3) == 1 ||
                    (((r[0x2c1] >> 1) & 3) == 2 && !!(id & 0x80000000)),
        .remote = !!(id & 0x40000000)};
    if (!emitted->extended) emitted->id >>= 18;
    memcpy(emitted->data, message + 6, emitted->length);
    uint32_t enabled = cmu_can_get32(r + 0x22c);
    if (selected < 32) {
        r[0x2a0 + selected] |= 1;
        if (enabled & (1u << selected)) s->events |= CMU_CAN_TX;
    } else {
        s->tx_head = (s->tx_head + 1) & 3; s->tx_count--;
        if ((enabled & (1u << 24)) && (!(enabled & (1u << 25)) || !s->tx_count)) s->events |= CMU_CAN_TF;
    }
    s->transmitted++;
    cmu_can_status(s);
    return true;
}
#endif
