# Bluetooth phone

The car's own Bluetooth stack and phone screens with a made-up phone. `bds`, `dmserver`,
`dsp`, the hands-free, pairing, connection, phone book, music and message services, Opera and the screens
are the original programs. `scripts/bluetooth_phone.py` runs on the host, behind the
Bluetooth chip's serial port (UART 4): it answers as the controller and as one phone,
"LAB PHONE". There is no radio and no encryption (the link key is made up).

| Works | How |
| --- | --- |
| Pairing | Number shown by the car; Yes and No with the car's buttons; the stored key later |
| Calls | The car dials, answers and hangs up; the phone rings, answers, hangs up; caller's name |
| Phone book | Four contacts and the call lists, loaded by the car itself |
| Status bar | Signal and battery of the phone |
| Music | Play, pause, next, previous with the car's buttons or on the phone; title, artist, album and time on the page. The car decodes the stream and it leaves its sound card |
| Messages | Inbox, notice of a new message, read, reply with the car's own phrases, delete; also while music plays |

## Check

`check-phone.py --qemu QEMU --kernel zImage --lab LAB --out DIR`, about fifteen minutes;
`--parts calls`, `music` or `messages` for some of it. The sound card is recorded, and the notes of the
right song must be in it. Control steps: a "No" to the number must leave the phone out, it cannot ring
before pairing, there is silence before the music and in the pause, and "Back" deletes no message.
`tests/test_bluetooth_phone.py` tests the phone alone, without a guest.

The guest needs the words `cmuemu.addon cmuemu.bluetooth`; `addon-lab.py` adds the first.

## Differences from the car

- The connection manager waits until the USB manager reports the type of the car's USB
  hub. QEMU has no such hub, so the check sends that one signal itself (1, ordinary hub).
- What the phone sends arrives 0.25 s later. With instant answers `bds` loses track of a refused
  service and drops the phone after a minute, or crashes when a call is dialled. A real phone
  is not that fast.
- The music is SBC at 16 kHz, one channel. `bds` decodes without floating point instructions, and at
  44.1 kHz that takes most of an emulated processor. Real phones send 44.1 or 48 kHz.
- While the guest draws a new page it takes music slower than the clock. The kernel then keeps 64 KiB
  for `bds` and drops the rest, and `bds` ends. So the phone asks for a Bluetooth echo each half
  second and sends no music while the car is late: there can be gaps.
- The guest runs at about half the car's speed, so the phone plays its music by the guest's clock. By our clock
  a busy guest got more music for each of its seconds and became busier still, until the car's service
  manager ended the message service and the inbox stayed at "Updating".
- The whole car could stand still for up to minutes. That was the emulator's timer, not the car: it needs
  patch `0040`. With an older QEMU, music or a call can still hang.
- With both, six of six runs of all three parts passed. A part that ends with a false check writes `failed.log`.
- The emergency call assistant (`jcibteca`) is left out. It needs the CarPlay service.
- The speech program (`natp`) runs without its voices. A message opened from its notice is read aloud on
  a car; here there is silence, or the page says "Unable to Read Message". Press OK and open it from the inbox to answer:
  a reply from that first page can block the car's screens here. Nobody has tried that on a car.

## Limits

- No file transfer, no pictures of the album, no lists of songs in the phone. Email is not offered.
- Songs, contacts and messages are made up. A message is an SMS of one line.
- A voice channel opens and closes, but carries no samples.
- Refused requests are listed in the result, for example `AT+CPBS`. Payloads are not logged.
- Timing is the emulator's. Real phones differ in features, order and errors.
