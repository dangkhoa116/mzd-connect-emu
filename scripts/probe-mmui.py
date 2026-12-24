"""Bounded native MMUI standalone probe, with a private legacy Wayland bridge."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import time
import threading

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--capture-syslog', action='store_true', help='Isolate /dev/log in a disposable native prefix and capture service diagnostics')
parser.add_argument('--private-bus', action='store_true', help='Supply an isolated session bus, without JCI service implementations')
parser.add_argument('--native-libc', action='store_true', help='Use the supplied original firmware loader and libraries')
parser.add_argument('--out', type=Path, default=Path('runs/mmui-probe'))
parser.add_argument('--port', type=int, default=9017)
parser.add_argument('--seconds', type=int, default=15)
args = parser.parse_args()
repo = Path(__file__).resolve().parents[1]
fw, mesa = Path(os.environ['CMU_FIRMWARE_ROOT']), Path(os.environ['CMU_MESA_ROOT'])
args.out.mkdir(parents=True, exist_ok=True)
runtime = args.out.resolve() / 'wayland-runtime'
runtime.mkdir(exist_ok=True, mode=0o700)
runtime.chmod(0o700)
prefix = fw.resolve() if args.native_libc else Path(os.environ.get('CMU_RUNTIME_ROOT',repo/'local/runtime-root')).resolve()
syslog_socket=None
if args.capture_syslog:
    if not args.native_libc:parser.error('--capture-syslog requires --native-libc')
    prefix=args.out.resolve()/'guest-root'
    prefix.mkdir(exist_ok=True)
    for item in fw.resolve().iterdir():
        target=prefix/item.name
        if item.name in ('dev','tmp'):
            target.mkdir(exist_ok=True)
        elif not target.is_symlink() and not target.exists():target.symlink_to(item)
    syslog_socket=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
    syslog_socket.bind(str(prefix/'dev/log'))
    syslog_socket.settimeout(.2)
    def capture():
        with (args.out/'syslog.log').open('wb') as output:
            while True:
                try:output.write(syslog_socket.recv(16384)+b'\n');output.flush()
                except socket.timeout:continue
                except OSError:break
    threading.Thread(target=capture,daemon=True).start()
command = [os.environ.get('QEMU_ARM','qemu-arm'), '-g',str(args.port), '-strace', '-cpu','cortex-a9',
           '-L',str(prefix)]
guest = {'LD_LIBRARY_PATH':f'{mesa}/lib/arm-linux-gnueabi:{mesa}/usr/lib/arm-linux-gnueabi:/jci/lib:/usr/lib:/lib',
         'XDG_RUNTIME_DIR':str(runtime),'WAYLAND_DISPLAY':'wayland-cmu',
         'DBUS_SESSION_BUS_ADDRESS':'unix:path='+str(runtime/'missing-bus'),
         'DBUS_SYSTEM_BUS_ADDRESS':'unix:path='+str(runtime/'missing-bus')}
if args.private_bus:
    guest['DBUS_SESSION_BUS_ADDRESS']='unix:path='+str(runtime/'dbus')
    guest['DBUS_SYSTEM_BUS_ADDRESS']=guest['DBUS_SESSION_BUS_ADDRESS']
if args.native_libc:guest['LD_LIBRARY_PATH']='/jci/lib:/usr/lib:/lib'
for key,value in guest.items():command += ['-E',key+'='+value]
command += [str(fw/'jci/sm/sm_svclauncher'),'-s','jciMMUI','/jci/mmui/svcjcimmui.so',
            '-a','mouse=filtered-mouse0, keyboard=filtered-keyboard0, display=filtered-touchscreen0']
processes=[]
connection=None
report={'original_firmware_libc':args.native_libc,'private_bus':args.private_bus,'isolated_syslog':args.capture_syslog,'native_mmui_ready':False,'service_dependencies_supplied':False,'stops':[]}
with (args.out/'trace.log').open('w') as log, (args.out/'bridge.log').open('w') as bridge_log:
 try:
    if args.private_bus:
        processes.append(subprocess.Popen(['dbus-daemon','--session','--nofork','--address=unix:path='+str(runtime/'dbus')],stdout=bridge_log,stderr=bridge_log))
        time.sleep(.3)
    processes.append(subprocess.Popen([str(repo/'build/bridge')],env=dict(os.environ,
        XDG_RUNTIME_DIR=str(runtime),BRIDGE_OUT=str(args.out.resolve())),stdout=bridge_log,stderr=bridge_log))
    time.sleep(.3)
    p=subprocess.Popen(command,stdout=log,stderr=log);processes.append(p)
    deadline=time.monotonic()+args.seconds
    while time.monotonic()<deadline:
        try:connection=socket.create_connection(('127.0.0.1',args.port),.3);break
        except OSError:time.sleep(.1)
    if connection is None:raise RuntimeError('Debugger socket unavailable')
    connection.settimeout(args.seconds)
    def packet(command):
        data=command.encode();connection.sendall(b'$'+data+b'#'+('%02x'%(sum(data)&255)).encode())
        while True:
            b=connection.recv(1)
            if not b:raise EOFError('Debugger closed')
            if b==b'$':break
        response=b''
        while True:
            b=connection.recv(1)
            if not b:raise EOFError('Debugger closed')
            if b==b'#':break
            response+=b
        checksum=connection.recv(2)
        if int(checksum,16)!=sum(response)&255:raise ValueError('Debugger checksum mismatch')
        connection.sendall(b'+');return response.decode()
    report['stops'].append(packet('?'))
    stop=packet('c')
    while time.monotonic()<deadline:
        report['stops'].append(stop)
        if stop.startswith(('W','X')):
            report.update(status='process-exited-before-readiness',exit_packet=stop)
            break
        if stop.startswith(('T0b','S0b','T06','S06')):
            registers=packet('g')
            values=[int.from_bytes(bytes.fromhex(registers[i:i+8]),'little') for i in range(0,128,8)]
            report.update(pc=hex(values[15]),lr=hex(values[14]),sp=hex(values[13]),
                          status='native-fault-observed')
            break
        # Deliver feature-detection signals to the original installed handlers.
        stop=packet('C'+stop[1:3])
 except (TimeoutError,OSError,EOFError) as error:
    report['status']='probe-ended-without-readiness'
    report['diagnostic']=str(error)
 finally:
    if connection:connection.close()
    if syslog_socket:syslog_socket.close()
    for p in reversed(processes):
        if p.poll() is None:
            p.terminate()
            try:p.wait(timeout=3)
            except subprocess.TimeoutExpired:p.kill();p.wait()
(args.out/'probe.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report,indent=2))
