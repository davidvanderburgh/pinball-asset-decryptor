# JJP mode SDK: custom modes for JJP games (PAD-1335, PAD-1337)

A custom mode runs **inside** a retail Jersey Jack game, from outside its
binary: started by the game's own switches, timed by the game's own mode timer,
scored through the game's own scoring, lit through the game's own lamp layers,
drawn with the game's own fonts, and stepping aside for the game's own modes.
No game code is patched. How and why it works: `docs/plans/jjp_custom_modes.md`.

| Piece | File |
|---|---|
| Runtime, preloaded into the game | `jjpmodes.c` (build: `buildmods.sh`) |
| What a title offers, read off its binary | `jjpport.py` -> `modes/ports/<title>.json` |
| Starter modes per title | `modes/examples/<title>/` |
| Install ISO with modes, for a real machine | `mkjjpmodes.py build` |
| Check a mode folder | `mkjjpmodes.py check --modes DIR --port PORT.json` |
| Change the game's OWN modes | `<name>.stock` files in the same folder (PAD-1351, below) |
| A running game's mode globals and shot names | `jjpstock.py live` -> `modes/ports/<title>.live.json` |
| Starter `.stock` file per title | `modes/stock_examples/<title>/` |
| Make, check and build them in the app | the **Modes** tab on a JJP game (`webui/modes_jjp.py`, PAD-1350) |
| A mode's own rules in C++ (or blocks that write it) | `code = <name>`, `modes/sdk/jjp_mode.h`, `build_code.sh` (PAD-1384, below) |
| A wizard mode (every one of the game's modes played) and a game type picked in attract | `start_all`, `progress`, `game_type` (PAD-1512, below) |
| A video mode: a small video game on the screen while the ball is held | `video_mode = <slug>`, made in the app's Video modes editor (`jjp_vmode.c`, PAD-1674, below) |

## In the app (PAD-1350)

**The layout editor** (PAD-1515). JJP games draw their screens in code, so there is no scene file to
open as on Stern; what our runtime draws over the game, though, is ours, and its places are the keys
above. The Modes tab lays them out by dragging: a mode's **Screen** group opens with its screen (its
panel, title, total and timer, its picture and its video), the **Wizard mode and game type** group
with its progress board (lit or unlit), and **Every mode of this game** with every mode's screen and
the attract game type menu (its lines as the folder's game types list them). Every element is a box
on a 1360x768 screen: drag it to move it, its handles to size it, the arrow keys to nudge it a pixel
(Shift: ten); its edges and centre snap to the screen's, its panel's and every other box's (Alt: no
snap); its numbers show and can be typed; **Default place** takes its key away. Each move writes its
key at once through the form's own save, so the check runs. The panel's places are buttons (Middle,
Bottom, Top, None), and taking one takes the panel's own box away. Under the layout goes a backdrop:
black, a picture or video of the mode folder (a video's first frame), the game's own screen
(`.layout/` frames in the mode folder) or any picture or video picked from disk, an extracted attract
clip say. The preview draws what the runtime draws: pictures and videos fitted as `draw_fit` fits
them, text fitted into its box, the built-in font as its 8 px cells; a game font in a stand-in face
(the browser cannot draw the game's font objects), named beside the box's numbers.
Proven on Wonka 03.03 (`proof/pad1515`, 2026-11-23): a mode screen, a menu and a progress board laid
out with every new key, drawn by the runtime in a hidden muted run; `compare.py` measures the same
boxes in the editor's preview and in the game's frames.

**Play** (PAD-2762) runs the screen in the editor as the runtime does, and **Stop** brings the boxes back. A mode's
screen: its video plays, the timer counts its `seconds` down (and stays at 0 for one more, as the games' own Mode
timer does; the Wizard of Oz, on the runtime's clock, ends at 0), a made-up scoring shot every 2 seconds adds `points`
(`points_ladder` and `complete` too), and at the end its `video_end` plays. The progress board: one more pane lit each
second over the `progress_picture`, then the full board for its `progress_seconds`. The game type menu: the flippers go
through every line, then its 30 seconds run out. A drag, an arrow key or a changed setting stops it. What a mode's own
code draws is not in it: **Show it in the game** is. The clock is `webui/static/js/tabs/modes_layout_play.js`, its facts
`core/screen_layout.py` (`mode_play`), held to the runtimes' source by `tests/test_pad2762_layout_play.py`.

On a Jersey Jack game the app's **Modes** tab is this SDK's editor. It lists every
title whose port report is in `modes/ports/`, the ones that can run modes first
(the others greyed, with why). Picking one opens the person's own mode folder for
it, kept in the app's settings folder (`jjp_modes/<title>/`) and seeded from the
title's starter folder the first time. Each mode is a form over the keys below:
every switch, lamp, lamp group, sound and font is picked from the port report's
lists, so a mode cannot name something the game lacks; an empty key shows what it
inherits (title.cfg, else the runtime default). Every edit is saved to the `.mode`
file at once and checked with `check_modes` against the port report. **Hear
sounds from** points at the title's extract folder: a game's `se_X` is the
extract's `X.wav` (2,690 of Wonka's 2,723 match). A mode's own sound, music,
picture and video files go in that folder (**Open the mode folder**); the sound
keys then offer them beside the game's sounds, and the **Picture and video** group
and the music key pick from them (PAD-1352).

**Save, load and copy** (PAD-2485, every maker's Modes page but Stern's, which has its own):
a mode or all of a title's modes go into one `.zip` with the files they name, their blocks,
C++, notes and folders, and load back beside the modes already there. **Copy this mode to
another game** does the same between two titles, of any two makers: every key the other
runtime reads is kept, a switch, lamp or sound it has no equal of is dropped and listed, and
a clip is converted to the format that game plays. `core/mode_files.py` does all of it.
**Cut from a video** on the form makes a clip, a sound or a picture from a video file, in the
title's own format (`core/film_modes.py`: webm on JJP and Spooky's Unity games, ogv on Legends
of Tera and BoF, mp4 on PB, AP and Rick and Morty; sound only on The Big Lebowski and Alice
Cooper). The cut lands in the mode folder as `filmcut_*`.

**Build** runs `mkjjpmodes.py
build` as root in the app's Linux on the stock ISO it finds beside the Select card
pick (or `D:\Pinball\images\JJP`), with its scratch in
`/var/tmp/pad_jjpmodes_work`; Cancel stops it inside Linux, where it unmounts and
deletes its scratch.

**Write to USB stick** (PAD-1375) writes the stick below from the same folder:
the stick is the first removable drive Windows has (or any folder, to copy to
one), and **The stick** picks install, off, on or remove; the card lists the
steps at the machine. An install stick needs the runtime built against the
game's glibc: the tab runs `mkjjpmodes.py runtime` as root in the app's Linux on
the stock ISO picked under Build, once per ISO (kept as
`jjp_modes/.runtime/<iso>-<key>.so`, the key over the ISO's path, size and date
and `jjpmodes.c`, so a new runtime source builds again); the stick itself is
plain files written in-process. A stick carrying a hot fix that is not one of
ours is never written over; one of ours is replaced.

## A mode folder

One folder per title: `title.cfg` (optional, title-wide defaults) and one
`<name>.mode` per mode, up to 24, loaded in file-name order. Both are
`key = value` lines; `#` starts a comment. Names (switches, lamps, sounds,
fonts) are the game's own exported symbol names: the title's port JSON lists
every one, and `mkjjpmodes.py check --port` catches a typo before it reaches a
machine.

```
# 1_jam_session.mode
name = Jam Session
title = JAM SESSION
start = switch_target_jam
shots = switch_target_jam switch_ramp_left_made switch_prox_ramp_right_made
points = 1000000
seconds = 25
complete = 3
complete_points = 5000000
sound_start = se_FX_GnR_GenericCrowds_IncreasinglyLargerCheerExcitement_3
sound_shot = se_Fanfare_GnR_Amps_Jackpot
sound_complete = se_Fanfare_GnR_Amps_TripleJackpot
sound_end = se_FX_GnR_GenericCrowds_DifferentLengthCheers_3sec
lamps = lp_target_jam lp_center_loop_arrow
lamp_color = ff2000
lamp_blink = 4
```

A mode's notes (PAD-2221), the free-form words its maker types on the Modes tab's
**Notes** page, sit beside it as `<name>.notes.md` (`1_jam_session.notes.md`). Duplicate
copies them and Delete removes them with the mode. Nothing on the machine reads them:
`mkjjpmodes.py` lists only `.mode` files and the files a mode names, so no stick or
ISO carries them, and a notes edit is no change to the modes. Spooky, Pinball Brothers,
BoF and P-ROC modes keep theirs the same way. A video mode's folder holds its own
`notes.md`, from the Video modes tab.

### Mode keys (also allowed in title.cfg as defaults)

| Key | Default | Meaning |
|---|---|---|
| `name` | file name | the mode's name (log, engine Mode name) |
| `title` | `name` | the line drawn at the top of the mode panel. A game font may lack punctuation: GnR's Slash Solo font draws `-` and `!` as other marks |
| `start` | none | switch(es) that start the mode, space separated. A mode needs this or one of the start rules below |
| `start_count` | 1 | starts needed: start-switch hits, or times a start rule fires (e.g. `start_after = gobstopper_mb` with `start_count = 2`: after the second Gobstopper multiball) |
| `start_count_reset` | game | `game`: the count carries over between balls and resets at a new game; `ball`: it resets every ball |
| `starts_on` | shot | what the start does (PAD-2493). `shot` starts the mode. `select` opens a list on the screen of every `select` mode whose start is met: the flippers move through it (up to 12 modes), Start or the Action button picks, and after 10 seconds the highlighted one starts. A ball that lands in a scoop waits there while the list is up. The list closes with no pick when the ball ends, on a tilt, or when another mode of ours starts. It does not open while one runs |
| `select_title` | CHOOSE A MODE | the heading of that list, up to 32 characters. The first listed mode that sets one names it |
| `start_on` | none | start on a game event, any of: `ball_start`, `first_ball`, `last_ball`, `valid_playfield` (the first playfield switch of a ball), `ball_saved`, `extra_ball` (one awarded), `multiball_end` |
| `start_after` | none | start when one of these game modes ends: the game's mode globals (e.g. `mtv_mode`) or Mode classes, or `any` |
| `start_score` | none | start when the player up's score reaches this, once per player per game |
| `start_combo` | none | two or more switches hit in this order, each within `combo_seconds` of the one before |
| `combo_seconds` | 5 | whole seconds |
| `start_once` | no | `ball` or `game`: start at most once a ball or once a game |
| `start_at` | none | switch(es) (PAD-1971): an earned start waits until the ball next hits one, so the mode starts with the ball there (Kiss the Ring: the scoop, whose eject the held ball keeps). Only the player who earned it: another player up drops it; the end of a ball keeps it waiting |
| `shots` | `start` | switches that score while it runs |
| `points` | 1000000 | per scoring shot, through the game's own Mode::score_and_total |
| `seconds` | 20 | the game's own mode timer. 0: no clock, the mode runs until the ball ends |
| `ends_on` | drain | what ends the mode (PAD-2493). `drain`: its clock, or the ball draining. `clock`: its clock only, so it runs on into the same player's next ball. `event <name>`: that game event too, beside its clock and the drain. `ball_start`, `first_ball` and `last_ball` are refused: a mode can't be running when they happen |
| `complete` | 0 | scoring shots that complete the mode (0 = it runs to time) |
| `complete_points` | 0 | added on completion |
| `sound_start`, `sound_shot`, `sound_complete`, `sound_end` | none | the game's `se_*` sounds, or a sound file of the mode's own in the folder (`.wav`, `.ogg`, `.flac`, `.opus`) |
| `sound_by_mode` | none | `<music mode> <key> <sound>`, again and again, up to 16 (PAD-2492): in that music mode (2 to 8, in the order of the Audio tab's list) the mode plays this sound in place of its own `sound_start`, `sound_shot`, `sound_complete`, `sound_end` or `music`, e.g. `sound_by_mode = 2 music rock.ogg`. A sound or song with no line plays as it always does. Picked as the mode starts |
| `sound_channel` | fanfare | the game channel the mode's own sound files play on: `fanfare`, `fx`, `speech` or `music` (its volume and ducking) |
| `sound_like`, `music_like` | none | a game `se_*` whose settings (channel, gain, play mode) the mode's own sounds or music take, instead of the channel's first |
| `music` | none | a music file of the mode's own (`.ogg`, `.wav`...), or one of the game's own sounds (`se_*`, PAD-1948: music the game loads and never plays, as Godfather's `se_BG_WizardMode_KissTheRing`): the game's music while the mode runs, the game's own music back after. It plays from the start to the very end: through the mode's own multiball (only another of the game's modes or multiballs, as `game_modes` says, takes it away), the end the code asks for, and a total screen `jm_linger` keeps up (PAD-1971) |
| `game_sounds` | all | which of the game's own sounds are heard while the mode runs (PAD-1971): `all`, `none`, or the channels heard of `fx`, `speech`, `fanfare`. The others are refused when the game plays them, and those already playing fade out (0.3 s) as the mode starts. The mode's own sounds and music always play, and the game's music is `music`'s. Its code changes it with `jm_game_sounds` |
| `music_duck` | game | How far the music dips while a callout or fanfare plays (PAD-1982). `game`: the game's own dip (on Godfather every fanfare and narrator line drops the music to 15% for the whole line, so it pumps). `light`: a small dip, about 3 dB. `none`: the music stays level. A number 0-100 is the share of the music kept at the game's deepest dip. Its code changes it with `jm_music_duck`. The log says, at each mode's end, how long and how deep the music was dipped |
| `music_files` | none | music files of the mode folder its code switches to with `jm_music("boss.wav")` (PAD-2040), space separated, as `sound_files` |
| `sound_files` | none | sound files of the mode folder its code plays (PAD-1948), space separated, up to 48: `jm_sound("hit.wav")` plays one, on `sound_channel` as the other files of the mode's own |
| `picture` | none | a picture of the mode's own (`.png`, `.jpg`), drawn while the mode runs |
| `picture_at` | 0 0 100 100 | where: `x y w h` in percent of the screen; the picture keeps its shape, centred in that box |
| `video` | none | a video of the mode's own (`.webm` VP8/VP9, the game's own clip format; `.mkv`, `.mp4` H.264 also play), silent, drawn under the picture |
| `video_at` | 0 0 100 100 | where, as `picture_at` |
| `video_loop` | yes | `no` plays it once and keeps its last frame |
| `video_end` | none | a second video, played once when the mode is over, however it ended (PAD-2492); silent. It goes at its end, after 30 seconds, or when another of your modes starts |
| `video_end_at` | as `video_at` | where, as `picture_at` |
| `lamps` | none | `lp_*` lamps (or `ls_*` lamp groups) the mode lights |
| `lamp_color` | ffffff | rrggbb |
| `lamp_blink` | 4 | flashes a second; 0 = solid |
| `light_shots` | off | `<rrggbb> [solid\|blink\|pulse\|chase]`: lights the lamps at every shot that scores while the mode runs (PAD-2493). `blink` when no pattern is named. A lamp also named in `lamps` belongs to the shots. Which lamps sit at a shot comes from `tools/mode_ties`, and a shot with no known lamp is named by the check and stays dark |
| `font_title`, `font_value`, `font_timer` | none (built-in font) | the game's `font_*` fonts for the title, the mode total and the seconds left |
| `title_color`, `value_color`, `timer_color` | ffffff, ffdc00, ffffff | rrggbb or rrggbbaa |
| `panel_color` | 000000b0 | the panel behind the text, rrggbbaa |
| `panel` | middle | `middle`, `bottom` or `top` (the game's score panel is at the bottom on most titles), or `none` (no text panel: the mode's picture or video says it) |
| `panel_at` | the `panel` place | the panel's own box, `x y w h` in percent of the screen (PAD-1515); it takes the place of `middle` / `bottom` / `top`, and `panel = none` still hides the panel and its text |
| `title_at`, `value_at`, `timer_at` | where the panel puts them | the title's, the total's and the timer's own boxes, `x y w h` in percent of the PANEL (so they move with it). Set, the text is fitted into its box: as tall as the box, narrower when it would overflow its width, centred in it; in the game's font when one is set (scaled to the box), else the built-in font. Unset, the text sits where it always did (the game's font at its own size) |
| `game_modes` | hold | `hold` (PAD-1348): while this mode runs, no game mode or multiball starts: every start and restart is refused (on Wonka 03.03 proven with the Gobstopper multiball) and the game carries on as if it was not asked. A lit mystery award stays lit for after the mode, and a hole gives the ball back in about 1.5 s (PAD-2445). The lock lights of the multiballs it refuses go off, and a ramp held up for one comes down (PAD-2447). A few game modes are not Mode objects at all (Wonka's Oompa hurry-up, Wonka Wash Frenzy) and are not held: this mode pauses for them, as `pause` does, and resumes after. Or the older choices for when a game mode or multiball runs: `pause` (timer held, shots not scored, panel hidden, lamps handed back), `end`, or `ignore` (none of these refuse the game's starts) |
| `hold_multiballs` | yes | with `hold`: `no` lets the game's multiballs start (and pause this mode) |
| `allow_game_modes` | none | with `hold`: the game's mode globals or classes (e.g. `mtv_mode`, `OompaHurryUp`) that may still start, with whatever they start themselves (Guns N' Roses' `song_mode` and its Rock Meter). With `hold` no ball is locked for a multiball the mode refuses either (PAD-2437): see "Locks while a mode holds the game off" |
| `multiball` | none | `<balls> [ball save s]` (PAD-1353): 2-6 balls in play, ball save 0-120 s (10 when absent). When the mode starts the game serves balls until that many are in play, and serves back any that drain inside the ball save. One ball (or none) for 2 s, once the ball save and 3 s more have passed, ends the mode (`one ball left`), unless `multiball_until = last_ball`. With `seconds = 0` the mode has no clock: only that, or the ball's end, ends it |
| `multiball_until` | `one_ball` | with `multiball` (PAD-2010): `last_ball` lets the mode play on with one ball. It ends when that ball drains (the ball's end), when its code calls `jm_end()`, or when its clock runs out if it has one. A later `jm_multiball` still serves balls back up to its count. A multiball that never got a second ball is logged as a fault but plays on. `one_ball`: one ball left ends it, as `multiball` says |
| `multiball_on` | the start | with `multiball`: switch(es) whose first hit while the mode runs serves the balls, instead of the start. The mode's `seconds` is the time to hit it; once the balls come the clock stops and one ball left ends it. `code` (PAD-1971): none come until the mode's code calls `jm_multiball`. While the mode's multiball runs, a ball left in the shooter lane is launched by the runtime (see `auto_launch`; PAD-2070: after a lock the game serves the next ball to the lane and waits for a plunge), and every trough and autoplunger kick the game asks for is logged (`"<mode>" multiball: ...`) |
| `auto_launch` | yes | with `multiball` (PAD-2437): from the mode's start to its end nobody has to plunge. A ball that has sat in the shooter lane for half a second is launched: a served ball, one the ball save returned, the last one left, one that rolled back in. A launch that fails is tried again every 2.5 s, then every 10 s after four tries. While `hold_ball` holds the ball, the launch waits until it lets go. `no`: the balls wait for the plunge |
| `hud` | no | `yes` (PAD-1987): the game's own score bar (crest, player, score, balls, credits) stays on show over the mode's picture, video and stage. The panel and text drawn over everything stay over it. Its code can change it with `jm_hud` |
| `hold_ball` | no | `yes` (PAD-1971, needs code): from the start no ball moves: the ball where it is stays (the scoop, the trough, the shooter lane: every eject the game asks for is kept), the launch button does nothing and the ball search waits. The code lets go with `jm_hold_ball(0)` and the kept ejects are made then. Let go at the ball's end, the mode's end or pause, or after 60 s anyway. A ball rolling on the playfield is not stopped: pair it with `start_at` |
| `add_ball` | none | `<switches> [times]`: each hit while the mode runs asks the game for one more ball, up to `times` (1-6, 1 when absent) a run, with the multiball's ball save (2 s, the game's own, when shorter). Works in a mode without a `multiball` line too |
| `ball_save` | none | `<s>` (1-120): when the mode starts, a ball that drains in that time is served back. Ends with the mode, unless the game raised the save past ours (then the game's runs on) |
| `coil_start`, `coil_shot`, `coil_complete` | none | `<coil> [ms]`: pulse that coil when the mode starts, on each scoring shot, on completion. `ms` can only shorten the coil's own pulse (the time the game built it with) |
| `coil_hold` | none | `<coil> <ms> [power]`: hold a magnet, diverter, post, gate, shaker or light on for 100-5000 ms, on `power` of every 32 steps (1-16, 8 when absent). Off at its time, at the mode's end or pause, at the ball's end. Needs `coil_holds = on` in title.cfg |
| `coil_hold_on` | shots | `shots` (each scoring shot), `start`, or switch(es) of its own |
| `setting` | none | `key \| Label \| values \| default \| help` (PAD-2019, up to 16): a row of the mode's own in the game's operator menu, under SETTINGS > CUSTOM CODE. Its code reads it with `jm_setting("key")`. "Operator settings" below |
| `use_handicap` | `yes` | `no`: the mode always plays as written, whatever the handicap and difficulty rows say (PAD-2130, "Handicap and difficulty" below) |

### title.cfg only

| Key | Meaning |
|---|---|
| `game` | the title's GAMENAME (e.g. `GunsNRoses`). The modes load only into that game: a mode ISO made from a multi-boot ISO hooks root A, which also starts image 1's game |
| `shot_lamp` | `<switch> <lamp> [<lamp> ...]`, one line a shot: the lamps `light_shots` lights for it, in place of PAD's own for that shot (PAD-2493) |
| `ingame_state` | the `jjpe_state_get()` value meaning "a ball is in play" (5 on Guns N' Roses). Without it the runtime learns it on the first ball: the state that holds for a second while the game's own ball-in-play flag is set (logged) |
| `background_modes` | game modes that are always on and must not make a custom mode yield. Without it, the game modes already running two seconds into a ball count as always-on |
| `game_type_normal`, `game_type_title` | the attract menu's line for a normal game (`NORMAL GAME`) and its heading (`GAME TYPE`) (PAD-1512) |
| `game_type_hint`, `game_type_at`, `game_type_*_color`, `game_type_font_*`, `game_type_picture`, `game_type_picture_at` | the attract menu's look (PAD-1512): "The game type menu's look" below |
| `screen_move`, `screen_hide` | the game's OWN screen changed (PAD-1515): a part it draws moved, scaled or hidden, a line each (up to 64): "The game's own screen" below |
| `input_trace` | `off` stops the machine recording its games' switches for a replay (PAD-1805). On by default: "The input trace" below |
| `hud_bar` | where the game's score bar is, for `hud` and `jm_hud` (PAD-1987): `<top> <part>`, the bar's top in % of the screen (50-99) and a part the game draws only while the bar is up (a name from a census, "The game's own screen" below). Godfather's is built in (`81 atlas_playerup`), and so is Guns N' Roses' (`70.5 atlas_playerup_score`). Without one the stage covers the bar |
| `coil_holds` | `on` lets this title's modes hold coils (`coil_hold`). Off by default: a hold is a coil kept energised, so it is turned on per title once it has been watched on that machine. `mkjjpmodes.py check` names a `coil_hold` without it |
| `quiet_hours` | `on` adds a Quiet Hours row, Off by default. `HH:MM HH:MM [volume]` sets the two times and how loud the machine may be between them, in the volume steps of its own menu. `on` alone is 22:00 to 08:00 at half the volume the machine is set to. Off by default (PAD-2488): "Quiet hours" below |
| `captions` | `on` adds a Captions row, Off by default. While it is On, a callout's words are on the screen as it plays. After `on`, in any order: `whole` or `by_word` (each word as it is said, the default), a size (`small`, `medium`, `large`, `extra_large`), a place (`bottom`, `top`), a color (`white`, `yellow`, `cyan`, `green`) and a background (`outline`, `see_through`, `solid`). `on` alone is medium, bottom, white, see-through. Off by default (PAD-2489): "Captions" below |
| `handicap` | `on` adds a Handicap row for each of 4 players to CUSTOM CODE, so each player can get easier or harder custom modes. `<p1> [p2 p3 p4]` (each -3 to 3) is on, with those levels to start with. Off by default (PAD-2130). The app's Play options and Service menu tabs set it too, with `difficulty`, `coop`, `competition`, `practice`, `idle_pause`, `quiet_hours`, `colour_blind`, `spoken_scores` (PAD-2370) and `captions` (PAD-2489) |
| `difficulty` | `on` adds a Custom Mode Difficulty row (Very Easy to Extra Hard) to CUSTOM CODE, for every player. `very_easy`, `easy`, `medium`, `hard` or `extra_hard` is on, with that level to start with. Off by default (PAD-2130) |
| `attract_item` | one of your own pictures, clips or text cards, shown full screen between the game's attract screens (PAD-2136). A line each, up to 16, played in order: `<file> [seconds]` for a picture (6 s by default) or a clip (to its end), or `text [seconds] <line>|<line>` (up to 6 lines). JJP only: `sound=<file>` after the seconds plays a sound of yours with it (PAD-2836). "Your photos, clips and text cards in attract" below |
| `attract_every` | how often a round of `attract_item`s plays while the game is in attract: 5 to 3600 seconds, 60 by default (PAD-2136) |
| `attract_champions` | `off` keeps the champion score tables of our modes out of attract (PAD-2136). On by default. Not on Alice Cooper or the pinHeck games: they have no such tables |

## The game's own screen (PAD-1515)

A JJP game draws its screens in code, so there is no scene file to change; but every picture and line
of text it draws goes through Allegro's draw calls, and the runtime defines those (passing each one
on). It names what is drawn by the game's own exported object that holds it: a sprite (`sp_*`), an
animation or atlas (`atlas_playerup`: Wonka's PLAYER 1 score box), a movie, a font (`font_*`, and
every line of text drawn in it), a displayable; else by the picture file it was loaded from. title.cfg
then changes them:

    screen_move = atlas_playerup 1.32 -27.89 1.15 54.67 84.9   # <name> <dx> <dy> [<scale> [<ax> <ay>]]
    screen_hide = sp_candy_gumdrops_01                         # <name>

`dx dy` move it, in percent of the screen; `scale` sizes it about `(ax, ay)` (percent of the screen:
the part's centre, which the layout editor writes; without it each draw scales about its own centre).
A move changes where the part is drawn, nothing else: it is drawn at its own moment, so what the game
draws later can cover it, and what was behind it shows. Some HUD pieces are several parts (on Wonka the
PLAYER 1 box's label, digits, sign and ball tube are `atlas_playerup`; its orange body is the bottom
bar's picture `sp_ui_bg`): move them together (Shift-click in the editor).

**How the game draws, as the runtime follows it.** Wonka (and the engine) draws its screen into a
canvas bitmap and puts that on the display; parts are drawn into the canvas, into screen-sized layers
composited into it, and into small pieces (a score box's digits) composited whole. Each bitmap the
game draws into and then draws is mapped to the screen by that draw; a small piece is ONE part, named
by its own object or by the first named part drawn into it, and moves whole. Text glyphs (Allegro's
glyph cache, drawn from inside a text draw) go with their text. What no object names is shown in the
editor as "bitmap WxH" or "piece WxH" and cannot be moved.

**A census.** A file `request` holding a label in `JJP_MODS_SCREEN_DIR` (default `/tmp/padmodes/layout`)
makes the runtime write the next frame as `<label>.png` (the game's frame, before anything of ours)
and `<label>.json`: every part drawn, `{name, kind (picture, font, movie, unnamed), box, draws, text,
rects}` in screen pixels, `rects` each draw's own box. `jjpdrive.py`'s `census <label> [<copy to>]`
step asks for one; `jjpscreens.sh` (the Modes tab's **Show it in the game**) boots the stock ISO hidden
and muted with the title's modes and takes `attract` and `game` (a ball in play), and when the folder
has game types or the open mode has start switches, grabs the menu and the mode as the screen shows
them (`in_game_menu.png`, `in_game_mode.png`, ours drawn) into the mode folder's `.layout/`.

**In the app.** Every mode of this game > **The game's own screen**: the census frame with each named
part a box. Drag to move, a corner to scale (its shape kept), Shift-click for a group (moved alike,
scaled about the group's centre), **Hide it** / **Show it** / **Put it back**; a moved or hidden part
leaves a striped ghost where the game draws it, and the preview shows its own pieces (its draws' boxes)
cut from the frame. Each change writes its `screen_move` / `screen_hide` line at once.

Proven on Wonka 03.03 (2026-11-23, `proof/pad1515/screen`, `verify_screen.py`): the game drew
`atlas_playerup` moved up and 15 % bigger 0,0 px from where the editor shows it, the SHOOT G.U.M.
TARGETS line (`violet_ui_info_font`) moved and 1.5x at 0,-1 px, and the gumdrops hidden. A census of
Wonka's in-game screen names 12 to 19 of its 30 or so parts: the HUD bar, the score box, the masking
tape notes, the candy jar, every font with its text.

## Packs: a ready-made mode (PAD-1948)

A pack is a mode somebody else finished, added to a person's own mode folder with one button on the
Modes tab (**Add <its name>**, under the mode list of a game that has packs). It is a folder,
`<packs>/<title>/<pack>/`: the mode's files (its `.mode`, its C++, pictures of ours) and `pack.cfg`:

```
name = My Wizard Mode
about = One or two sentences for the button's tip.
from_game = my_window.png | graphics/Attract Mode/Some Folder/Window.png
from_game = my_pane_01.png | graphics/.../Pane_1_swipe.webm | last_frame
from_game = my_menu.png | graphics/.../Some_Clip.webm | frame 1.5 over my_frame.png
from_game = my_callout.webm | graphics/.../Callout.webm | cut 0 1.2 mask my_callout_shape.png
title.game_type_picture = my_menu.png
```

* **`<packs>`** is `tools/jjp_emu/modes/packs` and every folder named in the `PAD_JJP_PACKS`
  environment variable, so a pack can live in a project of its own. The app ships none.
* **`from_game`** names a file of the GAME'S OWN the mode uses. A pack never carries those: adding it
  takes each one from the person's own extract of their game (the Modes tab's **Hear sounds from**
  folder; asked for when none is set), so a pack only puts together what is on their machine already.
  `last_frame` keeps a clip's last frame as a PNG with its transparency (libvpx reads it; FFmpeg's own
  VP9 decoder drops it, and a picture that lost it is refused); `frame <seconds> [over <picture of the
  pack>]` keeps one frame, a pack picture laid over it; `cut <from s> <seconds> [slow <times>] [top
  <percent>]` keeps a piece of a clip as a clip of its own, slowed, or only its top part (a word
  burnt in under the picture is left out). A cut of a clip with transparency keeps it. Any of these,
  or a clip alone, may end in `mask <picture of the pack>`: the clip is kept only where that picture
  is solid and fades out where it is clear (a callout's black corners, a plate's hard edges), and a
  haze under 5% left by the game's clip goes with it. All use the FFmpeg the app already has. With one file
  missing nothing of the pack is added, and the line says which.
* **`title.<key>`** sets a title.cfg key where the folder's title.cfg has none (the attract menu's
  look). A key the person set is theirs.
* Adding a pack again brings back files of it that were deleted. A `.mode` or `.cpp` already in the
  folder is the person's and is kept.
* The code: `pinball_decryptor/plugins/jjp/mode_packs.py`; the tab: `jjp_add_pack`.

**Trying one title's mode in another title's game** (`jjppreview.py`). A JJP game runs only with its
own Sentinel key. A mode written for a title whose key is away can still be played inside a title
whose key is at hand: `jjppreview.py` writes a copy of the mode folder for the other game from a
names file (each switch, lamp, coil, font and game mode's stand-in), and takes the first title's
sounds from its extract as files of the mode's own (`sound_files`). Rules, pictures, clips and screen
places are the same files.

**Recording a run nobody sees or hears.** `JJP_AUDIO_CAPTURE=<a FIFO in the jail>` with `PAD_AUDIO=0`
sends the game's sound to `jjpaudiocap.py`, and `--wav <prefix>` keeps it as a WAV file (never
played). `JJP_MODS_TRACE_LAMPS=1` logs each lamp a mode's code sets, with its colour, as it changes.

A `.mode` or `title.cfg` line may be up to 4,094 characters (it was cut at 1,200, which dropped
sounds off the end of a long `sound_files` line; the check now refuses a longer line). A shaker
takes one short pulse of the game's own length at a time, so a rumble is a run of pulses.

## Godfather's weapon (PAD-2012)

On Godfather the spinners build the weapon: 5 spins light a notch, 4 notches light a level. The
player presses Action to spend a level and start the weapon, which multiplies every score for
about 12 seconds. Pressing Action again within a second spends another level and moves up a
weapon: 1.5x, then 2x, 2.5x, 3x and on to 10x.

This keeps working while a mode runs. The spinners still build levels, even with
`game_sounds = none`, `hold_ball` and the stage up, and Action still starts the weapon.

`jm_score` pays the points as they are and leaves the weapon out. To pay a shot through the
weapon, the way the game pays its own shots, use `jm_score_weapon(points)`: it pays the points
times the weapon, adds them to the mode total, and returns what it paid.
`jm_weapon_mult()` reads the weapon now: 1.0 when none is running. Both stack with the mode's
own multipliers: `jm_score_weapon(base * my_mult)`. On other titles there is no weapon, so
`jm_score_weapon` pays the points as they are and `jm_weapon_mult()` is 1.0.

The stage covers the game's own weapon picture, so the player cannot see the weapon on the
screen while the mode runs. The weapon lamps on the playfield stay the game's unless the mode
lights them itself. To show the weapon on the stage, put `jm_weapon_mult()` in a text line,
such as "WEAPON 2.5x".

## Locks while a mode holds the game off (PAD-2437)

While a mode with `game_modes = hold` and `hold_multiballs = yes` runs, a ball shot into one of the
game's locks goes back into play in a second or two. The game's lock count and its lit locks stay as
they were, and a ball that was locked before the mode stays locked.

- Each multiball's `award_lock()` / `award_locks(int)` answers 0, "no lock", through the same gate as
  the award functions. The game then kicks the ball out itself.
- The number of balls each lock (`MultiballDevice`) is told to keep is noted when the mode starts. A
  lock told to keep more while it runs is told the noted number again.
- A multiball named in `allow_game_modes` (its class or its global) locks balls as usual.

## Lock lights and ramps while a mode holds the game off (PAD-2447)

While a mode with `game_modes = hold` and `hold_multiballs = yes` runs, the multiballs it refuses show no
lock lights, and a ramp the game holds up for one of them comes down (Godfather's lift ramp for Sicily).
When the mode ends they come back as they were.

- The game does this itself for its own wizard modes: each multiball's rule asks
  `game_any_exclusive_modes_running()`. While your mode runs, the answer to a refused multiball is "yes".
- Everything else gets the game's own answer, so the bad guy's and the narrow escape's drop targets on
  Godfather still come back up after a hit.
- Shots that build up a refused multiball do not count while the mode runs. What the player had is kept.
- A lock the player earns during the mode is kept, and lights when the mode ends.
- A multiball named in `allow_game_modes` (its class or its global) keeps its lights and its ramp.
- Which function belongs to which multiball is read from the game's own names, on every title. The log lists
  the multiballs: `hold: exclusive gate on 317 function(s) of 7 multiball(s)`. A title without the function
  logs that its lock lights and ramps stay the game's. Godfather 02.03, Guns N' Roses 03.03 and Wonka 03.03
  have it.

## Holes while a mode holds the game off (PAD-2445)

While a mode with `game_modes = hold` runs, a ball in a scoop, a VUK, a lockup or a saucer is kicked
out about 1.5 s after it lands. The game's own kick-out waits for its shows to finish, which can take
many seconds. Under a mode of yours that wait stops after 0.9 s and the kick goes.

- The game's settle time (about half a second) and its kick-out warning flasher stay.
- A ball your mode holds (`hold_ball`, `jm_hold_ball`) stays held until the mode lets go.
- The trough and the auto plunger are left alone.
- With no mode running, the game waits as long as it always did.
- The log gives each ball's time: `mbd_scoop gave the ball back after 1.42 s`, with
  `(the game was still waiting; let go at the cap)` when the wait was cut short.

## Flippers off (PAD-2437)

`jjpe_flippers_active(bool)` is a question the engine asks, not a switch: calling it turns nothing off.
The switch is a byte in each `Flipper` (+0x3d on Godfather 02.03): 1 the flipper works, 0 both coils stay
off while the buttons are still read. The runtime reads where the byte is from `Flipper::realtime_work`.
A finished challenge or practice, `jm_flippers(0)` and a video mode each keep it at 0, and it goes back
when the last of them lets go, or after 5 s with no ball in play. A game without it logs `FLIPPERS LIVE`.

## Operator settings: CUSTOM CODE (PAD-2019)

The game's operator menu (coin door open, ENTER, FULL MENU, SETTINGS) gets one more page,
CUSTOM CODE, last in the list. It holds rows of two kinds:

- **Stock game rows**, made by the runtime itself. On Godfather: "Pause Timers in Shooter
  Lane", Off by default. On: while one ball waits in the shooter lane (after a lock, the Luca
  escape, or any served ball not yet plunged), the job timer, the hurry-ups and the other
  timers that stop when play stops wait for the plunge. Off: the game as shipped.
- **A mode's own rows**, under the mode's name. A mode declares them with `setting` lines:

```
setting = shots | Shots to Finish | 3-8 | 5 | Shots it takes to finish the mode. 5 by default.
setting = bonus | Finish Bonus | Off, Small, Big | Small | Points for finishing it. Small by default.
```

  or in its code (API 12), with `.settings` in `JM_REGISTER`:

```c
static const char *const rows[] = { "secs | Mode Time | 10-40 by 5 | 20 | Seconds the mode runs. 20 by default.", 0 };
JM_REGISTER({ .api = JM_API, .start = start, .settings = rows });
```

A row is `key | Label | values | default | help`. The key is 1-23 of a-z, 0-9 and `_`. A key
used twice in one mode: the later line wins. The label has room for 32 characters, the help line for 63. Values are 2-64
names (`Off, On`) or a range of numbers (`3-8`, `5-60 by 5`, `-2-2`). The default is one of
the values; without one it is the first. Say the default in the help line, plainly.

`jm_setting("key")` gives a number row's number, and for a named row the value's place
(0 for the first). An unknown key logs a line and gives 0.

The operator's choice is kept across power cycles, in the game's own settings folder
(`vf/adj/pad_<mode file>_<key>`, `pad_<key>` for a stock row). A reinstall of the modes keeps
it; a stick with `--action remove` clears it. Renaming a mode file starts its rows again from
their defaults. The log says what was built: `custom code: row ... = <value>` and
`custom code: section CUSTOM CODE (SETTINGS, order N) with N row(s)`.

Proven on Godfather 02.03 (with the Godfather key, `tools/jjp_emu/modes/settings_examples`).
The page needs the game's own menu code as it is there; a title whose menu reads differently
logs why and shows no page, and its modes' `jm_setting` gives each row's default.

## Handicap and difficulty (PAD-2130)

The same idea as Stern's per-player handicap and GAME DIFFICULTY (plugins/stern/handicap.py),
for our custom modes: how long our modes run and how many shots they take. Of the game's own rules
only the ball save can change, and only with `handicap_ball_save` (PAD-2496).

Turn them on in title.cfg:

```
handicap = on              # a row for each of 4 players, each 0 to start with
handicap = 0 2 -1          # on, with player 2 at +2 and player 3 at -1
difficulty = on            # one row for every player, Medium to start with
difficulty = easy          # on, Easy to start with
```

Both are off by default. When on, CUSTOM CODE gets a HANDICAP heading after STOCK GAME, with
"Player 1 Handicap" to "Player 4 Handicap" (-3 to 3) and "Custom Mode Difficulty" (Very
Easy, Easy, Medium, Hard, Extra Hard). The operator changes them there, and the machine
keeps them like any other row (`vf/adj/pad_hcap1` ... `pad_difficulty`). A title whose menu
shows no page plays the levels title.cfg names.

What a level does, each time one of our modes starts, for the player who is up:

| | -3 | -2 | -1 | 0 | +1 | +2 | +3 |
|---|---|---|---|---|---|---|---|
| Handicap: time share | 70% | 80% | 90% | 100% | 110% | 120% | 130% |

| | Very Easy | Easy | Medium | Hard | Extra Hard |
|---|---|---|---|---|---|
| Difficulty: time share | 125% | 110% | 100% | 90% | 75% |

- `seconds`, `ball_save` and the multiball's save (`multiball = <balls> <ball save s>`) are multiplied
  by the time share of both rows. A mode with no clock stays without one.
- `complete` (shots to finish) and a `start_count` above 1 are multiplied by the count share,
  200% less the time share: +3 and Very Easy take fewer shots, -3 and Extra Hard take more.
- Both rows multiply together, rounded, never below 1. A 0 stays 0, and a ball save is at
  most 120 s.
- A mode with `use_handicap = no` always plays as written.

Example: a 20 s mode needing 5 shots, for a +2 player on Easy: 20 x 120% x 110% = 26 s, and
5 x 80% x 90% = 4 shots. The log says it at every start:
`"<name>": player 2 handicap +2, difficulty Easy: 26 s (20), shots to finish 4 (5) ...`.
`mkjjpmodes.level_scale` works it out the same way.

Spooky, Pinball Brothers, Stern Spike 1, Chicago Gaming and Pedretti games have no operator menu for us
to add rows to. They get a page of their own for the same rows (docs/plans/pad2130_handicap.md).

A name can bring its own level (PAD-2690). Players typed or picked on the app's phone page each have a handicap in the
Players list, and with `handicap` in title.cfg the machine takes it with the names. A level that is not 0 is played instead
of that player's row, which stays as the operator set it. At 0, or with no name, the row counts. In a competition game
nobody has a handicap. The game's own ball save waits up to 4 s at the start of a game for the names to come. The log says
`handicap: player 1 (Ann) at +2, with the name`. Every maker whose machine takes player names does this; Stern Spike 1,
Pedretti, pinHeck games and Alice in Wonderland take none.

The levels can be the owner's own (PAD-2496). Six numbers each, for -3 -2 -1 +1 +2 +3:

```
handicap_levels = 60 75 90 115 130 150     # each level's time share, 25 to 175 %
handicap_ball_save = -6 -4 -2 2 4 8        # seconds on the game's own ball save, -30 to 60
```

- With no `handicap_levels` the table above holds. The count share is still 200% less the time share.
- `handicap_ball_save` changes the game's own ball save once a ball, when it is first seen running:
  the time left plus the level's seconds, never below 0. When none has run 2 s into the ball and the
  level adds seconds, one that long starts. With no line the game's own ball save is left alone.
- It is not on Stern Spike 1, Chicago Gaming and Pedretti: our code there cannot read the ball save.
- The games' own mode timers and shot counts stay as they are on every one of these makers. They sit in
  each game's own code, with nothing of theirs to call that changes them.
- A pinHeck game and Alice in Wonderland have no settings page, so the levels are fixed at the build.

## Co-op and teams (PAD-2137)

Stern's co-op play for our custom modes: the players of one 2 to 4 player game play as one team, or as
two teams. It never changes the game's own rules or scores, only our modes and our screens.

Turn it on in title.cfg:

```
coop = on                  # a Co-op Play row, Co-op by default
coop = teams               # the same row, Teams by default
```

It is off by default. When on, CUSTOM CODE gets a CO-OP PLAY heading with "Co-op Play" (Off, Co-op,
Teams). Spooky, Pinball Brothers, Stern Spike 1, Chicago Gaming and Pedretti games get the row on PAD's
own settings page (both flippers for 5 s in attract). The choice is read when a game starts.

- **Co-op**: every player is on one side. **Teams**: players 1 and 3 against 2 and 4 (with 3 players,
  1 and 3 against 2).
- A side shares its modes: a `start_all` mode one player played counts for the whole side,
  `start_score` reads the side's scores added up, and a start one player earned can be used by a
  teammate.
- At each ball start of a game with 2 or more players, the sides' scores show for 4 s.
- At the end, Co-op shows the team's total and keeps the best for each team size (2, 3 and 4 players)
  in `padmodes/coop.scores` (`coop.scores` in the modes folder on Spooky and Pinball Brothers), with
  NEW CO-OP RECORD when one is beaten. Teams shows the winning side.
- A one-player game plays as ever.
- The score feed reports the game as `"game_type":"cooperation"` or `"team"`, as Stern's does.

The log says it: `co-op: game start - Co-op: the players are one team`, `co-op: ball start ...`,
`co-op: records saved ...`.

Where it runs: JJP, Spooky's Unity, Godot, P-ROC and pinHeck titles, and Pinball Brothers.

### Awards (PAD-2496)

After the co-op or teams result, a card an award says who did best, 3.5 s each: the award's words, who
(`PLAYER 2`, `PLAYERS 1+3`, `ALL PLAYERS`) and the count, with the character's name when one player won it.

```
awards = on                                        # points, modes_won, modes_started, longest_ball
awards = points, modes_won: MODE MASTER            # these two, the second in your own words (27 characters)
```

| key | words | counts |
|---|---|---|
| `points` | MOST POINTS | the player's final score |
| `mode_points` | MOST CUSTOM MODE POINTS | points from our modes |
| `modes_won` | MOST MODES WON | our modes finished |
| `modes_started` | MOST MODES STARTED | our modes started |
| `longest_ball` | LONGEST BALL (SEC) | seconds, the longest of their balls |

An award nobody scored in is left out, and a new game clears the cards still to come.

### Characters (PAD-2496)

```
characters = on                                    # the four below
character1 = THE CLOCK | more_time | Modes last longer
character2 = THE ACE | fewer_shots | Modes need fewer shots
character3 = THE STAR | double_points | Modes score double
character4 = THE GUARD | ball_save | Longer ball save
```

`character1` to `character8` are a name (16 characters), an ability and a line (22 characters). At a player's
first ball of a co-op or teams game the list opens (the one a mode's own menu uses): the flippers step, the
pick button takes one. After 20 s, or when the ball is launched, the one shown is taken. One a teammate has is
skipped. The pick holds for the whole game. The build writes `character_buttons` from the title's port.

| ability | what it does while its player is up |
|---|---|
| `none` | only a name |
| `more_time` | our modes last 125% |
| `fewer_shots` | our modes take 75% of the shots |
| `double_points` | our modes score double |
| `mode_save` | at least 10 s of ball save as one of our modes starts |
| `ball_save` | 10 s more on the game's own ball save |

`use_handicap = no` keeps a mode's time and shots as written for a character too. Stern's own characters use
Godzilla's rules for most of their powers, so these are abilities every runtime can give.

Neither is there in a one-player, practice or competition game. Both need `coop`. Where they run: every runtime
with co-op but Stern Spike 1, Chicago Gaming and Pedretti, whose games keep the screen once a game is over and
give our code no list to pick from.

Alice in Wonderland's cabinet has only the flippers and Start, and Start adds a player on ball 1. There a character is
picked with the flippers while the first ball waits in the lane: left goes back, right goes on, both together take the
name shown. Launching the ball or waiting 20 seconds takes it too.

## Saved progress (PAD-2133)

A blocks variable can be kept on the machine over games and power cycles, as Stern's saved progress
(PAD-1402). Pick it in the variable's reset drop-down on the Modes tab:

- **mode**: back to its start each time the mode starts.
- **kept**: kept between the mode's runs, until the game ends (a new game puts it back to its start).
- **saved**: kept for each player over games and power cycles.
- **saved_all**: one value for everyone, kept over games and power cycles.

A variable starts at 0, or at its `"start": 3` (the **starts at** box, PAD-2266): the number it holds first, goes back to
at each reset, and, for a saved one, reads until one is kept. The interpreters' config says it as `bstart <number> ...`,
one for each of `bvars`' variables, only when one is not 0.

A saved variable is read when a game starts, at each ball and when the player up changes, and written
back as it changes. With no player up (attract) a player's value reads its start.

The values live in one store file, the same format as Stern's: a line per value, `<owner> <key> <value>`,
owner `m` (everyone) or `p1` to `p4`. The key is `<mode file's name>:<variable>` in lower case letters,
digits and `_`, 47 characters at most. The file holds 16 KB; when full, the values not changed for the
longest go first. It is written about 2 s after a change.

- JJP: `/jjpe/perm/padmodes/saved.progress`.
- Spooky and Pinball Brothers: `pad_saved.progress` beside `pad_settings.cfg`.

A mode that saves progress turns on a "Saved Progress" row (Keep, Clear; Clear by default). On JJP it is
on CUSTOM CODE under a SAVED PROGRESS heading. On Spooky and Pinball Brothers it is on PAD's own
settings page (both flippers for 5 s in attract). The row is read at power on. JJP and Spooky
read it again when a game starts; Pinball Brothers reads it again when PAD's settings page closes.
Clear empties the store, then the row goes back to Keep. A brand new install reads Clear, so it starts
with an empty store. The game's own factory reset does not touch the store; the row does.

`saved_progress = on` (or `off`) in title.cfg shows or hides the row whatever the modes do.

The log says it: `saved progress: 3 values read from ...`, `saved progress: written (3 values, changed)`,
`saved progress: cleared (SAVED PROGRESS read Clear, boot); the row is Keep again`.

JJP code modes: `jm_saved_get("<key>", player, default)`, `jm_saved_put("<key>", player, value)` (player
0 = everyone) and `jm_saved_stamp()`, which changes after a Clear so a mode knows to read its values
again, from JM_API 17. A mode whose code calls `jm_saved_put` turns the row on.

Where it runs: JJP, Spooky's Unity, Godot and P-ROC titles, and Pinball Brothers. On pinHeck titles a
saved variable is kept only until the machine is switched off; the Modes tab says so.

## Prolonged Competition (PAD-2131)

Stern's Prolonged Competition (plugins/stern/prolonged_comp.py) for every maker of this format.
`competition = on` in title.cfg (the Modes tab's Competition tick box) adds a "Prolonged Competition"
row, Off and On, Off by default. On JJP it is on CUSTOM CODE under a COMPETITION heading. On the
other makers it is on PAD's own settings page (both flippers for 5 s in attract).

While the row is On, every game started is a competition game:

- No handicap: the Handicap and Difficulty rows (PAD-2130) are ignored, the game plays at +0 and Medium.
- No co-op or team game (PAD-2137); each player plays alone.
- The score feed reports the game type `competition`.
- JJP: the game's own competition rules. The runtime holds the game's `competition_player_select_flag`
  at 1, so the game's `competition_is_active()` reads true, as with its own competition setting.
- Pinball Brothers: the program's own tournament rules. The runtime finds the program's tournament flag
  (the byte `tournament_start_game` sets) by its code shape when the program loads, and holds it at 1.
  Found on every build PAD knows (ABBA, Alien, Predator, Queen). When it is not found the log says so
  and the game is still a competition game for handicap, co-op and the feed.
- Spooky: the game's random draws are seeded the same at each ball (seed 2131000 + the ball's number;
  Unity `Random.InitState`, Godot `seed()`, P-ROC `random.seed`), so every player sees the same draws.
  A title's own tournament settings are left as they are. pinHeck titles have no row.
- American Pinball and Dutch Pinball: as Spooky's P-ROC titles.
- Barrels of Fun: only the draws PAD's own modes make are seeded. The game's own stay random.

The row is read when a game starts, and a game keeps what it read until it ends. Power on turns a row
left On back to Off: a competition lasts until the machine is switched off. On Spooky and Pinball
Brothers that write-back comes after the Saved Progress row is read, so a power cycle keeps it.

The log says it: `competition: power on - row was On, now Off`, `competition: game start - On: ...`,
`competition: the game's own competition flag found at 8bafcc` (Pinball Brothers),
`competition: ball 2 - the game's random draws reseeded (seed 2131002)` (Spooky).

## Inactivity pauses timers (PAD-2164)

Stern's ALLOW INACTIVITY TO PAUSE TIMERS (PAD-1022, plugins/stern/idle_pause.py) for JJP, Spooky,
Barrels of Fun, American Pinball, Dutch Pinball and Pinball Brothers, and since PAD-2513 for Stern Spike 1, Chicago
Gaming and Pedretti Gaming. Of their stock games only Game of Thrones and Ghostbusters on Spike 1 do it themselves.
`idle_pause = on` in title.cfg (the Modes tab's tick box) adds an "Inactivity Pauses Timers" row, Off
and On, On by default. On JJP it is on CUSTOM CODE under a TIMERS heading. Elsewhere it is on PAD's own
settings page (both flippers for 5 s in attract).

While the row is On, in one-ball play, 6 seconds with no playfield switch pause the timers. The trough,
shooter lane, flippers, Start and the cabinet buttons are not play. The next playfield switch lets them
go. Multiball, the ball's end, tilt and the game's end let them go too. PAD's own mode clocks wait with
the game's. The runtime takes back only the pause it made, so the game's own pauses and resumes stand.

The game's own timers, per runtime:

- JJP: The Godfather's `game_timers_paused()` reads true while paused, so its timers and hurry-ups wait. On the other
  JJP games only PAD's mode clocks wait; the log says so (GNR 3.03 on the rig).
- Pinball Brothers: the program's `timer_lock_count`, the count its own `timer_lock()` adds to. The
  runtime adds one and takes it back. The count is found by its code shape when the program loads
  (ABBA, Alien, Predator, Queen). An old build without it pauses PAD's mode clocks only; the log says so.
- Spooky Godot (Looney Tunes) and Barrels of Fun: the game's `pause_timers()` / `resume_timers()`.
- Spooky P-ROC: the game's `pause_timers()` where it has one (Rick and Morty). Otherwise each running mode's
  delays (American Pinball's `pause_all_delays()`, with its `evt_pause_timer` event). Dutch Pinball's
  games show neither, so only PAD's mode clocks wait.
- Spooky Unity: Scooby-Doo and Beetlejuice pause each running game timer (`Timer.Pause`). Evil Dead
  takes the game's own global timer hold. Halloween, Ultraman, Texas Chainsaw and Evil Dead hold the
  game's delays that are timers by name (timeouts, hurry-ups, ball save). Ejects, scoop checks and
  ball searches run on, so a ball held in a scoop is still let go.
- pinHeck titles have no row: there is no settings page of PAD's for it.
- Spike 1: KISS, WWE WrestleMania and Ghostbusters have a call that holds the game's timers for a moment
  (`game_pause_timers_from_ball_location`), asked again while the pause lasts. Game of Thrones and Ghostbusters also
  hold theirs by themselves, a setting of the game that is On by default. WrestleMania's, KISS's and Ghostbusters'
  stop with the last ask, so nothing is left to undo. On Whoa Nellie, Can Crusher and Primus only PAD's mode clocks
  wait.
- Chicago Gaming and Pedretti: only PAD's mode clocks wait. The game's own run in the original ROM or in a program
  with no call for it.

On those three makers one core runs the modes (`tools/padvm/padrules.h`). While it waits, a mode's clock, lamp blink,
hold and panel all stand still. A coil held by a mode still lets go at its own limit (5 s at most). On Chicago Gaming
and Pedretti the core can't see how many balls are in play, so a multiball does not let go of the wait by itself: the
next playfield switch does.

Stern's Spike 2 and Spike 3 keep their own: the game's setting, and idle.cfg on Spike 2 (PAD-1022).

The log says it: `idle_pause: no switch for 6 s - timers paused (...)`,
`idle_pause: timers resume (a playfield switch)`, `modes: settings page: inactivity pauses timers On`.

## Captions (PAD-2489)

Stern's CAPTIONS (PAD-2337) for JJP, Spooky, Barrels of Fun, American Pinball, Dutch Pinball, Pinball Brothers and Stern
Spike 1. `captions = on` in title.cfg turns it on, and `captions.cfg` beside it holds the words. It needs no custom mode.

`captions.cfg` is written by the app (`core/captions.py`) from the project's transcripts. It is UTF-8, sorted, with LF line
ends. One line per recording: the sound's path as the game asks for it, in lower case with forward slashes, a tab, its
length in ms, a tab, the words. After the length can come when each word is said, in ms from the start of the recording,
one time for each word and none before the one in front of it: `2000,0,310,640` (PAD-2578). Any other number of times is
no times, and the line shows whole.

- **Word by word** (PAD-2578): a line is broken over the screen whole, so no word moves as the others come, and nothing is
  up before the first one is said. A page turns as the first word of the next page is said. With the setting Off the
  whole page comes up at once and still turns with the words. The C runtimes share `cap_words.h`.

- A caption goes 150 ms after the voice stops, and never stays past the recording's length by more than that. The next
  callout replaces it. Long words turn over in pages of two lines.
- The runtime's log has a `captions:` line as one goes up and as it goes down.

Where the sound is seen, and what can be picked, per runtime:

- JJP, Unity, Godot, the pyprocgame games, The Big Lebowski, Pinball Brothers: the game's own sound calls. All five
  settings. A few of Scooby-Doo's lines are played in a way that can't be seen (`PlayOneShot`), and have no caption.
- Alice Cooper: word by word, place and color. Spike 1: place, on the dot matrix. Word by word is the app's choice there.
- Alice's Adventures in Wonderland and the pinHeck games (Rob Zombie, Jetsons, Domino's): no settings page, so ticking it in
  the app turns it on, and word by word is the app's choice. The pinHeck display has no background to put behind the words, so they can cross the game's own art.
- Chicago Gaming, Pedretti: the runtime (`tools/padvm/padrules.h`) draws nothing on the display, so no captions.

## Quiet hours (PAD-2488)

Stern's QUIET HOURS (PAD-2320) for JJP, Spooky, Barrels of Fun, American Pinball, Dutch Pinball, Pinball Brothers,
Stern Spike 1, Chicago Gaming and Pedretti (the last three since PAD-2545).
`quiet_hours = 22:00 08:00 10` in title.cfg adds a "Quiet Hours" row, Off and On, Off by default. It is on JJP's
CUSTOM CODE page and on PAD's own settings page elsewhere. The hours and the volume are set in the app only. It
needs no custom mode, except on Spike 1, Chicago Gaming, Pedretti and Alice's Adventures in Wonderland: PAD's runtime
goes on those only with a mode, so every option there needs one. Pulp Fiction, Funhouse 2.0 and Alice draw no settings
page, so the hours always hold there.

While the row is On and the machine's clock is between the two times:

- The game plays no louder than the volume in the line, in the steps of the machine's own menu. A machine already set
  lower stays where it is. The sounds of PAD's modes are turned down with it.
- The knocker and the shaker don't fire, for the game or for a mode.
- The settings the operator saved are never written, so at the end time everything is as it was.

The two times may pass midnight. The same time twice is never quiet. The clock is read again every few seconds, so a
machine switched on inside the hours starts quiet. A clock before 2024 was never set, and the machine plays as usual.
The log says when the hours start and end.

How the volume is held, per runtime:

- JJP: the gain the game gives Allegro's master mixer. Headphones and Bluetooth keep their own volume. The coils are
  held at `Coil`'s own pulse and hold calls.
- Spooky and Barrels of Fun (Godot), Spooky Unity: the engine's master volume.
- American Pinball, Dutch Pinball, Alice Cooper, Rick and Morty: the sound card levels the game sets.
- Pinball Brothers: the program's own volume call.
- The shared rules engine (`tools/padvm/padrules.h`, `PR_HOST_QUIET`) keeps the hours for the four below. Each host
  gives it the clock, its volume and its coils:
  - Spike 1: the game's calls that set the main, center and master volume. The knocker and shaker are held at the
    game's own coil calls, so the operator's knocker test is held too. Headphones keep their volume.
  - Chicago Gaming and Tales of the Arabian Nights: the samples on their way to the sound card
    (`tools/padvm/padquiet_sdl.h`). The volume is a percent of what the machine is set to, and 50 sounds about half as
    loud. On Cactus Canyon the knocker is a sound, so the volume covers it. Monster Bash plays it as a sound by
    default and has a coil as well, which is held.
  - Funhouse 2.0: the volume line the game writes to its sound board (`#XLVOL`), and the knocker's coil line.
  - Alice's Adventures in Wonderland (Dutch Pinball): the samples, as on Chicago Gaming, and the coil messages on their
    way to the driver board. The card has no time zone and the machine takes the time from the internet, so the start
    line PAD writes sets `TZ` to the zone of the computer that made the update (`core/clock_zone.py`), daylight saving
    included.

Left out:

- Transformers The Pin: the game has no way to set the clock, and its volume is a knob on the machine.
- pinHeck titles (Jetsons, Domino's, Rob Zombie): no settings page of PAD's, so there is no row to switch.
- JJP's Avatar, Harry Potter and Sonic: no code of PAD's runs on them yet.

## Practice mode (PAD-2132)

Practice mode lets a player play one mode again and again, one ball at a time, without a full game.
`practice = on` in title.cfg turns it on (the Modes tab's Practice Mode tick box writes it).

Which play options need no mode of ours (PAD-2745). `play_alone()` in mkjjpmodes.py holds these rules, and the
builders, the Write tab and the Play options tab all ask it:

| Option | Goes on with no custom mode |
|---|---|
| `practice` | every title whose menu lists the game's own modes: JJP, Pinball Brothers, and (PAD-2747) Spooky, Barrels of Fun, American Pinball and Dutch Pinball, from `tools/spooky_emu/modes/practice_games.py`. Not The Wizard of Oz: no mode of its own can be started there. The pinHeck games and Alice's Adventures in Wonderland have no practice menu. Spike 1: Game of Thrones, Ghostbusters, KISS and WWE, whose port lists the game's own modes |
| `idle_pause` | where the game's own timers wait: on JJP only The Godfather, and not The Big Lebowski or Alice Cooper |
| `coop` | everywhere |
| `competition` | everywhere but Barrels of Fun, whose own draws are not seeded |
| `handicap` | with `handicap_ball_save` seconds set: they change the game's own ball save |
| `difficulty` | never: it changes our modes only |

Nothing else goes alone on Spike 1. None go alone on pinHeck titles, Chicago Gaming, Pedretti or Alice's Adventures in
Wonderland, or on a JJP title where custom modes can't run yet.

In attract, hold both flipper buttons about a second and a half (one second on JJP): a PRACTICE menu opens. The flipper
buttons step through NORMAL GAME, then our modes, then the game's own modes where the runtime can start
them (JJP's game types and modes, Pinball Brothers' modes, and the modes `practice_games.py` lists for
Spooky, American Pinball, Barrels of Fun and Dutch Pinball). Start plays the one shown. 30 s with no press
closes the menu. Holding the flippers on for 5 s opens PAD's settings page instead, as before.

A practice game is one ball. The picked mode starts when the ball reaches the playfield. On the
`practice_games.py` makers it starts 30 s after the ball was served if no switch says so. When the mode ends, or
the auto quit time passes, the flippers go off and the ball drains. Then the game ends, and the menu opens
again on the same pick, so Start plays it again.

Three rows set it up. On JJP they are on CUSTOM CODE under a PRACTICE heading. On the other makers they
are on PAD's settings page.

- **Practice Mode**: Off, On. On by default. Off hides the menu.
- **Practice Ball Save**: Off, 5 s to 60 s. Off by default. A ball save as each practice ball starts.
- **Practice Auto Quit**: Off, 5 s to 120 s. 15 s by default. The flippers go off when no flipper
  button is pressed for this long.

A practice game is never sent to the score feed or Insider Connected. The log says
`... was a practice game - not posted`.

Where it runs:

- JJP: every title. If a game has no flipper on/off byte the runtime can find, the flippers stay live and the ball plays
  until it drains; the log says `FLIPPERS LIVE`. The pick starts when the ball first hits a playfield
  switch, not at ball start, because a game like Guns N' Roses serves the ball some 15 s later. If no
  switch is heard in 30 s, it starts anyway. The game's own ball save ends when the practice ends.
- Pinball Brothers: every port. Its score is held at 0, so a practice game never makes a high score. A
  port stripped of `callset_disable_flippers` (Alien 4.1.2) keeps the flippers live until the ball drains.
  Balls per game is set to 1 while a pick shows, because the game reads it at Start. It goes back
  afterwards. A running ball save ends with the practice ball.
- Spooky: the Unity, Godot and P-ROC titles, with our modes on the menu. A practice score can still go
  into the game's own high score table there, because the score is the game's own.
- Barrels of Fun, American Pinball and Dutch Pinball: every port, with our modes on the menu (PAD-2357).
  The game's own high score table still takes a practice score. On The Big Lebowski Balls Per Game reads 1
  while a practice game runs, except in the game's bowling and wizard games, which set their own. That
  game turns the flippers on by itself at the next ball.
- Stern Spike 1: every game with a dot matrix display (PAD-2745). There is no menu of its own: the modes are the top row
  of PAD's settings page (both flippers for 5 s in attract), with Practice Ball Save and Practice Auto Quit under it. The
  right flipper steps through the modes, the game's own first and then ours, and Start plays the one shown. The pick
  starts once the game counts the ball as in play. Extra balls are off and the high score tables and the score feed are
  passed over. `tools/padvm/s1/practice_modes.py` names each game's modes; a mode whose code is not in a program is left
  out. Not on Transformers The Pin, which has no display to pick a mode on. `practice_row` and the other menu keys
  below do nothing here, so they are refused.
- Not on Chicago Gaming and Pedretti titles: a mode there starts only during a game a player started.
- Not on pinHeck titles. Their runtime has no hook to end a ball or turn the flippers off, so
  `mkspkmodes.py` leaves the `practice` key out of their title.cfg, and the Modes tab says why.

### The practice menu's order (PAD-2372)

The Start Menu tab arranges the menu, and writes these keys to title.cfg. With no `practice_row` the menu
is the usual one.

| Key | What it does |
|---|---|
| `practice_row` | One line of the menu, repeated in menu order: `<depth> [hide] <kind> [id] [\| name]`. |
| `practice_count` | Seconds with no button pressed before the menu closes, 10 to 120. 30 by default. |
| `practice_title` | The menu's heading. |
| `practice_normal` | The line that starts a normal game. |

`depth` is 0 to 4: a line belongs to the nearest folder above it with a smaller depth. The kinds:

- `folder`: a folder. It needs a name.
- `mode <id>`: one of our modes. The id is its .mode file's name, without `.mode`.
- `type <name>`: one of your game types, by its `game_type` text.
- `game <name>`: one of the game's own modes, by the name the machine's menu shows.
- `games`: all of the game's own modes that have no line of their own.

`hide` leaves the line off the menu. A name after `|` replaces the mode's own. Names are up to 31 plain
characters, without `#` or `|`. The menu reads up to 128 rows.

```
practice_count = 45
practice_row = 0 mode 1_kaiju_rush | Kaiju Rush
practice_row = 0 folder | Multiballs
practice_row = 1 mode 2_big_multiball
practice_row = 0 hide mode 3_test_shots
practice_row = 0 games
```

Both flipper buttons together open the folder that is lit, and go back out of it. Start plays a mode and
does nothing on a folder. A mode with no row goes at the end, so a mode made later is never lost. A row for
a mode that is gone, and a folder with nothing in it, are left out.

`core/practice_layout.py` is the reference. `padlayout.h` is the same thing for the C runtimes and the
other runtimes carry their own copy. `tests/test_pad2372_practice_layout.py` holds them to one answer.

## Accessibility (PAD-2138)

Two helps for players, the same as Stern's (PAD-1589, PAD-1607). Both are title.cfg keys (the Modes tab's
title settings write them), and both work with no `.mode` file at all.

- `colour_blind = off | red_green | blue_yellow`, `off` by default. On, it recolours every RGB insert the
  game lights, the game's own colours as well as our modes', so red-green (protanopia, deuteranopia) or
  blue-yellow (tritanopia) players can tell the shots apart. It is the hue remap of
  `core/accessibility.py` (`remap`): the brightest and dimmest channel are kept, so fades stay, and white,
  grey and dark inserts are left as they are.
- `lamp_colours = red ff8800, blue 00ff40`, off by default (PAD-2635). The project's own colours for the game's lit
  inserts, the changed ones only. See "The project's own lamp colours" below.
- `spoken_scores = on | off`, `off` by default. At each ball's end it says "player N" and the score, in
  words. In attract, holding the left flipper alone for 2 s says every player's last score again (not
  while a menu of ours is open). The same player at the same score within 30 s is said once, since a
  tilted ball can end twice.

The words are made by the app with this computer's own voice (Windows' speech, `say` on a Mac, `espeak`
on Linux) when the Modes tab builds or tries the card, as 34 short WAV files:
`speak/speak_NN_<word>.wav` in the mode folder (zero to nineteen, the tens, hundred, thousand, million,
billion, player, points). They are in `speak/`, not `sounds/`, because a project with no sounds of its own
empties `sounds/`. The checker ships all 34 or none. With no voice the build log says so and the card has
no words. The P-ROC and Godot runtimes then add no Spoken Scores row; the others keep the row and say nothing.

Two operator rows, each there only when the title turns its key on. On JJP they are on CUSTOM CODE under an ACCESSIBILITY heading. On
the other makers they are on PAD's settings page.

- **Color Blind**: Off, Red-Green, Blue-Yellow. Starts on the title's `colour_blind` choice.
- **Spoken Scores**: Off, On. Off by default.

Where it runs:

- JJP: every title. The runtime adds one more lamp layer of the game's own kind, at the top priority, with
  every lamp left clear. The game blends its layers into one colour per lamp, then calls each layer's
  render hook; ours, called last, remaps that blended colour in place before the game dims and sends it.
  So the game's colours, our modes' and the award layers all change, on the game's own thread. Where the
  blended array, its lamp count and the lamp table are is read off `render_all`'s code at start-up. The
  words play through the game's own sound path (`make_own_sound`), one after another; the ball-end hook
  is `HookBallEndFinish_` (with the Prologue/Begin hooks as fallbacks).
- Pinball Brothers: every port. The game's colour table (`lamp_colors`, 4 bits a channel) is remapped in
  place each tick, with the game's own values kept aside so Off puts them back. The words play on PAD's
  sound channel.
- Spooky: the Unity, Godot and P-ROC titles. On P-ROC and on Looney Tunes (Godot) every LED colour the
  game sends goes through the remap, its own and ours.
  On Unity the runtime hooks the call each title's LED code ends in (Warden's LED calls on Scooby-Doo, the
  serial queue's LED update on Beetlejuice, the board send on Halloween and Ultraman, the pinAPI and warden
  LED calls on Texas Chainsaw and Evil Dead), so the game's colours and ours change. The service menu's
  own LED tests on Beetlejuice and Scooby-Doo's colour-cycling effects keep the game's colours. The
  words play through each runtime's own file player.
- Barrels of Fun: every port. The runtime extends the game's lamp board nodes, so the lamp commands they
  send are remapped, the game's colours and our modes'. The service menu's lamp tests, and the lamp in the
  action button of Dune and Winchester, keep their own colours.
- Stern Spike 1 and Pedretti (PAD-2513): `colour_blind` only, on the titles with colour inserts: Game of Thrones,
  KISS, Ghostbusters and WWE WrestleMania on Spike 1, and Tales of the Arabian Nights. On Spike 1 the three LEDs of
  each RGB insert are recoloured where the node bus reads what to send, so the game's colours and ours change, and
  the game's own values are never written. On Tales of the Arabian Nights the game's lamp colour table is recoloured
  when the game starts and when the settings page changes the row; a light show that sets LEDs directly keeps its colours. There are no spoken scores: these
  games can't play a sound file of ours. Whoa Nellie, Can Crusher, Primus and the Chicago Gaming remakes have only
  single-colour inserts, so there is nothing to recolour.
- American Pinball and Dutch Pinball: every port, as Spooky's P-ROC titles. An LED with one colour is left
  as it is. On The Big Lebowski the words play at the game's own voice volume.
- Not on pinHeck titles. Their inserts are one colour each and the runtime plays only the game's own
  sounds, so `mkspkmodes.py` leaves both keys out of their title.cfg, and the Modes tab says why.

### The project's own lamp colours (PAD-2635)

Stern's Lamp colors (PAD-2609) on the other makers. The key names any of the game's nine colours (`red`, `orange`,
`yellow`, `green`, `cyan`, `blue`, `purple`, `magenta`, `white`) with the colour to show for it. `on` is the option ticked
with nothing changed yet. `off, red ff8800` keeps the picks of an unticked one.

- The maths is `core/lamp_colours.py` `remap_to`: a colour between two of the nine is blended from both picks, and a dim
  insert shows a dim version. `tools/padvm/lamp_map.h` and `tools/jjp_emu/jjp_access.c` carry it for C, and the P-ROC, Godot
  and Unity runtimes their own copy. `tests/test_pad2635_lamp_colours_parity.py` holds them to one answer.
- It works on the game's own colours, at the same place as `colour_blind`, on the same titles. A lamp of one colour stays as
  it is. A lamp a mode holds keeps the mode's colour.
- With a `colour_blind` preset on, the preset is shown and the map waits.
- There is no operator row, and a title with only this key still gets the runtime. Stern Spike 1, Tales of the Arabian
  Nights and Alice's Adventures in Wonderland are the exceptions: their runtime is only added with a mode.
- The runtime log names the first lamps: `lamp colours: lamp 12 shown ff8800 for the game's ff0000`, and
  `lamp 40 keeps the mode's own ff2000`.

## Your photos, clips and text cards in attract (PAD-2136)

The same idea as Stern's Attract tab (plugins/stern/attract_items.py), for JJP, Spooky,
Pinball Brothers, Barrels of Fun, American Pinball and Dutch Pinball games. The owner's pictures, clips and text cards play full screen on black,
as a round, every `attract_every` seconds while the game sits in attract.

- Files live in the title's mode folder, named alone. The Attract tab copies a picked file in,
  and makes it into a picture or clip format the game plays when it is not one already.
- A flipper button, a game starting, or an operator menu takes an item down at once.
- The checker (`mkjjpmodes.py`, `mkspkmodes.py`) refuses a file that is not in the folder,
  a 17th item, seconds outside 1 to 600 and a text card of more than 6 lines.
- A mode folder with attract items alone, and no `.mode` file, is a valid build.
- On JJP an item can have a sound (PAD-2836): `attract_item = team.mp4 12 sound=team_mp4_own.ogg`,
  `attract_item = text 8 sound=music.ogg WELCOME`. The sound is a file of the mode folder (`ogg`, `wav`, `flac`).
  It starts with the item and stops with it. The game's music, speech and fanfares are quiet meanwhile; its
  effects are not, so a coin and Start are heard. A clip's own track is not read from the clip: the Attract tab
  cuts it out into `<clip>_<ext>_own.ogg`. The other makers' checkers refuse `sound=`.
- `attract_champions = off` leaves our champion score tables out of attract.

Runtimes:
- JJP: `jjp_attract.c`, inside `jjpmodes.so`. It logs `attract items: N, a round every S s`,
  then `attract item N up: ...` and `attract item N down: <why>`. With a sound: `attract item N sound: <file> plays`,
  then `... stopped`.
- Pinball Brothers: `tools/padvm/pbmodes.h`. Any coin-door button keeps items away for 600 s,
  as the game has no known service-menu flag.
- Spooky: P-ROC, Unity and Godot titles. On Unity any coin-door button keeps items away for
  300 s, as the game has no service-menu signal. Not on pinHeck titles: their dot-matrix display is run
  by its own chip, with no files to show. Not on Alice Cooper: its screen is a separate player.
- Barrels of Fun (PAD-2358): the Godot runtime Looney Tunes uses, `pad_modes.gd`: `png`, `jpg` and `ogv`.
- American Pinball (PAD-2358, PAD-2375): the P-ROC runtime, `padmodes_proc.py`: `png`, `jpg` and `mp4`. Hot Wheels,
  Galactic Tank Force and BBQ Challenge draw through the maker's own player, apiav; `padapiav.py` sends it our screen.
  `music_duck` is refused there: the player does not say when a callout ends.
- Dutch Pinball's The Big Lebowski (PAD-2358): `padmodes_dp.py`: `png`, and `cdmd`, the game's own clip format, which
  the app makes from any clip up to 120 seconds long.


## Balls and coils (PAD-1353)

Everything goes through the game's own engine, the same exported calls on every
title that can run modes (`can_balls` and `can_coils` in its port report):

* **Balls.** The engine keeps one ball saver: "keep N balls in play for T".
  `mb_request_balls_into_play(N, T)` starts it or raises either, and while it
  runs it serves balls until N are in play and serves back any that drain. Read
  off Wonka's decrypted code, the game's own ball save is that call with the
  balls in play now, and its add-a-ball is `mb_add_balls_into_play(1, 2 s)`; a
  mode's `multiball`, `ball_save` and `add_ball` are the same calls. A multiball
  of the mode's own does not make it pause (the game's multiballs still do).
* **Coils.** A coil is a named `coil_*` global in the engine's `coil_table`. A
  pulse is `Coil::coil_pulse`; a hold is `Coil::coil_duty(ms, pattern, 32)`:
  the game's realtime loop plays the 32-step on/off pattern for that long and
  then turns the coil off itself, so the engine bounds every hold even if the
  runtime stopped (measured on Wonka 03.03). The runtime ends a hold sooner
  when it should, and at its time at the latest, from a watchdog thread of its
  own that checks every 5 ms and does not depend on the mode ticking (the game
  stops a mode's run proc at the ball's end); `Coil::coil_off` turns it off.

The limits are in the runtime; no mode file can raise them (the guardrails of
Spike 2's PAD-381):

| Limit | Value |
|---|---|
| Coils a mode may never fire | the game's own ball handling, flippers and power, by name: `flipper`, `trough`, `autolaunch`, `auto_launch`, `autoplunge`, `plunger`, `sling`, `jet`, `bumper`, `stepper`, `relay`, `power`, `ticket`, `null`, `motor` (the shaker motor excepted), and whatever coil the game's `hook_trough_coil`, `hook_autoplunger_coil` or `hook_trough_jam_coil` names |
| Coils a mode may hold | names with `magnet`, `divert`, `post`, `gate`, `shaker`, `flash`, `lamp`, `light` or `led`; every other allowed coil is pulse only |
| A pulse | never longer than the coil's own pulse (1000 ms at most); 250 ms between two pulses of one coil; 20 a minute per coil |
| A hold | 100-5000 ms, timed by the engine itself; at most 16 of 32 steps on; 3 s off between holds of one coil; 6 a minute per coil |
| Off | at its time, the mode's end or pause, the ball's end (tilt included), from the watchdog |
| The game always wins | a coil the game is driving is not fired or held (`the game is driving it`); a hold the game takes over is left to the game, with no off sent over it |
| No ball in play | nothing is fired or held |

The port report lists every named coil with what a mode may do (`coils`:
`pulse`, `hold`), by the same name rules (`jjpport.py` `COIL_NEVER`,
`COIL_HOLDABLE`, `COIL_ANYWAY`; a test keeps them equal to the runtime's), and
`mkjjpmodes.py check --port` refuses a coil the mode may not use.

## Balls on the playfield page: shot routes (PAD-1975)

A play-through can fly real-looking balls on the playfield page. A ball rests
on a flipper, the flipper flips, and the ball travels a named shot (a ramp, an
orbit, the scoop) at a pinball's speed. It makes each switch as it reaches it,
so the game scores the shot as if a player had made it. A ball the game holds
(a scoop, a lock) waits there until the game kicks it out. Plunge, drain and
the game's own multiball show as balls too. This is not collision physics: a
ball goes where its route says, every time.

**Where the routes live.** One JSON file per title:

| Platform | File | Instead |
|---|---|---|
| JJP | `tools/jjp_emu/routes/<title>.json` (`Godfather.json`) | `JJP_ROUTES=<file>` |
| Spike 2 | `tools/spike2_emu/routes/<game>.json` (`godzilla_pro.json`) | `PAD_ROUTES=<file>` |

Every Spike 2 title whose tables place its switches on the playfield picture
has a file, and so do Godfather and Wonka. Godfather and both Godzillas have
been corrected by hand; the rest are drafts, so check a shot's path before you
rely on it. A title whose tables place nothing (Aerosmith, Elvira, Foo
Fighters, Guardians, Led Zeppelin, Mandalorian, Munsters, Rush, Sword of Rage,
Turtles, Venom, and JJP's Guns N' Roses) has no playfield picture, so it has no
routes.

**A first draft, then fix it by eye.** `ballpath.py draft` writes a first file
from what the tables know: where the switches and flipper coils are, and what
the switches are called. `show` draws a file over the playfield picture, each
route in its own colour, so you can see where a path cuts across the table:

    python tools/spike2_emu/ballpath.py draft --devices jjp_devices.json --pf pf_image.png --title Godfather --out Godfather.json
    python tools/spike2_emu/ballpath.py draft --tables <rig>/dump/tables/godzilla_pro --title "Godzilla Pro" --out godzilla_pro.json
    python tools/spike2_emu/ballpath.py draft --devices /var/tmp/jjp_dump/Wonka/devices.json --pf pf_image.png --title Wonka --out Wonka.json
    python tools/spike2_emu/ballpath.py show Godfather.json --devices jjp_devices.json --pf pf_image.png --out preview.png

The draft gets the shape roughly right and the details wrong. Move the points
onto the lanes and ramps in the picture, then run `show` again.

**The file.** Coordinates are pixels on the playfield picture.

* `flippers`: `left`, `right` (and `upper_left` / `upper_right`), each a
  `pivot`, the bat's `tip` at rest, its tip when `up`, and the `button` switch
  pressed when it flips.
* `places`: `trough`, `lane` (the shooter lane), `lane_top`, `drain`.
* `eject`, `plunge`, `drain`: the paths a ball takes from the trough to the
  shooter lane, up the lane onto a flipper (`to`), and down into the trough.
* `routes`: the shots, by name. Each has `from` (the flipper that shoots it, or
  `any`), `v` (its speed off the flipper, inches a second, about 100-130),
  `path`, and `to`: a flipper, `back` (the flipper that shot it), `hold` or
  `drain`.

A path is a list of points, each one of:

* `"switch_x"`: the switch's place; the ball makes the switch there.
* `"~switch_x"`: the switch's place, passed without making it.
* `"@lane"`: a place from `places`.
* `[x, y]`: a point on the picture.
* `{"at": <any of those>, ...}` with `"lift"` (inches above the playfield: a
  ramp or wireform), `"v"` (the speed there: a ramp's top is about 40), or
  `"hold": {"until": "coil_x", "max_s": 12}` (the ball waits there until that
  coil fires, or `max_s` seconds; Spike 2 waits `max_s`).

A target with no route of its own needs none: `shoot drop_target` flies a ball
up to that switch and back to the flipper it came from.

**The steps.** In a play-through steps file (JJP's `jjpdrive.py`, Spike 2's
`balldrive.py`):

* `shoot <route>`: the ball on the route's flipper flies it, and the next step
  waits until it lands. `shoot <route> &` does not wait, so two balls can fly at
  once in a multiball.
* `make <route> <regex>` (JJP): shoots the route, up to five times, until a new
  line in the runtime log matches. The run fails if none does.
* `plunge`: the ball in the shooter lane goes up the plunge path.
* `drain`: a ball rolls down between the flippers into the trough
  (`drain 3` on Spike 2: three of them).
* `settle [s]`: wait until no ball is moving (30 s at most).
* `auto [game | <n> shots | <s>s]`: the auto-player plays (PAD-1978). It
  plunges each ball the game serves, and for each ball resting on a flipper
  picks a shot from that flipper's routes: shots it has not made yet first,
  never the same one twice running. Now and then (`PAD_AUTO_MISS`, 0.12) it
  lets the ball drain, so a game ends. `auto` alone plays until the game is
  over. On Spike 2 it starts a game when no ball is anywhere. JJP waits for
  one started by hand (it needs coins). `PAD_AUTO_SEED` makes its picks
  repeatable. balldrive's `--stop-file` ends it early.

Multiball needs no step of its own: when the game serves more balls, they
appear in the shooter lane and fly up the plunge path. `shot <png>` is still
the screenshot step; `shoot` is the ball.

On a Spike 2 rig, `routecheck.sh` boots a title, starts a game and plays every
route in its file once (`rigbatch.sh --speed 1 <list> -- bash routecheck.sh`).
With `PAD_BALL_STEPS` naming a file that says `auto game`, it lets the
auto-player play the game instead.

**On the page.** The playfield page has a PLAY & FILM section under BALLS.
*Auto-play* runs the auto-player until the game is over (*Stop auto-play*
ends it), with what it is doing on the line below. *Record film* films the
page's playfield, with its lights and balls, until it is pressed again. The
film is saved in the Videos folder under `PAD films`, named for the title and
the time. *Show film* opens that folder with the film picked. The page records
it itself (MediaRecorder): MP4 where the window can, else WebM, which is turned
into MP4 when ffmpeg is on the PATH (or `PAD_FFMPEG`). `PAD_FILMS` picks
another folder.

## Spike 2's rules (PAD-1508)

What Spike 2 modes could do that these could not, now the same words on every runtime: JJP
(`jjpmodes.c`), Spooky's four (Unity, Godot, P-ROC, pinHeck; `docs/plans/spooky_modes.md`), Barrels of
Fun's, which is Spooky's Godot runtime in BoF's games (`docs/plans/bof_custom_modes.md`, PAD-2156), and
Pinball Brothers' (`tools/padvm/pbrules.h`; `docs/plans/pb_custom_modes.md`, PAD-2366).
The gap analysis: `docs/plans/pad1508_spooky_jjp_gap_analysis.md`. Pinball Brothers does
not run `penalty`: a mode there can only add points.

| Key | Default | Meaning |
|---|---|---|
| `shot_points` | none | `<switches> <points>`, a line each (up to 8): a hit of one of these switches pays these points instead of `points`, and scores even when it is not in `shots`. The first line holding the switch wins |
| `points_ladder` | fixed | `rising`: the Nth scoring shot pays N x its value (Spike 2's rising award) |
| `end_shots` | none | switches whose hit ends the mode (scoring first if it is a scoring shot) |
| `penalty` | none | `<switches> <points>`, a line each: a hit takes the points away, never below 0. Only where the game's own score call takes points away: Spooky's P-ROC titles. JJP's engine exports only `score_add_to_player_up` and Spooky's Unity, Godot and pinHeck and Pinball Brothers' award calls only add, so the check refuses it there by name |
| `start_max` | 0 (no limit) | starts at most this many times a game |
| `cooldown` | 0 | seconds after its end before it can start again; a new game clears it |
| `start_also` | none | `<switches> [hits]`, a line each (up to 3), on top of `start`: these too must be hit (`hits` times, 1 when absent), in any order, before the start shots start it. Counted like the start count (`start_count_reset`) |
| `start_needs` | none | `<a mode of ours> [ball|game]`: its starts count only once that mode (by its `name`) has run this ball or this game (game when absent) |
| `combo_seconds` | 5 | `0` now means no time limit: the `start_combo` switches in order, however long between them |
| `sound_at` | none | `<seconds left> <sound>`, a line each (up to 8): plays when the time left reaches that number, once a run (a countdown). The game's sound or a file of the mode's own, as the other `sound_*` keys |
| `sound_shot_every` | 0 (every shot) | the shot sound on every Nth scoring shot only |
| `in_place_of` | none | the game's modes (as `start_after` names them, without `any`): when the game starts one of them, this mode starts instead and the game's never runs (Spike 2's `in_place_of`). It is a start rule of its own. JJP: the hold gate refuses the game's start and the start tick starts ours (not on The Wizard of Oz's proc engine, which has no Mode class). Spooky: P-ROC, where every game mode goes through SkeletonGame's `game.modes.add` first, and Unity and Godot, where the runtime looks at the game's start of a mode first (PAD-2042); pinHeck sees a game mode only once it runs, so its check refuses it. Barrels of Fun: the game's `Modes.add` is looked at first; the trough, service, attract and other modes that run the game are refused by name (the port's `place_never`, PAD-2156) |
| `inside` | none | `<a mode of ours>`: starts only while that mode runs and ends when it ends (`the mode it runs inside ended`), Spike 2's `inside`. Spooky and Pinball Brothers only: ours run side by side there. JJP runs ours one at a time, so its check refuses it |
| `lamp_pattern` | blink, or solid with `lamp_blink = 0` | `solid`, `blink`, `pulse` (the colour rising and falling) or `chase` (one lamp at a time, in the `lamps` line's order); `lamp_blink` is its rate (flashes, pulses or chase steps a second) |
| `colour_blind` | off | title.cfg: `red_green` or `blue_yellow` recolours the game's RGB inserts and ours (Spike 2's COLOR BLIND row). See Accessibility (PAD-2138). Not on pinHeck |
| `lamp_colours` | off | title.cfg: `red ff8800, blue 00ff40` shows the game's lit inserts in your colours. See Accessibility (PAD-2635). Not on pinHeck |
| `spoken_scores` | off | title.cfg: `on` says each player's score at ball end in the computer's voice (Spike 2's SPOKEN SCORES row). Not on pinHeck |
| `quiet_hours` | off | title.cfg: two times and a volume, for a quieter machine at night. See Quiet hours (PAD-2488). Not on pinHeck |

Each refusal says why: `start_max`, `cooldown`, `start_needs` and `start_once` log `not counted -
<why>`, and a start whose `start_also` lines are not met yet logs `waiting for N start_also
line(s)`. A proof run can log what a `pulse` or `chase` puts: `JJP_MODS_TRACE_LAMPS=1` (JJP), or a
`trace_lamps` file in the mode folder (Unity, Godot).

**Proven** 2026-11-22, the same three modes on each (hidden, muted): Scooby-Doo (Unity) and Looney
Tunes (Godot) on their rigs, Jetsons (pinHeck) in the PIC32 emulator from a PAD-built update, P-ROC
by the stand-in SkeletonGame in `tests/test_pad1508_spike2_rules.py` (and pinHeck's compiled runtime
on Unicorn there). `inside` the same way on all four Spooky engines (run 2), and `in_place_of` on Rick and Morty's
rig: the game's `Skillshot` held off at the ball's start, ours started and scored in its place, the
game played on. **JJP, Wonka 03.03 with its own key** (hidden, muted, 2026-11-22; `proof/pad1508`, driven by
`jjpdrive.py`, the switch matrix's ball feeder run headless): RULES B refused until RULES A had run
(`start_needs`); A's start shot waited for its two `start_also` hits; the ladder paid 1,000,000,
2,000,000, then the left ramp's `shot_points` 3,000,000 x 3 through the game's own scoring;
`sound_at` played at 25 and 22 s left; the factory target ended it (`end shot`); `cooldown`
refused a restart (`8 s left`); B then started and pulsed its lamp (levels rising and falling once
a second); the untimed combo started C across a 7 s gap; A ran a second time and `start_max`
refused a third; and when the test switch started Candy Lane the gate held it off (`HELD OFF the
game's mode cl_mode`) and RULES D started in its place. A's lamps chased 0, 1, 2. Wonka is not on
free play: a rig game needs coins before Start, once the game is in attract.
**Pinball Brothers, Predator 1.0.1** (hidden, muted, 2026-12-24; `tools/pb_modes/proof_pb2366.sh`): every
rule but `penalty`, and `start_on` with `last_ball`, `ball_saved`, `extra_ball` and `multiball_end`.

## A wizard mode and a game type (PAD-1512)

A JJP wizard mode is earned by playing the game's other modes: Godfather's cut Kiss the Ring
was to come after all 16 of the modes its stained-glass panes stand for (the 12 jobs and 4
multiballs). These keys make that rule, show the panes as they light, and let a player pick the
wizard mode on an attract menu, as Stern's start menu offers a game type. They work on every JJP
title that runs modes (each title's port report says so under `played`).

```
# 3_kiss_the_ring.mode - Godfather 02.03 (modes/wizard_examples/Godfather-v02.03)
start_all = BoxingMode PursuitMode ... CompoundMB FiveFamiliesMB SicilyMB TurfWarMB
game_type = KISS THE RING
progress = BoxingMode pane_boxing.png pane_boxing_grey.png
multiball = 4 30
seconds = 0
sound_start = se_VO_GF_Narrator_KissTheRing1
```

| Key | Default | Meaning |
|---|---|---|
| `start_all` | none | the game's modes and multiballs (their globals, e.g. `cl_mode`, or their classes, e.g. `CandyLaneMode`, `GobstopperMultiballRule`; on The Wizard of Oz its mode procs), up to 32: the mode starts once the player up has played every one of them this game. It is a start rule of its own |
| `start_all_count` | every one | how many of them start it (`12`: any 12 of 16) |
| `progress` | none | `<one of its start_all modes> <picture> [<unlit picture>] [x y w h]`, a line each (up to 32): the progress board. Each line's picture is drawn when the player up has played that mode toward the next start, else its unlit picture (if it has one), in the lines' order, in the line's own box (four numbers after its pictures, percent of the screen; PAD-1515) or else the shared `progress_at` box |
| `progress_picture` | none | a picture of the mode's own drawn under every line, in the `progress_at` box (PAD-1948): the whole board unlit, each line's picture then one lit piece of it. Godfather's stained-glass window is one picture and 16 panes of the same size |
| `progress_at` | 0 0 100 100 | the shared box of every line without its own, `x y w h` in percent of the screen, as `picture_at` |
| `progress_seconds` | 5 | how long the board shows: when a game mode that lit a picture ends, and at a ball's start once one is lit |
| `game_type` | none | the mode's line on the attract menu (up to 9 a folder): a game started with it picked starts this mode on each player's first ball. It is a start rule of its own |
| `game_over` | no | `yes`: a game started as this game type ends when the challenge ends, won or lost, and goes back to attract (PAD-1992). Only with `game_type` |
| `score_table` | 0 (none) | how many places (1 to 10) the mode's own high score table keeps: the mode's totals only, kept across power cycles, shown in attract. With `game_type` only the games picked as that type count; without one each player's best run in any game but a practice one does (PAD-2491, on JJP PAD-2536) |
| `score_table_title` | the mode's name + HIGH SCORES | the table's heading |
| `score_table_picture`, `score_table_picture_at` | none, 0 0 100 100 | a picture drawn under the table, and its box |
| `score_table_at` | 20 8 60 84 | the table's panel, `x y w h` in percent of the screen |
| `score_table_panel_color`, `score_table_title_color`, `score_table_line_color` | 000000c8, the mode's title and value colours | the panel and the text colours |
| `score_table_font_title`, `score_table_font_line` | the mode's `font_title`, `font_value` | the heading's and the lines' fonts |
| `score_table_every`, `score_table_seconds` | 45, 8 | in attract the table shows for this many seconds, every this many seconds |

* **Played** means the game started it for that player: one of the game's `Mode` or
  `MultiballRule` objects whose `is_running` went from false to true with a ball in play (on The
  Wizard of Oz, one of its mode procs coming up). The runtime reads them from its start-rule tick
  on the game's proc thread, as `start_after` does; nothing of the game's changes. Modes that run
  from a ball's start (a title's always-on modes) are not counted. Each player's plays are their
  own and a new game clears them all.
* **The start.** When the player up has played `start_all_count` of them the start is raised
  (`"<mode>" start raised: player N played ...`), and the mode starts at the first free moment of
  the ball, as any start rule's does: usually as the last game mode ends. When it starts, that
  player's plays toward it start again from none, so it can be earned again. A raised start the
  ball's end dropped is raised again at that player's next ball.
* **The board** is drawn while a ball is in play, no mode of ours runs and no game mode is on the
  screen. A pane lit while a game mode ran shows when that game mode ends, not over its intro.
* **The menu.** In attract, hold both flipper buttons a second: the menu opens over the game's
  attract with the normal game first and every `game_type` after it. The flipper buttons move
  through it; Start starts the game as Start always does (credits as the game asks), with the
  picked line as its game type. On a title with an Action button, Action starts it too, exactly as
  Start does: the same credits, the same game, and a normal game when NORMAL GAME is picked
  (PAD-2028). With the menu closed, Action does what it always did. Thirty seconds without a button closes it (a normal game). The
  buttons are read through the engine's own `jjpe_is_left_flipper_pressed` /
  `jjpe_is_right_flipper_pressed`, the calls its own menus use, and the menu is attract's only
  (the state its `HookAttractModeStart_` list ran in; its `HookDiagStart_` list turns it off for
  the service menu). A game type game is a game like any other: its scores and audits count.
* **The menu's look** is the title's, all in title.cfg (the Modes tab's title settings), so every
  game type folder can dress it as its game: JJP games draw their screens in code, so there is no
  scene file for an editor to open, and these keys are what a mode's own screen has (`panel_color`,
  `font_title`, `picture`, `picture_at`).

  | title.cfg key | Default | Meaning |
  |---|---|---|
  | `game_type_title`, `game_type_normal` | GAME TYPE, NORMAL GAME | its heading and the normal game's line |
  | `game_type_hint` | FLIPPERS TO CHOOSE - START TO PLAY (START OR ACTION TO PLAY on a title with an Action button) | the line under the choices; `none` hides it |
  | `game_type_at` | centred, as tall as its lines | its box, `x y w h` in percent of the screen; the whole layout (text too, in the built-in font) scales into it |
  | `game_type_panel_color` | 000000e0 | the panel; `00000000` for none (a picture of ours can be the frame) |
  | `game_type_bar_color` | ffdc00 | the bars along its top and bottom; `00000000` for none |
  | `game_type_title_color`, `game_type_item_color`, `game_type_pick_color`, `game_type_hint_color` | ffdc00, 9a9a9a, ffffff, c8c8c8 | the heading, the lines, the picked line, the hint |
  | `game_type_pick_bar_color` | ffffff38 | the bar behind the picked line; `00000000` for none |
  | `game_type_font_title`, `game_type_font_item`, `game_type_font_hint` | the built-in font | one of the game's own fonts (the same names as `font_title`), drawn outlined as the game draws them |
  | `game_type_picture`, `game_type_picture_at` | none, 0 0 100 100 | a picture of ours (png or jpg in the mode folder) drawn under the panel, fitted into its box: a full-screen backdrop, a logo, a frame |
  | `game_type_title_at`, `game_type_lines_at`, `game_type_hint_at` | where the menu puts them | the heading's, the lines' and the hint's own boxes, `x y w h` in percent of the MENU's box (PAD-1515). The lines share their box's height, a row each, the picked line's bar across the box; each text is fitted into its place as `title_at` is |

  Proven on Wonka 03.03 (2026-11-23, `proof/pad1512/look`): the menu moved to the right in a frame
  picture of ours with the panel and bars off, in Wonka's own menu fonts and new colors and words;
  every line, in a game font or the built-in one, is centred in its row.

* **In C++** (API 2): `game_mode(name, cls, started)` is called whenever one of the game's modes
  or multiballs starts or ends in a game, whether the mode runs or not (`jm_start()` works there),
  and `jm_player()`, `jm_played(name)` and `jm_all_played()` say who is up, whether they have
  played a game mode this game and how many of the mode's `start_all` modes they have toward its
  next start. A library built for API 1 still loads. The Blocks editor has the same as **When the
  game starts / ends <mode>** and the value **the player's start_all modes played**.

* **In C++** (API 4, PAD-1948): `jm_video(file)` and `jm_picture(file)` show another video or picture of the mode
  folder from then on (`""`: none), in the form's `video_at` / `picture_at` box: a clip a phase. The frame pass makes
  the change. Set them in `start()`: the form's own are what a run starts with only until the code first changes them.
  `jm_sound` also plays a file named on the form's `sound_files` line.
* **The stage** (API 5, PAD-1948), for a mode staged like one of the game's own. 12 **layers** (0 is drawn first)
  each show one video or picture of the mode folder, over the mode's own video and picture: `jm_layer(layer, file,
  JM_ONCE | JM_HOLD | JM_LOOP)` (a clip played once leaves its layer empty; `JM_HOLD` keeps its last frame),
  `jm_layer_at(layer, x, y, w, h)` (percent of the screen; the picture keeps its shape, centred),
  `jm_layer_move(..., ms)` glides it there, `jm_layer_fade(layer, percent, ms)`, `jm_layer_off`, `jm_layer_busy`.
  A WebM with transparency shows what is under it: the runtime decodes VP8/VP9 with the game's libvpx decoders,
  which keep it (FFmpeg's own drop it). 16 **text lines** (0-15; 8 before API 13, PAD-2029) in the game's fonts: `jm_text(line, text)`,
  `jm_text_at`, `jm_text_look(line, "font_...", rgb)`, `jm_text_fade`, `jm_text_count(line, from, to, ms)` (a
  number counting up, with commas), `jm_text_under(line, layer)` (a clip on that layer covers the text).
  `jm_panel(0)` hides the form's panel. **The game's score bar** (API 9, PAD-1987): `jm_hud(layer)` keeps the
  game's own bar (its crest, player, score, balls to go and credits) over the layers below `layer`; layers from
  `layer` up, the panel and the text over everything are drawn over it, so a full-screen film on a top layer still
  covers it. `jm_hud(12)` keeps it over every layer, `jm_hud(0)` covers it; `hud = yes` on the form is `jm_hud(12)`
  from the start, and works on a mode with no code too: its picture and video go under the bar. It returns the
  bar's top in percent of the screen (Godfather: 81, Guns N' Roses: 70.5), so the stage is laid out
  above it; 100 when the title's bar isn't known (`hud_bar` in title.cfg), and then nothing changes. The game draws
  the bar last: on each frame the stage's lower layers go in just before the game's first wide draw in the bar's strip,
  or its first draw of the bar's own part (Guns N' Roses paints the bar's dark backing into its stage picture, so
  the mode's screen shows behind its words; its PLAYER 1 label is drawn in a way the runtime can't see, and is covered)
  (on the screen, or in the full-screen picture Godfather draws its frame into, placed to match), so the bar lands
  on top of them. Above the strip the stage is drawn again at the flip, over black, so nothing of the game's own
  screen shows there. While the game's own screen has no bar (Godfather's family chooser, a film of the game's) the
  stage covers the whole screen, and the bar is back a frame or two after the game shows it again.
  **A game type's start has no gap**: from the moment a game type is picked until its mode is on the screen, with
  its first films up and its fades done (at most 5 s), the screen under it is black.
  **A layer's change has no gap**: when a layer's file changes to a video, what it showed (a picture, a held last
  frame, a looping clip) stays, where it was, until the new video's first frame is ready (at most 1.5 s), so
  nothing under it shows between them; `jm_layer_off` then `jm_layer` in the same tick is the same change. A
  picture is read at once; `jm_layer_off` alone takes the layer off at once. `jm_linger(ms)` from `end()` keeps the stage up after the mode: a total
  screen; the mode's music plays on under it. Cues by the clock go in `tick()` (ten a second) against `jm_ms()`. The checker reads every picture and
  video file name in the code against the mode folder.

**Every title that runs modes** has all of it, read off its own game program 2026-11-22 (`played` in
its port report): Guns N' Roses and CHAKA's LE, Elton John, Godfather, Pirates, Wonka, Dialed In, The
Hobbit and Toy Story count their Mode classes and their multiballs (10 to 40 names each); The Wizard of
Oz counts its 27 mode procs (no MultiballRule there). Every one exports the flipper button calls and the
attract and service menu hook lists.

**Examples, not starters.** Nothing in the runtime or the app is written for one game: a wizard mode
is a `.mode` file like any other. The wizard examples are in `modes/wizard_examples/<title>/`, one a
title (`3_wizard.mode`: four of the title's own modes played, or PAD WIZARD on the menu; Godfather's
is `3_kiss_the_ring.mode`, below). They are not in the starter folders (`modes/examples/`), which are
copied into a person's own mode folder the first time and every mode in them runs: copy one into your
mode folder (**Open the mode folder**) to use it.

The Godfather example uses the game's own Kiss the Ring sounds, which the game still loads
(`se_VO_GF_Narrator_KissTheRing1`-`3`, `...Champion1`-`2`, the two `BadGuyHit` fanfares); its art
and music are files of the extract (`graphics/Attract Mode/Kiss the Ring Progress/`,
`sound/music/BG_WizardMode_KissTheRing.ogg`), copied into the mode folder for `progress`, `video`
and `music`.

**Proof, Wonka 03.03 in the emulator with Wonka's own key** (hidden, muted, 2026-11-22;
`proof/pad1512`, `run.sh` and `steps.txt`, every wait met): in attract, both flipper buttons held 1.6 s
opened the menu over the game's attract (`game type menu OPEN`); the right button went to WIZARD GAME
and PRACTICE GAME, the left back and the right again; coins and Start started the game with `game type:
PRACTICE GAME`, and PRACTICE started on player 1's first ball and ran its 6 s. Then the test hook started
three of the game's own: Candy Lane (`cl_mode`, named by its global), Mike Teavee (`MikeTeaveeMode`, by
its class) and the Gobstopper multiball (`gobstopper_mb`, a MultiballRule): each counted for player 1
(`1 of 3`, `2 of 3`, `3 of 3`), the board (three panes, the played ones lit, the others grey) showed
for 4 s as each game mode ended, and the third raised WIZARD's start, which waited for the multiball
(`waiting for gobstopper_mb`). The rig's game counted the multiball's balls until the ball ended, so
the start was dropped and raised again on the next ball (`a start not made last ball`), and WIZARD
started there; player 1's plays toward it started again from none; a Candy Lane start while it ran was
held off (`HELD OFF the game's mode cl_mode`); its 15 s ended it. The probe's code (API 2) logged every
start and end with `jm_played` true by global and by class. The runtime found Wonka's 20 game modes and
its 7 multiballs by name (`played: watching`).

**Test hook** (proof runs only): `JJP_MODS_TEST_GAMEMODE=<global>,<global>...` with
`JJP_MODS_TEST_SWITCH=<switch>,<switch>...` starts each of the game's modes or multiballs from its
own switch, and `JJP_MODS_TEST_END_SWITCH` ends whichever runs.

### A challenge game, and a mode's own score table (PAD-1992, PAD-2536)

A `game_type` mode can be a challenge of its own: `game_over = yes` makes the game it starts end
with it, and `score_table = 5` gives it its own high score table. A mode with no `game_type` can have a
table too, of its best runs in any game. Any title can use them; Kiss the
Ring on Godfather 02.03 does.

* **The game ends with the challenge.** When the challenge ends, won or lost, the flipper buttons
  go off at once and the game's own modes are held off while the balls drain. No ball comes back
  into play (PAD-2437): the ball save ends with the balls it still owed, the mode serves none, the
  ball search waits 20 s, and a ball in the shooter lane stays there until it is the last one. That
  one is launched, with the flippers dead, so the game can end. The engine ends a ball only on a
  valid playfield (enough switches hit since the launch), so a challenge over before that makes it
  valid (`valid_playfield_force_valid_playfield`): the ball would never end otherwise. At the ball's
  end (its `HookBallEndFinish_` list, run straight before `game_flow_advance_player` decides what
  comes next) the runtime drops any extra balls and the player's balls left; the next player plays
  their challenge in turn, and after the last one the game ends and goes back to attract
  (`challenge game: ... the game ends here`). The game has two ways of counting balls and both are
  handled: with reserve balls play on (`game_flow_game_is_reserve_balls`, on by default on Godfather
  02.03) it goes on while a player has balls left (`game_flow_get_balls_left_player_num`'s array),
  else by the ball number against balls per game, which the runtime raises to the last ball. The
  flippers come back at the next ball's start. The challenge ball is the only one the player gets,
  so from its start the display says so (PAD-2070): with reserve balls play the player's balls left
  go to none at the ball's start, and again if the game raises them (`... ball(s) left dropped at its
  start`), so the status bar shows the last ball; with the ball number the runtime raises it to the
  last ball at the start. The ball save still serves drained balls back. A
  mode earned inside a normal game, or one started as another game type, ends as it always has. The
  game's scores and audits count the challenge game as before.
* **None of the game's own tables.** A challenge game goes on no table of the game's: not its high
  scores or Grand Champion, not Today's High Score, not its mode champions. Those stay for full games.
  The game's tables are the list `HighScoreToDate::hstd_list`; each gets its own copy of its vtable
  whose `enabled()` says no from a challenge game's start till attract, and as before otherwise.
* **What counts.** With a `game_type`: each player's challenge, in games picked as that type only.
  Without one (PAD-2536): each player's best single run in any game, another mode's challenge game
  too, but never a practice game. A run still going when the last ball drains counts with the points
  it has: an `ends_on = clock` mode is only finished in attract, after the game took its scores. In
  a normal game the game's own tables stay on, and one entry of initials serves them and ours.
* **The table** keeps the mode's total (its points, as its end screen shows) for each
  player, never the game's score. It is a text file in the game's own kept folder,
  `/jjpe/perm/padmodes/<mode file>.scores` (`JJP_MODS_PERM` moves it), written whole and renamed
  into place, so it survives power cycles and PAD updates. A new machine shows `---` in every place.
  It is cleared when the game's high scores are reset in the service menu (its
  `HookHighScoreReset_` list).
* **Initials, on the game's own entry screen.** The table is one more node on the game's list, an
  object of the runtime's with the 13 calls the game makes on a table (`check_for_winners`,
  `get_winner_entry`, `store_winner`, `title`, `get_score`, `get_initials` and the rest) over the
  `.scores` file. It is enabled only in a game that counts for it. So at the game's end the
  game's own code finds the winner, runs its own initials entry (its buttons, its timeout, 3 or 11
  letters as its setting says) and its award screen, then hands the initials to the table. The entry
  is titled `<game_type> #<place>` (`KISS THE RING #1`), or with the mode's `title` when it has no
  `game_type`. No credits are awarded for it. Then attract
  shows each table with a new place once, one after another, with the best new place lit.
* **In attract** the table shows for `score_table_seconds` every `score_table_every` seconds (the
  first 15 s into attract), over the game's attract, in the mode's look; straight after a challenge
  game it shows at once. Two tables have at least 15 s between them. `attract_champions = off` shows none. The game type menu takes the buttons first.
* **Logs:** `challenge game: N mode(s) end the game, N keep a score table; ...` at install (every
  part the runtime found named), `score table: "<mode>" on the screen`, `score table: player N's
  best run of "<mode>" this game: <total>`, `score table: player N's <total> makes place N of "<mode>": the game's own initials entry takes it`, `score table: player N's
  <total> entered as "ABC": place N` and `score table saved`; `score table: N table(s) of ours in the
  game's high score list, after its N own` at install. The file is a comment line, then
  `<total> <initials>` a line, best first.
* **Attract after a game.** `game_flow_get_ball_in_play` is the ball number, and the game leaves its
  last one there after a game: it is not "no ball in play". Once the game's own attract hook has run,
  its state is what says attract, for the game type menu too (before this, the menu would not open
  after a finished game).

Proven on Godfather 02.03 on the emulator rig (2026-12-08, hidden and muted, Kiss the Ring with
`game_over = yes` and `score_table = 5`): a won challenge game ended at its ball 1 (`2 ball(s) left
dropped (reserve balls play)`, `the game ends here`), the game's own entry screen opened once, for
our table (game state 10, then its award screen, state 11), took ACE for 1,020,500,000 and attract
showed the table at once with the place lit. After a restart the table was read back (`1 of 5
place(s) kept`); a lost challenge (6,000,000) ended the game the same way and BBB went into place 2
through the same entry. The game's 21 tables, read from the live game after each game, held neither
ACE nor BBB nor either total, while they still held the entries an earlier build had let challenge
games make. A normal game after them ran the game's own end as before and left our table alone.

### The same keys on the other makers (PAD-2367)

The placement, sound, multiball, held ball, wizard mode, challenge game and score table keys also run
on Spooky's four runtimes, Pinball Brothers, Barrels of Fun, American Pinball and Dutch Pinball. They
are the same words in the same mode file. A key a game cannot carry is refused by the check with its
reason, and its row is not on the form.

| Keys | Unity | Godot (Looney Tunes, BoF) | P-ROC (Rick and Morty, Alice Cooper, AP, DP) | Pinball Brothers | pinHeck |
|---|---|---|---|---|---|
| `panel_at`, `title_at`, `value_at`, `timer_at` | yes | yes | yes | yes | Jetsons yes. Domino's and Rob Zombie no: the display writes the panel as two centred lines of its own |
| `multiball_until`, `auto_launch` | yes | yes | yes | yes | `auto_launch = no` is refused; the rest run |
| `start_at` | yes | yes | yes | yes | yes |
| `game_sounds` | yes | yes | yes | yes | yes. A sound already playing finishes |
| `music_duck` | yes | yes | yes | yes | no: the sound chip dips the music by itself and never says when a callout ends |
| `hud` | yes | yes | yes, not Alice Cooper (a mode has no picture there) | yes | no: a mode never covers the score |
| `hold_ball` | yes | yes | yes | yes | no: the game fires its ejects with no way for a mode to stop them |
| `setting` | yes | yes | yes | yes | no: there is no settings page of PAD's |
| `start_all`, `progress*` | yes, not Evil Dead (it keeps all its modes in one list for the whole game, so nothing says when one starts) | yes | yes, no board on Alice Cooper (no pictures) | yes | no: the game has no modes a mode could count |
| `sound_by_mode` | yes | yes | yes | yes | the build bakes in the music mode picked, with the sounds on the card only |
| `video_end`, `video_end_at` | yes | yes | yes, not Alice Cooper (no pictures) | yes | no: the card's videos are played by a chip of its own |
| `game_type*`, `game_over` | yes | yes | yes | yes, no `game_over` on Alien 4.1.2 (its flippers cannot be switched off) | no: there is no menu of PAD's in attract |
| `score_table*` | yes | yes | yes, not Alice Cooper (a mode cannot draw there in attract) | yes | no: nothing a mode writes is kept when the power goes off |
| `starts_on = select`, `select_title` | yes | yes | yes | yes | yes, on the display: three lines on Jetsons, two of 13 characters on Domino's and Rob Zombie. The ball is never held and the flippers still flip. Jetsons' launch button picks; the other two start the highlighted mode after 10 seconds |
| `ends_on` | yes | yes | yes | yes | yes |
| `light_shots` | yes | yes | yes | yes | with `shot_lamp` lines: no lamp of these games is known by its shot. The lamps have one color, so the color only sets how bright |

**A score table with no `game_type`** (PAD-2491; Unity, Godot, P-ROC and Pinball Brothers; JJP: PAD-2536): the table keeps each
player's best single run of the mode in any game but a practice one. With a `game_type` only the games picked as that
type count. At the game's end the flippers take one set of initials a player, for all the tables that player
made a place on (`PLAYER 2 - PLACE 1`, the best of the places as the table ends up); then each table with a new place
shows once with it lit, also with `attract_champions = off`. In attract two tables have at least 15 s between them. The
places are in `pad_scores_<mode file>.txt` beside `pad_settings.cfg`. JJP keeps
the same rule in its own way: the initials are taken on the game's own entry screen with the game's own tables, the
places are in `/jjpe/perm/padmodes/<mode file>.scores`, and `attract_champions = off` shows no table, not even once.

Refused everywhere but JJP, because they name parts of JJP's own engine: `code`, `sound_files`,
`music_files` (C++ modes), `sound_like`, `music_like` (settings in its sound list) and `video_hold` (a video mode elsewhere holds every ball by itself).

What differs from JJP:

* **The game's own modes** wait while a mode of ours runs (PAD-2487). `game_modes` is `hold` (the
  default), `end` or `ignore`; `pause` is JJP's alone. With `hold` no mode, multiball or mystery award
  of the game's starts while ours runs, a hole gives its ball back, and what the player had earned is
  still there after. Ours does not start while one of the game's runs either. `hold_multiballs = no`
  lets the multiballs start, `allow_game_modes` the ones it names (a comma between names that have
  spaces). Combos, skill shots, songs and extra balls are not modes and carry on. Jetsons, Domino's and
  Rob Zombie have one mark for "a mode is running", so there it is all of them or none, and only
  `game_modes` is offered. The names of each title are in `tools/spooky_emu/modes/game_holds.py`. Not
  on Spike 1, Chicago Gaming and Pedretti: a mode there cannot see the game's own modes.
* **Places** are percent of the game's screen. On BoF that is the main screen, never both: Dune and
  Labyrinth have a second screen below it, Winchester one beside it. Lebowski draws in the game's
  bitmap fonts, which do not shrink, so a small `panel_at` box makes the title and the total overlap.
* **`hud = yes`** leaves the game's score showing. The places are measured in the emulator (`HUD_AT` in
  `mkspkmodes.py`). On P-ROC the picture is fitted beside the score; elsewhere it is cut off there.
* **`auto_launch`** (on unless `no`): a ball the mode added is launched after half a second in the
  lane. It is tried again every 2.5 s, then every 10 s after four tries.
* **`hold_ball`** holds every eject of the game. Flippers, slings and pops still work. The kicks it
  held are sent when the ball is let go: by the mode's blocks, at the mode's end, at a tilt, at the
  ball's end, or after 60 s. While a mode holds the ball its clock runs on, even where the game stops
  its own timers, and the inactivity pause does not start. A shaker or knocker the game fires then
  waits too. Pinball Brothers' ball search kicks are dropped, not sent later.
* **`game_sounds`** silences the game's sounds, so the game still behaves as if they played.
* **`music_duck`**: with no number, a mode's own music on the Unity games keeps its level under a
  callout. Elsewhere it dips as the game's music does.
* **`start_all`**: a game mode already running when the ball starts counts, once a player.
* **`setting`** rows are on PAD's settings page (both flippers for 5 s in attract).
* **Game type menu**: hold both flippers for 1.5 s in attract. It lists NORMAL GAME, the game types (up
  to 9), then the practice modes. The flippers move, Start plays, and it closes after 30 s. Pinball
  Brothers shows a list with a coloured bar. The others show one line at a time, so the bar and row
  colours are refused there.
* **`game_over = yes`**: the flippers go off when the challenge ends and the ball drains. The game's own
  tables are left as the game keeps them: a challenge score can still reach them.
* **Initials** are entered on PAD's own page, after the game's own initials and match show. The flippers
  pick a letter, both together take it, and `<` takes one back. After 20 s without a press the entry
  is kept as it is. Then the table shows with the new place lit.
* **The table** is `pad_scores_<mode file>.txt` beside the settings file. `attract_champions = off`
  keeps the tables out of attract; a table still shows once after a new place.
* **`video_end`** (PAD-2492) can be hidden by a screen of the game's own drawn over everything. On Rick and
  Morty the end-of-ball bonus covers it. On P-ROC it waits off screen while another of your modes runs.
* **`video_mode`** on American Pinball and Dutch Pinball (PAD-2492) plays as on Rick and Morty. The third
  button is the game's Action button, or Launch on Lebowski, or Start on Houdini, Barry O's BBQ and Hot Wheels.
* **Lebowski's clips** are `.cdmd` files, as the game's own are. The app makes them from a video of up to
  120 seconds. A `picture` is a PNG.

Proven 2026-12-24 in the emulator (hidden, muted; `scripts/proof_pad2367.sh`): Beetlejuice, Halloween 78,
Ultraman, Looney Tunes, Rick and Morty, Dune, Labyrinth, Winchester, Houdini, Lebowski and Predator. Each
took a placed panel, a wizard mode, `multiball_until`, a challenge game, initials and a table. Alice Cooper
took the same without the table, which it does not have. The held ball ran
on Beetlejuice, Rick and Morty, Winchester and Predator. Jetsons and Domino's ran `game_sounds` and the
launch in the pinHeck emulator.

Tables with no game type proven 2026-12-26 in the emulator (hidden, muted; `scripts/proof_pad2491.sh`): Beetlejuice,
Looney Tunes, Rick and Morty, Predator, Lebowski, Houdini and Dune. On each, a two-player game filled two modes'
tables, each player typed initials once, the tables showed in attract and were still there after a restart, and a
later, lower run went in below. On Beetlejuice a practice game put nothing in the table.

## A mode's own rules: C++ and blocks (PAD-1384)

A mode file's keys are its settings. Rules of its own (a bonus that grows, a shot
it takes over, more time at the fifth shot, a start of its own) are C++: the
line `code = <name>` makes the runtime load `<name>.so` from the mode folder,
built from `<name>.cpp` against `modes/sdk/jjp_mode.h`:

```cpp
#include "jjp_mode.h"
static long long bonus;
static void start() { bonus = 0; jm_title("CODE RUSH"); }
static void scored(const char *sw) { bonus += 250000; jm_score(bonus); }   // after the form scored it
static int shot(const char *sw) {                                         // any switch while it runs
    if (jm_is(sw, "switch_ramp_left_made")) { jm_score(7777777); return JM_TAKEN; }
    return JM_GO_ON;                                                      // the form's own handling goes on
}
JM_REGISTER({ .api = JM_API, .start = start, .shot = shot, .scored = scored });
```

| Callback | When |
|---|---|
| `start()` | it has just started (after the form's start sound, multiball, coil) |
| `shot(sw)` | any switch while it runs: `JM_TAKEN` = the form scores nothing for this hit |
| `scored(sw)` | after the form scored one of its scoring shots |
| `tick()` | ten times a second while it runs (not while paused); `jm_tick_rate(n)` makes it up to 60 |
| `end(why)` | it is over: `time`, `completion`, `its code`, `ball end`... |
| `idle(sw)` | any switch in a game while it is NOT running: `jm_start()` starts it (no start rule needed) |
| `game_mode(name, cls, started)` | API 2 (PAD-1512): one of the game's modes or multiballs started (1) or ended (0) in a game, whether it runs or not; `jm_start()` starts it |
| `always()` | API 14 (PAD-2040): about ten times a second while a ball is in play, whether it runs or not (timers kept with `jm_now()`) |
| `ball(what)` | API 14: `"game"` a new game is on, `"drain"` a ball drained (the last one too), `"end"` the player's ball is over (before it ends the mode); whether it runs or not |
| `button(which)` | API 14: `"left"`, `"right"` or `"action"` pressed, while it runs and has taken the buttons with `jm_buttons(1)` |

Calls: `jm_score`, `jm_total`, `jm_hits`, `jm_switch_hits`, `jm_seconds_left`,
`jm_set_seconds`, `jm_add_seconds`, `jm_ms`, `jm_end`, `jm_start`, `jm_running`,
`jm_title` (the panel's title this run), `jm_player`, `jm_played`, `jm_all_played` (PAD-1512),
`jm_balls()` (API 10, PAD-2010: the balls in play now, 0 outside a game; e.g. pay a shot 1.1x a ball over one),
`jm_score_weapon(points)` and `jm_weapon_mult()` (API 11, PAD-2012: see Godfather's weapon below),
`jm_setting("key")` (API 12, PAD-2019: one of the mode's rows in the operator menu, "Operator settings" above),
`jm_now()`, `jm_can_start()`, `jm_flippers(0|1)` (dead flippers while it runs, as a tilt makes them),
`jm_buttons(0|1)` (the flipper and Action buttons come to `button()`; the game gets no Action) and
`jm_music("boss.wav")` (one of its `music_files` as the music from now on; `""` its own again) (API 14, PAD-2040),
`jm_start_mode("2_villain")` and `jm_end_mode("2_villain")` (API 18, PAD-2240: start or end another of your modes, by its `.mode` file's name without `.mode`; a start goes through that mode's own start checks, as its start rule would),
`JM_HEARS_EVERY_SWITCH;` (once, at file scope: its `shot()` and `idle()` hear every switch of the game, not only the ones its code names; a Blocks "when any switch is hit" script writes it) (PAD-2040),
`jm_sound`, `jm_lamp` / `jm_lamp_off`
(the mode's own lamp layer), `jm_coil` (the coils a mode may fire, with the
form's limits), `jm_drop(1, "coil_...", "switch_...")` (API 20, PAD-2691: stands drop targets up, or with `0` knocks them
down; the switches are the ones made while they are down), `jm_drop_moving(sw)` (API 22, PAD-2789: 1 while a mode's own
`jm_drop` is knocking down the target on that switch, so `shot()` can tell it from a ball's hit), `jm_drop_state(switches)`
(API 23, PAD-2748: whether the drop targets on those switches are `JM_DROP_UP`, `JM_DROP_SOME` or `JM_DROP_DOWN` right now,
whoever moved them; -1 when the game has no such switch), `jm_multiball`, `jm_ball_save`, `jm_log`, and (API 6, PAD-1971)
`jm_game_sounds("fx")` (which of the game's own sounds are heard from now on, as
`game_sounds`; `""` is back to the form's) and `jm_hold_ball(0|1)` (as `hold_ball`), and (API 8, PAD-1982) `jm_music_duck(70)` (how much of the music a callout keeps, as `music_duck`; `-1` is back to the form's). Each acts on the mode
whose callback is running, on the game's proc thread.

**The Blocks catalogue (PAD-2040).** The Blocks editor offers a JJP mode what Spike 2's offers and a JJP
game can do: timers and menus (with their own panels), combos of switches, When any switch is hit, When the
ball ends, When a ball drains, When its video mode is over, a lit mode (Light the mode at a switch), the
flippers off and on, every ball held, words, HUD lines, counters and awards on the stage, light shows along a
row of numbered lamps (`jm_strip_fx`), its own sounds, music and clips, the game's sounds off and on, and the
music dip. Each compiles to the calls above (`plugins/jjp/block_modes.py`); a program using none of them
compiles to the same C++ as before.

**Blocks of the user's own (PAD-2711, every maker's blocks).** A program may hold `my_blocks`, a list of definitions
(`{id, name, help, inputs: [{n, name, kind: num|shot|sound, value}], do, vars, timers, shows, menus}`), and call one
with `{"op": "my", "block": <id>, "in<n>": <value>}`. In a definition a number input is `{"k": "input", "n": 1}` and a
shot or a sound one is the text `"@in2"`. No runtime knows them: `core/my_blocks.py` puts the stack where the call is,
as an If that is always true, before a build, a check, a bot's read or a watch. `my_blocks.json` in the title's mode
folder is the list the palette offers. A mode carries the definitions it uses, so it needs that file for nothing.

**Which blocks each maker's games play (PAD-2369).** The palette shows every block of the list below to every
maker's modes. A block the game cannot run is greyed, and its tip says why (`pinball_decryptor/core/block_reasons.py`,
one sentence for each). The lists themselves are `OPS`/`HATS` (`plugins/jjp/block_modes.py`), `pbblocks.py`
(Pinball Brothers) and `ENGINE_HAS` in `spkblocks.py` (P-ROC, Unity, Godot, pinHeck).

| Block | JJP | Pinball Brothers | P-ROC (Spooky, AP, DP) | Unity (Spooky) | Godot (Looney Tunes, BoF) | pinHeck (old Spooky) |
|---|---|---|---|---|---|---|
| When a variable changes | yes | yes | yes | yes | yes | yes |
| When a drop target is hit (any, or any of one bank) | yes, where PAD knows the game's drop targets | same | same | same | same | no: PAD knows no drop target coils on these games |
| A drop target, or a whole bank, is up or down (a condition) | yes, where PAD knows the game's drop targets | same | same | same | same | no: PAD knows no drop target coils on these games |
| Gauge (1 to 12 pips, one at a time, gone at the mode's end) | yes | yes | yes | yes | yes | yes, as a line of text |
| Progress number | yes | yes | yes | yes | yes | yes |
| Menus and the item picked | yes | yes | yes | yes | yes | no: a separate board reads the flipper buttons |
| Video clip | yes | yes | .mp4 (.cdmd on DP), not Alice Cooper: its screen program takes no video | .webm (VP8) | .ogv | no: nothing is stored beside the program chip |
| Video mode over, its result, is it playing | yes | yes | yes, not Alice Cooper: no video modes | yes | yes | no: it has no video modes |
| Flippers off and on | yes | Predator only: the other boards switch every coil or none | yes | yes | yes | no |
| Light show drawn across the playfield | yes, not Avatar, Harry Potter or Sonic: PAD has found no lamps there | yes | AP and DP, not Legends of Valhalla, Rick and Morty or Alice Cooper: their files carry no lamp places | no: the games carry no lamp places | no: same reason | no: same reason |
| The game's own light shows | Guns N' Roses | yes | yes | yes | yes | no: none found |
| Online count | yes | yes | yes | yes | yes | no: no network |

*Lamp places on JJP* are read from the running game's own lamps (measured on Guns N' Roses, The Godfather and
Wonka). If a game gives none, the show is skipped and the log says so.

*Menu buttons.* While a menu is open the flipper buttons pick from it, and a menu that holds the ball also turns
the flippers off. Scooby-Doo, Evil Dead and the Godot games still hear those presses, so whatever the game itself
does on a flipper button (change a lane, turn a page) happens too. The other games do not hear them.

*When a variable changes* does not run for a variable's starting value, its reset at a new mode, ball or game, or a
saved value being read back.

*The rest of Spike 2's blocks* are not in this list, because each works through a part of Stern's own system:
`battle`, `building`, `challenge`, `completed`, `device`, `drain_to_one`, `event`, `fade`, `game_wizard`, `gi`,
`disc`, `hold`, `kickback`, `let_go`, `light_shot`, `pop_power`, `pulse`, `roster_progress`, `scoop_hold`, `shake`, `shake_game`,
`shield`, `sling_power`, `spare_drive`, `spare_switch`, `toy`, `video_play`. Many have a block of this list that does the same
job: `jjp_lamp_fade` for `fade`, `jjp_coil` for `pulse`, `shake` and `hold`, `hold_ball` for `scoop_hold`.

In C++ (API 19) the same are `jm_show`, `jm_game_show`, `jm_gauge` and `jm_progress` (`modes/sdk/jjp_mode.h`).

**Light shows (API 7, PAD-1973).** The runtime puts a mode's lamps about 125
times a second, so fades and effects run smoothly without the code doing
anything each frame. The code says what comes next:

- `jm_lamp_fade(name, rgb, ms)` fades a lamp from what it shows now to `rgb`.
  `0x000000` fades it out.
- `jm_tick_rate(n)` calls `tick()` n times a second, 1 to 60. It is 10 at
  every start.
- `jm_lamp_fitted(name)` is 1 when the lamp is on this machine. Godfather's
  Collector's Edition topper is not on a Limited Edition, for one.
- `jm_strip(k, "lp_l_rail_%02d", 1, 62)` makes strip k (0-15) of those lamps,
  in that order. `last` below `first` runs it backwards. Lamps not on this
  machine are left out, and the call returns how many it kept.
  `jm_strip_add(k, name)` adds one more lamp at its end.
- `jm_strip_fx(k, fx, rgb, rgb2, ms, size)` runs an effect along it. The new
  effect fades in over the old one. `jm_strip_off(k)` gives its lamps back to
  the game.

| Effect | What it shows |
|---|---|
| `JM_FX_DARK` | every lamp off |
| `JM_FX_FILL` | every lamp `rgb`, faded in over `ms` |
| `JM_FX_CHASE` | `size` lamps of `rgb` with a fading tail run along it once every `ms`, over `rgb2` |
| `JM_FX_WAVE` | a smooth wave between `rgb` and `rgb2`, `size` lamps long, rolls one length every `ms` |
| `JM_FX_RISE` | `rgb` fills it from the first lamp to the last over `ms`, then stays |
| `JM_FX_DRAIN` | lit `rgb`, it goes out to `rgb2` from the last lamp to the first over `ms` |
| `JM_FX_BREATHE` | the whole strip glows from `rgb2` up to `rgb` and back once every `ms` |
| `JM_FX_SPARKLE` | lamps of `rgb` flash `rgb2` at random, about `size` at a time |
| `JM_FX_BANDS` | blocks of `size` lamps, `rgb` and `rgb2` by turns, slide along |

A mode may light up to 512 lamps of its own and 16 strips of up to 160 lamps.
With `JJP_MODS_TRACE_LAMPS=1` the log says how many times a second each strip
changed.

**Built to load on every image.** `modes/sdk/build_code.sh` (or `mkjjpmodes.py
code --modes DIR`, which builds the changed ones and installs g++ as root the
first time) links the library against nothing: its libc calls and the
runtime's `jm_*` bind inside the game's process, so one build loads whatever
glibc the image has. No C++ standard library, exceptions, RTTI or new/delete
(the build refuses them by name); classes, templates and statics are fine. The
runtime finds the switches and coils a mode's code uses from its string
literals (it wraps and resolves them like the form's), and `check` reads the
same literals in the `.cpp` against the port report. A stick or an ISO carries
`<name>.so`, never the source; `check` refuses one not built or older than its
`.cpp`.

**Blocks.** The Modes tab's Blocks editor (the Stern one, with a JJP palette)
keeps `<name>.blocks.json` beside the mode and writes `<name>.cpp` from it at
every change (`plugins/jjp/block_modes.py`): When the mode starts / ends, a
switch is hit (while it runs, or before it to start it), a scoring shot is
made, every N seconds, N seconds left; score, variables, If, the clock,
multiball, ball save, the game's sounds, lamps and coils, the panel's title.

**Bits in one variable (PAD-2267, every maker's blocks).** A value worked out
from two others takes `+ - * /` and the bit operators `& | ^ &~ << >>` (AND, OR,
XOR, AND NOT, shifts in the editor); a Change block's `"how"` is `add` (when
missing), `sub`, `mul`, `div`, `and`, `or`, `xor`, `clear` (`&~`), `shl` or
`shr`. So one variable can hold a bank of drop targets worth 1, 2, 4, 8...:
Change `or` 4 marks the third, `clear` 4 unmarks it, and `(targets & 4) != 0`
asks (the editor shows `!= 0` as "is true" and `= 0` as "is false" after AND,
OR, XOR or AND NOT). Numbers are 64-bit signed, 32-bit on Spooky's pinHeck games (31 targets
to a variable there, leaving the sign alone). A typed number goes up to 10^15 on
Stern, so a bit worth more than 2^49 is made with a shift. A shift count below 0 or
past the last bit gives 0, and `>>` keeps the sign.

**One mode starts or ends another (PAD-2240).** Start the mode and End the mode
take an optional `"mode"`: another mode's slug (its `.mode` file's name without
`.mode`; on Stern its blocks slug). Missing or empty is this mode, as before. A
mode that another mode's blocks start needs no start rule of its own. Each maker:

- Stern Spike 2: the asking mode sets a weak hidden `pad_go_<slug>` (1 start,
  2 end); the target reads and clears it every tick and starts or ends with the
  reason "another mode". The start goes through the target's own checks: one
  base mode runs at a time, so a mode that hands over ends itself in the same
  script, or the target runs over others (a layer). Only blocks modes poll it,
  so the editor lists only those.
- JJP: `jm_start_mode` / `jm_end_mode` (API 18).
- Pinball Brothers and Spooky (P-ROC, Unity, Godot, pinHeck): the words
  `startn '<slug>` and `endn '<slug>`, appended to the word list. PB finds the
  mode by the cfg's `file <slug>` line. A mode started this way runs beside the
  one that asked.

Every player logs "X starts the mode Y", "X ends the mode Y", "X asks the mode
Y to start: it cannot start now" and "X asks for the mode Y: no such mode".

The log block takes `what: "data"` with a value or a condition in `value`, and
writes "name = 4" or "name = yes". The name is the block's `text`, or the item in
words. Stern and JJP compile it to a log call; Pinball Brothers and Spooky play
the word `logn '<name> <value>`, last in the word list.

**In the app**, New mode offers the Stern tab's three ways: Blocks, C++ or the
form. A Blocks or C++ mode has the form too, as its Settings page. The tab
builds a changed mode's C++ in the app's Linux after each save, and Check shows
how that went.

**Proof, Wonka 03.03 in the emulator (hidden, muted), 2026-11-17.** A C++ mode
took a switch the form does not score (7,777,777 on the left ramp), added a
growing bonus after each form-scored shot, took the clock from 20 to 46 s
and ended itself from `tick()` ("ENDED by its code", `end("its
code")`); a mode with no start rule was started by its own `idle()` on the
second hit of a target and ran its 6 s; a drain reached `end("ball end")`.
Then the modes the app itself made through New mode (a Blocks starter and the
C++ template, built by the app) ran the same way: the blocks' bonus 250,000
then 500,000 and their "5 seconds left" script; the template's bonus on five
shots and +10 s at the fifth.

## A mode's own code on the other makers (PAD-2495)

On Spooky, Pinball Brothers, Barrels of Fun, American Pinball and Dutch Pinball a mode's own code is in the language the
game itself is written in. `code = <name>` in the `.mode` file names the file beside it. The `.mode` file still says the
mode's name, time, screen and sounds, and may say what starts it.

| Games | Language | File | Built? |
|---|---|---|---|
| Rick and Morty, Alice Cooper; American Pinball; Dutch Pinball's The Big Lebowski | Python 2.7 | `<name>.py` | no |
| Looney Tunes; Barrels of Fun | GDScript 3 | `<name>.gd` | no |
| Pinball Brothers | C | `<name>.c` | yes |
| Spooky's Unity games | C# | `<name>.cs` | yes |
| Spooky's Jetsons, Domino's, Rob Zombie | C, whole numbers | `<name>.c` | yes |

Check and Try it build what needs building; the first time, they put the compiler into the app's Linux. By hand:
`python3 tools/spooky_emu/modes/codemodes.py build <folder> --engine freewpc|unity|pinheck`. Chicago Gaming,
Pedretti and Stern Spike 1 games and Dutch Pinball's Alice's Adventures in Wonderland have no code modes: their mode
runtime follows a form and has nothing for code to call.

### What the game calls

Every function is optional. `m` is the mode.

| Function | When |
|---|---|
| `start(m)` | the mode has just started |
| `shot(m, sw)` | a switch was hit while it runs. Return true (1 in C) and the form does not score it |
| `scored(m, sw)` | one of the form's scoring shots was paid |
| `tick(m)` | ten times a second while it runs |
| `end(m, why)` | it is over: its time, the ball, its blocks or its code ended it |
| `idle(m, sw)` | a switch was hit in a game while it does not run: the place to start it from |
| `always(m)` | ten times a second while a ball is in play, running or not |
| `ball(m, what)` | `"game"`, `"start"`, `"drain"` or `"end"` |
| `game_mode(m, name, started)` | one of the game's own modes started or ended |
| `place(m, name)` | the game was about to start `name`, one of the names in the list `place_of`: this mode takes its place |

Something has to start the mode: a start rule in the form, or `m.start()` in the code. Names of switches, lamps, coils and
sounds are the ones the Modes page lists; Check refuses one the game does not have.

### What the code calls

The calls are the same in every language. C writes `m->score(1000)`, the others `m.score(1000)`.

| Call | What it does |
|---|---|
| `score(points)`, `total()` | adds points; what the mode has scored this run |
| `hits(sw)` | a switch's hits this run. With no name: the form's scoring shots |
| `seconds_left()`, `set_seconds(n)`, `add_seconds(n)` | the mode's clock |
| `ms()`, `now()` | milliseconds, and seconds, since the game started up |
| `div(a, b)`, `mod(a, b)` | whole-number division that gives 0 when `b` is 0 |
| `start()`, `end()`, `running()`, `can_start()` | this mode |
| `start_mode(file)`, `end_mode(file)` | another of your modes, by its file name without `.mode` |
| `place_pass()` | in `place()`: the game's own mode runs too |
| `setting(key)` | one of the mode's own settings |
| `title(text)`, `hud(text)`, `progress(n)` | the mode's title, the line under it and the number on its panel |
| `words(text, rgb)`, `award(text, sub, ms)` | big words in the middle until `words("")`; a big message for a moment |
| `sound(name)`, `file_sound(file)`, `music(file)` | a sound of the game, a sound file beside the mode, its music |
| `game_sounds(on)`, `music_duck(keep)` | the game's own sounds on or off; how loud the music stays, 0 to 100 |
| `lamp(name, rgb, flashes)`, `lamp_fade(name, rgb, ms)`, `lamp_off(name)` | one lamp. `rgb` is `0xRRGGBB` |
| `lights(show, names, effect, rgb, rgb2, ms, size)` | an effect over a list of lamps: dark, fill, chase, wave, rise, drain or breathe. No list switches that show off |
| `game_show(name)` | one of the game's own light shows |
| `coil(name, ms)` | pulses a coil |
| `multiball(balls, save)`, `ball_save(seconds)`, `hold_ball(on)`, `flippers(on)`, `balls()` | the playfield |
| `jm_ball_saver(&s)`, `jm_ball_saver_stop()`, `jm_ball_saver_left()`, `jm_ball_save_on()`, `jm_ball_saves()` | C on Jersey Jack only (PAD-2743): a ball save with its light, its flash, a grace time, who launches a saved ball and a limit on the balls it saves (`jjp_mode.h`). In Blocks every maker has it as **Ball save** |
| `player()`, `played(mode)` | who is up, 1 to 4; whether they have played one of the game's modes |
| `saved_get(key, player, none)`, `saved_put(key, value, player)` | a number kept between games. Player 0 is everyone's |
| `log(text)` | a line in the log |

### Python

```python
def idle(m, sw):
    if sw == "left_ramp" and m.can_start():
        m.start()

def start(m):
    m.my.bonus = 0                  # m.my keeps your own values

def shot(m, sw):
    m.my.bonus += 250000
    m.score(m.my.bonus)
    return True

def tick(m):
    if m.total() >= 5000000:
        m.end()
```

The games run Python 2.7, so f-strings and other newer words are refused by Check. A mistake is logged with its line.

### GDScript

```gdscript
func start(m):
	m.my.bonus = 0

func shot(m, sw):
	m.my.bonus += 250000
	m.score(m.my.bonus)
	m.hud("%d TO GO" % m.div(5000000 - m.total(), 1000))
	return true
```

The game says nothing about a mistake, so read what Check says: it reads the file with the same engine. Dividing a whole
number by 0 stops the game, so Check asks for `m.div()` and `m.mod()`. A function that never returns stops the game too;
after that the file stays off until you change it.

### C on Pinball Brothers

```c
#include "pad_mode.h"
static long long bonus;

void start(pad_mode *m) { bonus = 0; }

int shot(pad_mode *m, const char *sw)
{
    if (!is(sw, "left_ramp")) return 0;     /* is(): capitals and spaces do not matter */
    bonus += 250000;
    m->score(bonus);
    m->hud(m->text("%lld A SHOT", bonus));  /* text() builds a line, as printf does */
    return 1;
}
```

`tools/pb_modes/sdk/pad_mode.h` lists every call. Set your variables again in `start()`: they keep their values between
runs. Check says the line of a mistake and refuses functions the game does not have.

### C# on Spooky's Unity games

```csharp
using PadModes;

public class Rush : ModeCode {
    long bonus;

    public override void start(ModeApi m) { bonus = 0; }
    public override bool shot(ModeApi m, string sw) {
        bonus += 250000;
        m.score(bonus);
        return true;
    }
}
```

One file plays on every Unity game. A mode with `place()` sets `place_of` in its constructor:
`public Rush() { place_of = new[] { "name" }; }`. Check says the line and column of a mistake.

### C on Jetsons, Domino's and Rob Zombie

The same header and calls as on Pinball Brothers, with these limits:

- Whole numbers only: no `float` or `double`. `m->text("%.1f", m->now())` works.
- The variables of all your modes share about 6,000 bytes. A line of text holds about 100 characters, and a light show 64
  lamps.
- No C library, except `memset`, `memcpy`, `memmove`, `memcmp`, `strlen` and `strcmp`.
- Sounds are the three-letter names on the card.
- `saved_put()` keeps up to 32 values, until the machine is switched off.
- `game_mode()` gets an empty name: the game does not say which mode it is.
- Not there: `file_sound`, `music`, `music_duck`, `hold_ball`, `flippers`, `game_show`, `setting`, `played`, `place` and
  `place_pass`. Check says why for each.

### When the code goes wrong

A function that fails is left there, logged, and the mode goes on. After five failures the code is switched off until the
next power-up, and the mode goes on by its form. A function that does not return in time is switched off at once. The two
exceptions are GDScript, above, and Pinball Brothers' C, where the code runs inside the game's own program.

## Changing a Blocks mode while the game runs (PAD-2746)

Save a Blocks mode while Try it's game is up and its new rules go into that game: JJP, Spooky, BoF, Pinball
Brothers, American Pinball and Dutch Pinball. A mode that is running takes them when its run is over. A mode
saved while the game starts goes in once the game is up.

Only the emulator does this. The switch is the `PAD_BLK_DIR` folder (or `live <key> <serial> <base64>` for the watch
helper, `tools/blkwatch_core.py`), which only Try it sets. The runtime on a machine has the same code, but without that
folder it never looks for a change.

1. The app stages the saved mode again and compares it with what the game was started with (`core/live_blocks.py`). If
   anything but the rules differs (name, shots, clip, screen, sound), the page says what, and Try it starts the game again.
2. The helper writes the new rules to `live_<key>.swap` in that folder.
3. The runtime loads them between two ticks and answers in `live_<key>.done`: `ok`, `wait` (the mode is running) or
   `no <why>`. Rules that do not load leave the old ones in.

The mode's own variables and timers start again. Shared and saved variables keep their values.

Jetsons, Domino's and Rob Zombie hold all their modes in one program, so the whole program is changed, at a moment when
no mode runs and no ball save is on (`tools/pinheck_emu/blockwatch.py`). Modes whose rules did not change keep their
variables. With a mode written in C in the same project, a change needs Try it again.

## A mode's own sounds, music, picture and video (PAD-1352)

The files sit in the mode folder beside the `.mode` files and travel with them
(`mkjjpmodes.py build` and `stick` copy every sound, picture and video file in it; `check`
says when one a mode names is missing).

```
# 3_candy_rush.mode
start = switch_target_tv
sound_start = rush_start.wav       # our own, on the game's fanfare channel
sound_shot = se_Fanfare_Jackpot    # the game's own still work
music = rush_loop.ogg
picture = rush_logo.png
picture_at = 2 4 30 18
video = rush.webm
video_at = 25 4 50 58
panel = bottom
```

* **Sounds play through the game's own sound engine.** A sound file becomes a
  `SoundEffect` of the game's own (a copy of one of its sounds on that channel,
  holding our sample), played by the game's own `play`, so the game's volume
  settings, channel levels and ducking treat it like the game's sounds.
* **Music takes over the game's music the game's way.** The runtime adds one
  rule at the head of the game's music list (`Update<UpdateBGMusic_>`): while the
  mode runs it names the mode's music, so the game stops its own and plays ours
  on the music channel; when the mode ends, pauses for a game mode, or the ball
  drains, the rule steps aside and the game's own music comes back. Music
  loops. The whole file is held in memory, so keep it a loop of a minute or two.
* **Pictures and video** are drawn under the mode's text panel, video first.
  Video is decoded by the game's own FFmpeg; it pauses with the mode. Keep it
  the screen's size or smaller (1360x768 on Wonka): decoding a bigger one costs
  the game frames.
* Formats: what the game's own libraries read - sounds `.wav` `.ogg` `.flac`
  `.opus`, pictures `.png` `.jpg` `.bmp` `.tga`, video `.webm` (VP8/VP9),
  `.mkv`, `.mp4` (H.264). Video has no sound: give the mode a `sound_start` or
  `music` for that.
* Every JJP title that runs modes has these pieces (`media` in its port
  report: `can_play_own_media`).

**Emulator, Wonka 03.03** (hidden, muted; the game's sound measured through
`audio.sh`'s `JJP_AUDIO_CAPTURE` and `jjpaudiocap.py`, test tones 880 Hz start,
1500 Hz shot, 330 Hz music). The runtime read the `SoundEffect` layout off the
game's code itself (sample +0x58, channel +0x18, loaded +0xd8, stream +0xf0, flags
+0x54) and made the two sounds on the fanfare channel and the music on the music
channel. At the start the 880 Hz tone played; from then on the mix was our 330 Hz
music alone (the game stopped its own), ducked by the game to a twentieth for
about 1.5 s when a ramp shot played the 1500 Hz tone with the game's own callouts,
then back up. The picture and the VP9 clip drew in their boxes (the clip at 30
frames a second, its counter moving between shots). When the timer ran out, and
in another run when three shots completed the mode, our rule stepped aside and
the game's own music came back within a second. With `game_modes = pause` and
the game's `mtv_mode` started under it, our music handed back at once and the
screen showed only the game's mode. The other seven titles are matched
statically: the same exports, the same 264-byte `SoundEffect`, the same FFmpeg 4.4
and Allegro libraries, and the runtime loads with every import bound on each
cached root (glibc 2.34).

## Video modes (PAD-1674)

A video mode is a small video game on the screen, played with the flipper buttons and the cabinet's third button while
the ball is held: the Stern video mode maker's (epic PAD-1654, `docs/plans/video_mode_maker.md`), the same document
(`video_mode.json`) and the same engine (`pinball_decryptor/core/video_mode/engine`, linked into `jjpmodes.so` by
`buildmods.sh`), so the game the app's player plays is the one the machine plays, step for step.

**In the app.** The Modes tab on a JJP game: **New mode** > **Video mode** makes the document in the title's mode
folder (`<slug>/video_mode.json`, with its art, sounds and clips) and the mode that plays it (`<n>_<slug>.mode`), and
opens it on the **Video modes** tab, which is the Stern tab's editor on this title: its place bar names the game, the
cabinet's buttons and the screens the stage is fitted to. The mode's row in the Modes tab has a **Video mode** page
(open it in the editor) and the form as its **Settings** (what starts it, its title, where its ball is held). Every
check (the tab's, Try it's, Build's and the stick's) builds the document for the machine first where it changed
(`plugins/jjp/video_modes.py`):

    <slug>.vmpack            the compiled pack (the app's player's compile for this title)
    <slug>.vmcfg             its picture, sound and clip files by the engine's numbers, the seed, the third button, the pay
    <slug>.a<N>.png          each picture and font sheet (straight alpha; Allegro premultiplies as it loads)
    <slug>.s<N>.wav          each sound a cue plays (48 kHz; a bed baked to keep its loop), <slug>.quiet.wav
    <slug>.v<N>.<ext>        each clip, and <slug>.v<N>.wav its own sound when it has one

and an ISO and a stick carry those (never the document).

```
# 3_night_harbour.mode
name = Night Harbour
title = NIGHT HARBOUR
video_mode = night_harbour     # <slug>.vmpack and .vmcfg beside it
start = switch_vuk_tv          # a ball into the TV VUK starts it, and is held there while it plays
game_modes = hold
seconds = 300
code = nh_outcome              # optional: its code reads how the play went (jm_video_*)
# video_hold = vuk_tv          # the ball device to hold, by its global; none: no hold
```

**A play.** The mode starts as any mode does (any start rule; one of ours at a time; at least 5 s after its last
play, so the ball leaving the device it was held in never starts it again). Then, on the game's proc thread:

* **The ball is held** where it went in: the game's ball device whose switch started it (found at boot: every global
  of the game's whose class has a `kick(int)` - `MultiballDevice` and what derives from it: the VUKs, scoops, locks,
  the trough, the shooter lane - or is a `BallHolder`). A device's kick goes through a gate the runtime puts in its
  class's vtable slot (as the hold gate changes a slot; no game code is patched): while a play holds that device,
  every kick the game asks for is kept, and the last is made when the play ends, so the ball leaves as the game meant
  it to, only later. A `BallHolder` is held through its own `hold()` / `release()`.
* **The flippers go dead** (each flipper's own on/off byte, see "Flippers off") and come back when it is won or lost; the
  ball search is paused every 2 s; the mode's clock is held; the game's music hands over to the video mode's beds.
* **The buttons**: the flipper buttons as the game reads them (`jjpe_is_left/right_flipper_pressed`, levels even with
  the flippers off), and the cabinet's third button - `dswitch_action_button`, or on the titles with only a plunger
  (Wonka, Toy Story 4, Dialed In, The Wizard of Oz) `dswitch_start` - whose dispatch the play takes (the game does not
  see it: no launch, no player added). Its level is the game's own read where the title has one
  (`jjpe_is_start_button_pressed`); else the switch is made to report its releases as well as its presses while the play
  is on (bit 0 of its dispatch flags, the Switch's +0x20, set on the flipper buttons and the VUKs, clear on Start and
  Action; restored when the play ends), so a held button reads as held. The prompts say START on those titles
  (the app's compile swaps the engine's fixed words: `MASH START!`, `HOLD START`, an S on the button's disc).
* **The engine** steps 60 times a second of wall time in the mode's own run proc (~125 a second; at most 4 steps a
  tick), its sound cues through the game's sound engine (our files as `SoundEffect`s of the game's: a call on the
  mode's channel, a bed as the game's music through our rule at the head of its music list), a clip played full screen
  through the game's FFmpeg (its end is the engine's clip-ended bit) with its own sound beside it (the build takes a
  clip's sound track out as `<slug>.v<N>.wav`; a skipped clip's sound stops with it).
* **The drawing**, in the `al_flip_display` hook on the render thread: the newest list, the 1360x768 stage fitted to the
  display at one scale and centred (a 1920x1080 screen: x1.4062, 4 px bars left and right; 1680x1050: x1.2353, 51 px
  top and bottom), filled with the stage's colour when it covers the game; each quad an
  `al_draw_tinted_scaled_rotated_bitmap_region` with the engine's premultiplied tint, normal blending `ONE,
  INVERSE_ALPHA` and add `ONE, ONE`, consecutive quads of one picture held as one batch; the game's blender and
  transform put back. The pictures are read into memory at boot on a thread of ours and go to the GPU when a play
  begins (two a frame; it waits for them 3 s at most) and leave it when it ends.
* **The end.** Won or lost: what it pays (`score_scale` x the engine's score, at least its `floor`; `start_score` paid
  at the start) is scored through the game's own scoring, the mode ends with why `won` or `lost` (its code's `end()`),
  the flippers come back, the kept kick is made. From outside - a tilt (the game's `HookTilt_`), the ball's end, the
  game's end - the same clean-up, the flippers left to the game. The log's line for it is the native runner's own:
  `vm <slug>: END steps=N hash=H outcome=O score=S (why)`.

**Its code** (API 3, `jjp_mode.h`): `jm_video_outcome()` (1 won, 0 lost, -1 not played to its end),
`jm_video_score()`, `jm_video_paid()`, `jm_video_playing()`, from the mode's callbacks:

```cpp
#include "jjp_mode.h"
static void end(const char *why)
{
    if (jm_video_outcome() == 1) jm_log("won %lld", jm_video_score());
}
JM_REGISTER({ .api = JM_API, .end = end });
```

**On the rig** (the proof only; nothing of it on a machine): files in `$JJP_MODS_VM_DIR` (default `/tmp/padmodes/vm` in
the jail) - `<slug>.start` (Start mode now: raises its start), `<slug>.stop`, `<slug>.replay` + `.inputs` (the app's
recording: one byte a step) and `.holds` (steps to stop at for a frame grab, until `<slug>.go`), `swprobe` (every
change of the third button's Switch object while a play is on, logged), and in the mode folder `swdump` (a few of the
game's Switch objects, whole, at boot) and `edgeprobe` (the releases reported even where the game reads the level, each
press and release logged beside the game's own read). `jjpdrive.py` steps `ballin` / `ballout` (a
ball resting in a VUK: its switch closed and the idle drain paused), `copy`, `touch`, `mark` / `waitnew`.

Proven on Wonka 03.03 in the emulator (hidden, muted), at 1360x768, 1920x1080 and 1680x1050: the plan's worked example
played to a win and a loss from the app's recordings, step for step the app's and the native engine's; every title's
verdict and the measurements are in `docs/plans/pad1674_video_modes_on_jjp.md`.

## The game's own modes, changed: `.stock` files (PAD-1351)

The Modes page writes these files (PAD-2494): **The game's own modes**, under Your modes, on
every maker but Stern (`core/stock_files.py`). By hand works too, and the page keeps the
comments of a file it changes.

A `<name>.stock` file in the mode folder changes one of the GAME's modes: its timer,
its points and which shots count for it. No game code is patched; the runtime points
a few slots of that mode's class vtable at its own functions, which call the game's.
A folder may hold `.stock` files only, `.mode` files only, or both (up to 32 `.stock`).

```
# candy_lane.stock - Wonka 03.03 (modes/stock_examples/Wonka-v03.03)
mode = cl_mode
seconds = 60
points_x = 3
shots_off = target_ul_flipper
shots_add = switch_ramp_right_made:target_tv
```

| Key | Meaning |
|---|---|
| `mode` | (required) the game's mode: its global (`cl_mode` is Wonka's Candy Lane; a title's port report lists them under `stock.objects` once read off a live game) or its class (`CandyLaneMode`; every title's report lists them under `stock.classes`) |
| `seconds` | the mode's timer when it starts, in place of the game's own (Candy Lane's is 45, 30 or 15 by the Wonka Bar timer adjustment) |
| `points` | every award the mode makes becomes this many points |
| `points_x` | every award the mode makes times this (`2`, `1.5`, `0.5`); `points` wins if both are set |
| `shots_off` | shots that no longer count for this mode (the game's other modes still get them) |
| `shots_add` | `switch:shot` pairs: while the mode runs, hitting the switch also gives the mode that shot |

Shots are the game's own shot names: on Wonka 03.03 the 41 in
`modes/ports/Wonka-v03.03.live.json` (`ramp_left`, `loop_center`, `target_tv`,
`g_target`, ...), or a shot's number. A handler's name works on every title
(`stock.shot_names` in the port, read off the program): in `shots_off` it is every shot
that shares the handler, in `shots_add` the first of them. On a title read only
statically, the runtime logs its shot table on the machine (`jjpmodes.log`, the `shots:` line), and
`mkjjpmodes.py check` leaves shot names unchecked there. Everything the file does is
logged with `STOCK`: each award with the game's own figure beside it, each shot let by
or added, and when the mode starts and ends.

How each works, read off Wonka 03.03's decrypted engine:

* **Timer.** `Mode::start` sets a default and each class then sets its own (the Wonka Bar
  award modes from an adjustment, 60 - 15 x the setting, into a timer the class keeps
  itself). The mode's run proc is started through the class's `run_proc` slot, so the
  runtime runs first there and calls the class's own `set_time`. With the run proc
  alive, `set_time`'s restart does nothing, as when the game sets a time itself. The
  timer then runs (or holds) by the game's own rules.
* **Points.** Every award goes through `this->score_and_total`. The game's call sites
  check whether the slot still holds the class's own function and call the slot when it
  does not, so the runtime sees every award.
* **Shots.** A made shot reaches each mode by a direct call to its class's
  `shot_dispatch`, which reads the shot from its proc argument and first asks
  `this->is_running` (or `_or_grace`, `_or_grace_grace`) through the vtable. The
  runtime answers that question "not running" when it comes from inside that class's
  own `shot_dispatch` (the return address) about a shot in `shots_off`. For `shots_add`
  it sets the shot id in the switch's proc (`shot_set_proc_shot_id`; Wonka has no
  setter, so the proc argument `shot_get_proc_shot_id` reads) and calls the class's
  `shot_dispatch`. A class with no `shot_dispatch` of its own takes no shot keys
  (the port report's `shots: false`; the runtime logs it).
* **Shot names.** The game's shot table (one entry per shot id, each pointing at its
  exported `shot_made_<name>` handler) is ciphertext in the file. The runtime finds it
  in memory by those handlers' addresses; `jjpstock.py` does the same on a live game.
  A shot is named after its handler; where several shots share one (Wonka's slings,
  jets and 3-bank) each takes the game's display name instead (`left_sling`,
  `top_bumper`, `g_target`).

**Emulator, Wonka 03.03** (hidden, muted, `C:\tmp\PAD-1351\proof.sh`): Candy Lane
started by the test hook (`JJP_MODS_TEST_GAMEMODE=cl_mode`), then the same shots on two
boots. Without changes: the game's timer read 30 s (`WonkaBarAwardModes::wba_timer`),
awards 5,000 at the start and 2,550 a target, the upper-left flipper target scored,
the right ramp did nothing for it. With `candy_lane.stock`: the timer read 60 s, awards
15,000 and 7,650 (x3), `target_ul_flipper goes by it`, and `switch_ramp_right_made gives
it shot target_tv` scored 7,650. The same file naming the class (`mode = CandyLaneMode`)
does the same. The countdown is the game's own
`WonkaBarAwardModes::timer_run_proc`, which takes a second off that same `wba_timer`
each second unless `game_timers_paused()` (the ball saver's pause, with every ball in
play held in a lock or the shooter lane). On the hidden rig no ball rolls, so the
game held the timer in both runs alike; the file changed the value it counts down
from.

### Every title, statically

`jjpport.py` reports, per title, what a `.stock` file can do (`stock` in the port
report): the vtable slots, how the shot id is read and set, and per Mode class whether
its timer and points are its own and whether it takes shot keys. Checked 2026-11-16 on
each title's game program; every one has the same slots as Wonka (run_proc 0x90,
set_time 0x28, score 0x88, is_running 0x48 / 0x50 / 0x58) and `shot_get_proc_shot_id`:

| Image | Mode classes | Take shot keys | Own timer | Own points | Shot id set by | Shot handlers | Starter |
|---|---|---|---|---|---|---|---|
| Wonka 03.03 | 25 | 17 | 5 | 10 | the proc argument | 38 | `candy_lane.stock`, emulator-proven |
| Guns N' Roses 03.03 | 33 | 30 | 0 | 30 | `shot_set_proc_shot_id` | 51 | `AFDMode.stock` |
| Elton John 02.03 | 31 | 29 | 0 | 28 | `shot_set_proc_shot_id` | 36 | `PianoRampMode.stock` |
| Godfather 02.03 | 16 | 13 | 0 | 15 | `shot_set_proc_shot_id` | 57 | `BoxingMode.stock` |
| Pirates of the Caribbean 01.01 | 2 | 0 | 0 | 0 | `shot_set_proc_shot_id` | 46 | none: its two Mode classes take no shots; its play is multiballs |
| Dialed In 02.02 | 17 | 14 | 0 | 0 | `shot_set_proc_shot_id` | 27 | `DisasterMode_AcidRain.stock` |
| The Hobbit 04.02 | 33 | 32 | 0 | 32 | `shot_set_proc_shot_id` | 31 | `BookMode.stock` |
| Toy Story 02.04 | 21 | 19 | 0 | 16 | `shot_set_proc_shot_id` | 41 | `BottleBlastMode.stock` |

"Own timer 0" means the class times itself through `Mode::set_time` (the engine's own
timer, which the runtime sets the same way). Each starter folder passes `mkjjpmodes.py
check` against its title's report, and the runtime loads with every import bound
(`LD_BIND_NOW`) on each cached image's own glibc 2.34 (Wonka, Guns N' Roses, Dialed In,
Hobbit, Toy Story). What is generic: the slots, the shot accessors, the shot table rule,
and the class-name lookup. What needs a live game per title: the mode globals' names
and the shot names (`jjpstock.py live`), both of which the runtime learns by itself on
the machine. The CHAKA GnR LE image is a custom Guns N' Roses build and takes GnR's
files.

### On Spooky, Barrels of Fun and Pinball Brothers games (PAD-2368)

The same file with the keys `mode`, `points`, `points_x` and `shots_off`. `seconds` and `shots_add` are Jersey Jack
only, and Check says so. The names of the modes, and what each can take, are the port's `stock` block
(`"modes": {name: {"points": ..., "shots_off": [switches] or "*"}}`). Check lists them when a name is wrong, refuses a
line a mode cannot take, and refuses every `.stock` file on a game whose port has no such block. An `off` file in the
folder turns the changes off with the modes.

```
# barn.stock - Evil Dead: `mode = cabin`     Dune: `mode = arena`       Queen: `mode = album`
#              Looney Tunes: `mode = anvil`  Jetsons: `mode = spell_george` (no shots_off)
mode = cabin
points_x = 2
```

| Runtime | Games | Where the award is changed | `shots_off` |
|---|---|---|---|
| Unity | Beetlejuice, Evil Dead, Halloween, Scooby-Doo, Texas Chainsaw, Ultraman | as the mode asks for it, before the game's multipliers | the mode's own switch handler is not called |
| Godot | Looney Tunes, Dune, Labyrinth, Winchester | as the mode asks for it, before the game's multipliers | the mode's own switch handler is not called |
| Pinball Brothers | ABBA, Alien, Predator, Queen | after the game's own multipliers, in whole tens (10 at the least) | the mode's own call for that switch is skipped; what the switch pays by itself stays |
| pinHeck | Domino's, Rob Zombie, Jetsons | in the mode's own award call, in whole tens (10 at the least); an award of 0 stays 0 | no |
| P-ROC | Rick and Morty, Alice Cooper | as on the other P-ROC games | as on the other P-ROC games |

**pinHeck** (`pinheck/phstock.py`): the program names no mode, but each award is its own call of AddScore in the code of
the mode that gives it, and that code plays the mode's clips. `SITES` lists the calls, named from those clips. Build
points the changed mode's calls at a few instructions in the free flash that work out the new award and go on to
AddScore. `points_x` is 200 at the most and `points` 2,000,000,000, so an award always fits. On Domino's, AddScore
takes a flag that makes the score ten times the award; `points` drops it, so the player gets the number in the file.
`shots_off` is left out because those handlers also move the ball on: a switch hidden from one could strand a ball.

**Proof** (hidden, muted, in the emulators): each game was played with its modes doubled and every award compared with
the player's score, then with shots taken away. `tools/pb_modes/proof_pad2368_pb.py` does it on Pinball Brothers' games
and `tools/spooky_emu/modes/pinheck/proof_pad2368.py` on the pinHeck ones.

## In the place of one of the game's own modes (PAD-2042)

A Blocks script can start with **When the game starts one of its modes** and
pick one of the game's modes (Wonka's `cl_mode`, Guns N' Roses' `AFDMode`). When
the game goes to start that mode, the runtime holds the start and runs the
script first. The script decides:

- It starts our mode and does nothing more: ours runs, the game's does not.
- It ends with **Let the game's mode run**: the game's mode starts at once if
  ours did not start, else when ours ends. If the ball ends first, the game's
  mode does not start.
- It does neither: the game's mode does not start at all.

In C++ this is API 15: `.place_of = " cl_mode "` (the game's modes, by global or
class name, space-separated) and `.place = place`, a call that gets the game's
mode's name and class. `jm_place_pass()` is Let the game's mode run.
`mkjjpmodes.py` counts a mode with `.place` as one that starts itself. The
runtime reads `place_of`/`place` only from a library built for API 15.

Proof: `proof/pad2042/run.sh` (`TITLE=wonka` or `TITLE=gnr`, that title's key
attached), four starts on one ball: let run now, ours then the game's, ours
only, ours with a drain before it ends. `JJP_MODS_TEST_GAMEMODE` takes a class
name too, for titles whose modes are not globals (Guns N' Roses).

## The score feed (PAD-2101)

`scorefeed.cfg` in a title's folder (the Network tab's Score feed writes it) makes the runtime post each game's final
scores, and with `live` each ball, score and player change, each mode's start and end and how its run went
(`mode_result`: won or not, its points), to the owner's own server: the same JSON as Stern's
(docs/plans/score_feed.md). It is `jjp_feed.c`; it is armed even when the folder has no modes, and its log lines start
`score feed:` in jjpmodes.log.

An `initials` line asks "Send scores?" after each game (`jjp_initials.c`). The name page's own music starts with the
question and plays on through the name page, and the playfield lamps run a show. Both are the game's again after the
last name, a No or no answer (PAD-2816). The show is a `lights` line:

```
lights <effect> <#rrggbb> <speed>   # fire (with no line), sparkle, pulse, chase, rainbow or none
                                    # slowest, slower, slow, normal or fast
```

## The speaker (PAD-2799)

`speaker.cfg` in a title's folder (the Network tab's Speaker page writes it) makes the machine a speaker for phones while no
game is on. `mkjjpmodes.py` puts the receivers and `speaker.sh` beside it, from `pinball_decryptor/resources/speaker`.
`jjp_speaker.c` starts them, mixes their music into the game's main mixer and stops them when a game starts. Its log lines
start `speaker:` in jjpmodes.log.

```
fifo /run/pad-speaker.pcm       # where the receivers write the music
state /run/pad-speaker.state    # where the runtime says whether a game is on
name My Game                    # what phones list
bluetooth game                  # also over Bluetooth, on the machine's own adapter
screen                          # draw the music screen while music plays
```

A file that says only `off` leaves the speaker off. Avatar, Harry Potter and Sonic have no hook lists, so the runtime cannot
see their games end, and the page refuses them.

## Online co-op (PAD-2137)

Stern's online co-op (docs/plans/score_feed.md, PAD-1479) for every title with our score feed.
`scorefeed.cfg` may add:

```
online <campaign>          # the campaign this machine plays in
team <name>                # its team in the campaign
machine <name>             # its name in the campaign
key <join key>             # the campaign's join key
```

With a campaign, each report also carries `"campaign"`, `"team"`, `"machine"` and `"key"`, then a
`"counts"` object: this game's online counts, up to 8 of them.

A mode adds to a count with up to 8 `online` lines:

```
online = start starts 1                 # each time the mode starts
online = shot ramps 1 RIGHT_RAMP        # each shot it scores (a switch: only that one)
online = won wins 1                     # when it is finished
online = end ends 1                     # when it ends, won or not
```

The number may be negative but not 0. A mode's C++ code can add too: `jm_online_add("<name>", n)`,
`jm_online_count("<name>")` and `jm_online()` (is a campaign set), from JM_API 16.

In the app, the Network tab's Online co-op card keeps a title's settings in `onlinecoop.json` in its
mode folder. While online co-op is on, `scorefeed.cfg` posts to the campaign's server, and keeps the
owner's own feed on a `# own <url> [live]` line, which comes back when online co-op is turned off.

pinHeck titles have no network connection, so they get co-op and teams but no online co-op.

## Mode boards (PAD-2293)

Owners who share a mode can rank their machines' best runs of it on a server one of them keeps
(`docs/plans/mode_boards.md` has the design and the message). The Network tab's Mode boards card adds up to 4 lines to
`scorefeed.cfg`:

    board <http url>|<board id>|<this machine's key>|<the mode's rules>|<this machine's name>|<the mode's name>

The runtime keeps each player's best run of the mode in a game and posts them at the game's end, signed with the key.
This works with the score feed off. Not posted: a player with a handicap, a Custom Mode Difficulty other than Medium,
co-op, teams and practice games. The log's lines start with `mode boards:`. pinHeck titles have no network connection,
so they have no boards.

A board with a different mode each week (PAD-2629) has two more kinds of line after its own:

    weekly <board id>|<the first week>|<how many modes>
    weekmode <board id>|<its turn, from 0>|<the mode's rules>|<the mode's name>

Only the week's mode starts; the others wait for their week, and leave the start menu. The week begins on Monday, by the
machine's clock, and never turns in a game. An attract card names the week's leader and last week's winner. The log's
lines start with `weekly challenge:`.

## Light shows (PAD-2139)

`lights.show` in a title's folder (the Hot rails page writes it; the page is Backboard lights on Spooky, Speaker lights on Barrels of Fun and Backbox lights on Pinball Brothers) holds shows for the cabinet lights: rails,
cabinet sides, back panel and topper. Each show belongs to one of the game's songs (`se_BG_Main` is the song
`bg_main`). While the game plays that song, the runtime paints the show's lights over the game's own, at 50 frames a
second, with Stern's patterns (`lightshow.h`, copied from Stern's cabinet code). When the song stops or the show
runs out, it gives the lights back to the game. It is `jjp_lights.c`; it runs even when the folder has no modes, and
its log lines start `light show` in jjpmodes.log. The cabinet strips on Godfather sit on the CAB board, which only the
Collector's Edition has, so an SE or LE paints none of them (`light shows: 0 of 449 lights on this machine`).
The same file plays on Spooky (P-ROC `padmodes_proc.py`, Unity `PadLights.cs`) and Pinball Brothers games
(`tools/padvm/pb_lights.h`), and on Barrels of Fun (`godot/lightshow.gd`, PAD-2358): the lights in the speaker panel, and
on Dune the topper's too. On titles without cabinet lights (Wonka, Godot and pinHeck Spooky titles, Houdini, The Big
Lebowski) the tab says so.

A step can also play a light by light pattern (PAD-2688): a file in `cab_rec/` beside `lights.show`, with a color for
every light in every frame. Three lines say how:

    rec <i> <file>                                 pattern i is `cab_rec/<file>`
    recmap <i> <first> <n> <n> ...                 light <first> plays the pattern's light n, the next light the next n;
                                                   -1 is dark. Left out when light k plays light k
    <lane> rec <ms> <i> <again> <from ms> <blend>  `i` and `again` are six hex digits, in the places of the two colors

`again` 1 starts the pattern over until the step ends. 0 is dark after its last frame. The file is `PADCREC1`, then
the period in ms, the frames and the lights (32 bit, low byte first), then red, green and blue for each light, frame
after frame. A pattern whose file is missing or damaged leaves its steps dark, and the log says so.

A show can be for a song the owner added (a music mode's file, or a file played in turn, PAD-2639). Its `song` is the
game's song the file plays in place of, and two more lines follow it:

    added <version> <the owner's file name>    `2` is Music Mode 2's file, `t3` the third file in turn, `m2t3` both
    play  <m> <file>                           plays with this file of `sounds/` in music mode m (0: in any)

The app works out the `play` lines from the `# added` notes the Write leaves in `sounds.cfg`, when it saves the shows
and again at the Write. While an added file plays, the runtime takes its show for this music mode, else its show for
any mode, else the song's own show. A show with `added` and no `play` never plays: its file is not on the machine.
A folder holds up to 128 shows.

## Random clips (PAD-2135)

Stern's random clips (the Video tab's right-click > Random clips): one of the game's clips plays one of several at
random, the game's own among them, and none plays again until all have. The Write converts the extra clips to the
clip's own format and keeps them in the title's mode folder, so they reach the machine with the modes (build the
install disc or stick on the Modes tab after the Write; a folder with only random clips builds too):

    clips.cfg     a line a clip, TAB-separated: its path in the project, then its files in clips/
    clips/        clipNNN_KK.<ext>, the extras

A project path is the end of the path the game opens (`graphics/Attract Mode/Drip_quick.webm` is
`/jjpe/gen1/<Game>/edata/graphics/...`). The game's assets are encrypted and read through its own I/O, so the
runtime (`padclips.h`, included by `jjpmodes.c`) takes the clip at `avformat_open_input`: when the slot picks an
extra, the open goes to that plain file by path; if that fails, the game's own opens as it would have. A second open
of the same clip within 1.5 s (one play) gets the same answer. The bag is not refilled per game: it runs on across
games until each clip has played. Clips under `system/` are the machine's, not the game's, and the Video tab refuses
them. Log lines start `random clips:` in jjpmodes.log. The swap clears FFmpeg's custom-I/O flag, so FFmpeg closes the
extra itself even when the game marked its own reader as custom (left set, each play kept a file open). Proven
without a key in Wonka 03.03's own root and FFmpeg 4.4 (2026-12-16): a stand-in game opened
`graphics/Wonkatania Mania/Poem_6_1.a.webm` by path, then through FFmpeg with its own reader; 9 plays went
through the bag of three, each extra read at its own size, no file left open. The game reaches the hook as it
reaches `al_flip_display` (proven live on Wonka, PAD-1515): its envelope binds its calls through the loader.

Guns N' Roses reads its pictures and clips into memory at power up and opens them later with no path, so
`gamefiles.cfg` (written beside `clips.cfg` and `themes.cfg`) lists the size, the hash of the first 4096 bytes and the
path of every file they stand in for, and the runtime tells a file by its bytes first, by its path second.

The same `padclips.h` runs in Pinball Brothers' `padvm_pbio.so` (its open family) and Spooky's Unity `padunity.so`
(the open family's GOT entries in every library the game loads, rescanned as Unity loads more). Spooky's Rick and
Morty (P-ROC) loads each extra beside the clip at boot and the clip's key gives the pick (`padmodes_proc.py`), and
Looney Tunes (Godot) swaps the player's stream when it joins and again each time it is hidden between showings
(`pad_modes.gd`; the attract player joins once per boot). Barrels of Fun uses the same runtime, and its one long-lived
player is watched as well (PAD-2358). The Big Lebowski (`padmodes_dp.py`) loads each extra at boot, cut or held to the
length of the game's own clip, which its timing counts on. Houdini, Oktoberfest and Valhalla draw
from pictures and play no clips; Hot Wheels, Galactic Tank Force and BBQ Challenge open each clip and sound in a
separate player, so neither can be swapped there. The pinHeck titles (Jetsons,
Domino's, Rob Zombie) and Alice Cooper (its screen is a separate Unity player) say why on the Video tab instead.

## Music modes and sounds (PAD-2134)

Stern's Audio-tab sound options, on Jersey Jack, Spooky and Pinball Brothers: music modes (up to 8 sets of sounds;
the operator's MUSIC MODE row picks which plays, mode 1 is the game's own, and a MODE n LOUDNESS row each), sounds
in turn or at random (never the same twice in a row, in each music mode too), sounds on shots, sounds for the
flipper buttons in attract, and a jukebox. The Audio tab keeps the picks in the project as it does on Stern. The
Write converts each file to the game sound's own format, loudness-matched to it unless the Advanced options say
otherwise, NOT cut to its length (the runtime plays the whole file), and keeps them in the title's mode folder
(`plugins/mode_sounds.py`). They reach the machine with the modes; a folder with only sounds builds too:

    sounds.cfg    what plays where, a line each, TAB-separated (below)
    sounds/       sNNN.<ext>, the files (one file used twice is kept once)

A game sound is keyed by its path in the project, the end of the path the game loads, matched by that end with case
ignored, as `clips.cfg` is. The lines:

    modes   <n> <name|name|...>         the music modes' names, mode 1 first (the MUSIC MODE row's choices)
    set     <m> <key> <file>            in music mode m (2..8), the game sound <key> plays <file>
    turn    <key> <file> <file> ...     the game sound plays its own, then each file, in turn
    random  <key>                       ... at random instead (never the same twice in a row)
    mturn   <m> <key> <file> ...        the same, in music mode m only
    mrandom <m> <key>
    shot    <switch> <file> [<mode>]    a hit on <switch> (the game's own name) plays <file>; with <mode>, only
                                        while that game mode runs
    attract <file>                      a flipper press in attract plays the next one in turn
    agap    <s>                         at most one flipper sound every <s> seconds
    jpool   songs <key> <key> ...       the game sounds the person marked as songs
    jsong   songs <weight> <file>       a song: weight 3 Common, 2 Normal, 1 Rare; none of the last five again
    # added <version> <key> <file> <owner's file name>    a note for the app's light shows; the runtimes skip it

The levels are baked into the files; the LOUDNESS rows move a whole music mode up or down on the machine. Off
Stern the jukebox has no song modes to ride, so the person marks the game sounds it plays in place of (the row menu's
"Plays jukebox songs", the sidecar's `jukebox_music`). Sounds under JJP's `system/` are the machine's own and keep
playing as they are.

Each runtime reads `modes/sounds.cfg` at start, adds a MUSIC MODE row (the cfg's names, mode 1 the game's own sounds
by default) and a LOUDNESS row per music mode (-12 to +12 dB, 0 by default) to PAD's page, saves them with its other
rows, and logs one line per swap: `sounds: <key> -> <file> (music mode n)`.

- **JJP** (`padsounds.h` in `jjpmodes.c`): the CUSTOM CODE rows `musicmode` and `mloud1`..`mloudN`. A sample's
  voice takes our sample (al_set_sample); one play started on two channels at once takes one pick. Music is a
  stream: a path (al_load_audio_stream, or al_fopen then al_load_audio_stream_f) names its key, and a stream read
  from memory (Godfather keeps each music file in its `se_` SoundEffect, then al_open_memfile) is named by the
  SoundEffect that holds that memory. Proven on Godfather 2.03 (`proof/pad2134/music.sh`); the rig's
  `run_game.sh` copies the card's `sounds/` folder too.
- **Pinball Brothers** (`tools/padvm/pbsounds.h`): swaps at the mixer (SDL_RWFromFile, Mix_LoadWAV_RW,
  Mix_PlayChannelTimed, and music through Mix_LoadMUS / Mix_PlayMusic); shots come from `pm_edge` (`sndshot` lines
  from `mkpbmodes`). The page now draws for a title with sounds and no modes.
- **Spooky Unity** (`PadSounds.cs` in `PadModes.dll`): polls the game's AudioSources; a sound played with
  PlayOneShot is not seen and keeps playing as it is. A shot's mode is matched against `Glue.RunningModes()`.
- **Spooky Godot** (`pad_modes.gd`): this Godot cannot load an external Ogg, so Godot titles take wav or mp3;
  effect loudness is written into the sound (up to 4 MB).
- **Spooky P-ROC** (`padmodes_proc.py`): wraps the game's sound player; above 0 dB is capped at the game's full volume.
- **Spooky pinHeck** (`pinheck/padsounds.c`, `padheck.c`): the build points the stock program's `link_send` calls at
  `pad_link_send`, which renames the 3-letter sound (commands 1, 8, 0x0D, 9; the bit-7 flags kept). The new wavs go
  on the card beside the PRG under free names in the port's first sound folder (`SFX/_F<f>/<f>ZZ.wav`, counting
  down). No operator page: the title.cfg key `musicmode = n` (1-8) picks the music mode, the person's first mode by
  default, and loudness is baked. No attract flipper sounds (the cabinet buttons are shift-register bits with no RAM
  address), and shot sounds play in any mode.

## Stern Spike 1 and Chicago Gaming (PAD-2162)

The same mode folders run on Stern Spike 1 (the seven DMD titles) and on the
Chicago Gaming remakes of Medieval Madness, Attack From Mars and Monster Bash.
One rules core, `tools/padvm/padrules.h`, runs them. Each platform hosts it in
the game's own program: on Spike 1 inside the grown game program
(`tools/padvm/s1/padrules_s1.h`), and on Chicago Gaming in a library the Write
tab compiles into the card (`plugins/cgc/padrules_cgc.c`, and
`plugins/cgc/padrules_z5.c` on Cactus Canyon).

The keys are the Phase 2 set: `start`, `start_count`, `start_on`, `shots`,
`points`, `seconds`, `complete`, `complete_points`, `lamps`, `lamp_blink`,
`coil_start`, `coil_shot`, `coil_hold` (with `coil_holds = on`), `ball_save`,
`panel`, `title` and the `sound_*` keys. The check names any other key and
says why it is not there.

- **Spike 1.** Ports: `tools/padvm/s1/ports/`, made by `mks1modes.py port`.
  Switch ids are node × 64 + index. Write grows the card's game program, and
  Try it plays the grown program on the Spike 1 rig for one start.
  `ball_save` is not on WWE WrestleMania (its program has no ball save to
  start).
  A card with `handicap`, `difficulty`, `coop`, `idle_pause` or
  `colour_blind` in title.cfg gets a settings
  page on the display (`tools/padvm/padpage.h`, PAD-2450; Chicago Gaming and
  Pedretti draw the same one, PAD-2519). In attract, hold
  both flipper buttons for 5 seconds. The left one goes to the next row, the
  right one changes the value, and both together save and close it. It also
  saves and closes after 20 seconds with no press. A game plays with the
  values it started with; the inactivity pause and the insert colours change as
  the page closes. They are kept in `/data/pad_settings.cfg` until the
  card is written again.
- **Chicago Gaming.** Ports: `tools/cgc_emu/modes/ports/`, made by
  `mkcgcmodes.py port <extract>` from the remake's Williams ROM. Switches and
  lamps use WPC matrix numbers (11 to 88). Sounds are the game's DCS commands
  (`sound_016c`). Attack From Mars runs the older remake program, which has
  no sound call a mode can use, so its modes play no sounds. Build puts the modes into the project, and the Write tab
  compiles them into `pad_mods/pad_rules.so` and adds its line to
  `launch.sh`. Try it plays them in the Emulate tab. `ball_save`, `start_on`
  and `panel` are not available: the ROM keeps its ball save, ball starts and
  display to itself.
  `handicap`, `difficulty`, `coop` and `idle_pause` come from title.cfg. There is no page to
  change them on the machine, because the library neither draws on the display
  nor sees the flipper buttons. The same goes for the next two games.
- **Cactus Canyon** (Chicago Gaming, versions 1.1.3 and 1.1.7). Its game program is
  not a ROM in an emulator, so its port is read from the program's own tables
  (`"host": "z5"`). Switches keep their WPC matrix numbers, lamps have the
  game's names, and sounds are the game's own numbers (`sound_259`).
  `start_on` works, `ball_save` and `panel` do not. The library's line goes
  into `service.sh`. While a video mode plays, a custom mode waits and then
  goes on with the time it had left.
- **Pulp Fiction** (Chicago Gaming, versions 1.0.2 and 1.0.4). A game program
  of its own with no names in it, so `tools/cgc_emu/cgcsyms.py` keeps the
  addresses for each version and refuses any other. The host is
  `plugins/cgc/padrules_pf.c`. `start_on` and `ball_save` work, `panel` does
  not. The coils on offer are the five drop target resets. Sounds are named by
  bank and number (`ui_210`, `sfx_190`). Write adds the library's line to
  `/home/ubuntu/startup.sh` on the card.
- **Tales of the Arabian Nights** (Pedretti Gaming, version 0.992 only). The
  same engine as Cactus Canyon's, on a 64-bit Raspberry Pi, with the same keys.
  Port: `tools/pedretti_emu/modes/ports/TOTAN.json`. Its lamps are colour LEDs,
  so `lamp_color` works. Write puts the modes inside the update's game program
  (`mkpedmodes.py embed`). Funhouse 2.0 runs a different program and is left
  out.

## How a mode behaves

* A custom mode runs while a ball is in play and ends with the ball, as the
  game's own modes do (the game stops a mode's run proc at ball end). One with
  `ends_on = clock` runs on (PAD-2493): its clock keeps counting between the
  balls, while its lamps, music and panel go back to the game, and it takes
  them again at the same player's next ball. It ends when another player
  comes up or the game is over; a tilt ends only the ball. A multiball it had comes
  back as one ball. Start
  shots counted toward `start_count` carry over between balls and reset when a
  new game starts (`start_count_reset = ball`: every ball).
* One custom mode runs at a time. A start shot is refused (and logged as
  "yielded to <mode>") while a game mode or a multiball runs.
* A start rule (`start_on`, `start_after`, `start_score`, `start_combo`) does not
  start the mode on the spot: it raises the start, and the mode starts at the
  first moment that ball when the ball is in play, no other custom mode runs and
  nothing it yields to runs. A raised start not done by the end of the ball is
  dropped (logged). Several rules on one mode: any of them starts it.
* A multiball is more than one ball in play for half a second (the count blips); one ball left ends it
  (a mode's own multiball with `multiball_until = last_ball` plays on to the ball's end, PAD-2010)
  (PAD-1512: before, nothing ended it, and every start of ours waited for the game's end). Where a folder watches the game's modes (a `start_all` or a mode's code built for API 2, PAD-1512),
  one of the game's multiballs counts from the moment its MultiballRule says it runs, before a second ball
  comes; the ones running two seconds into a ball (a title's always-on ones) do not.
* The mode's lamps live in a lamp layer of their own, above the game's mode
  layers and below its award, tilt and diagnostic layers. When the mode ends,
  or pauses for a game mode, the lamps go back to the game.
* The game draws its own floating score for every scoring shot; the panel shows
  the title, the mode total and the seconds left.
* Everything is logged to `/jjpe/temp/jjpmodes.log` on the machine.

## The input trace (PAD-1805)

The runtime records every switch of every game, so a game played on the machine can be played again on the rig
(the Emulate tab's **Replay a machine game**, with Jersey Jack picked). It runs with or without modes and is on by
default; `input_trace = off` in title.cfg, or `JJP_INPUT_TRACE=0` in the game's environment, turns it off.

- **What.** Every switch of the game's `switch_table` (direct inputs, matrix, the rest), read from each Switch's
  live byte every 2 ms on a thread of its own. The game's code is encrypted (Sentinel), so nothing is hooked: the
  recorder reads what the board reported, and the replay writes the same bytes back into the rig's input frame.
- **Where.** `/jjpe/temp/pad_input_trace.log`, moved to `.log.1` past 2 MB at the next game's start. Grab logs on
  the Network tab takes both, with `/jjpe/perm` as `perm.tar` (the machine's settings) and the mode card's
  build.json (the title, the version, the stock ISO it was built from).
- **When.** A game starts when the game state leaves the one it holds in attract (learnt after 10 s there with
  no ball in play) and a ball is put in play within 60 s; the service menu never puts one in play, so it is not
  a game. A ball ends when the ball-in-play flag drops for half a second; the game ends when the state is back
  in attract for a second. The last 15 s before the start are kept, so the coin and the Start press open it.
- **Lines.** Spike 2's (`[trace]`, `[swstate]`, `[sw]`), plus `[swmap]`: where each switch sits in the board's
  input frame (`idx=byte.mask[i].name`, `i` when the switch is inverted), so a trace replays without the port.
- **Game events.** `jjpmodes.log` gets the game's state changes, each ball's start and end, the balls in play and
  the game modes running, with or without modes: a title with no mode files is only watched, nothing in the game
  changed (PAD-1816; before, it logged none and a replay of it compared only the scores). A machine still on a stick
  from before v1.700.0 logs none: the replay card says so, and that writing the stick again fixes it (PAD-1829).

A replay boots the stock ISO with PAD's mode runtime and the title's mode folder, the machine's `/jjpe/perm` laid
in (the rig's own is kept and put back after), waits for attract, drops coins (credits are not in the trace),
then feeds every switch at the time the machine saw it. The game runs on the replay's own clock (`tools/replay/padspeed.c`,
PAD-2376), so a replay can go at 0.1x to 4x, pause, and jump forward. The rig's own trace of the replay is then checked against the machine's mode log
(`tools/jjp_emu/jjpreplayrun.sh`, `jjpreplay.py`).

### The other makers (PAD-1806, PAD-2376)

Spooky, American Pinball, Barrels of Fun, Dutch Pinball and Pinball Brothers write the same trace, as `pad_input_trace`,
next to their mode log. It is on by default; a file named `no_input_trace` in the mode folder turns it off. Its start line ends in the maker and the engine (`, bof godot`), and the machine's settings are copied beside it
at each game's start. Grab logs takes both (Spooky machines write them to the USB stick).

- **One runner.** `tools/replay/replayrun.sh` boots the maker's rig, hands its board the switches with
  `boardreplay.py`, and gives the rig back. What a maker does its own way is in its rig folder's `replayrig.sh`.
- **One clock.** The game is started with `padspeed_x86_64.so` in front of it, which runs every clock and wait it has at
  the replay's speed, pauses included. An ordinary Emulate start does not have it.
- **Not Alice's Adventures in Wonderland.** PAD's modes do not run on it, so there is nothing to record its games.

## Health counts and crash records (PAD-1796)

The same thread keeps counts of the machine's health, with or without modes and with the trace on or off.

- **`/jjpe/temp/pad_health.log`**, rewritten every minute and at each game's end: up time, games, balls, and how
  often each switch went on and off and each coil fired (pulses and holds apart; stepper motors are left out).
- **`/jjpe/temp/pad_crash.log`**: a `[start]` line each time the game starts, and a `[crash]` block when it dies
  of a fatal signal: who sent it, where it hit, the game and ball, and the last 16 switch edges.

Grab logs on the Network tab takes both.

## On a real machine

Two ways in. Both put the same files in the game's root (`/jjpe/gen1/padmodes/`,
`scripts/padmodes.sh`, one guarded line in `scripts/rungame.sh` after
`runonce.sh`), and `/jjpe/perm/padmodes.off` turns the modes off either way.

**A USB stick, no reinstall (PAD-1349, the everyday way).**
`mkjjpmodes.py stick --out <stick> --modes <folder>` writes a `hotfix` folder
(plain files, no root, any OS) to copy to the top of a FAT32 stick. On the
machine: service menu > Utilities > Software Update > USB Update, stick in. The
screen says "No update data was found". **Hold the left flipper button** and
press Plus, Minus, Plus, Minus: it asks "Press ENTER to apply HOTFIX". ENTER,
ENTER: the game runs the stick's `hotfix/runme.sh` through its own
`scripts/hotfix.sh` and reboots. Scores, audits and settings are not touched.
`runme.sh` refuses another title (`title.cfg`'s `game`), checks every file's
sha256 before copying, refuses a `rungame.sh` it does not know, and writes what
it did to `padmodes_install.log` on the stick and in `/jjpe/temp`. The same
command with `--action off`, `on` or `remove` writes a stick that turns the
modes off, back on, or takes them out (`rungame.sh` back exactly as shipped,
and the CUSTOM CODE rows' stored values cleared).
Changing a mode = edit the folder, write the stick again, apply it again.
`stick` takes the runtime from `--so`; with `--iso <stock>.iso` instead (root,
WSL) it builds it against that ISO's glibc first, which is also
`mkjjpmodes.py runtime --iso <stock>.iso --out <file>.so` on its own: the ISO's
root from the rig-shaped root cache (`/var/tmp/jjp_<label>/sda3.raw`, restored
the first time, a minute or two from a healthy Windows drive, with a progress line
every 2%), mounted read-only with no journal replay, `buildmods.sh` against its
`/lib/x86_64-linux-gnu`. With neither, buildmods.sh's `/var/tmp/jjpmodes.so`.

How the hot fix was found: the Update USB screen (`DiagUpdateUSB`) counts
Plus/Minus presses only while a flag is set, and the only code that sets it is
a handler on `HookLeftFlipperDebounced` (named `du_hlfd`, "hot fix") that sets it
while the flipper is held, the game is in test mode and the USB Update item is
the current one. `hotfix.sh` runs `/mnt/usb/hotfix/runme.sh` if there is one
(else it rsyncs `hotfix/` over `$JJPEDIR`), then `sync` and `reboot`. Nothing is
verified. (The screen's full "delta" update, a `wonka_update/` folder, goes
through a `ui.dat` the game verifies; the hot fix needs none of that.)

**An install ISO.** `mkjjpmodes.py build --iso <stock>.iso --modes <folder>
--out <new>.iso` (as root in WSL) writes the stock ISO again with the modes in
its root pieces. Install it the way the stock ISO is installed (dongle in, and
like any full install it resets scores and settings). Left without `--so`,
the build compiles the runtime from `jjpmodes.c` against the glibc in that ISO's
own root (`buildmods.sh` with `JJP_MODS_LIBDIR`; gcc in the WSL distro), so
nothing prebuilt can go stale (PAD-1350); `--so` takes one built already.

**Proof, Wonka 03.03 in the emulator (hidden, muted, Wonka's own key), 2026-11-17.**
*ISO:* `build` on the stock Wonka ISO (51 s, 3.2 GB, e2fsck clean); the rig
restored and booted the built ISO with no rig-side preload, so the runtime came
only from the ISO's own hook (`[rig] image hook padmodes.sh:
LD_PRELOAD=/jjpe/gen1/padmodes/jjpmodes.so`, "PAD custom modes: 1 mode(s)
loaded"). PAD Mode started on the TV target, scored 1,000,000 on each of five
shots and COMPLETED at 10,000,000; with `/jjpe/perm/padmodes.off` present the
same ISO booted with an empty `LD_PRELOAD`, no `jjpmodes.log`, and played stock.
*Stick:* on the stock Wonka ISO, the menu walk above (driven with `jjppoke.py`)
ran the stick: "INSTALLED 1 mode(s): PAD Mode", `hotfix.sh` asked for its reboot;
after the restart PAD Mode played to COMPLETED (10,000,000). An `off` stick
created `padmodes.off` and the next boot loaded no runtime; a `remove` stick left
no `padmodes` and `rungame.sh` byte-identical to the image's. Inside `/jjpe` the
hot fix wrote only the padmodes files, the hook and its log.
*Every other title:* `build` against its stock ISO and starter folder: Guns N'
Roses 03.03, CHAKA's LOTLJ GnR LE 3.03, Elton John 02.03, Godfather 02.03 and
Pirates 01.01 all build, stage and e2fsck clean (`rungame.sh` has the one
`runonce.sh` anchor on each), and `inspect` lists their modes.

The rig: `JJP_USB=<folder>` (jail.sh) binds a folder at the jail's `/mnt/usb`
with the automount's mode (0777), so the game sees an inserted stick, and
run_game.sh replaces the jail's `reboot`/`poweroff`/`halt`/`shutdown` (links to
systemctl) with a note in `/jjpe/temp/rig_reboot.log`: a script of the game's
can never reboot WSL. A proof restarts the game where the machine would reboot.

## Titles

`jjpport.py` reports, per title, whether its engine has every piece the
runtime needs (`can_run_modes`). `modes/ports/` holds the report for every JJP
image in the library and `modes/examples/` a starter folder for each title that
can run modes. Checked 2026-11-15 on every image in `D:\Pinball\images\JJP`, and
2026-11-16 on the five added since (PAD-1350, PAD-1364):

| Image | Engine exported | Runs modes | Library loads |
|---|---|---|---|
| Guns N' Roses 03.03 | 22,265 names | yes, emulator-proven | yes |
| CHAKA's LOTLJ GnR LE 3.03 | 22,265 | yes | yes |
| Elton John 02.03 | 22,295 | yes | yes |
| Godfather 02.03 | 21,498 | yes | yes |
| Wonka 03.03 | 18,717 | yes, emulator-proven | yes |
| Pirates of the Caribbean 01.01 | 18,693 | yes | yes |
| Dialed In! 02.02 | 17,044 | yes | yes |
| The Hobbit 04.02 | 14,855 | yes | yes |
| Toy Story 4 02.04 | 21,996 | yes | yes |
| The Wizard of Oz 08.02 | 12,260 (older engine, no Mode class) | yes, on the proc engine (static) | yes |
| Harry Potter 01.26 | 233 (no engine) | **no** | yes |
| Avatar 01.03 | 245 (no engine) | **no** | yes |
| Sonic 00.925, 00.926 | 246 (no engine) | **no** | yes |

"Runs modes" for a title other than GnR means its binary exports every engine
piece the runtime uses and its Mode vtable resolves to the same slots as GnR's
(read statically), and its starter modes pass `mkjjpmodes.py check` against its
report. Each title needs its own Sentinel key to run, and a key is per-title (it
carries the AES key that decrypts that game's code; GnR's key `H0007`s on Wonka).

**Guns N' Roses and Wonka are the two emulator-proven titles** (PAD-1335/1337,
PAD-1347). The runtime is the same `jjpmodes.so` on both and needed no change
for Wonka: everything is found by exported name, so a second title boots the
same code. On Wonka 03.03 with Wonka's own key the `Wonka-v03.03` example
started on `switch_target_tv`, scored 1,000,000 a shot through the game's own
scoring (five shots, `COMPLETED` +5,000,000, mode total 10,000,000), ran out the
20 s game timer when left alone, drew its panel in the game's `font_wba_*` fonts
(`screen: allegro ok, game text ok`), resolved all three `se_*` sounds, lit
`lp_gi_tv` our `ff2000` (red, blinking 4/s) in the game's own `lb_rendered`
composite and handed the lamp back to the game's white when the mode ended,
yielded a start shot to a running game mode (`yielded to mtv_mode`), and
confirmed `ingame_state` 5 (a ball in play). The runtime-resolved pieces that
static analysis could not settle all held on Wonka unchanged: the lamp-layer
`active` byte offset off the decrypted `render_all`, the `play` slot in the
sound object's vtable, the `ingame_state` value and the empty `background_modes`
(no always-on mode on a plain Wonka ball). Proof harness: `wonka_proof.sh`,
`lamp_yield.sh`, `lamp_lifecycle.sh`.

**The other four "yes" titles** (CHAKA's LOTLJ GnR LE, Elton John, Godfather,
Pirates) are static-matched: their port reports diff against GnR's with the same
Mode vtable slots, the same `Switch` object size and every required SDK piece
present, and their starter folders pass `check --port`. Two independent titles
booting the one unchanged runtime - GnR and Wonka, built from different games -
is what shows the SDK is generic, so these four are taken as runs-modes without a
separate live run each; any one can be run the same way with its own key.

**Dialed In!, The Hobbit and Toy Story 4** (PAD-1350, PAD-1364) are mapped from Wonka the same way:
their Mode vtable slots, hold slots and 104-byte `Switch` match Wonka's, every required
SDK piece is exported, and their starter folders pass `check --port`. Dialed In has
84 named shot switches, 216 lamps, 1,286 sounds and 17 Mode classes; The Hobbit
104, 131, 1,501 and 33; Toy Story 82, 670, 2,231 and 21. Dialed In has no lamp
named for a target, so its starter lights none (add `lamps =` by hand).
A starter's lamp is the one whose name shares the most words with the start
switch (`switch_u_target_1` lights `lp_upper_target_1`), which since PAD-1364 also
moved Elton John's, Godfather's and Pirates' starter lamps onto their start shots.

"Library loads" means the one `jjpmodes.so` loads with every import bound
(`LD_BIND_NOW`) on that image's own glibc, checked in a chroot of its root - 2.34 on all fourteen.

### Our modes run alone (PAD-1348)

With `game_modes = hold` (the default) the runtime points the start and restart
slots of every class derived from `Mode` or `MultiballRule` at its own gate: while
one of ours runs, the gate refuses the start, and the game reads that as "did not
start". The game also calls some starts directly, without the slot (Godfather's
Sicily multiball). So the start functions themselves are shut as well while the mode
runs, and the game's own code goes back when it ends (PAD-2445). The classes are found from the game's own exported typeinfo, so each title
brings its own. `jjpport.py` reports what the gate covers on a title (`hold` in its
port report), read from the file the same way the runtime reads it in the game.

The game's award functions are held as well (PAD-1991). A function named
`*_award_func` or a mode manager's `award()` (Godfather: `family_select_award_func` on the action button, `ModeManager::award` at the scoop) puts up its own
show and takes the speech channel before it asks a Mode to start, so refusing the
start alone left the game's newspaper headline over the wizard mode. While a mode of
ours holds the game off, each award function returns at once and the log says
`HELD OFF the game's award family_select_award_func`. When the mode ends, the game's
own code is put back (`the game's award functions open again`). `jjpport.py` lists them
from the file (`hold.award_functions`, and a `hold: award gate shuts` line): Godfather
02.03 has 3, Guns N' Roses 03.03 has 8 (its seven action-button awards and
`ModeManager::award`; proven live: five action-button awards refused under a mode,
all 8 put back, the game played on), Elton John 02.03 5, Pirates 01.01 5, Dialed In
02.02 2, The Hobbit 04.02 6, Toy Story 02.04 1 and Wonka 03.03 1 (each has
`ModeManager::award`). The runtime can shut up to 48. The mystery award is one of
them too (PAD-2445): `mystery_shot_collect`, or `*mystery_shot_dispatch` on a title
with no collect of its own (Guns N' Roses). Refused, it stays lit. A multiball the
player has lit stays lit too: Godfather calls `sicily_mb_qualifying_reset` straight
after the start, started or not, so `<multiball>_qualifying_reset` is shut with it
(found on the running game only; the file report does not list it).

| Image | Mode classes | Multiball classes | Slots (start, restart; multiball start, restart) | Library loads (2026-11-16 build) |
|---|---|---|---|---|
| Guns N' Roses 03.03 | 33 | 9 | 0x10, 0x18; 0x88, 0x90 | yes |
| Elton John 02.03 | 31 | 9 | same | glibc 2.34, as the build checks |
| Godfather 02.03 | 16 | 8 | same | glibc 2.34, as the build checks |
| Pirates of the Caribbean 01.01 | 2 | 10 | same | glibc 2.34, as the build checks |
| Wonka 03.03 | 25 | 8 | same | yes |
| Dialed In 02.02 | 17 | 10 | same | yes |
| The Hobbit 04.02 | 33 | 8 | same | yes |
| Toy Story 02.04 | 21 | 7 | same | yes |

**Emulator, Wonka 03.03** (hidden, muted, `C:\tmp\PAD-1348\proof3.sh`): four rounds of
the 40 named shots while PAD Mode ran. The Gobstopper multiball's start was refused
three times (`HELD OFF the game's multiball gobstopper_mb`), and once PAD Mode's timer
ran out the same shots started it (`went ahead`). The game's own modes stack on
JJP titles, and some are not Mode objects, so no gate sees them: the Oompa hurry-up
started while PAD Mode ran, PAD Mode paused for it (`PAUSED for oompa_hurryup (it
started past the hold)`) and resumed when it was over. On Wonka Wonka Wash Frenzy also
starts this way. Pirates has only two Mode classes: most of what it runs are
multiballs, which the gate holds. The CHAKA GnR LE image is a custom Guns N' Roses
build, covered by Guns N' Roses.

### Start rules from the game's hook lists (PAD-1354)

The engine announces its events through about 70 `Hook<HookX_, Arg>::list`
globals, each a linked list of the game's own callbacks it walks wherever that
event happens. The runtime adds one node of its own at the end of each list a
mode's rules need (the game's callbacks run first, ours never stops the walk),
and starts raised modes on the game's own proc thread from its lamp-render,
update and switch-dispatch lists. No game code is patched.

| `start_on` word | Game hook list | Notes |
|---|---|---|
| `ball_start` | `HookBallStart_` | every ball, every player |
| `first_ball` | `HookFirstBall_` | each player's first ball |
| `last_ball` | `HookLastBall_` | the game runs it just before the player's last ball; the runtime also takes the game's balls-left count reaching 0 at ball start (either one, once a ball) |
| `valid_playfield` | `HookValidPlayfield_` | the ball's first playfield switch |
| `ball_saved` | `HookBallSave_` | the game's ball save |
| `extra_ball` | `HookExtraBallAwarded_` | run from `ExtraBall::award()` |
| `multiball_end` | `HookMultiballEnd_` | the game runs this list every time its ball count settles, one ball or several; the runtime takes it as a multiball's end only after a multiball (more than one ball for half a second) |

`start_score` reads `score_get_player_score(game_flow_get_player_up())` as the
game scores (`HookScore_`); `start_after` watches the game's mode objects (the ones
`game_modes` yields to) for one that stops running; combos are counted in the
shot wrappers.

`jjpport.py` reports per title which hook lists it has (`hooks`, `start_rules` in
its port report), and `mkjjpmodes.py check` refuses a `start_on` word a title's
report says it lacks. Every title that runs modes has all twelve lists the rules
use: Guns N' Roses (and CHAKA's GnR LE), Elton John, Godfather, Pirates, Wonka,
Dialed In, The Hobbit and Toy Story, read off each title's own game program. The
runtime loads with every import bound (`LD_BIND_NOW`) on the Guns N' Roses,
Dialed In, Hobbit and Toy Story roots; Elton John, Godfather and Pirates use the
same glibc 2.34 the build checks against.

**Emulator, Wonka 03.03** (hidden, muted, `C:\tmp\PAD-1354\proof.sh`,
`proof2.sh`, `proof5.sh`): 13 of our nodes went onto the game's lists. The game's
first ball raised and started `start_on = ball_start` (on the proc thread, once
the ball was in play); five 1,000,000 shots in it took the score past 4,000,000
and raised `start_score = 4,000,000`, which waited for the running mode and
started when it ended; ramps hit centre, left, centre started
`start_combo = switch_ramp_left_made switch_ramp_center_made` (the wrong order did
not); the game's Oompa hurry-up, started and then ended through its own `Mode::end` (a test-only switch, `JJP_MODS_TEST_END_SWITCH`; it did not time out inside 90 s on the rig), started `start_after = oompa_hurryup`; on
ball 2 `start_once = game` refused the ball-start mode; on the last ball
`start_on = last_ball` started (balls left 2, 1, 0). `first_ball` and
`valid_playfield` were logged as the game ran them; `multiball_end` came at every
drain with one ball and was turned down. `ball_saved` and `extra_ball` were not
seen live: the hidden rig cannot drain a ball inside its save window or earn an
extra ball. They are the same mechanism, one list each, and the port reports
show both lists on every title.

**Harry Potter and Sonic are built without the engine's exports**: their
binaries export only C library and Allegro names. The runtime finds everything
by name, and their code is ciphertext until the title's own key decrypts it,
so nothing can be mapped without that key. Custom modes on them need their keys.
Avatar is built the same way.

### The Wizard of Oz: the proc engine (PAD-1365)

**Wizard of Oz 08.02 is JJP's first engine generation**: it exports 12,260 names, 120
shot switches, 149 lamps and 633 sounds, but has no `Mode` class. Its modes are plain
functions run on procs, in families named like the later Mode class's own procs:
`ecmb_run_proc` / `ecmb_grace_proc` / `ecmb_grace_grace_proc` (Emerald City multiball),
`haunted_`, `sotr_`, `rescue_mb_`, `witch_melt_`, `fireball_frenzy_`, `hurry_build_`,
`twister_mode_proc_run`, and `mmf_proc`, `mml_proc`, `mmm_proc`, `mmw_proc`, `tnplh_proc`,
`cbm_proc` (each with its own `<x>_proc_kill_func`).

There the runtime runs a mode on a **proc of its own** (`engine: our own procs` in the log),
built the way the engine's `Mode::start` runs one, read off Wonka 03.03's decrypted code:

| Piece | Mode engine (every other title) | Proc engine (The Wizard of Oz) |
|---|---|---|
| Run | `Mode::start` -> `proc_cret(run_id, Mode::start_run_func, 0)` | `proc_cret(0x7e00 + 3n, our run proc, 0)` (= `proc_create` flag 2, no survive flag) |
| Clock | `Mode::run_proc`: `proc_sleep(1)`, 125 ticks to the second | the same loop, our own seconds |
| Points | `Mode::score_and_total` -> `score_add_to_player_up(points, false)` | `score_add_to_player_up(points, false)` |
| End | `Mode::end`; the ball end kills the run proc | the run proc returns; the ball end kills it (`proc_id_exists` says so) |
| Lamps, sounds, screen, balls, coils, start rules, own media | the same | the same |
| Yield | the game's Mode objects (`Mode::is_running`) | live procs running one of the game's mode functions (below) |
| Hold | the game's Mode / MultiballRule starts gated | **not possible** (no Mode class): `game_modes = hold` runs as `pause`; the checker says so and the app offers pause |
| `.stock` files | yes | no (no Mode class to change) |

Every function it calls is the same engine function on both generations: the same mangled
name and the same byte size on Wizard of Oz 08.02 and Wonka 03.03 (`proc_create` 1,382 bytes,
`score_add_to_player_up` 492, `Lamp::set` 139, ...). The engine's proc list (head not
exported) is read off the decrypted `proc_id_exists` at install (`mov MUTEX(%rip),%rdi;
call al_lock_mutex; mov HEAD(%rip),%rax`, then `cmp ID(%rdx)` and `testb $0x10,FLAGS(%rdx)`)
and the entry function's offset off `proc_create` (`mov %r13,FN(%rbx)`); on Wonka: head
0xdc64d0, id +0x1f0, flags +0x1fc, entry +0x1b8/+0x1e8.

A game mode is a live proc whose entry is one of the game's **mode functions**: a function of
the proc's `unsigned` argument named for a mode (`mode` in it), or named like Mode's procs
(`<x>_run_proc`, `<x>_grace_proc`, `<x>_proc_run`, `<x>_proc_grace...`), or `<x>_proc` with
an `<x>_proc_kill_func` of its own - never an attract, kill, test, diagnostic, menu, timer,
lamp effect, lamp, tilt, music, match, choreography or hook function. `jjpport.py` lists
them (`proc_modes`: 27 on Wizard of Oz) and they are the names `start_after` takes there.

**Proof.** The Wizard of Oz's key is not at hand (the rule for this work: Wonka's key stays
plugged in), so it is **not emulator-proven on The Wizard of Oz**. What is proven:

* **Emulator, Wonka 03.03, the proc engine forced** (`JJP_MODS_ENGINE=proc`, hidden, muted,
  `C:\tmp\PAD-1365\proof.sh`), 2026-11-17: the proc list read off the code; a mode
  started by a start rule at ball start ran its 6 s and ended by its clock; PAD Mode started
  on the TV target, the game scored each shot (`the game scored 1000000
  (score_add_to_player_up)`), its 20 s clock ended it; five shots completed it at
  10,000,000; `lp_gi_tv` ff2000 in our layer and in the game's composite, blinking 3 a
  second (24 changes in 4 s), the game's white after; with Candy Lane running our start
  yielded to `Mode::start_run_func`, after it ended ours started, Candy Lane starting under
  ours paused it (a shot not scored) and its end resumed it; a drain killed our run proc
  (`over`) and the next ball's rule started a mode again; a multiball with no clock asked
  for 3 balls, the game's ball saver put 3 in play, and it ran on with no clock.
* **Statically, The Wizard of Oz 08.02**: `jjpport.py` says it can run modes on the proc
  engine with every proc-engine name exported; every engine name the runtime looks up is
  exported except the Mode-class and `.stock` ones the proc engine never uses; its starter
  folder passes `mkjjpmodes.py check --port`; the runtime built against its own glibc
  loads with every import bound (`LD_BIND_NOW`) through its own loader on its own root.
  Its code is Envelope ciphertext at rest (4,863 functions), so its call signatures are
  confirmed by the mangled names and sizes, not by reading its code.

### Balls and coils on every title (PAD-1353)

**Emulator, Wonka 03.03** (hidden, muted, the rig's ball feeder run headless so served
balls reach the playfield; `C:\tmp\PAD-1353\proof.sh`), 2026-11-17:

* `multiball = 3 8`: `3 ball(s) in play asked for (1 in play)`, the trough kicked two
  balls and the game counted 3 in play. `add_ball` took it to 4; the second hit was
  refused (`already 1 this run`). A drain inside the ball save was served straight back
  (the trough kicked within 0.6 s, the count stayed at 4). After the save, drains to one
  ball ended the mode (`ENDED by one ball left`), the game playing on. The mode did not
  pause for its own multiball.
* `ball_save = 15`: on at the start; the mode completed 1 s later and the save ended with
  it (`ball save ended with the mode`).
* Pulses: the knocker fired at the start and on each shot at its own 32 ms (`500` asked:
  `the game's own pulse is the most`). `coil_flipper_power_left` and
  `coil_motor_gobstopper` were refused and never driven (the sampler of the board's OUT
  frames saw nothing on them).
* Holds: `coil_magnet_left_lane 1500 8` drove 1520 ms at 25 % on (sampled) and went off at
  its time; a shot inside it was refused (`it is held already`), one 1 s after it
  (`3 s off between holds`). `coil_magnet_1 3000 4` (12-14 % on, sampled) went off when its
  mode completed at 1180 ms; `coil_magnet_2 5000` went off at the ball's end at 1614 ms.

**Every other title, statically** (2026-11-17): each title's port report has the ball
saver and Coil API (`can_balls`, `can_coils`), its starter folder (now with a
`2_multiball.mode`) passes `mkjjpmodes.py check --port`, and the library loads with every
import bound (`LD_BIND_NOW`) on the title's own root where it is cached:

| Image | Named coils | A mode may pulse | ...and hold | Library loads |
|---|---|---|---|---|
| Guns N' Roses 03.03 | 33 | 15 | 10 | yes |
| CHAKA's LOTLJ GnR LE 3.03 | 33 | 15 | 10 | yes |
| Elton John 02.03 | 42 | 23 | 6 | yes |
| Godfather 02.03 | 45 | 24 | 7 | glibc 2.34, as the build checks |
| Wonka 03.03 | 46 | 24 | 14 | yes, emulator-proven |
| Pirates of the Caribbean 01.01 | 50 | 28 | 13 | glibc 2.34, as the build checks |
| Dialed In 02.02 | 38 | 20 | 10 | yes |
| The Hobbit 04.02 | 68 | 43 | 13 | yes |
| Toy Story 02.04 | 43 | 22 | 8 | yes |

Coil holds stay off on every title until its `title.cfg` says `coil_holds = on`: the
emulator proves what the game was asked to drive, not what a real coil does with it.

## Remote buttons: `buttons.cfg` (PAD-2373)

A `buttons.cfg` beside `title.cfg` with the line `remote_buttons = on` lets the app press the game's buttons over the
machine's own remote access. Without the file, or with any other value, the runtime never looks for a press. The app
writes it from the Network tab's box (`core/title_buttons.py`), with the title's own switches for `back`, `minus`,
`plus`, `enter`, `start`, `left` and `right`, and `door = <switch> <its value with the door open>`. Jersey Jack needs
none of them.

- `/dev/shm/pad-buttons` is the press: `<release time> [sure] <name> ...`. The time is `/proc/uptime` in hundredths of
  a second. One that is past, or more than 3 seconds ahead, does nothing.
- `/dev/shm/pad-buttons.state` is the answer: `pad1 <time> <open|shut|none> <the names this game takes>`.
- Nothing is pressed while the door is shut. A game with no door switch the runtime can read says `none`, and takes a
  press only with the word `sure`, which the app adds after asking.
