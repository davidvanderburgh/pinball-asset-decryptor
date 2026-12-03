# Replay a game played on the machine (PAD-1786)

David, 2026-12-01: a game played on the machine should be playable again in the emulator, from the logs Grab
logs brings back. Stern Spike 2 here; Spike 3 came with PAD-1804 (`spike3_game_replay_pad1804.md`), Jersey
Jack with PAD-1805 (below). Spooky: PAD-1806,
`spooky_replay_pad1806.md`.

## The pieces

| Piece | Where | What it does |
|---|---|---|
| Recorder | `tools/spike2_emu/modes/sdk/pad_mode_runtime.c` (input trace) | Every switch edge of each game, the switches closed at its start, each ball's end with the scores, the game's end. Written to `/dump/pad_input_trace` at each ball's end; past 2 MB it moves to `.1` at the next game's start, so the two hold the last games in 4 MB. On by default. MODE_SDK.md "The input trace". |
| Grab logs | `pinball_decryptor/core/machine_care.py` | Now also takes the trace (and `.1`), the card record PAD wrote (`/usr/local/codeselect/build.json`, `trees.json`), the mode files with checksums (`padmode.txt`) and the settings (`nv.tar` of `/data/nv`, with its manifest). |
| Converter | `pinball_decryptor/core/machine_replay.py` | Reads the zip: the games (when, how long, players, scores, cut short or not), the card it ran, the mode log. Writes one game as a runrec-style recording: `run.json` (card, the game's facts), `nvram/nv/<title>/` from `nv.tar`, `switches.log` (that game's trace), `machine_mode.log`, `modes/`. Also the divergence check. |
| Rig | `tools/spike2_emu/replayrun.sh`, `swreplay.py` | `run.json` "machine": autoattract on, wait for attract, leave a first-boot Guided Setup by Save & Exit, then `swreplay.py --machine`: hold the switches as they stood, first edge 1 s in, every edge at its game time. Driven while it runs through `--ctl` (speed 0.25-8, pause, resume, jump on, stop) and reports through `--state`. |
| App | `pinball_decryptor/webui/emulate_replay.py`, `static/js/tabs/emulate.js` (`MachineReplay`) | Emulate tab, card "Replay a machine game": pick the zip, a game, the card; Start replay (a free rig, never rig 0, shown but muted); 0.5x/1x/2x/4x, Pause, Jump to m:ss, Stop; while it plays, the two mode logs so far side by side (PAD-1807: swreplay.py copies the rig's mode.log out as `mode.live.log` and puts `shift`, the rig's clock less the record's, in its state); at the end the full check: the line where they part, and the scores at each ball's end. |

## Facts that shaped it

- On the rig the runtime's `pm_ms` is the shim's game ms (within 3 ms), so a replay's own trace lines up with the
  feed. On the machine `pm_ms` starts at library load, so a replay aligns on the first edge (1 s lead).
- Cost measured on the rig: a game of 72 edges is about 1 KB of trace, 54 ms of writing over the game.
- PAD-1825: each game's random seed is in the trace (`[rand] <ms> ms seed <n>`). A replay hands it to the rig, and
  the runtime seeds the Spike 2 framework's own generator (one TinyMT32) from it inside the game's game_start call,
  so the start film and screen clips come out as on the machine. Before PAD-1825 the trace had no seed and the two
  parted at the first random pick (intro4 / intro6, vs_saucer4 / vs_saucer2).
- `nv.tar` is taken when the logs are grabbed, after the games: the replay starts from the settings and audits as
  they are now, not as they were before the game. High scores and audits differ; settings rarely do.
- The first-boot Guided Setup mark is not in `/data/nv` but in the NVRAM chip. Since PAD-1808 the runtime keeps
  a copy of the chip (`/dump/pad_nvram`, every byte the game reads or writes), Grab logs takes it and the
  recording boots with it: no Guided Setup. Logs without it (older cards) still boot into Guided Setup, and
  replayrun.sh leaves it by Save & Exit before feeding.
- The modes: the Modes tab's last Try it stage when it is for the same title and version, else PAD's runtime and
  the port alone (which still record the replay's switches and scores).

## Proof

2026-12-01, Godzilla LE 1.16 with PAD's runtime. The "machine" was rig 1: a one-player game of 1 min 26 s
(72 edges, 15,960) recorded by the new runtime, packed as Grab logs packs a machine's zip (the trace, build.json,
padmode.txt, mode.log, `nv.tar` of the slot's `/data/nv`). `machine_replay.build_recording` made the recording;
`replayrun.sh` replayed it on rig 3, muted:

- attract after about 430 s on this busy PC; Guided Setup opened even with the machine's `nv/godzilla_le` in place,
  and was left by Save & Exit;
- the 8 lead-in changes from before the 2 s window (service presses that opened the menu on an earlier try) were
  held as state, not fed; the feed began at the Start press;
- `replay: done, 64 changes, latest 30 ms after its time, 0 not taken`;
- the replay's own trace: game 1, the same score at all five ball ends (5,320 / 5,320 / 10,640 / 10,640 / 15,960)
  and game over at 15,960. The rig logged a sixth ball end (same score) just before game over;
- the check: "The replay's mode log has all 2 of the machine's lines, then 2 more from 71.4 s into the game. The
  scores match at every ball's end. The machine logged 5 ball ends, the replay 6." (the start film, picked at random,
  was intro4 on one and intro6 on the other; it and the frame rate are not compared).

Not yet proven on a real machine: David's machine needs the new runtime, a game, and Grab logs.

## Live logs (PAD-1807)

2026-12-02, the same recording on rig 1 from the branch, a watcher running the card's own live view every 2 s: the
copied log grew from 7,079 to 8,030 bytes over the game; `shift` put the machine game's start 13 ms from where the
replay's own trace says it started. The view showed nothing to compare, then the replay's first line (14.2 s, a tilt
warning the machine only logged at 43 s), then the two matching at 2 lines from 47.8 s, then the replay's extra lines
from 71.5 s, as the end check says. A difference younger than 1.5 s is not called a parting yet (`LIVE_SETTLE_MS`).

## Jersey Jack (PAD-1805)

| Part | Where | What |
|---|---|---|
| Recorder | `tools/jjp_emu/jjp_trace.c` (in jjpmodes.c) | A thread of the runtime samples every `switch_table` entry's live byte (+62) every 2 ms and the game's getters (`jjpe_state_get`, `game_flow_get_ball_in_play`, player up, scores). Same lines as Spike 2 plus `[swmap]`. `/jjpe/temp/pad_input_trace.log`. |
| Grab logs | `core/machine_care.py` | Takes the trace (the `/jjpe/temp/*.log*` glob), the mode card's build.json, padmode.txt and `perm.tar`. |
| Converter | `core/machine_replay.py` | `read_logs` knows a JJP zip by its `jjpe/` names; `jjp_iso_candidates`, `build_jjp_recording` (run.json, perm/, switches.log, machine_mode.log). |
| Rig | `tools/jjp_emu/jjpreplayrun.sh`, `jjpreplay.py`, `run_game.sh` (`JJP_PERM_SEED`) | Boot hidden and muted with the machine's perm, wait for attract, lay the switches down, drop coins, feed in real time, put the rig's perm back. |
| App | `webui/emulate_jjp_replay.py`, `static/js/tabs/emulate_jjp.js` | Emulate tab (Jersey Jack), card "Replay a machine game": zip, game, ISO, Start replay, Stop, then the two mode logs side by side. |

Why sampling and not a hook: the game's code is Sentinel-encrypted, so its input read cannot be patched; the
Switch objects' live byte is what the board reported (296 switches compared against the rig's input frame, all in
`SwitchShm.set_switch`'s sense with no inverted set). Why 1x only: the JJP game runs at the PC's clock; the rig has
no game clock to speed up or pause.

Proven on the rig, 2026-12-02: a real 3-ball Wonka 03.03 game recorded with the runtime's recorder, packed as Grab
logs packs it, and replayed through the card to its game over: 25,760 against the machine's 25,780, ball 1 the same,
13 of 15 game events the same. That run set three rules: a ball is in play only with the flag set AND the game in its
ball-in-play state (Wonka keeps the flag from the first ball to the last); attract is the state the game's attract
hook names, never the 25 s boot state; the feeder waits 30 s in attract (Wonka takes no coins sooner) and up to
4 min for the game over (match and high scores come first).

PAD-1816: a title with no mode files logged no game events (the installer stopped at "no modes to run"), so its
replay compared only the scores. With no modes the runtime now only watches: `watch_only` resolves the state, ball
and balls-in-play getters and finds the game's modes, and `per_frame` runs on each frame with no modes of ours, so
both sides log the same game-event lines. Logs from an older runtime say "only the scores are compared".

PAD-1829: a machine on a PAD mode stick from before v1.700.0 still logs only "no modes to run" for a title with no
modes. `old_jjp_runtime` reads that off the boot the game was played in; the card says so when the game is picked
(a note, the replay still runs), the recording keeps it (`machine.old_runtime` in run.json) and the report says the
machine's side is empty because the stick is old, and that writing the mode stick again brings the lines back.

PAD-1828: a replay can lose a press. PAD-1816's Wonka replay scored 10 less at ball 2 and 3,000 less at the end: the
machine's trace has the G(U)M standup (switch 71) pressed 409 ms at 73.49 s into ball 2, the replay's own trace has no
switch 71 at all, so the U was never lit and the GUM award of 3,000 went missing a ball later. Nothing else writes the
input frame in a hidden run; a stall of the feeder (its state and ctl files are on the Windows drive) or of the game
had put the press and its release back to back. `jjpreplay.feed` now holds a switch's next edge until the game has
read the frame since its last one (`READS_PER_EDGE`, the driver's read count over all boards) and it has kept its state
as long as on the machine (at most `HOLD_MAX_S`); the other switches go on in their time meanwhile, and the files are
handled by a side thread. The feeder ends with "fed N of N edges, latest X ms after its time; K held until the game had
read the one before".
