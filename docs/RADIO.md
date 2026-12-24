# Radio

The original radio screens, radio service and vehicle bus service (VBS) with a stand-in
tuner. On the car the tuner sits behind the VIP controller; here QEMU's stand-in VIP
answers for it (patch `0031`, `src/tuner.h`, property `cmu.vip-stub.tuner`, off by default;
`run-firmware.py` turns it on). The message layouts come from the original
`libjcimod_radio.so` and `libjcimod_can.so`. There is no radio signal and no sound.

| Works | How |
| --- | --- |
| FM and AM, tune, seek, scan | The car's own buttons; five FM and two AM stations, all made up |
| Station name, programme type, station list | RDS fields as the original module reads them |
| Alternative frequency (AF) | Event `weak`: the same programme on its other frequency, with AF on |
| Traffic announcement (TA) | Events `traffic`, `traffic-end`: the car's own dialog, with TA on |

Events come from the host, through the QEMU monitor:

```json
{"execute": "qom-set", "arguments": {"path": "/machine/soc", "property": "tuner-event", "value": "traffic"}}
```

## Check

`check-radio.py --qemu QEMU --kernel zImage --lab LAB --out DIR`, about four minutes. One
guest is driven with the keys; the frequency and name must be the ones the original
service reports, and the picture must show the name and the dialog. `weak` with AF off and
`traffic` with TA off must change nothing. The control guest has no tuner: its screen must
stay empty. `tests/tuner.c` tests the model alone.

## Limits

- The destination code in the answer to the tuner request is an assumption (2: AM from
  531 kHz in steps of 9). No recording from a car was compared.
- The region switch (REG) is kept and reported, but does not limit AF.
- No answer, and a line in QEMU's log: mute, radio text, HD Radio, DAB, satellite radio.
- Stored stations and automatic storing answer, but no check covers them.
