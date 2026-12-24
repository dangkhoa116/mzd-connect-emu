# Control desk

One page to use the emulated car by hand: its live screen and commander, speed and GPS, reverse
gear, a USB stick, a command line, a phone, radio events and what the head-up display is told.
The page is in English or Vietnamese: it follows the browser, and the EN/VI button changes it. It is made of the same models as the checks; it proves nothing by itself.

Build QEMU first ([quick start](../README.md#quick-start)). Then, on Linux or in WSL:

```sh
python3 scripts/desk.py --out DIR --up FIRMWARE.up    # the first time
python3 scripts/desk.py --out DIR                     # later
```

From Windows, double-click `desk.cmd`; the first time drop the `.up` file on it. It uses
`$HOME/cmu` in the default WSL distribution unless `CMU_WORK` and `CMU_WSL` say otherwise.
Its black window is the desk itself: closing it turns the car off. Turn the car off on the page
first, so that its card is surely written.

## Install and try an add-on

1. **Start**. Home takes two to four minutes.
2. **USB**: the folder whose files belong on the stick, for example `C:\kits\my-addon`, then **Put in**.
3. **Command line**: `sh /tmp/mnt/sda1/install.sh --yes`.
4. **Turn off**, then **Start** again. `/data` and `/data_persist` stay, and changes to `/` too.
5. Set the place, heading and speed. **Start a new car** starts over with an empty car.

## Phone

On the car's screen: Communication, Yes, Add New Device. Then **Connect** on the page and Yes on
the car. **Call the car** rings; **Other side answers** picks up a call the car made.

## Limits

- One guest at a time, 1 GB of memory, one to two processors. It goes on when the page is closed.
- No sound, CarPlay or Android Auto here: the [add-on lab](ADDON-LAB.md) and `check-carplay.py` have them.
- The road is a straight line. The add-on needs a map that covers the place you set.
- The stick is a copy: what the car writes to it is not written back to the folder, and is gone when it is pulled out.
- Commands run as root in the guest only. The page is served to this computer only, at port 8796.
- The guest's clock starts in 1970 until something sets it, and it is much slower than the car.
