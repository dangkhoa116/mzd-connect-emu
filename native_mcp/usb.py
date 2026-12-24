"""Session-owned QMP USB storage using fresh COW overlays, never host devices.

Host attachment/removal evidence is distinct from guest enumeration, popup or
installation. Input is an explicitly raw regular-file disk image. Writes go to
the owned qcow2 overlay; the backing raw/file nodes are explicitly read-only.
"""
import asyncio
import hashlib
import json
from pathlib import Path
import shutil
import stat
import uuid

MAX_IMAGE_BYTES = 64 * 1024**3
USB_BUS = 'nativeusb.0'


def resolve_qemu_img(value='qemu-img'):
    executable = shutil.which(str(value))
    if not executable:
        raise ValueError('qemu-img is unavailable; configure qemu_img or QEMU_IMG')
    return str(Path(executable).resolve())


def inspect_raw_image(value):
    path = Path(value).expanduser().resolve(strict=True)
    info = path.stat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError('USB source must be a regular raw image file, never a host device')
    if not 512 <= info.st_size <= MAX_IMAGE_BYTES or info.st_size % 512:
        raise ValueError('USB raw image must be 512-byte aligned and 512 bytes..64 GiB')
    with path.open('rb') as stream:
        if stream.read(4) == b'QFI\xfb':
            raise ValueError('USB input is qcow2; this interface accepts explicit raw images only')
        stream.seek(0)
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    after = path.stat()
    identity = lambda item: (item.st_dev,item.st_ino,item.st_size,item.st_mtime_ns)
    if identity(info) != identity(after):
        raise ValueError('USB source changed during read-only inspection')
    return path, {'source_size':info.st_size,'source_sha256':digest,
                  'source_identity':[info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns]}


class UsbStorage:
    def __init__(self, qmp, output, qemu_img='qemu-img'):
        self.qmp = qmp
        self.output = Path(output)
        self.qemu_img = str(qemu_img)
        self.lock = asyncio.Lock()
        self.current = None
        self.history = []
        self.session_ended = False

    def status(self):
        return {'enabled':True,'connected':bool(self.current and self.current.get('device_added')
                                               and not self.current.get('device_deleted')
                                               and not self.session_ended),
                'session_ended':self.session_ended,
                'current':dict(self.current) if self.current else None,
                'last':dict(self.history[-1]) if self.history else None,
                'guest_enumeration_verified':False,'guest_ui_verified':False,
                'installation_verified':False,
                'scope':'Real QMP USB attachment with an owned COW disk, not proof of guest UI/install'}

    def _save(self):
        self.output.mkdir(parents=True,exist_ok=True)
        (self.output/'usb.json').write_text(json.dumps({**self.status(),'history':self.history},indent=2)+'\n')

    async def insert(self, image, image_format='raw'):
        async with self.lock:
            if self.session_ended:
                raise RuntimeError('USB owning QEMU session has ended')
            if self.current:
                raise RuntimeError('A USB medium is attached or removal/cleanup is pending')
            if image_format != 'raw':
                raise ValueError('USB image_format must be explicitly raw')
            executable = resolve_qemu_img(self.qemu_img)
            source, metadata = await asyncio.to_thread(inspect_raw_image,image)
            ident = uuid.uuid4().hex[:16]
            node, device = 'nu_disk_'+ident, 'nu_usb_'+ident
            directory = self.output/ident
            directory.mkdir(parents=True,exist_ok=False)
            overlay = directory/'usb.qcow2'
            record = {**metadata,'source':str(source),'source_format':'raw',
                      'overlay':str(overlay.resolve()),'overlay_format':'qcow2',
                      'backing_read_only':True,'node':node,'device':device,'bus':USB_BUS,
                      'phase':'preparing','backend_added':False,'device_added':False,
                      'device_deleted':False,'backend_deleted':False,
                      'guest_enumeration_verified':False,'guest_ui_verified':False,
                      'installation_verified':False}
            self.history.append(record)
            self.history = self.history[-32:]
            self.current = record
            self._save()
            process = None
            try:
                process = await asyncio.create_subprocess_exec(
                    executable,'create','-q','-f','qcow2','-F','raw','-b',str(source),str(overlay),
                    stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
                try:
                    stdout, stderr = await asyncio.wait_for(process.communicate(),15)
                except BaseException:
                    if process.returncode is None:
                        process.kill()
                        await process.wait()
                    raise
                if process.returncode:
                    raise RuntimeError('qemu-img create failed: '+stderr.decode(errors='replace')[:2000])
                info = source.stat()
                if [info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns] != metadata['source_identity']:
                    raise RuntimeError('USB source changed while preparing overlay')
                # Override the backing graph explicitly instead of trusting
                # image-format auto detection or writable backing defaults.
                # A lost reply does not establish whether QEMU added the
                # backend. Retain ownership until cleanup is acknowledged.
                record['backend_add_requested'] = True
                await self.qmp.command('blockdev-add',{
                    'driver':'qcow2','node-name':node,
                    'file':{'driver':'file','filename':str(overlay.resolve())},
                    'backing':{'driver':'raw','read-only':True,
                               'file':{'driver':'file','filename':str(source),'read-only':True}}})
                record['backend_added'] = True
                record['phase'] = 'attaching'
                record['device_add_requested'] = True
                await self.qmp.command('device_add',{'driver':'usb-storage','id':device,
                                                    'drive':node,'bus':USB_BUS,'serial':ident,
                                                    'removable':True})
                record['device_added'] = True
                record['phase'] = 'attached'
                self._save()
                return self.status()
            except BaseException as error:
                record['error'] = str(error) or type(error).__name__
                record['phase'] = 'attach-failed'
                if record.get('backend_add_requested'):
                    # blockdev-del itself refuses an attached/in-use node. On
                    # timeout/uncertain device_add, never discard a live disk.
                    try:
                        await self.qmp.command('blockdev-del',{'node-name':node})
                    except Exception as cleanup_error:
                        record['phase'] = 'attach-uncertain'
                        record['cleanup_error'] = str(cleanup_error)
                    else:
                        record['backend_deleted'] = True
                        self.current = None
                else:
                    self.current = None
                self._save()
                raise

    async def remove(self, timeout=5):
        if not 0 < timeout <= 30:
            raise ValueError('USB removal timeout must be >0 and <=30 seconds')
        async with self.lock:
            if self.session_ended:
                raise RuntimeError('USB owning QEMU session has ended')
            record = self.current
            if not record:
                return self.status()
            try:
                if not record['device_deleted']:
                    if record['phase'] != 'ejecting':
                        record['delete_since'] = self.qmp.event_sequence
                        record['phase'] = 'ejecting'
                        # The matching event may precede this command's return.
                        self._save()
                        await self.qmp.command('device_del',{'id':record['device']})
                    event = await self.qmp.wait_event('DEVICE_DELETED',device=record['device'],
                                                     since=record['delete_since'],timeout=timeout)
                    record['device_deleted'] = True
                    record['deletion_event'] = event
                    record['phase'] = 'device-removed'
                    self._save()
                if record['backend_added'] and not record['backend_deleted']:
                    await self.qmp.command('blockdev-del',{'node-name':record['node']})
                    record['backend_deleted'] = True
                record['phase'] = 'removed'
                self.current = None
                self._save()
                return self.status()
            except BaseException as error:
                record['error'] = str(error) or type(error).__name__
                # Timeout retains the device record, backend and overlay.
                # A later remove retries the event wait/backend cleanup.
                self._save()
                raise

    def stopped(self):
        self.session_ended = True
        if self.current:
            self.current['phase'] = 'session-stopped'
            self.current['reason'] = 'owning session stopped; no USB deletion event is inferred'
        if self.history:
            self._save()
