#!/usr/bin/env python3
"""The original navigation service and program with a card in the car's reader: see docs/NAVIGATION.md."""
import argparse
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('addon', HERE / 'addon-lab.py')
addon = importlib.util.module_from_spec(spec)
spec.loader.exec_module(addon)
HOME, RIGHT, PRESS = 102, 106, 28
READER = {'vendorid': 0x0424, 'productid': 0x4040}      # the SD card reader in the car's USB hub
STARTED = "grep -q ',NNG,SM_SVC_CMD_STARTED' /tmp/smevents.log"
JUDGED = "grep -qE 'NNG2NAVI_SDCard(Problem|SeemsOK)_Handler' /tmp/syslog.log"


def insert(lab, name, **ids):
    addon.compositor.monitor(lab.folder / 'qmp', 'device_add', driver='usb-storage', drive=name, bus='usb-bus.0', id=name, **ids)


def remove(lab, name):
    addon.compositor.monitor(lab.folder / 'qmp', 'device_del', id=name)


def run(args):
    content = args.content
    if not content:
        content = args.out / 'empty'
        (content / 'content').mkdir(parents=True)
        (content / 'content/readme.txt').write_text('No maps here.\n')
    image = addon.stick(content, args.out)
    args.card = addon.card(args.lab, args.out)
    receiver = addon.Receiver(args.out / 'guest', 11.1, 106.6, 0, 1798000000)
    checks, seen = {}, {}
    with addon.Lab(args, args.out / 'guest', receiver=receiver) as lab:
        lab.home()
        qmp = lab.folder / 'qmp'
        # The program writes to the real card in the car; here the copy in OUT takes that.
        addon.compositor.monitor(qmp, 'blockdev-add', driver='raw', **{'node-name': 'nav'}, file={'driver': 'file', 'filename': str(image)})
        lab.until("grep -q 'jcinavi,SM_SVC_CMD_STARTED' /tmp/smevents.log", 120)
        # Control: the same card in an ordinary USB reader is no navigation card.
        insert(lab, 'nav')
        lab.until(f'grep -q {addon.STICK} /proc/mounts')
        code, _ = lab.shell(f'sleep 10; ! {STARTED} && ! grep -q sd_nav /proc/mounts')
        checks['ordinary reader ignored'] = code == 0
        remove(lab, 'nav')
        lab.until(f'! grep -q {addon.STICK} /proc/mounts')
        # The car's reader: mounted by the navigation service, which then starts the program.
        insert(lab, 'nav', **READER)
        lab.until('grep -q sd_nav /proc/mounts')
        lab.until(STARTED)
        checks['program started'] = True
        lab.until(JUDGED, 180)
        _, text = lab.shell("grep -oE 'NNG2NAVI_SDCard(Problem|SeemsOK)_Handler.*' /tmp/syslog.log | tail -1")
        seen['verdict'] = text.strip()
        checks['verdict'] = ('SeemsOK' in text) if args.content else ("'NOT_NAVI'" in text)
        if not args.content:
            lab.until("grep -q 'Displaying new sbn: emnaviemnaviSDCardSbn' /tmp/syslog.log")
        lab.picture('card')
        # The screen behind the NAV button.
        lab.keys(HOME, RIGHT)
        lab.steady('home')
        lab.keys(PRESS)
        if args.content:
            lab.steady('nav', 120)
        else:
            lab.shown('Compass')
            lab.steady('nav')
            code, _ = lab.shell("grep -q sd_nav /proc/mounts")
            remove(lab, 'nav')
            lab.until('! grep -q sd_nav /proc/mounts')
            checks['card out'] = code == 0
        _, text = lab.shell("grep -E ',NNG,' /tmp/smevents.log | tail -4")
        seen['program'] = text.split()
    return {'seen': seen, 'checks': checks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('qemu', 'kernel', 'lab', 'out'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--content', type=Path, help='folder with the files of your own navigation card; it is copied')
    args = parser.parse_args()
    addon.compositor.prepare(args)
    result = run(args)
    result['pass'] = all(result['checks'].values())
    (args.out / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))
    print('PASS' if result['pass'] else 'FAIL')
    return 0 if result['pass'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
