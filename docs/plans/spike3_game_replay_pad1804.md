# Replay a game played on a Spike 3 machine (PAD-1804)

PAD-1786 recorded and replayed games from Stern Spike 2 machines. This does the same for Spike 3: the mode runtime
records the game, Grab logs brings it back, and the Emulate tab's "Replay a machine game" card plays it again on a
Spike 3 rig and compares the two.

## The pieces

| Piece | Where | What changed |
|---|---|---|
| Recorder | `tools/spike2_emu/modes/sdk/pad_mode_runtime.c` (`PM_A64`) | The input trace is on for Spike 3 too. Every edge from the game's switch handler, the switches closed at the start (`[swstate]`, the trough included), and a `[swmap]` line at the start, at each ball's end and at the game's end: `id:board.bit` for each switch the game has seen. The rig sets switches by board and bit, and the board.bit matches the bridge's `switches.json` [node, idx] exactly. |
| Grab logs | `pinball_decryptor/core/machine_care.py` | The mode files list (`padmode.txt`) and the status's "pad modes" line also look in `/games/pad/padmode`, Spike 3's mode folder. `/dump` is a link to `/connectivity/dump` on Spike 3, so the trace and mode log paths already worked. |
| Converter | `pinball_decryptor/core/machine_replay.py` | `platform_of`: a trace with `[swmap]` is a Spike 3 game. `run.json` gets `platform`. A Spike 3 recording also keeps the machine's own `nvram/nv.tar`. The check skips the start-of-game lines' "before" state (the last game's score), which comes from settings grabbed after the game. |
| Rig | `tools/spike3_emu/s3replay.sh`, `s3replay.py` | s3replay.sh: a free slot, the machine's settings unpacked from the tar as root, the modes staged, `s3run.sh --bus --bridge` with the ball model off. Waits for attract, leaves Guided Setup (autoguide) and the first-boot GAME SETUP screen (held Start, `s3press.py gamesetup`), then says go. s3replay.py holds the start state and writes each edge into `nodesw` / `spi.in` at its time. Pause, stop, speed and jump all work: PAD-2151's s3speed.so runs the game's clock at the replay's speed (docs/plans/spike3_replay_speed_pad2151.md). |
| App | `pinball_decryptor/webui/emulate_replay.py`, `static/js/tabs/emulate.js` | The card shows in the Spike 3 era too. A Spike 3 game runs `s3replay.sh`, stages the 64-bit runtime and the Spike 3 port, and since PAD-2151 the card shows the same speed buttons and jump as for Spike 2. |

## Facts that shaped it

- Spike 3's settings files carry modes the machine gives them (records `4040`, checksums `750`, root's). A copy that
  went through Windows loses them. The tar is unpacked as root so the files stay as the machine wrote them.
- star_wars_elg 1.10 shows a first-boot GAME SETUP screen ("set volume", "connect your game") on a fresh rig slot,
  even with the machine's settings in place. Only a held Start leaves it. The recording's own held Start was more
  than 2 s before the game, so the replay does not feed it. s3replay.sh spots the screen by its title's fingerprint
  and holds Start itself, while the feeder keeps its hands off the switches (`--hands`).
- PAD-1810: every title's newest build booted on an empty slot: only star_wars_elg 1.10 shows GAME SETUP; the other
  seven (Fallout, Pokemon LE/Pro, Star Wars 2025 LE/Pro, Transformers, Walking Dead) show Guided Setup, which
  autoguide walks. In case a later title letters the heading another way, the screen is also known by its layout
  (the white line down the middle and the QR code right of it): 14 of 14 ELG frames, 0 of 270 other first-boot
  frames, and ELG's frame with its title blanked or swapped still counts.
- The feeder runs on the wall clock: the Spike 3 rig has no switch block on the game's clock. Every change landed
  within 1 ms of its time.

## Proof

2026-12-02, Star Wars ELG 1.10, PAD's 64-bit runtime, the Spike 3 port and a test mode. The "machine" was rig 6: a
one-player game of 3 min 26 s (94 switch changes), recorded by the runtime and packed as Grab logs packs a machine's
zip (the trace, mode.log, `nv.tar` of the slot's `/data/nv`). `machine_replay.build_recording` made the recording.
`s3replay.sh` replayed it on a rig of its own, hidden and muted:

- run 1: every change fed on time, but the game sat on GAME SETUP (the settings' file modes were lost);
- run 2: the settings unpacked from the tar, GAME SETUP still up (it needs a held Start);
- run 3: "left the first boot's GAME SETUP screen by a held Start"; `replay: done, 94 changes, latest 0 ms after
  its time, 0 with no board.bit`. The replay's own trace: ball ends at 39,510 / 98,520 / 172,530 and game over at
  182,030, the machine's exactly. The check: "The replay's mode log matches the machine's, all 5 lines. The scores
  match at every ball's end."

Not yet proven on a real Spike 3 machine: it needs the new runtime, a game, and Grab logs.
