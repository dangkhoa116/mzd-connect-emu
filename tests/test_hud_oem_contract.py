"""Verify the setting interpretation against actual pinned OEM ARM call sites.

This is independent of the shell command double: the former wrong 4/5
mapping could pass all double tests, but contradicts the original UIA.
"""
import hashlib
import json
import os
from pathlib import Path
import struct
import unittest

ROOT=Path(__file__).resolve().parents[1]


def words(path,address,count):
    data=path.read_bytes()
    if data[:6]!=b'\x7fELF\x01\x01':raise ValueError('Expected little endian ELF32')
    phoff=struct.unpack_from('<I',data,28)[0]
    entsize,num=struct.unpack_from('<HH',data,42)
    for i in range(num):
        kind,offset,va,_,size=struct.unpack_from('<5I',data,phoff+i*entsize)
        if kind==1 and va<=address and address+4*count<=va+size:
            return struct.unpack_from('<'+'I'*count,data,offset+address-va)
    raise ValueError('No backed ELF segment')


@unittest.skipUnless(os.environ.get('CMU_FIRMWARE_ROOT'),'Original firmware required')
class OriginalUiContract(unittest.TestCase):
    def test_display_is_native_zero_with_on_zero_and_off_one(self):
        fw=Path(os.environ['CMU_FIRMWARE_ROOT'])
        f=fw/'jci/mmui/uia/libjciuiavehsettings.so'
        pins=json.loads((ROOT/'config/lab-hud-settings-inputs.json').read_text())
        self.assertEqual(hashlib.sha256(f.read_bytes()).hexdigest(),pins[str(f.relative_to(fw))])
        # UIA_VEHSETTINGS_SetHudOpenClose: r0=0, compare UI value 1,
        # then r1=0 for UI ON (2), r1=1 for UI OFF (1).
        self.assertEqual(words(f,0xed68,4),(0xe3a00000,0xe3510001,0x13a01000,0x03a01001))
        c=json.loads((ROOT/'config/hud-oem-contract.json').read_text())
        self.assertEqual(c['display'],{'native_type':0,'enabled_raw':0,'disabled_raw':1})

    def test_navigation_ui_uses_settings_client_and_inverted_gui_value(self):
        fw=Path(os.environ['CMU_FIRMWARE_ROOT'])
        f=fw/'jci/mmui/uia/libjciuiavehsettings.so'
        # UIA_VEHSETTINGS_SetHudNavigation: UI OFF(1)->settings 2,
        # UI ON(2)->settings 1, then BL to Blm_Set_HUD_Navigation.
        self.assertEqual(words(f,0xef04,3),(0xe3500001,0x13a00001,0x03a00002))
        insn=words(f,0xef10,1)[0];imm=insn&0xffffff
        if imm&0x800000:imm-=0x1000000
        self.assertEqual(0xef10+8+4*imm,0x28e1c)
        # That wrapper calls SETTINGS_Client_ExtSet_NavigationSignal.
        self.assertEqual(words(f,0x28e38,1),(0xebff7a79,))
        client=fw/'jci/lib/libjcisettings_client.so'
        self.assertEqual(words(client,0x106510,1),(0xe3a030b4,))  # key ID 180
        c=json.loads((ROOT/'config/hud-oem-contract.json').read_text())['navigation']
        self.assertEqual(c['key_actions'],(c['key_id']<<16)|0x204)
        self.assertEqual((c['enabled_raw'],c['disabled_raw']),(1,2))

    def test_brightness_is_native_five_not_the_navigation_switch(self):
        f=Path(os.environ['CMU_FIRMWARE_ROOT'])/'jci/mmui/uia/libjciuiavehsettings.so'
        self.assertEqual(words(f,0xf580,2),(0xe3a00005,0xe2811014))  # type5, ui+20


if __name__=='__main__':unittest.main()
