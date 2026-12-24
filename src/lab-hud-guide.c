/* SPDX-License-Identifier: MIT
 * A made-up phone navigation for the head-up display: arrow, distance and road through the
 * car's own client library, never a speed limit (as the CarPlay and Android Auto add-ons do).
 *
 * emu-hud-guide INTERVAL_MS FRAMES [PAUSE_AFTER PAUSE_MS] [clear]
 * Prints for each frame: uptime in ms, distance in tenths of a metre.
 */
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

struct display { uint32_t icon; uint16_t distance; uint8_t unit; uint16_t limit; uint8_t speed_unit, sync; };
struct text { const char *road; uint8_t sync; };

static unsigned failed;
static void error_cb(void *c, void *user) { (void)c; (void)user; failed++; }
static void result_cb(void *c, uint8_t result, void *user) { (void)c; (void)user; failed += result != 100; }

static long long now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000LL + t.tv_nsec / 1000000;
}

int main(int argc, char **argv)
{
    int clear = argc > 3 && !strcmp(argv[argc - 1], "clear");
    int interval, frames, after = 0, pause = 0;
    argc -= clear;
    if (argc != 3 && argc != 5) return 64;
    interval = atoi(argv[1]); frames = atoi(argv[2]);
    if (argc == 5) { after = atoi(argv[3]); pause = atoi(argv[4]); }
    if (interval < 20 || frames < 1 || frames > 4000) return 64;

    void *db = dlopen("libjcidbus.so", RTLD_NOW | RTLD_GLOBAL), *nav = dlopen("libjcivbsnaviclient.so", RTLD_NOW | RTLD_GLOBAL);
    if (!db || !nav) { fprintf(stderr, "%s\n", dlerror()); return 1; }
    void *(*create)(void *, int) = dlsym(db, "JCIDBUS_conn_create");
    int (*connect)(void *, const char *, int, void *) = dlsym(db, "JCIDBUS_conn_connect");
    int (*start)(void *) = dlsym(db, "JCIDBUS_worker_start");
    int (*show)(void *, void *, void *, void *, void *) = dlsym(nav, "VBS_NAVI_SetHUDDisplayMsgReq");
    int (*line)(void *, void *, void *, void *, void *) = dlsym(nav, "VBS_NAVI_TMC_SetHUD_Display_Msg2");
    if (!create || !connect || !start || !show || !line) return 1;
    void *conn = create(error_cb, 0);
    if (!conn || !connect(conn, "com.jci.emu.hudguide", 0, NULL)) return 1;
    start(conn);

    struct display d = { 3, (uint16_t)(frames * 10 + 1000), 1, 0, 0, 5 };
    struct text t = { "Nguyen Van Linh", 5 };
    long long next = now();
    for (int i = 0; i < frames; i++, d.distance -= 10) {
        if (after && i == after) next += pause;
        while (now() < next) usleep(2000);
        next += interval;
        printf("%lld %u\n", now(), d.distance);
        if (show(conn, &d, NULL, result_cb, NULL) || line(conn, &t, NULL, result_cb, NULL)) failed++;
    }
    if (clear) {
        while (now() < next) usleep(2000);
        struct display none = { 0, 0, 0, 0, 0, 0 };
        struct text blank = { " ", 0 };
        printf("%lld 0\n", now());
        if (show(conn, &none, NULL, result_cb, NULL) || line(conn, &blank, NULL, result_cb, NULL)) failed++;
    }
    usleep(500000);
    printf("failed %u\n", failed);
    return failed != 0;
}
