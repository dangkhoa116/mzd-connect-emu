/* SPDX-License-Identifier: GPL-3.0-or-later
 * Board diagnostic hooks for the GNU M16C instruction simulator.
 * Bounded M16C/5M peripherals; not a complete board or cycle model.
 */
#include "defs.h"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <sys/socket.h>
#include <unistd.h>
#include "cpu.h"
#include "mem.h"
#include "int.h"
#include "mcu-can.h"
#include "mcu-can-live.h"

int cmu_probe_requested;
static int active, finished, can_modes;
static unsigned long long steps, max_steps;
static unsigned long reads[0x10000], writes[0x10000];
static unsigned char latches[0x10000], written[0x10000];
static unsigned long pcs[0x100000];
static unsigned initial_pc;
static int gpio_level = -1;
static int timer0_enabled;
static unsigned timer0_count, timer0_reload;
static unsigned long timer0_overflows;
static unsigned long context_loads, context_stores;
static unsigned application_pc;
static unsigned long long application_step;
static unsigned char e2_flash[4096];
static unsigned e2_ticks, e2_command, e2_setup;
static unsigned long e2_reads, e2_programs, e2_erases;
static unsigned long delivered_irqs;
static unsigned prior_i, last_opcode;
static unsigned char spi_input[4096];
static unsigned spi_length, spi_position, spi_delay = 1500000, spi_period = 8, spi_gap = 8192;
static unsigned spi_shift, spi_shift_full, spi_tx_pending, spi_words;
static int spi_fd = -1;
static unsigned char spi_output[20];
static unsigned spi_frames;
/* Opt-in: the live master answers this long after the firmware's own call (P2.5 low). */
static unsigned long long spi_answer, spi_called;
static int spi_call;
static CmuCan can_bus[2];
typedef struct { unsigned long long step; unsigned bus; CmuCanFrame frame; } CanInput;
static CanInput can_input[256];
static unsigned can_input_count, can_input_position;
static int can_fd = -1;
static int trace_can;
static unsigned long long can_trace_until;
typedef struct { unsigned source, destination, remaining, reload; } Dma;
static Dma dma[4];
static unsigned long dma_transfers[4];
static const char *reason = "simulator-exit";

static int sfr(unsigned address)
{
    return address < 0x400 || (address >= 0xd000 && address < 0xd800);
}

static void summary(void)
{
    trace = 0;
    unsigned unique = 0, hottest = 0;
    for (unsigned i = 0; i < 0x100000; i++) {
        if (pcs[i]) unique++;
        if (pcs[i] > pcs[hottest]) hottest = i;
    }
    printf("\nCMU_MCU_RESULT {\"reason\":\"%s\",\"instructions\":%llu,"
           "\"unique_pcs\":%u,\"initial_pc\":%u,\"final_pc\":%lu,"
           "\"hottest_pc\":%u,\"hottest_count\":%lu,"
           "\"can_mode_model\":%s,\"gpio_input_level\":%d,"
           "\"timer0_instruction_ticks\":%s,\"timer0_overflows\":%lu,\"complete_mcu\":false,"
           "\"application_entry_pc\":%u,"
           "\"application_entry_step\":%llu,\"context_loads\":%lu,\"context_stores\":%lu,"
           "\"delivered_irqs\":%lu,\"e2_reads\":%lu,\"e2_programs\":%lu,\"e2_erases\":%lu,"
           "\"spi_words\":%u,\"dma_transfers\":[%lu,%lu,%lu,%lu],"
           "\"spi_live_frames\":%u,\"spi_master_connected\":%s,"
           "\"can_received\":[%llu,%llu],\"can_transmitted\":[%llu,%llu],"
           "\"flags\":%u,\"isp\":%u,\"usp\":%u,\"r0\":%u,\"r1\":%u,\"a0\":%u,\"a1\":%u,"
           "\"mmio\":[", reason, steps, unique,
           initial_pc, regs.r_pc, hottest, pcs[hottest],
           can_modes ? "true" : "false", gpio_level,
           timer0_enabled ? "true" : "false", timer0_overflows,
           application_pc, application_step, context_loads, context_stores,
           delivered_irqs, e2_reads, e2_programs, e2_erases, spi_words,
           dma_transfers[0], dma_transfers[1], dma_transfers[2], dma_transfers[3],
           spi_frames, spi_fd >= 0 ? "true" : "false",
           (unsigned long long)can_bus[0].received, (unsigned long long)can_bus[1].received,
           (unsigned long long)can_bus[0].transmitted, (unsigned long long)can_bus[1].transmitted,
           get_reg(flags), get_reg(isp), get_reg(usp), get_reg(r0), get_reg(r1),
           get_reg(a0), get_reg(a1));
    int separator = 0;
    for (unsigned i = 0; i < 0x10000; i++) {
        if (!reads[i] && !writes[i]) continue;
        printf("%s{\"address\":%u,\"reads\":%lu,\"writes\":%lu,\"value\":%u}",
               separator++ ? "," : "", i, reads[i], writes[i], latches[i]);
    }
    puts("]}");
}

static void stop(const char *why)
{
    reason = why;
    finished = 1;
    exit(2);
}

/* Initial values from R01UH0099EJ0110, sections 4 and 25.
 * Other SFRs use explicit diagnostic register latches after writes. Their
 * side effects are unimplemented outside the explicit peripherals below.
 */
void cmu_probe_begin(void)
{
    const char *limit = getenv("CMU_MCU_MAX_STEPS");
    char *end;
    if (!cmu_probe_requested) return;
    max_steps = strtoull(limit ? limit : "100000", &end, 10);
    if (*end || !max_steps || max_steps > 1000000000) exit(64);
    can_modes = getenv("CMU_MCU_CAN_MODES") != NULL;
    trace_can = getenv("CMU_MCU_TRACE_CAN") != NULL;
    timer0_enabled = getenv("CMU_MCU_TIMER0") != NULL;
    const char *gpio = getenv("CMU_MCU_GPIO_INPUT");
    if (gpio) {
        unsigned long value = strtoul(gpio, &end, 0);
        if (*end || value > 255) exit(64);
        gpio_level = value;
    }
    initial_pc = regs.r_pc;
    const unsigned short clock_reset[][2] = {
        {4, 0}, {5, 8}, {6, 0x48}, {7, 0x20}, {10, 0}, {12, 2},
        {16, 0}, {18, 3}, {21, 0}, {24, 2}, {25, 8}, {28, 0x12}, {30, 1},
        {0x324, 0}, {0x80, 0}, {0x81, 0}, {0x82, 0}, {0x83, 0},
        {0x88, 0}, {0x89, 0}, {0x8c, 0}, {0x8d, 0},
        {0x90, 0}, {0x92, 0}, {0x94, 0}, {0xa1, 0},
        {0x204, 0}, {0x205, 0}, {0x206, 0}, {0x207, 0},
        {0x353, 0xf8}, {0x354, 255}, {0x355, 255}, {0x356, 255}, {0x357, 255},
        {0x358, 0}, {0x359, 0x7d}, {0x35a, 0x10}, {0x35b, 0}, {0x35c, 0}, {0x35d, 0},
        {0x37f, 0}, {0x161, 0}, {0x162, 0}, {0x163, 0}, {0x164, 0}, {0x165, 0},
        {0x168, 0}, {0x169, 0}, {0x16a, 0}, {0x16b, 0}, {0x16c, 0}, {0x16d, 0},
        {0x16e, 0}, {0x170, 0}, {0x171, 0}, {0x172, 0}, {0x173, 0}, {0x174, 0}
    };
    /* Undefined reset bits choose zero; clock side effects remain unmodeled. */
    for (unsigned i = 0; i < sizeof(clock_reset)/sizeof(*clock_reset); i++) {
        latches[clock_reset[i][0]] = clock_reset[i][1];
        written[clock_reset[i][0]] = 1;
    }
    for (unsigned port = 0x3e0; port <= 0x3f0; port += 4) {
        written[port + 2] = written[port + 3] = 1;
    }
    written[0x3f6] = 1;
    /* Interrupt-control reset bits, table 4.3; no pending request at reset. */
    for (unsigned address = 0x41; address <= 0x5f; address++) written[address] = 1;
    written[0x69] = written[0x6a] = 1;
    for (unsigned base = 0xd4c0; base <= 0xd7c0; base += 0x300) {
        latches[base] = 5; latches[base + 2] = 5;
        latches[base + 8] = 0x80; latches[base + 10] = 0x80;
        latches[base + 18] = 0x80;
        for (unsigned i = 0; i < 4; i++) written[base + i] = 1;
        written[base + 8] = written[base + 10] = written[base + 18] = 1;
    }
    if (can_modes) {
        cmu_can_init(&can_bus[0], latches + 0xd500);
        cmu_can_init(&can_bus[1], latches + 0xd200);
        for (unsigned bus = 0; bus < 2; bus++) {
            unsigned base = bus ? 0xd200 : 0xd500;
            /* Mailbox RAM has undefined reset contents; this scenario selects zero. */
            for (unsigned i = 0; i < 0x200; i++) written[base + i] = 1;
        }
        const char *ack = getenv("CMU_MCU_CAN_ACK_PEERS");
        if (ack) {
            unsigned mask = strtoul(ack, &end, 0);
            if (*end || mask > 3) exit(64);
            for (unsigned bus = 0; bus < 2; bus++) can_bus[bus].ack_peer = !!(mask & (1u << bus));
        }
        const char *path = getenv("CMU_MCU_CAN_INPUT");
        if (path) {
            FILE *input = fopen(path, "r");
            char line[128], bytes[18], extra;
            if (!input) exit(64);
            while (fgets(line, sizeof(line), input)) {
                unsigned flags;
                if (can_input_count == 256) exit(64);
                CanInput *event = &can_input[can_input_count];
                if (sscanf(line, "%llu %u %x %u %17s %c", &event->step, &event->bus,
                           &event->frame.id, &flags, bytes, &extra) != 5 || event->bus > 1 ||
                    event->step > 1000000000 || flags > 3 ||
                    (can_input_count && event->step < can_input[can_input_count - 1].step)) exit(64);
                event->frame.extended = flags & 1; event->frame.remote = flags & 2;
                unsigned length = strcmp(bytes, "-") ? strlen(bytes) : 0;
                if ((length & 1) || length > 16 ||
                    event->frame.id > (event->frame.extended ? 0x1fffffffu : 0x7ffu)) exit(64);
                event->frame.length = length / 2;
                for (unsigned i = 0; i < length; i++)
                    if (!((bytes[i] >= '0' && bytes[i] <= '9') || (bytes[i] >= 'a' && bytes[i] <= 'f') ||
                          (bytes[i] >= 'A' && bytes[i] <= 'F'))) exit(64);
                for (unsigned i = 0; i < length / 2; i++) {
                    char pair[3] = {bytes[i * 2], bytes[i * 2 + 1], 0};
                    event->frame.data[i] = strtoul(pair, NULL, 16);
                }
                can_input_count++;
            }
            if (ferror(input)) exit(64);
            fclose(input);
        }
        const char *live = getenv("CMU_MCU_CAN_FD");
        if (live) {
            long fd = strtol(live, &end, 10);
            if (path || *end || fd < 3 || fd > 1048576) exit(64);
            can_fd = fd;
        }
    }
    /* Supplied update's separate E2dataFlash image, not CPU-visible RAM. */
    for (unsigned i = 0; i < sizeof(e2_flash); i++) e2_flash[i] = mem_get_qi(0x14000 + i);
    const char *spi_path = getenv("CMU_MCU_SPI_INPUT");
    const char *spi_descriptor = getenv("CMU_MCU_SPI_FD");
    if (spi_descriptor) {
        if (spi_path) exit(64);
        long fd = strtol(spi_descriptor, &end, 10);
        if (*end || fd < 3 || fd > 1048576) exit(64);
        spi_fd = fd;
        spi_gap = 65536;
        const char *answer = getenv("CMU_MCU_SPI_ON_CALL");
        if (answer) spi_answer = strtoull(answer, 0, 10);
        setvbuf(stdout, NULL, _IOLBF, 0);
    }
    if (spi_path) {
        const char *period = getenv("CMU_MCU_SPI_WORD_TICKS");
        const char *gap = getenv("CMU_MCU_SPI_FRAME_GAP_TICKS");
        if (period) {
            spi_period = strtoul(period, &end, 10);
            if (*end || !spi_period || spi_period > 1000000) exit(64);
        }
        if (gap) {
            spi_gap = strtoul(gap, &end, 10);
            if (*end || !spi_gap || spi_gap > 1000000) exit(64);
        }
        FILE *input = fopen(spi_path, "rb");
        if (!input) exit(64);
        spi_length = fread(spi_input, 1, sizeof(spi_input), input);
        if (!feof(input) && fgetc(input) != EOF) exit(64);
        fclose(input);
    }
    active = 1;
    atexit(summary);
}

void cmu_probe_before_step(void)
{
    if (!active) return;
    if (trace_can) trace = steps < can_trace_until && !(regs.r_pc >= 0xcd3ec && regs.r_pc <= 0xcd3fe);
    if (steps >= max_steps) stop("instruction-limit");
    if (regs.r_pc >= 0x100000) stop("invalid-pc");
    m32c_opcode_pc = regs.r_pc;
    prior_i = !!(regs.r_flags & FLAGBIT_I);
    last_opcode = mem_get_qi(regs.r_pc);
    pcs[regs.r_pc]++;
    steps++;
    if (!application_pc && regs.r_pc >= 0xc0000 && regs.r_pc < 0xff000) {
        application_pc = regs.r_pc;
        application_step = steps;
    }
}

int cmu_probe_read(unsigned address, unsigned char *value)
{
    if (active && ((address >= 0x5400 && address < 0xd000) ||
                   (address >= 0xd800 && address < 0xe000))) stop("unmapped-memory-read");
    if (!active || !sfr(address)) return 0;
    reads[address]++;
    if (can_modes && (address == 0xd7d2 || address == 0xd4d2)) {
        unsigned bus = address == 0xd7d2 ? 0 : 1;
        *value = cmu_can_read(&can_bus[bus], 0x2d2);
        return 1;
    }
    if (timer0_enabled && (address == 0x326 || address == 0x327)) {
        *value = address == 0x326 ? timer0_count & 255 : timer0_count >> 8;
        return 1;
    }
    /* Explicit synthetic input level only; PD=1 selects the output latch. */
    if ((address >= 0x3e0 && address <= 0x3f1 && (address & 3) < 2) ||
        address == 0x3f4) {
        unsigned direction = latches[address + 2];
        if (gpio_level < 0 && direction != 255) stop("unconnected-gpio-input");
        *value = (latches[address] & direction) | (gpio_level & ~direction);
        return 1;
    }
    if (!written[address]) {
        fprintf(stderr, "CMU MCU: unsupported SFR read @0x%04x pc=0x%05x\n",
                address, m32c_opcode_pc);
        stop("unsupported-sfr-read");
    }
    *value = latches[address];
    if (address == 0x356) latches[0x35c] &= ~0x20;
    return 1;
}

static void e2_finish(void)
{
    unsigned address = latches[0x80] | ((unsigned)latches[0x81] << 8) |
                       ((unsigned)latches[0x82] << 16);
    unsigned ecc = !!(latches[0x90] & 0x80);
    unsigned size = ecc ? 2048 : 4096;
    unsigned offset = address - 0x14000;
    latches[0xa1] |= 0x80;
    if (e2_command == 0) return; /* Operating-mode/reset transition. */
    if (offset >= size || (!ecc && (offset & 1))) {
        /* Reject invalid program/erase through the hardware error status. */
        if (e2_command == 0x40) latches[0xa1] |= 0x10;
        else if (e2_command == 0xd0) latches[0xa1] |= 0x20;
        else stop("invalid-e2-read-address");
        if (latches[0x92] & 1) latches[0x41] |= 8;
        return;
    }
    if (e2_command == 0xf3) {
        latches[0x8c] = e2_flash[offset];
        latches[0x8d] = ecc ? 0 : e2_flash[offset + 1];
        e2_reads++;
    } else if (e2_command == 0x40) {
        if (!(latches[0x90] & 4)) stop("e2-program-disabled");
        unsigned value = latches[0x8c] | ((unsigned)latches[0x8d] << 8);
        if ((e2_flash[offset] & value) != (value & 255) ||
            (!ecc && (e2_flash[offset + 1] & (value >> 8)) != (value >> 8))) {
            latches[0xa1] |= 0x10;
        } else {
            e2_flash[offset] &= value;
            if (!ecc) e2_flash[offset + 1] &= value >> 8;
            e2_programs++;
        }
    } else if (e2_command == 0xd0) {
        if (!(latches[0x90] & 4)) stop("e2-erase-disabled");
        unsigned block = ecc ? 16 : 32;
        memset(e2_flash + (offset & ~(block - 1)), 255, block);
        e2_erases++;
    } else stop("unsupported-e2-command");
    if (latches[0x92] & 1) latches[0x41] |= 8;
}

static void e2_write(unsigned address, unsigned char value)
{
    if (address == 0x90) {
        latches[0x94] = value & 1;
        latches[0xa1] = 0;
        e2_command = e2_setup = 0;
        e2_ticks = (value & 1) ? 4 : 0;
    } else if (address == 0x89) {
        unsigned command = latches[0x88] | ((unsigned)value << 8);
        if (!(latches[0x90] & 1)) stop("e2-command-while-stopped");
        if (e2_ticks) stop("e2-command-while-busy");
        if (command == 0x50) {
            latches[0xa1] = 0x80;
            e2_setup = 0;
        } else if (command == 0x20 || command == 0x40) {
            e2_setup = command;
        } else if (command == 0xf3 || (command == 0xd0 && e2_setup == 0x20)) {
            e2_command = command;
            latches[0xa1] &= ~0x80;
            e2_ticks = 4;
            e2_setup = 0;
        } else stop("unsupported-e2-command");
    } else if (address == 0x8d && e2_setup == 0x40) {
        e2_command = 0x40;
        latches[0xa1] &= ~0x80;
        e2_ticks = 4;
        e2_setup = 0;
    }
}

int cmu_probe_write(unsigned address, unsigned char value)
{
    if (!active) return 0;
    if ((address >= 0x5400 && address < 0xd000) ||
        (address >= 0xd800 && address < 0xe000)) stop("unmapped-memory-write");
    if (address >= 0xe000) stop("unsupported-flash-write");
    if (!sfr(address)) return 0;
    writes[address]++;
    if (address == 0x3e4 && !(value & 0x20) && (latches[address] & 0x20)) {
        spi_call = 1;
        spi_called = steps;
    }
    if (can_modes && address >= 0xd200 && address < 0xd800) {
        unsigned bus = address >= 0xd500 ? 0 : 1;
        unsigned base = bus ? 0xd200 : 0xd500;
        if (!cmu_can_write(&can_bus[bus], address - base, value)) stop("unsupported-can-register-write");
        written[address] = 1;
        return 1;
    }
    if (address == 0x35c) {
        latches[address] &= value; /* Read-then-write-zero clear. */
        return 1;
    }
    unsigned previous = latches[address];
    latches[address] = value;
    written[address] = 1;
    if (address == 0x90 || address == 0x89 || address == 0x8d) e2_write(address, value);
    if (address == 0x35b && (value & 0x10) && !(previous & 0x10)) {
        /* TE rising starts with an empty data register (23.2.8 TDRE). */
        spi_tx_pending = spi_shift_full = 0;
        latches[0x35c] |= 0x80;
    }
    if (address == 0x354 || address == 0x355) {
        spi_tx_pending = 1;
        latches[0x35c] &= ~0xc0;
    }
    if (address >= 0x180 && address <= 0x1bc) {
        unsigned channel = (address - 0x180) >> 4;
        unsigned base = 0x180 + channel * 16;
        if ((address & 15) == 8 || (address & 15) == 9) {
            dma[channel].reload = latches[base + 8] | ((unsigned)latches[base + 9] << 8);
        }
        if ((address & 15) == 12 && (value & 8)) {
            dma[channel].source = latches[base] | ((unsigned)latches[base + 1] << 8) |
                                  ((unsigned)(latches[base + 2] & 15) << 16);
            dma[channel].destination = latches[base + 4] | ((unsigned)latches[base + 5] << 8) |
                                       ((unsigned)(latches[base + 6] & 15) << 16);
            dma[channel].remaining = dma[channel].reload;
        }
    }
    if (timer0_enabled && (address == 0x326 || address == 0x327)) {
        timer0_reload = latches[0x326] | ((unsigned)latches[0x327] << 8);
        timer0_count = timer0_reload;
    }
    return 1;
}

/* Suppress generic simulator semihosting and reference-board devices, including
 * host syscalls at 0x400 (RAM on this chip) and UART-at-0x3aa emulation.
 */
int cmu_probe_active(void) { return active && !finished; }

/* One externally clocked word. The caller controls clock spacing; no clocks
 * occur without an explicit master. Data is returned before the receive event.
 */
unsigned cmu_probe_spi_clock(unsigned input, unsigned bits)
{
    if (!active || !(latches[0x35b] & 8)) stop("spi-receiver-disabled");
    unsigned configured = latches[0x353] & 15;
    if (!configured) configured = 16;
    if ((bits != 8 && bits != 16) || bits != configured) stop("unsupported-spi-frame-bits");
    if (latches[0x358] & 0x20) stop("spi-master-not-connected");
    if (latches[0x35a] & 0x80) stop("spi-lsb-first-unimplemented");
    spi_words++;
    unsigned output = spi_shift_full && (latches[0x35b] & 0x10) ? spi_shift : 0xffff;
    if (latches[0x35c] & 0x20) latches[0x35c] |= 4; /* Overrun: retain old data. */
    else {
        latches[0x356] = input & 255;
        latches[0x357] = input >> 8;
        latches[0x35c] |= 0x20;
    }
    spi_shift_full = 0;
    /* TEND means both the shifter and TDR are empty, not merely word end. */
    if (!spi_tx_pending) latches[0x35c] |= 0x40;
    else latches[0x35c] &= ~0x40;
    return output & (bits == 8 ? 255 : 65535);
}

/* Fixed 20-byte, full-duplex laboratory transport. The host passes a connected
 * Unix socket; no network listener or protocol/application reply is invented.
 * Between requests this diagnostic pauses CPU/peripheral time, explicitly.
 */
static void spi_socket_transfer(unsigned char *data, int sending)
{
    unsigned offset = 0;
    while (offset < 20) {
        ssize_t count = sending ? send(spi_fd, data + offset, 20 - offset, MSG_NOSIGNAL) :
                                  recv(spi_fd, data + offset, 20 - offset, 0);
        if (count < 0 && errno == EINTR) continue;
        if (!count) stop(offset ? "truncated-spi-transport" : "spi-transport-closed");
        if (count < 0) stop("spi-transport-error");
        offset += count;
    }
}

/* One peripheral source tick per decoded instruction, not M16C cycle timing. */
void cmu_probe_after_step(void)
{
    if (active && e2_ticks && !--e2_ticks) e2_finish();
    if (!active) return;
    if (can_modes) {
        while (can_input_position < can_input_count && steps >= can_input[can_input_position].step) {
            const CanInput *event = &can_input[can_input_position++];
            bool accepted = cmu_can_receive(&can_bus[event->bus], &event->frame, steps & 65535);
            if (trace_can && !can_trace_until && accepted) can_trace_until = steps + 200000;
            printf("CMU_MCU_CAN_RX bus=%u id=0x%x accepted=%u step=%llu\n", event->bus,
                   event->frame.id, accepted, steps);
        }
        /* At most one live frame per this many steps: the firmware must empty four FIFO entries. */
        if (can_fd >= 0 && steps % CMU_CAN_LIVE_STEPS == 0) {
            unsigned bus;
            CmuCanFrame frame;
            int got = cmu_can_live_receive(can_fd, &bus, &frame);
            if (got < 0) stop("can-bridge-closed");
            if (got) cmu_can_receive(&can_bus[bus], &frame, steps & 65535);
        }
        for (unsigned bus = 0; bus < 2; bus++) {
            CmuCanFrame emitted;
            if (cmu_can_tick(&can_bus[bus], &emitted)) {
                if (can_fd >= 0) cmu_can_live_send(can_fd, bus, &emitted);
                printf("CMU_MCU_CAN_TX bus=%u id=0x%x length=%u data=", bus, emitted.id, emitted.length);
                for (unsigned i = 0; i < emitted.length; i++) printf("%02x", emitted.data[i]);
                printf(" step=%llu\n", steps);
            }
            unsigned events = can_bus[bus].events;
            /* Shared CAN1/UART routes require their documented IFSR selections. */
            if (events & CMU_CAN_RX) {
                unsigned ic = bus ? 0x6b : 0x75;
                if (!bus || (latches[0x206] & 8)) latches[ic] |= 8;
            }
            if (events & CMU_CAN_TX) {
                unsigned ic = bus ? 0x6c : 0x76;
                if (!bus || (latches[0x206] & 0x10)) latches[ic] |= 8;
            }
            if (events & CMU_CAN_RF) {
                unsigned ic = bus ? 0x6d : 0x77;
                if (!bus || (latches[0x204] & 0x40)) latches[ic] |= 8;
            }
            if (events & CMU_CAN_TF) {
                unsigned ic = bus ? 0x6e : 0x78;
                if (!bus || (latches[0x206] & 0x20)) latches[ic] |= 8;
            }
            can_bus[bus].events = 0;
        }
    }
    if (spi_tx_pending && !spi_shift_full && (latches[0x35b] & 0x10)) {
        spi_shift = latches[0x354] | ((unsigned)latches[0x355] << 8);
        spi_shift_full = 1;
        spi_tx_pending = 0;
        latches[0x35c] |= 0x80;
    }
    /* The live diagnostic master waits for both firmware DMA buffers to be
     * armed. Periodic host slots alone are not proof of MCU readiness. GPIO
     * wire mapping/edge timing still needs a separate physical-board model.
     */
    if (spi_fd >= 0 && spi_position == spi_length &&
        (spi_answer ? spi_call && steps >= spi_called + spi_answer : steps >= spi_delay) &&
        (latches[0x35b] & 0x18) == 0x18 && spi_shift_full &&
        (latches[0x18c] & 8) && dma[0].remaining == 19) {
        spi_socket_transfer(spi_input, 0);
        spi_position = spi_call = 0;
        spi_length = 20;
        if (spi_answer) spi_delay = 0;
    }
    if (spi_position < spi_length && steps >= spi_delay && (latches[0x35b] & 8)) {
        unsigned bits = latches[0x353] & 15;
        if (!bits) bits = 16;
        unsigned input = spi_input[spi_position++];
        if (bits == 16) {
            if (spi_position == spi_length) stop("truncated-spi-word");
            input = (input << 8) | spi_input[spi_position++];
        }
        unsigned output = cmu_probe_spi_clock(input, bits);
        if (spi_fd >= 0) {
            if (bits != 8) stop("spi-live-transport-requires-byte-mode");
            spi_output[spi_position - 1] = output;
            if (spi_position == 20) {
                spi_socket_transfer(spi_output, 1);
                if (spi_answer && send(spi_fd, &steps, sizeof(steps), MSG_NOSIGNAL) != sizeof(steps))
                    stop("spi-master-gone");
                spi_frames++;
            }
        }
        printf("CMU_MCU_SPI bits=%u rx=0x%04x tx=0x%04x step=%llu\n", bits, input, output, steps);
        /* Explicit master scenario: 20-byte VIP bursts, then an idle gap. */
        spi_delay = steps + ((spi_position % 20) ? spi_period : spi_gap);
    }
    const unsigned selectors[] = {0x398, 0x39a, 0x390, 0x392};
    const unsigned dma_ic[] = {0x4b, 0x4c, 0x69, 0x6a};
    for (unsigned channel = 0; channel < 4; channel++) {
        unsigned base = 0x180 + channel * 16, control = latches[base + 12];
        unsigned source = latches[selectors[channel]] & 0x5f;
        if (!(control & 8)) continue;
        unsigned request = ((source == 0x52) && (latches[0x35c] & 0x20)) ||
                           ((source == 0x53) && (latches[0x35c] & 0x80) && (latches[0x35b] & 0x10));
        if (!request) continue;
        latches[base + 12] &= ~4; /* DMAS clears when transfer starts. */
        unsigned width = (control & 1) ? 1 : 2;
        unsigned value = width == 1 ? mem_get_qi(dma[channel].source) : mem_get_hi(dma[channel].source);
        if (width == 1) mem_put_qi(dma[channel].destination, value);
        else mem_put_hi(dma[channel].destination, value);
        if (control & 0x10) dma[channel].source = (dma[channel].source + width) & 0xfffff;
        if (control & 0x20) dma[channel].destination = (dma[channel].destination + width) & 0xfffff;
        if (!dma[channel].remaining) {
            latches[dma_ic[channel]] |= 8;
            written[dma_ic[channel]] = 1;
            if (control & 2) {
                dma[channel].remaining = dma[channel].reload;
                dma[channel].source = latches[base] | ((unsigned)latches[base + 1] << 8) |
                                      ((unsigned)(latches[base + 2] & 15) << 16);
                dma[channel].destination = latches[base + 4] | ((unsigned)latches[base + 5] << 8) |
                                           ((unsigned)(latches[base + 6] & 15) << 16);
            } else {
                dma[channel].remaining = 0xffff;
                latches[base + 12] &= ~8;
            }
        } else dma[channel].remaining--;
        latches[base + 8] = dma[channel].remaining & 255;
        latches[base + 9] = dma[channel].remaining >> 8;
        dma_transfers[channel]++;
    }
    if (latches[0x204] & 0x10) {
        unsigned enable = latches[0x35b], status = latches[0x35c];
        unsigned request = ((enable & 1) && (status & 1)) ||
                           ((enable & 0x20) && (status & 0x24)) ||
                           (enable & status & 0xc0);
        latches[0x42] = (latches[0x42] & ~8) | (request ? 8 : 0);
    }
    if (timer0_enabled && (latches[0x320] & 1)) {
        if (latches[0x336] != 0) stop("unsupported-timer0-mode-or-prescaler");
        if (timer0_count) timer0_count--;
        else {
            timer0_count = timer0_reload;
            timer0_overflows++;
            latches[0x55] |= 8;
        }
    }
    if (!(regs.r_flags & FLAGBIT_I) || (!prior_i && last_opcode != 0xfb)) return;
    unsigned priority = (regs.r_flags >> 12) & 7;
    /* Tables 12.6/12.7 and figure 12.8, ordered by hardware tie priority. */
    const unsigned sources[][2] = {{56, 0x78}, {54, 0x76}, {55, 0x77}, {46, 0x6e}, {44, 0x6c},
        {42, 0x6a}, {53, 0x75}, {45, 0x6d}, {43, 0x6b}, {41, 0x69}, {12, 0x4c},
        {21, 0x55}, {11, 0x4b}, {2, 0x42}, {1, 0x41}};
    unsigned count = sizeof(sources) / sizeof(*sources), selected = count;
    for (unsigned i = 0; i < count; i++) {
        unsigned ic = latches[sources[i][1]];
        if ((ic & 8) && (ic & 7) > priority) {
            priority = ic & 7;
            selected = i;
        }
    }
    if (selected < count) {
        trigger_peripheral_interrupt(sources[selected][0], sources[selected][1]);
        delivered_irqs++;
    }
}

/* REJ09B0137-0400Z, LDCTX/STCTX: task byte indexes a 2-byte ROM table.
 * Byte 0 selects R0,R1,R2,R3,A0,A1,SB,FB; byte 1 is SP adjustment.
 * Register slots retain fixed 2-byte offsets even for an unselected register.
 */
void cmu_probe_context(int load, unsigned task_address, unsigned table_address)
{
    const reg_id order[] = {r0, r1, r2, r3, a0, a1, sb, fb};
    unsigned entry = (table_address + 2 * mem_get_qi(task_address)) & 0xfffff;
    unsigned mask = mem_get_qi(entry);
    unsigned adjustment = mem_get_qi((entry + 1) & 0xfffff);
    unsigned stack = get_reg(sp);
    if (!load) stack = (stack - adjustment) & 0xffff;
    for (unsigned i = 0; i < 8; i++) {
        if (!(mask & (0x80 >> i))) continue;
        unsigned address = (stack + 2 * i) & 0xffff;
        if (load) put_reg(order[i], mem_get_hi(address));
        else mem_put_hi(address, get_reg(order[i]));
    }
    put_reg(sp, load ? (stack + adjustment) & 0xffff : stack);
    if (load) context_loads++;
    else context_stores++;
}
