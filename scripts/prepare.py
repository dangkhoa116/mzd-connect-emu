"""Create local loader prefix and disposable profile; never modify firmware."""
import os,shutil,hashlib
from pathlib import Path
r=Path(__file__).resolve().parents[1]
fw=Path(os.environ['CMU_FIRMWARE_ROOT']).resolve();mesa=Path(os.environ['CMU_MESA_ROOT']).resolve()
out=Path(os.environ.get('CMU_RUNTIME_ROOT',str(r/'local/runtime-root'))).resolve()
profile=Path(os.environ.get('CMU_PROFILE',str(r/'local/opera-home'))).resolve()
assert (fw/'jci/opera/opera').is_file(),'Missing original Opera'
loader=mesa/'lib/arm-linux-gnueabi/ld-linux.so.3'
assert loader.exists(),f'Missing modern ARM loader: {loader}'
out.mkdir(parents=True,exist_ok=True);(out/'lib').mkdir(exist_ok=True)
def link(p,target):
 if p.is_symlink():p.unlink()
 elif p.exists():raise RuntimeError(f'Refusing to overwrite {p}')
 p.symlink_to(target)
for p in fw.iterdir():
 if p.name!='lib':link(out/p.name,p)
for p in (fw/'lib').iterdir():
 link(out/'lib'/p.name,loader if p.name=='ld-linux.so.3' else p)
if not (out/'lib/ld-linux.so.3').is_symlink():link(out/'lib/ld-linux.so.3',loader)
# The vendor ABI expects the old SONAME; Mesa exports compatible window helpers.
p=mesa/'usr/lib/arm-linux-gnueabi/libwayland-egl.so.0'
if not p.exists():p.symlink_to('libwayland-egl.so.1')
if profile.exists():raise RuntimeError(f'Profile exists: {profile}. Select a fresh CMU_PROFILE.')
shutil.copytree(fw/'jci/opera/opera_home',profile) if (fw/'jci/opera/opera_home').is_dir() else profile.mkdir(parents=True)
ini=profile/'opera.ini'
if not ini.exists():
 candidates=list((fw/'jci/opera').rglob('opera.ini'))
 if not candidates:raise RuntimeError('Cannot find firmware opera.ini')
 shutil.copy2(candidates[0],ini)
s=ini.read_text();s=s.replace('Enable Webfonts=0','Enable Webfonts=1')
if 'Enable Webfonts=1' not in s:s=s.replace('[User Prefs]','[User Prefs]\nEnable Webfonts=1')
ini.write_text(s)
print('Opera SHA256:',hashlib.sha256((fw/'jci/opera/opera').read_bytes()).hexdigest())
print('Created runtime:',out,'profile:',profile)
