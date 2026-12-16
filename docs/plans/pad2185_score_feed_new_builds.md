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

## Godzilla 1.17 mode support (2026-12-16, folded into this ticket)

What changed in 1.17: Stern removed adjustments 13 (AD_LAMP_TEST_BEHAVIOR) and 25 (AD_ACTION_BUTTON_SW_PRESENT), so
ids 14-24 moved down 1 and 26 on down 2; game events from 0x96 up +1; messages 1200-3000 +3; audits +30; game process
ids from 360 up +1. The menu still has three DEPRECATED spares (AD_FLASHER/LED/GI_MAX_BRIGHTNESS, now 33/31/29).

Shipped: `ports/godzilla_{le,pro}-1.17.port` and their recipes (LE 171 sites, Pro 167; port_words 0 problems). Built
by fill/fix/prune from 1.16; derive leaks pruned (spider_magnet_get, tower_post_get, orbit_post_get, spot_toy_get,
right_post_get, kickback_set, kickback_count); magnet_procs +1; the Pro port's missing GamePlayModes lines added
(game_play_modes 0x00782784, game_play_mode_at 8, challenge_mode_plain 1). Against 1.16 only the renumbered
coop_cache_168/173/176 entries differ. The LE stock mode table carried (stock_mode_tables.py), KNOWN_STOCK has the
1.17 cards, RULED has both (24 rules each), MODE_LIMITS.md has both rows.

Proven on the stock 1.17 cards (rigbatch, hidden, muted), each keyed in mode_project.py: check (LE 49 lines, Pro 42),
own game, multiball, ball save, scoop, shaker, mini-wizards, spare I/O, lights, all light shows (LE 10, Pro 12),
game mode place / done / with, stack, media (HUD + clip + screen), cabinet buttons 15/15, challenges (King of the
Monsters claimed and started, both), the Pro challenge menu frame, magnet (both), the LE Mechagodzilla magnet and
bridge, shield and building. Score feed: HTTP 200 on both (see Proof above).

Not keyed, on purpose: clip return (both builds have clip_play/clip_stop, so clip v1, which never arms a return, as
on 1.16) and coiljob (no `text <coil>_drive` lines on any Godzilla port; held coils are proven by the toy runs).

Finished in the next run (2026-12-16, all on the stock 1.17 cards, hidden, muted):
- Switch edges: the 1.17 ports had taken `value switch_edge_shots 0` from the November-framework donors' value block,
  so shots came from the two switch_hit sites, which never see the Right Scoop (53). 1.16 has no such line. Dropped it
  from both ports (recipes rebuilt, port_words clean). The Check this game run then matched 1.16 (LE 3 of 36, Pro 2 of
  30 switches one shot a press), and a toy mode scored the scoop three times on each. SWITCH_EDGE_PROVEN keyed.
- LE challenge menu frame: the two earlier misses were the rig at 4x. At --speed 1 chaljob picked PAD CHALLENGE.
  CHALLENGE_MENU_FRAME_PROVEN keyed.
- Battle slot: newbuild/rosterjob.sh claims all seven slots (the cursor's starting place varies and is not logged
  until it moves), lights a battle with both ramps twice, holds the scoop 2.5 s and presses Action. LE 1.16 (control),
  LE 1.17 and Pro 1.17 all passed: START (roster pick), then the pick ended as a WON battle. ROSTER_PROVEN keyed.
- Sounds in turn and MUSIC MODE / EDITION: newbuild/soundset.py rebuilds PAD-1555's sets through engine.write_overrides.
  turnjob: files 1 2 3 1 2 3, with the recording's tones in that order. musicjob: the setting walked and stored as 2,
  and the 500 Hz tone gave way to the mode 2 file's 1000 Hz. TURN_PROVEN and menu_settings.PROVEN keyed. The capture
  leaves out silence and these tones sit near the 0.005 floor, so turncheck/musiccheck's per-fire cut mis-read the
  first fires. The whole-recording order was read instead.
- picture_settings.PROVEN: not keyed. Picture settings are switched off for every title (picture_settings.OFFERED
  is False since PAD-575), so a key would offer nothing.
- The root-owned NVM generation on rig 1 makes musicjob's own copy fail (it still says "copied"). It was copied as
  root by hand.

The Godzilla toy proofs are newbuild/gztoyjob.sh (TOY=magnet, magnet6, mgmagnet, bridge, shield, building, building2), run through rigbatch like the other newbuild jobs.
