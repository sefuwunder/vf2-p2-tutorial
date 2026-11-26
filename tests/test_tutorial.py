"""Unit tests for vf2-p2-tutorial.py (stdlib only — no pad, no game)."""
import importlib.util
import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
spec = importlib.util.spec_from_file_location(
    "tut", os.path.join(ROOT, "vf2-p2-tutorial.py"))
tut = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tut)

TXT = os.path.join(ROOT, "tutorial.txt")


class TestParse(unittest.TestCase):
    def setUp(self):
        self.setup, self.lessons = tut.parse_script(TXT)

    def test_six_lessons(self):
        self.assertEqual(len(self.lessons), 6)
        self.assertEqual([l["n"] for l in self.lessons], [1, 2, 3, 4, 5, 6])

    def test_lesson_names(self):
        names = [l["name"] for l in self.lessons]
        self.assertEqual(names, [
            "The standing dummy", "Block practice", "Walk-in",
            "The metronome", "Low attack", "The thrower"])

    def test_press_defaults_to_6_frames(self):
        # a press with no count holds 6 frames (input_script.h default)
        snippet = os.path.join(HERE, "default.txt")
        with open(snippet, "w") as f:
            f.write("press p2punch\nwait 10\n")
        try:
            setup, _ = tut.parse_script(snippet)
        finally:
            os.unlink(snippet)
        presses = [f for f, k, a in setup if k == "press" and a == "p2punch"]
        releases = [f for f, k, a in setup if k == "release" and a == "p2punch"]
        self.assertEqual(releases[0] - presses[0], 6)

    def test_lesson2_guard_held_whole_lesson(self):
        ev = tut.lesson_events(self.lessons[1])
        hold = [f for f, k, a in ev if k == "press" and a == "p2guard"]
        rel = [f for f, k, a in ev if k == "release" and a == "p2guard"]
        self.assertEqual(len(hold), 1)
        self.assertEqual(len(rel), 1)
        self.assertGreaterEqual(rel[0] - hold[0], 1000)  # ~20s of guard

    def test_lesson4_metronome_spacing(self):
        ev = tut.lesson_events(self.lessons[3])
        presses = [f for f, k, a in ev if k == "press" and a == "p2punch"]
        gaps = [b - a for a, b in zip(presses, presses[1:])]
        self.assertEqual(gaps, [115, 115, 115, 115])  # one punch every 2s at 57.52 Hz

    def test_lesson5_crouch_held_during_kicks(self):
        ev = tut.lesson_events(self.lessons[4])
        down_on = [f for f, k, a in ev if k == "press" and a == "p2down"]
        down_off = [f for f, k, a in ev if k == "release" and a == "p2down"]
        kicks = [f for f, k, a in ev if k == "press" and a == "p2kick"]
        self.assertEqual(len(kicks), 4)
        self.assertTrue(all(down_on[0] <= k < down_off[0] for k in kicks))

    def test_lesson6_throw_is_guard_plus_punch(self):
        ev = tut.lesson_events(self.lessons[5])
        throws = [(f, a) for f, k, a in ev if k == "press"
                  and a in ("p2guard", "p2punch")]
        # two throws, each guard+punch pressed on the same frame
        frames = sorted({f for f, _ in throws})
        self.assertEqual(len(frames), 2)
        for f in frames:
            self.assertEqual(sorted(a for ff, a in throws if ff == f),
                             ["p2guard", "p2punch"])

    def test_lessons_rebased_to_zero(self):
        for les in self.lessons:
            ev = tut.lesson_events(les)
            self.assertGreaterEqual(min(f for f, _, _ in ev), 0)

    def test_every_lesson_ends_released(self):
        # no lesson leaves a button held at its end
        for les in self.lessons:
            held = set()
            for _, kind, arg in tut.lesson_events(les):
                if kind == "press":
                    held.add(arg)
                elif kind == "release":
                    held.discard(arg)
            self.assertEqual(held, set(), f"lesson {les['n']} leaves {held} held")

    def test_unknown_button_raises(self):
        bad = os.path.join(HERE, "bad.txt")
        with open(bad, "w") as f:
            f.write("press p2hadouken 4\n")
        with self.assertRaises(tut.ScriptError):
            tut.parse_script(bad)
        os.unlink(bad)

    def test_setup_uses_only_known_buttons(self):
        for _, kind, arg in self.setup:
            if kind in ("press", "release"):
                self.assertIn(arg, tut.ALL_BUTTONS)


class TestMapping(unittest.TestCase):
    def test_p2_buttons_map_to_distinct_pad_buttons(self):
        codes = [tut.PAD_BUTTONS[b] for b in
                 ("p2up", "p2down", "p2left", "p2right",
                  "p2guard", "p2punch", "p2kick", "start2")]
        self.assertEqual(len(codes), len(set(codes)))

    def test_saturn_layout(self):
        # controls.h: guard WEST(X), punch SOUTH(A), kick EAST(B)
        self.assertEqual(tut.PAD_BUTTONS["p2guard"], tut.BTN_WEST)
        self.assertEqual(tut.PAD_BUTTONS["p2punch"], tut.BTN_SOUTH)
        self.assertEqual(tut.PAD_BUTTONS["p2kick"], tut.BTN_EAST)


class TestUinputEncoding(unittest.TestCase):
    def test_input_event_layout(self):
        # struct input_event is 24 bytes on 64-bit: timeval(16) + type/code(4) + value(4)
        packed = struct.pack("<qqHHi", 0, 0, tut.EV_KEY, tut.BTN_SOUTH, 1)
        self.assertEqual(len(packed), 24)
        _, _, etype, code, value = struct.unpack("<qqHHi", packed)
        self.assertEqual((etype, code, value), (tut.EV_KEY, tut.BTN_SOUTH, 1))

    def test_uinput_user_dev_layout(self):
        fmt = "<80sHHHHI64i64i64i64i"
        self.assertEqual(struct.calcsize(fmt), 1116)

    def test_dry_run_lesson4_sends_ten_events(self):
        _, lessons = tut.parse_script(TXT)
        pad = tut.NullPad()
        tut.run_actions(tut.lesson_events(lessons[3]), pad, realtime=False, quiet=True)
        # 5 punches x (press + release)
        self.assertEqual(len(pad.log), 10)
        self.assertEqual(pad.held, set())


if __name__ == "__main__":
    unittest.main()
