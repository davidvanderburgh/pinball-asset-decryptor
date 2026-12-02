# Replay a game played on a Spooky machine (PAD-1806)

Split from PAD-1786 (Stern Spike 2, `machine_game_replay_pad1786.md`): a game played on a Spooky machine with PAD's
modes on it, played again on the emulator rig, with a check of where the two games part.

## The pieces

| Piece | Where | What it does |
|---|---|---|
| Recorder | `tools/spooky_emu/modes/godot/pad_modes.gd` (input trace) | Same trace as Spike 2's (`[trace]` start / ball_end / over, `[swstate]`, `[sw]`), plus the start line's `, spooky godot` and the game's `[mode]` lines in the trace itself. Written to `/game/logs/pad_input_trace` every 2 s during a game and at each ball's end (`.1` keeps the game before). At game start the settings are copied to `/game/logs/pad_game_settings`: `/game/code/config`, `/game/audits`, `/game/game_settings` and the game's own `user://` `*.cfg` (Looney Tunes: `app_userdata/GDToons`). On by default; a file `no_input_trace` in the modes folder turns it off. |
| USB stick | the same pad_modes.gd | When a game ends, and only when a stick is mounted on `/game/media`, the trace, the mode log, the settings snapshot and `info.txt` (title, version, runtime) go to `/game/media/pad_logs`. That is the folder the game's own error log uses. |
| Converter | `pinball_decryptor/core/machine_replay.py` | `read_logs` takes the stick's `pad_logs` folder, its `info.txt`, its trace, or a zip of it. `card_candidates` finds the update. `build_recording` writes `run.json` (maker `spooky`, the update), `switches.log`, `machine_mode.log`, `nvram/game/...` (the `/game` settings), `nvram/user/<app>/...` (the user:// files) and `pad/` (the modes). |
| Rig | `tools/spooky_emu/spkreplayrun.sh`, `spkreplay.py`, `spkwarden.py` (`replay`, `rstate`, `rsw`) | A free rig (never rig 0). The slot's settings are replaced by the machine's. The update boots, and once PadModes has joined the game, the switches are fed at their game times. While replaying, the Warden moves no switch itself (trough, shooter lane, flipper strokes). Muted. Stop from outside stops the game and gives the rig back. |
| App | `pinball_decryptor/webui/emulate_replay.py` (`SpookyMachineReplayMixin`), `static/js/tabs/emulate_mreplay.js` | The "Replay a machine game" card on the Emulate Spooky tab (now one module shared with the Stern Emulate tab). Pick USB stick logs, a game, the update; Start replay, Pause, Stop. Then the two mode logs side by side and the scores at each ball's end. |

## Facts that shaped it

- A Spooky game runs at its own speed (a real engine clock, no shim time), so a replay has no speeds and no jump.
- pinHeck games (Jetsons, Domino's, Rob Zombie) have nowhere to keep a file, so they cannot record. P-ROC and
  Unity runtimes do not record yet.
- A Spooky machine has no network for Grab logs. The game already writes its error log to the USB stick, so the
  trace goes there too.
- Looney Tunes keeps its settings and audits in Godot's `user://` (`~/.local/share/godot/app_userdata/GDToons`), not
  under `/game`. On the rig that is the slot's `home/`.
- The trace is flushed every 2 s: a game killed mid-ball, or a machine switched off, keeps all but the last 2 s.
- The settings are the ones the game started with (the snapshot), not the ones after it ended.
- The modes are the Modes tab's last Try it of the same title when there is one. Otherwise PAD's runtime goes in
  alone, still recording the replay's game for the check.

## Proof (2026-12-02, Looney Tunes 2025.10.08 on the rig)

- Recorded a three-ball game on rig 2 with the runtime and two modes (`rigrun.sh --switches`): the trace held the
  start, 100 switch changes, three ball ends and the game over (3,910,230). The stick folder held the trace, the
  mode log, `info.txt` and the eight GDToons `.cfg` files.
- Converted it with `machine_replay` and replayed it with `spkreplayrun.sh` on rig 1: 99 changes fed, the latest 1 ms
  after its time, none refused. The check said: "The replay's mode log matches the machine's, all 18 lines. The
  scores match at every ball's end."

Not yet proven on a real machine: David's machine needs the new runtime, a game, and the stick.
