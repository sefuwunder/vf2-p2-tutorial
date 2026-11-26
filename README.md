# VF2 P2 Tutorial — a scripted second player for Virtua Fighter 2 Recomp

You play player 1. The script plays player 2 — as a training dummy with six
lessons, from standing still to walking in and throwing you.

The lessons live in **`tutorial.txt`**, written in vf2-recomp's own input-script
format (`src/host/input_script.h`: `wait` / `press` / `hold` / `release` /
`shot` / `at`, at 60 frames a second). There are two ways to run it.

## Live, beside the real game (the tutorial)

`vf2-p2-tutorial.py` creates a virtual gamepad and drives P2 through a lesson
on a loop, printing the narration to the terminal. Linux only, Python 3, and
no packages at all — the virtual pad is raw `/dev/uinput` ioctls from the
standard library.

```sh
python3 vf2-p2-tutorial.py --list            # list the lessons
python3 vf2-p2-tutorial.py --lesson 2        # loop lesson 2 until you quit
python3 vf2-p2-tutorial.py --all             # play every lesson once, in order
python3 vf2-p2-tutorial.py --dry-run --all  # print the timeline, touch nothing
```

### Setup

1. `/dev/uinput` needs write access — usually the `input` group, or sudo:
   `sudo usermod -aG input $USER` (then log out and back in), or run the
   script with `sudo`.
2. **Pad assignment matters.** The game gives the first free pad to P1, so
   with only the virtual pad present P1 would grab it. Either set
   Controls > Player 1 > Pad to **None** (play P1 on the keyboard) and let
   Player 2 take the virtual pad automatically, or pick **"VF2 Tutorial Pad"**
   by name under Controls > Player 2 > Pad.
3. Start a versus match yourself (P1 and P2 both in), then run a lesson.
   The runner skips the script's setup section — that part is for vf2run only.
4. Between passes of a lesson: Enter repeats it, `n` moves to the next
   lesson, `q` quits. Ctrl-C at any time releases every button and removes
   the virtual pad.

The virtual pad identifies as an Xbox 360 pad (USB 045e:028e), so SDL picks
it up as a gamepad with no mapping file. P2's buttons follow the game's
Saturn layout: guard X, punch A, kick B, throw guard+punch, d-pad to move.

## Headless, with the project's own runner

The same `tutorial.txt` runs under vf2run — no live game, screenshots at
each lesson:

```sh
vf2run <vf2.zip> 6155 --script tutorial.txt --free-play --png all
```

6155 frames is the whole script (about 108 seconds at the game's 57.52 Hz). The `shot` markers
land in the output directory as `lesson1-dummy.png`, `lesson2-block.png`, etc.

## The lessons

| # | Lesson | What P2 does | What you practice |
|---|--------|--------------|-------------------|
| 1 | The standing dummy | Stands still | Moving in, basic punch/kick strings, spacing |
| 2 | Block practice | Holds guard | Throws beat guard (guard + punch) |
| 3 | Walk-in | Walks toward you, pauses, walks again | Keep-out pokes, spacing |
| 4 | The metronome | Punches once every 2 seconds | Guard on the beat, then punish |
| 5 | Low attack | Crouches, low-kicks on the beat | Crouch guard (down + guard) vs standing guard |
| 6 | The thrower | Walks in and throws | Throw escape, or keep them out entirely |

Timings assume the game runs at 57.52 fps. Lesson durations are 5–21 seconds
per pass; in live mode each lesson loops until you move on.

## Editing the lessons

Edit `tutorial.txt`, then check it still parses before you run it:

```sh
# with the project's own parser (tools/check_script.cpp):
g++ -std=c++17 -I<vf2-recomp>/src/host tools/check_script.cpp \
    <vf2-recomp>/src/host/input_script.cpp -o /tmp/check_script
/tmp/check_script tutorial.txt

# plus the Python tests:
python3 -m unittest discover -s tests
```

The runner re-reads `tutorial.txt` on every start, so edits take effect
immediately. Keep the `# === LESSON n: name ===` / `# === END LESSON n ===`
markers — the runner uses them to find the lessons, and the comment text
between them is the narration it prints while the lesson runs.

## Honest limits

This was built and checked in a lab with no VF2 ROM and no `/dev/uinput`, so
the live path has **not** been run against the real game yet: the first live
run is on your machine. What *was* verified here:

- `tutorial.txt` parses cleanly with vf2-recomp's own `input_script.cpp`
  (52 events, end frame 6200, 11 shots, every P2 event on IN2 with a known mask).
- 16/16 Python unit tests pass (parser, button mapping, lesson timings,
  uinput event encoding, dry-run event counts).
- `--dry-run` prints the full timeline with narration; live mode fails
  cleanly with the permissions fix when `/dev/uinput` is missing.

If P2 doesn't move in the live game, check pad assignment first (step 2
above) — that's the most likely cause. If the pad never appears in Controls,
check `/dev/uinput` access. If inputs feel late, confirm the game is running
at its 57.52 fps; the runner's clock is 57.52 fps and it trusts that.
