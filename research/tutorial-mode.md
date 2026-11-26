# Tutorial mode inside vf2-recomp — research

Date: 2026-11-26. Codebase: mr-finster/vf2-recomp (shallow clone, HEAD at time of
research). The question: how would a tutorial mode — lessons with player moves
and combo sets, a scripted second player, success detection — be built *inside*
the game, as a native feature rather than an external script?

## Verdict

Feasible, and this codebase is unusually friendly to it. Most of the machinery
already exists: scripted inputs run in the live game today, the fight cheats
already poke practice settings into RAM every frame, game state is readable from
work RAM, and the menu can already draw host text over a running fight. The
work is a new host module plus content — not a new engine.

The two genuinely hard parts are (1) **detecting which move the player just
did** — no current-move field is documented anywhere in the repo — and
(2) **the move/combo data itself** — there is no movelist, no move names, no
frame data in the repo at all. Both have workable v1 fallbacks (below), so
neither blocks starting.

## What already exists (the seams)

### 1. Scripted inputs already run in the live game

`src/host/input_script.h` is the script format (`wait` / `press` / `hold` /
`release` / `shot` / `at`, frame by frame). The live game loads one from the
`VF2_SCRIPT=file` environment variable (`src/host/main.cpp:126`, loaded at
1375–1378), and the main loop merges it with the player's live inputs every
frame (`main.cpp:5370–5379`):

```cpp
uint8_t ports[input_script::N_PORTS];
script.apply(game_frame, ports);
const hotkey hk = read_inputs(m, pads, pstate, cfg.ctl, live, ...);
m.m_in0 = ports[input_script::IN0] & ~live[0];
m.m_in1 = ports[input_script::IN1] & ~live[1];
m.m_in2 = ports[input_script::IN2] & ~live[2];
```

Inputs are active-low bytes, so the merge is an OR of presses: a button is down
if the script *or* the player holds it. A tutorial's P2 dummy is the same seam
with a different source: instead of a fixed timeline from boot, a small state
machine writes IN2's bits each frame (block, walk in, attack on a timer, throw
— the behaviours from the external tutorial script, made reactive to game
state). Precedent for host-side synthetic inputs: `VF2_PAD_KEYS` (virtual pads
driven from an env var, `main.cpp:169`) and the netplay path, which feeds remote
inputs through the same ports.

### 2. Practice helpers already exist: fight switches

`model2a::fight_cheats(infinite, one_hit, no_time, ring, bird)` (`src/machine/
model2a.cpp:398`, declared `model2a.h:373`) writes into work RAM before each
frame of a fight (game mode 9). The host calls it every frame from the main
loop (`main.cpp:5380–5383`), offline only — never on an online match's board.
The menu page is `fight_page` (`main.cpp:3779–3799`): Infinite energy,
One-hit KO, No time limit, Ring (normal/tiny/huge), Jacky's bird. A tutorial
mode reuses this wholesale: turn infinite energy (both) and no time limit on
automatically while a lesson runs, through the same call.

### 3. Game state is readable from work RAM

All of this is documented in `model2a.cpp:383–396` (found with `tools/
vf2detect` plus the program's own code) and readable via `m.workram()`:

| What | Where | Notes |
|---|---|---|
| Game mode | `0x50002b` | `0x11` test, 3 attract, 9 fight (`game_mode()`, `model2a.h:315`) |
| Fighter records | `[0x500804]` P1, `[0x500808]` P2 | pointers → `0x510980` / `0x512980` |
| Energy | fighter block `+0x1ac` (16-bit) | full energy at `0x5000a0` (`0xbb20`) |
| KO flag | bit 5 of the block's first word | ends the round (`0xbc1c`) |
| Round clock | `0x500028` (16-bit) | 64ths of a second, 1920 = 30 s |
| Round stage | `0x500030` (9 while the round is on) | `0x500031` is the previous frame's |
| Ring half-width | `0x50a00c` (float) | 8.0 = 1600 |
| Inputs as read | `0x500700` starts, `0x500701` P1, `0x500702` P2 | |
| Stage | `0x500064` | Jacky's is 7 |

That covers "did the hit land?" (energy dropped), "is the round on?", "how
much time is left?", "how far apart are they?" (positions are *not* in this
list — see §5). The pattern for new fields is established: `tools/vf2detect`
diffs work RAM across states and watches chosen addresses (`--watch A,B,...`).

### 4. The menu can draw over a running fight

The menu is RmlUi (`src/host/menu.cpp`, `assets/ui/menu.rml`, fonts vendored
in `assets/fonts/`). Two facts matter:

- `menu.render(true)` runs **every pass** of the loop (`main.cpp:5789`), and
  `menu.set_fps(text)` draws a small FPS readout at the top right over live
  gameplay (`main.cpp:5773`, `menu.cpp:131`, `menu.h:63`). A tutorial HUD —
  current objective, progress, a pass/fail flash — is the same path with a
  bigger element. No new renderer needed.
- When the menu is *open*, the game's frames stop (`main.cpp:4973`:
  `stopped_now = ... (paused || menu.is_open() ...)`). So there are two
  natural lesson shapes, both supported: **overlay lessons** (HUD over a
  running fight, judged live) and **briefing lessons** (menu page while paused:
  read the lesson, close the menu, attempt it, get judged, re-open). The
  briefing shape needs no new UI machinery at all.

Menu pages are built as lambdas returning `menu_page` with `menu_item`s
(`fight_page` and `cheats_page` at `main.cpp:3779–3900` are the template to
copy). Settings live in `settings.ini` via `num()`/`flag()` loaders
(`main.cpp:1000–1160`); a tutorial adds keys the same way (current lesson,
completed lessons, on/off).

### 5. The move tables are mapped — but only as numbers

`src/machine/random_fighter.cpp:1–24` documents what the project knows about
the game's own move data (found in Version 2.1's program):

- Fighter records at `0x0200620c`, `0x50` bytes each. The player's block holds
  the fighter number at `+1b0` (Akira 0, Jacky 1, Sarah 2, Kage 3, Lau 4,
  Jeffry 5, Pai 6, Wolf 7, Shun 8, Dural 9, Lion 10, MUE 11, KOJAC 12, 13+
  second costumes), `+1b1` the number without the costume. Record `+14` holds
  the basic moves (stance, walks, guards, reactions — move numbers).
- Commands at `0x0001d1fc` (13 tables): a dispatch on the buttons pressed
  (low byte: Punch 1, Kick 2, Guard 4 and their sums; high byte the
  situation), each entry leading to "a program of checks ending in a move".
- **Move numbers are the whole game's** (table at `0x0200d34c`), "so a program
  works for anyone". Moves are grouped in 8 groups: P, K, P+K, P+G, K+G,
  P+K+G, throw, other (`random_fighter.cpp:575–577`).

What this gives a tutorial: the *structure* for enumerating every fighter's
moves from the ROM, and a shared numbering to identify a performed move — if
the current-move field in RAM can be found (see §6). What it does **not**
give: names ("Jab", "Elbow", "Knee"), input notation in human terms, or frame
data. None of that exists in the repo (a repo-wide grep for "movelist" /
"move list" / "command list" finds nothing).

### 6. The i18n system is real and will want the strings

Menus are in 13 languages (English, Korean, Japanese, Simplified and
Traditional Chinese, Spanish, Brazilian Portuguese, French, Russian, German,
Italian, Polish, Turkish) plus a pseudo-locale for testing (`docs/
i18n-design.md`). The engine (`src/host/i18n.*`) is shared with VF1/VF3
Recomp; each game has its own tables (`src/host/lang/*.inc`) and its own
fonts cut to its own strings. A tutorial's strings need entries per language
(or ship English-first with a note — a product decision, not a technical one).
Fighter names, key/button names and "VS" are explicitly *not* translated,
which helps: move names in English are arguably in the same class, but lesson
prose is not.

## The two hard parts

### A. Detecting the move the player performed

No current-move/animation field is documented in the repo. The fighter block
(`0x510980`/`0x512980`, ~`0x1b0` bytes) has known fields only at `+0x1ac`
(energy), `+0x1b0` (fighter number), `+0x1b1` (number w/o costume) and `+0x1b4`
(copied from the record's `+08`). Everything else is unmapped. Three candidate
methods, ranked:

1. **RAM field (best, unproven).** Find the current-move field with
   `tools/vf2detect`: perform a known move, dump work RAM, diff against idle.
   The field may be a move number (ideal — it would match the global numbering
   at `0x200d34c`), an animation id, or a frame counter within the current
   animation. If it is a program counter instead (the i960's current move
   program), `vf2run --trace` logs pc per cycle and the command programs'
   addresses are known — a deeper cut, but the same idea. **Effort:** a few
   hours of experiments once a build runs; **risk:** the field may not exist in
   a usable form.
2. **Input-only judging (v1 fallback, no RE).** Judge the player's *input
   sequence* against the lesson's required input (e.g. P, P, K in order, inside
   a timing window), without confirming the game executed the move. False
   positives when the move is blocked, whiffs or is interrupted — acceptable
   for teaching inputs, and it is how many tutorials work. Combine with RAM
   checks the tutorial already has: energy dropped (the hit landed), round
   still on, positions (once located). **Effort:** none beyond the lesson
   engine. **This keeps v1 viable even if method 1 fails.**
3. **Animation/model matching (weakest).** `model2a::freecam_fighters()`
   (`model2a.h:334`) already reads "the fighters' models now, by their
   polygon ROM addresses" for the free camera. The visible model set changes
   per move — but models are shared across moves, so this identifies
   animations, not moves, and only coarsely. Not recommended except as a
   cross-check.

**Recommendation:** build v1 on method 2 + RAM outcome checks; run the method
1 recon in parallel (Phase 0 below) and switch detection over if the field
turns up. Frame-data display (startup/active/recovery) depends on method 1
plus decoding the move table — a Phase 3 item, not v1.

### B. The move and combo data

Two sources, in order of practicality:

1. **Authored (v1).** Community VF2 movelists are well documented: per
   fighter, each move's name, input notation (e.g. `→P`, `↓↘→P`), and basic
   properties. Combo sets are authored strings of moves with timing windows
   (e.g. Akira: `P, P, K`; `→P` elbow into knee). This is the bulk of the
   content work — ~10 fighters × ~40–60 moves — and every entry needs
   playtesting, because VF2 combos are timing-sensitive and the tutorial must
   not teach a combo that doesn't work. Start with 2–3 fighters (Akira first:
   he is the default pick and the best-documented) and a dozen lessons.
2. **Extracted (later).** Decode the command tables (`0x1d1fc` dispatch +
   per-fighter command programs) to enumerate every (input, situation) →
   move number, then decode the move table at `0x200d34c` into animation and
   hit properties. This produces ground-truth movelists and frame data, and
   the random-fighter work already mapped the structures, so it is tractable —
   but it is a real reverse-engineering project (weeks), not a weekend. It
   also follows the project's own discipline: the address map
   (`src/rec/vf2_map.cpp`) holds addresses only, no ROM bytes.

## Proposed architecture

A new host module, `src/host/tutorial.h` / `src/host/tutorial.cpp`, owning the
whole feature so the game itself is untouched:

- **Tutorial class.** A state machine: lesson select → briefing → attempt →
  judge → next. It owns the lesson data, drives IN2 each frame, reads RAM for
  judging, and updates the Rml HUD. One instance, created with the host.
- **Main-loop hook.** Next to the fight-cheats call (`main.cpp:5380–5383`):
  `if (tutorial.active()) tutorial.step(m, game_frame, live);` — it writes
  IN2 (overriding the script source for P2 while a lesson runs) and reads
  `m.workram()` for judging. Guarded offline-only, exactly like fight cheats:
  never on an online match's board, never in netplay.
- **Lesson format.** A data file, not code — e.g. `assets/tutorial/*.txt` in a
  small grammar, or a compiled-in table for v1. Each lesson: fighter, title,
  briefing text, P2 behaviour, objective, success/fail text, next lesson.
  P2 behaviours reuse the `input_script` grammar where a fixed timeline
  suffices (the six lessons from the external tutorial script map directly);
  reactive behaviours (block until thrown, attack on a timer, walk in and
  throw) need a tiny behaviour language — states with transitions on game
  state (e.g. `on: player_throws -> celebrate`), or just a handful of
  hard-coded behaviours for v1.
- **Menu.** A Tutorial page under the main menu, built on the `fight_page`
  pattern: fighter select, lesson list with completion marks, start lesson.
  Settings in `settings.ini`: tutorial on/off, current lesson, completed
  lessons.
- **HUD.** A small Rml panel over the fight via the `set_fps` path: current
  objective ("Do P, P, K"), progress (2/3 inputs matched), pass/fail flash.
  Briefings as a menu page while paused (game frames already stop when the
  menu is open — no new machinery).
- **Practice setup.** Tutorial mode forces the fight switches it needs through
  the existing `fight_cheats` call (infinite energy both, no time limit). Round
  reset between attempts reuses the existing Reset path (menu/F3,
  `main.cpp:3333` — confirm the exact call during build; the reset exists, the
  tutorial just needs to invoke it programmatically).
- **Scope guards.** Offline only. No netplay, no rollback, no snapshot impact
  (the tutorial never runs on a match board, so the session's inputs and
  hashes are untouched). No ROM bytes in the repo: lesson data is authored
  text, same discipline as the address map.

## Phases and effort

Rough, for one developer who knows the codebase (the project was itself built
largely with AI assistance, so these are human-plus-AI numbers, not solo
estimates):

- **Phase 0 — RAM recon (days).** Find the current-move field with
  `vf2detect`; confirm the programmatic round-reset call; confirm the Rml HUD
  element approach with a `set_fps`-style prototype. Go/no-go for RAM-based
  detection.
- **Phase 1 — Skeleton (1–2 weeks).** Menu page, lesson data format, HUD,
  P2 scripted dummy via the IN2 seam, input-only judging, fight switches
  auto-on. One fighter (Akira), three lessons, end to end.
- **Phase 2 — Content (weeks).** Authored movelists and combo sets, reactive
  dummy behaviours, lesson set for the full cast. Mostly writing and
  playtesting, not engineering.
- **Phase 3 — RAM detection + frame data (depends on Phase 0).** Switch
  judging to the current-move field; show startup/active/recovery if the move
  table decodes that far.
- **Phase 4 (optional) — ROM-table extraction.** Ground-truth movelists and
  frame data from the command/move tables.

## Risks and open questions

- **Upstream or fork?** This is a preservation-focused port by a single
  maintainer; a tutorial mode is a large new feature with content opinions
  (which combos, whose movelist). It may or may not be wanted upstream. The
  safe assumption is a fork; a PR needs a conversation with mr-finster first.
  The external script (`vf2-p2-tutorial`) stays useful either way — it is the
  prototype the in-game mode would replace.
- **The current-move field may not exist in usable form.** Mitigated: v1
  judges inputs, not moves, and is still a real tutorial.
- **Timing is 57.52 Hz, not 60.** All lesson timings are in frames
  (`FRAME_HZ = 16000000.0/(656.0*424.0)`, `main.cpp:278`); combo windows must
  be authored in frames. (The external tutorial script originally assumed
  60 fps and has been corrected to 57.52 Hz.)
- **i18n cost.** 13 languages; every lesson string needs translating, or the
  mode ships English-first with a note.
- **Positions are unmapped.** "Walk in and throw" lessons can judge by inputs
  and energy, but distance-based objectives ("stay at range") need the
  fighters' X positions in RAM — another `vf2detect` job, same method as the
  move field.
- **The arcade's own debug mode is not a shortcut.** It shows CPU load,
  polygon count, hits and its debug menu (`model2a::set_debug_mode`,
  `main.cpp:5428`) — performance and scene data, not move identities.
- **Content correctness is the long pole.** A tutorial that teaches a wrong
  combo is worse than none. Every authored move and combo needs a playtest
  pass in-game, per fighter.

## File references

- `src/host/main.cpp` — host loop, input merge (5370–5379), fight-cheats call
  (5380–5383), menu pages (3779–3900), settings (1000–1160), `FRAME_HZ` (278),
  menu-stops-frames (4973), `menu.render` + `set_fps` (5773, 5789), `VF2_SCRIPT`
  (126, 1375–1378), `VF2_PAD_KEYS` (169).
- `src/host/input_script.h` / `.cpp` — the script format and parser.
- `src/host/menu.cpp` / `menu.h` — RmlUi menu, `set_fps` (menu.cpp:131).
- `src/host/controls.h` — per-player keys/pads, Saturn layout.
- `src/machine/model2a.h` / `.cpp` — `game_mode()` (h:315), `workram()`
  (h:260), `fight_cheats` (cpp:398, h:373), `freecam_fighters()` (h:334),
  RAM map (cpp:383–396).
- `src/machine/random_fighter.cpp:1–24` — fighter records, command dispatch,
  move numbering, move groups (575–577).
- `src/net/watch.h`, `src/net/session.h` — frame rate 57.524160, spectating
  (not move detection, but the pattern for reading RAM after each frame).
- `tools/vf2detect.cpp` — the RAM-address discovery method.
- `tools/vf2run.cpp` — headless runner, `--script`, `--ko`.
- `docs/HOW-IT-WAS-MADE.md` — architecture overview.
- `docs/i18n-design.md` — 13-language system.
