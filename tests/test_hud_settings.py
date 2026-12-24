"""Guest helper against an explicit D-Bus double; the OEM ABI is checked separately."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
DOUBLE='''#!/usr/bin/env python3
import json,os,sys
from pathlib import Path
p=Path(os.environ['HUD_TEST_STATE']);s=json.loads(p.read_text())
path='/com/jci/settings' if '/com/jci/settings' in sys.argv else '/com/jci/navi2IHU'
i=sys.argv.index(path);method=sys.argv[i+1].rsplit('.',1)[-1];args=sys.argv[i+2:]
s['calls'].append([method,args]);p.write_text(json.dumps(s))
if s.get('broken'):sys.exit(7)
if path=='/com/jci/settings':
 assert args[:3]==['string:com/jci/blm/settings','string:HUD','string:NavigationSignal']
 assert args[-2:]==['uint32:0','uint32:'+('64' if method=='Get_Settings_S16' else '67')]
 if method=='Set_Settings_S16' and not s.get('ignore_write'):
  s['navigation']=int(args[3].split(':')[1]);p.write_text(json.dumps(s))
 if method=='Get_Settings_S16':print('   int16 '+str(s['navigation']))
 print('   uint32 '+str(s.get('settings_result',100)))
elif method=='GetHUDSetting':print('   int32 '+str(s[args[0].split(':')[1]]))
elif method=='SetHUDSetting':
 if not s.get('ignore_write'):
  s[args[0].split(':')[1]]=int(args[1].split(':')[1]);p.write_text(json.dumps(s))
elif method=='ResetHUDSettings':
 for i,v in enumerate([1,14,0,2,1,20,3]):s[str(i)]=v
 p.write_text(json.dumps(s))
elif method=='GetHUDIsInstalled':print('   boolean true')
elif method=='GetHUDControlAllowed':print('   int32 1')
else:sys.exit(8)
'''
NAV_DOUBLE='''#!/usr/bin/env python3
import json,os,sys
from pathlib import Path
p=Path(os.environ['HUD_TEST_STATE']);s=json.loads(p.read_text());op=sys.argv[1]
s['calls'].append(['NAVIGATION_NATIVE_'+('GET' if op=='status' else 'SET'),[op]])
if op.startswith('variant') and not s.get('ignore_write'):s['variant']=int(op[-1])
elif op!='status' and not s.get('ignore_write'):s['navigation']=1 if op=='on' else 2
p.write_text(json.dumps(s))
if s.get('broken') or s.get('settings_result',100)!=100:sys.exit(1)
print('HUD_NAVIGATION_VALUE '+str(s['navigation']))
print('HUD_VARIANT_VALUE '+str(s['variant']))
'''


class HudSettingsTests(unittest.TestCase):
    def run_helper(self,args,**changes):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);state=folder/'state.json';stub=folder/'dbus-double'
            stub.write_text(DOUBLE);stub.chmod(0o700)
            nav=folder/'navigation-double';nav.write_text(NAV_DOUBLE);nav.chmod(0o700)
            initial={str(i):v for i,v in enumerate([1,14,0,2,1,20,3])}
            initial.update(navigation=2,variant=0,calls=[]);initial.update(changes)
            state.write_text(json.dumps(initial))
            source=(ROOT/'examples/lab-hud-settings.sh').read_text()
            source=source.replace('/usr/bin/dbus-send',str(stub)).replace('busybox usleep 200000',':').replace('busybox ','')
            source=source.replace('/tmp/lab-hud-navigation',str(nav))
            script=folder/'helper.sh';script.write_text(source)
            run=subprocess.run(['sh',str(script),*args],env=dict(os.environ,HUD_TEST_STATE=str(state)),capture_output=True,text=True,timeout=15)
            return run,json.loads(state.read_text())

    def test_status_reads_seven_native_fields_and_the_separate_navigation_key(self):
        run,state=self.run_helper(['status'])
        self.assertEqual(run.returncode,0,run.stderr)
        self.assertIn('HUD_SETTINGS_DISPLAY 1',run.stdout)
        self.assertIn('HUD_SETTINGS_NAVIGATION 2',run.stdout)
        self.assertEqual(sum(c[0]=='GetHUDSetting' for c in state['calls']),7)
        self.assertNotIn('SetHUDSetting',[c[0] for c in state['calls']])

    def test_display_uses_native_zero_and_inverted_on_off(self):
        for enabled,value in [('on',0),('off',1)]:
            run,state=self.run_helper(['display',enabled])
            self.assertEqual(run.returncode,0,run.stderr)
            self.assertEqual(state['calls'][0],['SetHUDSetting',['int32:0','int32:'+str(value)]])
            self.assertEqual(state['5'],20)  # brightness is never changed
            self.assertEqual(state['4'],1)   # former wrongly used field
            self.assertIn('confirmed=1',run.stdout)

    def test_navigation_uses_settings_s16_instead_of_native_brightness(self):
        for enabled,value in [('on',1),('off',2)]:
            run,state=self.run_helper(['navigation',enabled])
            self.assertEqual(run.returncode,0,run.stderr)
            self.assertEqual(state['calls'][0],['NAVIGATION_NATIVE_SET',[enabled]])
            self.assertEqual(state['navigation'],value)
            self.assertEqual(state['5'],20)
            self.assertNotIn('SetHUDSetting',[c[0] for c in state['calls']])

    def test_windshield_color_variant_is_set_and_read_through_original_client(self):
        run,state=self.run_helper(['variant','2'])
        self.assertEqual(run.returncode,0,run.stderr)
        self.assertEqual(state['variant'],2)
        self.assertIn('HUD_SETTINGS_VARIANT 2',run.stdout)
        self.assertEqual(state['5'],20)

    def test_control_conversion_matches_ui_slider_values(self):
        for setting,arg,field,raw in [('height','-13','1',27),('height','13','1',1),
                ('brightness_mode','manual','2',1),('calibration','-2','3',0),
                ('brightness','20','5',40),('rotation','-3','6',0)]:
            run,state=self.run_helper([setting,arg])
            self.assertEqual(run.returncode,0,run.stderr)
            self.assertEqual(state[field],raw)

    def test_reset_uses_original_method_and_keeps_separate_navigation_readback(self):
        run,state=self.run_helper(['reset'])
        self.assertEqual(run.returncode,0,run.stderr)
        self.assertEqual(state['calls'][0],['ResetHUDSettings',[]])
        self.assertEqual(state['navigation'],2)

    def test_no_confirmation_on_mismatched_readback_or_rejected_settings(self):
        for setting in ('display','navigation'):
            run,state=self.run_helper([setting,'on'],ignore_write=True)
            self.assertNotEqual(run.returncode,0)
            self.assertIn('confirmed=0',run.stdout)
        run,state=self.run_helper(['navigation','on'],settings_result=201)
        self.assertNotEqual(run.returncode,0)

    def test_original_errors_and_invalid_inputs_fail_before_writing(self):
        run,state=self.run_helper(['status'],broken=True)
        self.assertNotEqual(run.returncode,0)
        for args in (['status','on'],['display','2'],['navigation;reboot','on'],
                     ['height','14'],['height','1+1'],['brightness','021'],['rotation','-4']):
            run,state=self.run_helper(args)
            self.assertEqual(run.returncode,64,args)
            self.assertEqual(state['calls'],[])


if __name__=='__main__':unittest.main()
