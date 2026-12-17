# PAD-2137: co-op play and teams on JJP, Spooky and Pinball Brothers

David (Phase 2 of the cross-maker parity survey): Stern games get co-op play (plugins/stern/coop_play.py, PAD-1017):
2 to 4 players share one game, team games 2 VS 2 and 2 VS 1, co-op high score boards, and online co-op
(plugins/stern/online_coop.py, PAD-1479) over the score feed. JJP, Spooky and Pinball Brothers games should get the
same.

## What carries over, and what cannot

Stern's co-op rewrites each build's player change (a per-build port: `coop_player_change`, `coop_add_player`): the game
plays ONE player and the teammates take its balls in turn, so the game's own progress is the team's. JJP, Spooky and PB
have no such ports, and their game programs keep their rules in objects of their own per title. So, as PAD-2130 did
for handicap, co-op here changes **our custom modes and what we show and record**, never the game's own rules:

- The game is the game's own 2 to 4 player game. Its players already take one ball each in turn, the order Stern's
  co-op plays its teammates in.
- **Shared progress.** In a co-op game every player is one team; in a team game players 1 and 3 are team 1 and
  players 2 and 4 team 2 (three players: 1 and 3 against 2, Stern's 2 VS 1). What one player does toward one of our
  modes counts for their whole team: the game modes played toward a `start_all` start, a `start_score` reached
  (by the team's total), and a start earned by one teammate that comes due on another's ball.
- **The team's score** is the sum of its players' scores. It shows for 4 s at each ball's start.
- **Co-op records.** At a co-op game's end its team score goes against the best for that team size (2-, 3- and
  4-PLAYER CO-OP), kept in a file of our own beside the game's settings; the result shows in attract, "NEW RECORD"
  when it is one. A team game's end shows the winning team and both totals. The records page takes its turn in
  attract. The game's own high score reset clears them.
- **The score feed** reports a co-op game as `game_type` "cooperation" and a team game as "team" (Stern's words).

Left out, and why: Stern's characters, awards and ENHANCED styles hang off each Stern title's own rule objects
(PAD-1031); there is nothing like them to hang off on these games. Initials for a co-op record: JJP's own initials
entry is reachable (PAD-1992's tables) but Spooky's and PB's are not; for one rule on every maker a record is the
score alone.

## Keys (shared by all three makers' mode files)

- title.cfg `coop = off | on | coop | teams`: puts the Co-op Play setting on the machine, starting on Co-op (`on`,
  `coop`) or Teams. Off by default (no setting, every game as stock).
- mode `online = <when> <count> <n>[, <when> <count> <n> ...]`, when = start | shot | won | end (Stern's `online`
  line): adds to the game's online counts. won = the mode finished (its shots made, or its clock ran out on a mode
  with no shots to finish).
- scorefeed.cfg (beside the modes, plugins/mode_feed.py) grows Stern's `online <campaign>`, `team <name>`,
  `machine <name>`, `key <join key>` lines; the report then carries `campaign`, `team`, `machine`, `key` and
  `counts`, as Stern's does, so one campaign server (online_coop_server.py) takes every maker's games.

## The setting on the machine

Co-op Play: Off / Co-op / Teams, read at each game's start.

- **JJP**: a row on the CUSTOM CODE page (PAD-2019), under the HANDICAP heading's rows (key `coop`).
- **Spooky (Unity, Godot, P-ROC) and PB**: a row on our own page (PAD-2130: hold both flipper buttons 5 s in attract).
- **pinHeck**: no menu and no file system: it plays title.cfg's choice; no records (nowhere to keep them) and no
  feed (no network). The editor says so.

## Collisions with PAD-2131 to 2139

- JJP: one more CUSTOM CODE row, key `coop` (vf/adj/pad_coop). Records in /jjpe/perm/padmodes/coop.scores. No
  capability bit.
- Spooky and PB: one more row on the PAD-2130 page.

## Status

- [x] JJP runtime, checker, editor, Service menu row, MODES.md, tests, rig proof (Godfather 02.03: banner, co-op result and records, Teams result, feed "cooperation" and "team" with online counts)
- [x] Spooky Unity (Halloween 78), Godot (Looney), P-ROC (Rick and Morty), pinHeck (Domino's) - all rig proven; pinHeck keeps records in RAM and has no online co-op (no network on the machine)
- [x] Pinball Brothers (Queen rig proof)
- [x] Online co-op on the Network tab for JJP, Spooky and PB
- [x] After shots
