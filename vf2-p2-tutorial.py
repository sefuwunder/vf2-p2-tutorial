#!/usr/bin/env python3
"""vf2-p2-tutorial — drive player 2 in Virtua Fighter 2 Recomp as a tutorial dummy.

The lessons live in tutorial.txt, in the project's own input-script format
(src/host/input_script.h: wait / press / hold / release / shot / at, at
57.52 frames a second). This runner plays that file live, beside the real game,
through a virtual gamepad — so you play P1 and the script plays P2.

    python3 vf2-p2-tutorial.py --list            list the lessons
    python3 vf2-p2-tutorial.py --lesson 2        loop lesson 2 until you quit
    python3 vf2-p2-tutorial.py --all             play every lesson once, in order
    python3 vf2-p2-tutorial.py --dry-run --all  print the whole timeline, touch nothing

Linux only, and it needs no packages: the virtual pad is built on the
standard library (raw /dev/uinput ioctls). You do need write access to
/dev/uinput — usually membership of the `input` group, or run with sudo:

    sudo usermod -aG input $USER   # log out and back in, or:
    sudo python3 vf2-p2-tutorial.py --lesson 2

Pad assignment matters. The game gives the first free pad to P1, so with
only the virtual pad present P1 would grab it. Before you start:
  - Controls > Player 1 > Pad: None (play P1 on the keyboard), and let
    Player 2 take the virtual pad automatically, or
  - Controls > Player 2 > Pad: pick "VF2 Tutorial Pad" by name.
Start a versus match yourself (P1 and P2 both in), then run a lesson —
the runner skips the script's setup section, which is for vf2run only.

Headless instead? The same tutorial.txt runs under the project's own
runner, no live game needed (screenshots at each lesson):
    vf2run <vf2.zip> <frames> --script tutorial.txt --free-play --png all
"""
import argparse
import fcntl
import os
import struct
import sys
import time

FPS = 16000000.0 / (656.0 * 424.0)  # 57.524160 Hz: the Model 2 board's rate (vf2-recomp FRAME_HZ)
FRAME = 1.0 / FPS

# --- evdev constants (linux/input-event-codes.h) — no dependency needed ---
EV_SYN, EV_KEY, EV_ABS = 0x00, 0x01, 0x03
SYN_REPORT = 0
BTN_SOUTH, BTN_EAST, BTN_NORTH, BTN_WEST = 304, 305, 307, 308
BTN_TL, BTN_TR, BTN_START, BTN_SELECT = 310, 311, 315, 314
BTN_DPAD_UP, BTN_DPAD_DOWN, BTN_DPAD_LEFT, BTN_DPAD_RIGHT = 544, 545, 546, 547
ABS_X, ABS_Y = 0x00, 0x01

# uinput ioctls (linux/uinput.h)
UI_SET_EVBIT = 0x40045564
UI_SET_KEYBIT = 0x40045565
UI_SET_ABSBIT = 0x40045567
UI_DEV_CREATE = 0x5501
UI_DEV_DESTROY = 0x5502

DEVICE_NAME = "VF2 Tutorial Pad"
# Xbox 360 pad identity, so SDL recognises it as a gamepad out of the box.
BUS_USB, VENDOR, PRODUCT, VERSION = 0x03, 0x045E, 0x028E, 0x0114

# P2 buttons (vf2-recomp src/host/controls.h, Saturn layout) -> pad buttons.
# Guard is WEST (X), punch SOUTH (A), kick EAST (B); combos press both parts.
PAD_BUTTONS = {
    "p2up": BTN_DPAD_UP, "p2down": BTN_DPAD_DOWN,
    "p2left": BTN_DPAD_LEFT, "p2right": BTN_DPAD_RIGHT,
    "p2guard": BTN_WEST, "p2punch": BTN_SOUTH, "p2kick": BTN_EAST,
    "start2": BTN_START,
}
# Buttons the live runner skips (setup for vf2run, or P1's side).
SKIPPED = {"p1up", "p1down", "p1left", "p1right", "p1guard", "p1punch",
           "p1kick", "start1", "coin1", "coin2", "test", "service"}
ALL_BUTTONS = set(PAD_BUTTONS) | SKIPPED

LESSON_START = "# === LESSON "
LESSON_END = "# === END LESSON "


class ScriptError(Exception):
    pass


def parse_script(path):
    """Parse a vf2-recomp input script into setup + lessons.

    Returns (setup, lessons) where setup is a list of actions and lessons is
    a list of dicts {n, name, actions, notes}. An action is
    (frame, kind, payload): kind is 'press'/'release' with a button name,
    'shot' with a name, or 'note' with comment text.
    """
    setup, lessons = [], []
    current = setup
    lesson = None
    frame = 0
    with open(path) as f:
        lines = f.read().splitlines()
    for lineno, raw in enumerate(lines, 1):
        line = raw.split("#", 1)
        code, comment = line[0].strip(), (line[1].strip() if len(line) > 1 else "")
        if raw.strip().startswith("# ==="):
            if raw.strip().startswith(LESSON_START):
                title = raw.strip()[len(LESSON_START):].rstrip("=").strip()
                n, _, name = title.partition(":")
                lesson = {"n": int(n), "name": name.strip(),
                          "actions": [], "start_frame": frame}
                lessons.append(lesson)
                current = lesson["actions"]
                continue
            if raw.strip().startswith(LESSON_END):
                lesson = None
                current = setup
                continue
        if comment:
            current.append((frame, "note", comment))
        if not code:
            continue
        parts = code.split()
        cmd = parts[0]
        try:
            if cmd == "wait":
                frame += int(parts[1])
            elif cmd == "at":
                frame = int(parts[1])
            elif cmd == "press":
                names = parts[1].split("+")
                n = int(parts[2]) if len(parts) > 2 else 6
                for b in names:
                    _check_button(b, lineno)
                    current.append((frame, "press", b))
                    current.append((frame + n, "release", b))
                frame += n
            elif cmd == "hold":
                # a hold is a press with no automatic release
                for b in parts[1].split("+"):
                    _check_button(b, lineno)
                    current.append((frame, "press", b))
            elif cmd == "release":
                for b in parts[1].split("+"):
                    _check_button(b, lineno)
                    current.append((frame, "release", b))
            elif cmd == "shot":
                current.append((frame, "shot", parts[1]))
            else:
                raise ScriptError(f"line {lineno}: unknown command {cmd!r}")
        except (IndexError, ValueError) as e:
            raise ScriptError(f"line {lineno}: bad {cmd} line {code!r} ({e})")
    if lesson is not None:
        raise ScriptError("unterminated lesson: missing END LESSON marker")
    return setup, lessons


def _check_button(name, lineno):
    if name not in ALL_BUTTONS:
        raise ScriptError(f"line {lineno}: unknown button {name!r}")


def lesson_events(lesson):
    """A lesson's pad actions, rebased so the lesson starts at frame 0."""
    base = lesson["start_frame"]
    return [(f - base, kind, arg) for (f, kind, arg) in lesson["actions"]]


class VirtualPad:
    """A virtual Xbox 360 pad on /dev/uinput, standard library only."""

    def __init__(self, device="/dev/uinput"):
        try:
            self.fd = os.open(device, os.O_WRONLY | os.O_NONBLOCK)
        except OSError as e:
            raise SystemExit(
                f"cannot open {device}: {e.strerror or e}\n"
                "the tutorial pad needs write access to /dev/uinput.\n"
                "  sudo usermod -aG input $USER   (then log out and back in)\n"
                "or run this script with sudo.")
        try:
            self._setup()
        except OSError:
            os.close(self.fd)
            raise
        self.held = set()
        time.sleep(0.5)  # let SDL/udev see the new pad before the game reads it

    def _ioctl(self, request, arg):
        fcntl.ioctl(self.fd, request, arg)

    def _setup(self):
        self._ioctl(UI_SET_EVBIT, EV_SYN)
        self._ioctl(UI_SET_EVBIT, EV_KEY)
        self._ioctl(UI_SET_EVBIT, EV_ABS)
        for code in (BTN_SOUTH, BTN_EAST, BTN_NORTH, BTN_WEST, BTN_TL, BTN_TR,
                     BTN_START, BTN_SELECT, BTN_DPAD_UP, BTN_DPAD_DOWN,
                     BTN_DPAD_LEFT, BTN_DPAD_RIGHT):
            self._ioctl(UI_SET_KEYBIT, code)
        self._ioctl(UI_SET_ABSBIT, ABS_X)
        self._ioctl(UI_SET_ABSBIT, ABS_Y)
        # struct uinput_user_dev: name[80], id(bus/vendor/product/version),
        # ff_effects_max, absmax[64], absmin[64], absfuzz[64], absflat[64].
        fmt = "<80sHHHHI64i64i64i64i"
        assert struct.calcsize(fmt) == 1116
        absmax = [0] * 64
        absmin = [0] * 64
        absmax[ABS_X] = absmax[ABS_Y] = 32767
        absmin[ABS_X] = absmin[ABS_Y] = -32768
        dev = struct.pack(fmt, DEVICE_NAME.encode(), BUS_USB, VENDOR, PRODUCT,
                          VERSION, 0, *absmax, *absmin, *[0] * 64, *[0] * 64)
        os.write(self.fd, dev)
        self._ioctl(UI_DEV_CREATE, 0)

    def _event(self, etype, code, value):
        # struct input_event: timeval (2x long), type u16, code u16, value s32.
        os.write(self.fd, struct.pack("<qqHHi", 0, 0, etype, code, value))

    def press(self, code):
        self._event(EV_KEY, code, 1)
        self.held.add(code)
        self._event(EV_SYN, SYN_REPORT, 0)

    def release(self, code):
        self._event(EV_KEY, code, 0)
        self.held.discard(code)
        self._event(EV_SYN, SYN_REPORT, 0)

    def release_all(self):
        for code in sorted(self.held):
            self._event(EV_KEY, code, 0)
        if self.held:
            self._event(EV_SYN, SYN_REPORT, 0)
        self.held.clear()

    def close(self):
        try:
            self.release_all()
            self._ioctl(UI_DEV_DESTROY, 0)
        finally:
            os.close(self.fd)


class NullPad:
    """Dry-run pad: records what would have been sent, sends nothing."""

    def __init__(self):
        self.log = []
        self.held = set()

    def press(self, code):
        self.log.append(("press", code))
        self.held.add(code)

    def release(self, code):
        self.log.append(("release", code))
        self.held.discard(code)

    def release_all(self):
        for code in sorted(self.held):
            self.log.append(("release", code))
        self.held.clear()

    def close(self):
        self.release_all()


def run_actions(actions, pad, realtime=True, quiet=False):
    """Play one rebased action list at 57.52 fps. Returns the frames it ran."""
    t0 = time.monotonic()
    last_frame = 0
    held = set()
    for frame, kind, arg in sorted(actions, key=lambda a: a[0]):
        if realtime:
            target = t0 + frame * FRAME
            delay = target - time.monotonic()
            if delay > 0:
                time.sleep(delay)
        if kind == "note":
            if not quiet:
                print(f"  [{frame / FPS:6.1f}s] {arg}")
        elif kind == "shot":
            if not quiet:
                print(f"  [{frame / FPS:6.1f}s] — shot: {arg} —")
        elif kind == "press":
            if arg in PAD_BUTTONS:
                pad.press(PAD_BUTTONS[arg])
                held.add(arg)
            elif arg in SKIPPED:
                if not quiet:
                    print(f"  [{frame / FPS:6.1f}s] (you: {arg} — the runner skips P1/setup buttons)")
            else:
                raise ScriptError(f"unknown button {arg!r}")
        elif kind == "release":
            if arg in PAD_BUTTONS:
                pad.release(PAD_BUTTONS[arg])
                held.discard(arg)
        last_frame = max(last_frame, frame)
    pad.release_all()
    return last_frame


def run_lesson(lesson, pad, loop, realtime=True):
    """Run one lesson, looping it while loop() stays true. Returns passes run."""
    actions = lesson_events(lesson)
    duration = max((f for f, _, _ in actions), default=0)
    passes = 0
    while True:
        passes += 1
        print(f"\n— Lesson {lesson['n']}: {lesson['name']} "
              f"({duration / FPS:.0f}s per pass, pass {passes}) —")
        run_actions(actions, pad, realtime=realtime)
        print(f"— pass {passes} done —")
        if not loop():
            break
    return passes


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Drive player 2 in Virtua Fighter 2 Recomp as a tutorial dummy.")
    ap.add_argument("--txt", default=os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "tutorial.txt"),
        help="tutorial script (default: tutorial.txt beside this script)")
    ap.add_argument("--device", default="/dev/uinput",
                    help="uinput device (default: /dev/uinput)")
    ap.add_argument("--list", action="store_true", help="list the lessons and exit")
    ap.add_argument("--lesson", type=int, help="loop one lesson by number")
    ap.add_argument("--all", action="store_true",
                    help="play every lesson once, in order")
    ap.add_argument("--dry-run", action="store_true",
                    help="print the timeline, create no pad, send nothing")
    args = ap.parse_args(argv)

    try:
        setup, lessons = parse_script(args.txt)
    except (OSError, ScriptError) as e:
        print(f"cannot load {args.txt}: {e}", file=sys.stderr)
        return 1
    if args.list:
        for les in lessons:
            dur = max((f for f, _, _ in lesson_events(les)), default=0)
            print(f"  {les['n']}. {les['name']} ({dur / FPS:.0f}s per pass)")
        return 0

    if args.dry_run:
        pad = NullPad()
        if args.lesson:
            les = next((x for x in lessons if x["n"] == args.lesson), None)
            if not les:
                print(f"no lesson {args.lesson}", file=sys.stderr)
                return 1
            print(f"dry run — lesson {les['n']}: {les['name']}")
            run_actions(lesson_events(les), pad, realtime=False)
        else:
            print("dry run — whole tutorial, setup skipped (vf2run only)")
            for les in lessons:
                print(f"\nlesson {les['n']}: {les['name']}")
                run_actions(lesson_events(les), pad, realtime=False)
        print(f"\npad events that would have been sent: {len(pad.log)}")
        return 0

    print("VF2 P2 tutorial — live mode")
    print("Start a versus match yourself first (P1 and P2 both in),")
    print("then the runner takes over P2. Ctrl-C at any time releases")
    print("every button and removes the virtual pad.\n")
    pad = VirtualPad(args.device)
    print(f'virtual pad up: "{DEVICE_NAME}" '
          f"(USB {VENDOR:04x}:{PRODUCT:04x}) — pick it for Player 2 in\n"
          "Controls if it wasn't taken automatically.\n")
    try:
        if args.lesson:
            les = next((x for x in lessons if x["n"] == args.lesson), None)
            if not les:
                print(f"no lesson {args.lesson}", file=sys.stderr)
                return 1
            state = {"next": False}

            def loop():
                ans = input("[Enter] repeat  •  n next lesson  •  q quit: ").strip().lower()
                if ans == "q":
                    return False
                if ans == "n":
                    state["next"] = True
                    return False
                return True

            while True:
                run_lesson(les, pad, loop)
                if state["next"]:
                    nxt = next((x for x in lessons if x["n"] == les["n"] + 1), None)
                    if not nxt:
                        print("that was the last lesson.")
                        break
                    les = nxt
                    state["next"] = False
                    continue
                break
        elif args.all:
            for les in lessons:
                run_lesson(les, pad, lambda: False)
            print("\nTutorial complete — every lesson played once.")
        else:
            print("Lessons:")
            for les in lessons:
                dur = max((f for f, _, _ in lesson_events(les)), default=0)
                print(f"  {les['n']}. {les['name']} ({dur / FPS:.0f}s per pass)")
            try:
                n = int(input("which lesson? ").strip())
            except ValueError:
                print("give a lesson number.", file=sys.stderr)
                return 1
            les = next((x for x in lessons if x["n"] == n), None)
            if not les:
                print(f"no lesson {n}", file=sys.stderr)
                return 1
            run_lesson(les, pad, lambda: input(
                "[Enter] repeat  •  q quit: ").strip().lower() != "q")
    except KeyboardInterrupt:
        print("\nstopped.")
    finally:
        pad.close()
        print("virtual pad removed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
