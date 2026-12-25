#!/usr/bin/env python3
"""The original phone screens and Bluetooth services with a made-up phone: see docs/PHONE.md."""
import argparse
from array import array
import importlib.util
import json
import math
from pathlib import Path
import threading
import time

from bluetooth_music import SONGS
from bluetooth_phone import CONTACTS, Phone

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('addon', HERE / 'addon-lab.py')
addon = importlib.util.module_from_spec(spec)
spec.loader.exec_module(addon)
HOME, LEFT, RIGHT, DOWN, PRESS = 102, 105, 106, 108, 28
BUS = 'dbus-send --address=unix:path=/tmp/dbus_service_socket '


def shown(lab, name):
    lab.shown(name)
    lab.steady(name)


def after(phone, count, word, seconds=60):
    """True once WORD is among the phone's events after the first COUNT."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if any(word in line for _, line in phone.events[count:]):
            return True
        time.sleep(.2)
    return False


def ready(lab):
    """The connection manager waits for the type of the car's USB hub. QEMU has no such
    hub, so the lab sends the USB manager's own signal: 1 is the ordinary hub."""
    lab.until("grep -q 'jciBCA,SM_SVC_CMD_STARTED' /tmp/smevents.log", 120)
    lab.shell(BUS + '--type=signal /com/jci/usbmgr com.jci.usbmgr.USBHubScheme int32:1')
    lab.until("grep -q 'moving to idleConnectible' /tmp/syslog.log")


def pair(lab, phone, answer):
    """The phone chooses the car; ANSWER are the keys for "does the number match?"."""
    if not after(phone, 0, 'scan 3', 30):
        raise addon.Refused(f'The car is not visible. See {lab.folder}')
    count = len(phone.events)
    phone.connect()
    if not after(phone, count, 'pairing number'):
        raise addon.Refused(f'No pairing. See {lab.folder}')
    shown(lab, 'NumericConfirmSSP')
    lab.keys(*answer)
    return count


def notes(raw):
    """The note of each eighth of a second of a recording, left side: its frequency, or None when it is quiet."""
    left = array('h', raw[:len(raw) // 4 * 4])[::12]                # 8000 values a second are enough
    known, heard = sorted({note for song in SONGS for note in song[5]}), []
    for at in range(0, len(left) - 999, 1000):
        part = left[at:at + 1000]
        if max(map(abs, part)) < 300:
            heard.append(None)
            continue
        power = {f: math.hypot(*(sum(v * wave(2 * math.pi * f * i / 8000) for i, v in enumerate(part)) for wave in (math.sin, math.cos)))
                 for f in known}
        heard.append(max(power, key=power.get))
    return heard


def rounds(heard, song):
    """How many times the four notes of SONG follow each other in HEARD."""
    line = [note for i, note in enumerate(heard) if note and (not i or note != heard[i - 1])]
    wanted = list(SONGS[song][5])
    return sum(line[i:i + 4] == wanted for i in range(len(line) - 3))


def music(lab, phone, checks):
    """The Bluetooth source: play, the next song, pause. What leaves the sound card is recorded."""
    lab.network()
    lab.keys(HOME)
    shown(lab, 'HomeScreen')
    lab.keys(LEFT, PRESS)
    shown(lab, 'NowPlaying')            # the radio
    lab.keys(PRESS)
    shown(lab, 'Entertainment')
    lab.keys(DOWN, DOWN, DOWN, DOWN)
    count = len(phone.events)
    lab.record(55)
    time.sleep(2)
    lab.keys(PRESS)
    checks['the car plays the phone'] = after(phone, count, 'the car asks for play') and after(phone, count, 'stream starts')
    lab.shown('NowPlayingAVRCP')
    time.sleep(12)
    lab.picture('music')
    # Counted from the right end: sometimes the page has one more button on the left.
    lab.keys(*[RIGHT] * 8, LEFT, PRESS)
    checks['the car asks for the next song'] = after(phone, count, 'song ' + SONGS[1][0])
    time.sleep(10)
    lab.keys(LEFT, PRESS)
    checks['the car pauses'] = after(phone, count, 'stream stops')
    time.sleep(14)
    heard = notes((lab.folder / 'sound.raw').read_bytes())
    checks['silence before'] = not any(heard[:8])
    checks['the first tune is heard'] = rounds(heard, 0) >= 4
    checks['then the second'] = rounds(heard, 1) >= 3 and heard.index(SONGS[1][5][0]) > heard.index(SONGS[0][5][0])
    checks['no third'] = rounds(heard, 2) == 0
    checks['silence when paused'] = not any(heard[-8:])
    count = len(phone.events)
    lab.keys(PRESS)                     # play on, for the messages
    checks['the car plays on'] = after(phone, count, 'stream starts')


def inbox(lab, phone):
    """Open the inbox. The car loads the list anew each time; with music that takes half a minute."""
    count = len(phone.events)
    lab.keys(HOME)
    shown(lab, 'HomeScreen')
    lab.keys(PRESS)
    shown(lab, 'Communication')
    lab.keys(DOWN, DOWN, DOWN, DOWN, PRESS)
    lab.shown('SMSInbox')
    loaded = after(phone, count, 'message list')
    # Until the car has worked through the list a wheel turns beside "Updating", and keys get lost.
    # The pictures are taken from outside: a search in the log would slow the car down.
    lab.steady('inbox', 180, 3)
    lab.steady('inbox', 180, 4)
    return loaded


def messages(lab, phone, checks):
    """The inbox, a new message, a reply and a deletion. Music may play meanwhile."""
    checks['the inbox is loaded'] = inbox(lab, phone)
    lab.picture('inbox')
    # On the inbox page a new message is only a mark; on any other page the car asks.
    lab.keys(HOME)
    shown(lab, 'HomeScreen')
    count = len(phone.events)
    name = phone.message('Running late, start without me')['handle'][-4:]
    lab.shown('NotifyDialog')           # it stays for ten seconds, with Read chosen
    lab.picture('new message')
    lab.keys(PRESS)
    checks['the car loads the new message'] = after(phone, count, f'message {name} sent')
    checks['read in the car, read on the phone'] = after(phone, count, f'message {name} read')
    # The car now reads it aloud. There are no voices here: silence, or "Unable to Read Message". A reply
    # from this page can then block the car's screens, so the reply starts at the inbox.
    time.sleep(15)
    if not lab.shell("grep -oE '>>> [A-Za-z.]*' /tmp/syslog.log | tail -1 | grep -q ErrorCondition")[0]:
        lab.keys(PRESS)
    lab.shown('SMSMessageDetail')
    time.sleep(3)
    inbox(lab, phone)
    lab.keys(DOWN, PRESS)
    shown(lab, 'SMSMessageDetail')
    lab.keys(*[RIGHT] * 4, PRESS)
    shown(lab, 'SMSReply')
    lab.keys(PRESS)
    shown(lab, 'PresetMessages')
    lab.keys(DOWN, PRESS)               # "Yes"
    shown(lab, 'SMSReply')
    lab.keys(DOWN, PRESS)               # Send
    checks['the reply arrives'] = (after(phone, count, 'the car sends a message to ' + CONTACTS[0][2]) and
                                   phone.messages.kept['sent'][0]['text'].startswith('Yes'))
    # Control: Back in the question keeps the message.
    inbox(lab, phone)
    lab.keys(DOWN, PRESS)
    shown(lab, 'SMSMessageDetail')
    lab.keys(*[RIGHT] * 6, PRESS)
    shown(lab, 'SMSDeleteConfirm')
    lab.keys(PRESS)
    shown(lab, 'SMSMessageDetail')
    checks['"Back" deletes nothing'] = len(phone.messages.kept['inbox']) == 3
    lab.keys(PRESS)                     # the button is still chosen
    shown(lab, 'SMSDeleteConfirm')
    lab.keys(RIGHT, PRESS)
    checks['deleted in the car, deleted on the phone'] = after(phone, count, f'message {name} deleted')
    checks['the link holds'] = phone.connected and not lab.shell("grep -q 'uartSetErrorState\\|Process .bds' /tmp/syslog.log && echo lost")[1].strip()


BDS = ("for t in /proc/$(pidof bds)/task/*; do echo $(cut -d' ' -f1-3,14,15,40 $t/stat) $(cat $t/wchan); done; "
       "grep -E 'tty|uart' /proc/interrupts; tail -n 1500 /tmp/syslog.log")


def run(args, phone):
    args.card = addon.card(args.lab, args.out)
    receiver = addon.Receiver(args.out / 'guest', 11.1, 106.6, 0, 1798000000, phone)
    checks = {}
    with addon.Lab(args, args.out / 'guest', words=' cmuemu.bluetooth', receiver=receiver) as lab:
        lab.home()
        ready(lab)
        # Communication, "connect a phone now?", Add New Device.
        lab.keys(HOME)
        shown(lab, 'HomeScreen')
        lab.keys(PRESS)
        shown(lab, 'NoConnectionNotify')
        lab.keys(PRESS)
        shown(lab, 'BTConnectionManager')
        lab.keys(DOWN, DOWN, PRESS)
        # Control: "No" to the number must leave the phone out.
        count = pair(lab, phone, (LEFT, PRESS))
        checks['"No" refuses the phone'] = after(phone, count, 'pairing refused by the car') and not phone.paired
        try:
            phone.ring()
            checks['no call without pairing'] = False
        except RuntimeError:
            checks['no call without pairing'] = True
        # "Unable to pair": Retry, and "Yes" this time.
        shown(lab, 'PairExitPopUp')
        lab.keys(PRESS)
        count = pair(lab, phone, (PRESS,))
        checks['paired'] = after(phone, count, 'hands-free ready')
        checks['phone book loaded'] = after(phone, count, 'phone book telecom/pb.vcf sent')
        if not checks['paired']:
            raise addon.Refused(f'Paired, but no hands-free link. See {lab.folder}')
        lab.until("grep -q '>>> btpairing.PairSuccess' /tmp/syslog.log")
        checks['message news open'] = after(phone, count, 'message news open')
        time.sleep(5)
        for name, part in (('music', music), ('messages', messages), ('calls', calls)):
            if name in args.parts and all(checks.values()):
                part(lab, phone, checks)
                if not all(checks.values()):        # while the reason can still be seen
                    (args.out / 'failed.log').write_text(lab.shell(BDS, 60)[1])
    return {'events': phone.events, 'checks': checks, 'refused': phone.refused}


def calls(lab, phone, checks):
    """A call from the car, a call to it, and the link that comes back."""
    # The car dials the second contact.
    count = len(phone.events)
    lab.keys(HOME)
    shown(lab, 'HomeScreen')
    lab.keys(PRESS)
    shown(lab, 'Communication')
    lab.keys(DOWN, PRESS)
    shown(lab, 'Contacts')
    time.sleep(5)          # keys get lost while the list loads
    lab.keys(DOWN, DOWN, PRESS)
    shown(lab, 'ContactDetails')
    lab.keys(PRESS)
    checks['the car dials a contact'] = after(phone, count, 'the car dialled ' + CONTACTS[1][2])
    lab.shown('ActiveCall')
    phone.pick_up()
    time.sleep(5)          # a short talk: the page needs a moment for each step
    lab.picture('active call')
    phone.hang_up()
    # The phone rings, the driver answers and hangs up.
    time.sleep(6)
    lab.keys(HOME)
    shown(lab, 'HomeScreen')
    count = len(phone.events)
    threading.Thread(target=phone.ring, daemon=True).start()
    lab.shown('IncomingCall')
    time.sleep(2)
    lab.picture('incoming call')
    lab.keys(PRESS)
    checks['the car answers'] = after(phone, count, 'call active') and after(phone, count, 'voice channel open')
    lab.shown('ActiveCall')
    time.sleep(3)
    lab.keys(RIGHT, PRESS)
    checks['the car hangs up'] = after(phone, count, 'call over')
    # The link drops: the car itself calls the known phone back.
    count = len(phone.events)
    phone.leave()
    checks['the car reconnects'] = (after(phone, count, 'link up, by the car') and after(phone, count, 'known key')
                                    and after(phone, count, 'hands-free ready'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('qemu', 'kernel', 'lab', 'out'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--parts', nargs='+', choices=('calls', 'music', 'messages'), default=('music', 'messages', 'calls'))
    args = parser.parse_args()
    addon.compositor.prepare(args)
    phone = Phone(args.out / 'guest/bluetooth')
    try:
        result = run(args, phone)
    finally:            # also when a step was refused
        (args.out / 'phone.json').write_text(json.dumps(phone.events, indent=1) + '\n')
    result['pass'] = all(result['checks'].values())
    (args.out / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))
    print('PASS' if result['pass'] else 'FAIL')
    return 0 if result['pass'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
