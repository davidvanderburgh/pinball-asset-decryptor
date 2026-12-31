# PAD-2078: Split Flipper Battle - two players, one flipper each, on the Challenge menu

DoomWalrus666's request (Godzilla; Stern's Transformers "Optimus vs Megatron" is his reference): a two-player
battle where player 1 has the left flipper and player 2 the right. Each picks a kaiju (Godzillas 1954-2004 on one
side, their rivals on the other), they pick a place, an animated head-to-head intro plays, then three timed rounds
(75 / 60 / 30 s) with a button-combo phase right before the last round. Lit shots fill your power bar and hurt the rival;
a full bar unlocks your kaiju's ability. More health left after round 3 wins: the loser is pushed through a building,
the winner celebrates. Ball save always on; at a round's end the flippers go off and the ball drains. Round 2 adds 2
balls half way, round 3 is multiball throughout. The author edits every part: names, colours, abilities, round
objectives, timers, pictures and the music of the intro, each round and the ending.

## The shape (decided)

Built like co-op play: an option with its own page under **Play options** (`split flipper battle`), saved in the
project's staged changes under `battle`, written onto the card as `battle.cfg` + `battle.padgfx` beside the runtime,
and played by the runtime itself (prebuilt `mode.so`, a new source `battle.c` included by `mode_file.c`), so no
compiler is needed at Write.

- **On the start menu:** `pm_challenge_add(title, on_pick)` - a new entry in Godzilla's MODE CHALLENGE list (PAD-615 /
  PAD-619 route). The game makes it a one-ball challenge game; the battle is the whole game (`pm_own_game`).
- **Drawing:** moving pictures (`pm_gfx_*`, PAD-1655) over a cover of the glass (`pm_gfx_cover`): the select grids,
  the place pick, the head-to-head intro, the HUD (names, health, power, ability, icon, colour, round, timer), the
  combo prompts and the ending are drawn live from one picture set (portraits, icons, backgrounds, a building), so
  no clip is made per pairing.
- **Buttons:** `pm_input()` (PAD-1656). Pick screens and the combo phase run as a screen game (`pm_screen_game`:
  buttons hidden from the game, ball held in the lane, flippers dead). In the rounds, player 1's ability is the left
  flipper button held + Action, player 2's the right + Action (Godzilla has one Action button).
- **One flipper off (freeze):** the framework asks its listeners about each flipper in turn (bus hook 0x40,
  `site flipper_query_call`, wrapped by `fl_query`); answering "off" for the frozen side's flipper only, then
  calling `flippers_on` to make the framework ask again. Needs the args word that names the flipper (rig).
- **Lit shots:** `pm_lamp_shot(mask, colour, pattern)` per player on the shots of the OTHER side of the playfield from
  their flipper (default from the port's insert positions: x > 150 of 300 is player 1's). A hit of a lit shot:
  +power to its owner, damage to the rival (double for round 3's fast-blinking shot).
- **Rounds:** each round's ball(s) served and launched; `pm_ball_save` re-armed all round; round 2 `pm_multiball_add`
  at half time; round 3 `pm_multiball_start`. Round end: flippers off, drain to one (PAD-733's route keeps the last
  ball: its save serves it back to the lane), ball held in the lane for the next phase.
- **Music:** each phase's music is a sound of the card's own (the sounds pipeline, mode_sounds), named in battle.cfg.

## Data (project staged changes, key `battle`; `plugins/stern/split_battle.py`)

    {"on": true, "title": "KAIJU BATTLE",
     "sides": [{"title": "CHOOSE YOUR GODZILLA", "shots": [...]}, {"title": "CHOOSE YOUR RIVAL", "shots": [...]}],
     "fighters": [[{name, sub, bio, color, ability: {name, kind, value, auto}, picture}...], [...]],
     "locations": [{name, picture}...],
     "rounds": [{seconds, lit: all|rotate|random, count, every, double, balls, add_balls, add_at,
                 swap: [shot names], swap_every, swap_first: 1|2}...],
     "combo": {on, count, first, grow, seconds},
     "health": 100, "damage": 5, "power": 20, "combo_damage": 5,
     "music": {intro, round1, round2, round3, combo, ending}}

Ability kinds (the runtime's): blast (rival loses N% at once), freeze (rival's flipper off N s), steal (rival's lit
shots score for you N s), shield (you take no damage N s), heal (+N%), double (your hits x2 N s), drain (rival's
power bar emptied), lightall (all your shots lit N s), addball (N more balls). `auto`: fires by itself when the bar
fills (passive); otherwise the player fires it with their flipper button + Action.

Swap shots (round 9): a round's `swap` shots belong to player `swap_first` for `swap_every` seconds, then to the
other, back and forth. They are always lit for their holder, in the holder's colour, and blink for the last 2 s before
they change hands; the HUD counts down to the swap. battle.cfg: `swap <round> <mask> <seconds> <first>`.

## Runs

1. Plan, data model, Godzilla preset (10 + 10 fighters, 6 places), battle.cfg writer, tests. Before shot.
2. Play options page + Fighters / Places / Rounds / Music dialogs (webui), pictures from folder.
3. Runtime `battle.c`: state machine, HUD, picks, rounds, combo phase, abilities, ending; desk-harness tests.
4. Write: battle.cfg + picture set (gfx_set.py; placeholder art made by the app, owner's pictures) + music.
5. Emulator proof on Godzilla LE 1.16 and Pro 1.16 (rig): menu entry, picks, rounds, freeze, multiball, ending.
   After shots.

## Round 10: bigger fighters

"Can we please make the on-screen characters much larger?" (at least 2x). The battle has a Fighter size on The fight
card, 100 to 200 %, 200 by default (`size <percent>` in battle.cfg). The mode fits each fighter's frames to 300 x 380
times that size, capped so a fighter is never taller than the screen above the ground (about 1.97x at 200 %), so the
heads rise behind the health bars. The ground moved down 20 px and the P1 / P2 tag sits beside the colour bar. The
shadow, shield, glow, hit burst, beam, rings, heal sign and ice scale with the fighter; the ability's swell is smaller
for a big fighter. The ending's winner and the loser thrown into the building scale too.
Sprites are still built at most 300 x 380 and the screen enlarges them: a 600 x 760 build box (sharper art) made Try it
miss its start time on every run with music beds (4 of 4, slots 2 and 3), the shipped box went live every time.
Rig proof: proof_pad2078_rig.py --art --round6 (and --size N) on Godzilla LE 1.16, slot 3, rc=0, start to GAME OVER.

## PAD-2169: operator rows
Four more rows go on the card with the battle, beside BATTLE AUTO QUIT (`split_battle.ROWS`, engine `_BattleRowMenu`,
one cfg file each: battlemenu / battlerounds / battlecombo / battlepower.cfg, read with `pm_cfg_setting`):
- SPLIT FLIPPER BATTLE (Off / On, On): Off takes the battle off the start menu. Read about once a second in attract,
  so a change counts for the next game (pm_challenge_release / pm_challenge_add again).
- BATTLE ROUNDS (1 to 3, 3): the first N rounds are played. The combo phase comes before the last one played (none
  with 1 round).
- BATTLE COMBO PHASE (Off / On, On): only offered when the owner's battle has combos.
- BATTLE ABILITIES (Off / On, On): Off hides the power bars and ability names; lit shots still do damage. The cards
  the app draws for fighters with no picture no longer carry the ability: battle.cfg's `drawn <side> <fighter>`
  lines let the battle write it on them (card_ability) only while the row is On.
The last three are read as each fight starts. No row (no setting) = the owner's battle as made.
Rig proof: proof_pad2078_rig.py --rows rounds=2,combo=1,power=1 / rounds=1 / menu=1 (Service menu tab start values).

## PAD-2200: a Start in the battle, the loading picture
- A Start pressed during a round used to add player 2. When player 1's ball ended, player 2's turn began the battle
  again (fighter select), cutting off the victory screen. `pm_no_new_players(1)` (runtime, after `pm_own_game(1)`)
  makes the game's add a player do nothing while the battle owns the game.
- Loading picture: `split_battle` keeps `loading` (battle/loading.<ext>) and `loading_secs` (0 to 10, 2). The build
  puts it first in the set as `loading`, cover-cropped to 1360x768; battle.cfg says `loading <secs>`. The battle
  shows it full screen (P_LOAD, input ignored) from the pick until the set is on the GPU (`pm_gfx_ready`) and the
  seconds have passed, 20 s at most, then the fighter select.
- The game's own start music plays during the pick when the owner chose no select or intro music.
- Godzilla's Start+Left reset cannot fire during the battle's select: the battle keeps the left flipper from the game.
Rig proof: proof_pad2078_rig.py --r14ko --start-in-round [--loading], Godzilla LE 1.16, slot 1.

## Round 18: Mind Control, allies, the tournament
DoomWalrus666 asked for a Mind Control ability, allies, and a tournament as a sub-menu of the battle's start menu entry.
- Mind Control (`mind`, 3-15 s): the rival's flipper fires from your button. The runtime's `pm_flipper_follow`
  rewrites the flipper's rule input in the game's own flipper records (found through the `flippers_on` port site,
  `*(G+0x18)`: {base, count, stride 0x18}; record word 1 is the input, u16 flags at +6: clear 0x1, set 0x4) and the
  game re-sends the rule itself. Ball end, tilt, game end and mode end give the buttons back (`fz_done` -> `fw_done`);
  a framework re-init (powers change) is re-poked by `fw_tick`. Refused where freeze is, or with no `flippers_on` site
  (a64 builds have none).
- Allies: up to 3 per side (`ally` lines), each one picks one after its fighter (P_ALLY; one ally joins without a
  pick). An ally does an ability kind or a power boost, on a trigger: time, low health, the Action button (hold the
  flipper), every few hits, falling behind, or a knockout save. It comes in 1-3 times. Its own picture (200x200 in the
  set, `a<side>_<n>`) and sound (a call, after the fighters' sounds). Author tick box Allies (off by default) and the
  operator row BATTLE ALLIES (`battleallies.cfg`, On by default).
- Tournament: an entry of its own. SPLIT FLIPPER NORMAL and SPLIT FLIPPER TOURNAMENT stand in an ordinary start menu
  folder, SPLIT FLIPPER, which the owner can move, rename, restyle or take apart on the Start menu tab (Simon,
  2026-12-23). In Not used it is off the start menu. With no tournament the battle is one entry under its title.
  Before that (round 20) it was a step behind Action on the battle's entry, `pm_challenge_version`: the runtime still
  has that call, and no mode uses it.
  Each player picks 3 fighters in order and uses one per round; health is full each round; more rounds won wins,
  then more health left over the rounds. The combo winner gets a power head start instead of health. (It ended early
  when the lead couldn't be caught until round 22.) Author tick box Tournament (off by default), operator row BATTLE TOURNAMENT
  (`battletourney.cfg`, On by default).
Rig proof: proof_pad2078_rig.py --r18, Godzilla LE 1.17.

Helper text (`helper <side> <words>`), PAD-2257: `{COLOR}` in a message is swapped as it is drawn for the word of the
color the player has now. `cword <side> <fighter> <word>` is a fighter's word, `simpleword <side> <word>` the player's
simplified color's, used while BATTLE SIMPLE COLORS is On. The author types them (`color_word`, `simple_words`); left
blank, the app writes the nearest quick color's name. The lines are only written when a message has `{COLOR}`.
Rig proof: proof_pad2078_rig.py --pad2257 with --r20 --rows simple=1 or --r20normal, Godzilla LE 1.17.

## Round 22: the whole tournament, and the allies' pictures
DoomWalrus666: every tournament round is played whatever the lead, and all three characters of each side are shown.
- `tourney_round_over` is over only after the last round; a tournament has 3 rounds whatever BATTLE ROUNDS says.
  `b.res[]` keeps who won each round: `draw_tally` shows it (WON, LOST, DRAW) on the round cards and the victory, and
  mode.log has a "tournament round n - A vs B: player 1's" line for each as it ends.
- VS screen: `draw_lineup`, a row a round with the two fighters who meet in it.
- Victory: `draw_ending_tour`. Loser n goes through building n, one after another; then the three winners grow, spread
  over the screen and do their special moves in turn. It takes 7.8 s at 100% push speed, so a shorter countdown waits.
- Allies: `stand` and `special` pictures (`aanim <side> <ally> idle|special ...`, sheets `as<side>_<n>_<state>`, the
  fighters' path: a picture, a GIF or a clip). The ally runs in, does its special move and leaves (`draw_ally_in`, 3 s).
  Its `picture` is its portrait, shown on the pick screen and by the health bar, and in the fight when it has no other.
Rig proof: proof_pad2251_rig.py --r22, on Godzilla LE 1.17, Avengers LE 1.12 and AC/DC Remastered 0.87 (Spike 3).

## Round 23 (DoomWalrus666): round counts, own healths and harms, power by harm, legibility

- **Rounds**: `n_rounds` (1-9) and `min_rounds` per set of fight numbers (normal, tournament). The settings always keep
  nine rounds and play the first n. The cfg has `rounds <n> <min>` and, for the tournament, `tour rounds ...`. The two
  operator rows are NUMBER OF ROUNDS: NORMAL (`battlerounds.cfg`) and NUMBER OF ROUNDS: TOURNAMENT
  (`battletrounds.cfg`), min to n, starting at n; a set with min = n has no row. Projects saved before this keep the
  1 to 3 the row offered for the normal battle.
- **Every ball of a round is saved until 2 s before it ends** (PAD-2792): `b.want` counts the round's balls and the
  added ones (six at most), and each save serves until all of them are in play. One cut short is on again at once.
- **The combos' turns wait until every ball is home** (PAD-2792): the intro stays up, the plunger is held only then, and
  a ball a save still serves to the shooter lane is sent out to drain (`pm_lane_launch`). A stuck ball holds it 25 s.
- **A match cannot end early**: the ball save is asked for again before it lapses (pm_ball_save holds 120 s at most, a
  round up to 300), and on Spike 2 the trough hold keeps a ball that drained with no save from ending the ball. A tilt
  still ends the fight.
- **Mind Control**: a followed flipper's rule is taken off the board before it is given back (`fw_settle`). The rule
  sender skips a record whose "rule sent" flag is clear, so the board kept the borrowed button until that flipper was
  next enabled.
- **Tenths**: health, harm and the power bar are integers in tenths in battle.cfg and battle_mode.c.
- **Health by round** (`health_var`, `round_health`; `healths ...`): the normal battle's health is the sum of the rounds
  played, a tournament's is the round's own.
- **Harm by shot** (`harm_var`, `shot_harm`; `harm <mask> <tenths>`): every hit on such a shot counts, without the half
  second limit the others have.
- **Power bar** (`power_fill`): fills by the harm a player's lit shots do. An older project's percent a shot becomes the
  harm that many shots did.
- **Legibility**: words that are no player's are white with a black rim. "Easy to read" (the default) lightens a
  player's colour, for words only, to a contrast of 7:1 with the rim (`ink` lines); `back` puts a dark plate behind
  the fight's small words, `small` makes them a quarter bigger.
- **More than three a side**: the VS screen and the victory show every fighter picked, in rows.

## Round 26 (DoomWalrus666): the end of a round, the tiebreaker, one building for a tournament

- **cfg lines**: `tick <s> <cue>`, `timeup <cue>`, `timer <s> <rgb>`, `gidark 1`, `tie 1 <min> <max> <title> <how> <ready>`
  (milliseconds; a title or how-to of 0 is skipped), `tiesay <title|how|ready|attack> <words>`. No `tie` line: no tiebreaker.
- **Sounds** (`battle_end.py`) are made in code, or the owner's WAV. A countdown sound is cut to 0.9 s: the game skips a
  call that is still sounding, so a longer one would lose every second tick. A knockout has neither sound.
- **GI**: `pm_gi_dark` from the round's end to the next round's start; `pm_gi_glow(level)` for the tiebreaker's red fade;
  `pm_gi_red` as before. All three hold the same lamps and give them back together.
- **Tiebreaker** (`P_TIE`, `step_tie`): round wins equal, or in the normal battle the healths equal. The last ball is kept in
  the trough so the game goes on, and is let go when it is decided. Presses before the wait do not count. A press in the
  wait loses, the first after ATTACK wins, both in one tick play it again. Nobody in 60 s: more health, then more hits, or a
  draw. The victory after it is the ordinary one, of the two who played the last round.
- **Pictures** `tiebg`, `tie_title`, `tie_how`, `tie_ready` and `tie_attack` (four frames of fire) are drawn at build.
- **Victory**: the building is 1.12 times its old size. A tournament's losers go through one building together, and the
  winners stand closer, bigger and overlapping, each still growing and doing its special move in turn.
- **Names** on the VS screens and by the health bars are fitted to their boxes.
- **Music**: a song a battle has borrowed (`pm_sound_swap`) comes before the music mode's own file for that song. Before, the
  game's song for that music mode played over the battle's Music Mode 1.
- **Godzilla 1.17** (LE and Pro) got its sound carriers (`mode_sounds.TITLES`). Without them a 1.17 card had none of a battle's
  or a mode's own sounds or music. All 2030 requests play records of the same lengths as 1.16's; only the ids are new.

- **The ball between two rounds**: the game's ball save alone could let the first round's ball go, which ended the battle after
  round 1. Where the port has it (Spike 2), the trough now holds that drain and `drain_tick` serves the ball to the shooter
  lane again (`b.regive`). Spike 3 has no trough hold and keeps the save.
- **Music Mode not ticked** on the Service menu tab: the build notes say the battle's music for modes 2 and up stays off.

Rig proof: proof_pad2251_rig.py --r26 (pad2078_r26.py).
