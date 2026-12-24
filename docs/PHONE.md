# Bluetooth phone

The car's own Bluetooth stack and phone screens with a made-up phone. `bds`, `dmserver`,
`dsp`, the hands-free, pairing, connection and phone book services, Opera and the screens
are the original programs. `scripts/bluetooth_phone.py` runs on the host, behind the
Bluetooth chip's serial port (UART 4): it answers as the controller and as one phone,
"LAB PHONE". There is no radio, no encryption (the link key is made up) and no sound.

| Works | How |
| --- | --- |
| Pairing | Number shown by the car; Yes and No with the car's buttons; the stored key later |
| Calls | The car dials, answers and hangs up; the phone rings, answers, hangs up; caller's name |
| Phone book | Four contacts and the call lists, loaded by the car itself |
| Status bar | Signal and battery of the phone |

## Check

`check-phone.py --qemu QEMU --kernel zImage --lab LAB --out DIR`, about five minutes. Control
steps: a "No" to the number must leave the phone out, and it cannot ring before pairing.
`tests/test_bluetooth_phone.py` tests the phone alone, without a guest.

The guest needs the words `cmuemu.addon cmuemu.bluetooth`; `addon-lab.py` adds the first.

## Differences from the car

- The connection manager waits until the USB manager reports the type of the car's USB
  hub. QEMU has no such hub, so the check sends that one signal itself (1, ordinary hub).
- What the phone sends arrives 0.25 s later. With instant answers `bds` loses track of a refused
  service and drops the phone after a minute, or crashes when a call is dialled. A real phone
  is not that fast.
- The emergency call assistant (`jcibteca`) is left out. It needs the CarPlay service.
- The speech program (`natp`) runs without its voices.

## Limits

- No music (A2DP, AVRCP), messages (MAP) or file transfer: the phone does not offer them, so
  the car says "could not connect to Audio Profile".
- A voice channel opens and closes, but carries no samples.
- Refused requests are listed in the result, for example `AT+CPBS`. Payloads are not logged.
- Timing is the emulator's. Real phones differ in features, order and errors.
