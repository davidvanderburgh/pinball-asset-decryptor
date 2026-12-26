# Replay a game played on a Spooky machine (PAD-1806)

Split from PAD-1786 (Stern Spike 2, `machine_game_replay_pad1786.md`): a game played on a Spooky machine with PAD's
modes on it, played again on the emulator rig, with a check of where the two games part.

## The pieces

| Piece | Where | What it does |
|---|---|---|
| Recorder | `tools/spooky_emu/modes/godot/pad_modes.gd` (input trace) | Same trace as Spike 2's (`[trace]` start / ball_end / over, `[swstate]`, `[sw]`), plus the start line's `, spooky godot` and the game's `[mode]` lines in the trace itself. Written to `/game/logs/pad_input_trace` every 2 s during a game and at each ball's end (`.1` keeps the game before). At game start the settings are copied to `/game/logs/pad_game_settings`: `/game/code/config`, `/game/audits`, `/game/game_settings` and the game's own `user://` `*.cfg` (Looney Tunes: `app_userdata/GDToons`). On by default; a file `no_input_trace` in the modes folder turns it off. Rick and Morty and Alice Cooper: `tools/spooky_emu/modes/proc/padmodes_proc.py` writes the same trace (`, spooky proc`). It notes every contact change the board reports (its `get_events`, before the game hears it), so the numbers are the P-ROC's own. Its settings snapshot is the game's `config/game_user_*.yaml`, kept by their path under `/game`. The six Unity titles: `tools/spooky_emu/modes/unity/PadModes.cs` (class `Trace`) writes it too (`, spooky unity`). It polls every switch the game reads once a frame (the board's own numbers and sense), and takes the game's start, ball ends and end from the runtime's hooks. Its settings snapshot is `/game/code/config`, `/game/audits`, `/game/game_settings` and the `*.json` / `*.config` files at the top of `/game`, each under 1 MB. |
| USB stick | the same pad_modes.gd | When a game ends (either runtime), and only when a stick is mounted on `/game/media`, the trace, the mode log, the settings snapshot and `info.txt` (title, version, runtime) go to `/game/media/pad_logs`. That is the folder the game's own error log uses. |
| Converter | `pinball_decryptor/core/machine_replay.py` | `read_logs` takes the stick's `pad_logs` folder, its `info.txt`, its trace, or a zip of it. `card_candidates` finds the update. `build_recording` writes `run.json` (maker `spooky`, the update), `switches.log`, `machine_mode.log`, `nvram/game/...` (the `/game` settings), `nvram/user/<app>/...` (the user:// files; a P-ROC game's `settings/game/<path>` goes to `nvram/game/<path>`) and `pad/` (the modes). |
| Rig | `tools/spooky_emu/spkreplayrun.sh`, `spkreplay.py`, `spkwarden.py` (`replay`, `rstate`, `rsw`) | A free rig (never rig 0). The slot's settings are replaced by the machine's. The update boots, and once PadModes has joined the game, the switches are fed at their game times. While replaying, the Warden moves no switch itself (trough, shooter lane, flipper strokes). Muted. Rick and Morty and Alice Cooper boot on the P-ROC rig (`proc/`): `run_game.sh` copies the settings in after it lays out `/game` (`SPK_GAME_SETTINGS`), and `tools/proc_emu/prochw.py` has the same `replay` / `rstate` / `rsw`, reached through `proc/sppctl.py --serve`. While replaying, its ball model ejects and launches nothing. Stop from outside stops the game and gives the rig back. A change the machine's game made itself (the trough opening as it saves a ball) waits, at most 4 s, until the replayed game logs the same game event: the runtimes write game events to the trace at once, and spkreplay reads the replayed game's trace (`--game-trace`). |
| App | `pinball_decryptor/webui/emulate_replay.py` (`SpookyMachineReplayMixin`), `static/js/tabs/emulate_mreplay.js` | The "Replay a machine game" card on the Emulate Spooky tab (now one module shared with the Stern Emulate tab). Pick USB stick logs, a game, the update; Start replay, Pause, Stop. Then the two mode logs side by side and the scores at each ball's end. |

## Facts that shaped it

- A Spooky game runs at its own speed (a real engine clock, no shim time), so a replay had no speeds and no jump. Since PAD-2376 a replay runs on a clock of its own (`tools/replay/padspeed.c`), which gives it both.
- pinHeck games (Jetsons, Domino's, Rob Zombie) have nowhere to keep a file, so they cannot record.
- The changes of one moment go to the board together (`rsw` takes several pairs). Scooby-Doo counts its balls each
  frame, and a ball into the trough closes several switches in the same millisecond.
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
- Python's `random` is seeded at each game's start on the P-ROC titles, and the replay uses the record's seed.
  Without it Alice Cooper's spinner awards differ.
- Only the switches the record moves are set as the machine had them when the replay starts. A Unity game keeps
  its own idea of a switch nobody has touched since boot: Halloween's subway and scoop optos read closed in its
  trace and open on the board. Setting those fired a burst of scoop events, and the game ran a ball search instead
  of starting. (The P-ROC rig still sets every contact: its trace is the board's own.)
- Coins put in before the game's start are fed even when they are older than the 2 s lead-in, and they finish 3 s
  before it. Halloween is not on free play; without the coin it stays in attract, and it takes no Start while a
  coin is still counting in.
- A cabinet button (Start, launch, coin: group `Cabinet` in the rig's `switches.json`) is never treated as the
  game's doing. Halloween starts its game as Start is let go, and that release came 11 ms after the record's game
  start. Waiting for the replayed game to start held Start down, and no game began.
- The replay waits as long after boot as the machine's game had run before its first change (5 to 30 s), with the
  machine's switches already set.
- `valid_playfield` is the game answering a switch, never a cause to wait for, nor is any event logged up to 2 ms
  before a change. Scooby-Doo logs it 1 ms before the switch's line and Halloween up to a frame before; waited on,
  the switch was held back 4 s a ball (the replayed game can only log it once the switch comes).
- While a replay plays from the Emulate card, the replayed game's mode lines are copied to `mode.live.log` and the
  state's `shift` lines the two games' starts up (PAD-1807's live view). A line goes in less the time the replay
  has waited for the replayed game since its start, so it sits on the machine's clock. Scooby-Doo on the rig: no
  false parting in 355 half-second looks, 54 lines matching at the end.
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

## Proof (2026-12-02, Alice Cooper 1.1.0.5 on the P-ROC rig)

- Recorded a three-ball game on a free rig and replayed it: all 66 mode lines matched, and so did balls 1 and 2.
  Ball 3 came out 21,640 short. Alice Cooper draws its spinner awards from Python's `random`, so the same switches
  scored differently.
- The runtime now seeds `random` at each game's start and writes the number to the trace (`[rand] <ms> ms seed N`).
  `machine_replay` puts the record's number in the replay's mode folder (`replay_seed`), and the replayed game is
  seeded with it.
- Recorded again (seed 315011485) and replayed: "The replay's mode log matches the machine's, all 66 lines. The
  scores match at every ball's end." (2,966,840 / 5,878,820 / 9,290,800, game over 9,403,800.)

## Proof (2026-12-02, Scooby-Doo 2025.12.01.09 on the rig, Unity)

- Recorded a three-ball game on rig 1 with the runtime and two modes: 107 switch changes, three ball ends
  (1,935,800), 54 mode lines and `settings.json`. A first record also wrote the game over and its stick copy (the
  trace, the mode log, `settings.json` and `info.txt`), 4 ms of writing for the whole game.
- Converted it and replayed it on rig 1: 107 changes fed, the latest 3 ms after its time, none refused. The check
  said: "The replay's mode log matches the machine's, all 54 lines. The scores match at every ball's end."
- That first record pressed two switches by number that are trough switches on Scooby-Doo. Every ball, a trough
  switch opened with no ball leaving. On the machine the game then ended a "multiball" on ball 3, and in the replay
  it did not, with every switch change the same. A real machine cannot do that, so the record was made again by
  switch name.

## Proof (2026-12-02, Halloween 1.18.1 on the rig, Unity, not on free play)

- Recorded a three-ball game with a coin and Start (307,770), 20 mode lines and the stick copy.
- The first replays never started a game. The coin was dropped as old lead-in, then Start was held down waiting
  for the game, and then the scoop switches fired a ball search. Each is fixed above.
- Replayed: 49 changes fed, the latest 23 ms after its time, none refused. "The replay's mode log matches the
  machine's, all 20 lines. The scores match at every ball's end." Scooby-Doo and Alice Cooper were replayed again
  with the same replayer and still match.

Not yet proven on a real machine: David's machine needs the new runtime, a game, and the stick.
