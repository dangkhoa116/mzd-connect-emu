/* Actual Linux uinput devices for isolated native-service diagnostics.
 * No events are injected. Device descriptors remain open until termination.
 */
#include <fcntl.h>
#include <linux/uinput.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

static void require(int rc, const char *name)
{
    if (rc < 0) { perror(name); exit(1); }
}

static int create(const char *name, int keyboard)
{
    int fd = open("/dev/uinput", O_WRONLY | O_NONBLOCK);
    require(fd, "uinput open");
    require(ioctl(fd, UI_SET_EVBIT, EV_KEY), "uinput EV_KEY");
    if (keyboard) {
        for (int key = 1; key <= KEY_MAX; ++key)
            require(ioctl(fd, UI_SET_KEYBIT, key), "uinput key");
    } else {
        require(ioctl(fd, UI_SET_KEYBIT, BTN_LEFT), "uinput button");
        require(ioctl(fd, UI_SET_EVBIT, EV_REL), "uinput EV_REL");
        require(ioctl(fd, UI_SET_RELBIT, REL_X), "uinput REL_X");
        require(ioctl(fd, UI_SET_RELBIT, REL_Y), "uinput REL_Y");
        require(ioctl(fd, UI_SET_RELBIT, REL_WHEEL), "uinput REL_WHEEL");
    }
    struct uinput_user_dev device;
    memset(&device, 0, sizeof(device));
    snprintf(device.name, sizeof(device.name), "%s", name);
    device.id.bustype = BUS_VIRTUAL;
    device.id.vendor = 1;
    device.id.product = keyboard ? 1 : 2;
    if (write(fd, &device, sizeof(device)) != sizeof(device)) {
        perror("uinput write device"); exit(1);
    }
    require(ioctl(fd, UI_DEV_CREATE), "uinput create");
    return fd;
}

int main(void)
{
    int keyboard = create("CMU emulator keyboard", 1);
    int mouse = create("CMU emulator mouse", 0);
    int pointer = create("CMU compositor pointer", 0);
    (void)keyboard; (void)mouse; (void)pointer;
    puts("CMUEMU_UINPUT_READY");
    fflush(stdout);
    for (;;) pause();
}
