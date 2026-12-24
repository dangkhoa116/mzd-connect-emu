"""USB lifecycle and persistent storage checks; doubles do not prove OEM UI."""
import asyncio
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from native_mcp.runtime import Qmp
from native_mcp.usb import UsbStorage, inspect_raw_image
from native_mcp.storage import StateDisks, update_flash


class EventProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_event_before_response_is_retained_and_device_attributed(self):
        reader = asyncio.StreamReader()
        class Writer:
            def write(self, data):
                request = json.loads(data)
                self.request = request
                reader.feed_data((json.dumps({'event': 'DEVICE_DELETED', 'data': {'device': 'other'}})+'\n').encode())
                reader.feed_data((json.dumps({'event': 'DEVICE_DELETED', 'data': {'device': 'ours'}})+'\n').encode())
                reader.feed_data((json.dumps({'id': request['id'], 'return': {}})+'\n').encode())
            async def drain(self): pass
        writer = Writer()
        qmp = Qmp(reader, writer)
        since = qmp.event_sequence
        await qmp.command('device_del', {'id': 'ours'})
        event = await qmp.wait_event('DEVICE_DELETED', device='ours', since=since)
        self.assertEqual(event['data']['device'], 'ours')
        self.assertEqual(writer.request['arguments'], {'id': 'ours'})
        with self.assertRaises(TimeoutError):
            await qmp.wait_event('DEVICE_DELETED', device='absent', timeout=.02, since=since)


@unittest.skipUnless(shutil.which('qemu-img'), 'Requires actual qemu-img')
class MediaTests(unittest.IsolatedAsyncioTestCase):
    async def test_backend_add_lost_reply_does_not_drop_uncertain_ownership(self):
        class Peer:
            event_sequence = 0
            def __init__(self): self.calls = []
            async def command(self, op, args=None):
                self.calls.append(op)
                raise TimeoutError('QMP reply lost')
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root/'usb.img'
            source.write_bytes(bytes(1024*1024))
            peer = Peer()
            usb = UsbStorage(peer, root/'owned')
            with self.assertRaises(TimeoutError): await usb.insert(source)
            self.assertEqual(peer.calls, ['blockdev-add', 'blockdev-del'])
            state = usb.status()
            self.assertFalse(state['connected'])
            self.assertEqual(state['current']['phase'], 'attach-uncertain')
            self.assertTrue(Path(state['current']['overlay']).is_file())
            with self.assertRaises(RuntimeError): await usb.insert(source)
            usb.stopped()
            self.assertTrue(usb.status()['session_ended'])

    async def test_eject_timeout_retains_backend_until_matching_event(self):
        class Peer:
            event_sequence = 0
            def __init__(self): self.calls, self.timeout = [], True
            async def command(self, op, args=None): self.calls.append((op, args)); return {}
            async def wait_event(self, name, **kwargs):
                if self.timeout: raise TimeoutError('No deletion observed')
                return {'event': name, 'data': {'device': kwargs['device']}}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root/'usb.img'
            source.write_bytes(bytes(1024*1024))
            before = hashlib.sha256(source.read_bytes()).hexdigest()
            peer = Peer()
            usb = UsbStorage(peer, root/'owned')
            attached = await usb.insert(source)
            self.assertTrue(attached['connected'])
            self.assertFalse(attached['installation_verified'])
            with self.assertRaises(RuntimeError): await usb.insert(source)
            with self.assertRaises(TimeoutError): await usb.remove(.01)
            self.assertTrue(usb.status()['connected'])
            self.assertNotIn('blockdev-del', [op for op, _ in peer.calls])
            peer.timeout = False
            removed = await usb.remove()
            self.assertFalse(removed['connected'])
            self.assertEqual([op for op, _ in peer.calls].count('device_del'), 1)
            self.assertEqual(peer.calls[-1][0], 'blockdev-del')
            self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), before)
            self.assertTrue(Path(removed['last']['overlay']).is_file())

    async def test_rejects_host_devices_and_qcow_disguised_as_raw(self):
        with self.assertRaises(ValueError): inspect_raw_image('/dev/null')
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'notraw.img'
            path.write_bytes(b'QFI\xfb'+bytes(1020))
            with self.assertRaises(ValueError): inspect_raw_image(path)


@unittest.skipUnless(all(shutil.which(x) for x in ('qemu-img', 'qemu-io', 'mke2fs', 'debugfs')),
                     'Requires actual disk tools')
class PersistentDisksTests(unittest.TestCase):
    def test_skill_audit_refuses_live_state_and_reads_stopped_disk_without_contents(self):
        import zipfile
        path = ROOT/'skills/mzd-usb-install-test/scripts/audit-state.py'
        spec = importlib.util.spec_from_file_location('audit_native_state', path)
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            base = root/'base.img'; base.write_bytes(bytes(1024*1024))
            state = StateDisks(root/'state',base)
            payload = root/'payload'; payload.write_bytes(b'private-value marker\n')
            subprocess.run(['debugfs','-w','-R',f'write {payload} /data_persist/marker',str(state.data)],
                           check=True,capture_output=True)
            manifest = root/'spec.json'
            manifest.write_text(json.dumps([
                {'disk':'data','path':'/data_persist/marker','marker':'marker','kit_member':'payload'},
                {'disk':'data','path':'/data_persist/absent'}]))
            kit = root/'kit.zip'
            with zipfile.ZipFile(kit,'w') as archive: archive.writestr('payload',payload.read_bytes())
            with self.assertRaises(BlockingIOError): module.audit(root/'state',manifest,kit)
            state.close()
            before = hashlib.sha256((root/'state/persistent.ext2').read_bytes()).hexdigest()
            result = module.audit(root/'state',manifest,kit)
            self.assertTrue(result['files'][0]['matches_kit'])
            self.assertEqual(result['files'][0]['marker_count'],1)
            self.assertFalse(result['files'][1]['exists'])
            self.assertNotIn('private-value',json.dumps(result))
            self.assertEqual(hashlib.sha256((root/'state/persistent.ext2').read_bytes()).hexdigest(),before)

    def test_nor_state_is_erased_once_and_retained_with_layout_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'flash'
            banks = update_flash(path)
            self.assertEqual(len(banks), 1)
            with banks[0].open('r+b') as stream:
                self.assertEqual(stream.read(4096), b'\xff'*4096)
                stream.seek(1234); stream.write(b'update-state')
            reused = update_flash(path)
            with reused[0].open('rb') as stream:
                stream.seek(1234); self.assertEqual(stream.read(12), b'update-state')
            (path/'flash.json').write_text('{}')
            with self.assertRaises(ValueError): update_flash(path)

    def test_write_reopen_lock_and_base_binding(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            base = root/'base.img'
            base.write_bytes(bytes(1024*1024))
            before = base.read_bytes()
            state = StateDisks(root/'state', base)
            with self.assertRaises(BlockingIOError): StateDisks(root/'state', base)
            subprocess.run(['qemu-io', '-f', 'qcow2', '-c', 'write -P 0x5a 4096 512', str(state.root)],
                           check=True, capture_output=True)
            payload = root/'payload'; payload.write_bytes(b'persist-after-reset\n')
            subprocess.run(['debugfs', '-w', '-R', f'write {payload} /data_persist/marker', str(state.data)],
                           check=True, capture_output=True)
            state.close()
            reopened = StateDisks(root/'state', base)
            subprocess.run(['qemu-io', '-f', 'qcow2', '-c', 'read -P 0x5a 4096 512', str(reopened.root)],
                           check=True, capture_output=True)
            content = subprocess.check_output(['debugfs', '-R', 'cat /data_persist/marker', str(reopened.data)],
                                              stderr=subprocess.DEVNULL)
            self.assertEqual(content, payload.read_bytes())
            reopened.close()
            self.assertEqual(base.read_bytes(), before)
            base.write_bytes(b'X'+before[1:])
            with self.assertRaisesRegex(ValueError, 'different base'): StateDisks(root/'state', base)


@unittest.skipUnless(all(shutil.which(x) for x in ('mkfs.fat','mcopy','mmd')), 'Requires actual FAT tools')
class KitImageTests(unittest.TestCase):
    def test_fat_roundtrip_keeps_literal_trigger_filename_and_rejects_traversal(self):
        import zipfile
        spec = importlib.util.spec_from_file_location('prepare_usb', ROOT/'scripts/prepare-usb-image.py')
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); kit = root/'kit.zip'
            trigger = '$(S=x;[ $N = 1 ]&&echo ok).up'
            with zipfile.ZipFile(kit, 'w') as archive:
                archive.writestr(trigger, b'TEST ONLY DO NOT EXECUTE\n')
                archive.writestr('payload/a.txt', b'exact bytes\x00\xff')
            report = module.build(kit, root/'usb.img', 64)
            self.assertTrue(report['all_files_read_back_exactly'])
            self.assertFalse(report['installer_executed'])
            self.assertEqual((root/'usb.img').read_bytes()[510:512], b'\x55\xaa')
            with zipfile.ZipFile(root/'bad.zip', 'w') as archive: archive.writestr('../outside', b'bad')
            with self.assertRaises(ValueError): module.build(root/'bad.zip', root/'bad.img', 64)
            self.assertFalse((root/'bad.img').exists())


if __name__ == '__main__': unittest.main()
