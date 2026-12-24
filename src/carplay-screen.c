/* SPDX-License-Identifier: GPL-2.0-or-later
 * The two ends of a CarPlay picture stream, for the lab guest only.
 *
 * receive PORT            Loads the ORIGINAL AirPlay and CarPlay libraries as carplayd
 *                         does and calls their exported functions in the order of a
 *                         session: player, session key, receive loop. The libraries do
 *                         all the work. One session for each connection.
 * send PORT FILE [N]      Stands in for the phone: N pictures of an H.264 file at 30 per
 *                         second, in the frames that receive loop reads.
 *
 * Pairing, authentication and discovery are left out: both ends use a fixed lab key.
 * So is the control connection; what the loop asks of the phone there is only counted.
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <dlfcn.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

typedef void *Handle;
enum { WIDTH = 800, HEIGHT = 480, RATE = 30, SILENCE = 30 };
static const uint8_t KEY[16] = "lab picture key", IV[16] = "lab first block";

static __attribute__((noreturn)) void failure(const char *step, int code)
{
    printf("CARPLAY FAIL %s %d\n", step, code);
    fflush(stdout);
    _exit(20);
}

static void *load(const char *name)
{
    void *library = dlopen(name, RTLD_LAZY | RTLD_GLOBAL);

    if (!library) {
        printf("%s\n", dlerror());
        failure(name, 0);
    }
    return library;
}

static void *function(const char *name)
{
    void *address = dlsym(RTLD_DEFAULT, name);

    if (!address)
        failure(name, 0);
    return address;
}
#define CALL(result, name, arguments) ((result (*) arguments) function(name))

/* The car's C library has no name for the current strtol(). */
static int number(const char *text)
{
    int value = 0;

    while (*text >= '0' && *text <= '9')
        value = value * 10 + *text++ - '0';
    return value;
}

static struct sockaddr_in address(const char *port)
{
    struct sockaddr_in at = { .sin_family = AF_INET, .sin_port = htons(number(port)) };

    at.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    return at;
}

/* The three members of a session that the picture code reads, at the library's offsets. */
static uint32_t session_data[0x1804 / 4], server_data[0x88 / 4];
enum { SESSION_SERVER = 12 / 4, SESSION_SCREEN = 0x1800 / 4 };
static unsigned wanted;

/* libAirPlay.so finds this one first. Its own sends the request over the control connection. */
int AirPlayReceiverSessionForceKeyFrame(Handle session, void *done, void *context)
{
    (void)session; (void)done; (void)context;
    wanted++;
    return 0;
}

/* AirPlayReceiverSessionScreen_*, as the session thread of libAirPlay.so calls them. */
static void session(int connection)
{
    Handle screen = NULL, network = NULL, options;
    int code = CALL(int, "AirPlayReceiverSessionScreen_Create", (Handle *))(&screen);

    if (code)
        failure("create", code);
    /* The phone's setup message; without a latency in it the library takes its own. */
    options = CALL(Handle, "CFDictionaryCreateMutable", (Handle, int, Handle, Handle))(NULL, 0, NULL, NULL);
    code = CALL(int, "AirPlayReceiverSessionScreen_Setup", (Handle, Handle))(screen, options);
    if (code)
        failure("setup", code);
    code = CALL(int, "AirPlayReceiverSessionScreen_SetSecurityInfo",
                (Handle, const uint8_t *, const uint8_t *))(screen, KEY, IV);
    if (code)
        failure("key", code);
    code = CALL(int, "NetSocket_CreateWithNative", (Handle *, int))(&network, connection);
    if (code)
        failure("socket", code);
    session_data[SESSION_SERVER] = (uint32_t)(uintptr_t)server_data;
    session_data[SESSION_SCREEN] = (uint32_t)(uintptr_t)screen;
    CALL(void, "AirPlayReceiverSessionScreen_SetEventHandler",
         (Handle, Handle, Handle, Handle))(screen, NULL, session_data, NULL);
    /* carplayd's call when the car gives its screen to the phone. */
    CALL(void, "AirPlayReceiverSessionSetScreenResourceState", (Handle, int, Handle))(session_data, 0, NULL);
    wanted = 0;
    code = CALL(int, "AirPlayReceiverSessionScreen_StartSession", (Handle, Handle))(screen, NULL);
    printf("CARPLAY SESSION %d\n", code);
    if (!code) {
        code = CALL(int, "AirPlayReceiverSessionScreen_ProcessFrames",
                    (Handle, Handle, int))(screen, network, SILENCE);
        /* Its count of errors from the player, and of its requests for a new key frame. */
        printf("CARPLAY SESSION_END %d refused=%u keyframes=%u\n", code, *(uint32_t *)((char *)screen + 20), wanted);
    }
    CALL(void, "AirPlayReceiverSessionScreen_StopSession", (Handle))(screen);
    CALL(void, "AirPlayReceiverSessionScreen_Delete", (Handle))(screen);
    CALL(int, "NetSocket_Delete", (Handle))(network);
}

static __attribute__((noreturn)) void receive(const char *port)
{
    static const char *const libraries[] = {
        "libCoreUtils.so", "libdns_sd.so", "libaacdec.so", "libopus.so.0", "libCarPlayPlatform.so",
        "libAirPlaySupport.so", "libAirPlay.so"
    };
    static uint16_t config[0x1000];     /* carplayd's; the player reads two numbers */
    struct sockaddr_in at = address(port);
    int listener = socket(AF_INET, SOCK_STREAM, 0), on = 1, code;

    for (unsigned i = 0; i < sizeof(libraries) / sizeof(*libraries); i++)
        load(libraries[i]);
    config[0x294 / 2] = WIDTH;
    config[0x296 / 2] = HEIGHT;
    code = CALL(int, "CarPlayScreenInit", (const void *))(config);
    if (code)
        failure("player", code);
    setsockopt(listener, SOL_SOCKET, SO_REUSEADDR, &on, sizeof(on));
    if (bind(listener, (struct sockaddr *)&at, sizeof(at)) || listen(listener, 1))
        failure("listen", 0);
    printf("CARPLAY READY\n");
    for (;;) {
        int connection = accept(listener, NULL, NULL);

        if (connection < 0)
            failure("accept", 0);
        session(connection);
    }
}

static void put32(uint8_t *to, uint32_t value)
{
    for (int i = 0; i < 4; i++)
        to[i] = value >> (8 * i);
}

static void whole(int connection, const uint8_t *data, size_t size)
{
    while (size) {
        ssize_t sent = send(connection, data, size, MSG_NOSIGNAL);

        if (sent <= 0) {
            printf("CARPLAY SEND_CLOSED\n");
            exit(3);
        }
        data += sent;
        size -= sent;
    }
}

/* 128 bytes: body size, kind (0 picture, 1 decoder configuration), then the picture size as floats. */
static void frame(int connection, unsigned kind, const uint8_t *body, uint32_t size)
{
    uint8_t header[128] = { 0 };
    float dimension[2] = { WIDTH, HEIGHT };

    put32(header, size);
    header[4] = kind;
    memcpy(header + 16, dimension, sizeof(dimension));
    whole(connection, header, sizeof(header));
    whole(connection, body, size);
}

/* Next NAL unit after a start code, or NULL. */
static uint8_t *unit(uint8_t **at, uint8_t *end, uint32_t *size)
{
    uint8_t *start = *at, *next;

    while (start + 3 < end && (start[0] || start[1] || start[2] != 1))
        start++;
    if (start + 3 >= end)
        return NULL;
    start += 3;
    for (next = start; next < end; next++)
        if (next + 3 <= end && !next[0] && !next[1] && next[2] <= 1)
            break;
    *at = next;
    *size = next - start;
    return start;
}

static int transmit(const char *port, const char *name, int pictures)
{
    static uint8_t cipher[4096], configuration[256];
    struct sockaddr_in at = address(port);
    int connection = socket(AF_INET, SOCK_STREAM, 0), sent = 0;
    uint8_t *data, *end, *from, *nal, *sps = NULL;
    uint32_t size, sps_size = 0;
    struct timespec due;
    FILE *file = fopen(name, "rb");
    long length;

    load("libCoreUtils.so");
    if (!file || fseek(file, 0, SEEK_END) || (length = ftell(file)) <= 0)
        failure("file", 0);
    rewind(file);
    data = malloc(length);
    if (!data || fread(data, 1, length, file) != (size_t)length)
        failure("read", 0);
    end = data + length;
    from = data;
    CALL(int, "AES_CTR_Init", (void *, const uint8_t *, const uint8_t *))(cipher, KEY, IV);
    if (connect(connection, (struct sockaddr *)&at, sizeof(at)))
        failure("connect", 0);
    clock_gettime(CLOCK_MONOTONIC, &due);
    while (sent < pictures && (nal = unit(&from, end, &size))) {
        unsigned kind = nal[0] & 31;

        if (kind == 7) {
            sps = nal;
            sps_size = size;
        } else if (kind == 8 && sps && !sent) {     /* avcC: four-byte lengths, one SPS, one PPS */
            uint8_t *to = configuration;

            if (sps_size + size + 11 > sizeof(configuration))
                failure("configuration", sps_size + size);
            *to++ = 1;
            memcpy(to, sps + 1, 3);
            to += 3;
            *to++ = 0xff;
            *to++ = 0xe1;
            *to++ = sps_size >> 8;
            *to++ = sps_size;
            memcpy(to, sps, sps_size);
            to += sps_size;
            *to++ = 1;
            *to++ = size >> 8;
            *to++ = size;
            memcpy(to, nal, size);
            frame(connection, 1, configuration, to + size - configuration);
        } else if (kind == 1 || kind == 5) {        /* one slice for each picture in the lab films */
            uint8_t *body = malloc(size + 4);

            if (!body)
                failure("memory", size);
            for (int i = 0; i < 4; i++)
                body[i] = size >> (24 - 8 * i);
            memcpy(body + 4, nal, size);
            CALL(int, "AES_CTR_Update", (void *, const void *, size_t, void *))(cipher, body, size + 4, body);
            frame(connection, 0, body, size + 4);
            free(body);
            sent++;
            due.tv_nsec += 1000000000 / RATE;
            if (due.tv_nsec >= 1000000000) {
                due.tv_nsec -= 1000000000;
                due.tv_sec++;
            }
            clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &due, NULL);
        }
    }
    printf("CARPLAY SENT %d\n", sent);
    return sent ? 0 : 1;
}

int main(int argc, char **argv)
{
    setvbuf(stdout, NULL, _IOLBF, 0);
    if (argc == 3 && !strcmp(argv[1], "receive"))
        receive(argv[2]);
    if ((argc == 4 || argc == 5) && !strcmp(argv[1], "send"))
        return transmit(argv[2], argv[3], argc == 5 ? number(argv[4]) : 1 << 30);
    printf("Usage: carplay-screen receive PORT | send PORT FILE [PICTURES]\n");
    return 2;
}
