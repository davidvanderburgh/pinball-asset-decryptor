# PAD-1669: a video mode tried on the machine from the editor, the match check, the budget meter

Epic: video mode maker (plan and umbrella PAD-1654, `video_mode_maker.md`). Built on PAD-1660 (a video mode inside a
real Spike 2 game, its runtime `vm_runtime.h`, replays and holds in `/dump`) and PAD-1659 (the app's player).

## What David gets

- **Try on the machine**, beside Play on the Video modes page: the Modes tab's own Try it builds the card with this
  video mode in it (or the run already up is used when it carries the mode and the mode's build digest is unchanged),
  a game is put in play when there is none (a coin, Start, the ball plunged), and the video mode starts at once. A
  line under the page head follows it: building, booting, starting, playing, how it ended.
- In the player, **Play it there**: the play's recording sent to the machine (`tryit.sh replay`), which must end on
  the app's draw list hash; the line says whether it did.
- In the player, **Match check**: the player's frames at six steps of the play (its own WebGL canvas, the recording
  replayed and cut at each), the same recording played on the machine held at each step for a shot of its screen
  (glshot), the pairs compared within a tolerance (`core/video_mode/match.py`), each step listed Same or Differs, a
  pair opening side by side as app | machine | difference with each differing area marked in red.
- The machine's own numbers under those buttons: the largest draw list of its last play against the quads it draws
  a frame, steps dropped by stalls, and, for a play over a minute, frames a second and its part of a frame.

## The check, three ways

1. **On the desk, every test run** (`plugins/stern/video_mode_match.py`, `tests/test_pad1669_video_mode_match.py`):
   the video mode built as Write builds it, Spike 2's runtime compiled against the SDK's desk harness, a recording
   replayed with holds; the harness prints the `pm_gfx_*` calls of the list on the glass at each hold
   (`HARNESS_GFX_LISTS=1`), `render_machine` draws them by the runtime's rules (depth sort, tint 0 = none, colours
   in bytes, premultiplied after filtering), `vmrun --lists` gives the engine's own list at the same steps and
   `render_engine` draws it by the app player's rules. Needs a Linux C compiler (CI's Linux, WSL here).
2. **In the app** (the Match check button), on the emulator: the real WebGL frame against the real machine GL frame.
3. **The emulator proof** (`scripts/proof_pad1669_rig.py`): the app served on a rig slot, the buttons pressed in
   Edge, on Godzilla LE 1.16.

Step numbers: the runtime holds at `step_no == n`, the engine's count of steps played; `vmrun --lists n` prints the
list after n steps; the player's replay cut at n bytes ends there too. The runtime logs "held at step n" just before
that tick draws, so the harness prints the first list ended after the hold (the one a shot of the machine sees).

Tolerance: both frames brought to 680 x 384 (half the stage, the PAD-1660 proof's size); a pixel differs when a
channel is more than 40 of 255 apart; a 16 px cell is marked when 6% of it differs; marked cells joined 8-way are
the areas. A frame passes with no area and a mean difference of at most 4 of 255. Scaling a frame to 1920 x 1080
and back passes; a thing moved 60 px or recoloured is marked where it is.

## Findings

1. **An added box was drawn plain on Spike 2.** The desk check's first losing play of Night Harbour differed at the
   boss (step 3643): the warship's weak-point glow is a box with added light, and the runtime sent boxes through
   `pm_gfx_box`, which has no blend: the machine drew a dull red square where the app drew a glow. The runtime now
   sends a box as a quad of no picture with its blend.
2. **A video mode made in the app could not be started by Start mode now.** Its folder keeps its title's dashes
   (`night-harbour`), and both `tryit.sh` and `mode_tryit.code_trigger_name` took `[a-z0-9_]` only, so the Modes tab
   listed it as having no trigger. A trigger name may now hold a dash, never first.
3. Short plays reported nothing of their cost: the runtime's lines are once a minute. It now logs a summary when a
   play ends (steps, steps dropped by stalls, the largest list), which the editor reads.

4. **A Match check whose machine side failed never ended.** When the card build failed (C: full), the job's
   handler posted the failure to the page in a lambda naming the exception, which Python unbinds when the `except`
   block ends: the post raised a NameError on the UI loop and the check sat "On the machine" for ever. The words are
   now taken before the post (`test_a_failed_machine_job_ends_the_match_check`).
5. The emulator proof left its scratch project, a 3.6 GB built card, behind after every run; it now removes it, and a
   slow dashboard no longer stops it.

## Proof

Desk (WSL, 29 tests): Night Harbour's win (5 steps) and loss, the starter mode of all 17 kinds, every frame within
0.2 of 255; five runtimes broken on purpose (black drawn white, tint ignored, order reversed, anchor lost, a box's
blend lost), each caught with marked areas while the replay still ends on the native hash.

Emulator (`scripts/proof_pad1669_rig.py`, Godzilla LE 1.16, hidden and muted on a rig slot, every button pressed in the app in Edge, 2026-11-29). Try on the machine on Night Harbour: built, booted, a game started, the mode started and played unpressed to its end (lost, 5725 steps, score 4,000; the machine's numbers 29.7 frames a second, at most 209 quads, no step dropped). Then the Match check, six steps each, on every play:

| Mode | Play | All 6 frames | Worst mean difference (of 255) | The machine's end (same as the app's) |
|---|---|---|---|---|
| night-harbour | win | Same | 0.00 | 3141 won, 33000 |
| night-harbour | loss | Same | 0.00 | 5723 lost, 4000 |
| k-chase | win | Same | 0.00 | 1993 won, 9500 |
| k-thrust | win | Same | 0.00 | 1970 won, 6000 |
| k-aim | win | Same | 0.00 | 1180 won, 5500 |
| k-boss | win | Same | 0.00 | 807 won, 25000 |
| k-defend | win | Same | 0.00 | 1320 won, 4800 |
| k-catch | win | Same | 0.00 | 1361 won, 8000 |
| k-runner | win | Same | 0.00 | 1932 won, 0 |
| k-lander | win | Same | 0.00 | 473 won, 3000 |
| k-route | win | Same | 0.00 | 1035 won, 8000 |
| k-mash | win | Same | 0.00 | 228 won, 0 |
| k-alternate | win | Same | 0.00 | 276 won, 0 |
| k-tug | win | Same | 0.00 | 700 won, 0 |
| k-rhythm | win | Same | 0.00 | 3067 won, 21400 |
| k-sequence | win | Same | 0.01 | 708 won, 2250 |
| k-dodge | win | Same | 0.02 | 978 won, 1600 |
| k-shield | win | Same | 0.02 | 1015 won, 750 |
| k-custom | win | Same | 0.00 | 1950 won, 0 |

19 of 19 the same, and each play ended on the machine at the app's step, outcome and score. A broken backend is caught by the desk check on every test run (above: five runtimes broken on purpose, each marked).

## The budget meter's red line

The editor's Quads meters (the player's, and the machine's own under Match check) ran red at the budget, 1500, which
PAD-1655 had proven holds 30 frames a second, not where frames drop. The ramp (`C:/tmp/PAD-1669/gfx/stressjob.sh`, the
PAD-1655 test mode with its quad count changed live, Godzilla LE 1.16, the game's display covered as a video mode
covers it, a whole budget-line minute at each step):

| Quads asked | Frames to the glass a second | Quads drawn a frame (most) | Our part of a frame | A list's build |
|---|---|---|---|---|
| 1200 | 28.8 (the set's upload minute), 29.7 | 1239 | 0.2 to 0.4 ms | 0.75 ms |
| 1500 | 29.9, 29.5 | 1538 | 0.2 to 0.3 ms | 1.0 to 1.1 ms |
| 1800 | 29.5, 30.0 | 1838 | 0.1 to 0.3 ms | 0.7 to 1.2 ms |
| 2048 | 30.0, 30.0 | 2048 | 0.1 ms | 0.6 to 0.7 ms |
| 2400 | 29.7, 30.0, 30.0 | **2048** (352 a frame dropped at the list's cap) | 0.1 ms | 0.6 to 0.8 ms |

So on the emulator the first loss is the list's cap, 2048, not frames. The meter now runs to that red line
(`budgets.PLAY["spike2"]["quads_red"]`), amber past 1500 (a tick on the bar), red at 2048. The amber margin is for the
GPU fill a real machine pays and the emulator cannot see (PAD-575).
