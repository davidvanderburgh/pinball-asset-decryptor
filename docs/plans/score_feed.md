# Score feed (PAD-1204)

C0untDeM0net (Pinside, post #482): "a high score display external from the games running on a TV ... capture the end
game scores and user info if logged in, then push them to an external server separate from IC".

## What was built

- **Play options tab > Score feed** (`webui/tabs/playopts.py`, `playopts.js`; state and `set_score_feed` on the Modes service): a tick, an address box and the API contract, kept in
  the project sidecar as `score_feed: {"on", "url"}` (`plugins/stern/score_feed.py`). The address is checked there:
  `http://`, an IPv4 address, optional port and path.
- **The build** (`engine._feed_for_build`, `mode_write.feed_plan` / `feed_into`): `scorefeed.cfg` beside the runtime
  on p2, with the address, the card's name and, when `coop_play.insider_users` finds them, the game's Insider login
  tables. A card with nothing else is a plan of its own and keeps Insider Connected.
- **The runtime** (`pad_mode_runtime.c`, "the score feed"): at each game's end, one JSON POST (players, final scores,
  each logged-in player's Insider user id). Full description: `tools/spike2_emu/modes/sdk/MODE_SDK.md`, "The score
  feed (PAD-1204)".

## Choices

- **Plain HTTP POST of JSON** to the owner's own address. The reporter wants "an external server"; a POST is what
  any small web server, Node-RED or Home Assistant webhook takes without code of ours. UDP would need a listener
  written for it; TLS has no library in the runtime.
- **An IP address, no names.** The runtime may not block or start threads (SDK rules 1-2, enforced by
  `build_mode.sh`), and a name lookup blocks. The send itself is a non-blocking state machine on the game's tick.
- **Insider user ids and initials.** The machine holds each logged-in player's 16-byte account id (PAD-1108 found the
  tables), the same every game. PAD-2827 (Jim-Beam) added their initials as `names`, as Spike 1 and the other makers
  send them: the game keeps a record of each logged-in user in memory, initials included, filled in at the login
  (`coop_play.insider_initials` finds the field). A name typed on the phone page wins. The username is not sent.
- **One report per game, at its end**, not the high-score table: the owner's server keeps its own board from them.

## Proof

Emulator (rig kit `C:\tmp\PAD-1204\rig`), see MODE_SDK.md: Godzilla LE 1.16 (game_over port: post, server down
retried and dropped with the game playing on, post again; marker logins read back), Elvira 3 1.13 (a port with no
game_over). Tests: `tests/test_pad1204_score_feed.py`.

## The game's type (PAD-1344)

C0untDeM0net (Discord): "the scores for the mini games started from the game selection menu, like 'the shark is
broken' on jaws, are indistinguishable from standard games". Each report now carries `game_type` (`standard`,
`challenge`, `competition`, `tournament`, `head_to_head`, `team`, `cooperation`) and `challenge` (the challenge's
name), read by the runtime while the game runs from the flags the start menu's entries set and the port's Challenge
list (PAD-615/619: a challenge's flag, or the GamePlayModes index). `scorefeed.cfg` gains `type <flag> <name>` lines
off the card's flag names (`score_feed.type_lines`), so a port with no Challenge list still tells a challenge game
(unnamed). A TIMED GAME (PAD-2778) is `timed` and adds `minutes`. Jaws' menu also has Cooperation and Team Play, with flags of their own: they are types too, not standard.
Details: MODE_SDK.md "The score feed". Tests: `tests/test_pad1204_score_feed.py` (the JSON, the type rule, the type
lines). Emulator: Jaws Premium/LE 1.02 (kit `C:\tmp\PAD-1344\rig`).

## Play options tab (David's follow-ups)

- "users see the banner at the top and assume they lose IC access": the options that change no score (Handicap per
  player, Prolonged Competition, Score feed, Inactivity pauses timers) left the Modes tab for a **Play options** tab
  (Make group, after Defaults) that says Insider Connected keeps working; the Modes banner names that tab. Co-op play,
  which holds the reports back, stays on the Modes tab. The tab is a view over the Modes service's state and actions
  (`tabs/playopts.py` asks it to publish them), so the handicap Levels dialog and the options' tests are unchanged.
- "I'd like to see the sample API contract for the scores API": the Score feed card's **What your server receives**
  shows the request as sent to the typed address, the body laid out, every field with its type, and the answer the
  machine expects (`score_feed.contract()`; a test checks its keys against the runtime's `feed_json`).

## Live events during a game (PAD-1575)

David (2026-11-25, from a list of ideas: "Do 9 too"): a live event feed for streaming - score, ball and mode events to
an OBS overlay or a second screen, for tournaments and home streamers.

- **The tab**: the Score feed card gets **Also during the game** under the address (the sidecar's `score_feed.live`,
  kept when the address or the feed's own tick changes; off by default), and once ticked **Save the sample
  overlay...**. The API contract gains the live events: each event, a sample body, its fields, the answer.
- **The build**: `scorefeed.cfg` gains `live` and `players <player> <count>` (`score_feed.players_line`, co-op's
  finder). A card in an online co-op campaign posts its reports to the campaign's server and sends no live events.
- **The runtime**: MODE_SDK.md "Live events during a game".
- **The sample overlay**: `tools/spike2_emu/modes/sdk/examples/score_feed_overlay/` (ships with the SDK on every
  platform).

### Choices

- **One POST per event, the same address and format as the report.** Any server that takes the report takes these;
  `event` tells them apart. A stream (a socket held open, server-sent events) would need the machine to keep a
  connection and a server written for it; a post a second at most, on the owner's network, costs nothing.
- **Every event carries the whole state**, so an overlay that missed some still shows the game right.
- **Dropped, never retried.** A late score is worth nothing to an overlay, and the machine must never wait: one try,
  then the next ones wait 5 s; the report at a game's end keeps its own three tries.
- **The game's own modes** are followed where the runtime already hooks their starts (a card with modes); a card of
  only the feed hooks nothing more of the game's code for this, and reports multiballs and bonus off the port's events.

### Proof

Emulator, Godzilla LE 1.16 (kit `C:\tmp\PAD-1575`: `build.sh` stages the runtime with two rig instruments,
`livejob.sh` the rigbatch job; the stub server is the sample overlay server itself, on 127.0.0.1): MODE_SDK.md
"Live events during a game", Proof. Two earlier runs found what the final one shows fixed: a ball's end named the next
player (read on the tick after the bus call; now kept from the call), the last ball's end came after game_end (the
bus's waiting events now go before it), the report could reach the server before game_end (it now waits up to 3 s
for the live events queued before it), and the players count waited for player 2's first ball (now the game's own
count byte). Spike 3 carries the same code (prebuilt/mode64.so) and cfg; it was not run on the Spike 3 emulator.

## Every Spike 2 build (PAD-1389)

David: "I don't see it in the play options tab anymore for King Kong at least. we need to add it to all spike 2 games."
Every shipped port already carries what the feed needs (`score_feed.port_ok`: 76 of 78 profiles). The two that did
not were ports the app DERIVED for builds it ships none for: King Kong LE 1.00 (the newest, from Stern after 0.97)
and 0.93. King Kong LE 1.00's event bus has one more id (it ends at 208; every newest shipped reference's at 207):
from 0xb6 up every id moved by one, and the deriver dropped every numbered event of a reference whose bus differs,
`game_start` and `ball_start` with them. No `game_start`, no Score feed (and no Prolonged Competition, which starts on
the ball's start).

The fix is in the deriver, not the feed: `portgen` (REVISION 11) keeps a reference's events on a bus that differs, each
at the target's own id, read off the **event map** (`ports/recipes/eventbus-207.busmap.gz`, built by `port_tool.py
busmap <program>` from Godzilla LE 1.16): a ladder for each of the 141 handlers on that build's bus. The target's own
subscriptions say which id each located handler sits on; `fit_bus_offsets` fits the ids' moves (never going back:
ids are added or taken out, not shuffled) to those votes, so a stray ladder hit costs one vote, and an id is mapped
only where the agreeing ids below and above moved alike (KK 1.00: 0xad-0xb5, around the new id, are left out; tilt
0xc6 -> 0xc7, tilt_warning 0xc8 -> 0xc9). The end of ball's bus fallback (`via_bus`) reads its id the same way. The
derived port's key carries the map's SHA-1, so a new map re-derives.

Proof: emulator, the stock King Kong LE 1.00 card with the runtime, the re-derived port and `scorefeed.cfg`
(`C:\tmp\PAD-1389\feedjob.sh`, a stand-in server on 127.0.0.1): armed "bus 0x4d game, 0x25 ball", a game played
to its end (slingshots and an inlane hit, the saver waited out, three drains), "game 1 over (play stopped with no new
ball) - 1 player(s): 383880", posted (HTTP 200) and received. Tests: `tests/test_pad1389_event_map.py`.

## Jersey Jack games (PAD-2101)

sandro on Pinside: "Will the Score Feed features be coming to other platforms? ... I'm most interested in JJP
machines!"  A JJP game now posts the same report and the same live events, field for field, so one server, the
Network tab's API contract and the sample overlay serve Stern and JJP games alike (`insider` is always null: JJP has
no player logins; there are no mode/tilt live events).

* **App** - `plugins/jjp/score_feed.py`. A JJP title has no project: the feed is kept in the title's mode folder
  (`custom_modes.title_dir(label)/scorefeed.cfg`: `feed <url>`, `title`, `port`, `live`, `off`), so it is per game
  and goes to the machine with that game's modes (`mkjjpmodes.folder_files`): the install ISO, the modes stick, or
  Send to machine. A folder with only the feed in it still gets the runtime (the stick and Try it no longer insist
  on a mode when the feed is on). The Network tab shows the Score feed box for the selected JJP card
  (`modes._publish_feed_title`, `feed_modes` in the JS gate); no Online co-op there.
* **Which titles** - every title whose port report found `HookGameStart_` and `HookBallStart_`; not Avatar 1.03
  (found neither) nor the newer engine's Harry Potter and Sonic.
* **Machine** - `tools/jjp_emu/jjp_feed.c`, included by `jjpmodes.c` and armed by its installer before the
  no-modes early return. Hooks: `HookGameStart_` (required), `HookBallStart_`, `HookBallEndFinish_`, `HookScore_`,
  `HookDiagStart_`, `HookAttractModeStart_`. The game's end is its attract hook after a game start; a title without
  that list falls back to a thread that sees the state go back to the attract state with no ball in play. Scores are
  read at every score/ball hook and kept as the highest seen, so a game that zeroes them before attract still
  reports. A game left for the service menu, or started over before its last ball ended, is not reported. Sending is
  Stern's: a thread, non-blocking HTTP/1.0 POST to an IPv4 address; reports 3 tries 10 s apart (5 s timeout),
  live events one try within 1.5 s and a 5 s hold after a miss.
* **Tests** - `tests/test_pad2101_jjp_score_feed.py`; the C part through `tests/jjp_feed_harness.c` (a fake game
  driving the hooks, against a real listener; Linux + gcc).

* **Proof (rig)** - Guns N' Roses v03.03 on the JJP rig with GNR's key, a modes folder holding only
  `scorefeed.cfg`, a listener at 127.0.0.1: two games played by hand, 82 posts all taken (204), no drops. Each
  game's report came when the game went back to attract (its attract hook), with game_number 1 and 2 and the same
  scores as each ball_end/game_end before it (70963, 52488).
## Spooky games (PAD-2101)

The same post asked about Spooky ("There seems to be some GitHub code for Spooky games"). A Spooky game's update
gets it the JJP way: kept in the title's mode folder, the shared code in `plugins/mode_feed.py`
(`plugins/spooky/score_feed.py` holds Spooky's words and sample), shipped in the update's `pad/modes/` by
`mkspkmodes.pad_files` (a folder with only the feed in it passes the check and still gets the runtime). The Network
tab picks the title from the selected update (`modes._title_feed`).

* **Which titles** - the Unity (Scooby-Doo, Beetlejuice, Texas Chainsaw, Evil Dead, Halloween, Ultraman), Godot
  (Looney Tunes, Legends of Tera) and P-ROC (Rick and Morty, Alice Cooper) ones. The pinHeck ones (Jetsons,
  Domino's, Rob Zombie) are refused: their game runs on the board's PIC32, with no network connection.
* **Machine** - each engine's mode runtime, on the game events its input trace already uses: Unity `Feed` in
  `PadModes.cs` (`OnNewGame`, `OnBallStart`, `OnBallEnd`, `OnGameEnd`, the frame poll; only the player up's score
  can be read, so each player's highest seen is kept; a start-hold challenge game reports `game_type` "challenge"),
  Godot `_feed_*` in `pad_modes.gd` (`Game.game_started` / `ball_started` / `ball_ending` / `game_ended`, the
  scores read each frame as the game empties its players before `game_ended`; an HTTPRequest of its own) and P-ROC
  `Feed` in `padmodes_proc.py` (`evt_game_starting` ... `evt_game_ending`, `mode_tick`; a thread, Python 2.7).
  Each joins whether or not there are modes, and sends as Stern's and JJP's do.
* **Tests** - `tests/test_pad2101_spooky_score_feed.py`: the app side, the update carrying the file, the P-ROC
  feed end to end against a real listener (two players, live events, a restart, a server that is down, off and
  unusable addresses), and the Godot and Unity messages field for field against the contract.
* **Proof (rig)** - one game each, three balls drained, listener at 127.0.0.1 (in the game's own network for
  P-ROC, which netns.sh gives one): Scooby-Doo 2025.12.01.09 (Unity) 17 live events and the report, 90000;
  Looney Tunes 2025.10.08 (Godot) 22 events and the report, 5180; Rick and Morty 2022.09.02 (P-ROC) 8 events and
  the report, 0 - the game's own match screen shows 00 too (the inlane pulses score nothing there; the P-ROC
  reader's non-zero scores are the test's two-player game). With no server, P-ROC logged 3 tries 10 s apart and
  DROPPED. All six Unity PadModes.dll rebuilt with mcs against each title's own Managed/. padmodes_proc.py was
  also run under the game's Python 2.7 against a listener (all events and the report).

## Alice's Adventures in Wonderland (PAD-2755)

Her modes run from a C library loaded into the game (`plugins/dp/padrules_aaiw.c`), and `plugins/dp/aaiw_feed.h` puts the
Jersey Jack sender (`tools/jjp_emu/jjp_feed.c`) inside it: scores, live events, mode results, mode boards, the week's
challenge and room lights. `alice.py` writes `/opt/pad_feed/scorefeed.cfg` with every library, as `off` when the feed is
off, since her update never deletes a file. The feed alone is reason enough for the library. Her system brings up a cabled
network by itself (`S41dhcpcd`, r8169). The players' names go out with the scores and are not drawn or spoken. Chat votes are not
taken: nothing starts a mode or an award from outside the game.

## PAD-2633: every maker's live feed names the modes

Every live sender now also posts `mode_start` / `mode_end` (`mode`, `kind` "card") for the modes added with the app, not the
game's own. Each compares the running modes with its last look; a mode carried between balls shows none while it waits, and
whatever still runs is ended before `game_end`. A score held back by the 500 ms gap is sent as soon as the gap is over.
Proof: `tests/test_pad2633_mode_events.py`, and on the emulators `scripts/proof_pad2633_server.py` (`--table` prints the delays).

## PAD-2686: the moments on the TV and stream pages, every maker

The pages (PAD-2657) read only the posts, so every maker with a Score feed has the moments. `game_number` counts from 1 each time
a machine is turned on, on every maker: never take the same number for the same game, compare the scores too.
Proof: `tests/test_pad2686_moments_every_maker.py` runs each maker's sender through two power-ups, and
`scripts/proof_pad2686_rig.sh` does it with Houdini on the emulator (kept in `tests/data/pad2686_houdini.json`).

## PAD-2718: how a mode's run went

The Spike 2 and 3 runtime posts `mode_result` when a run of one of the card's own modes is over: `mode`, `kind` "card", `player` (whose
run it was), `won` and `points`. It comes just before that run's `mode_end`, from `pm_board_result()`, with or without an online board.
PAD-2750: every other maker's feed sends it too, for the modes PAD put in the game: `jjp_feed.c` `feed_live_result` (JJP, PB; CGC takes
its runs from `struct pad_votes`), `pad_modes.gd` `_feed_result`, `padmodes_proc.py` `Feed.result`, `PadModes.cs` `Feed.Result`, and
`s1_scorefeed.h` `feed_live_ended` (Spike 1, `kind` "mode" as in its other mode events). None in a practice game, whose runs are nobody's.
A run whose player has no name yet waits in `core/trophies.py` for the game's report, where the initials are.
A run the game's end stops has none in the feed. The flight recorder has every run: MARK 17 (`flight_record.mode_result`), and MARK 18
with the game's type. `core/trophies.py` reads both ways and counts a run it hears of twice once.
Proof: `tests/test_pad2718_trophies.py`, `tests/test_pad1575_live_feed.py`, and `scripts/proof_pad2718_rig.py` plays
a two-player game on the emulator (Godzilla LE 1.17).

## PAD-2822: "Send scores?" on Stern SAM

The initials tick puts in a second program, `tools/sam_feed/sam_ask.c`, in a gap of its own (Family Guy has no gap for both).
The question is drawn on the game's initials page: the page's entry in the game's page table is replaced, and the program
jumps on to the game's own page when no question is up. The music is the event the game posts for its high scores. In some
games the "type your initials" event is only a spoken line, and the tune starts two events before it: the program reads the
listener at the time to tell. Wheel of Fortune has neither, so `sam_ask_tune.bin` plays one of its tunes by number.
No, or 20 seconds without an answer, sends no `player_score` and no report. Live events are not held back.
