"""The live detector's decisions: when to watch, when to go quiet, which recordings to clean up, one at a time.
Run from tournament/detector:  .venv\\Scripts\\python.exe -m unittest discover -s tests"""
import json
import tempfile
import unittest
from pathlib import Path

from rbdetect import detect
from rbdetect.detect import Pace, prune_recordings, to_prune, watching_wanted


class WhenToWatch(unittest.TestCase):
    def test_only_while_recording_or_streaming_the_tournament_scene(self):
        scene = 'Live Tournaments'
        self.assertTrue(watching_wanted(True, False, scene, scene)[0])
        self.assertTrue(watching_wanted(False, True, scene, scene)[0])
        idle, why = watching_wanted(False, False, scene, scene)
        self.assertFalse(idle)
        self.assertIn('not recording or streaming', why)
        other, why = watching_wanted(True, True, 'Break', scene)
        self.assertFalse(other)
        self.assertIn('"Break"', why)
        self.assertTrue(watching_wanted(False, False, 'Break', scene, always=True)[0])


class Quiet(unittest.TestCase):
    def test_quiet_after_a_still_minute_and_awake_on_any_motion(self):
        p = Pace(after_s=60)
        self.assertIsNone(p.update(0, False, False))
        self.assertIsNone(p.update(59, False, False))
        self.assertEqual(p.update(60, False, False), 'quiet')
        self.assertIsNone(p.update(80, False, False))
        self.assertEqual(p.update(82, True, False), 'watching')
        self.assertIsNone(p.update(130, False, False))

    def test_never_quiet_while_a_card_waits_to_be_named_again(self):
        p = Pace(after_s=60)
        p.update(0, True, False)
        self.assertIsNone(p.update(70, False, True))
        self.assertEqual(p.update(130, False, False), 'quiet')


class Cleanup(unittest.TestCase):
    def test_oldest_unkept_go_first_until_under_the_limit(self):
        recs = [('a', 10, False), ('b', 10, True), ('c', 10, False), ('d', 10, False)]
        self.assertEqual(to_prune(recs, 40), [])
        self.assertEqual(to_prune(recs, 25), ['a', 'c'])  # b is flagged
        self.assertEqual(to_prune(recs, 5), ['a', 'c', 'd'])  # even then, never b

    def test_only_the_detectors_own_recordings_are_deleted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def make(name, frm, size, keep=False):
                d = root / name
                (d / 'frames').mkdir(parents=True)
                (d / 'session.json').write_text(json.dumps({'from': frm} if frm else {}))
                (d / 'frames' / 'x.jpg').write_bytes(b'0' * size)
                if keep:
                    (d / 'KEEP').write_text('flagged')
                return d

            oldest = make('2026-01-01_100000_live', 'detector', 1000)
            flagged = make('2026-01-02_100000_live', 'detector', 1000, keep=True)
            capture = make('2026-01-03_100000', None, 5000)  # capture.bat's: never touched
            middle = make('2026-01-04_100000_live', 'detector', 1000)
            current = make('2026-01-05_100000_live', 'detector', 1000)
            deleted = prune_recordings(root, 2500, current=current, log=lambda *_: None)
            self.assertEqual([Path(p).name for p in deleted], [oldest.name, middle.name])
            self.assertTrue(flagged.exists() and capture.exists() and current.exists())


class OneAtATime(unittest.TestCase):
    def test_a_second_detector_cannot_take_the_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = detect.LOCK_FILE
            detect.LOCK_FILE = Path(tmp) / '.detector.lock'
            try:
                first = detect.single_instance()
                self.assertIsNotNone(first)
                self.assertIsNone(detect.single_instance())
                first.close()
                again = detect.single_instance()
                self.assertIsNotNone(again)
                again.close()
            finally:
                detect.LOCK_FILE = old


if __name__ == '__main__':
    unittest.main()
