"""Launch a supplied URL in the original ARM engine, without the widget fixture."""
import os
import subprocess
import sys
import time
from pathlib import Path

repo = Path(__file__).resolve().parents[1]
fw = Path(os.environ['CMU_FIRMWARE_ROOT']).resolve()
mesa = Path(os.environ['CMU_MESA_ROOT']).resolve()
runtime_root = Path(os.environ.get('CMU_RUNTIME_ROOT', str(repo / 'local/runtime-root'))).resolve()
profile = Path(os.environ.get('CMU_PROFILE', str(repo / 'local/opera-home'))).resolve()
output = Path(os.environ.get('RUN_DIR', str(repo / 'runs/manual'))).resolve()
output.mkdir(parents=True, exist_ok=True)
socket_dir = output / 'wayland-runtime'
socket_dir.mkdir(exist_ok=True, mode=0o700)
socket_dir.chmod(0o700)
url = sys.argv[1] if len(sys.argv) == 2 else 'about:blank'
guest_env = {
    'LD_LIBRARY_PATH': f'{mesa}/lib/arm-linux-gnueabi:{mesa}/usr/lib/arm-linux-gnueabi:/jci/lib:/usr/lib:/lib',
    'LIBGL_DRIVERS_PATH': str(mesa / 'usr/lib/arm-linux-gnueabi/dri'),
    '__EGL_VENDOR_LIBRARY_FILENAMES': str(mesa / 'usr/share/glvnd/egl_vendor.d/50_mesa.json'),
    'LIBGL_ALWAYS_SOFTWARE': '1', 'GALLIUM_DRIVER': os.environ.get('CMU_GALLIUM_DRIVER','llvmpipe'), 'LP_NUM_THREADS': os.environ.get('CMU_RENDER_THREADS','1'), 'EGL_PLATFORM': 'wayland',
    'OPERA_DIR': '/jci/opera/opera_dir', 'OPERA_HOME': str(profile),
    'FREETYPE_FONT_SET': 'YES', 'OPERA_FONTS': '/jci/fonts',
    'XDG_RUNTIME_DIR': str(socket_dir), 'WAYLAND_DISPLAY': 'wayland-cmu',
    'WAYLAND_IVI_SURFACE_ID': '2',
}
args = [os.environ.get('QEMU_ARM', 'qemu-arm'), '-cpu', 'cortex-a9', '-L', str(runtime_root)]
for key, value in guest_env.items():
    args += ['-E', key + '=' + value]
args += [str(fw / 'jci/opera/opera'), '--noWatchdogs', '-u', url]
bridge = None
browser = None
with (output / 'bridge.log').open('w') as bridge_log, (output / 'opera.log').open('w') as opera_log:
    try:
        bridge = subprocess.Popen([str(repo / 'build/bridge')],
            env=dict(os.environ, XDG_RUNTIME_DIR=str(socket_dir), BRIDGE_OUT=str(output)),
            stdout=bridge_log, stderr=bridge_log)
        time.sleep(0.5)
        if bridge.poll() is not None:
            raise RuntimeError('Bridge failed; inspect bridge.log')
        browser = subprocess.Popen(args, stdout=opera_log, stderr=opera_log)
        print('Running original ARM Opera. Frame buffers:', output, flush=True)
        code = browser.wait()
    except KeyboardInterrupt:
        code = 130
    finally:
        for process in (browser, bridge):
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
sys.exit(code)
