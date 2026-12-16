# PAD-2185: the Score feed on a build the app does not know yet (Godzilla 1.17)

sandro (Pinside, Dec 2026) could not add the Score feed to Godzilla 1.17. Stern had just released 1.17 (LE/Premium and
Pro), and the app shipped no port for it. The feed needs a port to see a game's end. Only the Modes tab's own card read
worked one out, and only while that tab was open with preview on (about 11 minutes the first time on this PC). So the
Network tab said "The app cannot tell which game this project is for", and Write left the feed off.

## The fix

- `TitleReadMixin.title_read_now` (webui/modes_reading.py) starts the Modes tab's card read for another tab, even with
  the Modes tab hidden. When the read ends, the Network tab is told (`NetworkTab.title_read_over`).
- The Network tab (`_online_missing` / `_read_new_build`) starts that read for a project whose build has no port. It
  says it is working the build out, with a progress bar, then shows the Score feed and Online co-op boxes. It says in
  plain words why when there is no card to read, the read failed, or no port came of it.
- Write (`engine._feed_for_build`) works the port out itself (`score_feed.derive_title`) when the feed is on and the
  app has no port for the build, rather than dropping the feed.

## Proof (2026-12-15)

- The port worked out on the PC for both 1.17 builds (port_derive.ensure_port, nothing missing) passed the full build
  check on the stock cards (`newbuild/checkjob.sh`, LE 155 s, Pro 149 s). That covered game start, ball start/end,
  bonus, tilt warning, tilt and game over.
- The score feed on both stock 1.17 cards, staged as Write puts it on, with the check hooks next to it: a full game
  played, `score feed: game 1 posted ... (HTTP 200)` with the 1.17 title and the final score (LE 42,152,500, Pro
  42,060,560).
- Shots: work/artifacts/PAD-2185 (before/after of the Network tab; the read runs with the Modes tab never opened).

## Why no 1.17 ports ship with this ticket

Shipping a port makes 1.17 Godzilla's latest build, and the latest build must carry what the 1.16 port carries (the
shipped-port invariant tests: backdrop, clip tick, rules, shows, magnet, shaker, the limits table). `newbuild/carry.py`
through a port_tool transfer from 1.16 placed only 4 of them. Still to place and prove on 1.17: the Ebirah rule
(awards, shield bit), the challenge menu frame and practice values (PAD-2004), more than 40 online co-op values
(objects, counters, overlay state), mini-wizards 2 and 3 (globals.py places them: LE shift -0x2cd70, Pro -0x239f8),
language_player, intro_state, game_play_modes, plunger_device (their neighbours disagree), the waiter calls, the
shield motor / building vtables, and the shaker and magnet proofs. That is a new-build run like PAD-1555's. Until
then a 1.17 card gets the port worked out on the PC, which is enough for the Score feed.
