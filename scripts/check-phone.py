#!/usr/bin/env python3
"""The original phone screens and Bluetooth services with a made-up phone: see docs/PHONE.md."""
import argparse
import importlib.util
import json
from pathlib import Path
import threading
import time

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
        # "Could not connect to Audio Profile": there is none. The page leaves this screen by itself.
        lab.until("grep -q '>>> btpairing.PartialSuccess' /tmp/syslog.log")
        # The car dials the second contact.
        count = len(phone.events)
        lab.keys(HOME)
        shown(lab, 'HomeScreen')
        lab.keys(PRESS)
        shown(lab, 'Communication')
        lab.keys(DOWN, PRESS)
        shown(lab, 'Contacts')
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
    return {'events': phone.events, 'checks': checks, 'refused': phone.refused}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('qemu', 'kernel', 'lab', 'out'):
        parser.add_argument('--' + name, type=Path, required=True)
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
