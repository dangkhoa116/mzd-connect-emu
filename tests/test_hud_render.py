# SPDX-License-Identifier: MIT
"""hud-render event handling and frame output checks (host only)."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
try:
    from PIL import Image  # noqa: F401
except ImportError:
    raise unittest.SkipTest("Pillow required for hud-render tests")

RENDER = ROOT / "scripts" / "hud-render.py"


class HudRenderTests(unittest.TestCase):
    def test_mono_blank_has_no_placeholder_and_live_content_has_no_false_color(self):
        spec=importlib.util.spec_from_file_location('mono_render',RENDER)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        fonts={key:module.load_font(None,size) for key,size in [('big',54),('small',28),('limit',30)]}
        blank=module.render({'clear':True},720,180,fonts,theme='mono')
        self.assertIsNone(blank.getbbox())
        sign=module.render({'icon':0,'speed_limit':60,'road':'SIGN'},720,180,fonts,theme='mono')
        self.assertIsNotNone(sign.getbbox())
        self.assertTrue(all(r==g==b for r,g,b in sign.getdata()))
        color=module.render({'icon':0,'speed_limit':60,'road':'SIGN'},720,180,fonts,theme='color')
        self.assertGreater(sum(r>180 and g<100 for r,g,b in color.getdata()),100)
        self.assertIsNone(module.render({'clear':True},720,180,fonts,theme='color').getbbox())

    def test_bends_start_at_stem_and_forks_and_merges_point_to_the_named_side(self):
        from PIL import ImageDraw
        spec=importlib.util.spec_from_file_location('glyph_render',RENDER)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        class Pen:
            def __init__(self):self.lines=[]
            def line(self,points,**kw):self.lines.append(points)
        for angle in (-180,-90,-45,45,90,180):
            pen=Pen();end,heading=module._bend(pen,(100,100),angle,20,8,'white')
            self.assertAlmostEqual(pen.lines[0][0][0],100)
            self.assertAlmostEqual(pen.lines[0][0][1],100)
            self.assertEqual(end[0]<100,angle>0)
        glyphs={}
        for code in (14,15,16,17):
            img=Image.new('RGB',(200,200),'black')
            module.arrow_path(ImageDraw.Draw(img),(20,20,180,180),code,'white',8)
            left=sum(r>0 for r,g,b in img.crop((20,20,85,180)).getdata())
            right=sum(r>0 for r,g,b in img.crop((115,20,180,180)).getdata())
            self.assertEqual(left>right,code in (15,16))
            glyphs[code]=img.tobytes()
        self.assertNotEqual(glyphs[15],glyphs[16])
        for code in module.ICON_NAMES:
            img=Image.new('RGB',(200,200),'black')
            module.arrow_path(ImageDraw.Draw(img),(20,20,180,180),code,'white',8)
            bounds=img.getbbox()
            self.assertIsNotNone(bounds,code)
            self.assertGreaterEqual(bounds[0],18,code);self.assertGreaterEqual(bounds[1],18,code)
            self.assertLessEqual(bounds[2],182,code);self.assertLessEqual(bounds[3],182,code)

    def test_sign_only_draws_roundel_and_text_without_arrow(self):
        spec=importlib.util.spec_from_file_location('sign_render',RENDER)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        fonts={key:module.load_font(None,size) for key,size in [('big',54),('small',28),('limit',30)]}
        sign=module.render({'icon':0,'distance':0,'unit':1,'speed_limit':60,
                            'road':'EMU SIGN ONLY','clear':False},720,180,fonts)
        pixels=list(sign.getdata())
        self.assertGreater(sum(r>180 and g<100 and b<100 for r,g,b in pixels),100)
        self.assertEqual(sum(r<150 and g>170 and b>180 for r,g,b in pixels),0)
        self.assertGreater(sum(r>150 and g>150 and b>150 for r,g,b in sign.crop((0,0,540,180)).getdata()),100)
        clear=module.render({'icon':0,'speed_limit':0,'road':' ','clear':True},720,180,fonts)
        self.assertNotEqual(sign.tobytes(),clear.tobytes())

    def test_sign_only_export_has_sign_filename(self):
        names=self.render([{'type':'guidance','icon':0,'speed_limit':60,'road':'SIGN','clear':False}])
        self.assertEqual(names,['0000_sign.png'])

    def render(self, events, extra=()):
        with tempfile.TemporaryDirectory(prefix="hud-render-") as tmp:
            src = Path(tmp) / "events.jsonl"
            out = Path(tmp) / "out"
            src.write_text("\n".join(json.dumps(e, ensure_ascii=False)
                                     for e in events) + "\n", encoding="utf-8")
            subprocess.run([sys.executable, str(RENDER), str(src),
                            "--out", str(out), *extra], check=True)
            return sorted(p.name for p in out.iterdir())

    def test_guidance_and_clear_frames(self):
        names = self.render([
            {"type": "guidance", "icon": 3, "distance": 150, "unit": 1,
             "road": "Quốc Lộ 13", "speed_limit": 60, "sync": 1},
            {"type": "guidance", "icon": 0, "clear": True, "sync": 2},
        ])
        self.assertEqual(len(names), 2)
        self.assertIn("0000_right.png", names)
        self.assertTrue(names[1].endswith("clear.png"))

    def test_non_guidance_lines_are_ignored(self):
        names = self.render([
            {"type": "camera", "speed_limit_raw": 60},
            {"type": "guidance", "icon": 2, "distance": 5, "unit": 3, "road": "X"},
        ])
        self.assertEqual(len(names), 1)
        self.assertIn("0000_left.png", names)

    def test_bad_json_fails_loudly(self):
        with tempfile.TemporaryDirectory(prefix="hud-render-") as tmp:
            src = Path(tmp) / "bad.jsonl"
            src.write_text("{not json}\n", encoding="utf-8")
            proc = subprocess.run([sys.executable, str(RENDER), str(src),
                                   "--out", str(Path(tmp) / "out")],
                                  capture_output=True, text=True)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("bad JSON", proc.stderr)


class RenderExportTests(unittest.TestCase):
    def test_export_stops_at_frame_limit_with_and_without_sheet(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp=Path(tmp);events=tmp/'events.jsonl'
            events.write_text(''.join(json.dumps({'icon':3,'distance':100,'road':'EMU'})+'\n' for _ in range(3)))
            for sheet in (False,True):
                output=tmp/str(sheet)
                command=[sys.executable,str(ROOT/'scripts/hud-render.py'),str(events),
                         '--out',str(output),'--max-frames','2']
                if sheet:command.append('--sheet')
                run=subprocess.run(command,check=True,capture_output=True,text=True,timeout=20)
                self.assertIn('frame_limit_reached=2',run.stdout)
                self.assertIn('2 frame(s)',run.stdout)
                self.assertEqual(len(list(output.glob('[0-9]*.png'))),2)
                self.assertEqual((output/'sheet.png').exists(),sheet)


if __name__ == "__main__":
    unittest.main()
