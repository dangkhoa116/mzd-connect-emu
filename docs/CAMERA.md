# Reverse camera

The original camera driver, `v4lcapture`, video controller and reverse view run with a
made-up analogue camera (patch 0033, off by default):

```sh
qemu-system-arm ... -global driver=fsl-imx6,property=cmu-camera-probe,value=on
```

Two properties of `/machine/soc` can be set while the guest runs, through QMP `qom-set`:

| Property | Meaning |
| --- | --- |
| `reverse` | the gear lever is in reverse; `false` at start |
| `camera-signal` | the camera gives a picture; `true` at start |

- **Camera.** `src/camera.h` answers as the ADV7182 video decoder at I2C address 0x20 and
  makes colour bars with a white block that moves in every field.
- **Display unit.** Frames go through the path the original driver sets up: camera interface,
  deinterlacer, converter, then the video layer under Opera's page.

## Check

`check-camera.py --qemu QEMU --kernel zImage --lab LAB --out DIR` runs two guests:

- without a signal the original program reports no camera, and reverse gear changes nothing;
- with a signal it reports a camera, reverse gear opens Mazda's view with its warning line and
  moving picture, and leaving reverse closes it.

## Limits

- **Who arms the gear pin is not known.** The original programs wait for an interrupt of the
  `Reverse` pin. None of the programs we read turns it on (`edge`), so the check does. On the
  car something else must do it.
- The program looks for a camera once, when it starts. The lab starts it after Home.
- The deinterlacer is a simple one. Edges of moving things differ from the real chip.
- When the driver has no free buffer it gives the placeholder address 0xDEADBEA0. The lab
  drops that picture and reports it finished; what the chip does was not seen.
- PAL, noise, sync loss, picture controls, parking lines and the 360 degree view are not modelled.
