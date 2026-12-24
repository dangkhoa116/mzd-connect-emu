#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""hud-dbus-tap parsing tests.

Two layers of verification:
  1. A dbus-monitor rendering of the two HUD method calls (the format the tap
     parses) merges into the guidance JSONL hud-render.py consumes.
  2. When the original firmware tree is available (CMU_FIRMWARE_ROOT or the
     sibling ../../.. layout), the member names, interfaces, path and
     signatures the tap expects are checked against the introspection XML
     embedded in the real jci/vbs/modules/libjcimod_navigation.so — the exact
     binary the guest runs. Skipped elsewhere (firmware never ships in-repo).
"""
import importlib.util
import json
import os
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location(
    "hud_dbus_tap", HERE.parent / "scripts" / "hud-dbus-tap.py")
tap = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(tap)

MSG1_CALL = """method call time=1697900000.100000 sender=:1.9 -> destination=:1.2 serial=41 path=/com/jci/vbs/navi; interface=com.jci.vbs.navi; member=SetHUDDisplayMsgReq
   struct {
      uint32 1
      uint16 1500
      byte   1
      uint16 60
      byte   1
      byte   2
   }
"""
MSG2_CALL = """method call time=1697900000.200000 sender=:1.9 -> destination=:1.2 serial=42 path=/com/jci/vbs/navi; interface=com.jci.vbs.navi.tmc; member=SetHUD_Display_Msg2
   struct {
      string "Nguyễn Văn Linh"
      byte   2
   }
"""
NOISE_CALL = """method call time=1697900000.150000 sender=:1.9 -> destination=:1.3 serial=7 path=/com/jci/vbs/diag; interface=com.jci.vbs.diag; member=GetVINData
   string ""
"""
# same member name on a foreign interface must not be mistaken for the HUD call
FOREIGN_IFACE_CALL = """method call time=1697900000.160000 sender=:1.4 -> destination=:1.9 serial=9 path=/x; interface=com.other.debug; member=SetHUDDisplayMsgReq
   uint32 99
   uint16 99
   byte   9
   uint16 9
   byte   9
   byte   9
"""


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def run(lines, clock=None):
    events = tap.parse_blocks(iter(lines))
    return [dict(e) for e in tap.merge_pairs(events, clock=clock or FakeClock())]


class TapParsingTests(unittest.TestCase):
    def test_pair_merges_into_one_guidance_event(self):
        out = run(MSG1_CALL.splitlines(True) + NOISE_CALL.splitlines(True) +
                  MSG2_CALL.splitlines(True))
        self.assertEqual(len(out), 1)
        event = out[0]
        self.assertEqual(event["type"], "guidance")
        self.assertEqual(event["icon"], 1)
        self.assertEqual(event["distance"], 150)
        self.assertEqual(event["unit"], 1)
        self.assertEqual(event["speed_limit"], 60)
        self.assertEqual(event["road"], "Nguyễn Văn Linh")
        self.assertFalse(event['clear'])
        self.assertEqual(event['wire']['distance_raw'],1500)
        self.assertEqual(event['wire']['speed_unit'],1)
        self.assertEqual(event['sync'],2)
        self.assertFalse(event['forwarded_verified'])

    def test_foreign_interface_member_is_ignored(self):
        out = run(MSG1_CALL.splitlines(True) + FOREIGN_IFACE_CALL.splitlines(True) +
                  MSG2_CALL.splitlines(True))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["icon"], 1)  # from the real call, not the 99

    def test_lone_msg2_does_not_invent_clear_or_guidance(self):
        out = run(MSG2_CALL.splitlines(True))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]['reason'],'orphan_text')
        self.assertNotIn('clear',out[0])

    def test_stale_msg1_is_dropped_when_msg2_arrives_late(self):
        clock = FakeClock()

        def advance():
            clock.t += tap.MERGE_WINDOW_S + 0.1
        out = []
        events = tap.parse_blocks(iter(MSG1_CALL.splitlines(True) +
                                       MSG2_CALL.splitlines(True)))

        def slow_clock():
            advance()
            return clock.t
        out = [dict(e) for e in tap.merge_pairs(events, clock=slow_clock)]
        self.assertEqual([e['reason'] for e in out],['expired_pair','orphan_text'])

    def test_malformed_msg1_exits_loudly(self):
        broken = MSG1_CALL.replace("      uint16 1500\n", "")
        with self.assertRaises(ValueError):
            run(broken.splitlines(True))

    def test_final_pair_emits_before_stream_waits_for_next_message(self):
        def live_lines():
            yield from (MSG1_CALL+MSG2_CALL).splitlines(True)
            raise AssertionError('Parser waited beyond complete pair')
        event=next(tap.merge_pairs(tap.parse_blocks(live_lines()),clock=FakeClock()))
        self.assertEqual(event['road'],'Nguyễn Văn Linh')

    def test_sync_source_and_path_cannot_cross_pair(self):
        for second in (MSG2_CALL.replace('byte   2','byte   3'),
                       MSG2_CALL.replace('sender=:1.9','sender=:1.8'),
                       MSG2_CALL.replace('/com/jci/vbs/navi;','/different;')):
            result=run((MSG1_CALL+second).splitlines(True))
            self.assertFalse(any(e['type']=='guidance' for e in result))

    def test_text_refresh_preserves_existing_icon_and_wire_units(self):
        second=MSG2_CALL.replace('Nguyễn Văn Linh','Updated Road')
        result=run((MSG1_CALL+MSG2_CALL+second).splitlines(True))
        self.assertEqual(result[-1]['road'],'Updated Road')
        self.assertEqual(result[-1]['icon'],1)
        self.assertEqual(result[-1]['wire']['speed_unit'],1)

    def test_escaped_unicode_string_and_exact_field_types(self):
        road='Đường "A" \\ B'
        msg=MSG2_CALL.replace('"Nguyễn Văn Linh"',json.dumps(road,ensure_ascii=False))
        self.assertEqual(run((MSG1_CALL+msg).splitlines(True))[0]['road'],road)
        with self.assertRaises(ValueError):run((MSG1_CALL.replace('uint16 1500','uint32 1500')+MSG2_CALL).splitlines(True))

    def test_output_records_are_valid_jsonl_for_the_renderer(self):
        out = run(MSG1_CALL.splitlines(True) + MSG2_CALL.splitlines(True))
        line = json.dumps(out[0], ensure_ascii=False)
        self.assertEqual(json.loads(line)["road"], "Nguyễn Văn Linh")


class OriginalServiceContractTests(unittest.TestCase):
    """Check the tap's expectations against the shipping vbs module binary."""

    MODULE = "jci/vbs/modules/libjcimod_navigation.so"

    @classmethod
    def setUpClass(cls):
        root = os.environ.get("CMU_FIRMWARE_ROOT")
        candidates = ([Path(root)] if root else []) + [
            HERE.parents[2] / "firmware" / "rootfs"]
        cls.module = next((c / cls.MODULE for c in candidates
                           if (c / cls.MODULE).is_file()), None)
        if cls.module is None:
            raise unittest.SkipTest(
                "original firmware tree not available; set CMU_FIRMWARE_ROOT")

    def test_member_names_and_signatures_match_the_binary(self):
        data = self.module.read_bytes()
        for needle in (b'<method name="SetHUDDisplayMsgReq">',
                       b'<method name="SetHUD_Display_Msg2">'):
            start = data.find(needle)
            self.assertGreaterEqual(start, 0, needle)
            block = data[start:start + 400].decode("ascii", "replace")
            self.assertIn('type="(uqyqyy)"' if b"HUDDisplay" in needle
                          else 'type="(sy)"', block)
        self.assertIn(b"com.jci.vbs.navi", data)
        self.assertIn(b"com.jci.vbs.navi.tmc", data)
        self.assertIn(b"/com/jci/vbs/navi", data)
        # The tap must watch the D-Bus member names (no VBS_NAVI_ prefix).
        self.assertIn(tap.MSG1_MEMBER.encode(), data)
        self.assertIn(tap.MSG2_MEMBER.encode(), data)


if __name__ == "__main__":
    unittest.main()
