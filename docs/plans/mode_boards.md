# Mode boards (PAD-2293): one score board per shared custom mode

Owners who run the same custom mode can join one board. Each machine posts its runs of that mode, and the board ranks
the machines by their best run. It is off until an owner joins a board, and a card can be on up to 4.

## Decided

1. **The group runs its own server** (`python -m pinball_decryptor.mode_board_server --board <file>`), as online co-op
   does. The mode runtimes post plain http to an IPv4 address: they have no DNS and no TLS, so they cannot reach a
   hosted one, and PAD would have to police strangers' scores.
2. **What stops made-up scores:** each machine has its own key and signs every post with it, the server checks what it
   is sent, and the board's owner can remove a machine or clear its score. The limit, said on the card too: the owner
   of a machine has its key, so they can still send a made-up score **for that machine**. Nobody can post as another
   one. It is a board for people who invited each other.
3. **"The same mode" is a fingerprint of its rules** (`plugins/mode_boards.py`): the first 16 hex digits of a SHA-256 of
   every rule field. The name, pictures, sounds, colors and lights do not count, so copies already shared match. An
   edited copy does not. A new field counts as a rule until it is listed as cosmetic. The board's owner can let a
   second fingerprint in ("Count my copy too"): the same mode made for another model.
4. **One entry per machine:** its best run, with the player number.
5. **Not counted:** a player with a handicap, a changed custom mode difficulty, a co-op or teams game, a practice game.
   A competition game counts.

A standalone video mode has no board. A hand-written C mode has one when it calls `pm_board_result`.

## What a machine posts

At a game's end, one POST per board whose mode was played, apart from the score feed's report (which is unchanged, and
may be off). Header `X-PAD-Sign`: the hex HMAC-SHA256 of the raw body under the machine's 32-byte key. The key itself is
never sent or logged.

    {"source":"PAD mode board","v":1,"board":"<16 hex>","machine":"Shop","rules":"<16 hex>","mode":"KAIJU RUSH",
     "game":"Godzilla LE 1.17","port":"godzilla_le 1.17","game_number":3,"game_type":"standard","time":1790000000,
     "run":"<32 hex, this game's own>","scores":[5273940,23940],
     "results":[{"player":1,"points":50000,"won":true,"seconds":21}]}

`results` has each player's best run of the game. `time` is 0 on a machine whose clock is not set. `scorefeed.cfg` holds
a line for each board, written with the card:

    board <http url>|<board id>|<key, 64 hex>|<rules, 16 hex>|<machine>|<the mode's name>

## What the server answers

| Code | Why |
| --- | --- |
| 200 | taken, and the machine's new best |
| 202 | taken; its best stands, or the game was sent before |
| 400 | over 4 KB, or not a post it can read |
| 403 | unknown board or machine, or a wrong signature (the same words for each) |
| 409 | the mode's rules are not the board's |
| 422 | a co-op or teams game, or points over that player's own score or the board's `max_points` |
| 429 | too many posts from one address |

The signature is checked before anything in the body is trusted. A machine tries 3 times when there is no answer, a 5xx
or a 429, and drops the post on any other no. The board file is read again when it changes, so inviting or removing
needs no restart.

## Where it is

- Server: `pinball_decryptor/mode_board_server.py`. App: `plugins/mode_boards.py` (shared), `plugins/stern/mode_boards.py`,
  `plugins/mode_feed.py` (the other makers), `webui/tabs/network_boards.py` (the card on Network > Score feed).
- Machines: `tools/jjp_emu/mode_board.h`, the same file as `tools/spike2_emu/modes/sdk/mode_board.h` (Stern Spike 2 and
  3, JJP, Pinball Brothers); `padmodes_proc.py` (Spooky P-ROC, American Pinball, Dutch Pinball); `pad_modes.gd` (Spooky
  Godot, Barrels of Fun); `PadModes.cs` (Spooky Unity).
- Not offered: pinHeck, Chicago Gaming and Spike 1, which have no score feed.
- Tests: `tests/test_pad2293_*.py`. Each maker's own runtime code posts to a real board server.

## A challenge of the week (PAD-2604)

A board whose modes take turns, a week each. The board file and the invite carry

    "weekly": {"from": <week>, "modes": [{"mode": "...", "rules": ["<16 hex>", ...]}, ...]}      2 to 12 modes

A week is the number of whole weeks since Monday 1969-12-29; it begins on Monday 00:00. The mode of week W is
`modes[(W - from) % n]`. `core/weekly.py` and `mode_board.h` (`mb_week_of`, `mb_turn`) have the same sums, and
`tests/test_pad2604_weekly.py` holds them together.

- **Card:** `weekly <board>|<from>|<n>` and a `weekmode <board>|<turn>|<rules>|<mode>` per mode follow the board's line.
- **Machine:** the start menu offers the week's mode and hides the set's others. The week turns between games. It goes by
  the machine's own clock; the server's is used when that was never set or is over a day and a half off. With neither,
  every mode is offered and none counts.
- **Post:** as an ordinary one, with `"week"`. The server takes its own week, a day either side. 422: another week, 409:
  the rules of another week's mode.
- **`GET /board/<id>/week.txt`:** `PADWEEK1 <week>|<time>`, then `top <week>|<points>|<machine>|<mode>`. Machines read it
  at boot, as the week turns, after their own post and every 10 minutes, and keep the last one in `/dump/pad_weekly`.
- **Shown:** the week's leader and last week's winner, on the attract mode's champion pages. The builds that draw one page
  for a champion (Bond) print a name as big as initials, so it is cut to 12 letters there.
- **No such page:** eleven older builds, and the TMNT and Venom builds whose champions share one list. That list has fixed
  headings and would call the winner GRAND CHAMPION, so it is left alone. The winner's name follows the mode's on the start
  menu instead, when it fits.
- **A mode that takes the place of a game's own challenge** has it only in its week. In the others the challenge is the
  game's own again. Venom LE 1.07, John Wick LE 1.01 and Metallica 1.03 cannot rename a challenge: the mode plays in its
  week under the game's name for it.

### The other makers (PAD-2629)

The card's lines, the week's sums, the post, `week.txt` and the log's lines (`weekly challenge: ...`) are the same on
every runtime.

- **Where the code is:** `tools/jjp_emu/jjp_week.h` (JJP and Pinball Brothers), `padmodes_proc.py` (Rick and Morty,
  American Pinball, Dutch Pinball), `pad_modes.gd` (Looney Tunes, Barrels of Fun), `PadModes.cs` (Spooky's Unity games).
- **A waiting mode** does not start and is not on the start menu. A practice game may still start it.
- **Shown:** one attract card a board, for 8 seconds: this week's mode and its leader, then last week's winner.
- **Kept:** the last scores are in a small file (`pad_weekly`) beside the runtime's other kept files, so they are there with
  the server off.
- **Spike 3:** the Spike 2 runtime. Star Wars ELG and The Walking Dead have champion pages. The others name last week's
  winner on the start menu.
- **Alice's Adventures in Wonderland:** the shared sender inside its rules library (PAD-2755, `plugins/dp/aaiw_feed.h`).
- **Not on:** the pinHeck titles (no network) and AC/DC Remastered (no
  challenges on its start menu).
