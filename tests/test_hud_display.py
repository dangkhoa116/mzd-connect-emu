"""Declared navigation presentation, separate from original wire values."""
import copy
import unittest
from native_mcp.hud_display import presentation
from native_mcp.hud_settings import request,parse


class DisplayTests(unittest.TestCase):
    def test_settings_matrix_gates_presentation_without_rewriting_wire(self):
        g={'icon':0,'speed_limit':60,'road':'SIGN','clear':False}
        before=copy.deepcopy(g)
        for present,display,navigation,reason in [
                (True,True,True,'visible'),(True,False,True,'hud_off'),
                (True,True,False,'navigation_off'),(False,True,True,'hud_absent'),
                (False,False,True,'hud_absent'),(False,True,False,'hud_absent')]:
            settings={'installed':present,'enabled':{'display':display,'navigation':navigation}}
            p=presentation(g,settings)
            self.assertEqual(p['reason'],reason)
            self.assertEqual(p['visible'],reason=='visible')
            self.assertEqual(g,before)
            self.assertFalse(p['physical_ecu_gating_verified'])

    def test_clear_and_no_data_are_blank_and_unconfigured_profile_is_explicit(self):
        self.assertEqual(presentation(None)['reason'],'waiting_for_guidance')
        self.assertEqual(presentation({'clear':True})['reason'],'cleared')
        self.assertFalse(presentation(None)['settings_verified'])


class SettingsParserTests(unittest.TestCase):
    def test_typed_controls_reject_bool_conflicting_and_out_of_range_values(self):
        for name,enabled,value in [('height',None,14),('height',None,True),
                ('rotation',None,-4),('brightness_mode',None,2),('status',False,None),
                ('display',True,1),('navigation',1,None),('reset',None,0)]:
            with self.assertRaises(ValueError):request(name,enabled,value)
        self.assertEqual(request('height',value=-13),'hud_settings height -13')
        self.assertEqual(request('brightness_mode',value=0),'hud_settings brightness_mode auto')

    def test_old_mislabeled_reply_is_rejected_instead_of_counted_as_success(self):
        old='HUD_SETTINGS_INSTALLED_VALUE true\nHUD_SETTINGS_CONTROL_VALUE 0\nHUD_SETTINGS_DISPLAY 2\nHUD_SETTINGS_NAVIGATION 2\n'
        with self.assertRaises(ValueError):parse(old,'display',True)


if __name__=='__main__':unittest.main()
