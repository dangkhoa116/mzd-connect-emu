/* SPDX-License-Identifier: MIT
 * Explicit lab LDS/time D-Bus subset for unchanged installed add-ons.
 * Synthetic road at 11.1/106.6; not original GPS/MCU execution or a drive log.
 */
#include <dbus/dbus.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static int reading, mode, previous_mode = -1;
static double origin, frozen_lat, frozen_lon, frozen_heading, frozen_speed;
static dbus_uint64_t epoch, frozen_time, generation;

static double monotonic(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) abort();
    return t.tv_sec + t.tv_nsec / 1e9;
}
static void send_reply(DBusConnection *bus, DBusMessage *message) {
    if (!message || !dbus_connection_send(bus, message, NULL)) abort();
    dbus_message_unref(message);
}
static void integer(DBusConnection *bus, DBusMessage *call, dbus_int32_t value) {
    DBusMessage *reply = dbus_message_new_method_return(call);
    if (!reply || !dbus_message_append_args(reply, DBUS_TYPE_INT32, &value, DBUS_TYPE_INVALID)) abort();
    send_reply(bus, reply);
}
static void position(double now, double *lat, double *lon, double *heading, double *speed) {
    *speed = mode == 1 ? 85 : 60;
    /* Like the receiver, publish one internally consistent fix per second.
     * Moving between reads with the same UTC would trigger the consumer's
     * deliberate "receiver has no clock" fallback and mask stale-fix tests. */
    double distance = fmod(fmax(0, floor(now) - origin) * *speed / 3.6, 1800);
    *heading = distance < 900 ? 90 : 270;
    if (distance >= 900) distance = 1800 - distance;
    *lat = 11.1;
    *lon = 106.6 + distance / (111320 * cos(11.1 * 3.141592653589793 / 180));
}
static void control(double now) {
    int requested = mode;
    FILE *f = fopen("/tmp/cmu-lab-gps-mode", "r");
    if (f) { if (fscanf(f, "%d", &requested) != 1) requested = mode; fclose(f); }
    if (requested < 0 || requested > 3) requested = mode;
    if (requested != previous_mode) {
        mode = requested;
        origin = floor(now);
        generation++;
        position(now, &frozen_lat, &frozen_lon, &frozen_heading, &frozen_speed);
        frozen_time = epoch + (dbus_uint64_t)now + generation;
        previous_mode = mode;
        printf("LAB_GPS_MODE %d\n", mode);
    }
}
static void get_position(DBusConnection *bus, DBusMessage *call) {
    double now = monotonic(), lat, lon, heading, speed, hdop = 1, vdop = 1;
    control(now);
    position(now, &lat, &lon, &heading, &speed);
    dbus_uint64_t utc = reading && mode != 2 ? epoch + (dbus_uint64_t)now + generation : 0;
    dbus_int32_t accuracy = utc ? 1 : 0, altitude = 12;
    if (mode == 3) {
        utc = frozen_time; lat = frozen_lat; lon = frozen_lon;
        heading = frozen_heading; speed = frozen_speed;
    }
    DBusMessage *reply = dbus_message_new_method_return(call);
    if (!reply || !dbus_message_append_args(reply,
        DBUS_TYPE_INT32, &accuracy, DBUS_TYPE_UINT64, &utc,
        DBUS_TYPE_DOUBLE, &lat, DBUS_TYPE_DOUBLE, &lon, DBUS_TYPE_INT32, &altitude,
        DBUS_TYPE_DOUBLE, &heading, DBUS_TYPE_DOUBLE, &speed,
        DBUS_TYPE_DOUBLE, &hdop, DBUS_TYPE_DOUBLE, &vdop, DBUS_TYPE_INVALID)) abort();
    send_reply(bus, reply);
}
static void get_datetime(DBusConnection *bus, DBusMessage *call) {
    time_t seconds = (time_t)(epoch + (dbus_uint64_t)monotonic());
    struct tm utc;
    if (!gmtime_r(&seconds, &utc)) abort();
    DBusMessage *reply = dbus_message_new_method_return(call);
    DBusMessageIter top, part;
    dbus_message_iter_init_append(reply, &top);
    for (int n = 0; n < 4; n++) {
        /* Consumer: GetDatetimeComponents' UTC + three offset structs. */
        dbus_int16_t year = n == 0 ? utc.tm_year + 1900 : 0;
        unsigned char values[5] = {0};
        if (n == 0) {
            values[0] = utc.tm_mon + 1; values[1] = utc.tm_mday;
            values[2] = utc.tm_hour; values[3] = utc.tm_min; values[4] = utc.tm_sec;
        }
        if (!dbus_message_iter_open_container(&top, DBUS_TYPE_STRUCT, NULL, &part) ||
            !dbus_message_iter_append_basic(&part, DBUS_TYPE_INT16, &year)) abort();
        for (int i = 0; i < 5; i++)
            if (!dbus_message_iter_append_basic(&part, DBUS_TYPE_BYTE, &values[i])) abort();
        if (!dbus_message_iter_close_container(&top, &part)) abort();
    }
    unsigned char synchronized = 1;
    dbus_int32_t status = 0;
    if (!dbus_message_iter_append_basic(&top, DBUS_TYPE_BYTE, &synchronized) ||
        !dbus_message_iter_append_basic(&top, DBUS_TYPE_INT32, &status)) abort();
    send_reply(bus, reply);
}
static DBusHandlerResult handle(DBusConnection *bus, DBusMessage *call, void *unused) {
    (void)unused;
    if (dbus_message_get_type(call) != DBUS_MESSAGE_TYPE_METHOD_CALL) return DBUS_HANDLER_RESULT_NOT_YET_HANDLED;
    const char *path = dbus_message_get_path(call), *method = dbus_message_get_member(call);
    if (!path || !method) return DBUS_HANDLER_RESULT_NOT_YET_HANDLED;
    if (!strcmp(path, "/com/jci/lds/data") &&
        dbus_message_is_method_call(call, "com.jci.lds.data", "GetPosition") && dbus_message_has_signature(call, "")) {
        get_position(bus, call);
    } else if (!strcmp(path, "/com/jci/lds/control") &&
               dbus_message_has_interface(call, "com.jci.lds.control") && !strcmp(method, "ReadControl")) {
        dbus_int32_t action;
        if (!dbus_message_get_args(call, NULL, DBUS_TYPE_INT32, &action, DBUS_TYPE_INVALID) || (action != 0 && action != 1))
            send_reply(bus, dbus_message_new_error(call, DBUS_ERROR_INVALID_ARGS, "ReadControl requires 0=start or 1=stop"));
        else { reading = action == 0; integer(bus, call, 0); }
    } else if (!strcmp(path, "/com/jci/lds/control") &&
               dbus_message_is_method_call(call, "com.jci.lds.control", "GetReadStatus_sync") && dbus_message_has_signature(call, "")) {
        integer(bus, call, reading ? 2 : 4);
    } else if (!strcmp(path, "/com/jci/time") &&
               dbus_message_is_method_call(call, "com.jci.time", "GetDatetimeComponents") && dbus_message_has_signature(call, "")) {
        get_datetime(bus, call);
    } else {
        send_reply(bus, dbus_message_new_error(call, DBUS_ERROR_NOT_SUPPORTED, "Outside the explicit lab LDS/time subset"));
    }
    return DBUS_HANDLER_RESULT_HANDLED;
}
int main(int argc, char **argv) {
    if (argc != 2) return 64;
    char *end;
    epoch = strtoull(argv[1], &end, 10);
    if (*end || epoch < 1735689600 || epoch > 2114380800) return 64;
    setvbuf(stdout, NULL, _IOLBF, 0);
    DBusError error = DBUS_ERROR_INIT;
    DBusConnection *bus = dbus_connection_open_private("unix:path=/tmp/dbus_service_socket", &error);
    if (!bus || !dbus_bus_register(bus, &error)) { fprintf(stderr, "Lab D-Bus: %s\n", error.message); return 1; }
    const char *names[] = {"com.jci.lds.data", "com.jci.lds.control", "com.jci.time"};
    const char *paths[] = {"/com/jci/lds/data", "/com/jci/lds/control", "/com/jci/time"};
    DBusObjectPathVTable table = {.message_function = handle};
    for (int i = 0; i < 3; i++) {
        if (dbus_bus_request_name(bus, names[i], DBUS_NAME_FLAG_DO_NOT_QUEUE, &error) != DBUS_REQUEST_NAME_REPLY_PRIMARY_OWNER ||
            !dbus_connection_register_object_path(bus, paths[i], &table, NULL)) {
            fprintf(stderr, "Lab name/path unavailable: %s\n", names[i]); return 1;
        }
    }
    puts("CMUEMU_LAB_LOCATION_READY synthetic LDS/time D-Bus subset");
    while (dbus_connection_read_write_dispatch(bus, 1000)) { }
    return 1;
}
