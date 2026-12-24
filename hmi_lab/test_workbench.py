"""Workbench state and HTTP contract tests; no proprietary HMI required."""
import functools
import http.server
import json
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from devtools import Workbench
import fake_mmui as server


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.here = Path(self.tmp.name) / 'sim'
        self.addon = self.here / 'addons' / 'sample'
        self.addon.mkdir(parents=True)
        (self.addon / 'addon.json').write_text('{"name":"Sample","enabled":false}')
        (self.addon / 'main.js').write_text('var sample=1;')
        self.w = Workbench(str(self.here))

    def test_toggle_is_session_only(self):
        manifest = (self.addon / 'addon.json').read_bytes()
        self.assertFalse(self.w.catalog()[0]['enabled'])
        before = self.w.revision()
        self.w.toggle({'id': 'sample', 'enabled': True})
        self.assertTrue(self.w.catalog()[0]['enabled'])
        self.assertNotEqual(before, self.w.revision())
        self.assertEqual(manifest, (self.addon / 'addon.json').read_bytes())
        self.assertFalse(Workbench(str(self.here)).catalog()[0]['enabled'])
        for body in ({'id': '../sample', 'enabled': True}, {'id': 'sample', 'enabled': 'false'}):
            with self.assertRaises(ValueError):
                self.w.toggle(body)

    def test_content_edits_and_deletions_change_revision(self):
        old = self.w.revision()
        self.assertEqual(old, self.w.revision())
        (self.addon / 'main.js').write_text('var sample=2;')
        changed = self.w.revision()
        self.assertNotEqual(old, changed)
        (self.addon / 'main.js').unlink()
        self.assertNotEqual(changed, self.w.revision())

    def test_invalid_manifest_does_not_break_catalog(self):
        (self.addon / 'addon.json').write_text('[]')
        self.assertIn('error', self.w.catalog()[0])

    def test_vehicle_validation_is_atomic(self):
        old = self.w.snapshot()
        for patch in ({'speed': 80, 'latitude': 100}, {'rpm': float('nan')},
                      {'fuel': float('inf')}, {'speed': True}, {'unknown': 1}):
            with self.assertRaises(ValueError):
                self.w.update_vehicle(patch)
            self.assertEqual(old, self.w.snapshot())
        self.assertEqual(80, self.w.update_vehicle({'speed': 80})['speed'])
        self.assertEqual(old['latitude'], self.w.snapshot()['latitude'])


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http = http.server.ThreadingHTTPServer(('127.0.0.1', 0),
            functools.partial(server.Handler, directory=server.ROOT))
        cls.thread = threading.Thread(target=cls.http.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = 'http://127.0.0.1:%d' % cls.http.server_port

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown()
        cls.http.server_close()
        cls.thread.join()

    def test_assets_and_state_without_rootfs(self):
        for path in ('/simulator/', '/simulator/app.js', '/simulator/style.css', '/api/dev/state'):
            with urllib.request.urlopen(self.base + path) as r:
                self.assertEqual(r.status, 200)
                self.assertTrue(r.read())
        state = json.load(urllib.request.urlopen(self.base + '/api/dev/state'))
        self.assertIn('revision', state)
        self.assertIn('hmi', state)
        self.assertEqual(state['mode'], 'chromium-hmi-lab')
        self.assertFalse(state['native_arm_opera'])

    def test_event_cursors_preserve_incoming_only_addon_contract(self):
        original = server.MMUI.events
        server.MMUI.events = [
            {"src": "mmui", "msg": {"eventId": "SelectCommunication"}},
            {"src": "to-mmui", "msg": {"msgType": "ctxtChg"}},
            {"src": "dbapi", "msg": {"msgType": "method"}}]
        self.addCleanup(setattr, server.MMUI, "events", original)
        incoming = json.load(urllib.request.urlopen(self.base + '/api/events?since=1'))
        self.assertEqual(incoming['next'], 2)
        self.assertEqual([e['src'] for e in incoming['events']], ['dbapi'])
        both = json.load(urllib.request.urlopen(self.base + '/api/events?direction=all&since=1'))
        self.assertEqual(both['next'], 3)
        self.assertEqual([e['src'] for e in both['events']], ['to-mmui', 'dbapi'])

    def test_json_and_range_errors_are_client_errors(self):
        for payload in (b'[]', b'{oops', b'{"speed":301}'):
            req = urllib.request.Request(self.base + '/api/vehicle', payload,
                                         {'Content-Type': 'application/json'})
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(req)
            self.assertEqual(cm.exception.code, 400)

    def test_vehicle_post_is_visible_to_polling_addons(self):
        old = server.WORKBENCH.snapshot()
        self.addCleanup(server.WORKBENCH.update_vehicle, old)
        req = urllib.request.Request(self.base + '/api/vehicle', b'{"speed":65}',
                                     {'Content-Type': 'application/json'})
        self.assertEqual(json.load(urllib.request.urlopen(req))['speed'], 65)
        self.assertEqual(json.load(urllib.request.urlopen(self.base + '/api/vehicle'))['speed'], 65)


if __name__ == '__main__':
    unittest.main()
