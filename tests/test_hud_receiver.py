"""Synthetic wire fixtures; live OEM output is validated separately."""
import struct
import unittest
from native_mcp.hud import HudReceiver


class ReceiverTests(unittest.TestCase):
    def setUp(self):self.receiver=HudReceiver('fixture-boot');self.seq=0
    def feed(self,p,ms=100):
        self.seq+=1;self.receiver.feed({'sequence':self.seq,'ms':ms,'id':0x145,'payload':list(p)})
    def display(self,icon=3,distance=1500,unit=1,sync=1,limit=60,ms=100):
        self.feed(b'\xde\x5e'+bytes([icon])+struct.pack('<H',distance)+bytes([unit])+struct.pack('<H',limit)+bytes([1 if limit else 0,sync]),ms=ms)
    def chunks(self,road='EMU HUD TEST',sync=1):
        data=road.encode('utf-16-le');length=len(data)//2
        return [b'\xde\x5f'+bytes([(length<<3)|i,sync])+data[(i-1)*10:i*10].ljust(10,b'\0') for i in range(1,(length+4)//5+1)]
    def test_pair_reassembles_text_and_preserves_every_raw_field(self):
        self.display()
        for p in self.chunks('Đường "A"'):self.feed(p)
        state=self.receiver.status();g=state['guidance']
        self.assertEqual(g['distance'],150);self.assertEqual(g['wire']['distance_raw'],1500)
        self.assertEqual(g['road'],'Đường "A"');self.assertEqual(g['speed_unit'],1)
        self.assertEqual(state['counters']['committed'],1);self.assertFalse(state['physical_hud_verified'])
    def test_mismatch_and_partial_text_do_not_replace_current_guidance(self):
        self.display()
        for p in self.chunks():self.feed(p)
        old=self.receiver.status()['guidance']
        self.display(icon=2,sync=2)
        for p in self.chunks(sync=3):self.feed(p)
        self.assertEqual(self.receiver.status()['guidance'],old)
        self.assertEqual(self.receiver.counters['mismatch'],1)
    def test_clear_pair_and_sync_wrap(self):
        for sync in (7,1,2):
            self.display(sync=sync)
            for p in self.chunks(sync=sync):self.feed(p)
        self.display(icon=0,distance=0,unit=0,sync=3,limit=0)
        for p in self.chunks(' ',sync=3):self.feed(p)
        self.assertTrue(self.receiver.current['clear']);self.assertEqual(self.receiver.current['wire']['sync'],3)
    def test_sign_only_pair_retains_limit_text_units_and_sync(self):
        self.display(icon=0,distance=0,unit=1,sync=5,limit=60)
        for p in self.chunks('EMU SIGN ONLY',sync=5):self.feed(p)
        g=self.receiver.current
        self.assertFalse(g['clear']);self.assertEqual(g['icon'],0)
        self.assertEqual(g['road'],'EMU SIGN ONLY');self.assertEqual(g['speed_limit'],60)
        self.assertEqual((g['unit'],g['speed_unit'],g['sync']),(1,1,5))
    def test_icon_zero_is_clear_only_after_all_visible_content_is_cleared(self):
        self.display(icon=0,distance=0,unit=1,sync=1,limit=0)
        for p in self.chunks('SLOW',sync=1):self.feed(p)
        self.assertFalse(self.receiver.current['clear'])
        self.display(icon=0,distance=0,unit=1,sync=2,limit=0)
        for p in self.chunks(' ',sync=2):self.feed(p)
        self.assertTrue(self.receiver.current['clear'])
    def test_expiry_bad_order_and_capacity_are_observable(self):
        self.display()
        for p in self.chunks():self.feed(p,ms=3001)
        self.assertIsNone(self.receiver.current);self.assertEqual(self.receiver.counters['expired'],1)
        self.feed(self.chunks()[1],ms=3002)
        self.assertGreater(self.receiver.counters['mismatch'],0)
        for _ in range(150):self.feed(b'bad',ms=3003)
        self.assertEqual(len(self.receiver.events),128)
        self.assertTrue(self.receiver.read_events()['history_lost'])
    def test_repeated_poll_does_not_duplicate_and_gap_discards_pending(self):
        self.display();before=self.receiver.cursor
        self.receiver.feed({'sequence':before,'ms':100,'id':0x145,'payload':[]})
        self.assertEqual(self.receiver.cursor,before)
        self.seq+=1
        for p in self.chunks():self.feed(p)
        self.assertIsNone(self.receiver.current);self.assertEqual(self.receiver.counters['wire_gap'],1)
    def test_no_cross_boot_state_or_mutable_snapshot_alias(self):
        self.display()
        for p in self.chunks():self.feed(p)
        status=self.receiver.status();status['guidance']['wire']['icon']=99
        self.assertEqual(self.receiver.current['wire']['icon'],3)
        fresh=HudReceiver('next-boot');self.assertIsNone(fresh.current);self.assertEqual(fresh.cursor,0)

    def test_invalid_snapshot_is_atomic_and_does_not_poison_future_sequence(self):
        good={'sequence':1,'ms':100,'id':0x145,'payload':[222,94,3,220,5,1,60,0,1,1]}
        bad={**good,'sequence':2,'payload':[True]}
        before=self.receiver.status()
        with self.assertRaises(ValueError):
            self.receiver.ingest({'schema':1,'source':'original-vim-vip','events':[good,bad]})
        self.assertEqual(self.receiver.status(),before)
        self.receiver.feed(good)
        before=self.receiver.status()
        for row in ({**good,'sequence':999,'id':7},{**good,'sequence':999,'payload':[0]*15}):
            with self.assertRaises(ValueError):self.receiver.feed(row)
            self.assertEqual(self.receiver.status(),before)

    def test_guest_clock_expires_partial_pair_without_new_packet(self):
        self.display();self.receiver.advance(2101)
        self.assertFalse(self.receiver.status()['pair_pending'])
        self.assertEqual(self.receiver.counters['expired'],1)

    def test_display_only_refresh_keeps_matching_text_and_text_only_keeps_arrow(self):
        self.display(sync=1)
        for p in self.chunks('FIRST',sync=1):self.feed(p)
        self.display(sync=1,distance=2500,limit=80,ms=200)
        self.assertEqual(self.receiver.current['road'],'FIRST')
        self.assertEqual(self.receiver.current['distance'],250)
        self.assertEqual(self.receiver.current['speed_limit'],80)
        self.assertFalse(self.receiver.status()['pair_pending'])
        for p in self.chunks('SECOND',sync=1):self.feed(p,ms=300)
        self.assertEqual(self.receiver.current['road'],'SECOND')
        self.assertEqual(self.receiver.current['icon'],3)

    def test_changed_arrow_or_sync_does_not_reuse_an_old_road(self):
        self.display()
        for p in self.chunks('FIRST'):self.feed(p)
        before=self.receiver.status()['guidance']
        self.display(icon=2,sync=1,ms=200)
        self.assertEqual(self.receiver.current,before)
        self.assertTrue(self.receiver.status()['pair_pending'])
        self.receiver.advance(2201)
        self.assertEqual(self.receiver.current,before)
        self.display(icon=2,sync=8,ms=2300)
        self.assertEqual(self.receiver.counters['invalid'],1)
        self.assertFalse(self.receiver.status()['pair_pending'])
        self.receiver.advance(5000)
        self.assertEqual(self.receiver.counters['expired'],1)

    def test_disconnect_drops_latch_and_requires_a_new_complete_pair(self):
        self.display()
        for p in self.chunks():self.feed(p)
        self.receiver.advance(600)
        self.assertEqual(self.receiver.status()['guidance_age_ms'],500)
        self.receiver.disconnect()
        self.assertIsNone(self.receiver.status()['guidance'])
        self.assertEqual(self.receiver.counters['disconnects'],1)
        for p in self.chunks():self.feed(p,ms=700)
        self.assertIsNone(self.receiver.status()['guidance'])
        self.display(sync=2,ms=800)
        for p in self.chunks(sync=2):self.feed(p,ms=800)
        self.assertIsNotNone(self.receiver.current)
