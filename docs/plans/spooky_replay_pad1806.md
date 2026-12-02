# Replay a game played on a Spooky machine (PAD-1806)

Split from PAD-1786 (Stern Spike 2, `machine_game_replay_pad1786.md`): a game played on a Spooky machine with PAD's
modes on it, played again on the emulator rig, with a check of where the two games part.

## The pieces

| Piece | Where | What it does |
|---|---|---|
| Recorder | `tools/spooky_emu/modes/godot/pad_modes.gd` (input trace) | Same trace as Spike 2's (`[trace]` start / ball_end / over, `[swstate]`, `[sw]`), plus the start line's `, spooky godot` and the game's `[mode]` lines in the trace itself. Written to `/game/logs/pad_input_trace` every 2 s during a game and at each ball's end (`.1` keeps the game before). At game start the settings are copied to `/game/logs/pad_game_settings`: `/game/code/config`, `/game/audits`, `/game/game_settings` and the game's own `user://` `*.cfg` (Looney Tunes: `app_userdata/GDToons`). On by default; a file `no_input_trace` in the modes folder turns it off. Rick and Morty and Alice Cooper: `tools/spooky_emu/modes/proc/padmodes_proc.py` writes the same trace (`, spooky proc`). It notes every contact change the board reports (its `get_events`, before the game hears it), so the numbers are the P-ROC's own. Its settings snapshot is the game's `config/game_user_*.yaml`, kept by their path under `/game`. |
| USB stick | the same pad_modes.gd | When a game ends (either runtime), and only when a stick is mounted on `/game/media`, the trace, the mode log, the settings snapshot and `info.txt` (title, version, runtime) go to `/game/media/pad_logs`. That is the folder the game's own error log uses. |
| Converter | `pinball_decryptor/core/machine_replay.py` | `read_logs` takes the stick's `pad_logs` folder, its `info.txt`, its trace, or a zip of it. `card_candidates` finds the update. `build_recording` writes `run.json` (maker `spooky`, the update), `switches.log`, `machine_mode.log`, `nvram/game/...` (the `/game` settings), `nvram/user/<app>/...` (the user:// files; a P-ROC game's `settings/game/<path>` goes to `nvram/game/<path>`) and `pad/` (the modes). |
| Rig | `tools/spooky_emu/spkreplayrun.sh`, `spkreplay.py`, `spkwarden.py` (`replay`, `rstate`, `rsw`) | A free rig (never rig 0). The slot's settings are replaced by the machine's. The update boots, and once PadModes has joined the game, the switches are fed at their game times. While replaying, the Warden moves no switch itself (trough, shooter lane, flipper strokes). Muted. Rick and Morty and Alice Cooper boot on the P-ROC rig (`proc/`): `run_game.sh` copies the settings in after it lays out `/game` (`SPK_GAME_SETTINGS`), and `tools/proc_emu/prochw.py` has the same `replay` / `rstate` / `rsw`, reached through `proc/sppctl.py --serve`. While replaying, its ball model ejects and launches nothing. Stop from outside stops the game and gives the rig back. A change the machine's game made itself (the trough opening as it saves a ball) waits, at most 4 s, until the replayed game logs the same game event: the runtimes write game events to the trace at once, and spkreplay reads the replayed game's trace (`--game-trace`). |
| App | `pinball_decryptor/webui/emulate_replay.py` (`SpookyMachineReplayMixin`), `static/js/tabs/emulate_mreplay.js` | The "Replay a machine game" card on the Emulate Spooky tab (now one module shared with the Stern Emulate tab). Pick USB stick logs, a game, the update; Start replay, Pause, Stop. Then the two mode logs side by side and the scores at each ball's end. |

## Facts that shaped it

- A Spooky game runs at its own speed (a real engine clock, no shim time), so a replay has no speeds and no jump.
- pinHeck games (Jetsons, Domino's, Rob Zombie) have nowhere to keep a file, so they cannot record. Unity
  runtimes do not record yet.
- A Spooky machine has no network for Grab logs. The game already writes its error log to the USB stick, so the
  trace goes there too.
- Looney Tunes keeps its settings and audits in Godot's `user://` (`~/.local/share/godot/app_userdata/GDToons`), not
  under `/game`. On the rig that is the slot's `home/`.
- The trace is flushed every 2 s: a game killed mid-ball, or a machine switched off, keeps all but the last 2 s.
  Game events (`game event ball_saved`) are written at once.
- Fed on the record's clock alone, Rick and Morty's ball 3 went wrong twice. On the machine the game saved the ball
  and fired the trough, and switch 55 opened 7 ms later. On the rig the record opened it before the game had made the
  same choice, so the game never saved the ball and never ended it. Hence the wait for the game's own events.
- Whether a callout gets its turn on the game's voice channel is sound timing. The check skips the "callout ...
  played" and "never played" lines; the mode's request to play it is still compared.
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

## Proof (2026-12-02, Rick and Morty 2022.09.02 on the P-ROC rig)

- Recorded a three-ball game on rig 2 with the runtime and two modes: 123 switch changes, the board's closed
  switches at the start (cabinet, trough 52-55), three ball ends, the game over (15,077,601), 120 mode lines and the
  four `game_user_*.yaml` settings files. The stick copy, run against a scratch mount, held the trace, the mode log,
  the settings and `info.txt`.
- Converted it and replayed it on rig 2: 121 changes fed, none refused. The replay's own trace ended each ball and
  the game at the machine's scores. The check said: "The replay's mode log matches the machine's, all 108 lines.
  The scores match at every ball's end."
- Alice Cooper runs the same code (folder `code`, key `ac`) but has not been replayed on the rig yet.

Not yet proven on a real machine: David's machine needs the new runtime, a game, and the stick.
