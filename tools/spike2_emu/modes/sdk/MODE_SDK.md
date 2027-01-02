# Writing a game mode for a Stern Spike 2 machine

This folder is everything needed to write a game mode of your own in C and put it in
a Stern Spike 2 pinball game. A mode written here runs INSIDE the game and uses the
game's own scoring, sound, lights and display, so it plays like a mode the game shipped with.

If you are an AI agent asked to write a mode: read this file top to bottom, then
`pad_mode.h`, then `template_mode.c`. Copy the template, change it, build it and test it
with the loop below. Everything you need is in these files.

| File | What it is |
|---|---|
| `pad_mode.h` | The API. Every call a mode can make, documented. |
| `template_mode.c` | A complete mode (TARGET RUSH) that uses nearly every call. Start here. |
| `examples/README.md` | The kit every code and blocks mode can build with, `examples/intricate_kit.h` (a shot debounce, the HUD at the glass's edges, the playfield's inserts, light shows, the display priority, a countdown, a pack ledger), and `examples/desk_harness.c`, which plays any mode at the desk against a fake game. No example modes: the app ships none written for one title (PAD-691). |
| `pad_mode_assets.h` | A code mode's OWN clip, screen, music and calls, as the build carried them (see "A code mode's own clip, screen, music and calls"). |
| `mode_file.c` | The mode that runs the Modes tab's mode files. It is an ordinary mode on this API. |
| `MPF_PORTING.md` | A game already written in the Mission Pinball Framework (YAML + Python): each MPF part and the SDK call it becomes, with a whole game ported and played (PAD-1410). |
| `MODE_PARAMETERS.md` | Every key a mode file takes, every field the Modes tab saves, every call above, and what is measured about each. |
| `pad_mode_runtime.c` | The runtime, compiled into every mode. You do not edit it. |
| `ports/<game>-<version>.port` | One per game build: where the game's functions are, plus its shot names, scenes and callouts. |
| `ports/spike3/<game>-<version>.port` | The same for a Stern Spike 3 build (64-bit ARM). A build Spike 2 also has (Star Wars ELG 1.10) keeps the same file name: the folder says which machine it is for. |
| `build_mode.sh` | Compiles your modes and the runtime into one `mode.so`. |
| `port_words.py` | Fills in, or checks, a port's instruction words from the game's program. |
| `port_tool.py` | Drafts a port for another game or version from one that works. |
| `census_mode.c`, `shot_census.py` | Measure which shot each switch makes, and turn that into a port's `shot` lines. |
| `lamp_map.py`, `lamp_probe.c` | Read a game's playfield inserts into a port's `lamp` lines; hold and read inserts by hand in the emulator ("Lights: named inserts"). |

## The mode maker is in every copy of the app

Anyone can use it: no code, no sign-up, nothing to unlock. The Modes tab, its example (TARGET
RUSH) and film cutter, Try it, the Write tab's "Pending (Modes)" rows, a Write carrying a
project's modes and code modes, and the game's own modes' numbers (item 145) reaching a card
are on in every copy (PAD-763; `pinball_decryptor/core/preview.py` lists the mode maker under
`RELEASED`, and an old preview code that names it says it is no longer needed). That includes
the whole-game route: a mode that switches Stern's rules off and is the game (PAD-1400), your
modes layered over it (PAD-1401), progress saved between games (PAD-1402), the Action and
flipper buttons as shots (PAD-1403), bar meters and a screen fade (PAD-1405) and your own
attract in place of the game's (PAD-1407). A game already written in MPF ports onto them by `MPF_PORTING.md`
(PAD-1410). Nothing in this folder needs the app either: a mode
built here with `build_mode.sh` and tried with the loop below runs in the emulator.

## What a mode is

A mode is a `struct pm_mode` with up to four callbacks. You register it with
`PM_REGISTER`:

```c
static const struct pm_mode my_mode = {
    .name = "RAMP FRENZY",
    .init = on_init,          /* once, on the game's first tick */
    .tick = on_tick,          /* 60 times a second */
    .shot = on_shot,          /* every shot the game dispatches */
    .ball_end = on_ball_end,  /* the ball drained */
};
PM_REGISTER(my_mode);
```

Several modes can go on one card, and they all build into one `mode.so`. One of them
runs at a time.

## The loop

```bash
# 1. build (needs arm-linux-gnueabihf-gcc; the app's PAD-Runtime WSL distro has it)
bash build_mode.sh -o mode.so my_mode.c

# 2. try it in the emulator. The emulator lives in tools/spike2_emu (one folder up from
#    this one); its README says how to set it up, and the rig is shared, so take its lock
#    first (tools/spike2_emu/README.md). The game's root filesystem is ~/spike2root on the
#    host: the game's /lib is ~/spike2root/lib, and its /dump is ~/spike2root/dump.
cp mode.so ~/spike2root/lib/my_mode.so
cp ports/godzilla_pro-1.15.port ~/spike2root/dump/game.port
cd ..    # tools/spike2_emu
PAD_AUDIO=0 PAD_MODE_SO=/lib/my_mode.so bash watch.sh 4 &
python3 plunge.py coin; python3 plunge.py game      # start a game
python3 swpoke.py 48 150                            # press a switch for 150 ms (48 = Maser Target)
echo 1 > ~/spike2root/dump/my_mode.start           # a test trigger your mode checks (below)

# 3. read what happened, then stop the game
cat ~/spike2root/dump/mode.log
bash killgame.sh
```

`build_mode.sh` refuses a misspelt `pm_` call, and a libc call a mode must not make (rule 2).
The C compiler catches most other mistakes, because every call is declared in `pad_mode.h`.

Every file is compiled once, up to 8 at a time. With `-k DIR` each file's compiled object is kept in
DIR and used again while the file, its headers, the flags and the compiler are the same, so a card
with many modes compiles only the one you edited. The app's Write and Try it build this way.

**Which switch makes which shot** (to test with `swpoke.py`) is measured per game. On
Godzilla Pro 1.15, one 150 ms press each:

| Switch | Shot |
|---|---|
| 73 | Left ramp |
| 81 | Right ramp |
| 77 | Building |
| 76 | Godzilla target |
| 48 | Maser target |
| 78 / 79 / 80 | Powerline left / center / right |
| 85 / 86 | Shield target left / right |
| 46 | Skill shot |
| 74 (exit), 82 (enter) | Big loop |

**Test triggers.** Name them after your mode, e.g. `pm_trigger("my_mode.start")`. It
returns 1 once when `/dump/my_mode.start` appears, and it deletes the file. Check triggers
twice a second, not every tick. A trigger that feeds a shot NAME to your own shot handler
(`pm_trigger_text("my_mode.shot", buf, cap)`, then `on_shot(pm_shot(buf))`) lets you test
shots no switch table covers.

On a machine, `mode.so` goes in `/usr/local/padmode/` on the card's root filesystem,
with the game's port as `/usr/local/padmode/game.port`. The app's Write step does this;
it is not something you copy by hand. On a Spike 3 card (64-bit ARM, `prebuilt/mode64.so`)
the same files go in `/games/pad/padmode/` on the games partition, and `/games/game`
becomes `pad/padmode/padmode.sh`, which preloads the object into the game; the 64-bit
runtime opens every `/usr/local/padmode/...` path there (docs/plans/spike3_modes.md).

## The pinned object

A mode made in the tab's form needs no compiler. It is a mode FILE, and what reads
mode files is one object, the runtime plus `mode_file.c`. It is built once and committed as
`prebuilt/mode.so`; the app copies it into the emulator (Try it) and onto a card (Write).
`prebuilt/SOURCES.sha256` records the hashes of the files it was built from (`pad_mode.h`,
`pad_mode_runtime.c`, `mode_file.c`, `build_mode.sh`, CRs stripped first), the object's own
hash, and the compiler. The app finds both through
`pinball_decryptor/plugins/stern/mode_runtime.py` (`prebuilt_object()`,
`port_file(game_dir, version)`).

**After changing any of those four files, rebuild it** and commit both outputs:

```bash
wsl.exe -d PAD-Runtime -e bash tools/spike2_emu/modes/sdk/build_prebuilt.sh
```

`tests/test_stern_mode_runtime.py` fails, naming the builder, while the object is stale. The
build is reproducible: the same sources and compiler give the same bytes from any checkout.
A mode written in C (a code mode) is still built with `build_mode.sh`; to keep the tab's
mode files working beside it, build them into one object:
`build_mode.sh -o mode.so my_mode.c mode_file.c`.

## Changing a Blocks mode while the game runs (PAD-2704)

Try it builds the object with `build_mode.sh -l`, which lets one Blocks mode be replaced in the game that is up. A card's
object is built without it, so nothing here is on a card.

1. The runtime calls each Blocks mode through its own copy of the mode's `struct pm_mode`.
2. After a save the app compiles that one mode by itself: `build_mode.sh -s BASE.so -o one.so mode.c`, where `BASE.so` is
   the object the game was started with. It uses the running object's `pm_` functions and shared variables. A call the
   running object lacks ends the build with exit 4 and the name.
3. `modes/tryit.sh live one.so <slug> <serial>` puts it in the game's root and writes `/dump/live_<slug>.swap`. The runtime
   reads that every 10 ticks, loads the object, copies the new mode in and writes `ok`, `wait` or `no <why>` to
   `/dump/live_<slug>.done`. On Spike 3 `tools/spike3_emu/s3live.py` does this step. `mode.log` says `live: <slug> runs the new rules (<serial>)`.
4. A mode that is running, or whose last screen is still up, takes it when that is over.
5. The `.swap` file stays, so Restart game boots with the same rules. A new Try it clears it.

The replaced mode's own variables and hit counts start again. Shared and saved variables keep their values. What the game
reads only at its start (a clip, a screen, music, what the mode saves) still needs a new start: `live_blocks.why_restart`
decides, and the page says which part it was. Modes written in C by hand always need one. The other makers:
`tools/jjp_emu/MODES.md`, "Changing a Blocks mode while the game runs".

A mode folder may also hold `notes.md` (PAD-2221): the words its maker types on the
Modes tab's **Notes** page. The build never reads it, so it never changes
`modes_fingerprint` or a code mode's object key, and a notes edit rebuilds nothing.
Duplicate, Copy to…, Save / load and the card's modes bundle carry it with the rest of the folder.

The tab's **Try it** does the loop above for you: it builds the modes into an override set
with Write's own code (the card's own scenes, a mode's own sounds, the patched game
program), puts the object in the guest as
`/lib/pad_mode.so` with the port and mode files in `/dump` (`../tryit.sh`), and starts the
card in the Emulate tab. **New code mode…** copies `template_mode.c` into the project as
`modes/<name>/<name>.c`, and Try it builds every such file in with `mode_file.c`. A project
of code modes only needs no set: Try it compiles them, puts in the port of the card being
booted, and starts it. **Start mode now** and **End mode** reach only what the last Try it
put in the game that is up: a mode added or opened since is refused until the next Try it.
End mode also ends the code modes Try it built in, through each one's own
`/dump/<name>.stop` (a code mode never reads `mode.stop`). Try it runs on Windows and Linux;
on a Mac the emulator's container cannot see the modes yet, and the tab says so. Write on a
Mac leaves a project's modes out for now (the tools that put their files on the card run
only on Windows and Linux), and says so in the Write scan and when it is done.
Write carries a project's code modes too: it compiles them with `mode_file.c` into the card's
`mode.so` (the same compiler Try it uses) and carries each one's own clip, screen, music and
calls (see "A code mode's own clip, screen, music and calls").

## A card's own modes run in the emulator

On a machine, a card that carries modes loads them itself: the hook in its
`/etc/init.d/game_monitor` preloads `/usr/local/padmode/mode.so`, and the object reads
`game.port` and `mode.cfg`, `mode1.cfg`, `mode2.cfg` ... beside it (`../../mode_install.py` lays
them out on the card's rootfs partition). The emulator never runs a card's boot chain, it
starts `./game` directly. So `run_game.sh` asks the card before every boot (`../cardmodes.sh`):
it pulls `/usr/local/padmode` out of the card's rootfs with `parts.py --rootfs-dir` (debugfs,
no mount, no root, about 0.15 s on a stock card), puts the card's own object, port and mode
files in the guest through `../tryit.sh install`, and preloads the object. Emulating a card
then means what booting it means: pick the card in the Emulate tab and press Start, with no
project open and nothing ticked. The log says what was found:

```
[modes] this card carries 7 mode(s) of its own (ATOMIC BREATH, DESTOROYAH, ...): their runtime runs in this game, as on the machine
```

- **A runtime the launch brings wins.** When `PAD_MODE_SO` is already set (the Emulate tab's
  "apply my edits" set with modes in it, the Modes tab's Try it, a run scripted by hand), that
  runtime and its files run, nothing in the guest is touched, and one `[modes]` line says the
  card's own modes are left out.
- **`PAD_CARD_MODES=0` opts out.** The card is not asked at all.
- A card without `/usr/local/padmode` is the run it always was: no line, no file, no variable.
  What an earlier card's install left in the guest is taken out by the next run that installs
  nothing (a marker, `/dump/cardmodes.from`, says which files those are; `tryit.sh install`
  removes it with the files it replaces).
- A card whose `game_monitor` does not load the object is left as a machine leaves it, with a
  line saying so. A card that cannot be read, or a guest the account cannot write to, is a
  line in the log and an ordinary boot, never a refused run.
- A multi-boot card has ONE rootfs, the primary image's, so `/usr/local/padmode` is image 0's
  set. Since PAD-226 `mkmulticard.py` carries every other image's set to
  `/usr/local/codeselect/modes/img<N>/` (plus an empty `modes/none`), hooks `game_monitor` when
  it has to, and the card's `select.sh` binds the booted image's set - or none - over
  `/usr/local/padmode`: each image runs its own modes and no one else's. The emulator does the
  same: once its menu has chosen image N, `run_game.sh` asks `cardmodes.sh` again with
  `PAD_CARD_IMAGE=N`. A card built before this has no `modes/` directory, and every image
  still gets the primary's set, as on a machine. Proven on synthetic cards (mkmulticard
  selftest part 9, select_sh_test.sh, tests/test_spike2_card_modes.py); not yet run on a machine.

## The rules (break one and the game can crash or hang)

1. **Never block.** Every callback runs on one of the game's own threads, so return
   quickly. There is no sleeping and no waiting: count ticks instead (60 a second).
2. **No allocation, threads, sleeping, stdio or processes.** The object is built
   `-nostdlib`: use static variables, small stack buffers, `pm_snprintf`, `pm_commas`,
   `pm_read_file` and `pm_log`. `build_mode.sh` refuses `malloc`, `new`, `pthread_*`,
   `sleep`, `printf`, `fopen`, `system` and the like. Plain string and memory functions
   (`strlen`, `memcpy`) are fine: gcc emits some on its own, and they resolve from the
   game's libc.
3. **One mode at a time.** Call `pm_begin()` before starting. If it returns 0, another mode
   is running, so do not start. Call `pm_end()` when you stop.
4. **A 0 or NULL return means "not here".** Either this game's port lacks that capability
   (`pm_can(...)`), or the shot, scene, node or clip you asked for does not exist on this
   game. Log it and carry on without it.
5. **Test shot BITS.** A playfield switch often dispatches twice: first `0x1` ("a switch
   was hit"), then its own shot bit. Use `shot & pm_shot("Left ramp")`; never `==`.
6. **Find and hide your screen.** A screen the build adds is visible by default, and only
   your mode hides it. The scene it lives in can load after `init`, so try `pm_node` from
   your tick every half second until it returns the node, and hide it then.
7. **The game can move on under you.** Check `pm_in_game()` and `pm_player()` each tick,
   and end cleanly when either changes.
8. **Touch the game only from your callbacks.** Never from a C constructor of your own:
   at load time the game's `main()` has not run, and a call into it crashes the game at boot.

## Doing things

| To... | Call | Notes |
|---|---|---|
| know if a game is on, and whose turn | `pm_in_game()`, `pm_player()` | player is 1-4 |
| read a score | `pm_score(p)` | |
| add points | `pm_score_add(p, points)` | through the game's scoring; returns what was added |
| react to a shot | `.shot = fn(uint64_t shot)` and `pm_shot("name")` | port names are per game |
| list the game's shots | `pm_shot_count()`, `pm_shot_at(i, &mask)` | |
| time things | count `.tick` calls | 60 a second |
| speak | `pm_callout(pm_callout_id("ten_seconds"))` | roles: `countdown`, `ten_seconds`, `time_up` |
| count down | `pm_callout_nth(pm_callout_id("countdown"), n)` | n = seconds left - 1 |
| light the playfield | `pm_lights("blele ...")` | the game's light language; see "Lights" below |
| light YOUR inserts, over the game's | `pm_lamp_shot(shots, PM_RGB(r,g,b), PM_LAMP_BLINK, 0)`, `pm_lamp_set("MASER", ...)`, `pm_lamp_release_all()` | the game's own insert names; see "Lights: named inserts" |
| show your screen | `pm_node("hud", name)`, `pm_show(node, 1)` | see "Screens" below |
| write on your screen | `pm_text("hud", "Screen.Screen_Words")`, `pm_set_text` | |
| play a clip full screen | `pm_clip("name")` | a stock clip or one the build added; the runtime draws it until it ends |
| play a clip BEHIND the HUD | `pm_backdrop("name")`, `pm_backdrop_once("name")` | in the main-play background's place, the score panel over it; see "A mode that looks like the game's own" |
| paint an insert by its place | `pm_lamp_xy(i, &x, &y)`, `pm_lamp_paint(i, rgb)` | light shows (`intricate_kit.h`'s `kit_show`) |
| test from the emulator | `pm_trigger("my_mode.start")`, `pm_trigger_text(name, buf, cap)` | once when `/dump/<name>` appears; the file is deleted |
| read a file | `pm_read_file(path, buf, cap)` | whole file, up to `cap` bytes |
| log | `pm_log("...")` | goes to `/dump/mode.log`, prefixed with your mode's name |
| wait for the game's own battle or multiball | `pm_stock_mode_running(PM_STOCK_BATTLE \| PM_STOCK_MULTIBALL)` | the kind found (`pm_stock_mode_what` names it), 0 none, -1 this port cannot tell; see "The game's own modes" |
| react to what the game does | `.event = fn(unsigned id)` and `pm_event("ball_start")` | see "Events" below |
| note your mode's display priority | `pm_display_priority(180)` (mode file: `priority 180`) | it no longer holds the game's displays back (PAD-353); see "Display priority" at the end |

### Screens

A screen is a picture with a line of words under it. It is added to the game's `hud` scene
by the build, not by your code: the Modes tab adds one for each mode that wants it. For a
mode whose folder in the card project is `modes/<folder>/`, the build names them:

- the screen node: `PadMode_<folder>_Screen`
- its words: `PadMode_<folder>_Screen.PadMode_<folder>_Screen_Words`

For example, `modes/powerline_blitz/` gets `PadMode_powerline_blitz_Screen`. A mode must
work without its screen, because `pm_node` returns 0 when the build added none.

### Lights

`pm_lights` runs one command in the game's own light language, the same commands the
game's shows use. It returns 1 only when the command ran under a live show; without one
the game accepts the command and lights nothing. What is known:

- `blele --sweep 0 --lts <set> --red R --green G --blue B --freq 10 --use_alpha 1 --alpha 255`
  starts a colour sweep over light set `<set>`. The port's `light_lts` is the set its
  examples use (224 on Godzilla; which lamps that set covers is not decoded). Light sets
  and the owner a command runs as are each title's own, so a port without them (Jaws LE
  today) has no lights: `pm_can(PM_CAN_LIGHTS)` is 0 there. It keeps
  running until you send the off command.
- `blele --sweep 1 --lts <set> --fade 20 --rgb 0 --freq 10 --delay_start 15 --end 1` fades it
  out and ends it.

Copy a port's `example_lights_on` / `example_lights_off` and change the colour. The rest of
the language is the game's own and is not documented here yet.

### Lights: named inserts (item mode-leds)

`pm_lights` recolours one of the game's light shows. To say "THIS shot is lit for my mode", a
mode holds the playfield's inserts themselves, by the game's own names, in a colour and a
pattern, while everything it does not hold keeps doing what the game wants:

```c
static void start(void)
{
    pm_lamp_shot(pm_shot("Left ramp") | pm_shot("Right ramp"), PM_RGB(255, 96, 0), PM_LAMP_BLINK, 0);
    pm_lamp_set("MASER", PM_RGB(255, 255, 255), PM_LAMP_PULSE, 0);
    pm_lamp_set("HEAT RAY L1,HEAT RAY L2,HEAT RAY L3,HEAT RAY", PM_RGB(255, 200, 0), PM_LAMP_CHASE, 150);
}
static void shot(uint64_t s)
{
    if (s & pm_shot("Left ramp")) pm_lamp_release_shot(pm_shot("Left ramp"));   /* made: back to the game */
}
static void stop(void) { pm_lamp_release_all(); pm_end(); }
```

| To... | Call |
|---|---|
| hold one insert, or a list (`"TANK 2,ADV TRAIN"`) | `pm_lamp_set(names, PM_RGB(r, g, b), pattern, period_ms)` |
| hold every insert of some shots | `pm_lamp_shot(shots, rgb, pattern, period_ms)` |
| hand them back to the game, at once | `pm_lamp_release(names)`, `pm_lamp_release_shot(shots)`, `pm_lamp_release_all()` |
| sit under the game's shows instead of over them | `pm_lamp_priority(p)` (1-255; 255 when never called) |
| list the inserts | `pm_lamp_count()`, `pm_lamp_at(i, &shots)`, `pm_lamp_find(name)`, `pm_lamp_tie(i, shots)` (light insert i for these shots too) |
| see the game's layers | `pm_lamp_layers(priorities, max)` |

Patterns: `PM_LAMP_SOLID`; `PM_LAMP_BLINK` (on half the period, off half; 500 ms); `PM_LAMP_PULSE`
(breathes between dim and full, never dark; 1600 ms); `PM_LAMP_CHASE` (one insert of the list
lit at a time, in the order given, stepping every period; 150 ms; over ONE insert - most of Godzilla's shots have
one - it blinks at that step instead, where it was lit at every step: solid, PAD-707). A period of 0 takes the
pattern's own. A single-colour insert (`MASER`, `POWERLINE LEFT`) is lit at the colour's
brightest part; an RGB one shows the colour. Names are the game's, any case. A mode that holds
an insert another of ours holds takes it (`[pad] lamps: X takes LEFT RAMP from Y`); a mode
releases only what it holds, and an insert it took from another of ours goes back to that one,
as it was (`[pad] lamps: LEFT RAMP back to Y`), while Y still holds it (PAD-601: one insert for
two states, the lower mode's light under the higher one's); else to the game. A mode releasing
an insert it is under no longer comes back there. Every held insert is handed back to the game
when the game leaves play.
`pm_can(PM_CAN_LAMPS)` is 0, and every call does nothing, on a port without `lamp` lines.

**How the game layers its lights, and the rule.** Read off Premium 1.16 and Pro 1.15 and
watched live: the game lights through LAYERS (lamp groups). Each layer has a priority, the
show that owns it (its event), and one slot per LIGHT (one colour channel of one LED). Every
frame the compositor gives each light the game's base value, then walks the layers from the
lowest priority to the highest, and each slot a layer HOLDS (its byte +3 set) overwrites the
light's level (+2) and fade time (+8); a slot not held lets the layers below show. The output
stage then sends each light whose level changed to its node board. The game's own shows sit at
priorities 1 to 145 in the runs measured (attract `1 1 128`, plain play `3 3 3 3 4 x14 5 x4
128 145`, more 144/145 layers coming and going with its effects). So:

- A mode's inserts sit in a layer of the runtime's, at priority **255 by default**: above every
  show the game ran, so while the mode holds an insert, the insert shows the mode's colour and
  pattern whatever the game's own mode, battle or multiball does with it, and every insert it
  does not hold is untouched. The layer is created with NO show attached, so no show of the
  game's ending ever frees it; the runtime checks twice a second that it is still in the game's
  list and makes a new one if not.
- **A lower priority lets the game win where it lights.** `pm_lamp_priority(p)` (a mode file:
  `light_priority p`) puts the mode's inserts in a layer at `p`: a game show at a HIGHER priority
  covers them while it lights them, a lower one does not. Two of our layers at one priority are
  one layer. The runtime rides the game's own mechanism: nothing of the game's is hooked or
  rewritten, and the game's shows run as they always do underneath.
- **Release hands the insert back at once:** the slot stops holding, and on the next frame the
  light is whatever the layers below say.
- A held light carries the game's own fade time (`value lamp_fade`, 3 on Godzilla: what its own
  in-play inserts carry, read live), so a held insert changes the way the game's own do.

**The map: every insert, by the game's own name.** A port's `lamp` lines (below) are read off
the game program by `lamp_map.py`, from four of the game's own tables: the LIGHT records (one per
colour channel; each names its DEVICE), the device table (the name, the picture it is drawn on,
its I/O board and channel, its x/y), the LAMP table (the fixtures, `blele --lt` ids: which lights
make one RGB insert), and the SHOT table (one `cshot` object per shot bit, whose +0x10 is the lamp
the game lights for that shot; built by a static initialiser, so it is read by running that
function in unicorn). Premium 1.16 has 592 lights, 267 lamps and **88 inserts on the playfield
picture** (Pro 1.15: 585, 260, 86); 24 lines carry a shot. The inserts of the shots:

| Shot | Its insert(s) | | Shot | Its insert(s) |
|---|---|---|---|---|
| Left ramp | LEFT RAMP (RGB) | | Shield target left / center / right | SHIELD LEFT / CENTER / RIGHT (RGB) |
| Right ramp | RIGHT RAMP (RGB) | | Skill shot | SKILL SHOT |
| Building | BUILDING (RGB) | | Big loop | BIG LOOP (RGB) |
| Maser target | MASER | | Godzilla target | MAGNA GRAB |
| Powerline left / center / right | POWERLINE LEFT / CENTER / RIGHT | | Pop bumper | POP BUMPER (RGB) |
| Left / right return lane | LEFT / RIGHT RETURN LANE | | the outlanes (0x8, 0x20) | LEFT / RIGHT OUTLANE |
| the left spinner (0x800000000) | LEFT SPINNER (RGB) | | the top spinner (0x800, 0x1000) | TOP SPINNER (RGB) |
| 0x2000000000 | SELECT CITY | | 0x4000000000 | MECHA LANE (RGB) |
| the shield ramp spinner (0x20000; a Pro's right spinner) | ATTACK MECHA | | | |

PAD-658 and PAD-669 added ties the game's shot table lacks: the Left spinner's, Top spinner's and Mecha exit
bottom's switch shots (0x200, 0x2000, 0x10000000000) to LEFT SPINNER, TOP SPINNER and MECHA LANE, and the shield
ramp spinner's (0x20000) to ATTACK MECHA - the insert in front of it, the one the game's own Ebirah battle lights
for that spinner (`ebirah_stage_lamp_shield`).

The rest are named but tied to no shot by the game: the feature inserts in front of each ramp
(TANK 2, ADV TRAIN, MAGNA GRAB, TANK 3, ATTACK BRIDGE before the left ramp; TANK 5, HEAT RAY L1-L3,
HEAT RAY before the right; LITE DESTRUCTION JACKPOT, TANK 4, TESLA STRIKE, BUILDING FIRE LEFT/RIGHT
1-3 at the building; DESTRUCTION JACKPOT, TAIL WHIP inside the big loop), the scoop's SCOOP BB-BATTLE
/ -GODZILLA PWR UP / -SUMMON ALLY (the scoop dispatches only 0x1), the saucers and allies (TOP /
BOTTOM SAUCER, SAUCER, MOTHRA, RODAN, ANGUIRUS, TANK 6), the cities and wizard modes
(NY, LONDON, PARIS, TOKYO, PLANET X, KAIJU, BRIDGE, POWER, TANKS, the three WIZ), the fighters, lanes
and SHOOT AGAIN, and the GI strings and flashers (their lines carry one light each). The
port's lines say where each is (`# lamp N, I/O group G index I, at x,y` on the playfield picture).
On Pro 1.15 the game ties the shield bit its port calls "Shield target right" (0x100000000) to the
insert named SHIELD CENTER: that is the game's own table.

**Mode files** carry four keys (MODE_PARAMETERS.md has every detail):

    light          <shots> <colour> [pattern] [ms]      the inserts of these shot bits, while it runs
    light_insert   <colour> <pattern> <ms> <name>[,<name>...]
    light_shots    <colour> [pattern] [ms]              every shot that scores in this mode (automatic)
    light_priority <1-255>

`colour` is `rrggbb` or red, green, blue, yellow, orange, purple, cyan, white, pink. The inserts are
held from the mode's START and handed back at its END, whatever ends it. An older `mode.so` logs
each line as an unknown key and lights nothing.

**The port lines:**

```
data lamp_layers            0x007d408c   # the lamp group lists: free head, then the active head
data light_count            0x007d38f0   # how many lights the game counts (0 until its main() runs)
value lamp_slot_size        40
value lamp_slot_level       2
value lamp_slot_alpha       3            # non-zero = the layer holds this light
value lamp_slot_fade        8
value lamp_slot_used        36
value lamp_group_prio       4
value lamp_group_next       20
value lamp_fade             3
lamp 346,347,348  0x100000  LEFT RAMP     # lamp <R,G,B light ids | one id> <shot mask> <name>
lamp 298          0x8000000 MASER
lamp 365,366,0    0         BUILDING FIRE LEFT 1    # a 0: the fixture has no such colour
```

`lamp_group` (the game's group allocator) is the site `pm_lights` already needs. The lines go at
the END of a port, after the display-priority lines: a runtime before this one read only a port's
first 16 KB and skips a `lamp` line, so an older `mode.so` given a new port simply has no lamps
("How much a port holds", under Ports). `port_tool.py` carries `lamp`
lines to another build of the same title BY NAME, re-read from the target program with
`lamp_map.py` (the light ids move), and leaves them out for another title.

**What is proven (emulator-proven on Godzilla Premium 1.16, item mode-leds RUN 5: a copy of the stock
card launched as the Emulate tab launches it, muted, `mode_file.c` + `lamp_probe.c` built from this
branch).** The observable is the node bus itself: every frame the game sent to the insert boards
(nodes 8 and 9) under `PAD_NB_TRACE=1`, decoded with the repo's twin of the boards' grammar
(`leddecode.wide_decode`), each channel's last level kept, against the probe's commands on the same
millisecond clock:

| When | The held inserts' channels | The rest of nodes 8 and 9 |
|---|---|---|
| attract, `LEFT RAMP` red | R 255, G 0, B 0 for 100% of the 5.3 s | 91 other channels kept changing (the attract show) |
| attract, released | LEFT RAMP back in the attract show (0..255, 18 changes) | 109 moving |
| play, `LEFT RAMP` blue | R 0, G 0, B 255, 100% (the game had it white) | the game's powerline blink went on (24 changes) |
| play, `MASER` white blink 500 | 0/255, 17 changes in 4.3 s, 51/48% | |
| play, `BUILDING` blue pulse 1600 | B 40..245 smoothly, R and G 0 | |
| play, `HEAT RAY L1,L2,L3,HEAT RAY` chase 200 | each lit about a quarter of the time, in turn | |
| play, `release LEFT RAMP` | white again (the game's in-play layer holds it at 255,255,255) | |
| a mode FILE (`light_shots orange blink`, `light_insert cyan pulse TOP SPINNER,BIG LOOP`, `light 0x70000000 purple chase`) | the ramps orange (R 255, G 96), BIG LOOP G/B pulsing 40..255, the powerlines in turn; handed back at its END | |
| a BATTLE (the stock query said so): `LEFT RAMP` red, `RIGHT RAMP` green, `MASER,BIG LOOP` blue blink | exactly those channels; MASER 0/255, 29 changes in 7.3 s | 11 other channels kept changing (the battle's show) |
| the same, `prio 1` | MASER went to the game's steady 255: the game's own layer at priority 3 holds it and now covers ours. The ramps and BIG LOOP stayed ours (no layer of the game's lit them in the battle) | |
| the same, `prio 255` | MASER blinking again (25 changes in 6.3 s) | |
| battle, `release_all` | the ramps and BIG LOOP back to the battle's 0, MASER to its 255 | |

The runtime's own reads agree (`lamp_probe.c slots`): the compositor's output record for a held
light carries our level and our layer's fade, with the game's in-play layer (priority 3) still holding
the same light underneath. `lamp_probe.c wiremap` read the output stage's board lists live: every
playfield light goes out on the channel the device table says (LEFT RAMP-R/G/B = node 9 channels
48/49/50, MASER = node 8 channel 62). No crash in any run (segv 0).

**Not proven:** a real machine (nothing was flashed); Pro 1.15 (its map and layer values are read at
the desk only); a multiball; what a node board shows if the game also runs a board-side effect on a
held channel (none was seen in these runs: the game's strobes on the ramps go out on the level path,
under the layer). In RUN 5 about one node 9 frame in ten was of a form the decoder then refused (the
long bitmap body, `a2`/`aa`/`ba`); it is read now (below), and every node 8 and 9 frame of that game
closes exactly.

**The rig's LED view (the virtual playfield) shows the Godzilla inserts, the game's and a mode's.**
Godzilla's insert boards take their levels in the bitfield grammar the rig already had a decoder for
(`hwshim.c` `led_wide_walk`, `leddecode.wide_decode`; the builder behind Premium 1.16's `0x5b0468` /
`0x5adf20`). That decoder was switched off for godzilla by a per-TITLE vote (item 85): the vote was
drawn over every board, godzilla's strip boards (nodes 12, 14) do not speak the grammar, and a board
that sends the LONG bitmap body (a window of more than 8 groups, which the walk then refused) failed
too, so the title said no and the insert boards were read with the older shapes, which read this
build's frames wrong or not at all. Now each board votes for itself with its own multi-lamp frames
(`led_node_wide_publish`: 200 votes, 90% exact), and the long body is read. On Premium 1.16 nodes 1,
7, 8 and 9 say yes (200 of 200 each, about 70 s into a boot), 12 and 14 no; the same vote over Pro
1.15's attract trace (item 27) gives the same answer. A title whose own verdict is yes (batman) and a
board that says no are read exactly as before. RUN 6: the virtual playfield in a stock game's attract
(`run6a/pf_attract_*.png`) and during the lamp probe (`run6b/pf_held_*.png`: LEFT RAMP red, MASER
blinking, the HEAT RAY chase, the game's own show around them).

**The instrument** (`lamp_probe.c`, built beside `mode_file.c`): `/dump/lamp.do` takes `set`,
`shot`, `release`, `release_shot`, `release_all`, `prio`, `layers`, `list`, `watch <ms>` (the
layers whenever they change), and two raw porting reads, `slots <lists> <output array> <light>`
(every layer's slot for one light and the compositor's output record) and `wiremap <board table>
<board count>` (every light the output stage sends, and the board channel it goes out on).

### A hit answers, and a lit shot flashes (PAD-415)

David after a machine test: "the inserts that are lit for shots should pretty much always be flashing - when they're
solid, they look broken, especially if i hit the shot and i don't get audible or visual feedback that it registered."
While one of our modes runs, the game's rules see no shots (PAD-347/PAD-398), so the game plays none of its own sounds
or insert flashes for them: a hit has to answer from the mode.

```c
pm_lamp_flash(shot, PM_RGB(255, 255, 255), 480);   /* the hit shot's inserts strobe white, then show the mode's pattern */
pm_hit_sound(++hits);                               /* the game's own hit sounds, one step higher a hit */
```

`pm_lamp_flash` strobes the inserts of `shots` (60 ms on, 60 off) for `ms` (480 when 0, 2000 at most) over whatever
the mode holds them in, then shows that again; an insert the mode does not hold is held for the strobe only and handed
back after it, and one the mode releases mid-strobe finishes the strobe first. `pm_hit_sound(n)` plays the n-th of a
rising run of the game's own hit sounds the port names (`value hit_sound_<n>`; past the last, the last), never two
within 100 ms; `pm_hit_sounds()` says how many (0: none on this game). On Godzilla Premium/LE 1.16 the run is the
Sound Test's PITCHED HIT ORCH 1 to 8 (requests 367-374): the Sound Test's node id is the request id, and a census of
the stock game's shots agreed (a shield target played 345 MECHAGODZILLA TARGET 2, the ramps 420 LEFT RAMP and 443
RIGHT RAMP, the Maser target 436 MASER CANNON TARGET); each holds the effects channel the game's own shot sounds use
for about 2 s.

The kit does both for every hit that counts while the mode runs (`kit_fresh` -> `kit_hit`), the climb starting again
at each start; a form-built mode's scoring shots do the same (`mode_file.c`). And the kit's lights speak the game's
language: a lit shot BLINKS (`KIT_LIT_MS`, 500 ms, with no clock on it; faster with one), pulse is optional or a step
not next yet, and SOLID means done - never a shot still to make. Emulator: six KIRYU charge hits strobed their inserts
(the shield left insert's three channels flipped 11 times in the 1.2 s after its hit) and played 367 to 372; on David's
Premium every scoring hit strobed and sounded.

### Lights on every title (item 164)

Only Godzilla, Jaws and King Kong carry the game's light language (`blele`), so `pm_lights`
cannot work on the rest. The named-insert layer above works on every framework measured, so a
mode's Lights go through it there: `pm_lamp_all(rgb, pattern, ms)` holds every insert the
port names (mode file: `light_all <colour> [pattern] [ms]`), and the tab writes
`light_all <colour> pulse` for a title whose profile says `light_route` "inserts".

Every port whose inserts `lamp_map.py` can read carries the block now. It takes four things
from the build's own program:

- **`data lamp_layers`**: the first global the lamp-group allocator loads. The allocator is
  the first call inside the port's `lamp_group`.
- **`data light_count`**: the light table accessor's bound. Both agree with every port that
  had them before.
- **The slot layout and fade**: Godzilla's values.
- **The `lamp` lines**: read on the title's own playfield picture (`lampmap.playfield_image`),
  since each title names its own. `lamp_map.py` also reads `-R` written as ` - R` (Venom),
  lamp kind 6 (Deadpool Pro, TMNT Pro: left without lights) and single-colour tables with no RGB
  lamp (Star Wars ELG).

**Emulator-proven (2026-09-25):** a mode file's `light_all ff00ff solid` on each of 20 builds (and 5 SWELF builds, below).
The shim's LED view (`dump/padled`, a board channel per light: node = the light's I/O group +
1 on most, + 2 on Godzilla, Munsters and TMNT Pro) was copied before the mode, twice while it
ran, and after it ended. The rule: while the mode ran, every addressed RGB insert (or, on a
title with none, every single-colour insert) read R >= 200, G <= 40, B >= 200; none did before
or after, beyond what the game's own show lit.

- The 20 builds: Beatles, both Deadpools, D&D, Elvira, Foo Fighters, both Bonds, Jaws, John
  Wick, JP LE, King Kong, both Led Zeppelins, Metallica, Munsters, both Star Wars, TMNT Pro
  1.59, X-Men and Venom.
- Deadpool LE held 23 of 30 (its arrows are addressed but stay dark: another output path).
- Star Wars LE held 29 of 38.
- On Jaws and King Kong the game's own shot table ties 26 inserts to shots, so "Light the
  shots that score" works there too.

**The SWELF generation** (Aerosmith, Avengers, Batman, Guardians, Iron Maiden, Mando, Rush,
Stranger Things and Sword of Rage) has no Godzilla-style light table. Its DEVICE table is found
through the light accessor instead: 24-byte records whose word 3 points at a {u32, name x5}
record, word 4 is the board node and channel, and word 5's low half is the class (4 = LED). A
light id is the device's index, and the game's light count is that table's length (313 on
Aerosmith, logged by the runtime). The `lamp` lines are every LED but the cabinet's, a
fixture's -R/-G/-B or -RED/-GRN/-BLU on one line, with the board address in the comment.

The shim reads only some of this generation's boards: it refuses the bank form, about half the
frames. So the proof is the boards it does read:

| Build | RGB inserts in our colour (before → during) | Single-colour inserts lit (before → during) |
|---|---|---|
| Aerosmith | 0 → 11 of 22, on exactly the channels the device table names | |
| Guardians | 5 → 42 of 76 | |
| Rush | 3 → 21 of 25 | |
| Mando | 0 → 4 of 15 | 6 → 26 of 80 |
| Batman | | 7 → 20 of 72 |

All five went back after the mode ended.

Later the same day, with the insert lines back in: Avengers (2 of 2 readable colour inserts held,
none before), Sword of Rage (8 of 24, none before) and Iron Maiden (5 of 21, 1 before) - the same
partial proof. TMNT LE: all 18 colour inserts once its game started.

Not yet: Stranger Things - its inserts are driven in the BANK form on bank 1 (`[nbcmd] 90`, `b0`,
`b2` with the prefix 0x24 / 0x34), which the shim refuses. Its port carries the lines; the tab
leaves Lights off until one is seen.

### Sounds of your own (item 150)

The game plays sounds by REQUEST id: a request names one or more sound ids, and each of
those names a record in the card's sound bank. A sound the card never had is added by the
BUILD, not by your code: it appends a record to the bank and re-points one stock request
(the "carrier") at it. Your mode then plays the carrier by id:

| To... | Call |
|---|---|
| play a request | `pm_sound(request)` - no city variant is swapped in, unlike `pm_callout` |
| know it is still playing | `pm_sound_active(request)` |
| stop it | `pm_sound_stop(request)` - every channel playing it; 1 if one was |

Each returns 0 on a port without `sound_play` / `sound_active` / `sound_stop` (there is no
`PM_CAN_` bit for them). A carrier must be a request the game itself never plays while
your mode might, or the game plays your sound at its own moment: the per-title list of
safe carriers is in item 150's entry in the old task queue, measured by `sound_census.c`.

Mode files carry four keys for this, read by `mode_file.c`:

    sound_start <request> [ms]          played when the mode starts
    sound_shot  <request> [every] [ms]  played on every scored shot, or on every Nth
    sound_end   <request> [ms]          played when time runs out, instead of callout_end
    music       <request> [sid]         started with the mode, started again whenever no
                                        channel plays it, faded out at every end; with a sid,
                                        the mode's own bed (below)

**Lengths.** A record appended for a sound is never shorter than the carrier's stock record, so
a SHORTER sound is followed by silence. For music the build tiles the WAV in whole repeats past
the carrier (`mode_sounds.build_bank(music=)`), so the record loops it with no gap. For a call,
`[ms]` is the sound's own length: `mode_file.c` stops the carrier once `[ms]` + 1/8 + 120 ms have
passed, so the silence does not hold the speech bus (a 1 s start call on a 4.6 s carrier would
otherwise drop a shot call 2 s later). An older `mode.so` reads only the request.
`pm_sound` returns 1 when the game ACCEPTS the request, also when the bus then refuses it, so a
`mode.log` line saying a call "played" is not proof it was heard: the channel dump
(`sound_fire_mode.c`, `sound.dump`) or the capture decides (item 150 RUN 8).

**On a card (item 149).** Write puts a tab mode's start sound, shot sound and music into the
card's sound bank, each on its own carrier from `mode_sounds.TITLES` (Godzilla Pro 1.15 and
Premium/LE 1.16 so far), and writes these keys into its mode file; each mode's music goes on a
bed of its own (below). A sound it cannot carry (a title with no measured carriers, the carriers
or beds run out) is left out, and the log and the Write scan say so. The END sound stays on the
title's time-up request.
Try it's set is Write's, so a Try it run plays the same sounds.

**Buses and priority.** Music, speech and each kind of effect play on a BUS that holds one
sound at a time. A new request takes a bus from a playing one of lower priority, or of equal
priority when the playing one's steal flag is set, and is otherwise not played at all. The
game's music takes the music bus back from yours (both priority 1, flag set), and a call of
yours at the carriers' stock priority 2 is dropped while any other speech plays. So
`mode_file.c` sets its carriers at every start with

| To... | Call |
|---|---|
| change how a request competes | `pm_sound_priority(request, priority, flags)` - -1 leaves one as it is; returns the old `priority << 8 \| flags`, or -1 without `data sound_requests` / `sound_request_count` in the port, or on a record whose priority byte is past 9 that it never changed (real ones go up to 255: Godzilla's "player added" is 196; one it changed itself it takes past 9 and back, PAD-1220) |
| give a request its own priority and flags back (PAD-682) | `pm_sound_priority_stock(request)` - as `pm_sound_priority` first found them, also on a swap still armed on it; a mode's music carrier gets them back once its music has faded at the end, since a carrier can still be one the game plays (Bond LE 1.06: 94 is Bird One Multiball's music, and with its steal flag left cleared the game's next music could not take the bus from it) |

start and end calls to priority 4, shot calls to priority 3, all three without the steal flag
since the item 150 follow-up (with it, an equal-priority sound cut them mid-sound), and the music
without the flag. So a call takes the bus from the game's lower-priority speech (after fading it,
see below) and is never cut by an equal one; a shot call waits under the game's priority-3 speech
(multiball intros, super jackpots, the ball-start lines); a start or end call cuts that too. Use
it only on a request the game never plays itself. MODE_API.md, "Sound BUSES and priority", has
the measurements.

**A carrier playing yours is not the game's song (PAD-740).** Some games keep speech and light cues in step with
a song of theirs: every tick their music sync asks the sound engine which of its synced songs plays (the engine's
"which of these requests plays", `sound_active` + 0x40 on all 53 newest Spike 2 builds) and plays that song's cues at its
position. Bond LE 1.06's music carrier 94 is Bird One Multiball's music, and its 31 speech cues (requests
1019-1049, from 55 s in) played over a mode's own music on 94. While a music carrier carries a record of yours (a
`pm_sound_swap` with priority -1 armed on it - the music's - or `pm_sound_sid` pointing it at a bed), the runtime hands the engine the list
without it, so no game code takes your sound for the game's own. No port line: the runtime finds the function
after `sound_active` by its six words and says so in mode.log ("does not count a carrier playing ours").

#### A music bed of your own, and no clicks (item 150 follow-up)

Godzilla has ONE music carrier (request 125), yet every mode can have music of its own. The
play worker reads a request's list of sound ids (the pointer at +8 of its 20-byte record) at
EVERY play, so the build binds each mode's bed to a sound id that no request names (a BED,
`mode_sounds.TITLES[...].beds`, grown and re-pointed like any own sound) and the mode points the
carrier at its bed while it runs:

| To... | Call |
|---|---|
| make a request play ONE sound id | `pm_sound_sid(request, sid)`; `pm_sound_sid(request, 0)` puts the request's own list back. 1 = done; 0 without the port's request table |
| fade a request out, then stop it | `pm_sound_fade(request, ms)` - linear in dB (the codec's volume step, 1/3 dB each, on every voice of every channel playing it) down to -86 dB, then the stop, in silence. Without the port's `value sound_channel_*` / `sound_voice_volume` lines it stops at once. `pm_sound` on a request still fading ends that fade first |
| duck a request under another (PAD-678) | `pm_sound_duck(request, steps, ms)` - takes `steps` more (1/3 dB each) off every voice playing it, on top of its own volume, ramped over `ms`; `steps` 0 ramps it back. A stop or a `pm_sound_fade` ends it. A mode file's music goes down 28 steps this way while one of its own calls plays: the game's speech carriers already duck it 20, and the game's own clip sounds duck its music 48 (Bond LE 1.06, measured) |
| see what plays | `pm_sound_playing(requests, buses, max)` - the request and bus bits (0x01 music, 0x02 voice) of every channel playing; -1 without `data sound_channels` |

The mode file says it with a second number: `music 125 618` = carrier 125 playing bed sid 618.
An older `mode.so` reads `music 125` and plays the carrier's own (stock) record.

What makes the sounds click-free (David's run of the film pack, 2026-09-18: every one of the 39
clicks on our sounds in his capture was one of these, the old task queue item 150):

- **The build.** The boot derive reads two 512-byte WINDOWS of every record, at a quarter and
  three quarters of its body, and they set the codec parameters of every record AFTER it (never
  its own). The build used to put the scaffold's bytes back in each appended record's windows,
  and the card played ~6 ms of the copied stock sound there - also in a call's silent tail. Now
  the appended records are encoded ALONG the chain (`engine._chain_encode_appended`): each with
  the parameters the chain gives it, its bytes put in, the chain carried on from them. Nothing is
  restored, and no firmware patch is needed. And a record's declared duration (the descriptor's,
  in 1/4000 s) now ends where its audio ends: the voice played ~10 samples past the codec's
  output, a burst at the end of every appended record and at every loop of a looping one.
  And the machine also plays the codec's LEAD-OUT block past `length - 200`: an appended
  record's bytes there were the scaffold's, an 11000-21000 count burst at every record end and
  loop seam. The encode now covers 400 samples of silence past the end
  (`engine._APPENDED_TAIL`), inside the room the appended body already has.
- **Music loops.** `mode_sounds.loop_wav` makes a bed a seamless loop a whole number of 441
  samples long (so its declared duration is exact), crossfading the audio that follows its end
  onto its head; the encode puts no edge fades on it and low-passes it as a circle. The loop is
  then repeated so the record OUTLASTS its mode (`mode_sounds.bed_min_frames`: the mode's
  seconds + 3, at most 150 s): the engine's own restart of a record at its end drops ~4 ms,
  in the game's own tunes too, so a mode's music never reaches it.
- **The runtime (`mode_file.c`).** Nothing is cut while it sounds. Calls no longer carry the
  steal flag (the game's equal-priority speech and the mode's own next call cut them); a call
  whose own sound is over is faded (40 ms) before it is stopped, never cut; a shot
  call whose previous call still sounds is skipped; a call that would cut the game's
  lower-priority speech fades it first (60 ms) and plays 70 ms later, and one the bus refuses
  waits (1.5 s for a start or end call, 0.8 s for a shot call) before it is dropped with a log
  line. The game's music is faded out (250 ms) before the mode's starts; any music of the
  game's (a request of priority 1) that plays during the mode is faded out too; at the end the
  mode's music FADES (400 ms) and the game's music that was playing at the start is played
  again - before, the end left nothing playing until the game's next music request.

`sound_census.c` (a porting instrument, built with `-p` and preloaded INSTEAD of a mode:
both hook the tick) logs every request the game makes and dumps its 8 sound channels twice
a second; `sound_census_read.py` turns that into per-phase counts and channel holds.
`sound_fire_mode.c` plays, polls and stops requests from `/dump/sound.fire`,
`sound.active` and `sound.stop`, beside `mode_file.c`; `sound.prio "<request> <priority>
<flags>"` calls `pm_sound_priority`, and `sound.dump "<ms>"` logs the channels playing
(request, priority, flags, bus, serial) whenever they change.

#### Every other title: the carrier's own key swapped in (item 163)

Godzilla's carriers are its Japanese variants and its music beds are sound ids no request names.
Neither travels: the newer titles PLAY most of the sound ids their request table leaves out
(D&D's character banter from u32 sid tables, Foo Fighters' variant structs, Venom and JP lines
reached from data no static scan finds), so re-pointing one would change a line the game says.
Every other title (`mode_sounds.TITLES[...].swap`) touches no stock sound id at all:

- **The build** grows each carrier's own record with the mode's sound and leaves every descriptor
  as the card had it (`engine._plan_descriptor_repoint(keep=...)`), so nothing the game plays
  names the appended record. The mode file (and a code mode's `.assets`) gets
  `swap <request> <stock key> <our key>`: the carrier's record key and the appended one's.
- **The mode** plays the carrier with `pm_sound_swap(request, stock, ours, priority, ms)` armed:
  the runtime's `sound_lookup` hook hands back OUR key for every lookup of the STOCK one (by key,
  so the worker thread's later lookup and a looping descriptor's every loop both get ours), and
  puts it back from its own tick once `ms` (and a second) have played: only the lookup at the start of the play needs it. A call is
  swapped for its play; the music for as long as the mode runs, then for its fade.
- **The carrier's descriptor still sets the bus, the loop and HOW LONG it plays.** So a call must
  be no longer than its carrier's own record (the build refuses a longer one, and the carriers
  are the title's longest unplayed calls), and the music carrier is a stock tune (minutes long).

**The end sound on a carrier (item 164).** On a title whose time-up callout is not known, there is
no request to re-point for the end sound, so it rides a carrier like the start and shot sounds:
the mode file says `sound_end <request> <ms>` with its `swap` line, and mode_file.c plays it when
time runs out. Each mode gets its own (a card no longer carries one end sound for the whole game
on those titles). `mode_project.end_sound_carried` says a title has the carriers for it. Heard in
the emulator at time-up, after the game's own countdown, on 16 builds (2026-09-25): Avengers, The
Beatles, Foo Fighters, Iron Maiden, John Wick, JP LE, JP The Pin, the Led Zeppelins, Mandalorian,
the Star Wars builds, Sword of Rage, the TMNTs and X-Men; then Deadpool LE and Pro and Elvira 3 once a
sound census (the scripted game with the runtime's sound log on) gave them carriers of their own and their
ports gained the sound sites (item 163 had left them out: their catalogs were built from empty site caches).

| To... | Call |
|---|---|
| play a request with another record for one play | `pm_sound_swap(request, stock_key, our_key, priority, ms)` (keys: 8 bytes), then `pm_sound(request)`. 1 = armed; 0 without the port's `sound_lookup` site - then do NOT play it, the carrier would say its own line |

### A code mode's own clip, screen, music and calls

A mode written in C gets its own sounds and pictures the same way a form mode does: the BUILD adds
them, and the mode plays them by name. The project keeps them beside the code, in
`modes/<folder>/assets.json` (`pinball_decryptor/plugins/stern/code_modes.py`):

```json
{
  "format": 1,
  "name": "KING GHIDORAH",
  "seconds": 90,
  "screen": true, "screen_art": "screen.png", "words_on_art": true,
  "clip": "clip.mp4",
  "music": "music.wav",
  "calls": {"sever": "sever.wav", "won": "won.wav", "spike": {"wav": "spike.wav", "priority": 3}}
}
```

`seconds` is the longest the mode can run (its music bed is repeated to outlast it, up to 150 s).
`words_on_art` puts the mode's words on the picture's bottom band (a darkened strip the examples'
pictures carry) instead of under it. Each CUE (`sever`, `won`, ...) is a word the mode's C uses; the
file maps it to a WAV. A call at priority 3 is one that repeats (it waits under the game's own
priority-3 speech and is skipped while its previous play still sounds); 4 is the default.

Write (and Try it, which is Write's code) then:

- adds the screen to the HUD scene and the clip to the video bank, named after the folder
  (`PadMode_<folder>_Screen`, `PadMode_<folder>_Clip`), in the same pass as the form modes';
- puts the music on a bed of its own (or, on a title with no beds, swaps it in on a music carrier) and
  each call on a CARRIER, from the same allocator as the form modes' sounds
  (`mode_write.choose_code_sounds`), and grows and encodes them the same way. Carriers are SHARED across
  modes (hud-layers): each sound is its own appended record - a grown copy of a HOST record, the
  carrier's own when free, else a stock record of the same channels no longer than the carrier's - and
  the mode swaps the carrier's key for its record for its own play (`pm_sound_swap`). Within one mode
  each call takes another carrier, and a call is no longer than its carrier's record (the carrier's
  descriptor says how long the play is). So what limits a mode is its own calls against the title's
  carriers (21 on Godzilla), not every mode's together;
- compiles the project's code modes with `mode_file.c` into the card's `mode.so` (build_mode.sh in the
  app's Linux) instead of the pinned object;
- writes `<folder>.assets` beside it, naming what it carried:

```
name   KING GHIDORAH
screen PadMode_ghidorah_heads_Screen PadMode_ghidorah_heads_Screen.PadMode_ghidorah_heads_Screen_Words
clip   start PadMode_ghidorah_heads_Clip
music  125 576
call   sever 1186 1400 4
swap   1186 a20a51102c1c0020 d1eaa8b4ae100000 call:sever
```

A `swap` line names the carrier, its own record key, the mode's appended record key, and whose it is
(`call:<cue>` or `music`). The runtime logs `sound swap: request N looked up <stock>, took <ours>` the
first time the game looks each one up: the proof the play was the mode's own record.

The mode reads it with `pad_mode_assets.h` (a header, nothing added to the runtime):

| To... | Call |
|---|---|
| read the file (once, at init) | `pa_load(&own)`, with `static struct pa_assets own = { .folder = "ghidorah_heads" };` |
| every tick, running or not | `pa_tick(&own)` (an end call outlives the mode; the game's music comes back after) |
| the mode starts | `pa_start(&own)`: the carriers' priorities, the music (the game's fades out 250 ms first), the start clip half a second later |
| an event | `pa_call(&own, "sever")`: 1 if the card carries that cue, else 0 (play the game's own call then) |
| another bed, with a fade | `pa_music_change(&own, "swamp", 1500)` (PAD-1667): the bed playing fades out over the ms, then this one starts and fades in over the same; `"music"` is its own first bed; `NULL` fades the music out and keeps it quiet while the mode plays on (the game's music comes back only at `pa_end`); the same bed again plays on. A video mode's music changes this way (`vm_sound.h`) |
| the mode ends | `pa_end(&own)`: the music fades (400 ms), the carrier's list is put back, the game's music plays again |

It follows mode_file.c's rules (the section above): no steal flag on any carrier, the game's lower
speech faded before a call, a call the bus refuses waits (1.5 s, 0.8 s at priority 3), a call faded
(40 ms) once its own sound is over, never cut. Two more for a mode with many calls: a call of the
mode's own that still sounds is faded (30 ms) for the next one (the newest event speaks), and a
priority-4 call played again while its previous play still sounds starts over (the sound engine
does not restart a request that is still playing; without the fade the second event is silent).
A call ducks the mode's music while it plays unless its line in the file ends `noduck` (PAD-1667: a
code mode's `assets.json` call with `"duck": false`; a video mode's effects that do not duck). It logs every play, and what holds the music bus
whenever that changes and a second after the end (`own sound: the music bus now holds: 125`).

On the card the files sit beside `mode.so` in `/usr/local/padmode` (`mode_install.py --asset`); a
card of code modes only carries no mode file at all. The emulator's card reader (`../cardmodes.sh`)
and Try it's installer (`../tryit.sh install`) put them in `/dump`. Emulator-proven on Godzilla Premium 1.16 (the showcase card, 2026-09-18).

### What is measured, and what is not

- **Countdown callouts:** variants n = 0..4 (5 down to 1) are proven. Others are not measured.
- **Scoring:** `pm_score_add` goes through the game's scoring, so the playfield multiplier
  applies. There is no call that bypasses it. The return value is what the game actually
  added, and it can be 0.
- **`.ball_end`:** the game's end-of-ball broadcast, the one every stock mode ends on. What
  it does on a multiball drain or a ball save is not measured.
- **`pm_in_game()`:** a player is up, and the game's mode mask shows none of the port's
  `mode_mask_busy` bits. Those bits are set at game over and in menus; they are not fully
  decoded.
- **Repeated shot bits:** on Godzilla a switch dispatches `0x1` and then its shot bit; on
  Jaws both come in one dispatch; TMNT Pro sends only the shot bit. Whether one shot
  can repeat its own bit (a loop, a spinner) is not measured for every shot. Spinners
  are known to send several different bits.
- **Threads:** the runtime logs which thread the tick, shot and ball-end callbacks run on,
  on every boot (`[pad] tick callbacks run on thread N`). On Godzilla Pro 1.15 the tick and
  shot callbacks were measured on the same thread, and on Jaws LE 1.02 all three were, so
  they cannot overlap there. On another game, read those lines before sharing state
  between callbacks.
- **Clips race the game's own.** There is one video surface. A clip you start on a shot
  that also starts one of the game's clips (a Maser Target hit on Godzilla does) can be
  replaced by the game's clip. A clip started from the tick, or a moment after the shot,
  keeps the surface. Measured again in item 141 on Godzilla Pro 1.15: a mode file's
  `clip_start` played inside the Maser trigger shot never reached the glass; played 500 ms
  later from the tick it did (at +1, +2, +3 s). `mode_file.c` now waits
  `CLIP_AFTER_SHOT_TICKS` (30) before a clip a shot starts; do the same in a mode in C.
  One clip waits at a time and the newest wins: a clip still waiting when another is
  asked for (one mode's end clip when the next mode starts inside that half second, a start
  clip whose mode ends first) is dropped with `clip "X" (...) dropped before it played: ...`
  and never plays over the newer one (item 141's host harness; in the rig, run 3: an end
  clip still waiting when the next mode started by file was dropped, and the new mode's
  clip was on the glass). Asking for the clip that is still playing does not start it again
  (item 141 run 3: the same clip at both ends of a mode stopped 3 s into its 4 s clip ran on
  to its end).

### How often a mode can start (mode files, item 139)

`mode_file.c` (the Modes tab's modes) can limit how often a mode starts. The tab writes
these lines from "How often it can start"; a mode written in C keeps its own counts.

| Line | Means |
|---|---|
| `starts once_per_game` | once a game |
| `starts once_per_ball` | once a ball |
| `starts 3` | up to 3 times a game (1 to 99) |
| `starts unlimited`, or no line | any number of times, as before item 139 |
| `cooldown 20` | not again until 20 s after it ends (0, or no line: no wait) |

- **Counted for each player, when the mode starts** (measured with two players: player 2's
  once-a-game mode starts after player 1's has run, player 1's cooldown does not hold
  player 2, and player 1's counts survive player 2's ball). A refused start says why:
  `ONCE GAME not started (trigger shot): already ran this game`, `... already ran this
  ball`, `... already ran 2 times this game`, `... cooling down, 19 s left`. A trigger shot
  hit while the mode is refused still counts toward its trigger, as it does while another
  mode runs.
- **A ball's counts clear at every end of ball** (`end of ball: this ball's start counts
  cleared`). A drain the ball saver gives back is not an end of ball: no end of ball
  reaches the modes, and a once-a-ball mode stays refused (measured on Godzilla Pro 1.15).
  A ball drained with no playfield switch hit since its launch was given back every time
  (three drains, each 45 s into the ball), so hit a switch before a drain that must end
  the ball.
- **The cooldown is wall-clock time from the mode's END** and runs on through an end of
  ball (measured: a 20 s cooldown said `cooling down, 7 s left` on the next ball).
- **A new game clears the game's counts and every cooldown** (`new game (<witness>):
  how-often counts cleared`).
- **What marks a new game** (measured on Godzilla Pro 1.15, item 139). `mode_file.c` logs
  every change of `pm_in_game()`, `pm_player()` and whether player 1's score is 0 as a
  `game:` line. At game over `pm_in_game()` falls (the mode mask goes `0x0005` -> `0x0098`
  -> `0x0010`) while the player byte stays 1 and every score stays on the display; nothing
  is reset. A new game clears the mask, raises `pm_in_game()` and zeroes player 1's score
  in the same tick:
  ```
  730879 [mode] game: in_game 1 -> 0, player 1 -> 1, player 1 score not 0 -> not 0
  810344 [mode] game: in_game 0 -> 1, player 1 -> 1, player 1 score not 0 -> 0
  810344 [mode] new game (player 1's score went back to 0): how-often counts cleared
  ```
  Holding Start for 3 s in the middle of a game (player 1's second ball of a two-player
  game) restarts it as a new one-player game, and there `pm_in_game()` never falls: the
  player count goes 2 -> 1 and player 1's score goes to 0 in one tick, with the ball left
  in play:
  ```
  233832 [mode] game: in_game 1 -> 1, player 1 -> 1, player 1 score not 0 -> 0
  233832 [mode] new game (player 1's score went back to 0): how-often counts cleared
  ```
  An end of ball sets mask bits `0x0004` and `0x0001`, which are not busy bits, so
  `pm_in_game()` never drops there either. So the witness is **player 1's score falling to
  0**, or **`pm_in_game()` rising while it is 0** (a fresh card's first game, or a game
  after one player 1 never scored in), recognised once, then not again until player 1
  scores or `pm_in_game()` falls. `pm_in_game()` rising alone would miss the held-Start
  restart. The last game's scores survive a reboot of the card (measured once), so the
  first game after that boot is also seen by the score falling to 0.
- **`pm_in_game()` also falls in the middle of a game** (James Bond LE 1.06, PAD-503). At the end of
  each of its multiballs and wizard modes (Dr. No, Disco Volante, Aston Martin, Little Nellie, Powerpack,
  Helicopter, James Bond and Wizard mode multiballs, Ahoy Mr. Bond, Goldfinger's wizard) the game calls
  `0x3f79bc`, which sets mode-mask bits `0x202` and shuts play down as its tilt does; only its end of
  ball (`0x1e2624`) clears them. So `pm_in_game()` is 0 from that moment until the ball drains, and rises
  again for the next ball of the same game. The game's own rules test `mask & 0x310` and ignore play
  meanwhile. A mode that took `pm_in_game()` rising for a new game wiped what it kept per game there:
  blocks modes did (their lit mode, their "each game" values and their timers) until PAD-503 gave them
  this witness. Measured in the emulator (stock card, the game's own `0x3f79bc(0, 1)` as its Wizard mode
  multiball's end calls it, player 1 scored): `in_game 1 -> 0` with mask `0x0202`, the drain's
  `ball_end`, then `in_game 0 -> 1` with mask `0x0005` at the next ball.
- **Trigger files bypass it.** `/dump/mode.start`, `/dump/modeK.start` are a test path: they
  start the mode whatever `starts` and `cooldown` say, and that run is neither counted nor
  starts a cooldown (`ONCE GAME: a trigger file starts it whatever starts/cooldown say, and
  this run is not counted`).
- **An older `mode.so`** logs `unknown key, skipped: starts once_per_game` and starts as
  often as it always did, so a new file is safe on an old object.
- **Not measured:** a multiball drain, a tilt, a game ended from the service menu, and a
  cooldown cleared by a new game while it still had time left (the clear is desk-tested
  only).

## Several of your modes at once: layers (PAD-1401)

`pm_begin` keeps your modes to one at a time; that one is the **base**. A mode that begins with
`pm_begin_layer(priority, flags)` runs **over** it as a **layer**, beside up to seven more, ranked by its
priority (0-255; at the same priority the one that began later is on top; every layer is over the base).
The shape a whole new game needs: a game-long base (a mode that is the whole game, `own_game`), modes
stacking on it, and a multiball or wizard over those.

```c
static void start(void)
{
    if (!pm_begin_layer(50, PM_LAYER_PAUSE_BELOW)) return;   /* a wizard: the ones under it wait */
    pm_running_name("PHOENIX");
}
static void on_shot(uint64_t shot)
{
    if (!pm_running()) return;
    if (pm_paused() || pm_shot_taken()) return;   /* a layer over this one has the shot, or stands it still */
    pm_shot_claim();                              /* and none of ours under this one sees it */
    pm_score_add(pm_player(), 3);
}
```

What the layers share, by rank:

- **Shots.** A shot reaches your running modes top-down first, then every other mode (their start counts).
  A mode that calls `pm_shot_claim()` in `.shot` keeps it: the running modes under it see `pm_shot_taken()`.
- **Pausing.** While a layer begun with `PM_LAYER_PAUSE_BELOW` runs, every mode of yours under it reads
  `pm_paused()`: it holds its clock and scores nothing, and carries on where it was when the layer ends.
- **Lights.** An insert a higher layer holds stays its while a lower one lights it: the lower one's light
  waits under it and is handed back when the higher one lets go (PAD-601's hand-down, in layer order).
- **The screen.** `pm_layer_top()` is 1 for the top one of yours: its own screen, HUD, info line and the
  game's bar show; the ones under it wait hidden and come back when they are on top again. Display priority
  goes back to the one under when a layer ends.
- **What stays the base's.** The game's modes held off (`pm_block_game_modes`: a layer asking never takes
  that hold or its list), the whole game (`pm_own_game`) and the backdrop.
- **Ending.** `pm_end` ends a layer as it ends the base. Ending the base does not end the layers: a mode that
  lives inside another checks `pm_mode_running_named(parent)` and ends itself (Blocks and mode files do).
  The held mechanisms (magnet, coils, scoop, building, shield, shaker, spare outputs) are let go when no mode
  of yours runs any more.

With no layer running nothing here changes anything: every order, owner and check is what it was.

**Mode files**: `layer <priority> [pause] [shots]` and `inside <name>` (MODE_PARAMETERS.md). `mode_file.c`
runs one file as the base and up to seven layered ones at once, each on a runner of its own: a `pm_mode` of
the object's, unregistered, that the calls are made as (`pm_as`). **Blocks**: Mode > With my other modes
(one at a time, or over them as a layer at a priority, inside one of your modes, the ones under it waiting,
the shots its alone). The runtime's lines: `layers: <name> begins as a layer at priority <n> over <the one
under it>` / `ends`; a mode under a layer says `a layer of mine is over it` / `on top again`.

**Proven** in the emulator on Uncanny X-Men LE and Pro 0.98 (hidden, muted, 4x; C:/tmp/PAD-1401
layerjob.sh): FUTURE the whole game (a mode file, the base), STORM a file layer inside it keeping the shots,
PHOENIX a file layer that pauses the ones under it, WOLVERINE a Blocks layer, in one object. Over 3 and 5
balls: 0 of the base's 42 and 70 awards came while STORM held the shots, nothing under PHOENIX was paid
while it ran (STORM's clock stood still for PHOENIX's 6 s), and each mode's screen and HUD waited under a
layer and came back. Desk: tests/test_pad1401_layers.py.

## The game's own modes (stacking)

A mode of yours runs beside whatever the game is doing, including its own battles and
multiballs: nothing stops both from scoring the same shots. A mode that should not stack
asks first:

```c
int kind = pm_stock_mode_running(PM_STOCK_BATTLE | PM_STOCK_MULTIBALL);
if (kind > 0) { pm_log("not started: %s is running", pm_stock_mode_what(kind)); return; }
```

A mode file does the same with `stack no` (the default, `stack yes`, is how every mode ran
before the key existed). A `stack no` mode that is refused logs
`<name> not started (<why>): a battle is running` and keeps its trigger count, so the first
start shot after the game's mode ends starts it. On a port that cannot tell (-1) it logs
that once and starts as `stack yes` would. The `starts`/`cooldown` check (item 139) comes
first; unlike it, a trigger file (`/dump/modeK.start`) does NOT bypass `stack no` (read from
`mode_file.c`; the runs below used trigger shots).

**What "running" means.** The game keeps its modes in one mode manager (`cmode_manager`,
27 modes on Godzilla), and already answers these questions for its own rules with compiled
queries. The runtime calls those, never a guess of its own:

- Each game mode has a kind: `0x1` multiball, `0x2` timed, `0x4` hurry-up, `0x8` battle.
  On Godzilla the battles are ids 12-17; the multiballs are ids 1-11; Megalon and Gigan
  multiball (id 6) is both.
- A mode is RUNNING when its flag for the player up is set (a timed mode: while its
  timer's event is live). It is ACTIVE when it is running, or its second timer event is
  live (a timed mode), or its own event is live (a multiball). The queries the port names
  ask for ACTIVE. Measured on Godzilla Pro 1.15 and Premium 1.16: a battle turned active
  about when its KAIJU BATTLE SELECT screen came up (the screenshot taken as the answer
  changed showed that screen, or the monitor it opens on), not at the scoop, and stayed
  active until its TOTAL screen, about 2 s after its timer ran out (only its second timer
  event live by then); a multiball stayed active until 3 to 3.5 s after the drain that
  ended it.
- `PM_STOCK_BATTLE`: an active mode whose kind has `0x8`. `PM_STOCK_MULTIBALL`: an active
  mode whose kind has `0x1` and not `0x20`. `PM_STOCK_ANY`: any active mode not flagged
  `0x20`.
- The queries are called only once the manager exists and a player is up; with no player
  up the answer is 0.

**The port lines.** Each is a virtual of the manager, called with the manager in r0:

```
site stock_any_running        0x000d1e20 ...   # manager virtual 10
site stock_battle_running     0x000d2040 ...   # manager virtual 15
site stock_multiball_running  0x000d2218 ...   # manager virtual 22
data stock_mode_manager       0x0079d954       # the manager singleton
```

`port_tool.py` places all four on Godzilla LE 1.16 by signature (the manager's code there is
Pro 1.15's instruction for instruction). On another title, find `cmode_manager` with
`rtti_tree.py` and compare its virtuals 10, 15 and 22 with Godzilla's; a title without a
`cmode_manager` (TMNT Pro's `crule_manager`) has no port lines, and the call returns -1.

**Modes that run beside everything (PAD-733).** "Any" counts every active mode of the game's, and some run for most
of a ball under the game's own battles and multiballs: Godzilla's Tesla Strike starts from the powerlines and is over
only when its lit arrows are made or the ball ends. On David's Premium every mode of ours waited from 208 s into a ball
to its drain at 854 s (two KUMONGA picks refused, the progress panel down). A port names such modes by their `rule`
labels:

```
text stock_any_beside        Tesla Strike    # comma-separated rule labels
```

When "any" says a mode runs, the runtime asks the port's rules one by one (their ACTIVE slot, at most every 100 ms):
if only those named run, the answer is 0 (mode.log: `stock modes: Tesla Strike runs - beside ours ...`); otherwise
the label of the one found names it (`not started (a block): Super Train is running`). A battle picked on the game's own
selection screen (or a mode that takes the place of one of the game's) never waits at all: the game let its own start.

**A pick wins over the game's mini modes (PAD-768).** The game opens its selection screen while one of its own timed modes runs - David picked KING CAESAR with Jet Fighter Attack going, and the next tick of KING CAESAR saw "one of the game's modes running" and ended it, the battle lost, Jet Fighter Attack carrying on. David: "Anything from the Kaiju Battle select screen should override the mini modes." So as a picked mode that keeps to itself (blocks `game_modes` give way / block, a mode file's `game_modes give_way|block`) starts, `pm_game_modes_end()` ends every mode of the game's running for the player up that it would give way to, each through its own STOP as lost (as its clock running out would: its lights, words and music go the game's own way, and it can be earned again) - at the pick, on the next tick, so its ending runs under the screen's close. Its TOTAL screen is skipped: Jet Fighter's own stop queued JET FIGHTER ATTACK TOTAL (its clip "fighter_total" on the one video surface), which waited out the close and then covered KING CAESAR's start clip for 4.5 s; the game's END shows it only when the mode's points this time are not 0, so the runtime zeroes them first (the award object's per-player total, `value stock_award_at` / `battle_total_at`, the field a picked battle's START zeroes too - the points are in the player's score already). Never a multiball, a battle, a mode whose kind says it runs beside everything (0x20, which the game's own query skips too), or one named in `stock_any_beside`. The modes are the ones the port names a start of (`block_name_<id>` with its `block_obj_<id>`); their ACTIVE and KIND virtuals are the ones the game's own "any" query calls, read off `site stock_any_running` (`ldr r3,[r3,#A]; blx r3`, then `ldr r3,[r3,#K]; cmp r3,r6`: v[14] and v[17] on Godzilla), or `value mode_slot_active` / `value mode_slot_kind`. mode.log: `game modes: the game's Jet Fighter Attack (mode 21) was running - a battle picked on the selection screen wins over it: its own stop ran (v[11], lost), active now 0`. A pick in one of the game's multiballs (its balls stay in play) runs through that multiball instead of ending.

**What is proven.** In the emulator on Godzilla Pro 1.15 and Premium 1.16 (`godzilla_le`),
with a mode file set to `stack no` beside one with no stack key: both started in plain
play; during a battle the game started itself (Titanosaurus on Pro, Ebirah on Premium:
both ramps twice, the scoop, the pick) and during a Godzilla multiball (started on demand)
the `stack no` mode logged `not started (trigger shot): a battle is running` / `a multiball
is running` while the other one started; and once each ended with the ball still in play,
the next start shot started the `stack no` mode.

**Not decoded yet.** Kind `0x10` (set on the double battles, the later multiballs and some
timed modes) and `0x20` (set by no constructor, so a runtime flag); other titles' managers;
a stock mode that starts while yours is already running (yours keeps running: the check is
made only when yours starts; since PAD-347 its words step aside, below). The game's mode mask (`data mode_mask`) is NOT a witness: it
stayed 0 through a battle and a multiball (it is `0x10` in attract, `0x4` at the end of a
ball, `0x5` in the bonus). Only multiballs started on demand were measured: when a
multiball the player lights turns active, compared with its intro scenes, is not measured
(a battle turned active only at its select screen, so a `stack no` shot during a
multiball's intro may still start).

### Stepping aside (PAD-347)

On a Godzilla Premium (2026-10-03) one of the example modes kept running when the game's own
JET FIGHTER ATTACK started, and both wrote their title and instruction line in the same place:
our HUD copies the game's battle layout, and the game's timed modes use it too. Stern never
shows two modes' words at once. One mode has the middle of the screen, and the others keep to
their badges at the edge (Godzilla's BATTLE, DOUBLE SCORING and TESLA timers down the left).

`pm_aside()` says when the middle is the game's: the kind of the game's mode active for the
player up (asked as `pm_stock_mode_running(PM_STOCK_BATTLE | PM_STOCK_MULTIBALL | PM_STOCK_ANY)`),
or 0. It asks the game at most five times a second, so a mode may call it every tick; it is 0
outside a game, and 0 on a port that cannot tell (logged once). Each change is logged:

```
[pad] aside: a stock mode is running - the middle of the screen is the game's, our modes keep to the edges
[pad] aside: the game's mode is over - our modes have the middle of the screen again
```

What steps aside, and how:

- **A mode file's own screen** (`mode_file.c`): hidden while the game's mode runs, also while
  the mode's total is still showing, and shown again when it ends. `aside keep` leaves it up
  (a screen laid out clear of the game's words).
- **The examples' HUDs** (`intricate_kit.h`, Godzilla's slide-outs scene): the way ANGUIRUS has
  always stacked on a battle. The mode's title and instruction line move into the award line,
  between the game's counters and its title (an award still takes that line for its moment);
  the three counters along the top are hidden; the gauge on the right edge stays; and the timer
  badge moves one slot down (y 376, `PadMode_<slug>_Hud_Timer2`, built beside the first) while
  a battle's BATTLE badge has the top one. A card built before PAD-347 has no second slot, so
  the badge is hidden during a battle rather than drawn over the game's.
- **A mode of your own in C**: ask `pm_aside()` in your tick and keep your words out of the
  game's places while it is not 0.

**The game's own words, any screen (PAD-662).** `pm_aside()` knows only the game's modes its port
can ask about. Other screens of the game's letter their words in the same places: in PAD-658's
emulator run kiryu_r2 (k15), SUPER X2's instruction line sat on Godzilla's own SHOOT TARGETS TO
DISABLE BARRIER, Mechagodzilla's DEFENSE NEO BARRIER, which no list names. Every such screen comes
up as a BACKGROUND of the layered display other than the main play (the city), with its own scene
and words (the emulator probe saw the game write that line into the barrier background's own text
node). So the runtime watches what is drawn: `pm_game_words()` is 1 while a background of the
game's other than the city has its scene shown, kept up for 300 ms, and goes back to 0 after
several ticks and 400 ms with none. A mode's clip drawn in that screen's place (a mode that keeps
the game's modes from starting gets the barrier's place, PAD-658) means its words are not drawn,
so it is 0 then. Each change is logged:

```
[pad] game words: a screen of the game's is on the glass (background 0x007b8db8, vtable 0x00645de8) - its words are where a mode's are, so a mode's step aside
[pad] game words: gone - the main play is back (or a mode's clip is in its place)
```

While it is 1 the examples' HUDs step aside as for a mode of the game's (the lines in the award
line, the counters hidden; the badge stays in its own slot), a qualification note goes in the award
line (those screens keep it clear), and a mode file's own screen and a blocks mode's own screen and
info line are hidden (`aside keep` still keeps a mode file's up). Unlike `pm_aside()` it never ends a
`give_way` mode or holds a start. 0 on a port without the backdrop lines (it watches the same
`backdrop_draw` / `scene_show` hooks).

The examples' single-ball modes also wait out a MULTIBALL now (David: "when I was in multi-ball
and I did the outlane oxygen destroyer mode, it should not have triggered because I had multiple
balls on the playfield"): KING GHIDORAH, OXYGEN DESTROYER and MASER BARRAGE do not start while
the game's multiball is active or two balls or more are in play, and stay ready, so the
qualifying shot after it starts them (`kit_wait_multiball`). FINAL WARS and MELTDOWN already
waited. Beside the game's battles and timed modes they still stack, their words aside.

**Isolation: blocking the game's modes (PAD-347).** After a machine run with the modes stacked,
David (2026-10-04): "there is still a bit too much overlap with other modes. i'd prefer to try them
isolated", and "make isolated modes like our own custom ones that prevent the stock modes from
starting". The examples now keep to themselves:

- They start only while none of the game's modes runs and fewer than two balls are in play, and stay
  ready (`kit_wait_game`).
- While one runs it BLOCKS the game's modes it may refuse (`pm_block_game_modes`, from `kit_isolate`
  right after `kit_begin`). A rule starts one of the game's modes by calling the mode's START, its
  `v[8]` at the object's vptr + 0x20 (the vptr is the vtable + 8), on the object the manager's get hands
  it. Each mode has its own start, so the port names one veto site per mode a mode of ours may refuse
  (`site block_start_<id>`), and the runtime refuses that start at its entry while the asking mode runs:
  the mode never begins, and the rule that asked carries on. Every mode but the multiballs is named
  (PAD-363, below); a mode that lists none holds off EVERY mode the port names (PAD-398: on Premium
  1.16 all 15, ids 12-26; the port's `text block_default` is no longer read). The multiballs (balls in
  a lock; the Godzilla and Mechagodzilla magnets) are never refused at their start: one of those starting
  still ends ours (`kit_game_began`). But since PAD-398 none can be LIT while ours runs: every rule of the
  game's that reads shots (`site block_rule_<n>`, `text block_rule_name_<n>`, 24 on each Godzilla - the
  Destruction Jackpot, the building locks, the bridge, the cities, the Powerup, the tanks...) is shown each
  shot without any bit while a mode of ours blocks, so nothing of the game's lights, locks, counts or awards
  and its multiballs cannot be qualified; a mode KEEPS a rule counting with `keep_rules` (a mode file, an
  assets file) or `KEEP_RULES` (a blocks mode), `pm_block_rules_keep` / `pm_block_rules_keep_names`. David,
  2026-10-05: "when our custom modes start, we should ONLY be in those modes unless explicitly noted." The
  rule lines are read from each program (`game_mode_blocks.read_rules`, `sdk/rule_lines.py`); a drafted port
  gets its own. Emulator (Premium/LE 1.16, a form mode with the default): the same 42 shots before, during
  and after it - before, the game lit POWERLINE ATTACK; during, TANKS 1/10 and BRIDGE 75% 15/30 stood still
  and nothing of the game's came up; after, Jet Fighter Attack started at once. With `keep_rules` naming
  the bridge, the bridge went on (15/30 to 15/40) while the rest stood still.
  Battles are kept out at the source: the battle
  rule's shot handler (`site block_battle_shots`, RuleBattle::v[25], shot mask in r2:r3) is where a lit
  ramp counts toward a battle and a lit scoop opens the BATTLE SELECTION screen (it creates the process
  that waits for effect 132), and while a mode blocks it is shown the shot without those bits (`value
  block_battle_lo` / `block_battle_hi`: the Left and Right ramp, the scoop) - the path of an unlit ramp
  and of a scoop with no battle lit, so the scoop kicks the ball out as usual. Emulator (Premium 1.16):
  with MASER BARRAGE blocking, both ramps twice and a held scoop lit nothing and opened nothing; after it
  stopped, the same shots lit a battle and the KAIJU BATTLE SELECT screen opened. (David: "what about
  when a ball goes in the scoop to select a mode? we should prevent that from happening while in our
  own multiball modes".) (A first reading took each vtable's word at +0x20,
  which is `v[6]`, a base routine every mode shares, and hooked nothing a rule calls: caught in the
  emulator, where a forced Jet Fighter Attack still started.)

**Every title (PAD-363).** David (2026-10-04): "is there a way to extend this kind of thinking to other
games? ... it would be good to have this generic logic (or at least the levers built in for the user)".
`game_mode_blocks.py` (`sdk/block_tool.py <game program> <port>`) writes the section from a build's own
program: on a C++ rule title each mode's start is the word at its vtable + 8 + 4 * the title's start
slot (Godzilla 8, Deadpool 13, Venom 47; the app's stock scanner finds the slot), with its object
(`data block_obj_<id>`) and name (`text block_name_<id>`). The ids run to 127 (`pm_block_list(ids, n)`,
a mode file's `block_modes`). A start whose first two words could not run in the veto's trampoline (a
branch, a literal load, a read of the pc, a return as its first word) is left out. A port derived for
another build never copies these lines from its reference: a draft gets a section read from its own
program. A start that carries no object (a plain-C title's) is the mode's own: the runtime tells it by
which hook fired. A mode file says `game_modes block|give_way|stack` and `block_modes <ids>`; the Modes
tab offers both under "The game's own modes", with a tick per mode by name; a code mode's assets file
takes `block_modes` too. The library check (each named mode forced through the game's own start while a
blocking mode runs, then one forced again with it stopped, to see the start found is the start) is in
the ticket's notes. On a plain-C title a mode's start is the function that counts its STARTED audit; one
reached through a table whose caller goes on when it returns non-zero (The Beatles' song select, the story
chapters of Stranger Things and James Bond) is refused with 0 instead (`value block_ret_<id> 0`). A rule
of the game's that is not one of its modes has no start to refuse, but may put its words on the screen
from its shot handler: Godzilla's Saucer Attack counts the pop bumper toward lighting it ("SAUCER VALUE / n
MORE TO LIGHT SAUCER ATTACK", over KING GHIDORAH's words on David's Premium). A port names up to eight such
handlers (`site block_rule_<n>`, `value block_rule_lo_<n>` / `block_rule_hi_<n>`, `text
block_rule_name_<n>`), each shown the shot without those bits while a mode blocks, as the battle rule's is.

**A rule that asks first (PAD-1026).** A plain-C title has no rule base to hook, but a rule of its own may ask
ONE check before it counts, plays its clip or lights its inserts. James Bond's gadget countdowns do: the DB5
countdown (the right scoop, LE 1.06 `0x6533c`), the Powerpack countdown (the left eject, `0x156568`) and the
Attache Case countdown (`0xc6608`, a Right ramp shot) each ask the game's "nothing of mine in the way" (`0x651ec`,
`0x156424`, `0xc6410`: its multiballs `0x9f460`, its mini-wizards `0x110b20`, ...) and stop there when it says
0 - which is how the game's own four mini-wizards keep them from counting and from playing their clips over the
mini-wizard's (the Bond LE owner: "those 2 areas have videos that interrupt the new mini wizard mode videos").
`value block_rule_gate_<n> 1` makes `site block_rule_<n>` such a check: the runtime hooks it as a veto
(`hook_veto_n`; a `push {.., lr}; bl` entry through `hook_veto_bl`) refused with 0 while a mode of ours blocks,
unless the mode keeps that rule counting - the same `keep_rules` / Keep counting ticks as every rule's.
`game_mode_blocks.read_gate_rules` reads the three from a Bond program (LE and Pro 1.06; the 60th Anniversary's
rules ask no such check) and `gate_rule_lines` writes the port lines; a drafted Bond port gets its own
(`portgen.own_gate_rules`).

**The whole game (PAD-1400).** A maker who wants a game of his own on Stern's board (20SidedDies' Uncanny X-Men
2.0, the PAD-1398 analysis) needs more than isolation: Stern's per-shot scoring, callouts, shows, multiballs and ball
saves go on under a blocking mode. `pm_own_game(1)` (a mode file's `game_modes own_game`, a blocks mode's "are off: this
is the whole game", `GAME_MODES 3`) switches them off for as long as the mode has it. The runtime holds the
game's modes and rules off as `pm_block_game_modes` does, and refuses the game's OWN calls at the entry of sites
every Spike 2 port names: `shot_dispatch` (the rules hear no shot; the veto hands it to our modes' `.shot`),
`score_add` / `score_add32` (not refused: the call runs with 0 points, from the bus's ball_start, so the game's own
bookkeeping still happens - Star Wars LE serves back any ball that drains before something has scored),
`callout` / `callout_nth` (on Uncanny X-Men the game's every sound request: its `sound_play` is the same function), `multiball_serve` (its multiballs and rule ball saves), `award_screen` (its award
screens and videos) and `show_start` (its light shows; one of ours, `pm_game_show`, still plays: its process is the
game's code, so `show_start` passes while it runs). A refused call answers 0, as each function's own failures do - but
only from a caller that throws that value away. Every build has callers that store into the show or screen they get
back (TMNT Pro's show_start(178) at 0x147cf0 writes [r5,#168]: a refused 0 crashed the game in the library sweep), so
each scanned port lists them (`value own_ret_scanned 1`, `value own_pass_<k> <bl address>`: scan_ret_use.py follows
r0 after every call - used as a base, stored, passed on or returned = listed) and those calls are never refused; a
port whose callers were not scanned (the older versions) only counts the two. Three more sites hold the RULES back on builds whose rules do not hear one
`shot_dispatch`: `rule_dispatch` (Foo Fighters LE, Venom LE / Pro: Foo Fighters Pro's dispatcher, named apart because
their modes take shots from `switch` lines; refused, nothing handed on); `switch_spawn` (19 builds: Rush, Batman,
Star Wars, Stranger Things, Guardians, Iron Maiden, Jurassic Park, Metallica, Elvira, Aerosmith, Bond 60th), the
framework switch drain's call that starts a switch's handler as a process, wrapped where it is made: a RULE handler -
its descriptor flags have none of the low 10 bits, the ones that run in normal play only - is not started (0, which
the drain tests), device, cabinet and service handlers start as always, read from the switch records at arm time
(Rush: 21 rule handlers of 105 switches, Batman 31 refused a ball, the game's own score calls down from 109 to 22 and
140 to 12); and `drain_rule_call` (all 53 newest builds), the trough's drain asking the game's own callback (event 10,
`mov rN, #10; blx reg`) whether to serve the drained ball back - skipped with r0 = 0, the framework's own no-callback
answer, so the drain ends the ball (Star Wars LE's video-mode branch served every drained ball back for ever; Guardians
LE and Aerosmith LE looped too). The framework's own ball saver and playfield validation are not that call and stay the
game's: on Star Wars LE the ball-start save covers about three drains, where a stock game whose modes run ends it at
once (its saver's countdown pauses while none of its own modes runs). A call is ours when its
return address is in this object, or while one of our own calls into the game runs (`OG_SELF`): `pm_score_add`,
`pm_callout`, `pm_multiball_start`, `pm_award_screen` go through as before. The vetoes are installed on first use, on
top of any logger already hooked there (`hook_veto` moves a logger's jump pair as it is). What the game keeps: ball
handling, trough, ball search, tilt (3 s from the `tilt_warning` event, and a tilted ball to its end), the node bus,
display and audio, each ball's start up to its first switch, the end of each ball with its bonus (the game's own: on Uncanny X-Men LE 0.98 its per-switch handlers count every playfield switch toward it themselves, after their shot dispatch - 0x11da30, 5,710 a hit - so a ball of 28 switches ends with 160,810 of the game's on top of the mode's; disassembled, docs/plans/pad1400_own_game.md) and the end of the game with its high-score
entry, from the scores the mode gave. A mode file's whole-game mode starts with each game (no trigger, no clock), runs
through every drain, keeps each player's hits and total across their turns and ends with the game. Each ball's end logs
what was held back and where the first call came from. Emulator (Uncanny X-Men LE 0.98, a two-player game, every shot
1000): each ball the game's 27-32 shots, 28-34 point awards and 18-26 calls were refused and the score at each ball's
end was exactly the mode's awards (ball 1: 27000 = 27000); the control (the same mode as an ordinary one) saw the game
score 5,880,640 on one ball. `display_effect_start` (the score display's own effects, about 200 a ball) and `sound_play`
(sound effects and music beds) are hooked only to count the game's calls.

**Coverage.** `pm_aside()` is as good as the port's stock route (above and below). On the 37
shipped builds: the manager's own queries on the three Godzillas, the mode table on 21, and the
balls in play plus the game's own mode flags, live records, running bytes or rule objects on 11
(each route tells only the modes it names). The Beatles 1.29 and TMNT Pro 1.58 see only a
multiball, by the balls in play: their timed modes do not move a mode's words aside.

### The game's own modes on every cmode title (item 164)

Only Godzilla's port names the manager's own queries. Every other title whose rules are
`cmode` classes (the crule titles included: their `cmode` is abstract) takes a GENERIC route:
the runtime walks the game's mode TABLE itself.

```
data stock_mode_table       0x0086a020   # the array the get-mode-by-id accessor reads (Jaws LE 1.02)
value stock_mode_count      36
value stock_slot_active     18           # the cmode class's ACTIVE virtual
value stock_slot_start      12           # its START (read by pm_stock_start and the rig probe)
data typeinfo_cmode         0x006e2098
data typeinfo_cmode_mball   0x006fa754
data typeinfo_vmi           0x006dfe78   # any multiple-inheritance typeinfo: its vptr
```

- **The table.** Godzilla's get-mode-by-id is `cmp r1, #N ; movw/movt T ; ldr r0, [T, r1, lsl
  #2]`; its queries load `T - 4` from a literal and step by 4 up to `T + 4 * count`. The table
  both kinds of code read is the one. Star Wars LE 1.30 has no such accessor: there the table
  its queries walk most is taken, when every entry is an object pointer.
- **The class.** An entry counts when its vtable's typeinfo reaches `cmode` through its bases:
  a single-inheritance typeinfo's base is word 2; a multiple-inheritance one (John Wick's
  `cmode_the_staircase` is a `cmode_mball` and a `cwick_mode`; Led Zeppelin's song modes) is
  followed through its base at offset 0. Reaching `cmode_mball` makes it a multiball
  (`PM_STOCK_MULTIBALL`); any other `cmode` is `PM_STOCK_BATTLE`, logged as `one of the
  game's modes (<class>)`.
- **ACTIVE** has one shape on every build: `ldr r2, [r0]`, one vtable load (the RUNNING slot,
  the "is it overridden?" test), then `ldrb r0, [..] ; cmp r0, #0 ; popne`. Godzilla 14,
  Jaws 18, Avengers 17, Mando 44, Iron Maiden 15. **START** tests another slot, then
  RUNNING, through the vtable (Godzilla's 8: slot 7, then 12); Deadpool has no such slot, and
  its START (13) is the other short slot that tests RUNNING.
- **Base play.** Some titles run modes for the whole ball: Venom's `cmini_mode_01..03` are
  active from the plunge on, D&D's `ctraveling` and Foo Fighters' `csuper_skill_shot` at the
  ball's start. The runtime notes every entry running from a ball's start until 2 s after its
  first score and does not count it until it is seen stopped. A ball is the player up plus the
  `ball_start` events (or the ball ends) seen so far.
- **Base play the port names** (PAD-420): `text stack_base_names cmode_location_` - comma-separated
  class-name prefixes the runtime never counts as one of the game's modes (never a multiball;
  those are always waited for). John Wick's locations (`cmode_location_john_wicks_house`, ...)
  start a few shots into a ball, past the window above, and one runs for nearly all of every ball:
  a `stack no` mode that waited for them would hardly ever start.

`stackport.py` (the item's scratch tool) derives all of these from the ELF.

**What is proven.** In the emulator, one scripted game per build: nothing running (the
`stack no` mode started), then the rig started one of the game's modes through its START
slot (the runtime named it; the mode was refused), then a multiball (named, `a multiball
(cmode_trex_multiball)` on JP LE). Proven on: Jaws LE 1.02, Jurassic Park LE 1.16, Deadpool
LE 1.14 and Pro 1.16, Avengers LE 1.09, TMNT Pro 1.59, Led Zeppelin LE 1.22, Munsters LE 1.28,
Venom LE 1.07, D&D LE 1.00, King Kong LE 0.97, Mandalorian LE 1.44, Iron Maiden LE 1.16, Sword
of Rage LE 1.18, Rush LE 1.18, Star Wars LE 1.30 and Foo Fighters LE 1.04 (a mode, and on most a multiball too); John
Wick LE 1.01 and Led Zeppelin Pro 1.22 on a multiball only (the mode the rig started there did not
stay on: Led Zeppelin runs one song mode at a time). The app offers `stack no` only on those
(`mode_project.STACK_PROVEN`).

### Multiballs on the titles with no cmode rules (item 164)

The plain-C titles (The Beatles, Bond, Metallica, Star Wars ELG, Stranger Things, X-Men,
Aerosmith, Batman, Guardians) and Elvira 3 (its own `Rule` classes) have no mode table the
runtime can walk. Every Spike 2 build does share the framework's ball code, and its count of
the balls in play is one function, found on all 34 latest builds by its code (The Beatles
1.29 `0x1fd194`, 17 to 20 of its first 20 instructions alike, the runner-up at 8 at most):

```
site balls_in_play         0x001fd194 0xe92d4010 0xe3084ab0
```

While a multiball is being served it answers the balls the multiball asked for (the
framework's ball manager, byte `+0xa`); otherwise the balls installed less those in the
trough and the other ball devices. Two or more, kept for 3 s, is `PM_STOCK_MULTIBALL`
(PAD-687: a ball down an outlane is saved early on James Bond - the new ball is served while
the drained one is still on its way to the trough, and the count reads 2 for about a second;
taken for a multiball, it ended the mode, and in a mode's challenge game the ball). It says nothing of
the title's other modes, so on these titles `stack no` waits for the game's multiballs only,
and the Modes tab says so. A ball that is out of the trough and every ball device counts as in
play, so a ball stuck on the playfield (or, in the rig, one of a six-ball multiball the script
never drained home) makes the next ball read as a multiball until it comes home. The ball manager's byte alone is not a witness: it is set only
while the multiball's own serving process runs (it read 0 through a whole multiball on both
Bond builds).

**What is proven.** In the emulator, one scripted game per build: nothing running (the
`stack no` mode started), then a multiball (on The Beatles 1.29 its own, `0x39270`, the TAXMAN
multiball: all six balls went into play; on the others the framework's own "start a
multiball" asked for two), `a multiball` answered within 5 s and the mode refused, and
`nothing` again once the multiball was over. Proven on: The Beatles 1.29, Bond 60th LE 1.11,
Bond LE 1.06, Metallica 1.03, Star Wars ELG 1.10, Stranger Things LE 1.12, X-Men LE 0.98,
Batman 66 1.13, Guardians LE 1.14, Aerosmith LE 1.15 and Elvira 3 1.13 (`mode_project.STACK_BALLS_PROVEN`; the tab says the mode
waits for multiballs only). The rig could not serve a SWELF-generation build's balls then (its derived
device table had no coils; item 167 added them), so on those the answer was asked 0.3 s after the
start, before the ball the game could not serve ended the multiball (Batman, Guardians and
Aerosmith).

TMNT LE 1.59 was proven the same way once its game started (`ctraining_level_two` held a stack
no mode back). In attract the LE keeps serving balls until its trough is empty and only then
takes a Start, so the scripted check presses Start for about two and a half minutes.

JP The Pin 1.05 takes the balls-in-play route (`site balls_in_play`, the framework's count),
proven the same way on 2026-09-25.

**The other modes, from their FLAGS (item 164).** The plain-C framework keeps a bitset of game
flags, saved per player (JP The Pin 1.05: set 0x152d60, clear 0x152d18, get 0x152df8; the bitmap
pointer at [0x594a40 + 4], its size in bits at [0x4beff8]), and a mode's START sets a flag of its
own that its stop clears (Stegosaurus 0x90860 sets 40; 0x90718 and 0x9090c clear it). The flag
functions have one shape on every plain-C build, so they are found by their code; each mode's
flag is read off its start function in the build's stock table, and kept only when a clear of its
own exists (a flag set by many starts, or never cleared, would hold a mode back for ever). The
port names them:

```
data game_flags             0x00594a40      # the holder; the bitmap pointer is at + game_flags_at
value game_flags_at         4
data game_flag_count        0x004beff8      # its size in bits
value mode_flag_1           39              # .. mode_flag_32: any of them set is one of the game's modes
```

and the runtime answers "one of the game's modes (flag N)" beside the multiball count. Proven in
the emulator (2026-09-25, a stack no mode held back while the mode its start was called for ran):
JP The Pin (Stegosaurus, 40), Star Wars ELG (Inner loop, 86), Stranger Things (Bust out, 78),
Bond LE (Bust out, 102 - which cleared when it ended, and the next start went ahead) and Batman 66 (Shame,
71, whose start takes one argument; it cleared too);
`mode_project.STACK_FLAGS_PROVEN`, and the tab drops its "multiballs only" note there.

**The framework's live records (item 165), where a mode sets no flag.** Every TIMED mode's start on
the plain-C builds begins with the same question to the framework: "is one of my records alive?" -
Beatles 1.29 `0x1ac0e0(lo, hi)`, Aerosmith 1.15 `0x2e98fc`, Guardians 1.14 `0x186f08`, Metallica 1.03
`0x2b9290`, one shape on every build (found by its code): a walk of the list of live records (its
head at a global, a u16 id at +0 of each record, the next at +0x84) that answers 1 when an id in
[lo, hi] is found - and the start refuses to run while one is (Drive My Car asks about 192..193,
Should Have Known Better 194..195, Ticket to Ride 196..197; Super Scoring on Aerosmith 239..241).
Asked by the runtime, the same question says the mode is running. The port names the function and
each mode's ids, read off its start (or the function that reads its timer adjustment) in the
build's stock table:

```
site live_records          0x001ac0e0 0xe3052d00 0xe340205b
value mode_records_1       0x00c100c0      # Drive My Car: ids 192..193 (lo | hi << 16)
text mode_records_name_1   Drive My Car
```

and the runtime answers "one of the game's modes (Drive My Car)"; `mode_project.STACK_RECORDS_PROVEN`
lists the builds where a `stack no` mode was seen held back by it in the emulator: Aerosmith and
Guardians (2026-09-26: nothing running, the mode started; Double Scoring's start called, the runtime
named it and the mode was refused; a minute later its records were gone and the mode started again).
A mode whose start does not ask first may still CREATE its record: Aerosmith's and Guardians' Headphone
Hurryup (0x61b78 creates 235, 0x662e8 creates 230; their stops ask 235..236 and 230..231 and kill them),
so the same lines name them. Metallica's song modes are on the route too, but name no song: the stock
table's audit labels do not follow its record ids, so each line says "a song mode"; its first starts take
no argument and create the record themselves (0xc5248 -> 182, 0xc7834 -> 187), while the functions the
table calls starts only run once that record is alive. All three proven in the emulator (2026-09-26):
the game's mode started by its own start, named and refused; its record killed by the framework's own
kill, and the mode started again.

The Beatles asks the same question (its five songs, ids 190..199) but its songs run TOGETHER: one is
alive from the ball's start (It Won't Be Long in one game, Ticket to Ride in another), each start adds
its own, and all of them clear at the ball's end - so a `stack no` mode there would almost never start,
and the lines are not kept. Its note says so (`mode_project.STACK_NOTE_WHY`).

**Singletons with a running byte (item 165).** Uncanny X-Men LE 0.98's modes are C++ singletons
(`Mode_Shared` and eleven classes on it, one static object each, 0x644f68..0x647248). A start - the
shared `Mode_Shared::v[2]` or the mode's own for Escape Nimrod and Future Hurry Up - sets the object's
byte +0x74 (Mode_Shared's +0x6c; it sits at +8), and the mode's stop (its own `v[3]`, through
`Mode_Shared::v[1]`) and its completion check (`Mode_Shared::v[5]`) clear it. Each object was found from
the calls of its own class's virtuals with r0 loaded (the dispatcher 0x9c9ec starts seven of them).
The port names each byte and the mode:

```
data mode_running_1         0x00646764      # A Fiery Assault at 0x006466f0 + 0x74
text mode_running_name_1   A Fiery Assault
```

and the runtime answers "one of the game's modes (A Fiery Assault)"; `mode_project.STACK_BYTES_PROVEN`
(2026-09-26: started with nothing running; A Fiery Assault's start called, named and refused; its own
stop called, started again). A per-player start COUNT sits at +0xc and never resets within a ball: it is
not the running byte.

**Bond 60th's Villain Modes** are not in the stock table (only its multiballs are audited), but they
run on the same live records. The game keeps eight timers in an array at 0x5f53e0 (0x60 bytes each, handed
out by 0xd1c98), and a timer runs while its record, `[timer+0x18]` or `[timer+0x1a]`, is alive (the
timer's own test 0x634bc asks 0x11db5c of each). A Villain Mode's start (0x9bb10, on the `VillainMode`
object 0x5f20e0) starts timer 2, whose records are 137 and 138:

```
site live_records          0x0011dba4 0xe3082708 0xe340205f
value mode_records_1       0x008a0089      # Villain Mode: ids 137..138 (timer 2)
text mode_records_name_1   Villain Mode
```

Proven 2026-09-26: started with nothing running; the start called, "one of the game's modes (Villain
Mode)" and refused; the framework's kill 0x11d92c(137, 138) called, nothing, started again.

**Elvira's modes are rule objects that answer for themselves.** Each House (fifteen of them, A Bucket of
Blood to They Came from Space, in a map under the House manager at `[0x87e610] + 0x4c`) and each
TransientRule (Dance Fever, Make Out Mayhem, Run for Your Life, Scream Test and the multiballs, in the
vector at `[0x87f2b4]`) overrides the running test at vtable slot 15, and the game asks exactly that: the
manager's check 0xdbe60 asks each House, and the rules walk 0xf489c every mode start calls asks each
TransientRule. The objects are static, so the port names them, and the runtime calls each one's own test:

```
value mode_rule_slot       15
data mode_rule_14         0x00888e3c      # TWOW_Rule, House 23
text mode_rule_name_14    The Werewolf of Washington
```

The objects were read off a running game (the rule vector and the House map, each object's class from its
RTTI) and the names are the game's own house titles. The multiballs are left to `balls_in_play`, the skill
shots out. `mode_project.STACK_OBJECTS_PROVEN` (2026-09-26: started with nothing running; a House started
through 0xdd12c on the manager, "one of the game's modes (The Werewolf of Washington)" and refused; the
ball's end closed the House, nothing, started again).

## A multiball of your own (item 167)

Every Spike 2 build shares the framework's ball code, and the game's own multiballs all go
through ONE call of it: "serve balls until N are in play, with a ball save" (The Beatles 1.29
`0x1fd310`, Godzilla Pro 1.15 `0x398660`; found on every build by its code). A mode of yours
calls the same function, so the trough, the auto-launcher and the ball saver do for it what they
do for the game's own multiballs, and the game's own end of ball comes only when the LAST ball
drains (`.ball_end`, the bonus, the events: as ever).

In C:

```c
if (!pm_multiball_start(3, 15)) { pm_log("no multiball: the game refused"); return; }
...                                        /* jackpots: score the shots you like */
if (pm_balls_in_play() <= 1) { /* it is over */ }
pm_multiball_add(1, 15);                   /* an add-a-ball */
```

In a mode file:

```
multiball      3 15          # balls in play when it starts, and its ball save in seconds
add_ball       0x08000000 1  # a shot that adds a ball, and how many times
seconds        0             # no clock: it ends when one ball is left
```

The Modes tab's Mode page has it under Multiball: the balls, the ball save and the add-a-ball
shot; `Runs for` 0 is no clock.

**The balls on a shot (PAD-228).** `multiball_on <mask>` holds the balls back at the start: the
first hit of that shot while the mode runs serves them. The mode's clock is then the time the
player has to hit it (a clip or callout at the start says what to press), and time up ends the
mode with no multiball. Once the balls come the clock stops and one ball left ends it. With the
Action button as the shot (a `switch` line of the port, "Buttons" below) and `light_shots`, the
button lights while the mode waits:

```
seconds        10                    # ten seconds to press it
multiball      3 15
multiball_on   0x1000000000000000    # Godzilla's Action button
light_shots    ff0000 blink          # the button blinks red
```

The tab's Multiball section has it as "Balls come": (when it starts), or a shot.

**What the runtime does.** At the start it asks the game for the balls; the mode does not start
when the game refuses (no game in play, a tilt, a port without the call) and keeps its trigger
count. It then watches the framework's count of the balls in play (`site balls_in_play`, the
count the stack section uses on the titles with no cmode rules): two or more is the multiball
running; one (or none) for 2 s, once the ball save and 3 s more have passed, ends the mode
(`END (one ball left)`; `no second ball was served` when two were never seen, as in the rig on a
build whose balls it cannot serve). The game never knows the multiball is yours: its mode
manager runs nothing for it, so its own multiball screens, jackpots and music stay off, while
its ball code shows what it knows (a ball-save insert, BALLS IN PLAY). Your screen, clip, sounds
and lights are the show. A `stack no` mode of yours started later sees `a multiball` while yours
runs, as it would for the game's own.

**The port lines.** Every shipped port carries them (`port_tool.py` places them on another
build by signature, and the app's derived ports get them the same way):

```
site multiball_serve       0x001fd310 0xe92d41f0 0xe304e5de   # the framework's start-a-multiball
site balls_in_play         0x001fd194 0xe92d4010 0xe3084ab0   # its count of the balls in play
value multiball_arg3       0xbb                            # optional: the fourth word (below)
```

The call's words, read off every caller in the 34 latest builds (2026-09-26, `armmbcall`): r0
the balls wanted in play (the framework cuts it to the balls installed), r1 0 (Batman, Metallica,
Bond and Guardians pass a small id of their own), r2 the ball save in ticks (62 a second: the
title's adjustment, 0x138 = 5 s in the framework's own add-a-ball), r3 0xbb on every build's own
multiballs but The Beatles' (0x136, 0xf8, 0x7c), then two zero words on the stack. It answers 0
with the attract or tilt bits up in the mode mask, or with no ball devices, and 1 once its serving
process is up. The runtime passes exactly those; `value multiball_arg3` overrides r3.

**What is measured (emulator-proven 2026-09-26 on all 36 shipped builds, the app's rig, muted:
`C:\tmp\pad_generic\mb\mb_e2e.sh`, one scripted game each, driven over every build by `mb_batch.sh`).** A
mode file with `multiball 3 10`, `add_ball <shot> 1`, two jackpot shots and `seconds 0`, started by its
trigger file with one ball in play: `[pad] multiball: 3 balls asked for (3 in play now) ... the game is
serving` and `MULTIBALL: 3 balls asked for` in the same millisecond, both jackpot shots paid (+1,000,000,
+2,000,000: `2 shots, awarded 3000000`) while the balls were out, the add-a-ball shot asked for a fourth
(`4 ball(s) in play`), and the rig's drains, one every ~7 s after the ball save had run out, took the count
4, 3, 2, 1, each drop within a second of its drain, with `END (one ball left)` 2 s after the count read
one; the last drain then gave the game's own end of ball. The same on every build; health segv 0, fatal 0
on every run. The shots were pressed as switches: on a port with `switch` lines, the port's own; on one
without, the switch the app's Check this game run saw raise that shot (on the SWELF generation the rig's
switch ids are not the port's, so its check-run ids).

What the rig needed first, all of it the rig and none of it the mode: the SWELF generation (Aerosmith,
Avengers, Batman, Guardians, Iron Maiden, Mando, Rush, Stranger Things, Sword of Rage) and Foo Fighters had
no coil in their derived device table, so the rig never saw the trough eject and no ball came (`swelf.coils`
reads them out of the device table now, 24-byte and 48-byte records alike, and `mktables.py` appends them);
Foo Fighters holds its first ball on a song picker until it is launched; Munsters writes a ball off ~30 s
after the last playfield switch, so its run presses one between drains; and **TMNT LE's van**, a physical
ball lock the rig had no model of: its attract auto-plunges balls into the van and lets them out, and with
no van those balls were lost, Start waited for the trough to run dry and a multiball's count collapsed at
the game's first ball search. The rig's ball feeder has a van now (`ballmodel.Van`, the rig README), and
TMNT LE passed with it. The rig still has 6 balls where the LE has 8, so the game searches for two in
attract and takes Start when that search gives up.

`mode_project.MULTIBALL_PROVEN` lists the proven builds, and the tab greys Multiball on any build the app
derived a port for until it is proven the same way. Not measured: a machine; a multiball ending while the
mode's clock still runs (the balls stay in play, the game's ball code goes on); two players; a mode of yours
with `stack no` refused while your own multiball runs; a player shooting TMNT LE's van.

## A ball save of your own

A mode with no multiball can still give the player a ball save when it starts: for that many
seconds a ball that drains is served back and the ball does not end. The game's own one-ball saves
go through the same framework call as its multiballs (above), asking for no more balls than are in
play: Godzilla Pro 1.15's Planet X hurry-up asks for "0 more balls, 10 s ball save" (`0xf49d0`:
r2 620 ticks), and a mode-start save of its own asks the same with the seconds of an adjustment
(`0xd6a90`). So a mode of yours does exactly that, and the trough, the auto-launcher, the ball saver
and its insert do what they do for the game's own.

In C:

```c
if (!pm_ball_save(10)) pm_log("no ball save: the game refused");
```

In a mode file:

```
ball_save      10            # seconds a drained ball comes back for, when the mode starts
```

The Modes tab's Mode page has it under Ball save. A mode that is a multiball uses its multiball's
own ball save instead (a `multiball` line wins, and the tab greys Ball save while Multiball is on).
A refusal (no game in play, a tilt, a port without the call) never stops the mode starting: the log
says `BALL SAVE: 10 s - the game refused, so none`. During one of the game's own multiballs the call
only lengthens that multiball's save (the framework keeps the longer of the two).

**What is measured (emulator-proven 2026-09-27 on 30 of the 36 shipped builds, rig slots, muted:
`C:\tmp\pad_generic\bs\bs_job.sh` under `rigbatch.sh`, one scripted game a build and a CONTROL run of the
same build with the `ball_save` line taken out).** A mode file with `ball_save 10`, started by its trigger
file once the game's own start-of-ball save had run out (every playfield switch of the title pressed once,
then a few of them every ~3 s for 60 s, since Stern timers pause after ~6 s with no playfield switch):
`ball save: 10 s with 1 ball(s) in play: the game is saving`; a drain 3 s later was served back with no end
of ball (still BALL 1, the mode still running), shots scored on the saved ball, and a drain after the save
ended the ball (`END (ball ended)`). The control ended the ball on its first drain. A build counts only
when both hold.

Not proven, so greyed: Godzilla LE 1.16, Iron Maiden LE 1.16, TMNT LE 1.59 and Transformers LE 1.00 (the save came back as asked,
but a drain 40 s after it was given back too, so on those builds, at least in the rig, the save outlasts
what was asked); Venom LE 1.07 (its control's first drain never ended the ball); Elvira 1.13 and Deadpool LE
1.14 (no game started in the rig). Not measured anywhere: a machine; a mode's ball save beside the game's
own multiball; two players.

`mode_project.BALL_SAVE_PROVEN` lists the proven builds, and the tab greys Ball save on any other build.

## A ball save, light and all (PAD-2743)

`pm_ball_saver(&s)` is a ball save with everything about it said: how long, its light, its grace, who launches a saved
ball, how many it saves. The blocks have it as **Ball save** (section Ball), with **Stop the ball save**, the hat
**When a ball is saved** and the condition **ball save is on**.

```c
struct pm_ball_saver s = { .seconds = 15, .flash_ms = 3000, .grace_ms = 3000 };   /* the rest 0: the game's own light, */
pm_ball_saver(&s);                                                             /* launched for the player, no limit */
if (pm_ball_save_on()) pm_ball_saver_stop();                                  /* it flashes and ends as by itself */
```

It is the game's own save (`site multiball_serve`), so the trough and the launcher do the rest. On top of it the runtime
keeps:

- **Its time.** The game's rules can hold its countdown still: on Godzilla one does as long as a mode keeps the shots
  from the game, and a 10 s save lasted 285 s. The runtime then counts by the clock, except while the ball is held, waits
  in the shooter lane or is being served.
- **More than one ball.** With one ball in play the game's save ends with the first ball it gives back. The runtime asks
  for the rest of the time once that ball is out again.
- **The light, the limit, the launch.** The light is the game's shoot again insert unless one is named. `site
  ball_save_serve` is the call the game makes for each ball it serves back: it counts them, and a saved ball the player
  is to launch goes to the shooter lane as at the start of a ball (`value ball_save_launch_flag`).

A save the game itself gave is never cut short: ours runs beside it, and the longer one stands. One of ours goes on after
its mode ends, until its time is up, a stop, a tilt or the ball's end. `scripts/proof_pad2743_rig.py` proves every option
of it on the rig.

## The flippers, in a mode that is the whole game (PAD-1406)

A mode that is the whole game (`pm_own_game`, above) has switched off the rules that would kill the flippers - a
"dead flippers" feature, the end of a wizard mode - so it may do it itself: `pm_flippers(0)` switches them off and
`pm_flippers(1)` back on (the blocks: Mechanisms, *Flippers off* / *Flippers back on*). It goes through the game's own
code, the framework's all-flippers off and on that PAD-733 found on Godzilla (`site flippers_off` / `flippers_on`, placed
on every newest build by code: Uncanny X-Men LE 0.98 `0x38a114` / `0x38a1e8`, Pro `0x3ca20c` / `0x3ca2e0`). Emulator-proven on all 53 newest builds:
each one's 2 to 4 flipper rules (padled v7) go dead with them off and come back on, and nothing else changes. They set
or clear each flipper record's enable bit and nothing else; the node board's own flipper rule follows it, so the coils
fire, when they fire, at the game's own powers, from the board, as they always do. The flippers alone: slingshots, pop
bumpers, kickbacks and the ball devices play on.

The runtime's limits, not the mode's to change:

- Off: only the mode that has the whole game, in a game, not on a tilted ball, not while a drain to one ball runs.
  It lasts the ball. The framework re-decides each flipper now and then by asking its listeners (bus hook `0x40`:
  1 = off, 2 = on, then the single flipper's off or on), and a listener of the game's may answer on - Metallica 1.04's
  did on every pass, so switching them off again each tick fought it (about 950 rule frames a second to its flipper
  board, the flippers live). The runtime wraps that one call (`site flipper_query_call`, `flippers_on + 0xbc` on every
  newest build) and answers 1 while a mode has them off, as a rule of the game's would.
- Back on: only flippers a mode switched off. A tilt, the game's end of a ball (its bonus) and the game's own dead
  flippers are the game's, never undone from here.
- They come back by themselves when the mode ends or gives the game its rules back mid-ball, and at the next ball
  (the game's own ball start turns them on, as after any ball). A tilt leaves them to the game.

**The game's own devices (PAD-1406).** The coils the game's rules drive - toys, posts - are the whole game's mode's
too. Two routes, both the game's own commands at the operator's adjustments, never a power or time of the mode's:

- Held coils marked `value <name>_own_game 1` in the port: `pm_coil_hold` (the blocks' *Hold the ...*, marked "whole
  game") refuses them to any other mode. Uncanny X-Men LE and Pro 0.98: the Cerebro post (node 9 coil 6, up to the
  game's own 3.5 s) and the Sentinel jaw (9.2, 5 s); the LE also the Sentinel hand ramp (9.7) and finger (9.8), 3 s.
  Each board address was read off the game's own coil records in the emulator, each command off the game's own
  coil_fire calls that read those adjustments.
- One-shot devices: `pm_coil_pulse(name)` (the blocks' *Fire the ...*) calls the game's own function that fires the
  device (`site <name>_fire`, `text pulse_coils`): X-Men's Sentinel kicking target, the Sentinel's bash toy (LE
  `0x337dc`, Pro `0x30148`: coil_fire(12, SENTINEL KICK TARGET DRAW POWER, DRAW TIME)). At most once a second, 20 a
  minute, never when the operator disabled it.

**Drop targets (PAD-2681).** `pm_drop_raise(name)` (the blocks' *Reset the ...*) puts a bank back up and
`pm_drop_knock(name)` (*Knock down the ...*) knocks it down, in ANY mode, not only the whole game's: both ask the game's own
object for that bank, which checks the operator's setting and the targets and starts its own process (coil, power,
retries). `pm_drop_raise("*")` is every bank. The port's lines (`text drop_banks`, `text drop_<name>`) are made by
`dropbanks.py` (portgen calls it; `dropbanks_map.py <elf dirs>` rewrites the shipped ports) and hold no address: the
runtime finds the class by name, its methods by fingerprint and the object by its table. A bank has one reset coil for
all its targets, so a single target of a bank cannot be moved alone. Few games have a knock-down coil:
Deadpool (Bashpool), Stranger Things, John Wick LE, Aerosmith LE, Guardians, James Bond 60th (inline), The Walking Dead
Remastered LE (right), Star Wars 2025.

**Are they up or down (PAD-2739).** `pm_drop_state(name, target)` (the blocks' *... is down*, *... are partly down*)
answers `PM_DROP_UP`, `PM_DROP_SOME` or `PM_DROP_DOWN`: target 0 is the whole bank, 1.. one target of it, and `"*"` with 0
every bank. -1 is "not known" (no such bank, or the game has not made it yet), and the blocks take that as none of the
three. It reads the targets' own switches, active = down, as the game's own checks do, so it follows the real target
whoever moved it. The port's `text drop_<name>_sw <place> <names>` says where the bank's object keeps its switch ids and
what each target is called, in the same order (`dropbanks.SWITCHES`, `SWITCHES3`). Some of the games' classes keep no such
list: there the place is `n` and the switches' own names (`n 3_BANK_BOT,3_BANK_MID,3_BANK_TOP bottom,middle,top`). On Spike 3 it is
`b` and each switch's node board and input (`b 9:13,9:14,9:15 ...`), found in the switch service's own map.

**One was hit (PAD-2789).** `pm_drop_hits(name)` (the blocks' *When a drop target is hit*) counts the targets that went from
up to down since power up, of one bank or, with `"*"`, of every bank. Keep the last number and act on what it grew by: two
targets hit together count two. Only in a game and not tilted. A target counts once it has stood for 100 ms; the first
look after boot never counts, and neither does a target `pm_drop_knock` knocked down in the last second. The game's own knock-down
cannot be told from a ball, so it does count.

**The game's ball devices (PAD-1406).** With the game's rules off, a ball in a scoop is kicked out at once, but one in a
lock stays there until ball search (emulator: Godzilla Pro's scoop, Turtles Pro's locks). The framework holds and lets go
of every lock, scoop and eject through one call, keep(device, n): how many balls the device keeps, the rest ejected its own
way (its power adjustment, its retries) - the call the game's own lock rules make (Turtles Pro: keep(3, 0) and keep(4, 0)
release both locks). `pm_device_keep(name, n)` makes it for the whole game's mode (the blocks: *The ... keeps every ball*
/ *lets its balls go*), by the game's own name for the device; the port lists them (`text ball_device_names`). The
trough and the auto plunger are the game's alone, and so are the device kinds the call does not take (a VUK that cannot
hold a ball). When the mode ends each device it touched keeps what the game had it keep.

**A toy's own moves (PAD-1406).** A toy the game drives with a motor to its own switches is moved by the game's own
command for each move: Uncanny X-Men LE's Sentinel head, `pm_toy("sentinel_head", "up")` / `"down"` (the blocks: *Move
the Sentinel head up*), the two commands its service menu's test page gives (0x32f34, 0x32f78). The game ignores one
while the head moves, while one of its own head processes runs, or unless the head sits at the other end; its motor
(node 9 coil 5, the game's 86/255) runs it to the switch and the game stops it there. The X-Men Pro has no head motor.

**Kickbacks (PAD-1406).** The framework keeps its kickbacks as a list beside the pop bumpers and slingshots (the three
its tilt switches off together). Only Guardians of the Galaxy (Pro and LE 1.15) has any among the newest builds: the
kickback on input 12 (off until the game's rules light it) and on input 23. `pm_kickback(on)` switches them all through
the framework's own set(index, on) for each, which the node board's kickback rule follows - the board fires them, at
the game's power; each is put back as the game had it when the mode ends. Sword of Rage's "kickback" is its own rule's,
not the framework's, and stays the game's.

**The spinning disc (PAD-2742).** The Beatles' record and the Turtles' pizza are a motor and a magnet; no other Spike 2
game has the motor. `pm_disc("both", "", 5000, 0, 0)` spins the disc with its magnet on for 5 s; `"disc"` is the motor
alone, `"magnet"` the magnet alone, and the last two numbers are the ms on and off of a pulse (0 = steady). The two parts
are asked for apart, so a mode may spin the disc steadily and pulse the magnet over it. `"cw"` / `"ccw"` picks the way it
turns on the Turtles Premium/LE; the others turn one way. The disc has one speed. The runtime's limits: the motor turns 30
s at most, then rests as long as it turned; the magnet is a held coil (`text disc_magnet`) with its limits, and in pulses it
may last longer than 5 s but never spends more than its longest steady hold. The motor goes through the game's own call for
it, so its lamps, its off switch in the operator menu and its stop work as ever. While the game turns the disc
itself, a mode's turn waits, then runs for what is left of its time. `pm_disc_stop("both")` stops it early; the mode's end, the ball's end, a tilt and the end of the game do too.

**Pop bumpers (PAD-2682).** The node board fires a pop bumper from its own switch, so a mode cannot change one hit; it
changes the rule the board fires by. `pm_pop_power("all", 150)` or `pm_pop_power("Left pop bumper", 50)` sets the
strength in percent of the machine's own (25 to 150), `pm_pop_normal(...)` puts it back (the blocks: Mechanisms, *Set
pop bumper power* / *Pop bumpers back to normal*). The coil's power is already at its most, so what changes is how long
the coil is on: 8 to 48 ms, 32 being the usual. It goes through the framework's own pair, the one the operator's pop
bumper setting uses. Everything is put back when the mode or the ball ends, on a tilt and at the end of the game.
Every Spike 3 title has the same pair in 64-bit code (PAD-2687), with the same usual 32 ms and the same range.
The older Spike 2 builds (`turtles_pro-1.58`, `rush_le-1.18` ...) have no such pair (PAD-2744). There the runtime changes
the pulse in the game's own record (`data pop_table`, `data sling_table`) under the game's own lock (`site kick_lock` /
`kick_unlock`), then clears the "rule sent" mark of that coil (`data kick_service`), so the game sends the rule again. The
blocks, the calls and the limits are the same.

**Slingshots (PAD-2741).** The same for the slingshots: `pm_sling_power("all", 150)` or `pm_sling_power("Left
slingshot", 50)`, and `pm_sling_normal(...)` (the blocks: *Set slingshot power* / *Slingshots back to normal*). The
framework has a table and a pair of their own (`site sling_get` / `sling_set`, `value sling_rows`, `text slingshots`).
Their usual pulse differs by game and the operator's slingshot setting changes it (Godzilla Pro 1.16: 24 ms, 8 to 64), so
the percent is always of what the machine has now; a mode stays within 8 to 64 ms. AC/DC Remastered ships at 64, so there
more than 100 changes nothing (the mode log says "stays at 64 ms"). Star Wars Pro and LE keep their third
slingshot in the pop bumpers' table: `text slingshots` names it 16 bits up (`0x80000`, row 3 of that table), and it
counts as a slingshot, not as a pop bumper. The older Spike 2 builds work here too, the way told above for the pops.

The magnet's limit stays the game's own: X-Men's longest magnet command is its grab, 2.5 s on the LE (1.2 s on the
Pro), and a hold is never longer; a mode grabs again after the runtime's 3 s.

`pm_drain_to_one` (below) uses the same pair, on every build now. With the flippers dead the served ball must bring
them back, so it needs the shooter lane: the port's `value shooter_lane_switch` (Godzilla 1.16), else the switch the
game itself names "Shooter Lane" (or "Shooter Lane Opto"), and the trough's "Trough 1".."Trough 6", found by name in
the game's own switch entries (`data sw_struct`; any case) and read as levels where the switch-edge hook counts no hits
(Uncanny X-Men: the last ball home 10 s after the drain to one began, the flippers back then).

## Drain to one ball (PAD-733)

A multiball of the mode's own that ends with two or more balls still up (MINILLA's dad-and-baby multiball won with
both balls in play) leaves the player a multiball the mode no longer runs. David: "just kill the flippers and show
that the mode is ended, then instead of ending the ball, give a ball back in the plunger lane". `pm_drain_to_one()`
does that, from the mode's end (before or after `pm_end`):

1. The game's flippers go dead - the framework's all-flippers off (`site flippers_off`, Premium/LE 1.16 `0x3f1898`,
   Pro 1.16 `0x479894`): each flipper record's enable bit (+6, bit 2; bit 4 marks it changed), which the node boards'
   flipper rules follow. The game's own dead-flipper feature calls exactly this pair (LE `0xc19a4` / `0xc19cc`, Pro
   `0xbffa8` / `0xbffd0`), there with its kickbacks, pops and slings off as well (`0x3f04cc`); the runtime kills the
   flippers alone, so the pops and slings keep the balls moving. Every tick it asks again (the game's own flipper
   update on a status change must not bring them back early), and the game's ball search is put off 45 s, as its own
   feature does. The multiball's own ball save, if it still runs, ends there (`data multiball_record`, LE `0x7d3930`,
   Pro `0x7d74e4`: the framework's multiball record, its save a countdown in ticks at +0 and a grace span at +4, both
   zeroed): inside it every drain was served back and launched again into dead flippers (emulator, run dto_insave:
   26 s of that before one ball was left).
2. Once one ball is left (the framework's balls in play), that ball's ball save is armed (`pm_ball_save`, 20 s): when
   it drains too the game serves it back to the shooter lane and the SAME ball goes on - no bonus, no next ball.
3. The flippers come back (`site flippers_on`, LE `0x3f196c`, Pro `0x479968`) when the served ball lands in the
   shooter lane (`value shooter_lane_switch`, 62 on both) or the last ball is seen home in the trough (a trough hit
   more than 1.5 s after the one before it: that one still rolling down is not the last), and at the latest after
   30 s. At the ball's end, a tilt or the game's end it lets go without turning them on: the game's own next ball
   brings them back from its status, as after any ball end.
4. The game's modes a mode held off (`pm_block_game_modes`) stay held off until the flippers are back: its end's
   `pm_block_game_modes(0)` waits for the drain (`block: MINILLA keeps the game's modes off until its extra balls
   have drained`). Run mi_dadwin2 without it: the game's BUILDING ATTACK began 13 ms after MINILLA's end, over its
   TOTAL, with the flippers dead.

`drain to one: MINILLA - the flippers are dead with 2 balls in play ...`, `down to 1 ball(s) after N ms - its save
armed ...` and `over after N ms (the served ball is in the shooter lane) - the flippers are back` say what happened.
It answers 0 (and the balls play on) with fewer than two balls in play, no game in play, a tilted ball, or a port
without the two sites or the multiball serve. Pro 1.15 has no game program here: its two sites are the same code
(found by it, movw/movt and branches masked) once one is read.

## The magnet (PAD-381)

David (2026-10-04): modes need access to the coils, "However, we need guardrails on this since these are
physical high voltage things and we can't be breaking anything or causing any fires". So a mode asks for
a grab of so many milliseconds and nothing else:

```c
if (pm_can(PM_CAN_COILS) && pm_magnet_grab(2000)) ...   /* hold the ball on the magnet for 2 s */
pm_magnet_release();                                    /* or let go sooner */
```

**What the runtime sends.** One coil command, through the game's own coil call (ControlCoil's, `site
coil_fire`): the operator's GODZILLA MAGNET LO DRAW POWER for its DRAW TIME, then its LO HOLD POWER for
the rest of the grab. The board drives that and stops by itself when it runs out; the runtime never
re-sends it. So if the mode wedges, the runtime stops or the game dies, the magnet still lets go when that
command ends. Letting go sooner is the game's own OFF (below).

**A grab is a game process that controls the magnet.** The game keeps every coil OFF that no process of
its own controls: ControlCoil::v[38], the coil's update, runs on the game's events (a Godzilla target
hit among them) and switches an uncontrolled coil off unless an on-time was asked for. The first version
of the grab fired from the runtime's tick, and the emulator showed the game's OFF 1 ms after every grab
(the runtime's own log said "held 2000 ms"; `[coildrive]` said 1 ms). So `pm_magnet_grab` starts a game
process of ours (`value magnet_proc`, an id the game never uses; `site proc_create`). The process takes
control of the magnet (`site coil_take`, the call the game's own grabs use), sends the one command, sleeps
a tick at a time (`site proc_sleep`) until its time is up or the runtime asks it to let go, and gives
control back (`site coil_give`): the game's coil update then switches the magnet off. While it controls the
magnet, the game's update leaves it alone. The game ends a process at a drain or a tilt by unwinding its
stack, and taking control registered an exit hook that gives control back - so a grab the game ends goes
off the game's own way. (That unwind needs unwind tables in every frame on the stack: `build_mode.sh`
compiles with `-funwind-tables`, and without it the emulator's drain test aborted the game.) The on-time
route (`v[36]`) is not used: the game re-fires the operator's pulse and hold for as long as an on-time is
set, which is "held until told", not one bounded command.

**The limits, none of them the mode's to change:** a grab is 100 to 5000 ms, the draw included (asking
for more gets 5000); only the running mode, only in a game (not attract, not tilted); never with GODZILLA
MAGNET DISABLED set; never while one of the game's own magnet sequences runs (`text magnet_procs`); one
grab at a time; 3 s from the end of one grab to the start of the next; at most 6 grabs in any minute.
A refused grab returns 0 and says why in mode.log (`[pad] magnet: no grab - ...`).

**It lets go:** at the grab's end; on `pm_magnet_release`; when the mode ends; when the ball ends; when
the game ends or tilts; and when the game ends the grab's process itself. If a magnet sequence of the
game's starts while a mode holds (or before its grab began), the mode's grab gives the magnet back at
once and the game's own update drives it.

**Where the numbers come from** (Godzilla Pro 1.16, docs/plans/mode_coils.md has every address): the coil
frame and the tick conversion from the game's serialiser; the adjustment ids from the game's adjustment
name table (LO draw power 363, draw time 364, hold power 365, hold time 366, MAGNET DISABLED 343 - the
same on LE 1.16); the magnet's device from its object (11 on Pro 1.16, 13 on LE 1.16: `value magnet_dev`,
checked against the game's own magnet object on the first grab). The game's own grabs are processes
(363, 362 the Magna-Grab, 360 a timed pulse) that hold until the game's conditions clear, a display still
playing among them: that is how PAD-353's magnet stayed on, and why a mode's grab is a single bounded
command instead. The process calls: create-if-absent (id, entry, flags 0) `0x3ab0fc`, sleep `0x3ab22c`,
take control `0x5079c` (coil, wait ticks), give control back `0x50860` (coil, 1); the coil's update
`0x4ffc8`, its controller at +44.

**A magnet that is one of the title's held coils** (PAD-420): `text magnet_coil spider_magnet` makes that held
coil (its `_drive` or `_get` lines, below) the one `pm_magnet_grab` holds - one coil, one set of limits, whether a
mode's `magnet` line or its `coil_hold` asks. `value magnet_shot` is then the shot whose switch is nearest the
magnet on the playfield picture, as on Godzilla: Jurassic Park LE's Left ramp enter opto (12 px from the T-Rex
mouth magnet), James Bond LE's Tank hood target (17 px from the jet pack magnet). Not where the game answers that
shot with the magnet itself: King Kong pulses its spider pit magnet 4 x 20 ms on a pit target hit (each pulse ends
a hold - the runtime's log still says held; `[coildrive]` shows it) and Avengers grabs the ball in its tower on a
tower opto (the grab gives way at once), so a mode's grab adds nothing there. A port value is 32 bits on the
machine: a shot past bit 31 reaches the `magnet` line only as its mask, which the Modes tab always writes.

**From a mode file, and the Modes tab.** `magnet <ms> [mask]`: while the mode runs, every hit of the shot the
magnet sits at holds the ball there for `<ms>`, the hit that starts the mode included, through `pm_magnet_grab`
with all of the limits above (a refused hit is logged as `magnet shot ... - no grab` and the mode carries on).
The port names that shot, `value magnet_shot`: on Godzilla the Godzilla target, whose switch is the device
nearest the magnet on the playfield picture (6 px; the next is 29 px away), so its hit is the ball over the
magnet. Mode > Magnet on the tab writes the line, in seconds (0.1 to 5); it is greyed on a build until a mode
file's grab was seen there in the emulator (`mode_project.MAGNET_PROVEN`).

**The port lines** (Pro and LE 1.16, and Pro 1.15 since PAD-394 at its own addresses: `godzilla_pro-1.15.port`):

```
site coil_fire             0x00402ff4 0xe3500000 0xe52de004
site adjustment            0x00286e00 0xe92d40f0 0xe2504000
site proc_exists           0x003ab72c 0xe30d2158 0xe340207d
site magnet_get            0x000511cc 0xe92d40f0 0xe30545bc
value magnet_dev           11
value magnet_shot          0x00080000
text magnet_procs          360 362 363 364
site proc_create           0x003ab0fc 0xe30dc158 0xe340c07d
site proc_sleep            0x003ab22c 0xe30d3158 0xe340307d
site coil_take             0x0005079c 0xe92d40f8 0xe30d715c
site coil_give             0x00050860 0xe3510000 0xe92d4038
value magnet_proc          13185
```

**Emulator-proven** (2026-10-05, rig 1, muted, the stock Pro 1.16 and Premium/LE 1.16 cards; a mode file
`magnet 2000` started on the Godzilla target), every line from the runtime's mode.log and hwshim's
`[coildrive]` lines for node 9 coil 6, the magnet on both builds:
- the starting hit: one command, draw 255 for 350 ms then hold 50 for 1650 ms, HELD TO ITS END - the next
  magnet frame is the game's OFF at +2000 ms, after control went back;
- a hit 1 s into the grab: refused ("a grab is already holding") and NO OFF from the game - it was cut
  1 ms in before the grab took control;
- a hit 6 s later: a second grab, held to its end; a mode stop 1.4-1.6 s into a third: OFF with 565 ms
  (Pro) / 584 ms (LE) of the command left;
- a ball drained 1.2 s into a grab: the game ended the grab's process, its exit gave control back and the
  magnet went OFF with 798 ms (Pro) / 782 ms (LE) left; the game played on (no abort);
- on the LE the first hit also started a magnet process of the game's: the grab stood aside before it
  began, and the next hit was refused ("the game's own magnet is working").
The first proof of this section (magnet_test_mode.c, the same day) read the runtime's log alone: every
grab in it was switched off by the game 1 ms after it was sent, which the `[coildrive]` lines showed and
nobody read. Its clamp and refusal lines stand (they are decisions, not drive); its "held" lines did not.

**Hardware-confirmed** (a Godzilla Premium 1.16, 2026-10-05, the branch's pinned runtime and port with mode files from `runtime_cfg`, read from the card's `/dump/mode.log`; docs/plans/mode_coils.md "Machine test"): the Godzilla magnet held once for 1 s and four times for 2 s (255 for 350 ms
then 50), each let go at 1000-2016 ms; three hits were refused while the game's own magnet was working, and one
grab stood aside before it began when the game wanted the magnet (`let go before the hold began (the game wants
it)`). On the machine the game's own magnet process is busy only some of the time, not on every hit as in the
LE emulator runs.

Not measured: a drain or a tilt mid-grab on a machine (both drains there came between grabs; the emulator's
drain stands); a magnet sequence of the game's starting while a grab already holds.

**Godzilla Pro 1.15** (PAD-394, emulator, rig 2, the stock card, its port drafted from Pro 1.16 by `port_tool.py`):
two grabs held to their end (255 for 350 ms then 50, the game's OFF 2017 / 2000 ms on), a hit 1 s in refused with no
OFF from the game, a mode stop let go early; no abort. Not run there: a drain mid-grab.

## Held coils (PAD-381)

On Spike 3 (PAD-2506) the lines are the same, with `value coil_rec_size 0x70` for the 64-bit record. A coil's name
holds 15 characters at most: a longer one is cut and never armed.

The magnet's hold, for every coil of that kind a game has. A Godzilla Premium/LE has three: the Godzilla
magnet (`magnet`), the Mechagodzilla magnet (`mg_magnet`) and the bridge diverter (`bridge`); the Pro has the
magnet only. Each is a ControlCoil object of the game's, fired by the game as a pulse then a hold.

```c
if (pm_coil_known("bridge")) pm_coil_hold("bridge", 2000);   /* the bridge diverter held 2 s */
pm_coil_release("bridge");                                   /* or let it go sooner */
```

A mode file says `coil_hold <name> <ms> [mask]` (up to 4 lines): on every hit of that shot while the mode runs,
or once as the mode starts with no mask. Mode > Other mechanisms on the Modes tab writes them, one row per coil
the build has proven (`mode_project.HELD_COILS_PROVEN`).

**Every coil, the same code and the same limits** as "The magnet": one command, at the COIL OBJECT's own
powers - its v[29] pulse power, v[30] pulse ms, v[31] hold power, which is what the game itself would fire it
with (the Mechagodzilla magnet's are the operator's adjustments 380-383; the bridge's its own constants, 255 for
300 ms then 25) - sent from a process of ours that controls the coil; 100-5000 ms; one hold at a time per coil,
3 s between holds, 6 a minute; never while the operator has it disabled (the object's v[40]); never while the
GAME uses it, and given back at once when it wants it mid-hold: a process of the game's controls it (+44), the
game asked for an on-time (+36: what its rules' `v[36](ms)` grabs set - the shield rule grabs with the
Mechagodzilla magnet that way, `v[36](1875)`), or one of the game's processes the port names (`text
magnet_procs`).

**The port lines** (Premium/LE 1.16; the getters found from the classes' vtables, each checked by the tests to
construct the port's device):

```
text held_coils            magnet mg_magnet bridge
site mg_magnet_get         0x001d9410 0xe92d40f0 0xe30b4f28
value mg_magnet_dev        14
site bridge_get            0x001d7174 0xe92d4030 0xe30b4e04
value bridge_dev           12
text mg_magnet_label       Mechagodzilla magnet
text bridge_label          bridge
```

**Emulator-proven** (2026-10-05, rig 1, muted, the stock Premium/LE 1.16 card; `coil_hold mg_magnet 2000` and
`coil_hold bridge 2000 0x00100000`), from mode.log and `[coildrive]`:
- the Mechagodzilla magnet (node 9 coil 7) as the mode started: 255 for 250 ms then 80 for 1750 ms, held to its
  end;
- the bridge (node 9 coil 3) on the left ramp: 255 for 300 ms then 25 for 1700 ms, held to its end; a left ramp
  1 s into it refused; held again later, and a mode stop let go 617 ms early; no abort;
- the Godzilla magnet, now read the same way, unchanged on the Pro card (255 for 350 then 50).

**Hardware-confirmed** (a Godzilla Premium 1.16, 2026-10-05, the branch's pinned runtime and port with mode files from `runtime_cfg`, read from the card's `/dump/mode.log`; docs/plans/mode_coils.md "Machine test"): the Mechagodzilla magnet held 1 s or 2 s at four mode starts and on two
building hits (255 for 250 ms then 80), a building hit 1.5 s into a hold refused; the bridge held 3 s eight
times, on the Maser target and the left ramp (255 for 300 ms then 25); every hold let go at 1000-3019 ms.

Not measured: a drain or a tilt mid-hold on a machine.

**Other titles (PAD-394).** The route is the framework's wherever ControlCoil is Godzilla's (the same take/give
and the same virtuals at the same slots): King Kong LE 0.97 (`spider_magnet`, `log_diverter`, `ramp_diverter`) and
Jaws LE 1.02 (`left_post`, `right_post`, the inlane up posts) carry the lines, each getter found from its class's
vtable. Emulator-proven (rig 2, the stock cards): each held 2000 ms as the mode started, one command at the
object's own powers (King Kong 255/500 then 30, 180/200 then 48, 255/64 then 48; Jaws 255/128 then 51), the game's
OFF 2015-2016 ms on; a mode stop let all go with about 500 ms left; no abort. Which other titles can follow, and
why the rest cannot yet: docs/plans/mode_coils_census.md.

**By the board address (PAD-420).** Where a title's coil object is not Godzilla's, a coil is held through the
framework's own coil call and its coil table (`site coil_fire`, `data coil_table`, `data coil_count`), named by
where it sits on the boards: `text <name>_drive <node> <coil> <pulse power> <pulse ms> <hold power> [<longest
ms>]`. The powers are always the GAME's own for that coil, read off its program (a number, or `a<id>`: the
operator's adjustment, read live); the last word, when there, is the longest ONE command of the game's own on it
(a post the game holds 128 for 1500 ms at most: `9 8 255 64 128 1500`), and a hold is cut to it whatever the mode
asks - the Modes tab says "holds 0.1 to 1.5 seconds" for that coil. The game still wins: a command of its own on
the coil (the record's latest request is not ours) refuses a hold and ends one. Where the game's code switches an
uncontrolled coil off, the port also names its object (`site <name>_get` or `data <name>_obj`), where it keeps its
controlling process (`value <name>_ctl`) and its "disabled" virtual (`value <name>_off_slot`).

**The ball held at a post as the mode starts, its clock waiting (PAD-621).** luvthatapex (James Bond LE): "when mini
wizard modes are started at the right ramp, the up post holds the ball so the player can see the beginning mode
movie clip, then ball is released, timer starts". A mode file's `coil_hold <name> <ms> [mask] wait` (the Modes tab's
Other mechanisms > Its clock waits until it lets go; the blocks' Hold "its clock waits until it lets go") stands the
mode's clock still while that hold holds and starts it when the hold lets go (`mode.log`: `... holding, its clock
waits until it lets go`, then `the <name> let go - its clock runs, <n> s`). Not as a challenge's ball starts (`challenge
pick`; blocks: the When the player picks a challenge script): that ball is in the shooter lane, so there is no hold and
the clock runs.

James Bond LE/Pro 1.06's right return up post is a held coil for it: `coil_hold right_return_up 6000 wait` in a mode
that starts at the Right ramp holds the ball the way the game's own mini-wizards do. The post is a Device-framework
object (BottomLaneUpPost, device 9, node 8 coil 7) the game drives itself: its update OFFs it on most switch hits and
its tick raises it for 1875 ticks on a pending raise when the game wants the ball held (the first Right ramp of a
ball, for its own mode's start: about 12 s), unless a process controls it (`+0x10`). So a hold takes it - the
framework's own take / give (`site right_return_up_take` / `_give`, `value right_return_up_ctl 16`) - sends the game's
own command (255 for 64 ms, then AD_BOTTOM_LANE_UP_POST_POWER), and before giving it back clears the device's
countdown and pending raise (`value <name>_left`, `value <name>_pending`), so the give's own update lowers it.
`value <name>_max_ms` lets the one command's hold run past the runtime's 5 s, to the game's own longest there (the
post: 14 s, its own command on it 20 s); `value <name>_no_hold_flag` refuses a hold while that game flag is set
(FG_MODES_DO_NOT_HOLD_BALL, 166).

**Emulator-proven** (2026-10-19, the stock LE and Pro cards, hidden, muted; C:/tmp/PAD-621 proof.sh, a mode file
`trigger 0x4 1` on Right ramp exit, `seconds 20`, `coil_hold right_return_up <ms> wait`): control (no mode) - the
game's own mini-wizard off the Right ramp raised the post 255/60 then 48 and held it 14.1 s, and a plain first Right
ramp held it ~12 s; LE with the game's modes held off and stacked - HOLD 6000 ms, the process controlling it, ONE
command (`[coildrive]` node 8 coil 7: 255 for 60 ms, hold 48 for 5930 ms), no OFF of the game's during it through
slingshot hits every 2 s, let go at 6011 ms, the clock 20 s from then (END 26.0 s after the start); Pro with a 9 s
hold - one command, 255 for 60 ms then 48 for 8930 ms, let go at 9011 ms, the clock 20 s from then. After a let-go
the game may raise the post again at the next switch hit for its own first-ramp hold (the ball is past it by then).
Desk: tests/test_stern_mode_post_hold.py (the clock standing still while held, a challenge ball not held).

## Spare switches and outputs (PAD-826)

For hardware a mod ADDS to the machine: a switch wired to a node board input the game has no switch on, or a coil,
flasher or toy wired to a driver output the game never fires. RobF on Pinside: *"unmask unused switches and coils"*.
docs/plans/mode_spare_io.md has the disassembly.

**Naming them.** By the board's own numbers: the node (8, 9 ... the `node` column of the title's switch list) and
an input bit 0..63 (its `bit` column) or a driver output 0..8 (the node-bus library refuses a coil above 8 itself).
The runtime reads the game's own tables LIVE and takes only what nothing of the game's uses; anything else is refused,
said in `mode.log`, and never touched:

- an input is spare when the switch service's map has no switch of the game's on that node and bit. The service
  reads the bit off the board every scan and skips it, so reading it changes nothing the game does;
- an output is spare when some coil record of the game's is on that node (it is a driver board) and none is on that
  output. No record means the game never sends that output anything.

```c
uint64_t pm_spare_shot(unsigned node, unsigned input, const char *name, int active_high);
int pm_spare_switch(unsigned node, unsigned input);         /* 1 closed, 0 open, -1 not a spare input */
int pm_spare_drive(unsigned node, unsigned output, unsigned pulse_power, unsigned pulse_ms,
                   unsigned hold_power, unsigned hold_ms);
int pm_spare_pulse(unsigned node, unsigned output, unsigned power, unsigned ms);
void pm_spare_off(unsigned node, unsigned output);
int pm_spare_output(unsigned node, unsigned output);        /* 1 = spare here */
```

**A spare input is a shot.** `pm_spare_shot` gives it a shot bit of its own, one no shot of the port's uses, named
`name` (`pm_shot(name)` finds it, so a mode file or blocks script can name it like any shot). Every time the switch
CLOSES, that mask comes to every mode's `.shot`, from the tick. A close is the input at its closed level two ticks
running, so a bounce is not a hit. Closed reads 0, which is how Stern's switches work (the board pulls an open input
up). Pass `active_high` 1 for one that reads 1 when made, an opto's way. At most 8 spare inputs per game. Ask again
with the same node and input for the same mask.

**A spare output gets ONE command at a time**, which the board ends by itself: `pulse_power` (1..255) for
`pulse_ms`, then `hold_power` (0 = none) for `hold_ms`. It is 48 V into wiring PAD has never seen, so the limits
are the runtime's and cannot be raised:

| | |
|---|---|
| who | only the running mode, in a game (not attract, not tilted) |
| one command | pulse 1..1000 ms; pulse and hold together at most 5000 ms |
| over time | an output's commands in any 10 s add up to 5000 ms or less (half the time on), at most 50 of them |
| a new command | replaces the one running on that output (a flasher's pattern) |
| off | the board's own OFF, for every spare output a mode drove, when the mode ends, the ball ends, the game ends or tilts, and on `pm_spare_off` |

**What the port carries** (spare_io.py writes it from each build's own binary; `--census` lists every port):

```
site coil_frame   <the node-bus library's fire-by-address>   fire(node, {coil, pulse power, pulse ms, hold power, -, hold ms, x})
site coil_off     <its OFF>                                  off(node, coil): 8n 03 4d <coil>
data sw_struct    <the switch service's struct>              +16 one 160-byte block per node: +20 its 64 input bits, +28 a switch id per bit
data coil_count / coil_table                                 the coil records (also PAD-420's)
```

The ten builds of the OLDER framework (Aerosmith LE 1.15, Avengers LE 1.09, Batman 1.13, Guardians LE 1.14, Iron Maiden
LE 1.16, Mando LE 1.44, Rush LE 1.18, Stranger Things LE 1.12, Sword of Rage LE 1.18, Turtles Pro 1.58) keep switches
and coils another way, and carry instead:

```
data sw_listen    <the switch listener table>   +268 boards, +12 an entry each [board record, first listener]; a listener's switch at +20 (its bit at +18), the next at +24
data sw_boards    <the board table>             board = [sw_boards + node * 4]: its bits at +576, XORed with its mask at +584
site coil_used    <the game's "a coil there">   used(node, output): a spare output is one it says no to, on a board it says yes to for another
```

They have no OFF frame: a spare output is switched off there with a fire of nothing (every power and time 0).

The switch struct is checked against the game's own switch entries before any bit is read: every switch id in the map
must be the entry naming that node and bit, or the spare inputs are off for the run (`spare inputs: ... does not
check out`). `PM_CAN_SPARE_SWITCHES` and `PM_CAN_SPARE_COILS` say what this port has.

**In the emulator** a spare input reads 0 (closed) unless set: `/dump/spare_in` takes one line per input, `<node>
<bit> <level>`, re-read every 200 ms (hwshim's `[sparein]` lines), and `pullup` on a line of its own makes every
input no switch of the game's is on read 1, as a Stern board's open inputs do. Without it the first scan of a board
(the emulator scans one only when it has news) takes its unused inputs from 1 to 0 and looks like a close. Write the
file whole (a temporary name, then a rename). A spare output's commands show as `[coildrive]`
lines under `PAD_COIL_PROBE=1`. `sdk/spare_test_mode.c` drives both; `C:/tmp/PAD-826/spare_job.sh` is the proof job.

## The scoop (PAD-381)

A mode may hold a ball that lands in the scoop - while its screen or a callout plays - and nothing more:
the kick-out stays the game's own (its 64 ms kick at the operator's SCOOP KICK POWER, with its own
retries), and nothing in a mode or the runtime fires the scoop's coil.

```c
if (pm_can(PM_CAN_SCOOP)) pm_scoop_hold(4000);   /* while this mode runs, a ball in the scoop waits 4 s */
pm_scoop_release();                              /* or let it go now */
```

A mode file says `scoop_hold <ms>` (set when the mode starts); Mode > Scoop on the Modes tab writes it, in
seconds (0.1 to 10), greyed on a build until it was seen in the emulator (`mode_project.SCOOP_PROVEN`).

**How it holds.** The scoop is a ball device of the framework's: a game process watches it and calls the
GAME's handler for it with an event number (`site scoop_handler`, Godzilla Pro 1.16 `0x7cd94`; the program
names it `right_scoop_event_handler`), through a pointer in the device's record (`data scoop_slot`,
`0x74b480`). Measured on a landing ball with a call probe: event 21 as the switch closes, **2 when the
ball has settled** (the game's own hold - its rules, a battle's select screen - loops in there), 13 a short
wait for a display, 16 and 17 the kick about 1.7 s after landing, 18 the ball gone. On the first tick the
runtime checks that the record still points at the handler and swaps in a wrapper: it runs the handler as
it was and, on event 2 (`value scoop_event`), if the running mode asked for a hold, sleeps a tick at a time
in the device's own process until the time is up, the mode lets go or ends, or the game ends or tilts -
then returns, and the game's eject carries on as it always does. The game's own hold always comes first.

**The limits:** 100 ms to 10 s a hold; only the running mode; only in a game; the hold ends with the mode.
Holding a ball powers nothing; the cap keeps a ball from sitting in the scoop long enough for the game to
go looking for it. A tilt or the end of a ball that ends the device's process unwinds through the wrapper
safely (the runtime is built with unwind tables, "The magnet").

**The port lines** (Pro and LE 1.16; LE: handler `0x7d8e4`, slot `0x7570a4`, found from Pro's code; Pro 1.15
since PAD-394: the handler at Pro 1.16's address, slot `0x744728`, which `port_tool.py` places as the one writable
word holding the handler's address):

```
site scoop_handler         0x0007cd94 0xe30538ea 0xe2401002
data scoop_slot            0x0074b480
value scoop_event          2
```

(`site proc_sleep` is the magnet's.)

**Emulator-proven** (2026-10-05, rig 1, muted, the stock Pro 1.16 and Premium/LE 1.16 cards; a mode file
with `scoop_hold 4000`; a landing is the Right Scoop switch held closed until the game's kick):
- no mode running: the game kicked 1782 ms (Pro) / 1785 ms (LE) after landing - its own timing;
- the mode running: 5776 / 5770 ms, the runtime's `scoop: ... holding it 4000 ms` then `let go after
  4016 ms (its time ran out)`; every kick the game's own (255 for 64 ms, `[coildrive]` node 8 coil 8);
- the mode stopped 1.5 s after landing: `let go ... (the mode ended)`, the kick at 2998 / 2591 ms;
- a TILT during a 10 s hold (LE): the ball ended, the hold let go and the game kicked the ball out; no
  abort.

**Hardware-confirmed** (a Godzilla Premium 1.16, 2026-10-05, the branch's pinned runtime and port with mode files from `runtime_cfg`, read from the card's `/dump/mode.log`; docs/plans/mode_coils.md "Machine test"): a ball in the scoop held 5021 ms (`scoop_hold 5000`), then the game's own
kick.

**Godzilla Pro 1.15** (PAD-394, emulator, rig 2, the stock card): no mode, kicked 1829 ms after landing; with
`scoop_hold 4000`, 5850 ms (held 4016); a mode stop 3 s into a hold let it go (the kick 912 ms later); after the
mode ended, 1832 ms; no abort.

Not measured: a battle's select screen holding the ball first (the game's own hold, which the wrapper runs
before its own); a tilt during a hold on a machine.

**A mode's finish (PAD-707).** David, v21 in the emulator: "the scoop kick-out needs to time up with when they
finish like after collecting the finish at the scoop". A mode that ends while it holds a ball keeps the ball
through its FINISH - the full-screen clip of its own it plays as it ends (a blocks mode's starts half a second after
it is asked for, so the runtime waits up to 1.2 s for one to start) - and a ball that settles while that finish plays
is held too: the kick-out comes as the clip ends, at most 10 s from the ball settling. Without a clip the end lets
go as before. Run20 (Heisei 1.99D v21, a KING CAESAR test mode cashing out with his 3.97 s cashout clip and ending at
once): `scoop: let go after 4324 ms (the mode's finish is over)`, the clip 115 frames, none to the glass without it.

**A picked mode's start (PAD-707).** David: "the intro videos to the modes should play completely while the ball is
still in the scoop and only eject from the scoop once those videos are done (or skipped)". The battle selection
screen runs inside the scoop's settled event (the game's own hold); a pick a mode takes there (`roster_take`) keeps
the ball after the screen closes, through the port's `roster_start_after_ms` until the mode starts, then through its
full-screen start clip (1.2 s for one to begin), at most 15 s - logged `scoop: a mode took the selection screen's pick
- the ball waits for its start clip` and `let go after N ms (its start clip is over)`.

**The pick's choreography is the game's (PAD-733).** David: "imitate them for our custom modes ... I seen it flashed
to the hud before showing the video". Filmed at 0.25x on Premium/LE 1.16, Pro 1.16 and the Heisei 1.99D card: after
a pick of the game's own battle the screen fades out (gone by 0.44 s), the map zooms into the frame and holds, and at
2.0 s the battle is on the glass in its full-screen intro - no HUD before it. The close is one of the game's display
effects (Premium/LE 1.16: 132, priority 196, from the pick to +1983 ms; the game pauses its video player as it ends,
taking anything of ours on it along). So a picked mode now starts on the first tick that effect has given way
(`pm_roster_closing()`; the port's `roster_start_after_ms 2500` is only the most it waits - it was the start itself,
3000, and the city's HUD, then the mode's, showed for 1.5 s first), and a blocks mode's start clip plays in that same
tick (a clip a shot asks for still waits half a second, "Clips race the game's own"; there is no shot at a pick). A
full-screen clip draws over everything, so a start at the pick itself would hide the screen's close (rig run a0), and
one before the close's end is gone with it (a1950). The game pauses its player a moment after the effect ends (within
~45 ms, run g_kumonga), so a full-screen clip it stops in its first 300 ms, started within 300 ms of that close, is played
again once at once (`clip: "..." was paused N ms in by the game's close of its selection screen - played again`); it
stays on meanwhile, so neither the HUD nor the backdrop loop gets a frame. The city screen a lost battle brings (`STAY IN:` / `TRAVEL TO:` /
`TO REMATCH %s`, numbered lines 3748-3750) names a new monster lost there instead of the place's battle
(`value roster_rematch_line 3750`), and the city pick replays the monster only in the city it was lost in.

Godzilla Premium and LE carry their three shield targets on a platform a motor turns. Most of the game
it faces AWAY: the spinner side (the shield ramp spinner) faces the player and the shields cannot be hit
from the flippers. The game turns it TOWARD the player for parts of its Mechagodzilla multiball. A Pro
has no platform: its two shield targets are fixed and always face the player.

A mode that plays the shield targets turns the platform itself:

```c
pm_shield(PM_SHIELD_TOWARD);              /* the shields to the flippers; about a second to get there */
if (pm_shield_position() == PM_SHIELD_TOWARD) { /* they can be hit now */ }
pm_shield(PM_SHIELD_AWAY);                /* back where the game keeps them */
```

`pm_shield` returns 0 on a Pro (and on any port without the shield lines); `pm_shield_position` says -1
there, so `pm_shield_position() < 0 || pm_shield_position() == PM_SHIELD_TOWARD` is "a shield can be hit
now" on every Godzilla. The examples do it through the kit: `kit_shields_in` at the start (the platform
turns 1.5 s later, once the ball that started the mode is clear of it), `kit_shields_tick` every tick,
`kit_shields_out(why)` at the end, which turns it back AWAY unless the end was the game's own mode
beginning (that mode has the platform then), and `kit_shields_reachable()` before putting anything a
mode needs on a shield. An operator can switch the motor off in the adjustments (SHIELD MOTOR
DISABLED): `pm_shield` then says 0, the platform stays AWAY and `pm_shield_position` never says TOWARD,
so a mode must never depend on the shields alone.

**How it works.** The motor is the game's `ShieldMotor` (a `SingleDirectionCoilMotor`: the SHIELD MOTOR
coil, node 9 coil 2, runs one way until a position switch closes). Its two positions are switches 86
(SHIELD MOTOR OPEN: away) and 87 (SHIELD MOTOR CLOSED: toward). `shield_move(motor, position switch)` is
the motor's own go-to (its vtable slot 29, Premium 1.16 `0x1db3d8`): 0 when the motor is switched off, 1
when it is already there or a move process has started - the target at `+48`, the coil run with that
switch as its stop, `+44` the switch on arrival. The service menu's shield test calls the same through
slot 9, which first insists the caller is the motor's owner process; a mode calls slot 29 itself.
`RuleMechagodzillaShield` counts a shield hit only while `+44` is 87. (Not `0x1da004`, which a first try
used: it only stores `+50`, the position the move process assumes when a move fails, and the motor never
ran.) The port lines:

```
site shield_move           0x001db3d8 0xe92d4038 0xe1a05001
data shield_motor          0x007bbf88
value shield_motor_vptr    0x6502a8     # the object's vtable word: checked before every move
value shield_pos_at        44
value shield_target_at     48
value shield_away          86
value shield_toward        87
```

The emulator plays the motor (PAD-256's coil-motor model: the coil's rule names the switch that stops it,
the switch it leaves opens, that one closes 600 ms later).

**The limits, and keeping it turned (PAD-392).** The runtime's, none of them a mode's to raise: only the
running mode, in a game, never while one of the game's own modes or multiballs runs; 1.5 s from one move's
start to the next, 12 moves a minute (a call that finds it already there counts for neither). When the mode
ends, the ball ends, or the game ends or tilts, the runtime turns it back where it was before the mode's first
move - unless the game has sent it somewhere of its own since. `pm_shield_keep(where)` turns it and keeps it
there while the mode runs:

```c
pm_shield_keep(PM_SHIELD_TOWARD);         /* toward the player, and turned back if the game leaves it away */
pm_shield_keep(0);                        /* stop keeping it: it stays where it is */
```

Why keeping it needs care: the game moves the platform itself, three ways.

- **Its background return to rest (PAD-409).** The motor has a watchdog: every ~3 s the game's update runs the
  motor's own pass (ShieldMotor `v[0]`, `site shield_update`), which - unless a motor process of the game's owns
  the motor - asks the class for its resting place (`v[1]`, picked from the game's rules: AWAY once the shield
  ramp spinner has been played, TOWARD in parts of Mechagodzilla) and sends the platform there. On David's
  Premium that turned ours back 2-3 times early in every mode, and in the emulator, once the spinner had been
  played, every few seconds. From a mode's first move until it lets go, the runtime skips that one pass for the
  shield motor (a veto hook at its entry; the game's update loop takes nothing back from it). The game's own
  motor processes (homing, its tests) are not held - they take the motor as owners - and neither is anything
  while one of its modes or multiballs runs. Letting go ends the hold at once, so the next pass takes the
  platform where the game wants it.
- **Its ball search** (every 12 s while no switch closes) jiggles it away and back; the runtime turns it back
  1.5 s later if it is left elsewhere. And its own
- **Its own Mechagodzilla Shield feature**, while it counts shots, turns it back AWAY about 2 s after every move
  of ours (the emulator, stock Premium/LE 1.16, hit or no hit). The port names that feature (`text shield_rule Mechagodzilla
Shield`, one of the `block_rule_name_<n>` lines, PAD-398), and the platform is kept only while it is blind -
the mode blocks the game's rules (`game_modes block`, the default) and does not keep that one counting.
Otherwise `pm_shield_keep` turns it once and leaves it to the game ("shield: left AWAY - the game's own shield
feature counts shots"), rather than fight it every two seconds. A mode file asks for it with `shield toward`
(the Modes tab's Shield targets): the platform turns 1.5 s after the mode starts, once the ball that started it
is clear, and the app refuses the line with `game_modes` other than block or with that feature in
`keep_rules`. A blocks mode has Turn the shield targets (toward the player, away, where they are).

**Measured (emulator, stock Premium/LE 1.16, muted; `shield_test_mode.c`, PAD-392).** Blind rules: kept
toward 17 s through shots and hits on the three shield targets (switches 89, 90, 91); turned back after each
of two ball searches; put back AWAY at the mode's end and at the ball's end. Mechagodzilla Shield kept
counting: the game turned it back within 2 s and the mode left it. A form mode with `shield toward` kept it
toward 18.5 s through six shield-target hits, all scored, and put it back when it ended. With the background
return held (PAD-409), in a game where the spinner had been played 30 times: kept toward 30 s, the only moves
the ball search's jiggles every 12 s (the platform back toward within a second), put back at the end.

**The game turns it away by itself.** A shield target hit while the platform faces the player makes the game
turn it away about 30 ms later and leave it there (its own Mechagodzilla shield reaction:
`RuleMechagodzillaShield`'s shot handler, outside its multiball too, starts a process for any shield hit
while `+44` is 87), and the ball search pulses it toward and back. So a mode that wants the shields keeps
asking: `kit_shields_tick` turns them back 1.5 s after they were left facing away, for as long as the mode
runs. In play that reads as the shield recoiling from the hit and coming back.

**What is measured (emulator, stock Godzilla Premium 1.16, muted, `C:\tmp\PAD-379\proof`, runs shield2 and
shield3).** KIRYU, BIOLLANTE, DESTOROYAH and SPACEGODZILLA's M.O.G.U.E.R.A. each turned the platform toward the
player 1.5 s after they started (`[motor] node 9 coil 2: runs until input 23`, switch 87 made 600 ms later)
and back to switch 86 when they ended; CRYSTAL TOWERS (SPACEGODZILLA's first multiball) never moved it.
BIOLLANTE's shield vines lit only while the platform faced the player. Each real shield hit knocked it away
and the mode brought it back. Not measured: a machine (the real motor's speed); the motor switched off in
the adjustments (desk only: `pm_shield` says 0).

## The building (Godzilla Premium/LE, PAD-393)

Godzilla Premium and LE have a building on a stepper motor. The game moves it by FLOOR: 0 is where it
rests (beside its home switch, BUILDING UP), and 1, 2 and 3 are 2500, 5000 and 7500 steps further.

**Its lock is closed while one of our modes runs (PAD-684).** The game parks the building on floor 1 while its
lock is lit (0x7d24c asks RuleBuildingLocks' "lock lit" query, 0x12e7d8, and moves it there; floor 0 when it is
not), and on floor 1 a ball goes into the building. A lock lit before one of our modes began stayed open through
it: balls locked, and the third lock's Godzilla Multiball, which the mode keeps from starting, never came - the game
went into ball search (David's Premium, 2026-10-22). So while one of ours runs and has not put the building on a
floor of its own, the runtime sends a building parked above floor 0 to 0, within the limits below, and puts it back
where it was when the mode ends, which reopens the lock (mode.log: `building: floor 1 -> 0 - its lock closed while
<mode> runs`). Nothing to do in a mode for it. The game would send it back up while the lock stays lit, and the
building went up and down over and over under the ball (PAD-733, David's Premium in MELTDOWN), so while the lock is
kept closed the game's own moves above floor 0 are refused (a veto on `site building_move`; mode.log: `building:
the game's move to floor 1 refused - its lock stays closed while <mode> runs`): it stays down until the mode ends.

A mode asks for a floor and nothing else:

```c
pm_building(3);                           /* the floor furthest from home, at the operator's speeds */
if (pm_building_floor() == 3) { /* stopped there */ }
pm_building(0);                           /* back to where the game keeps it */
```

The limits are the runtime's and cannot be raised: only the running mode, only in a game; never while the
building is busy (moving, homing, or one of the game's own building processes 322/323 runs), switched off
(BUILDING STEPPER DISABLED) or faulted (the board reported a stall); 3 s from one move's start to the next;
at most 6 a minute. When the mode ends, the ball ends, or the game ends or tilts, the runtime puts it back on
the floor it was at before the mode's first move - unless the game has since sent it somewhere itself.
`pm_building` returns 0 when refused (the reason is in mode.log) and on a Pro; `pm_building_floor` says the
floor it is stopped at, -2 while it moves, -1 on a Pro.

**How it works.** `BuildingStepper` (a `StepperMotor` the node board runs: node 10 motor 0), one object at
`0x7bbe64`. `building_move(object, floor)` (LE 1.16 `0x1d79fc`) stores the floor as the target (`+48`) with
the speed adjustments 355-357; the motor's own update sends the board one RELATIVE move of the steps between
the floor it is at (`+44`) and the target. The floors are the game's own table (`0x1d77d8`), less the
operator's BUILDING STEPPER BIAS (150 on a stock card), so no floor can drive it past the travel the game
itself uses. Unlike a coil or the shield, no process control is involved. `building_busy` (`0x1d7948`) is
the game's own "not now". The port lines:

```
site building_move         0x001d79fc 0xe92d40f8 0xe1a04000
site building_busy         0x001d7948 0xe5d03025 0xe3530000
data building_stepper      0x007bbe64
value building_vptr        0x64ff90     # the object's vtable word: checked before every move
value building_at          44
value building_target_at   48
value building_floors      4
```

**The emulator plays the stepper** (hwshim.c "A STEPPER THE BOARD RUNS"): cmd 32 configures it, 34 homes
it, 31 moves it by steps at 5000 a second, 38+motor reports flags 0x02 moving and 0x04 homed. Before it, the
zero reply made the game re-send the home about 3600 times a run and never reach a floor. Which switch is
home on a real machine is not known (BUILDING UP here); `PAD_STEPPER_HOME=down` swaps them.

**Measured (emulator, stock Godzilla LE 1.16, muted; `building_test_mode.c`).** The game homed it once, put it
on floor 0 (-150 steps), and a mode then moved it: floor 3 (-7500 steps, 1.5 s, BUILDING DOWN made on
arrival), a second move 1.5 s later refused (busy), floor 2 (+2500), floor 9 refused (no such floor), and at
the mode's end it was put back on floor 0 (+5000). When the ball drained mid-test, the game sent it to floor
0 itself and the put-back stood aside. Not machine-tested.

**In a mode file, and on the Modes tab (PAD-589).** `building <floor>` moves it 1.5 s after the mode starts (the
ball that started it clear first); `building <floor> <mask>` moves it on every hit of those shots while the mode
runs. The tab's Mode page has it as *The building > Move the building to* (a floor, then *when it starts* or *on every
hit of* a shot), and blocks have *Move the building to* (floor 1-3, or back where the game keeps it). Both go
through `pm_building` with all of its limits, and the runtime's put-back. The app offers it only while the game's
modes cannot start and its own Building Locks rule sees no shots. Measured on the
stock Premium/LE 1.16 card (emulator, rigs 1-2, muted): `building 3` went 0 -> 3 1.5 s in, stayed 18 s and was put
back on 0 when the mode's clock ran out; `building 2 0x08000000` went 0 -> 2 on the Maser target's hit and back to
0 at the end. A hit on the Building Hit Opto itself had the game send it home 2.3 s after a move, and the runtime
stood aside, as it does for any move of the game's.

## The shaker (Godzilla Premium/LE, PAD-414; every latest title with one, PAD-474)

A Godzilla Premium may have the optional shaker motor in its cabinet (an LE has it fitted), and so may the other
Spike 2 titles (PAD-474, below). A mode shakes it through the game's own shake, for a time at a strength, or with
one of the game's own shakes by name:

```c
pm_shake(500, PM_SHAKE_HARD);             /* half a second, as hard as the game's battle hits */
pm_shake(3000, PM_SHAKE_SOFT);            /* a long soft rumble */
pm_shake_game("jackpot");                 /* the game's own super jackpot shake */
pm_shake_game("multiball_start");         /* the Godzilla Multiball start: five shakes over 4 s */
if (pm_shake_game("jackpot")) pm_shake_outlast();   /* as the mode ends: left to run out after the end */
```

The game's own shakes, read from the program (the port's `text shake_<name>` lines, steps of `at:ms:strength`) - on
Godzilla (the other titles': below):

| Name | What the game does with it |
|---|---|
| `hit` | 200 ms at 0: a battle's or a multiball's shot |
| `big_hit` | 334 ms at 0: a bigger one (an add-a-ball) |
| `jackpot` | 500 ms at 0: every super jackpot (Godzilla, Mechagodzilla, Monster Zero), Destruction Jackpot, King of the Monsters' victory |
| `rumble` | 3000 ms at 3: O2 Destroyer |
| `multiball_start` | the Godzilla Multiball start: 334, 100, 500, 1000 and 5000 ms at 2, at 0.27, 0.63, 1.6, 2.56 and 4.0 s into its video |

The limits are the runtime's and cannot be raised:

- **Through the game's own call only**, so the operator's SHAKER MOTOR (OPTIONAL) setting always applies: off
  (0, or no shaker fitted) nothing shakes and the call is refused; settings 1-4 cut every shake to 100, 334,
  500 or 5000 ms (Godzilla's; each title's own table, `text shake_setting_ms`), as they cut the game's own. The board ends each shake by itself when its time is up.
- **A strength the game uses** (0 hard .. 3 soft) and **never longer than the game's own longest shake at that
  strength**: on Godzilla 1000 ms at 0 and 1, 5000 ms at 2 and 3; most other titles shake at one strength only,
  0 (`text shake_max_ms`). At least 100 ms.
- Only while your mode runs, in a game (not attract, not tilted); never while one of the game's own shakes
  runs; at most **30 s of the motor running in any minute**, counted as it runs (a shake cut short or taken over
  counts only what ran) - PAD-670: **the game's own shakes count too** (the runtime reads the drive's time left
  every tick), since the motor heats the same whoever asked. Where 30 s comes from is below ("PAD-670").
- **One of yours at a time, the game's way** (PAD-658): a shake asked for while one of yours runs takes the motor
  over when it is longer than what is left of the running one (a game shake of several steps is measured by its
  span), and is skipped (0, and a line in mode.log) when it is not - the game's own call does the same. A take-over
  whose first step would not outlast the running step stops yours first (the game's own stop) and starts 50 ms
  later.
- **Stopped** (the game's own stop) when the ball ends, or the game ends or tilts, and on `pm_shake_stop` -
  unless the game has since asked for a shake of its own, which it leaves to run. PAD-658: your mode's end leaves
  its shake to run out (each step is never longer than the game's own longest); `pm_shake_outlast` (the ending
  one, which always ran out) is kept for modes that call it.

PAD-414 set 20 shakes and 15 s a minute, counted whole and refusing any shake while one of yours ran. Neither was
measured or the game's: the game's own call has no per-minute limit at all. PAD-658's modes ran into them (a
finale's shake refused after twenty small ones, a stage-up shake refused while a hit's still ran, the 6.9 s
multiball start costing half the minute), so the count went, the running time is counted as it runs against 30 s,
and the longer shake wins as in the game.

`pm_shake` / `pm_shake_game` return 1 when shaking, 0 when refused (the reason is in mode.log) or on a game
whose port has no shaker lines (`pm_can(PM_CAN_SHAKER)`; a Pro's program has the call too, not yet ported).
A mode file says the same with `shake start|shot|end <ms> <strength> [mask]` or `shake start|shot|end game
<name> [mask]` (MODE_PARAMETERS.md); a blocks mode with *Shake the cabinet for N ms* and *Shake it the game's
way*; the form with Mode > Shaker.

**How it works** (Premium/LE 1.16). `shake(ms, strength, force)` (`0x189a54`) is the one call every shake of
the game's goes through (about 340 of them): it reads adjustment 335 (AD_SHAKER_MOTOR, 0..4; past 4 is error
317 "Shaker motor shake duration out of range"), cuts the time to that setting's table (`0x6487f4`), does
nothing unforced while the mode mask has `0x310` (not in a game), nothing when what is left of the running
shake is longer, and then `coil_fire(7, power, ms)` - drive 7 is the SHAKER MOTOR record, coil 0 of the
cabinet board, beside the coin and ticket meters - at its strength's power (`0x648808`: 51, 36, 31, 23, 3
/255). `shake_stop` (`0x189b08`) is `coil_fire(7, 0, 0)`, an OFF. `drive_left` (`0x3e8bcc`) is the ms left of a
drive's running request; it reads 0 until the game's coil service has sent a new request, so the runtime
counts its own shake's length from the request (cut to the setting, `text shake_setting_ms`). The port lines:

```
site shake                 0x00189a54 0xe92d40f0 0xe1a04000
site shake_stop            0x00189b08 0xe52de004 0xe24dd00c
site drive_left            0x003e8bcc 0xe3500000 0xe92d4038
value shake_adj            335
value shake_drive          7
text shake_max_ms          1000 1000 5000 5000
text shake_setting_ms      0 100 334 500 5000
text shake_jackpot         0:500:0
```

**Measured (emulator, stock Godzilla LE 1.16, muted, `PAD_COIL_PROBE=1`; `shake_test_mode.c`, then a mode file
and a blocks mode).** Every shake reached the board as `[coildrive] node 1 coil 0: pulse <power> for <ms>`:
500 ms at 0 as 51/255 for 500 ms; 3000 ms at 0 as 1000 ms (the hard ceiling); 200 ms at 2 as 31/255; the game's
jackpot shake as 51/255 for 500 ms; the multiball start's first steps 334 and 100 ms at 31/255 on time, the rest
dropped by `pm_shake_stop`; 5000 ms at 3 as 23/255, and `pm_end` one second in sent the game's OFF (cmd 4d,
4001 ms of it left); a shake asked for while one ran was refused; the 15 s a minute cap refused the next. (PAD-414's
limits; PAD-658 changed them - above - and its run is under "PAD-658" below.) A mode
file's `shake start 1500 2`, `shake shot game jackpot <left ramp>` and `shake end 1000 3` shook as it started,
on each left ramp, and as it ended - that one ran its 1000 ms after the END with no OFF. The setting read 4 on
the stock card; the game itself shook as a game started (334 ms at 0, then 2000-4000 ms at 3). Not yet
machine-tested (David's Premium has a shaker fitted).

**Spike 3 (PAD-2506).** `shaker_lines.py` reads the 64-bit programs too, by the same two names (AD_SHAKER_MOTOR and the
range error). `text shake_call drive` is the shape that takes no time from its caller (a kind and a level): a mode's shake
goes out by the framework's own coil call, at the one power the game uses, so only strength 0 is taken and `text
shake_max_ms` gives the other three as 0. Where that power is an operator setting that picks one of a few (`value
shake_power_adj`), `text shake_power_steps <p1 p2 ...>` lists them, the setting's 1 first.

**PAD-658 (emulator, stock Godzilla LE 1.16, `PAD_COIL_PROBE=1`, a blocks mode with 150 ms soft on every shot; run
`shake_proof_r1`).** 33 soft shakes in about 25 s, every one on the board as 23/255 for 150 ms (PAD-414 refused the
21st); the Building's 150 then its 800 ms medium in the same ms, the 800 the one sent (31/255 for 800: the longer
takes over through the game's own call); the game's 3 s rumble taking over the Right ramp's 150, and a Left ramp
inside it skipped (nothing on the board); the Big loop's multiball start taking over its 150 - the game's OFF, then
its five steps 50 ms later than its own times (317 ms in: 330, 100, 500, 1000, 5000 ms at 31/255) - and running out
after the mode's END in the same tick. segv 0, fatal 0.

**PAD-670: where the 30 s comes from (emulator, stock Godzilla LE 1.16 at its default SHAKER MOTOR Maximal Use,
real time, muted, `PAD_COIL_PROBE=1`; `tools/spike2_emu/coilduty.py` on the board's lines;
docs/plans/pad670_shaker_ceiling.md).** The game's call has no limit a minute and no rating for the motor is
published, so the game's own shaking is the measure: 6.7 min of hard unattended play (longplay.sh's shots, one ball
kept alive, until the game ended) ran the motor 42 s in all, **13.5 s in its busiest minute**, at most 5.1 s
unbroken, its long rumbles only at its softest power (23/255); Stern's own Cycling Coil Test gives it 1 s a pass.
30 s is that busiest minute twice over and never more on than off, and it now counts **the whole motor** - the
game's own shakes too, and what ran (the game's own stop cut three of six 5 s shakes of ours 3.5, 4.0 and 0.5 s
short, which the runtime had counted whole). The run: `shake_test_mode.c` asking 5000 ms at 3 every 5.5 s for 80 s
while the play went on. Main's runtime refused at "the modes have run the shaker for 30 s" while the board showed
ours at 22 s; this one refused exactly when the board's minute (26.2 s, the game's 3.2 s in it) plus the 5 s asked
for passed 30 s, shook at 24.8 s, and the motor's busiest minute stayed at 27.6 s. segv 0, fatal 0.
### Every other latest title with a shaker (PAD-474)

Every Spike 2 title but the two Home Editions has a SHAKER MOTOR device (coil 0 of the cabinet board; on most
models an optional kit, "included in LE editions" on many). The other titles' programs have the same ONE shake routine (`shaker_lines.py <game ELF> [--port <port>]` finds it
by the two things only it names, AD_SHAKER_MOTOR and the error text, and prints the port lines - on Godzilla LE 1.16
it finds PAD-414's own). It comes in three shapes, each ending in the same ONE timed command on drive 7 (coil 0 of
the cabinet board), so `text shake_call` tells the runtime how to call it:

- **`ms strength force`** (no line; Godzilla, Led Zeppelin, Rush, Avengers, Foo Fighters, Jaws, Jurassic Park, King
  Kong, Uncanny X-Men): Godzilla's, above - the strength picks the power from the game's table, `site shake_stop`
  is beside it. Iron Maiden's picks between two powers by a branch instead (strength 0: 51/255, any other 32).
- **`ms force`** (TMNT, The Mandalorian, The Munsters, Venom, Star Wars): the same at ONE power (51/255). Strength 0
  only. Dungeons & Dragons' routine takes the setting first; its own wrapper `shake(ms, force)`, which reads the
  setting and calls it, is the port's `site shake`.
- **`drive`** (Aerosmith, Guardians of the Galaxy, Elvira, Sword of Rage, Batman 66, The Beatles, Deadpool, James
  Bond, John Wick, Metallica, Stranger Things): `shake(kind, min level)` - it shakes only
  with the operator's setting (0..3) at least the call's level, for the kind's own time, at one power. It takes no
  time, so the runtime sends a mode's shake the way that call sends its own: the setting not 0, the drive not running
  a longer one, then `coil_fire(drive, value shake_power, ms)`. A mode's shake runs at any setting but 0 (the
  game's most important shakes' level). Metallica's drives at the operator's own SHAKER MOTOR POWER (adjustment 315,
  3..51): `value shake_power_adj` names it and the runtime reads it at each shake, as the call does.

Without a `site shake_stop` the stop is the game's OFF, the all-zero `coil_fire` its own stop sends. `text
shake_max_ms` is the longest constant the game's own calls pass at each strength (0: one it never uses), and its own
shakes are named by length - `tap`, `short`, `medium`, `long`, `rumble`: in each band the one it calls most. Godzilla
Pro 1.16's routine is the LE's instruction for instruction, so it has the LE's lines and named shakes.

| Build | `site shake` | `shake_call` | Power /255 | Setting (ms) | Longest per strength | The game's own shakes (ms) |
|---|---|---|---|---|---|---|
| Aerosmith 1.16 | `0x000e9be8` | kind level (drive) | 32 | 0/1024/1024/1024 | 1024 | short 200, medium 384, long 1024 |
| Aerosmith LE 1.16 | `0x000e9ae0` | kind level (drive) | 32 | 0/1024/1024/1024 | 1024 | short 200, medium 384, long 1024 |
| Avengers: Infinity Quest LE 1.10 | `0x001339d0` | ms strength force | 51/23 | 0/100/334/500/4000 | 500/3000 | short 200, medium 500, rumble 3000 |
| Avengers: Infinity Quest Pro 1.10 | `0x0013277c` | ms strength force | 51/23 | 0/100/334/500/4000 | 500/3000 | short 200, medium 500, rumble 3000 |
| Batman 66 1.14 | `0x001b196c` | kind level (drive) | 42 | 0/1024/1024/1024 | 1024 | short 200, medium 384, long 1024 |
| Deadpool LE 1.16 | `0x0012e280` | kind level (drive) | 42 | 0/1024/1024/1024 | 1024 | short 200, medium 384, long 1024 |
| Deadpool Pro 1.16 | `0x0012daf8` | kind level (drive) | 42 | 0/1024/1024/1024 | 1024 | short 200, medium 384, long 1024 |
| Dungeons & Dragons LE 1.10 | `0x001c74e0` | ms force | 51 | 0/334/484/1536/2048 | 484 | tap 80, short 200, medium 484 |
| Dungeons & Dragons Pro 1.10 | `0x001c3180` | ms force | 51 | 0/334/484/1536/2048 | 484 | tap 80, short 200, medium 484 |
| Elvira 1.13 | `0x00145c68` | kind level (drive) | 42 | 0/1024/1024/1024 | 1024 | short 200, medium 384, long 1024 |
| Foo Fighters LE 1.04 | `0x00129910` | ms strength force | 51/31/23 | 0/100/334/500/5000 | 334/1200/3000 | tap 100, short 200, medium 334, long 1334, rumble 1666 |
| Foo Fighters Pro 1.04 | `0x001280c0` | ms strength force | 51/31/23 | 0/100/334/500/5000 | 334/1200/3000 | tap 100, short 200, medium 334, long 1334, rumble 1666 |
| Godzilla Pro 1.16 | `0x00185e9c` | ms strength force | 51/36/31/23 | 0/100/334/500/5000 | 1000/1000/5000/5000 | hit 200, big_hit 334, jackpot 500, rumble 3000, multiball_start 334+100+500+1000+5000 |
| Guardians of the Galaxy 1.15 | `0x000f7414` | kind level (drive) | 32 | 0/1024/1024/1024 | 1024 | short 200, medium 384, long 1024 |
| Guardians of the Galaxy LE 1.15 | `0x000f7644` | kind level (drive) | 32 | 0/1024/1024/1024 | 1024 | short 200, medium 384, long 1024 |
| Iron Maiden LE 1.18 | `0x000f06a4` | ms strength force | 51/32 | 0/334/500/2000/4000 | 500/4000 | tap 100, short 200, medium 334, rumble 2000 |
| Iron Maiden Pro 1.18 | `0x000eddd4` | ms strength force | 51/32 | 0/334/500/2000/4000 | 500/4000 | tap 100, short 200, medium 334, rumble 2000 |
| James Bond 007 LE 1.06 | `0x00187fc8` | kind level (drive) | 32 | 0/2816/2816/2816 | 1024 | short 200, medium 384, long 1024 |
| James Bond 007 Pro 1.06 | `0x001867d8` | kind level (drive) | 32 | 0/2816/2816/2816 | 1024 | short 200, medium 384, long 1024 |
| Jaws LE 1.02 | `0x0023b390` | ms strength force | 51/36/31/23 | 0/100/334/500/5000 | 500/100/334/100 | tap 100, short 200, medium 500 |
| Jaws Pro 1.02 | `0x0023acdc` | ms strength force | 51/36/31/23 | 0/100/334/500/5000 | 500/100/334/100 | tap 100, short 200, medium 500 |
| John Wick LE 1.02 | `0x0010fb60` | kind level (drive) | 42 | 0/1024/1024/1024 | 1024 | tap 100, short 200, medium 384, long 1024 |
| John Wick Pro 1.02 | `0x0010f288` | kind level (drive) | 42 | 0/1024/1024/1024 | 1024 | tap 100, short 200, medium 384, long 1024 |
| Jurassic Park LE 1.16 | `0x001c49c4` | ms strength force | 51/31/23 | 0/100/334/500/4000 | 500/4000/2000 | tap 100, short 200, medium 334, rumble 2000 |
| Jurassic Park Pro 1.16 | `0x001c2420` | ms strength force | 51/31/23 | 0/100/334/500/4000 | 500/4000/2000 | tap 100, short 200, medium 334, rumble 2000 |
| King Kong LE 0.97 | `0x00264f04` | ms strength force | 51/31/23 | 0/100/334/500/5000 | 500/1500/200 | tap 100, short 200, medium 334, long 1500 |
| King Kong Pro 0.97 | `0x00263ab4` | ms strength force | 51/31/23 | 0/100/334/500/5000 | 500/1500/200 | tap 100, short 200, medium 334, long 1500 |
| Led Zeppelin LE 1.22 | `0x000d35c0` | ms strength force | 42/31 | 0/100/334/500/4000 | 1000/1500 | tap 100, short 200, medium 334, long 1500 |
| Led Zeppelin Pro 1.22 | `0x000d07a4` | ms strength force | 42/31 | 0/100/334/500/4000 | 1000/1500 | tap 100, short 200, medium 334, long 1500 |
| Metallica Remastered 1.04 | `0x0012bcac` | kind level (drive) | the operator's (adj. 315) | 0/1024/1024/1024 | 1024 | tap 128, short 256, medium 384, long 1024 |
| Rush LE 1.19 | `0x0013023c` | ms strength force | 42/31/23 | 0/100/334/500/4000 | 500/334/500 | tap 100, short 200, medium 500 |
| Rush Pro 1.19 | `0x0012f520` | ms strength force | 42/31/23 | 0/100/334/500/4000 | 500/334/500 | tap 100, short 200, medium 500 |
| Star Wars LE 1.31 | `0x000d6ebc` | ms force | 51 | 0/334/484/1024/2048 | 2048 | tap 80, short 200, medium 334, long 1024, rumble 2048 |
| Star Wars Pro 1.31 | `0x000d4f64` | ms force | 51 | 0/334/484/1024/2048 | 2048 | tap 80, short 200, medium 334, long 1024, rumble 2048 |
| Stranger Things 1.13 | `0x00126b04` | kind level (drive) | 32 | 0/2816/2816/2816 | 2816 | short 200, medium 384, long 1024, rumble 2816 |
| Stranger Things LE 1.13 | `0x00143b2c` | kind level (drive) | 32 | 0/2816/2816/2816 | 2816 | short 200, medium 384, long 1024, rumble 2816 |
| Sword of Rage LE 1.19 | `0x000b9968` | kind level (drive) | 42 | 0/2000/2000/2000 | 2000 | tap 80, short 200, medium 334, long 1024, rumble 2000 |
| Sword of Rage Pro 1.19 | `0x000b7448` | kind level (drive) | 42 | 0/2000/2000/2000 | 2000 | tap 80, short 200, medium 334, long 1024, rumble 2000 |
| TMNT LE 1.59 | `0x00141a24` | ms force | 51 | 0/200/334/1024/2048 | 1536 | tap 80, short 200, medium 484, long 1536 |
| TMNT Pro 1.59 | `0x00140144` | ms force | 51 | 0/200/334/1024/2048 | 1536 | tap 80, short 200, medium 484, long 1536 |
| The Beatles 1.29 | `0x0006b978` | kind level (drive) | 42 | 0/1024/1024/1024 | 1024 | short 200, medium 384, long 1024 |
| The Mandalorian LE 1.45 | `0x001a1c38` | ms force | 51 | 0/334/484/1536/2048 | 1024 | tap 80, short 200, medium 334, long 1024 |
| The Mandalorian Pro 1.45 | `0x001a1618` | ms force | 51 | 0/334/484/1536/2048 | 1024 | tap 80, short 200, medium 334, long 1024 |
| The Munsters LE 1.28 | `0x000d0550` | ms force | 51 | 0/334/484/1536/2048 | 1536 | tap 80, short 200, medium 334, long 1536 |
| The Munsters Pro 1.28 | `0x000ce360` | ms force | 51 | 0/334/484/1536/2048 | 1536 | tap 80, short 200, medium 334, long 1536 |
| Uncanny X-Men LE 0.98 | `0x00115708` | ms strength force | 51/36/31/23 | 0/100/334/500/5000 | 2500/334/1000/5000 | short 200, medium 334, long 1000, rumble 5000 |
| Uncanny X-Men Pro 0.98 | `0x00110788` | ms strength force | 51/36/31/23 | 0/100/334/500/5000 | 1000/334/1000/5000 | short 200, medium 334, long 1000, rumble 5000 |
| Venom LE 1.07 | `0x00196c48` | ms force | 51 | 0/334/484/1536/2048 | 1536 | tap 80, short 200, medium 484, long 1024 |
| Venom Pro 1.07 | `0x00192dec` | ms force | 51 | 0/334/484/1536/2048 | 1536 | tap 80, short 200, medium 484, long 1024 |

**Measured (emulator, PAD-474: every build above but D&D LE on its stock card, hidden, muted, `PAD_COIL_PROBE=1`,
the pinned runtime, through `rigbatch.sh`; D&D LE by PAD-713 once the rig started its game: start and end 51/255 480 ms on node 1 coil 0, as on the Pro).** A mode file with `shake start <its longest at 0> 0`, `shake shot game <its short
shake> <every shot>` and `shake end <600 ms or its longest> <its softest used strength>`: every runtime `shaker:` line
was followed on the board within ~20 ms by `[coildrive] node 1 coil 0` at the game's power for the time asked, cut
to the stock setting's longest (setting 2 on Elvira, 3 on most `drive` titles, 4 elsewhere; Metallica at its operator's
power, 40/255 by default; the
board counts in 10 ms ticks, so 1024 ms runs 1020 and 1536 runs 1530). Ending the mode mid-shake sent the OFF (the
game's own stop on Godzilla Pro, Led Zeppelin and Rush, the all-zero `coil_fire` elsewhere) with the rest of the
shake left; a hit played the game's own short shake (Godzilla Pro: its hit); the end shake ran out after the END
with no OFF. A hit the game itself shakes on refused the mode's ("one of the game's own shakes is running", Venom
Pro), as designed. Rush's longest shake is 500 ms, as long as the half second a trigger file takes, so its stop was
proven on a mode started by a hit. The shaker is coil 0 of node 1 (the cabinet board) on every one. Not yet
machine-tested on any of them.

## The game's own light shows (Godzilla Premium/LE, PAD-411)

David, after the first machine test of the shield: "i am not seeing any fancy playfield light shows when custom modes
start or end ... think like the 'destruction jackpot' mode or the 'tank multiball start'. can we add in some
sophisticated light shows like those for our custom modes?" A mode can now play one of the game's OWN playfield shows,
the way the game plays them:

```c
pm_game_show_named("Strobe burst");       /* at the start: one of the port's flashy shows */
...
pm_game_show_named("Blue fade");          /* at the end (in the first 2 s after pm_end): a subdued one */
if (pm_game_show_playing()) pm_game_show_stop();
```

A show is a process of the game's: its body makes a lamp group, plays its tables of light-language commands
({command, owner} records) through the game's player, sleeps through the show and stops every effect it started; an
exit hook it registers takes its lights away whenever the process ends. So the runtime plays one by starting that
body as a process of its own (`proc_create(value show_proc, site show_<n>, 0)`, an id the game never uses), and stops
one with the game's own kill by id (`site event_cancel`). Its timing, colours, layering and clean-up are the game's.

The limits are the runtime's: only the running mode, or one in the first 2 s after it ended (its ending's show); only
in a game; one at a time (a new one replaces one still playing); never longer than the port's `value show_secs_<n>`
(some of the game's shows run until stopped), 20 s at most; and none in the 3 s after a ball ends - the game stops
every process of its own as the ball ends, so an ending on a drain would lose its show at once (the second machine
test: KIRYU's and BIOLLANTE's endings on a drain). The kit's `kit_game_show(name, why)` plays one by name and says
so in mode.log; it returns 0 where the game has no such show (a Pro, another title, a ball ending), and the ten
Godzilla examples then play their own kit show instead.

**The port lines** (`ports/godzilla_le-1.16.port`, "PAD-411"): `value show_proc`, then a show a block -
`site show_<n>` (its body), `text show_name_<n>` (the name a mode asks for), `text show_kind_<n>` (`flashy` for a
start, `subdued` for an end, `accent` for a moment) and `value show_secs_<n>`. The process calls are `site
proc_create`, `site proc_exists` and `site event_cancel`, and the clean-up below needs `site lamp_free_owner`,
`value proc_exit_hooks` and `value proc_exit_slots`. PM_CAN_GAME_SHOWS says a port has them all.

**Each show hands its lights back as it ends (PAD-420).** A show the game starts itself is flagged as one in its
process record, and the game's process exit then frees the lamp groups the show made (the game's "free every lamp
group this process owns", `site lamp_free_owner`). A process the runtime starts is not flagged, so until PAD-420 every
show it played kept its lamp group after it ended; the game has a fixed pool of them, and in the emulator King Kong LE
0.97 ran out after 26 plays of one 2 s show (groups 22 -> 48), after which every show failed at once - and so would
every lamp group the game itself asked for. Now the runtime gives its show process an exit hook, as the game gives
its own processes theirs: a free {fn, arg} slot of the record (`value proc_exit_hooks` is the slots' offset - 0xd0,
0xe0, 0xf0 or 0x120 by framework - and `value proc_exit_slots` how many, 4 on every build), which the game's exit runs
as the show ends or is stopped, before the record is reused; it calls `lamp_free_owner` on the record. A port without
these lines plays no shows.

| Show | Kind | Length | What it is (measured) |
|---|---|---|---|
| Strobe burst | flashy | 6 s | process 312: orange-red strobe bursts over the whole playfield every ~0.6 s; 56 light channels, 41 at once |
| Strobe storm | flashy | 16 s | process 213: a white strobe over a big light set and green sweeps; 86 channels, 63 at once |
| Insert chase | flashy | 6 s (runs until stopped) | process 315: the shot inserts in runs chasing up the ramps and lanes; 161 channels, 88 at once |
| Playfield wave | flashy | 10 s | process 299 (the game's other light path: nothing at the light runner): waves over the whole playfield; 146 channels |
| Blue fade | subdued | 6 s | process 300: a slow blue fade; 103 channels |
| Colour fade | subdued | 6 s | process 301: blue, yellow and red fading |
| Red and blue fade | subdued | 6 s | process 302 |
| Ember fade | subdued | 6 s | process 304: dim reds and oranges |
| Colour sweep | accent | 2 s | the attract director's: 18 sweeps at once, 41 channels for 1.3 s - too short for a start |
| Cyan flick | accent | 1 s | process 330: a 0.6 s flick on one light set |

**How they were found and measured.** The light runner (`site light_run`, a branch to 0x1c6fc8) was hooked to record
every command; the game's show processes are in its process registry (0x72bc40, 347 entries of {entry, priority,
flags}); each candidate was played from a mode by `show_reel_mode.c` (each Action button press plays the next) and
what it did to the playfield measured at the shim's LED view, sampled every 20 ms with the game's own lamps in the
4 s before it taken out (how many light channels it moved, the most at once, for how long). Two machine tests on
David's Premium: the first played every start and end show; the second showed the 2 s Colour sweep went unnoticed
and the endings on a drain were cut, which gave the bigger starts and the ball-end rule above.

**Every other build (PAD-420).** The other latest builds' ports name up to twelve shows each (six for a start, four
fades for an end, two accents, as many as the game has), in a block headed "PAD-420: the game's own light shows";
the Modes tab's "Which games" table marks them *light shows*. Each build's show-process candidates (bodies from its
process registry that light lamps) were played one by one in the emulator through `pm_game_show`, with two recorders
in a scratch runtime: the lamp groups the show process owned (every build; the older framework lights its shows
through lamp groups alone) and, on Godzilla 1.16, Jaws 1.02 and King Kong 0.97, the light runner's commands. Each is
named from what it did - its colours (the RGB inserts its groups lit, or the commands' colours), toggling (a strobe),
in-between levels (a fade), lights coming on in turn (a chase), how many lights next to the build's biggest show
(wide / small) - and how long it ran; a show still going after the scan's wait runs until stopped and is offered for
8 s. Never offered: one whose direct calls reach the game's sound, callout, score, award, clip, coil, multiball or
event calls; one the game crashed during or after; one lighting fewer than 6 lights. A Pro offers its LE's shows by
the LE's names where they are the same show (the same commands, or 75% or more of the same lights for as long), and
Godzilla Pro eight of the Premium/LE's by PAD-411's names, so a mode moves between models with its shows. Tested in
the emulator so far.

**From the Modes tab (PAD-418).** A form mode picks a show for its start and one for its end on its Lights page ("The
game's light shows": the port's shows by name, grouped flashy / subdued / accent; none by default). They are written
as the mode file's `show_start <name>` and `show_end <name>`, which `mode_file.c` plays through `pm_game_show_named`
as the mode starts (after its start clip) and as it ends (after `pm_end`, inside the ending's 2 s) - never when it
ended because the ball drained. A blocks mode has "Play the game's light show" (Show and sound), a name picked from
the port's, in any script; its C calls `pm_game_show_named` through a `game_show(name)` helper, so the runtime's
limits above still hold (a show in When the ball drains, or in a script for while the mode is not running, plays
nothing, and the blocks' notes say so). Where the port names no shows (a Pro, every other title) the form's section and
the block are greyed with the reason (`mode_project._shows_cannot`); a name the title does not have is refused on the
Lights page; Port to... the Pro leaves both out (kept with the Premium/LE's shots for the way back:
`MODEL_FIELDS`), and a mode taken to another game drops a show that game does not name.

**A show the game starts by a call, and a show on each hit (PAD-642).** A James Bond 007 LE owner: "Every time a lit
insert is hit in a mode in James Bond LE there is a lightshow that quickly alternates inserts and GI in a 1.5-2 second
show. Would like to see this lightshow as an option in custom modes so those could be consistent." That flash has no
body of its own to play. Every mode of the game's answers its lit shot with its show 464 (LE 1.06; body 0x139448),
which calls 0x19e534(colour); that starts two shows through the game's own show starter (`site show_start`, numbers
into its table 0x7c46b8): 450, the GI (body 0x19d51c), and 448, the inserts (body 0x1bea60 - the Wide slow fade
above, which a fresh process plays 25 times over: 11.7 s), each told the colour (+0xc0, an index into the game's
palette 0x62f6d4) and 3 repeats (+0xc8). The game's own table of them (0x61f3a4) uses colours 1-10, 2 s each (1.5 s
for purple). Pro 1.06 is the same code: 0x19cd44, shows 448 and 446. So a port may name a show by that call:

```
site show_stop_number     0x002fce04 ...   # the game's "stop every show with this number"
site show_13              0x0019e534 ...   # the call (not a process body)
value show_call_13        2                # ... made with this argument (here the colour: red)
text show_numbers_13      450 448          # the game's shows it starts, stopped by show_stop_number
text show_name_13         Lit shot flash red
```

`pm_game_show` makes the call instead of starting a process, with every limit above (only the running mode, in a
game, one at a time, not while the ball ends); `pm_game_show_playing` is 1 for its `show_secs`; `pm_game_show_stop`
(or a new show) stops the game's shows by those numbers. The shows it starts are the game's own processes, flagged as
shows, so the game's exit frees their lights. Bond LE and Pro 1.06 name ten: Lit shot flash white, red, green, blue,
cyan, magenta, purple, yellow, orange and dark orange (the game's colours 1-10). The 60th Anniversary LE's program (another
framework) has no such call - nothing starts two shows with a colour and a repeat count - so it names none.

A form mode plays one on each hit of a shot that scores too (`show_hit <name>`, Lights > The game's light shows > When
a shot is hit), in place of the shot's white flash (PAD-415), as the game's own modes answer a lit shot; a blocks mode
puts "Play the game's light show" in a "When a shot is hit" script.

**Any show the game's own modes play, by the game's number (PAD-1476).** DoomWalrus666 (Godzilla): "I would like to
select from an existing game light show to add to a custom mode or my Co-op teams intro video." The ports' named shows
are a dozen generic ones; the shows the game's OWN modes start are read off the program per mode (PAD-1475,
`clip_shows.ShowReading.modes`: Godzilla LE 1.16's Hedorah starts 211 and 210, Mechagodzilla Multiball 259 and 263).
Every port now carries what plays any of them:

```
site show_start           0x001f34d4 ...   # show_start(n) -> the show's record, or 0
site show_stop_number     0x003f3bd8 ...   # (n): every show numbered n ends
value show_count          361              # the table's rows; a number at or past it is the game's own error
```

The game's starter looks n up in its 12-byte table and starts that row's body as a show process of its own, flagged as
a show (0x20 at +2) and numbered n (+0x96); a show of a higher priority playing makes it refuse (0). Its "stop every
show with this number" walks the same running-show list and ends each one whose number matches. It has no name in any
program, so `clip_shows.locate_stopper` finds it off the starter: a function that loads the list's head the starter
loads, compares each record's +0x96 (`ldrh` then `cmp`) and makes two calls or more to end it (the process fork beside
it reads +0x96 only to copy it). One function fits on each of 82 Spike 2 builds, James Bond LE/Pro 1.06's the two
PAD-642 named by hand; `tools/spike2_emu/modes/port_show_numbers.py <folder of programs>` wrote the lines into all 69
ports.

`pm_game_show_number(n)` (or `pm_game_show_named("#211")`, so a mode file's `show_start #211` needs nothing new) plays
one with every limit of `pm_game_show`: the running mode, in a game, one at a time, not while the ball ends, 20 s at
most; `pm_game_show_stop` ends it through the stopper. `pm_game_show_numbers()` is the table's size (0: not on this
build). The co-op intro plays one too (coop.cfg `intro_show <n>`): started with the intro, on either of its paths (the
game's own intro screen or a full-screen clip), stopped when it ends, is skipped or the game ends, or after the
intro's own length.

**From the Modes tab.** Lights > The game's light shows (start, end, a hit), a blocks mode's "Play the game's light
show" and the Co-op characters dialog's "Light show with it" (under Intro video) list them under the mode that plays
each one ("From Hedorah"; one several modes start under "From Started by several of its modes"), once the card is read
(the How it works worker, `CardClips`), and only when the card is the build of the title shown. A number is that
build's alone, so Port to... another build drops it; a named show still moves. A show whose number the game works out
while it plays is not listed (PAD-1475's note).

**Spike 3 (PAD-2506).** `show_lines64.py <game program> --port <port>` reads the same lines off a 64-bit program, from
`site show_start`'s own instructions: `value show_count` (the count it compares a number with) and `site
show_stop_number` (the game's own "stop every show with this number", which the runtime calls instead of a stopper by
record). A few numbers stop the game when played outside the mode they belong to; the reel (every number once on the
emulator) finds them, and `text show_hangs <n ...>` in the port makes the runtime refuse those.

## The game's own mini-wizards (PAD-436)

James Bond LE 1.06 has four mini-wizards, each with its insert on the Right ramp: Chaos at Crab Key (Dr. No, insert
DR. NO), Ahoy Mr. Bond (From Russia With Love, insert ROSA KLEBB), Goldfinger's Jackpot (Goldfinger, insert
GOLDFINGER) and Duel on the Disco Volante (Thunderball, insert LARGO). You Only Live Twice and Diamonds Are Forever
have none. The game lights them when one kind of part (every henchman, every villain, every Q Branch mode, every
gadget) is collected in all six films; a Bond owner asked for the films themselves to hand them out ("a mini wizard
mode for each movie"), with the existing shots, lights and screens, and modes of his own for the two films without
one. With PAD-428's film events that is a mode that IS the game's mini-wizard:

```c
pm_game_wizard_named("Ahoy Mr. Bond", PM_WIZARD_START);   /* or pm_game_wizard(2, PM_WIZARD_LIGHT) */
```

**How the game keeps them** (read from the game program; addresses are LE 1.06's):

- The table `0x625da0` (`data wizard_table`, 4 entries of `value wizard_entry` 0x20 bytes): its index, its bit
  (1 << index), its insert (lamps 34, 35, 36, 43), its start (0x92bd8, 0x20530, 0xbd4dc, 0x7e0b0), a running query.
- Each player's words at `0x81c3f4` (`data wizard_state`): `[p - 1]` the selected one, `+0x10 + 4(p - 1)` the lit
  mask, `+0x20 + 4(p - 1)` the played mask.
- Lighting (`0x110cac`, from the collect `0x1d0918` when a part's film count reaches 6, once per kind a game): a
  random one not played, the next unplayed from there selected, lit = every one not played, and the lamps' refresh
  byte `0x8268bc` (`data lamps_dirty`) set.
- The Right ramp's handler (`0x1aee8c`, shot 7) calls `0x110d98` (`site wizard_start`) when one is lit and nothing of
  the game's is in its way (`0x110c10`: a lit mask, then `0x110b90`'s checks: no other mini-wizard running, and none
  of the game's other big modes). It starts the selected one through its entry, sets lit to 0 and ORs its bit into
  played. 1 = started, 0 = not. Another shot cycles the selection among the lit ones (`0x110c38`).

**What `pm_game_wizard(n, how)` does.** Exactly the game's lighting, for one: the player's selected word = n - 1,
the bit ORed into the lit mask, the refresh byte set. `PM_WIZARD_LIGHT` stops there, and the game's own start shot
starts it. `PM_WIZARD_START` then calls the game's start (`wizard_start`), so the game's own check decides: started
(`PM_WIZARD_STARTED`), or left lit (`PM_WIZARD_LIT`) when one of its modes is in the way. Any mode may call it, running
or not, in a game (the tick thread is the game's own logic thread, as the Right ramp's handler). One the player has
played this game plays again. The game's own lighting carries on for the ones no mode hands out; one a mode hands
out it no longer lights (PAD-457, below - first written as IN ADDITION, as PAD-436 asked).

**The one handed over is the one that starts (PAD-457).** A Bond owner set each film to start its mini-wizard,
finished From Russia With Love, saw the Right ramp's inserts cycle as the game's own do, and the ramp started Duel on
the Disco Volante. Two things in the game's program did it. Its own lighting (`0x110cac`) lights EVERY one not
played and its selection shots (`0x110c38`, from three switch handlers) cycle among the lit ones, so lighting ours
beside the game's left the choice open. And its check (`0x110b90`) counts the henchman, villain and Q Branch modes
as in the way (`0x1360d4`, `0x15f410`, `0x19ea7c`: the same modules call the collect `0x1d0918`), so a film's last
part, collected as one of those modes is won, arrives while that mode still runs: `start` was lit instead, for
good. Now, per player, the runtime keeps a list of the ones handed over and not started:

- The first is the only one lit and the one selected, checked every tick. What the game lit itself meanwhile is
  owed (`[pad] game wizard 2 (Ahoy Mr. Bond): the game lit 0xd for player 1 as well - those wait until this one
  has started`) and lit again once it has started, so the game's own award is not lost.
- It has started when its lit mask goes to 0 (only the game's start unlights them all; its lighting always lights
  one) or, lit otherwise, when its running query (the entry's fifth word) answers. Then the next one handed over
  is lit, or the owed ones.
- A `start` the game would not start yet calls the game's start again, 250 ms apart, while that player's ball lasts
  and no mode of ours holds the game's modes off (calling it when not ready writes nothing: `0x110d98` returns at
  its check). If the ball ends first it stays lit for the start shot.
- A new game (`event game_start`, or the game's player set-up: selected -1, lit and played 0) drops the list.

`wizards_arm` now also checks each entry's running query is in the game's code.

Proven in the emulator (2026-10-08, rig 3, the stock James Bond LE 1.06 card, muted), `starts_on event film_frwl` +
`game_wizard start Ahoy Mr. Bond`, PAD-428's instrument calling the game's collect: a henchman in the five other
films, then From Russia With Love's other three parts, then game flag 139 (Victory Laps active, one of the game's own
"in the way" checks) set to stand in for the mode that awards the last part, then its henchman. That collect made the
game light all four itself (lit 0xf) and completed the film. With main's runtime: Ahoy selected, refused, lit 0xf;
flag cleared, one call of the game's selection cycle moved to Goldfinger's Jackpot, and the Right ramp started
Goldfinger's Jackpot (the report). With this runtime: lit 0x2 selected 1, the cycle stayed on it, and 134-184 ms after
the flag cleared the runtime's retry started Ahoy Mr. Bond (running query 1, played 0x2) with the game's own 0xd lit
again; the cycle and the Right ramp then started nothing else. Two of three runs: the rig's video host stalled on
Ahoy's intro clip under other rigs' load ("prepare waited 3261 ms for the host", then "host did not answer"; once long
enough for the game's dispatch watchdog); a control with main's runtime, the game's own Right ramp starting Ahoy, logged
the same "host did not answer", and the third run played the boat-chase intro clean.

**A mini-wizard a mode hands out is that mode's (PAD-457, the owner's next report).** With every film handing
out its own, the owner played Duel on the Disco Volante off Thunderball, then won another mode, and the Right ramp
was lit for the next one with no film done. The game's lighting (`0x110cac`) is called from the collect each time a
part's six-film count is 6 - for a henchman, villain or gadget not once but at EVERY more of that part (only Q Branch
has a once flag, `0xae`) - and lights every one not played. And the runtime gave back what the game had lit itself
once a hand-over started. Now:

- `pm_game_wizard_claim(n)` / `pm_game_wizard_claim_named(name)`: this card's modes hand n out. A mode file with
  `game_wizard` claims its one as it loads; a blocks mode claims each one its blocks name in its `on_init`.
- The port's `site wizard_light 0x00110cac 0xe30a09ac 0xe3a01004` is hooked with a veto at the arm. Nothing
  claimed: it runs as it always has. When it would light a claimed one for the player up, it is refused and our copy
  lights only the unclaimed ones not played (one of them selected): `[pad] game wizards: the game would light 0x7 for
  player 1 - 0x7 of them only this card's modes hand out: left unlit`.
- Nothing claimed is owed or given back after a hand-over starts; unclaimed ones are, as before.
- A blocks mode's C is written when its blocks are saved, so one saved by an older app had no claims: Write and Try
  it translate every blocks mode again first when its blocks now make different C (`block_modes.refresh`), leaving
  the blocks as they are.

Proven in the emulator (2026-10-08, rig 4, the stock James Bond LE 1.06 card, muted): a blocks mode handing each of
the four films' mini-wizards out (Light it) on its film event, PAD-428's instrument calling the game's collect - a
henchman in five films, Thunderball's other three parts, then its henchman (that part now in all six films, and the
film done), the Right ramp, then one more henchman. With main's runtime (v1.151.0) and the C main's translator writes:
the game lit 0xf, Duel on the Disco Volante was pinned and started, and the runtime lit 0x7 again for player 1 the
moment it started; the next henchman lit them again. With this runtime and the claiming C: four claims as the mode
loaded, `the game would light 0xf ... left unlit` at Thunderball's last part, Disco Volante alone lit (0x8), started
off the ramp (played 0x8, its intro on the glass), lit 0 after it, and `the game would light 0x7 ... left unlit` at
the next henchman - nothing lit. No abort in either run.

**With a mode of yours that holds the game's modes off.** Ahoy Mr. Bond's start (`block_start_6`) is one a mode of
yours may refuse (PAD-363). The game's start code goes on after a refused start as if it began: it unlights them all
and marks it played, so the player would lose it. When the veto refuses a mini-wizard's start, the runtime keeps the
player's three words as they were and puts them back on the next tick (`[pad] game wizard 2 (Ahoy Mr. Bond): its
start was refused while ... runs - kept lit`), so the Right ramp starts it once your mode ends. And while a mode of
yours holds the game's modes off, `PM_WIZARD_START` lights instead of starting, and starts it once that mode ends
(that ball).

**The port lines** (`james_bond_le-1.06.port`). `wizards_arm` checks each table entry against the build (its index,
its bit, a start in the game's code) before it offers any (`PM_CAN_GAME_WIZARDS`, logged `[pad] game wizards: 4 of
the game's mini-wizards a mode may light or start`):

```
site  wizard_start   0x00110d98 0xe92d4070 0xeb055daa
data  wizard_state   0x0081c3f4
data  wizard_table   0x00625da0
data  lamps_dirty    0x008268bc
value wizard_entry   0x20
text  wizard_name_1  Chaos at Crab Key          # ... _2 Ahoy Mr. Bond, _3 Goldfinger's Jackpot,
text  wizard_film_1  Dr. No                     # _4 Duel on the Disco Volante, with their films
text  wizard_shot    Right ramp
```

**From a mode file** (`game_wizard light|start <name>`): the mode IS the game's mini-wizard. When it would start - its
shot, an event (`starts_on event film_frwl`), shots in order - with `starts`, `cooldown`, `trigger_also` and `after`
holding as for any mode, `mode_file.c` hands it over through `pm_game_wizard_named` and runs nothing of its own: no
clock, screen, lights, sounds or points (a file with the key needs no `seconds`). The start counts as a run that
ended at once. A refused hand-over (no game, a name the game does not have) keeps its trigger count.

```
name           FRWL WIZARD
starts_on      event film_frwl
starts         once_per_game
game_wizard    start Ahoy Mr. Bond
```

**From the Modes tab.** The Mode page's last section, "The game's mini-wizard": Hand the player (nothing: this mode
runs) or one of the four by name and film, and Light it (the Right ramp starts it) or Start it at once. With one
picked the Mode page keeps only what a hand-over uses (its name, Starts on, the mini-wizard, How often it can start)
and the other four pages say they are not used; the file written is the lines above (`mode_project.wizard_cfg`).
Blocks: "The game's mini-wizard" (Mode), Light or Start and a name; in a When the game does something script it is
a mini-wizard for that event whether the mode runs or not. Greyed with the reason on every title whose port names no
mini-wizards (`mode_project._wizards_cannot`), and only on a build in `WIZARDS_PROVEN`.

**What is proven.** In the emulator (2026-10-07, rig 2, the stock James Bond LE 1.06 card from D:, muted), with
PAD-428's instrument calling the game's own collect for a film's parts and one of ours logging the player's words and
each mini-wizard's running query twice a second:

- `starts_on event film_frwl` + `game_wizard start Ahoy Mr. Bond`: the fourth part of From Russia With Love fired the
  event, and the runtime's start returned 1 in the same millisecond (`[pad] game wizard 2 (Ahoy Mr. Bond): the game
  started it (its own start)`). The player's words went to selected 1, lit 0, played 0x2, Ahoy's running query to 1,
  game flags 85 and 86 up, and the game's own AHOY MR. BOND intro (the boat chase) was on the glass.
- `starts_on event film_goldfinger` + `game_wizard light Goldfinger's Jackpot`, while Ahoy ran: selected 2, lit 0x4,
  played still 0x2, and the game's own check said not ready (one running), so it waited lit.
- A second game: a plain mode of ours (BLOCKER, holding every one of the game's modes off) started by its trigger
  file, then `game_wizard light Ahoy Mr. Bond` on the film (selected 1, lit 0x2, ready). The Right ramp's switches
  (Right ramp enter, then exit) made the game call its start; the veto refused Ahoy's (`block: the game's mode 6 (Ahoy
  Mr Bond Wizard Mode) did not start - BLOCKER is running`), and on the next tick the runtime put the words back
  (`kept lit for player 1 (lit 0x2, played 0x0)`). With BLOCKER ended, the next Right ramp started it: lit 0, played
  0x2, running 1, flags 85 86, its intro on the glass.

Not measured: a mini-wizard handed over to player 2-4 (the words are per player, read the same way); the Right ramp
starting Chaos at Crab Key, Goldfinger's Jackpot or Duel on the Disco Volante (their starts come from the same table and
the same call); a machine. Bond LE 1.06's own boot crashed at times on the rig that day (a null scene resource at
0xaa470, then its dispatch watchdog) with no mode object at all, while other rigs loaded the disk: a boot that got to
attract ran clean.

**James Bond Pro 1.06 (PAD-473).** The Pro's program carries the LE's mini-wizard code, 0xfcc lower: the same table
(`0x621d38`, the same four entries, inserts and Ahoy's start `0x20530`), the start `0x10fdcc` (called from the Right
ramp's handler `0x1ad998`), the lighting `0x10fce0` (from the collect, twice), the player's words `0x81dc34` and the
refresh byte `0x869ab8`, each read off the same instructions as the LE's. Proven in the emulator (2026-10-09, rig 1,
the stock Pro card, hidden, muted): `game_wizard light Goldfinger's Jackpot` lit it (selected 2, lit 0x4, the game's
ready check 1), the Right ramp's switches started it (played 0x4, its running query 1, GOLDFINGER'S JACKPOT on the
glass), and `game_wizard start Ahoy Mr. Bond` while it ran left Ahoy lit for the ramp (the game's own check: one is
running). No abort.

**Not done.** The game's own lighting by parts was left as it is: stopping it ("instead of", PAD-428's first ask)
would hold off `0x110cac`'s two calls in the collect, a separate choice.

**The game's own check, for a mode of yours lit at the Right ramp (PAD-503).** A Bond owner lit modes of their own at
the Right ramp for the two films with none (a blocks mode's Light the mode at). The game's start of one of its own
(`0x110d98`) first asks `0x110b90`: none of the four running, no henchman, villain or Q Branch mode (`0x15f410`,
`0x1360d4`, `0x19ea7c`), nothing at `0x9f4e0` or `0xdbf70`, no Victory Laps; 1 = clear. The port's flags show none of
the henchman and villain modes, so the owner's Right ramp in the middle of Mr Osato started their mode. The port names
the check (`site wizard_way 0x00110b90 0xe92d4038 0xebfe3a51`; the Pro's `0x0010fbc4`, the same code 0xfcc lower) and
`pm_game_wizard_way()` answers it: 1 clear, 0 in the way, -1 no game or no check. A blocks mode's lit shot waits on it
whatever the mode says about the game's modes, and a Start the mode that gives way or holds the game's modes off waits
on it as on the game's flagged modes. Measured in the emulator (stock card): 1 through plain play, 0 from the game's own
start of Mr Osato (`0x123f84`) on, and with game flag 139 set. Its light waits on it too (PAD-556): while it is 0 only
the insert held solid (the film's) shows, and the shot's lights and the villain chase come once it is 1, as the game's own
wait to cycle their villains until the mode that won the film's last part is over.

**A lit mode claims its shot (PAD-503, the owner on v1.169.3).** Waiting was not enough: the Right ramp is where Bond
starts its henchman and villain modes (on the rig the first ramp of a fresh game started one, the check's `0x1360d4`
part 1), and the game handles a switch before the modes hear of it - the switch hooks only count a hit, the tick hands
it on - so every ramp started the game's next one and the owner's mode found it running. `pm_lit_claim(shots)`, renewed
every tick while the mode would start there now (the player up's, nothing of its own or the game's in its way; a claim
not renewed for 250 ms is gone): a hit on a claimed switch, seen by the switch hook as the drain hands it to the game,
holds off the game's mode starts the port's `block_start` lines hook while the game handles that switch (400 ms at
most; one of our modes beginning ends it). A refused mini-wizard of the game's stays lit (`wizard_refused`); a refused
henchman or villain is simply not started and waits for a later shot. Shots from switches only. Proven in the emulator
(stock card, a blocks mode lit at Right ramp exit opto): `[pad] lit: the game's mode 24 (Fiona Volpe) did not start -
switch 48 is YOLT WIZARD's lit shot`, then `START (its lit shot)` 16 ms later, the game's check still clear.

## The game's own mini-wizards on the other titles (PAD-473)

Every latest build but James Bond's was greyed "The app has not found X's own mini-wizards". PAD-473 read each game's
own modes and its rulesheet (`docs/plans/pad473_mini_wizards.md`): three games have none of their own - The Munsters
(Munster Madness is its final wizard), the Star Wars Home Edition (Jedi Multiball) and James Bond 60th (007 Mode) - and
the Modes tab leaves the section out on them (`mode_project.NO_GAME_WIZARDS`), as it does a machine part a machine
lacks. Every other game has some.

**The C++ titles: the mode route.** Bond keeps its mini-wizards in a table of its own; the C++ titles (`cmode` /
`crule` classes: Godzilla, King Kong, Iron Maiden, Jaws, Star Wars, TMNT, ...) do not, but they all start one of their
modes the same way: a rule of the game's calls the mode object's START virtual with only the object (TMNT 1.59:
`getter(0x18)->v[39]()`, `value stock_slot_start`), and the mode's ACTIVE virtual (`value stock_slot_active`, the one
`stack no` asks) says it runs. So the port names each mini-wizard's object, and the runtime starts it the game's way:

```
data  wizard_obj_1    0x007b5e78   # cmode_monster_zero (Godzilla Premium/LE 1.16)
text  wizard_name_1   Monster Zero
text  wizard_film_1   Godzilla Multiball's Super Jackpot      # what earns it, shown beside the name
data  wizard_ready_1  0x...        # optional: the game's own mode that lights it for a start shot
text  wizard_shot     Left ramp    # with a ready mode: the shot that starts a lit one
```

- `pm_game_wizard(n, PM_WIZARD_START)` calls the object's START once nothing of the game's is in its way: none of its
  own modes running but its base play (the walk `stack no` uses; a mini-wizard's own ready mode is not in its way),
  and no mode of yours holding the game's modes off. Until then it waits, tried every 250 ms while that ball lasts:
  `[pad] game wizard 2 (Terror of Mechagodzilla): a multiball (cmode_planet_x_multiball) is in its way - started the
  moment nothing is, this ball`. Several handed over start in order, never on top of each other. If the ball ends
  first, it is lit (its ready mode) where the game has one, and dropped where it has none.
- `PM_WIZARD_LIGHT` starts its ready mode (Star Wars' `clightsaber_duel_ready`, TMNT's `cteam_up_ready`): lit, and the
  game's own start shot starts it. One the game lights for no start shot of its own is started instead (the Modes tab
  offers only Start for it, and the file says `start`).
- The game's own way to them is left as it is: its rules still light and start them too (no claim: Bond's lighting
  veto has no counterpart here).
- `value wizard_slot_enable <slot>`: where a mode's START returns at once unless the game's rules enabled it for the
  player first (Foo Fighters 1.04: START asks v[46], which reads the player's byte at the object's +0x83; v[42] sets
  it, v[43] clears it), the runtime calls that ENABLE virtual just before the START.
- The objects are the game's static ones: their vtables are written by the game's own constructors, which have not
  run when the runtime arms, so the arm checks the port's two slot values and that each object is in the game's
  memory, and every hand-over checks the object's vtable and both slots' functions in the game's code before it calls
  anything (`[pad] game wizard 1 (...): not handed over - its mode object (0x...) is not one of this build's`).

The lines are written from each build's own mode objects (`stock_scan_cpp`, the scanner the block lines come from)
and the names and what earns each from the game's rulesheet. Which builds are proven, and how: the plan, and
`mode_project.WIZARDS_PROVEN`.

**The plain-C titles: the function route.** Batman '66, Aerosmith, Guardians, Metallica, Stranger Things and the other
plain-C titles have no mode objects: a rule of the game's starts a mini-wizard by calling its start function, which
asks the game's own rules first and returns 0 when they say not now, and the mini-wizard keeps a game flag of its own
while it runs (`FG_..._ACTIVE` in the game's flag names: the item-164 bitmap). So the port names the start and how it
says it runs:

```
site  wizard_go_1        0x001368ec 0xe92d4f70 0xe24dd008   # its start (Batman '66 1.14's Batusi Multiball)
value wizard_flag_1      84    # FG_MINOR_VILLAIN_WIZARD_MODE_1_ACTIVE (the port's game_flags lines name the bitmap)
text  wizard_name_1      Batusi Multiball
site  wizard_earned_1    0x...   # optional: the start's own "has the player earned it" check
value wizard_arg_1       1       # optional: the r0 the game's own call passes (else 0)
value wizard_proc_1      223     # instead of a flag: a process of its own (site proc_exists)
data  wizard_running_1   0x...   # ... or a byte of its own, non-zero while it runs
data  wizard_built_1     0x...   # optional: the construction guard of the object wizard_arg_1 is (bit 0 once built)
```

On Spike 3 (PAD-2506) a mini-wizard is one of the game's own modes: `text wizard_name_<n>` and `value wizard_mode_<n>
<id>`, the id of its `block_start_<id>` line. No `wizard_go_<n>` is needed: the runtime starts that mode by its own
start and asks that mode whether it runs. `site wizard_earned_<n>` is optional, as above.

- START waits as the mode route does (nothing of the game's in its way: the stack's multiball and modes query; no
  mode of yours holding the game's modes off) and then calls the start as the game's rules do. Its own check may still
  say not now (0 back, and its flag not up): `[pad] game wizard 1 (...): the game's own start would not start it now -
  started the moment it would, this ball`, tried again every 250 ms while that ball lasts. A start that says it
  started is never called again, flag up or not. There is nothing to light: LIGHT starts it.
- The in-the-way check is the runtime's, not only the game's: Batman's Gas Attack Multiball's own start starts it on
  top of the Batusi Multiball (it asks only that it is not running itself), and Metallica's The End of the Line on top
  of Blackened. Another of the port's own mini-wizards running is in the way as well, whether the stack sees it or not
  (X-Men's Save Senator Kelly started on top of the Future: neither is a multiball, nor among its running bytes):
  `[pad] game wizard 2 (...): The Future (another of its mini-wizards) is in its way`.
- Starts that are methods take their object in r0 (`value wizard_arg_<n>`: X-Men 0.98's mode singletons, Jurassic Park
  The Pin's rules): the game builds those itself, so `data wizard_built_<n>` names the object's construction guard and
  the start is not called while it reads unbuilt ("the game has not built its object yet - started the moment it has").
  X-Men's own enable-and-start is the call (`0x7970c`: the player's enabled byte, then the start, which returns at once
  without it), the way Foo Fighters' START needs its enable on the mode route.
- `site wizard_earned_<n>`: most of these starts ask first whether the player has earned it (Aerosmith 1.16's Medley
  Multiball: every song played; Guardians' Cherry Bomb: four of its eight). A mode hands one over instead of the player
  earning it, as on Bond, so that check is hooked as the port arms and answers 1 only while the runtime calls that
  one's start; the rest of the start's own check (not while another of its modes runs, not twice a game) holds, and
  the game's own calls of it are answered as they always were. It must open with two plain instructions, or `push
  {.., lr}; bl` (the hook's two shapes); the arm turns the route off otherwise.
- `value wizard_arg_<n>`: Stranger Things 1.13's Season One and Two Wizard Modes take one argument, 1 to start without
  asking whether it is earned (its Send It Back challenge starts Season One that way), 0 to ask.
- A start that returns nothing (Metallica's Blackened Multiball) leaves whatever was in r0: not 0 reads as started,
  and a 0 is judged by its flag.

## Ports: why your mode runs on any game

A mode calls the game's own compiled functions, and they sit at different addresses in
every game and every version. A **port** records them for one build, with everything
else about that game a mode needs:

```
game           godzilla_pro
version        1.15
site tick             0x004ec828 0xe92d4038 0xe3a00037   # function, address, first two instructions
data scores           0x007e4968                          # a global
value light_owner     538                                 # an offset, a flag, an id
shot 0x00100000       Left ramp                           # a named shot
callout ten_seconds   1291
scene hud             32e6ae280ddaec08e203a02289bb39a04968e7b0
text example_clip     Mothra_godzilla_attack20
```

**The safety gate.** At boot the runtime compares the first two instructions of every
function against the port. If the core functions (tick, shot dispatch, ball end, score)
do not match, the port is for another game or version: the runtime hooks nothing, calls
none of your code, and logs `NOT THIS GAME'S PORT`. Every other function that fails the
check switches off only its own capability (lights, screens, clips...). The gate reads the
process's mappings (`/proc/self/maps`) once and never reads an address outside the game's
own code: such a site is logged `site X 0x...: not in the game's code - not read` and
counts as not matching. The core sites are checked first, and when one of them fails no
other site is read at all. (Before this, `godzilla_le-1.16.port` on The Beatles 1.29 killed
the game at boot: its `resource_get` 0x538484 lies in Beatles' unmapped hole between its code
and its data, and the gate read it.)

**The core, and its alternatives.** A port names one of each; the runtime (`core_of_port`) and
the app (`mode_project.core_missing`) pick the same:

| Core part | The reference way | Or |
|---|---|---|
| the tick | `site tick` | |
| a shot source | `site shot_dispatch` | `site switch_hit` with `switch` lines (see "Shots from switches") |
| the end of a ball | `site ball_end` | `value ball_end_event <bus id>` with `site hook_dispatch`: the runtime hands the ball end to the modes from the bus dispatch, as the game's own handler of that id would run |
| the score | `site score_add` + `data scores`: 64-bit points in r2:r3, u64 scores | `site score_add32` + `data scores32`: 32-bit points in r1, u32 scores (The Beatles). The game multiplies the points by its playfield multiplier and adds them with no carry check, so `pm_score_add` cuts an award to the room left below 4,294,967,295, divided by the multiplier byte the optional `data score_mult` names (taken as 1 without it): a score stops at the top instead of wrapping. The boot log says `scores: 32-bit (score_add32 0x..., scores32 0x..., multiplier byte 0x...)`. The Modes tab also refuses an award above 16,843,009 (4,294,967,295 / 255) on such a title. The names carry the calling convention, so a runtime from before the 32-bit form finds no core `score_add` in such a port and hooks nothing |
| the player up | `data cur_player` | | The words are
never typed by hand: `port_words.py <game ELF> <port> --write` reads them from the game.
Two entries are weak checks: `string_new` and `dynamic_cast` are PLT stubs, and every PLT
stub starts with the same two instructions.

**How much a port holds.** The runtime reads a port a line at a time, in 4 KB pieces, up to
128 KB (`PORT_MAX`), and keeps each kind of line in a table of its own: 48 `site`, 48 `data`,
64 `value`, 64 `shot`, 32 `callout`, 32 `scene`, 32 `text`, 48 `event`, 192 `lamp` and 32
`switch` lines (each `switch` line's name also takes a `shot` place). A
line past a full table or past 128 KB is not read, and the boot log says so (`port: 2 line(s)
not read - a table is full (sites 48 of 48, ...)`); `tests/test_stern_mode_runtime.py` fails
for a committed port that outgrows a table. Godzilla Premium 1.16's port, with its display
lines and its 88 `lamp` lines, is 23.6 KB (43 sites, 26 data, 54 values). A runtime before
the lights and display priority were merged read a port in ONE read of at most 16 KB (32 KB on
the lights branch): given a newer port it reads what fits and skips the keys it does not know,
which is why the `lamp` lines go last.

**Games with ports today**, each proven in the emulator by running `template_mode.c` unchanged:

| Port | Notes |
|---|---|
| `godzilla_pro-1.15.port` | The reference. Every entry proven by items 125-134. |
| `godzilla_le-1.16.port` | Drafted by `port_tool.py`; every function and global moved. Its shots come from a census: LE has three shield targets where Pro has two. Callout ids and some offsets are copied, not yet proven; the file says which. |
| `jaws_le-1.02.port` | The first title with its own rules. `port_tool.py` placed 21 of 24 functions and all 13 globals; the shot dispatch and both callouts were placed by hand (see below). Shots from a census (27 bits), callout ids read from Jaws's own timed-mode code. No lights and no award screens yet: those need Jaws's own rule ids. Its first end of ball was a look-alike that ran at game start; the one its event hook calls ended the mode on a drain. |
| `turtles_pro-1.59.port` | An older framework (see below). 17 functions: the shot dispatch and end of ball were found with `call_probe.c`; lights, screens and clips are off (their functions were not found). 13 globals, 17 shots (32-bit mask in r1), no callout ids. |
| `turtles_pro-1.58.port` | Drafted by `port_tool.py` from 1.59: everything placed. |
| `deadpool_pro-1.16.port` | `cmode_manager` again (35 virtuals); the shot dispatch (virtual 11, mask in r2:r3) found with `call_probe.c`, the end of ball through its event hook. Lights, screens and clips off. 25 shots. |
| `deadpool_le-1.14.port` | Drafted from Deadpool Pro, every entry strict. Proven with a census and the template: its 25 shots, a start and an end on the clock and on a drain, and 8 bus events (its bus is two ids smaller than Godzilla's, so its tilt ids are too). Plus the two spinners and the top target. |
| `beatles-1.29.port` | The first title whose rules are plain C (no `cmode_manager`, no `crule_manager`) on Godzilla's framework. 32-bit scores (`score_add32` / `scores32`); 27 shots from its one shot function (one bit in r0, `shot_mask_at 0`, `shot_mask_bits 32`), plus 8 from switches (standups and lanes; emulator-proven with a census and a mode file). Every core entry, the 27-bit shot map and the 8 bus events were proven with a census and a scoring template (the file says which run proved what). No lights (no `light_run`), no clips (no `clip_play`), no HUD scene, no game mode queries. |
| the latest build of every other title | Worked out by `port_derive.py` and PROVEN by a full build check (`modes/gamecheck.sh play <game> full`, 2026-09-24): the runtime hooked the game, the shots came from their switches, a drain ended each ball, and each `event` line fired where its name says. Each file's header says how many shots the check saw. Shots derivation could not name carry the name of the switch that made them in the check. The event bus comes in three numberings: bound 207 (Godzilla's ids), 205/206 (the high ids shift down), and 191 (generation A: Aerosmith, Avengers, Batman, Guardians, Iron Maiden, Mando, Rush, Stranger Things, Sword of Rage, whose end of ball is 0x30). |

A mode that uses port roles (`pm_shot_at`, `pm_callout_id`, `pm_port_text`) instead of one
game's shot names runs on each unchanged. **The port format is settled** after these five
titles: the only additions they needed were `shot_mask_at` and `shot_mask_bits`, and both
default to the reference layout, so no existing port changes. The Beatles added three
alternatives to the core (the 32-bit scoring pair, `ball_end_event`, `switch_hit` with
`switch` lines), each optional: a port without them reads as before.

**What changes from one title to another** (learned on Jaws LE):

- **Shot bits, callout ids and example names are the title's.** So are three values:
  `light_owner` and `light_lts` (the rule and light set a light command runs as) and
  `award_screen_type`. `port_tool.py` leaves all of these out when `--game` is another title.
- **The shot dispatch can be a different function.** Godzilla's walks 27 modes; Jaws's walks 36
  and passes an extra argument. The shot mask is in the same place (r2:r3), so the same hook
  works. Jaws also sends `0x1` and the shot bit in one dispatch, where Godzilla sends two:
  test bits, never compare the whole mask.
- **A title may wrap a framework call.** Godzilla's callout remaps a sound id per player
  before the framework's sound request; Jaws calls the request directly. The port can
  point at the framework call on every title.
- **Scene ids are shared when the scene is.** The video bank (`60ed7e50`), the attract scene
  (`394c4a03`) and the score panel (`9d578751`) have the same ids on both titles. Godzilla's
  mode slide-out scene (`32e6ae28`) does not exist on Jaws.
- **An older framework runs rules differently** (learned on TMNT Pro). There is no
  `cmode_manager`: `crule_manager` runs 54 rules, and its shot dispatch carries a 32-bit mask
  in r1, not a 64-bit one in r2:r3. The port says where with two values, which default to
  Godzilla's layout:
  ```
  # the register holding the mask's low word (r2 if absent), and its width (64 if absent)
  value shot_mask_at          1
  value shot_mask_bits        32
  ```
  Its end-of-ball broadcast starts by loading a table address from a literal; the runtime
  moves such a load into its trampoline, so a hooked function may start with one.
- **The end of ball is an event hook, and a loose look-alike is a trap** (learned on Deadpool
  and Jaws). The game's rules subscribe to numbered hooks through one registrar,
  `registrar(slot, hook, handler, priority)`; the hook numbers are the same on every title.
  Godzilla's handlers for hooks `0x34` and `0xc6` both call its end of ball. Jaws and
  Deadpool send them to two functions, and hook `0x34`'s is the end of ball (Deadpool Pro:
  the drain that took the game from ball 1 to ball 2 ran it; `0xc6`'s never ran). A mode
  table has several loops of the same shape calling different virtuals, and Jaws's first
  port had taken one that runs at game start.

### Plain-C titles: The Beatles 1.29

Twelve of the latest Spike 2 builds run their rules as plain C, with no rule classes at all
(The Beatles, Aerosmith, Batman, Elvira 3, Guardians, both James Bonds, Jurassic Park The
Pin, Metallica, Star Wars ELG, Stranger Things, Uncanny X-Men). The Beatles runs them on
the same framework as Godzilla (its tick, event bus, switch drain, current player, lamp
allocator and end-of-ball sequence match Godzilla Pro 1.15 instruction for instruction), so
a port for it needs three things Godzilla's does not:

- **32-bit scores.** Its `score_add` is `(u8 player r0, u32 points r1) -> u32` and its scores
  are `u32[4]`: `site score_add32` and `data scores32` (see "The core, and its alternatives").
- **One bit in r0.** Every shot reaches one function with the shot's single bit in r0:
  `value shot_mask_at 0` and `value shot_mask_bits 32`. There is no `0x1` pre-dispatch.
- **Shots from switches** for what its rules never send as a shot (below).

What it does not have greys cleanly: no `light_run` (so no `pm_lights`; its named inserts
work through the `lamp` lines), no `clip_play` (its game code plays clips inline), no layered
display (display priority can arm on the display effects alone, see "Display priority", once
a port names them), and no mode manager to ask (`pm_stock_mode_running` returns -1, and a
`stack no` mode starts anyway). Its countdown callout 385 has no ten-seconds call beside it:
the Modes tab offers the 5..1 count with only `callout countdown`.

#### Shots from switches

A plain-C title's shot function carries only what its rules score as a shot: The Beatles'
four standups (switches 73-76) and its lanes (48-51) send no bit. The framework broadcasts
every switch whose descriptor flags ask for it, once per hit, from its switch drain, through
one small function per flag with r0 = the switch id (The Beatles: 0x96e68 for flag 0x2000,
0x96f08 for flag 0x1000; Godzilla Pro 1.16's is 0x1e1508). A port names each as a site whose
name starts `switch_hit`, and maps switch ids to shot bits of their own:

```
site switch_hit       0x00096e68 0xe2503000 0x012fff1e
site switch_hit2      0x00096f08 0xe92d4010 0xe2504000
switch 73          0x100000000     Target 1
switch 48          0x1000000000    Left outlane
```

Here `switch_hit` is the flag-0x2000 broadcast (the lanes) and `switch_hit2` the flag-0x1000 one
(the standups). A `switch` line is `switch <id> <shot mask> <name>`, and the name runs to the end
of the line, so put a comment on a line of its own above it, never after the name.

- Use bits the rules' dispatch never sends (above bit 31 on a 32-bit title). Each name is also
  a named shot (`pm_shot("Target 1")`), unless the port has a shot of that name already; two
  lines for one switch give both bits in one hit.
- A hit is counted where it happens, lock-free, and handed to every mode's `.shot` from the
  tick, like an event: within a tick of the hit, on the tick thread. `pm_can(PM_CAN_SWITCH_SHOTS)`
  is 1 once a `switch_hit` site matched. `value switch_hit_at` names the register holding the
  id when it is not r0.
- Only a switch the game's flags broadcast can be mapped: The Beatles' slingshots (60, 61) have
  no flag, so nothing broadcasts them. The drain skips a switch while the game's mode mask
  shares no bit with its flags (attract, the bonus), so a switch shot comes only in play.
- A port with `switch` lines and no `shot_dispatch` still has a shot source: `site switch_hit`
  is then core.
- The boot log says `switch shots: 8 switch line(s) hand their shots to the modes; 2 of 2
  switch_hit site(s) hooked (the id in r0)`, and at the first hit `switch hits run on thread N`.
- The Modes tab offers the switch shots beside the port's own, and says they are not proven
  until `mode_project.SWITCH_SHOTS_PROVEN` names the port. Emulator-proven on The Beatles 1.29:
  each of 73-76 and 48-51 gave exactly one shot in play and none in attract, and 60/61 gave none.

#### Buttons (PAD-228)

The Action button (the game's LOCKDOWN BUTTON, switch 34 on Godzilla) and the flipper buttons (60
left, 59 right) are switches like any other, but their descriptors carry flags 0 and no
handler (read off all three Godzilla builds), so the rules' shot dispatch never sends them and no
`switch_hit` broadcasts them. The switch drain's per-switch call
(`site switch_edge`) sees every edge, so a port that hooks it hands the buttons to the modes
through `switch` lines of their own, on bits the dispatch never sends:

```
site switch_edge      0x001e6860 0xe30433d8 0xe340307e
site switch_drain     0x001e7540 0xe92d4ff0 0xe30b9584
switch 34   0x1000000000000000 Action button
switch 60   0x2000000000000000 Left flipper button
switch 59   0x4000000000000000 Right flipper button
lamp 282,283,284  0x1000000000000000 ACTION BUTTON  # lamp 97, I/O group 5 index 5, the cabinet front
```

A button is then a shot like the others: a mode starts on it, scores it, ends on it (`end_shot`),
adds a ball on it or serves its multiball on it (`multiball_on`). The `lamp` line is the Action
button's RGB light (LOCKDOWN BUTTON-R/G/B in the light table), tied to the button's shot, so
`light_shots` (the tab's Light the shots that score) and `light <mask>` light the button. Every
flip is a hit, so a flipper button as a scoring shot pays on every flip. The three Godzilla ports
carry these lines (`portswitch.switch_source` read their drains).

On Spike 3 (PAD-1322) the 64-bit drain has no per-switch call: `site switch_edge` is a point inside its loop
that every edge passes (hooked so the logger reads the switch's record from a callee-saved register), with
`value switch_record_reg`, `switch_id_at`, `switch_level_at`, `switch_desc_via`, `switch_flags_at` and
`switch_polarity_at` in place of Spike 2's drain and table lines; `s3port.py` reads them off the program's own
drain. The flipper buttons there carry flags 0 as on Godzilla (docs/plans/spike3_modes.md, "The switch edges on
Spike 3").

Emulator-proven 2026-09-27 on Godzilla Pro 1.15, Pro 1.16 and Premium/LE 1.16, one boot each in a
rig slot (`value switch_edge_log` on): in play the game's mode mask is 0, so every press is ONE hit,
on its press edge (level 0; the release is level 1 and no hit); a mode scored the left and right
flipper buttons (+1M, +2M on the ladder) and served its multiball on the Action button; the shim's
LED view (node 1, channels 5/4/7 = R/G/B) showed the Action button held solid red for the whole run
of the mode and the game's own animation before and after. In ATTRACT the mask is 0x0010 and
`pm_in_game()` is 0, so nothing counts - and the Action button or a flipper there opens the game's DJ
Mixer, which then ignores Start: a rig script must not press them before its game.

#### A ball end from the bus

Where no function runs only at the end of a ball, a port can name the bus id instead:
`value ball_end_event 0x34` with `site hook_dispatch` and no `site ball_end`. The runtime hooks
the dispatch (it does anyway for `event` lines) and calls every mode's `.ball_end` when that id
is dispatched, from inside the dispatch, where the game's own handlers of the id run; the boot
log says `ball end: the game's event 0x34, from its dispatch (the port has no ball_end site)`.
A port with `site ball_end` keeps it, and the value is not used. On The Beatles the `ball_end`
site is itself a handler of bus 0x34, called from inside that dispatch. Emulator-proven on The
Beatles 1.29 with the site taken out of the port: one ball end per drain, a tilted ball's included.

### Clips on the newer builds (clip v2, item 164)

The newer builds have no `clip_play`, `video_player` or `video_surface` function to name.
The lookup is inlined at every call site (Venom 1.07 has 22). So the runtime does what those
sites do:

1. It takes the video bank's scene (`scene video_bank`, 60ed7e50... on 28 of 30 latest
   builds) through `resource_get`, `dynamic_cast` and the root at `scene_player_scene`.
2. It finds the node "VideoSurface" with the typed find (`site surface_find`). That is
   `find_node` + 0x2f4 where the port has `find_node`. Otherwise it is the function the
   game's own "VideoSurface" lookups call. Every build has Godzilla LE's prologue there.
3. It calls `surface_set_video(surface, &name)`, which returns 0 when the bank has no such
   clip, then `surface_play(surface, 0, -1)`.

The game draws that surface, so there is no draw loop. `surface_state` reads 2 while the clip
plays. `surface_stop` stops it.

The game puts its own clips on the same surface (James Bond's Ball Lock or Extra Ball in the
middle of a mode). PAD-530: with three more port lines, a clip of the mode's comes back after
the game's clip, where it would be by then, as the game keeps its own film reels in step:

```
site surface_seek       0x...    # (surface, ms): the player's gst_element_seek
site surface_duration   0x...    # (surface) -> ms: query_duration
site surface_position   0x...    # (surface) -> ms: query_position
text backdrop_idle      MainPlayLoop   # the game's own main-play video: its clip is over
```

The runtime hooks `surface_set_video`. When the game asks for a clip while the mode's clip
plays, it notes how far in the mode's clip was. Once the game asks for its main-play video, or
the surface is idle, it plays the mode's clip again and seeks it on. It hooks `surface_play`
too, whose second argument is the game's loop flag: a clip the game LOOPS is a background
(Bond Women's `BondWomen_007_Loop` runs for as long as its multiplier does), so it plays one
pass, its own length and at most 3 s, and then the mode's clip takes the surface back. But a
loop that is the backdrop of one of the game's display effects (Bond's spinner satellite, effect
75, a see-through picture over `Diamond_EarthSpin`) stays for as long as that effect has the
screen, and the mode's clip comes back when it ends: with `data display_effects` (the effect
manager pointer) the runtime reads the effect now, and one whose table record lacks the
background flag 1 and whose priority is at least `value display_over_tv_min` (128) is over the
TV (PAD-639; Bond's serve, effect 55 at 96, draws nothing there). The same wait holds for a clip
the game plays once under such an effect: Bond's skill shot awards (effects 392-394 LE, 391-393
Pro) play a hat toss and keep their picture over its last frame until the surface is idle, so the
mode's clip (or a backdrop loop) going back at the toss's end kept that picture up for good. An
effect owns the game's clip when the game put it on the surface (not its main-play video) at most
1 s before the effect began, or while it ran. While it does, nothing of the mode's takes the
surface: not the clip put back, not the backdrop loop (even the one due at once after the mode's
start clip), and a new `pm_clip` waits for the effect's end and then plays from its start. A clip
the game plays once (a lock, a start, an award) is waited out. It does not come back if
the mode ended, another mode of ours began, or its time ran out under the game's clip. James
Bond LE and Pro 1.06 named them first (LE at `surface_play` - 0x36c, - 0x6b4 and - 0x510, Pro the
same distances). A port without them keeps the old way: the game's clip ends the mode's.

PAD-725 put them in every clip v2 port (62). The newer player has them at Bond's distances; the
older one (Aerosmith LE 1.15, Avengers 1.09, Batman 1.13, Guardians LE 1.14, Iron Maiden LE 1.16,
Mandalorian LE 1.44, Rush LE 1.18, Stranger Things LE 1.12, Black Knight SoR LE 1.18) at
`surface_play` + 0x1bc, - 0x1274 and - 0x360. Each was placed by Bond LE's recipe and checked by
what it calls: on the newer player, the function that its call on the player (`[surface + 0x550]
+ 8`) reaches calls `gst_element_seek`, `gst_element_query_duration` or
`gst_element_query_position` and no other; on the older one, its virtual call on the player
(`[surface + 0x230]`, slots 0x20 / 0x28 / 0x24) reads a vtable entry that does. After a clip is
put back, the runtime reads where it plays a second later (`clip: "<clip>" plays at N ms, 1 s
after it was put back at M ms`), so a log shows the seek took.

**The game's reel (PAD-725).** Aerosmith, Guardians, the Bonds, Led Zeppelin, Metallica, Rush and Stranger Things
keep a clip of their own in step with a timeline of theirs (a song): while its window is open, the reel's tick reads
the surface's position every frame and pauses, seeks and plays the surface to where its timeline is, whatever clip is
on it. In the emulator it paused a clip of ours 50-100 ms in on Aerosmith 1.16 and Guardians 1.15 (the surface read
state 1, so the clip counted as over and was not put back), and it played the first half second of the backdrop loop
over and over (the game's play from the reel every 133 ms, the loop asked for again every 500 ms). With

```
site reel_tick          0x...    # push {r4-r10, lr}; mov r4, r0; ldr r0, [r0, #0x1c]; cmp r0, #0; popeq
```

the runtime hooks the tick, and while the last clip put on the bank's surface is ours (a clip, the backdrop, or one of
ours that ended there), a reel whose surface (`[reel + 0x1c]`) is the bank's is handed a reel with no surface, so its
tick returns at once (`clip: the game's reel 0x... would keep the bank's surface in step - it waits while ours has
it`). Once the game puts a clip of its own there, the reel takes it up again and seeks it to where its timeline is.
The tick was found on every clip v2 build by what it calls (`surface_position`, `surface_seek`, `surface_play`) and that
prologue: 18 ports carry it, and no other clip v2 build has one.

For a test, `pm_game_clip(name, loop)` puts a bank clip on the surface the way the game puts
its own (not marked as the mode's), so a rig can stand in for a title's Ball Lock; and
`/dump/cliplog.on` at start-up logs every clip of the game's on the bank's surface (`clip log:
the game sets "<clip>" on the bank's surface (in a game)` and each play's loop flag), which is
how a title's main-play video is found.

The port lines:

```
site surface_find       0x...    # the typed find
site surface_set_video  0x...    # } at fixed distances from surface_state: layout A (Godzilla
site surface_play       0x...    # } LE and 21 more: +0x4cac / +0x2ab8 / +0x2268) or layout B
site surface_stop       0x...    # } (Aerosmith and 8 more: +0x4ddc / +0x257c / +0x2080)
value surface_playing   2
value scene_player_scene 0x10
scene video_bank        60ed7e5036b8ce09d35a3e101ea6fc1380b37d97
```

With `site video_surface` (the game's own getter), the runtime asks that getter for the
surface on every call instead of looking up the scene. JP LE 1.16 keeps its bank in
`demand_loaded`, and so does Avengers 1.09, so the bank is not in the resource manager until
the getter loads it. Both are emulator-proven with an added clip on the glass in a game.
There `scene video_bank` is not needed. `mode_project.TITLE_SCENES` gives such a title
`bank_tree="demand_loaded"`, and the build adds the clip under that tree.

**A clip that plays is not a clip on the glass.** On some builds the bank's surface is not
part of what the game shows at that moment. Led Zeppelin shows the song video on the stage
screen. The Bonds keep their own video in front. There `pm_clip` returns 1, `surface_state`
reads 2, and nothing shows, so those ports carry no clip lines. The tab offers Clip only where
an added clip was SEEN on the screen in the emulator (`clip_proven` in `TITLE_SCENES`).

**The clip layer (Deadpool).** Deadpool shows a full-screen video by adding a video LAYER to
its display stack. The game's own "SinisterModeTotal" sequence does it this way. The runtime
does the same:

1. `layer_add(layer_stack, video_layer, clip_layer_priority)`.
2. `layer_video(video, &name, 0)` on the layer's video object, which sits at
   `layer_video_at` in the layer.
3. It watches `layer_playing(video)`. When the clip ends, it calls
   `layer_remove(layer_stack, video_layer)` and the HUD comes back.

```
site layer_add        0x...    # add(stack, layer, priority)
site layer_remove     0x...    # remove(stack, layer)
site layer_video      0x...    # request(video, &name, loop)
site layer_playing    0x...    # playing(video)
data layer_stack      0x...
data video_layer      0x...
value clip_layer_priority 5
value layer_video_at  0x14
```

When a port has both, the layer route wins over clip v2 (and `clip_play` wins over both).
Emulator-proven on Deadpool LE 1.14 2026-09-25, in attract and in a game.

**Where a clip is on the glass today (2026-09-25).** In each of these, a mode's added title
card was seen in a game in the emulator:

- Through clip v2: Aerosmith, Avengers, Beatles, D&D, Foo Fighters, Guardians, JP LE, King
  Kong, Mando, Stranger Things, Sword of Rage, TMNT Pro 1.59, Venom and X-Men.
- Through `clip_play`: Godzilla (Pro 1.15, 1.16, Premium/LE) and Jaws.
- Through the layer: both Deadpools.

**More banks (item 164, 2026-09-25, each seen on the glass in a game):**

- A Video's SECOND list (`video_bank._marked`): clips with frame markers - a name and an id, and on
  the id's first occurrence an f32 fps and [u64 n] (u32 frame, marker name). Empty on Godzilla,
  whose bank walked by accident; Munsters ("EndOfBallBonus": Pause, Explosion), the Star Wars builds
  ("SW5_SCENE_001": MUSIC_START) and John Wick carry some. All 33 banks parse now.
- The bank the game DRAWS is not always 60ed7e50: the Led Zeppelins, Metallica and Rush draw a
  background bank, 914f6bd9 (their song and concert videos), over it; Bond LE's real bank is nested,
  6fb39344/60ed7e50 (the top-level one is a 989-byte stub); John Wick draws 08a4e1ca (413 clips).
  The port's `scene video_bank` names the one on the glass, and a clip goes there.
- A derived `site video_surface` getter that answers another surface is commented out (JP The Pin,
  John Wick): the runtime then finds the surface of the bank the port names.
- A one-clip bank keeps its clip at the top of scene.assets (`2.asset` itself); the next clip is
  `3.asset` beside it (`video_bank.next_path`).

Seen: Star Wars LE and ELG, the Led Zeppelins, Rush, Bond LE, John Wick, JP The Pin.

**A Video GRAFTED into the HUD (item 164, 2026-09-26).** Some titles draw no bank a clip can show
on in a game: the Munsters' and Iron Maiden's one-clip banks are covered by the HUD's own artwork,
Metallica's song video stays in front of 914f6bd9, Bond 60th draws no bank in play, and Batman and
Elvira have no 60ed7e50. Their clips go in the HUD scene itself, which the game draws all game
(`scene_write.add_screens(..., clips=)`, `mode_assets._build_grafted`):

- one more LIBRARY entry, the Video registered with each clip's path and size (a free class id and
  one past the library's highest symbol key, measured per file: `SceneProfile.video`; a file that
  already registers "Video", Batman's HUD, has it used bare);
- one more root child, the Sprite `PadMode_Clips`, holding a node `VideoSurface` whose component
  names the same clips by bare id, before the screens (a mode's screen plays over its clip);
- each clip file at `<hud>/scene.assets/<n>.asset`. A HUD with no asset files has no scene.assets
  folder, and a Write creates exactly that folder (`ext4_grow.MAKE_DIR`), with its scene folder's
  mode and owner; any other missing folder still stops the Write.

The port names the HUD as its bank and turns the hiding on:

```
scene video_bank           <the HUD's id>
value clip_surface_hide     1
```

The runtime then finds the surface as `PadMode_Clips.VideoSurface`. A surface keeps a finished clip's
LAST FRAME on the glass, so the runtime hides the Sprite until a clip plays and hides it again when
the clip ends or is stopped. The surface itself cannot be hidden: it is no Sprite, and the Sprite's
visibility slot on it crashed the game.

The Sprite sits at the scene's own (0, 0), not at a screen's `origin`: the Video fills the scene's
stage wherever the game places the scene (Bond 60th's HUD is an 800x480 frame).

Seen in a game, 2026-09-26 (the HUD as it was before the mode, the clip at the start, the HUD back
when it ended): The Munsters, Iron Maiden, Metallica (in front of its song video), Bond 60th,
Batman 66 and Elvira. Bond 60th, Batman and Elvira also gained clip v2's sites (Batman's surface
functions are layout B's, stop at surface_state + 0x2080 as on Aerosmith).

**Screen words on a font that lacks the glyphs.** A scene embeds only the glyphs its own text uses, so on
some builds the words line cannot be drawn and Radium logs `Glyph 'A' not found in embedded font`: every
font in Deadpool LE/Pro's HUD holds " 0x" only; Metallica's holds digits and no letters; The Beatles' has no
space or comma. So those HUDs take a FULL font from the card itself (item 164, 2026-09-26): every card
carries the framework's system scenes, and `demand_loaded/bc0792d8.../0d349f5f.../scene.radium` opens its
library with HelveticaNeueBlack, 114 glyphs. A build reads it off the card (`scene_write.SYSTEM_FONT_SCENE`,
the engine passes it as `stock_font`), walks it to its last byte (`scene_write._walk_font`), renumbers
every object id in it past the HUD's own, rewrites its key and class, and appends it to the HUD's library
(`scene_write.carried_font`, profile field `words_font = (Font class id, free key)`).

Two things learned doing it:

- A Text names no Font. Its font field is the id of one SIZE object inside a font, and its name map
  names the style variant ("" for the base sizes; a HUD font's variants are its outlines, such as
  "Stern_GovtAgentBB_BlackOutline"). The words take the carried size nearest 50 px of line height.
- A Font's grammar: key, class, FLAG|id, then key, name, face, two bytes, the chars (u16), the sizes
  (u32, FLAG|id, the font's KEY, 3 f32, a byte, the glyphs), then the variants. A glyph is 63 bytes:
  char, FLAG|id, 7 f32, a byte, 4 f32 of UV, its atlas page (inline the first time, then a bare id),
  and an empty list.

Seen in a game, words drawn: Deadpool LE and Pro, Metallica (its live "TOTAL 0" too), The Beatles, and
Elvira, whose one HUD font has a single 256 px size (its words drew huge and blurred; now 53 px).

### Screens on every title (item 164)

A mode's own screen goes into a scene the game draws in play. Three things per build:

- **The runtime's finders**, in every port: `site find_node` and `site find_text` are the
  scene lookup's typed finders (Godzilla LE 1.16 `0x587bac` is the lookup; each of its
  callers casts what it found with `__dynamic_cast`, and the one casting to `Radium::Sprite`
  is `find_node`, to `Radium::Text` `find_text`). `value node_visible_vfn 0xa8` (Sprite slot
  42, one shape on every build) and `value scene_player_scene 0x10`.
- **Which scene.** Not the attract scene: one the game renders every frame of play. The
  instrument wraps every virtual of `RadiumScene` (the scene player class) with a counter per
  object and looks every auto_loaded scene up by id during a game; the scenes whose players
  were called are the ones drawn. On Godzilla it names the four HUD scenes item 131 found by
  hand. The pick: the score panel `9d578751` where a title has it, else `7b4db7ef`, else the
  busiest one that profiles. A nested scene is named `<parent id>/<child id>` (the lookup
  takes that form; the leaf alone or the parent is not found), and the mode file's
  `screen_scene` holds 95 characters for it.
- **Its profile**, read statically (`scene_write.PROFILES`, keyed by the stock file's md5):
  the root is the Sprite data whose walk ends exactly at the end of the file. Beyond item
  131's grammar the walk knows a node's colour keys (`[u64 n]` of u32 frame + 8 floats),
  Shape (`symbol | name | f32 x4 | f32 | its fill Bitmap, inline on first occurrence`), Video
  (`symbol | name | u32 w | u32 h | u8 | u32 | 2 x [u64 n](frame name, u32 asset)`, Batman 66)
  and a Text's per-line fonts (`[u64 n](u32 font) u8 u32`). A class the file never
  registered (Avengers' HUD has no Bitmap) is registered by the first screen inline, `u32
  FLAG|id` + its name, as the game's own files do. A profile with `append` puts the screen
  after the last root child (drawn last) instead of before it; object ids start above the
  file's own where no `FLAG|id` byte pattern appears anywhere in the file.

**What is proven.** In the emulator, one scripted game per build with a magenta panel: none
before the mode, the panel and its words during it (about 63,000 magenta pixels). Proven on
all 34 latest builds: Aerosmith, Avengers, Batman 66, The Beatles, Bond 60th, Bond LE,
Deadpool LE and Pro, D&D, Elvira 3, Foo Fighters, Godzilla LE and Pro 1.16, Guardians, Iron
Maiden, Jaws, John Wick, JP LE, JP The Pin, King Kong, Led Zeppelin LE and Pro, Mandalorian, Metallica,
Munsters, Rush, Star Wars ELG and LE, Stranger Things, Sword of Rage, TMNT LE and Pro 1.59,
X-Men and Venom. `mode_project.TITLE_SCENES` carries `screen_proven` for those; the tab offers a screen
only there. JP The Pin 1.05 draws one scene in play, 60ed7e50, which is also its video bank:
a build adds the clips to it first and the screens after them (`scene_write.add_screens(...,
stock=)` moves the stock profile past what the clips inserted), and its screen is a panel with
no words (the scene has no Text).

Per scene, what the proof runs taught:

- **Covered.** A scene drawn every frame can still lie under another (D&D's `e3ff23bf`, Venom's,
  SW LE's first pick): the next candidate was used.
- **Placed.** A nested scene the game places is not at the glass's origin: Deadpool's score card
  (`9d578751/7bae4376`) sits at 742, 424 and clips to itself, so Deadpool uses
  `c3328c39/0d167902`. `SceneProfile.origin` moves a screen for a scene whose (0, 0) is not the
  glass's, and centres the 640x160 panel on the 800x480 glass of Star Wars ELG and Bond 60th.
- **No words.** Bond 60th's frame (`91b06583`, drawn over everything in play) has no Text and so
  no font: its screen is the panel alone (`font=None`), and the runtime logs `(text missing)`.
- **Nested ids.** `screen_scene` was 48 characters, so a nested id was cut and the screen was
  drawn (authored visible) but never found, shown or hidden: now 96.

### Ports in the Modes tab

The app's Modes tab makes modes as files (`mode_file.c` runs them), and it reads these
same port files: `mode_project.profile_from_port()` turns each one into the title's
profile. The tab finds the project's card (the extract's record of it, or the project's
stock image; a renamed card is read from its own `/spk/index/<game>-<version>.sidx`) and
uses the port whose `game` and `version` match - on a Spike 3 card, the one in `ports/spike3`
(its profile is keyed `<game>_<version>_spike3`, labelled "(Spike 3)", and none of the Spike 2
build's emulator proofs carry over to it). A card with no port gets a message
pointing here. What each part of the tab needs from the port:

| Tab section | Needs in the port | Also needs |
|---|---|---|
| Starts on, Shots that score | `shot` lines (and `shot_mask_bits` when the game sends 32 bits), and `switch` lines with a `switch_hit` site | a port not in `SWITCH_SHOTS_PROVEN` says its switch shots are not proven |
| Examples | `text example_start_shot` | TARGET RUSH, the one example on every title, starts on it |
| Sound: count down | the `callout` and `callout_nth` sites, and `callout countdown` | `callout ten_seconds` adds the call at 10 s; without it the count is 5..1 only. `value countdown_first <n>` when the request's list opens with something else: the clip "one" is in (Iron Maiden 1.16's 351 opens with a sting, so 1); `pm_callout_nth` adds it to any clip asked of the countdown role. `value countdown_step <n>` when every number is a request of its own: `callout countdown` names the "one" request and the others follow it by that step (Star Wars ELG 168, Munsters, Jurassic Park Pin, Batman 66 1061 count down the ids; Led Zeppelin, Sword of Rage count up; Bond 60th 542 steps by 2, each number in two voices). `value countdown_stride <n>` when one request holds every number in several voices, number by number: the clip for the count is `n * stride + countdown_first` (Deadpool LE 962 / Pro 967: five voices each, "ten" first, so first 5, stride 5) |
| Sound: the game's own call | `callout time_up` | without it nothing plays when time is up |
| Sound: my sound | the `sound_lookup` site and `callout time_up` (the call it replaces) | a time-up request with variants (Guardians' 254: "Time's up." / "Your time is up!" ...) gets the sound in place of every variant, so whichever the game picks plays it |
| Lights | everything `pm_can(PM_CAN_LIGHTS)` needs, including `value light_owner`, and `value light_lts` (the game's light language); or, item 164, the named-insert lines (`PM_CAN_LAMPS`) on a build in `mode_project.LAMPS_PROVEN` | through the inserts the tab writes `light_all <colour> pulse`: every insert the port names breathes in the mode's colour while it runs |
| Screen | everything `PM_CAN_SCREENS` needs, and `scene hud` | the HUD scene file MEASURED: its md5 has a `scene_write.py` profile |
| Clip | everything `PM_CAN_CLIPS` needs, and `scene video_bank` | the bank measured in `mode_project.TITLE_SCENES` and an added clip seen on the screen |
| The game's own modes (`stack`) | the `stock_battle_running` and `stock_multiball_running` sites and `data stock_mode_manager` (see "The game's own modes") | without them a `stack no` mode logs that the port cannot tell, and starts anyway |
| From a film: Clip, Picture, Sound | what Clip, Screen and "Sound: my sound" need | each button is greyed where its section is |
| Starts and ends: An event | `event` lines (see "Events"): a bus event needs `site hook_dispatch`, a site event its own site, as `events_arm` arms them | a mode on a title without the event its file names is refused at build |
| Advanced: points per shot, ends early when hit | `shot` lines | the title's own shots, as under Shots that score |
| Advanced: callouts, Pick | `callout ten_seconds` and `callout time_up` | any other id is typed by hand |
| Advanced: second clip | what Clip needs | greyed where Clip is |

Where a port lacks one, the tab greys that section and says why in words, and the build
leaves its lines out of the mode file (Advanced's second clip too). A port whose opening comment says `NOT RUN` is
shown as unproven. The build ships the title's port beside the mode files as
`game.port`. The CARD decides the title, not what a `mode.json` says: a mode made before
its project knew its card (every mode made before this section existed says Godzilla Pro
1.15) is matched to the card's port by shot name at build time, so a Premium 1.16 card
gets `godzilla_le-1.16.port` and Premium's masks. A mode naming a shot the card's game
lacks, or a card with no port, is refused rather than built with shots left out. A
project that names no card builds each mode for its own title, and on a card with no port
the tab shows each mode read-only with the shots of the game it was made for. Opened in the
tab on its card, such a mode shows the card's shots and says which it lacks (and which shot
now starts it); its file stays as it was, and the build keeps refusing it, until the person
edits the mode there. Advanced's fields follow the same rule: a per-shot award or an
early-ending shot on a shot the card's game lacks is dropped from the form, and a callout
id made on another title is kept only where both ports name that callout alike (Godzilla's
ten-seconds call 1291 becomes Jaws's 1387); any other id is dropped, since the same number
plays some other sound on another game, and the build refuses the mode until it is edited -
unless the two builds are ONE title (`mode_project.same_title`: another version, or the Pro beside
the Premium/LE), whose sound table numbers its calls alike, so every id is kept: each callout the
Pro and LE ports of Godzilla 1.16, TMNT 1.59 and Led Zeppelin 1.22 measured has one id on both, as
do Godzilla Pro 1.15 and 1.16. Today: Godzilla Pro 1.15 and Premium/LE 1.16 have every section; Jaws LE
1.02 has no lights (no light owner) and no screen (its score panel is not measured), and
has clips (a title card added to its bank played on the glass in the emulator); TMNT Pro and
Deadpool Pro have shots and scoring only, Deadpool LE 1.14 events too. The Beatles 1.29 has shots (its own and from
switches), 32-bit scoring, the countdown and events; lights, screen, clip, a sound of the
mode's own and `stack` are greyed. Only the two Godzilla ports name the game's own mode
queries, so `stack` is greyed on every other title, and only they, The Beatles and Deadpool LE carry
events, so "An event" is greyed on every other title.

**Copying modes to another card's project (Copy to..., under the list).** A mode is not tied
to a build: `mode_project.copy_modes(src, dest)` copies every mode folder of one project (picture,
clip and sounds too) into another card's project and matches each to that card's title exactly as
opening it there would (`retarget`). A mode that loses nothing is saved for the title, so it builds
there as it is; one that names a shot the card lacks is copied as it was, so a build there keeps
refusing it until it is opened and its shots picked, and the report (a message box, and a log line
per mode) says which and why in the tab's own words (`retarget_words`). Code modes are copied as
they are. So a Premium project's modes move to the Pro, or from 1.58 to 1.59, in one pass; what
decides how clean the move is is the two ports' shot NAMES: the Pro and LE ports of Godzilla 1.16,
TMNT 1.59 and Led Zeppelin 1.22 name their shots alike, Deadpool LE has three the Pro lacks, and a
shot a port leaves unnamed (`Shot 0x..`) never matches.

### Making a port for another game or version

1. **Get the game's program.** It is `<game>/game` on the card's games partition; the app's
   Partitions tab, or `CardImage.extract_file`, copies it out.
2. **Draft the port** from one that works, ideally the same game in another version:
   ```bash
   python3 port_tool.py <reference game> ports/godzilla_pro-1.15.port <new game> \
       -o ports/<game>-<version>.port --game <game> --version <version>
   ```
   - **Functions** are found by the shape of their first instructions, by the functions
     that call them, by the event hook whose handler calls them, or (for library calls) by
     the imported name. A loose shape match is only kept if the hook agrees; where a
     target's hook handlers disagree, both are listed as candidates. Prove the one you pick
     by draining a ball (step 5).
   - **Globals** come from lining up the code that loads them, in two places that agree. Two
     globals may be placed from one (`ONE_PLACE_DATA`, each with its reason on its draft line):
     `layered_displays`, which the program loads in one place only, and `display_effects`, which
     the runtime uses only when it points at the manager of `award_screen_arg`'s table.
   - **Shots, callouts and struct offsets** are copied, and the draft marks them unverified.
     For another title, shots, callouts, examples and the title values are left out instead.
   - **Events** (`event <name> <bus id>`) are copied where the new build's event bus ends at the
     reference's id. Where it ends elsewhere (King Kong LE 1.00 added one at 0xb6: 208 ids, the
     references 207), each is copied at the new build's own id, read off the **event map**
     (`ports/recipes/eventbus-<bus bound>.busmap.gz`: a ladder for every handler on one reference
     build's bus; `port_tool.py busmap <program>` rebuilds it), and left out where the map cannot
     tell (PAD-1389).
   - An entry it cannot place is left as a comment saying why, and the runtime treats that
     capability as absent. Under it are **candidates**: the calls the reference function
     makes that the new game also has, or for a scene the first id after the same
     neighbouring strings. A candidate is a lead, not a placement. Read its code first.
   - Exit 1 means a core function is missing, and the runtime would hook nothing.
   - **A function the tool cannot place:** find the class it belongs to in both games
     (`rtti_tree.py` lists each class's virtual functions) and compare the slots. Jaws's shot
     dispatch is virtual 11 of `cmode_manager`; its only caller is the shot handler. Callout
     ids are set by the game's timed-mode class (`cmode_timed`) as three 16-bit fields.
   - **When nothing lines up, measure.** `call_probe.c` hooks every virtual of a class and
     logs each call's arguments; press switches between timestamped marks and read which
     function answered. This found TMNT Pro's shot dispatch (one call per press, the bit in
     r1) and its end of ball (a broadcast 0.6 s after a drain):
     ```bash
     python3 probe_sites.py <game> crule_manager --first <tick address> -o probe.sites
     bash build_mode.sh -p -o probe.so call_probe.c
     # preload probe.so instead of a mode, with probe.sites at /dump/probe.sites; then for
     # each switch:  echo "$(date +%s%3N) mark <id>" >> /dump/probe.log; wait 400 ms; press
     python3 probe_read.py probe.log <switch_list.txt>
     ```
     A drain tells end of ball from ball start: a broadcast right after the drain is the end,
     one about ten seconds later (after the bonus) is the next ball. Drain well into a ball:
     inside the ball saver the game serves the ball back and no ball ends.
3. **Check the words:** `python3 port_words.py <new game> <port>` must report 0 problems.
4. **Measure the shots.** Build `census_mode.c` with the draft port and start a game. Wait for
   `census ready` in the log first: a Start pressed before the game's first tick is ignored.
   For each playfield switch in `~/spike2root/dump/tables/<game>/switch_list.txt`, run
   `echo <id> > /dump/census.mark`, wait 400 ms, and press it (`swpoke.py <id> 150`). A shot
   logged before the press is credited to the switch before. Leave out flipper, trough,
   shooter lane, outlane and mechanism position switches. Write
   `echo end > /dump/census.mark` when you are done. Then:
   ```bash
   python3 shot_census.py ~/spike2root/dump/mode.log <switch_list.txt> --ref-port <reference port>
   ```
   It keeps the reference's name for a bit only when that switch's own name agrees, and
   flags a bit whose name must change as RENAMED. For another title, leave out `--ref-port`:
   every bit is then named after its switch. Spinners send several bits per spin; list one
   and say so in a comment. Rename bits in plain words ("TGT 1" becomes "Target 1").
5. **Prove it:** run `template_mode.c` on the new port in the emulator (the loop above), and
   **drain a ball while it runs**: the log must say `END (ball ended)`. A mode that only ever
   ends on its timer has not proven the end of ball. Drain after a minute of play, not in
   the ball saver's first seconds. Then note in the port file which copied entries the run
   exercised and which it did not.
6. **It shows up in the Modes tab by itself** once the file is in `ports/`: a project on that
   card offers its shots. Screen and Clip also need the title's HUD and bank scenes measured
   (see "Ports in the Modes tab").

## Insider Connected: a game a mode took part in stays on the machine

A mode scores through the game's own `score_add`, so its points are not stock scoring, and a
card the app wrote grades itself P/P/P (the validation bypass), so Insider Connected would take
those games as real. The runtime therefore keeps the reports of such a game on the machine, and
sends every other game's (PAD-2422: per game, not per card). A game is held from the moment custom
content takes part in it (`insider_taint`): a mode begins (`pm_begin`, `pm_begin_layer`), points of
ours are added or taken, a multiball, extra ball, ball save, wizard or game mode of ours starts, a
changed shot rule (`stock.cfg`, `pm_stock_own`) redirects or drops a shot, or it is a
co-op, team, ENHANCED or practice game. `mode.log` says which: `insider: <why> - the rest of this
game stays off Insider Connected`. The hold ends when the next game starts, so the held game's late
`session_end` and high scores stay on the machine too. A card with added Pokemon (`dex.cfg`) holds
every game: its pools are changed from boot. The game
builds each report itself and hands it to Stern's agent (`conagent`) over a local socket; two
sites in the port say where (`pad_mode_runtime.c`, `insider_arm`):

The game sends its high score table as a whole, after a game and at every power-up. The scores held games made are
listed in `/dump/pad_insider_scores`, and the table stays on the machine while one of them is in it (`insider: the high
score table is not sent - a score in it was made in a game of ours`). It goes again once better scores push it out or the
owner resets the high scores. A port without `data challenge_scores_table` cannot tell, so there the table stays on the
machine from the first held game on.

| Site | What it is | Found by |
|---|---|---|
| `agent_header` | the request header constructor: r1 is the endpoint path (`/api/v3/game/session_end`, ...) | the first call after a sender loads its endpoint string |
| `agent_begin` | the message-begin thunk every sender calls next (`ldr ip,[r0,#4]; mov r0,r1; mov r1,ip; b <impl>`) | the call the sender follows with `cmp r0, #0` |

The runtime records the endpoint at `agent_header` and REFUSES `agent_begin` (a veto hook,
`hook_veto`: the caller gets r0 = 1, the builder's own "failed") when the endpoint starts with
`/api/v3/game/session_` (the game session: its players and their scores), `/api/v1/game/high_score_events`
(the high-score table) or `/ingest/v1/game/game_events` (the event stream achievements are earned
from). The sender then logs `Failed to begin construction of GAME_SESSION_END message`, the
outgoing queue drops the entry (a failed send is dequeued, never retried) and the game plays on.

**Achievements (PAD-698).** The game decides Insider achievements itself, on the machine: it asks
the agent for the list of them (`GAME_ACHIEVEMENT_QUERY`), watches the game for them and shows
NEW INSIDER ACHIEVEMENT! - a machine with modes showed one while every score report was held
back. The query is asked outside a game, so it goes out, and the game's own AWARD is refused while a
game is held (`award <address>` in `icnotice.cfg`, `coop_play.award_line`). On a program where the
award is not found the query is refused instead, and the game awards nothing on that card (its lookup
says `Achievement descriptors not loaded.`). The query has no endpoint path, so the gate knows it
by its message type (`agent_begin`'s r2), read out of the game's code at boot (`achq_find`): the
one sender that loads `Failed to begin construction of GAME_ACHIEVEMENT_QUERY message` right after
`bl agent_begin`, with `mov r2, #type` before the call. It is 28 on every build measured (the 57
newest builds, Godzilla Pro 1.15 and every Heisei build), and exactly one sender uses it. A game
where it is not found arms nothing, like a port without the two sites.
The login, the heartbeat and the message of the day are the agent's own; audits, alerts, the
home team, player properties, the free-game code and the descriptor queries go out as before.
`mode.log` says at boot what is held (`insider: the gate is in ...`), and names each endpoint the
first time it is held back.

**The gate is required.** A port without both sites arms nothing (`insider: the port has no
agent_header/agent_begin ... NOTHING IS HOOKED, the game runs stock`), and the app refuses to
put modes on a card whose port lacks them (`mode_write.card_refusal`, the Modes page says why).
Both sites have the same first two words on all 36 builds measured (`0xe92d40f8 0xe2505000` and
`0xe590c004 0xe1a00001`) and are found structurally from the `/api/v3/game/session_end` string:
every shipped port and recipe carries them, and a port drafted from a recipe gets them the same
way as any other site.

## Events: starting a mode on what the game does

A shot is not the only thing that can start a mode. The game's rules talk to each other
through numbered **events** (a ball started, the bonus began, the player tilted), and a
mode can react to them:

```c
static void on_event(unsigned id)
{
    if ((int)id == pm_event("ball_start") && pm_begin()) start();
}
static const struct pm_mode my_mode = { .name = "BALL RUSH", .tick = on_tick, .event = on_event };
```

- `pm_event("name")` is the event's id on this game, or -1 when the port does not name it
  (or has no events at all: `pm_can(PM_CAN_EVENTS)` is 0).
- `.event` gets only the events the port names, once per firing, **on the tick thread**,
  within a tick of the game's own broadcast. It is never called from inside the game's
  broadcast, so it may call anything a tick may.
- An event is counted when the game sends it, whether or not one of the game's own
  handlers then stops the rest (the bus lets a handler veto).

A mode FILE (the Modes tab's) says the same with two keys; a file without them behaves
exactly as before:

```
starts_on  shot                  the trigger line's shots (the default)
starts_on  event ball_start [N]  the N-th time it fires, per player, across a game
ends_on    drain                 its clock, or the ball ending (the default)
ends_on    clock                 its clock only: it runs on into the next ball
ends_on    event multiball_end   that event, its clock, or the ball ending
```

A mode that starts on an event has no `trigger` line, so a `mode.so` older than events
logs the file NOT VALID instead of starting it on a shot. If the event fires while the game
does not count as in play yet (`pm_in_game()` is 0), the start is retried for 3 seconds.

### Events in a port

```
site  hook_dispatch    0x004bb42c 0xe35000cf 0xe92d4038   # the bus's dispatch(id, arg)
event ball_start       0x25                               # a bus id, 0..207
site  mball_start      0x000d521c 0xe92d40f8 0xe1a04000
event multiball_start  site mball_start                   # a CALL of this site is the event
```

The bus is two functions: `subscribe(_, id, handler, priority)` keeps a list of handlers
per id, and `dispatch(id, arg)` calls them in order. Both start `cmp rN, #207; push`. Some
things a title does are never broadcast (Godzilla's skill shot award, a multiball's
start): for those the port names the function whose call is the event. Each is optional;
a port without them simply has no events.

**Godzilla Pro 1.15** (`godzilla_pro-1.15.port`), measured with `event_probe.c` in one
marked game (item 147, run1): each bus id fired in exactly these moments of the game and in
no other. A second game (run2) ran the runtime with these lines: a mode file with
`starts_on event ball_start` started on the Start, and one with `starts_on event
multiball_start` / `ends_on event multiball_end` started and ended on those.

| Event | Id | When it fired |
|---|---|---|
| `game_start` | bus 0x4d | the Start that began the game (0x4e fires 15 ms before it) |
| `ball_start` | bus 0x25 | at the Start, and about 12 s after each drain (after the bonus); not after the last ball. A player is up and `pm_in_game()` is already 1 |
| `ball_end` | bus 0x34 | every drain that ended a ball, and the tilted ball's |
| `bonus_start`, `bonus_end` | bus 0x27, 0x28 | 20 ms after a drain's end of ball, and 12 s later; not after a tilt |
| `tilt_warning` | bus 0xc8 | the first two tilt pendulum hits |
| `tilt` | bus 0xc6 | the third hit |
| `game_over` | bus 0x47 | the last ball's drain, and never before it |
| `skill_shot` | site: RuleSkillShot's award | 0.5 s after the skill shot switch was hit right after the plunge; not for a hit 15 s later. No bus id tells those two apart |
| `multiball_start` | site: `cmode_mball` start | a forced godzilla multiball (its start screen was on the glass); every multiball's start calls it. No bus id of its own |
| `multiball_end` | site: `cmode_mball` stop | when that multiball stopped, which in the emulator was at the end of its ball, not when two of three balls had drained (see below) |
| `mystery_award` | site: `audit_add`, arg = the build's AUD_MYSTERY_AWARDS id | each mystery award the game gives (Godzilla: the right scoop's, audit 190), counted as the game adds 1 to its own Mystery Awards audit (PAD-1715). Every port whose program has that audit carries the line; a build without it in its port gets it from its own program when the card is built (`mode_framework.mystery_lines`) |

On Pro 1.15 the bus runs on the tick thread while a game is played, and it is busy (one id
fires about 2500 times a second), which is why the runtime's hook only counts.

**Godzilla Premium 1.16** (`godzilla_le-1.16.port`) carries the same ids and the same three
site events, at its own addresses. Two marked games with the runtime and the probe (item
147, run3c and run3d) proved these the same way as on Pro:

| Event | Proven on Premium 1.16 |
|---|---|
| `game_start`, `ball_start` | at the Start and in no other window; a mode file with `starts_on event ball_start` started in the same millisecond |
| `skill_shot` | within 50 ms of the skill shot switch closing right after the plunge; not for a hit 11 s later |
| `multiball_start` | a forced godzilla multiball while ball 1 was in play (its start screen was on the glass); a mode file started on it |
| `multiball_end` | when that multiball was stopped by hand (`echo "stop 1" > /dump/event.force`). That was the probe calling the stop function itself, so it proves the hook on the function, not that the game calls it when a multiball ends (on Pro 1.15 it was the game's own call) |
| `tilt_warning`, `tilt` | the first two pendulum hits, and the third |

`ball_end`, `bonus_start`, `bonus_end` and `game_over` are in the port because the functions
that send them match Pro's, but no run on Premium 1.16 measured them. In run3c a drain
about 50 s after the plunge, after only four switch hits, did not end the ball, so a ball
only ended on the tilt and the game then waited on TILT. A control boot of that sequence
with no event lines and no mode files did the same, so the event hooks are not the cause. Another Premium
1.16 boot that night did end balls on drains after about 46 switch hits per ball (item 150,
run1), so to measure these events, play that switch pass before each drain.

### An event for one argument: Bond's films (PAD-428)

A site event can ask for one value of the call's first argument:

```
site  film_complete     0x001d49c0 0xe92d4038 0xe1a05000
event film_frwl         site film_complete arg 1        # only a call with r0 = 1
```

Every event on one site shares the site's one hook, which counts each event whose `arg`
matches r0 (an event without `arg` counts every call). Each still takes one of the eight
site-event ids.

**James Bond 007 LE 1.06** (`james_bond_le-1.06.port`) names six: a FILM completed, all four
of its parts (henchman, villain, Q Branch, gadget). The game keeps each player's parts per
film at `0x820198` (`[film 0-5][player][5 bytes]`: a count per part, then the total); its
collect `0x1d0918(film, part)` calls `0x1d49c0(film)` once, as the fourth part comes in.
The four mini-wizards belong to films 0 to 3, each with its insert on the Right ramp: Chaos at Crab
Key (Dr. No), Ahoy Mr. Bond (From Russia With Love, insert ROSA KLEBB), Goldfinger's Jackpot, Duel on
the Disco Volante (Thunderball, insert LARGO). You Only Live Twice and Diamonds Are Forever have none,
so a mode of ours started on `film_yolt` or `film_daf` is the mini-wizard those two films never had,
and since PAD-436 a mode started on any film can hand the player the game's own ("The game's own
mini-wizards", above). (PAD-428 first wrote Ahoy Mr. Bond down as You Only Live Twice's: the table's
insert lamps, read in PAD-436, say From Russia With Love.)

| Event | arg | Film |
|---|---|---|
| `film_dr_no` | 0 | Dr. No |
| `film_frwl` | 1 | From Russia With Love |
| `film_goldfinger` | 2 | Goldfinger |
| `film_thunderball` | 3 | Thunderball |
| `film_yolt` | 4 | You Only Live Twice |
| `film_daf` | 5 | Diamonds Are Forever |

Proven in the emulator (PAD-428, 2026-10-07): an instrument called the game's own collect for
From Russia With Love's parts one at a time. Three parts started nothing; the fourth marked
the film complete in the game's table and on its progress screen, and a mode file with
`starts_on event film_frwl` started 16 ms later while one on `film_goldfinger` did not.
Goldfinger's four parts then started only the Goldfinger mode, and four more parts of the
already-complete From Russia With Love started nothing. The film order is the game's gadget
table's (`0x62f168`: Geiger counter, attache case, DB5, powerpack, Little Nellie, ring), and
the From Russia With Love column filled on the game's own grid.

### Measuring events on another game

1. Write a sites file for `event_probe.c`: the bus (search the game for `cmp r1, #207;
   push` followed by a malloc of 12 bytes, and `cmp r0, #207; push`), the port's tick, and
   optionally cmode_manager's get and singleton to force stock modes on and off. Fill its
   words with `port_words.py <game> <sites> --write`.
2. `bash build_mode.sh -p -o event_probe.so event_probe.c`; preload it (as a mode, or
   through `PAD_TRACE_SO` beside a mode) with the sites at `/dump/event.sites`.
3. Play one game and mark each moment: `echo <label> > /dump/event.mark`, then do the
   thing (Start, a drain after a minute of play, three tilt hits, a skill shot press right
   after the plunge and a control press later). `echo 1 > /dump/event.force` starts stock
   mode 1, `echo "stop 23" > /dump/event.force` stops mode 23.
4. `python3 event_read.py event.log --callers <armxref.py args output> --diff skill skill_late`
   lists the ids of every window without the background ones. Name an id only when it fires
   in every window it should and in none it should not, and keep the control windows.
5. For what no id marks, find the function (`rtti_tree.py`, `armxref.py xref`) and add it
   to the sites file as `site watch_<name>`: its calls are counted per window like an id.

### What is not measured

- Extra ball, ball save, match and replay: no run earned one.
- A stock mode's start or end as an event: forcing tesla strike on and off dispatched no
  bus id of its own.
- Multiball on a natural start (locks), and add-a-ball: only a forced multiball has run.
  Nor is `multiball_end` measured on a multiball draining down to one ball: in the emulator
  the forced multiball kept asking for balls until its ball ended, so it stopped then.
- On Godzilla Premium 1.16: `ball_end`, `bonus_start`, `bonus_end` and `game_over` (see
  above), and a multiball that stops by itself (the game's own call of the stop function).
- Games with more than one player: every run was one player.
- The event's argument: `.event` gets only the id.
- Every other title and version, until a marked game names its ids.

## Reading the log

`/dump/mode.log`. The runtime writes `[pad]` lines and your mode writes `[<its name>]`
lines:

| Line | Meaning |
|---|---|
| `[pad] port /dump/game.port: godzilla_pro 1.15, 24 sites, 12 shots` | the port was found |
| `[pad] site X 0x...: expected ... found ...` | that function differs in this build; its capability is off |
| `[pad] site X 0x...: not in the game's code - not read` | the address is outside the game's code: a port for another build |
| `[pad] core site X: not in the port` | the port lacks a core part and its alternative |
| `[pad] NOT THIS GAME'S PORT ...` | wrong port: nothing hooked, the game runs stock |
| `[pad] armed: 1 mode(s); can callout lights screens clips ...` | running; this is what this game can do |
| `[pad] scores: 32-bit (...)` | the port's scoring pair is the 32-bit one |
| `[pad] switch shots: ...` / `switch shots off: ...` | the port's `switch` lines, and whether a `switch_hit` site was hooked |
| `[TARGET RUSH] ...` | your `pm_log` lines |
| `[TARGET RUSH] not started: X is running` | `pm_begin()` refused; another mode is up (said once per mode until the running one changes, PAD-399) |
| `[mode] <name> not started (trigger shot): a battle is running` | a `stack no` mode file waited for the game's own battle (or multiball) |
| `[pad] stock modes: can tell battle multiball any` | the first stock-mode question; which kinds this port can answer |
| `[pad] lamps: 88 named inserts (24 tied to a shot)...` | the port's `lamp` lines were read; `the game counts 592 lights` once the game has counted them |
| `[pad] lamps: our layer at priority 255; the game's layers now ... (* ours)` | the first hold made the mode's lamp layer |
| `[pad] lamps: N insert(s) held (...)` / `handed back to the game` | a hold, a release |
| `[pad] lamps: LEFT RAMP back to Y` / `handed back, N to the game and M to the mode under it` | a release gave an insert back to the mode it was taken from (PAD-601) |
| `[pad] health: a sample every 10 s into /dump/pad_health ...` | the health numbers are on, and which of the game's frames and sound they can time (PAD-1789) |
| nothing at all | no port found, or this process is not the game (normal for the game's helper processes) |

## Health numbers: the machine, the game's pace and each mode's cost (PAD-1789)

The runtime takes a sample of the machine every 10 seconds, on a Spike 2 card that carries modes. Machine care's
status on My machines shows the latest one, and Save the logs takes the file of them. Every sample has:

- **The machine:** how busy the processor is and the game's share of it, the load, memory free and the game's own
  size (a leak shows as that size growing), the processor's temperature, the room on each partition, how much has
  been written to the card since it was switched on, the Wi-Fi signal and its drop-outs, and how long it has been on.
- **The game's pace:** its frames (timed at its `eglSwapBuffers`), its 60 Hz ticks, and its sound's underruns (an
  `snd_pcm_writei` or `snd_pcm_avail` that answers `-EPIPE`).
- **Each mode's cost, under the name it runs as:** its calls and the time they took (average and longest), the calls
  over 2 ms, its refused starts, its `pm_log` lines, and the memory the game allocated during its callbacks and kept.
  A mode file's modes are each counted under their own name, and a `pm_as` hand-over is charged to the mode handed to.
- **The games:** games started, balls played and their average length, switches closed.
- **The coils and boards (PAD-1802):** when the flight recorder (`pad-rec.so`) runs in the game, the coil fires since
  the game started (the game's own, and those a switch fires, like a flipper), the 5 coils fired most, switch
  changes, board faults and resent commands, and what the recorder missed. Without the recorder these say `-`.
  A card with remote access but no modes still shows them: the status reads the recorder's own `/run/pad-rec.now`.

The work is spread over the game's ticks, one file read a tick at most, and its own time is in every sample
(`self=`). On the rig it costs about 0.03% of the processor. The latest sample goes to `/run/pad-health.now`, in RAM,
every 10 s. The samples go to `/dump/pad_health` once a minute, never more often, and the file moves to
`/dump/pad_health.1` past 1 MB. `touch /usr/local/padmode/health.off` on the machine turns it all off.

The lines (`machine_care.parse_health` reads them):

```
# pad_health 1 start <unix s> <title> <version> cores=<n> memtotal=<kB>
s <unix s> up=<s> load=<x100> cpu=<0.1 %> game=<0.1 %> free=<kB> avail=<kB> rss=<kB> rss0=<kB> temp=<m°C>
  wr=<kB> wifi=<dBm> drops=<n> frame=<avg us>/<max us>/<n> slow=<n> tick=<avg us>/<max us>/<n> late=<n>
  xrun=<n> pad=<us> self=<us> games=<n> balls=<n> ballms=<avg ms> sw=<n> coils=<fires>/<fired by rule>/<offs>
  coil=<board>.<coil>:<fires>,... edges=<n> faults=<n>/<resent> rec=<bytes lost>/<records lost>/<capped>/<kB written>
  bus=<kB> disk=<mount>:<free kB>/<kB>,...
m <unix s> calls=<n> us=<sum> max=<us> over=<n> refused=<n> logs=<n> heap=<bytes> name=<the mode's name>
```

`calls`, `us`, `max` and `logs` are the last 10 s. The other counts run from the game's start. Coils are named by
board and coil number (`9.5` is board 9's coil 5); the app does not look up their names. `fired by rule` is the game
telling a board to fire a coil now with that coil's stored settings. A coil a switch fires (a flipper, a slingshot, a
pop bumper) fires on its board and never crosses the bus, so no count has it. A frame over 50 ms
is `slow` and a tick more than 25 ms after the last one is `late`. `-` is a number the machine does not give:
the emulator has no card disk, temperature or Wi-Fi, and qemu answers the game's own processor time with nothing.

To count each mode's allocations, the runtime's own `malloc`, `calloc`, `realloc` and `free` come first in the
game, and pass every call on to glibc. That does not let a mode allocate: `build_mode.sh` checks each mode's source
on its own and still refuses a `malloc` in it (rule 2). The memory counted is what the game allocates while a
mode's callback runs, for example a game function the mode calls.

Spike 3 cards do not sample yet.

## When something goes wrong

| You see | Look at |
|---|---|
| the game never boots, or restarts at boot | the last `[pad]` line; a crash inside `init` is your code (a NULL you did not check?) |
| the mode never starts | log the shot masks in `.shot`; check `pm_in_game()`; check `pm_begin()` did not refuse |
| points never arrive | `pm_score_add` returns what was added; the game adds nothing in some states (tilt, a menu) |
| your screen is on the glass all game | you never called `pm_show(node, 0)` in `init` |
| the screen is never found | the build did not add it, or the name differs; the Modes tab names screens `PadMode_<folder>_Screen` |
| a clip never shows | `pm_clip` returned 0: the clip name is not in this game's video bank, or `pm_can(PM_CAN_CLIPS)` is 0 |

## A checklist for writing a new mode

1. Copy `template_mode.c` to a new file, and rename the `struct pm_mode` and `.name`.
2. Decide what starts it: a shot (`pm_shot("...")`, a name from the game's port) and how
   many hits. Count per player, and reset the counts in `.ball_end`.
3. In `.shot`, while not running, count starting shots; at the target, `start()` with
   `pm_begin()` first.
4. In `.shot`, while running, score only the running player's shots with `pm_score_add`.
5. In `.tick`, count down, make the callouts, and end on time, when `pm_in_game()` goes
   false, or when the player changes.
6. In `.init`, resolve names to masks once and log what you found. In `.tick`, find and
   HIDE your screen as soon as `pm_node` returns it.
7. End cleanly everywhere: lights off, `pm_end()`, and the screen hidden a few seconds later.
8. Build, run the loop, read the log, change, repeat.

## The game's own modes: what is data and what is code (item 144)

A mode the game shipped with is compiled C++, not a file: one `cmode_*` class per mode, one
static object per mode built by `cmode_manager`'s constructor, and virtual functions that call
the engine. So "change a stock mode" means changing numbers inside the game program, and a
number can only be changed in place if it is ONE WORD the code loads. This section is the
format a stock-mode table is written in (the app's editor reads it), how the table is read off
a game ELF, and where the lines are.

### The table format (format 1)

One fact per line, whitespace-separated tokens, `#` starts a comment to the end of the line.
A table is one or more BUILD BLOCKS, each starting with a `build` line; every line after it
belongs to that build until the next `build`. VAs are ELF virtual addresses (hex, `0x`); the
ELF's program headers give the file offset. Unknown values are `?`; a fact nobody has read is
not written at all, or is written with `not measured` in its comment.

```
build   <game> <version> sha1 <40 hex>
mode    <id> <class> obj <va> vtable <va> title_msg <msg id|?>
ctor    <id> a <n|-> award <n|-> b <n|-> timer <n|->
start   <id> <how, free text to the end of the line>
number  <id> <key> <value|?> <kind> <words> <class> [shared <n>] [seen <run>]
callout <id> <request id> <key> <kind> <words>
scene   <id> <40-hex scene id> <kind> <words>
clip    <id> <name> <kind> <words>
lights  <id> <owner|?> <text to the end of the line>
shots   <id> <mask hex> <what, free text>
```

- **`<kind>`** says where the number lives, and has a fixed arity so a parser knows where it ends:

  | kind | tokens | the word(s) | a new value must |
  |---|---|---|---|
  | `imm <va>` | 1 | `mov rd, #imm` (or `mvn`): an 8-bit value rotated by an even amount | encode the same way (`stock_modes.encodable_imm8`) |
  | `movw <va>` | 1 | `movw rd, #imm16` | be below 65536 |
  | `movwt <va> <va>` | 2 | `movw` then `movt`, one register | fit 32 bits |
  | `lit <va>` | 1 | a literal-pool WORD (the va is the pool word, not the `ldr`) | fit 32 bits |
  | `data <va>` | 1 | a word in `.data`, read through a loaded address | fit 32 bits |
  | `adj <AD_NAME> <adj id>` | 2 | `get_adjustment(id)`: the operator's setting | be changed as an adjustment, not in code |
  | `code <va>` | 1 | computed by the instructions at and before va | be changed by a hook or a cave |

- **`<words>`** are the stock words at the kind's VA(s), 8 hex digits each, comma-separated (the
  stored word for `lit`/`data`; the instruction that loads the id for `adj`; `-` for none). An
  editor MUST compare them before writing and refuse a build whose words differ.
- **`<class>`**: `word` = one or two words, safe to patch in place (then refresh the game ELF's
  `.sidx` record); `adjustment` = the operator owns it; `code` = not one word; `scene` = the
  content lives in a scene file.
- **`shared <n>`**: the word sits in a function `n` mode classes use (a base-class virtual), or
  in a literal-pool word several instructions load. Changing it changes all of them.
- **`seen <run>`**: the value was also watched live in that emulator run (a log line).
- **`<key>`** names what the number is, `<role>.<call>[.<arg>]` with `@2`, `@3` for repeats in
  one mode: role = the virtual it is in (`start` v[8], `shot` v[41], `end` v[10], `stop` v[11],
  `reset` v[3], `ball_end` v[4], `start_display` v[42], `total_display` v[43], `timer` the
  duration virtuals of `cmode_timed` (v[56]/v[57] on Pro 1.15), else `v<k>`), call = the
  engine call (`caward_add`, `callout_play`, `show_start`, `ctimer_get`, `get_adjustment` ...),
  arg = which argument. Three keys stand alone: `title_msg`, `audit_started`, `audit_completed`.
  Slot numbers are per build (Premium/LE has one more slot at every `cmode` level), which is
  why the key carries the ROLE and not the slot.

An example block (Godzilla Pro 1.15, tesla strike, proven in the emulator by item 144):

```
build godzilla_pro 1.15 sha1 08d502998706d327bfbb6ea5f92ac0cee76be63b
mode 23 cmode_tesla_strike obj 0x7a2878 vtable 0x6307b8 title_msg 3242
ctor 23 a 0 award 30 b 9 timer -
start 23 start: RulePowerlines' shot handler 0x1666fc, cmode_manager_get(23) at 0x166810 then v[8]
number 23 start.caward_add 250000 movwt 0x10c228 0x10c234 e30d2090,e3402003 word seen runA
number 23 start.award_value ? code 0x10c1a4 - code   # 2,000,000 x level, folded into shifts
```

### How a table is read (the method)

1. **Get the game program** read-only (`CardImage.extract_file`, partition 2, `<game>/game`).
2. **Run the tool:** `python3 stock_modes.py <game ELF> --json out.json > table.txt`. For any build
   other than Godzilla Pro 1.15 add `--ref <Pro 1.15 game ELF>`: the engine calls (`caward_add`,
   `get_adjustment`, `show_start` ...) are then located by port_tool's masked signatures, and each
   base-class slot is mapped to its slot on this build.
   - The **mode objects** come from `cmode_manager`'s constructor: every guarded static object is
     `ctor(obj, id, a, award, b[, timer])` followed by `__aeabi_atexit(obj, destructor)`, and the
     destructor is slot 0 of exactly one class's vtable.
   - Each class's vtable is compared with its base's (an abstract base through its `<base>_null`
     twin, which keeps every slot the base implements). Only the slots it OVERRIDES are its own
     code; a number found in a function several classes hold is marked `shared`.
   - In every overridden function a linear constant tracker follows r0-r3 and the outgoing stack
     slots through `mov`/`movw`/`movt`/`ldr =lit`/`add`/`str [sp]`, forgets a register at every
     call, and keeps a value across a branch target only when every way in agrees. At each engine
     call it prints the constants the call receives, with the words they came from. A value it
     cannot follow is `code`, never a guess.
   - `cmode_timed`'s start hands v[56]() to the timer as the duration (v[57]() to timer v[18]);
     when a class keeps the base's 30 s the compiler inlined `moveq #30` copies into the base's
     reset and start, so the tool lists every site.
   - Display layers `BDL<Mode>Start/BG/Total` are paired with their mode by name; the strings
     their own virtuals load are the mode's clips.
   - `start` lines: every `cmode_manager_get(mgr, id)` whose result's START (v[8]) is called.
   - **Selector tables**: runs of 12-byte `{slot, mode id, 0}` entries. Godzilla's battle select
     screen starts `entry[index].id` from one (Pro 1.15 `0x631f44`, LE 1.16 `0x64272c`: 12, 13, 14,
     15, 16, 6, 17), and it is the ONLY start path of battles 6, 16 and 17, so a mode with no
     constant-id start line is worth a search for its id in such a table.
   - **Shots**: cmode's START sets the lit mask to `v[44]()` (r0:r1). When v[44] is a constant the
     tool prints `shots <id> <mask>` and the two halves as numbers; a mode whose own v[8] writes the
     mask after START (tesla strike: `0x48_00700000` from two `mov` words) needs a read of that v[8].
   - **Scenes are not in the mode's code.** A 40-hex scene id is built once into a global by the
     static initialiser (`.init_array`) of the source unit that uses it. To name a mode's scenes:
     (1) walk its display layers' base classes (`BDL<Mode>Start` <- `BDLModeStart`, `BDL<Mode>Total`
     <- `BDLModeTotal`, `BDL<Mode>BG` <- `BDLModeBG`), (2) find the 40-hex load that sits between
     that class's own functions (the unit), (3) confirm with the node names inside the scene file on
     the card (`CardImage.extract_file`, then printable strings of `scene.radium`). On Godzilla ten
     modes' start screens are ONE template scene (`6b877640`, "MODE TITLE"), five modes' totals
     another (`6a22f74b`), and every background plays its clip by name on the video bank
     `60ed7e50`; only a few modes own a scene (hedorah `56fadc8a`, monster rampage `7949bb14`).
3. **Watch it live** to confirm and to fill what the desk cannot: `modes/padmode.c` (Pro 1.15)
   logs `STARTED`/`STOPPED` with the caller, every `caward_add` value with `lr`, callouts, shows,
   events and message lookups, and its `padmode.start "<id>"` trigger starts any mode. A table
   value whose `lr` in the log is the table's call site + 4 is `seen <run>`. On another build use
   `call_probe.c` on the sites the table names.
4. **Compare builds** by key: the keys carry roles, so two builds' reports line up key by key
   (Godzilla Pro 1.15 against Premium/LE 1.16: 366 of 367 keys the same value and kind, the one
   extra LE key a vtable-tail artefact).

### Where the lines are

- **One word, in place (safe).** A number the code loads as a constant - `imm`, `movw`, a
  `movw`+`movt` pair, a literal-pool word, a `.data` word - in a function only that mode uses.
  Check the stock words, keep the encoding (an `imm` holds only a rotated byte, a `movw` only
  16 bits), write the word(s), and refresh the game ELF's `.sidx` record (valpatch's
  `compute_writes(fw_overlay=...)`, as the app's program-text Write does). Examples on Godzilla:
  every mode's start award, jet fighter attack's timer, title message ids, audit ids, callout /
  show / event ids passed as constants, which existing clip a total screen names, which shots a
  start lights (v[44]'s one or two words), which battle each slot of the battle select screen
  starts (one word per slot in the table the screen copies when it is built).
- **The operator's (not code at all).** A number read through `get_adjustment(id)` - most mode
  timers, ball saves, rampage scores. The ELF holds only the default; the machine's NVRAM holds
  the live value, keyed by caption. Change it in the menu, or change the default with the
  adjustment editor and know that a machine keeps what it has stored.
- **Code: a hook or a cave.** A computed value (a level times a constant folded into shifts, a
  hit count, a jackpot), a value read from a field or shared by many modes (the 30 s timer
  default is five words), a start CONDITION, which shots count, what one mode does to another.
  Do it at run time with a `mode.so` hook on the function (item 125's `pad_hook` trampoline, the
  way `padmode.c` hooks `caward_add`), or with a code cave (new instructions and a branch to them:
  a real code edit, with its own relocation checks and the record refreshed).
- **A whole-scene job.** What is on the glass: clips (the video bank, `video_bank.py`), screens and
  art (scene files, `scene_write.py`), sounds (`image.bin`). The mode code only NAMES them, so
  pointing a name at another existing asset is a word; making a new one is a card-file job.
  Stock scenes are SHARED templates (Godzilla: one start scene for ten modes, loaded once by the
  base layer's unit), so editing one changes every mode that uses it; a different screen for ONE
  stock mode is a new scene plus code that shows it (item 131's own-screen route), not a word.
- **Proven: a one-word edit plays (item 144, emulator-proven on Godzilla Pro 1.15).** On a card
  copy, tesla strike's start award (`movwt 0x10c228 0x10c234`) 250,000 -> 1,250,000 and jet fighter
  attack's timer (`imm 0xb75c0`) 20 -> 10, with the validator bypass and the game ELF's `.sidx`
  record refreshed (`valpatch.compute_writes(fw_overlay=...)`). The game booted and played with 0
  segv and no validation screen; `caward_add ... v=1250000 lr=0x10c244` on a natural and a forced
  start, the score took 1,250,000, the TESLA STRIKE TOTAL screen read 1,250,000 (stock: 250,000),
  and jet fighter attack reached its timer expiry in 22,333 ms (stock: 33,432 ms). Also measured:
  a timed mode's clock holds while no ball is in play (o2 destroyer's countdown stopped after the
  drain, and ran out with a ball in play).

## A monster in the roster

Godzilla picks its battles on the BATTLE SELECTION screen: the flippers move between seven
monsters and the Action button picks one. A mode can take one of those places, so that picking
that monster starts your mode instead of the game's battle.

**The roster cannot grow; a slot can be taken.** The seven slots are fixed in the game's compiled
code, not listed in data: the battle rule copies a table of exactly seven {slot, mode id} records,
the screen and the rule check the slot number against 6 and 7 in more than a dozen places, and the
screen's scene has exactly seven pictures, tiles and names (the evidence, with addresses, is in
item 146's entry in the old task queue, and `tests/test_spike2_mode_roster.py` reads it out of the
program). Adding an eighth would mean moving that table and rewriting every one of those checks. The SCREEN
can take new monsters of your own instead, each standing in one place (MORE KAIJU, PAD-707, below).

**Claiming a slot.** In C:

```c
static int on_pick(unsigned slot)
{
    if (!pm_begin()) return 0;      /* 0: the game's own battle runs */
    start_my_mode();
    return 1;                        /* 1: the battle does not start; your mode is the battle */
}

static void stop_my_mode(void)
{
    pm_end();
    pm_roster_done();                /* the ramps light again: another battle can be qualified */
}

static void on_init(void) { pm_roster_claim(0, on_pick); }   /* slot 0 is Ebirah's */
```

One thing the example leaves out: `on_pick` runs while the selection screen is still closing (it fades
and plays an intro clip for about 2.4 s), so a start screen shown inside `on_pick` is never seen. Start
the mode, or at least show its screen, about 3 seconds after the pick, from `.tick`; the mode-file
interpreter does that with the port's `roster_start_after_ms` (below).

In a mode file, one line: `roster_slot 0`. A mode with a roster slot needs `seconds` but no
`trigger`; it can have both. The value must be a slot number: `roster_slot -1`, a word, or a number
above 15 is logged and ignored (a slot the game does not have, 7-15, is logged as out of range).
`trigger <shots> 0` still starts nothing, as it did before the key existed: only the pick does.

**On the Modes tab (PAD-589).** *Starts on: the player picking* <battle> *on the battle selection screen* writes
`roster_slot <n>` in the trigger's place, so only the pick starts the mode. Offered where the build is proven
(`ROSTER_PROVEN`): Pro 1.15, Premium/LE 1.16 and Pro 1.16. Measured on the stock Pro 1.16 card (emulator, rig 1,
muted): the claim silenced slot 0's callout (1888 -> 0); the ramps lit RAID BATTLE READY, a ball held in the
scoop opened the selection screen, and the pick started the mode 3017 ms later (`claimed - the game's battle does
not start`); at its clock's end `battle over for player 1` and the pick counted for the player's city (mask
0 -> 2). Seven files the tab wrote, one per battle, all claimed at boot; the cursor rested on Megalon and its
mode started 3000 ms after the pick, with the same end. The cursor's starting place varies from game to game, and
a battle picked that no mode holds starts the game's own battle as before. The slot's picture and name are the
Scenes tab's (Kaiju Battle Select), like any other screen.

Slots on Godzilla (Pro 1.15 and Premium 1.16): 0 Ebirah, 1 Titanosaurus, 2 Gigan, 3 Megalon,
4 King Ghidorah, 5 Megalon & Gigan, 6 King Ghidorah & Gigan. At the start of a game only some are
open; the others show as locked and the cursor skips them.

**What happens on a pick.** `on_pick` runs on the game's thread at the moment the battle would have
started, after the screen has closed its timer and played its pick sound. If it returns 1, the
battle's start never runs and the runtime clears the player's "battle qualified" state. The ramps
stay dark, so while your mode runs no other battle can be lit and the scoop opens nothing, just as
during one of the game's own battles. When your mode stops, call `pm_roster_done()`: the battle rule
then does what it does when its own battle stops, and the ramps light again. The mode-file
interpreter does this for you.

**The city counts it (fix-2).** When one of the game's battles stops, whatever the outcome, the battle
rule also marks it in the city the player is in: the cities rule keeps a mask per player per city,
bit 0 tank attack, bit 1 the battle, bit 2 bridge attack, bit 3 tesla strike, and a city whose four
bits are set is complete (the rule then posts that city's event). `pm_roster_done()` makes the same
call (bit 1, the player's current city) when the port has the `roster_city_*` lines, after checking the
city index against the city table, and logs `[pad] roster: the pick counts as the battle of player N's
city C (its mask x -> y)`. So a mode in a slot sets the same bit in the city's mask as the game's battle
would have. It does not do the other things only the game's battle does: which battle the city holds (the
battle's start writes it; a pick leaves it 0), a per-city byte at +92 that the stop sets only when bit 4
of the battle's flags is set (probably "won"; not measured), what the stop does after setting the bit
(Pro 1.15 `0x122d14` on: a branch for the first time the bit is set, and a per-player byte at +135; not
read), the battle's audits and its champion. A pick that is given back without the mode running (it
could not start, or the ball ended first) is counted too. (PAD-706 does all of it, below, where the port can.)

**It counts as the battle it replaced (PAD-706).** Everything the game keeps for a battle lives in the
battle's own object and is written by the battle's own START and STOP, which a pick never ran. Read at the
desk on Premium/LE 1.16 (Ghidra and objdump; Pro 1.16 is the same code at its own addresses):

- `CBattle::start` (`0x7fa78`) clears the battle's stopped byte (`+0x13+p`) and stop reason (`+0x17+p`),
  writes the battle's mode id as the battle the player's city holds (the cities rule's `+0x38` vector; not
  for a battle whose flags `+8` carry `0x10`), then the cmode start counts the start (`+0x3c+4p`), calls the
  manager's "started" (`0xd47fc`: the battle's STARTED audit) and keeps the player's clock at `+0x54`.
- `CBattle::stop` (`0x7f998`, (battle, reason)) counts a win (`+0x64+4p`), runs the cmode stop (stopped
  byte, reason, the battle's END, the manager's "stopped": the COMPLETED audit when the reason is 1), then the
  battle rule's bookkeeping: for a win, the city's "won" byte (the cities rule's `+0x50` vector) and, the
  first time in that city, the city award (show 0x106 and 5M to 40M by how many cities are won, then events
  0x4f-0x51); for a loss the battle stays qualified when adjustment 174 is 1; then the ramps and fix-2's city
  bit. Every roster battle's own STOP (v[11]) calls it, except Megalon & Gigan's multiball, whose stop always
  counts a win; v[11] adds only the battle's victory screen.
- The selection screen's "Completed" is the battle's stop reason (`0x1201d8` on Pro 1.15: non-zero =
  completed); a battle lost has reason 0 and stays open.

So at a pick a mode takes, the runtime writes what the START writes (the battle itself does not start: no
shots, screens, timer, lights or music of its) and zeroes the battle's points this time (its award's
`+0xf0+8p`, which its END reads: with none, its ending clip does not play); and when the mode gives the
pick back it calls `CBattle::stop` with the mode's outcome, `pm_roster_over(won)`. The game then counts the
battle exactly as one of its own: won, the slot shows Completed, the COMPLETED audit and the battle's wins go
up, the city is won (and its award plays), and what follows from that (the tier-2 slots, King of the Monsters'
qualification) follows; lost, it is a lost battle. `pm_roster_done()` is `pm_roster_over(0)`. A slot whose
battle stops itself (`value battle_own_stop_slots`, Godzilla's `0x20`: the multiball) runs its v[11] for a win
and fix-2's path for a loss. Logged as `[pad] roster: slot 2's battle (mode id 14) counts as started for player
1 in city 0` at the pick and `the pick ends as a WON battle for player 1 (slot 2, mode id 14): the battle's own
stop ran - completed 1, wins 1, city 0's mask 0 -> 2` at the end. A port without the lines (`site battle_stop`,
`site battle_started`, `site battle_clock`, the `value battle_*` offsets, `value roster_city_battle_vec_at`)
gives the pick back as before (fix-2).

**Played again until it is won (PAD-706).** The game does not forget a battle the player lost (its clock, or
a drain: the manager stops it with reason 0 at the ball's end): it stays qualified, and the next lit scoop
does not open the selection screen - the game's city pick (`0x198f24` on Premium/LE, `0x195284` on Pro 1.16)
sets the player's city and, when that city holds a tier-1 battle (ids 12-15) it has not won, STARTs that
battle again, its progress kept (run2: Gigan drained at 6 hits restarted at the next scoop, `SP START 14 lr
0x199310`, and was won). A pick now makes the city hold the battle, so that START would be the GAME's battle in
the mode's place. `site roster_resume` is that START's load (the same two words as `roster_start`'s; r0 = the
battle): a battle whose slot a mode holds is taken as a pick of that slot again - `on_pick` runs, logged `slot 2
restarted by the city pick (its battle was lost; the game plays it again)` - and the mode plays again, until it
is won, as the game's battle would. A mode keeps its progress across those plays in variables that reset each
game or each ball, not each time the mode starts.

**After its finish (PAD-707).** The battle's own stop shows the game's battle-over display on the one video
surface, so a pick's end that comes as its mode ends (`pm_roster_over`, after `pm_end`) waits for the mode's finish
(the scoop's paragraph, above) and is given when the clip ends, at the ball's end, or as the game ends - logged `the
battle KING CAESAR took ends once its finish and its total have played` and `KING CAESAR's battle ends now (its
finish and its total are over)`. On v21 KING CAESAR's cashout was cut a second in by that display, and the scoop
kicked with it. PAD-733: it also waits out the rest of the mode's ending hold (`pm_end_holding`: a block mode's TOTAL,
3 s after its clip): on v29 the game's battle-over display came within 15 ms of the final blow's clip, so the TOTAL
after it was never seen.

**Beaten in its city (PAD-707).** A tier-1 battle's own shot handler, at the monster's last hit and before its
victory show and its stop, calls `site battle_beaten` on `data battle_beaten_rule` (Premium/LE 1.16 `0x121c28` on
`0x7b2e28`, Pro 1.16 and 1.15 `0x11f318`; only once `data battle_beaten_guard` says the rule is built) and sets the
cities rule's "beaten here" byte for the player (`value roster_city_beaten_vec_at` 68, a byte a player, 4 a city).
CBattle::stop alone left it 0 - the city stayed unfinished: the next city screen offered STAY IN TOKYO, the ramps
qualified a battle there again, and the selection screen opened on the won battle and closed at once (David: "it
starts the animation for mode select then it cancels itself out"; run16 frame by frame). A won pick of a slot in
`value battle_beaten_slots` (0x0f, the four tier-1 places) does the same now: run17's bytes after the win match the
stock win of PAD-706 run2 (`b44=1`, the ramps dark until the player travels), and after a travel the next selection
stays up (run18).

**Won or lost.** A mode in C says so: `pm_roster_over(1)` / `pm_roster_over(0)`. The mode-file interpreter:
its `end_shot` ending it wins; with no `end_shot`, its clock running out wins (it has no other way to win, and
a lost battle comes back at every lit scoop); anything else (the ball, a tilt, the game's own mode beginning)
loses. A blocks mode (below): an End the mode block set to "the battle won" wins; a mode with no such block
wins by its own end (its clock or an End the mode block); a drain, a tilt or the game moving on loses.

`pm_roster_done()` is guarded, because the rule's "battle over" acts on whichever player is up (and,
outside a game, on fields that belong to player 4). It acts only on a pick a mode took and has not
given back, and only while the player who picked is up. Called while another player is up, it waits
and happens on the first tick that player is up again; after the game has ended it does nothing (a
new game lights every player's ramps). Called with no pick held, it does nothing and says so. A mode
that took a pick and never calls it gets it called at the end of that ball.

What the mode-file interpreter does with a pick of its slot:

- its mode is not running and nothing else is: the pick is taken and the mode starts, at once or
  after the port's `value roster_start_after_ms` (see below);
- its mode is already running (started by its trigger): the pick is taken, nothing restarts, and
  the mode's END gives the pick back;
- another mode of ours is running: the pick is taken and the mode starts when that one ends;
- the mode cannot start (item 139's `starts`/`cooldown`, item 140's `stack no`, a mode in C holding
  `pm_begin`), the ball ends first, or the player changes first: the pick is given back
  (`pm_roster_done`). The slot's stock battle never runs under the new name and art.
- a mode running on a pick ends when its ball ends even with item 147's `ends_on clock` (logged as
  `ends_on clock ignored`): running on into the next ball would give the pick back at the ball's end and
  light the ramps while it still ran. Started by its trigger and never picked, it runs on as usual.
  (Tested at the desk against the host-compiled interpreter; not run in the emulator.)

A drain while a mode runs on a pick ends it (`.ball_end`) and the battle is lost; since PAD-706 the next lit
scoop plays the mode again, as the game does with its own battles (above).

**In blocks (PAD-706).** A script whose When is *When the player picks <battle> on the battle selection
screen* (the hat is offered where the build is proven, `ROSTER_PROVEN`) claims that slot as the mode loads; a
pick runs the script once the screen has closed (`roster_start_after_ms`), and the script's Start the mode
starts it. *End the mode* gets a choice there: *, the battle won*. A pick while the mode runs restarts
nothing and its end gives the battle back; a pick while another mode of ours runs waits for it; a pick the
script starts nothing for, or one that lapses (the game ended, another player up), is given back as a battle
lost. A mode running on a pick ends with its ball, as the game's battles do. Emulator-proven on the stock
Premium/LE 1.16 card (PAD-706 run4, rig 1, muted): a blocks GIGAN STAGES in Gigan's slot (two Buildings win),
picked through the scoop's screen: `counts as started for player 1 in city 0`, the STARTED audit 1 -> 2, the
city holding battle 14, no stock START; a drain after one Building: `the pick ends as a LOST battle` (the
battle's stopped byte set, reason 0, the city's mask 0 -> 2, still qualified); the next scoop: `slot 2
restarted by the city pick`, the mode START again 3 s later, the STARTED audit 2 -> 3, and still no stock START
of Gigan; its clock ran out (the mode has a won block, so a loss) and it came back at each later scoop.
Run5 (the same card): drained after one Building (lost), restarted by the city pick, then two Buildings: `the pick
ends as a WON battle ... completed 1, wins 1` - the battle's stop reason 1, the COMPLETED audit 0 -> 1, the city's
won byte set, the ramps lit again - exactly what the game's own Gigan won in run2 showed; and the game went on as it
does for a won battle: GODZILLA CONTROLS TOKYO 5,000,000 (+1 permanent bonus X, the first city's perk), Godzilla
powerup level 2, then the city travel screen (TRAVEL TO: PARIS). Run6, David's Heisei 1.99D card (v20): the blocks
Gigan won the same way, and a mode file with no `end_shot` in Destoroyah's slot won by its clock (`completed 1`, the
second city's 10,000,000 award in its score); the city map then read RAID - TIER 2 UNLOCKED. Run7, stock Pro 1.16:
the same pick, drain (lost), city-pick restart (`the resume at 0x00195398`) and win, the battle's bytes as on
Premium/LE. Run8, the Heisei card again, a real three-stage GIGAN STAGES (both ramps x4, the Big loop x3, the
Building; its stage kept for the game): four ramps and a loop (6,500,000), a drain (lost), the next scoop restarted
it at stage 2, three loops and the Building (17,500,000): won, `completed 1, wins 1`. A matched pair on the stock Premium/LE card (glass_before on main's runtime, glass_after on this one): a
mode file in Ebirah's slot won by its `end_shot` - main: `battle over`, +1,000,000 (the mode's), the city untouched
(RAID BATTLE 0/0); now: `the pick ends as a WON battle`, +6,000,000 (the mode's and the city's 5,000,000), RAID
GODZILLA CONTROLS TOKYO. No segv in any run. Not run: a battle slot of tier 2 (4-6; read at the desk: King Ghidorah
and Battra stop through CBattle::stop, the multiball through its own v[11]), and Pro 1.15 (its lines are placed off its own program: every site strict, the clock checked as the start's call
after the manager's "started", the stop and the city pick the same code as Pro 1.16 - desk-read, its card is
archival and is not booted here). Premium 1.15 (the program of the Heisei V1.0 card) drafts every line strictly too;
Premium/LE 1.13 does not (its battle stop, "battle over" and city step have another shape) and has no roster.

**Its name and picture.** The screen draws each monster from its scene (`auto_loaded/cac32730...`):
a colour tile (when selected), a grey tile (when not; all seven grey tiles are ONE picture), a large
portrait, a small name banner (katakana) and a name text. The card build replaces the claimed slot's
pictures in place (same size, re-encoded; in the grey sheet only the 4x4 blocks that slot's tile
touches, so the other six grey tiles stay byte-identical) and its name text in place (as long as the
name it replaces: EBIRAH has six letters), then refreshes the scene's record in the card's manifest.
Nothing in the game program changes. `tools/spike2_emu/modes/roster_entry.py` does this for slot 0
(`map`, `build --art <picture> --name MOTHRA`, `card --card <copy>`); the art is yours to supply.

**Its spoken name.** When the cursor lands on a slot, the screen plays that slot's callout, a sound
request id kept in the screen's own slot table (Godzilla: 1888 for slot 0, which says "Ebirah!"; 1918,
1894, 1910 for slots 1-3; 0 for slots 4-6), and it plays nothing for 0. So a claimed slot is made SILENT
when it is claimed, and the game's id is put back when it is released: the old monster's name is never
heard over the new picture. To give the slot a sound of its own, call `pm_roster_callout(slot, id)`
(only the mode holding the slot can), or put `roster_callout <id>` in the mode file (0-65535; no line
means silent). Before the first write the runtime checks that the table looks like one (every id below
0x4000, at least one set) and otherwise leaves it alone.

**Playing it in the emulator** (Godzilla Pro 1.15 and Premium 1.16, the same switch ids): the Left ramp (73) and the Right
ramp (81) light a battle ("BATTLE READY"); HOLD the Right Scoop (53) for about a second
(`swpoke.py 53 1500` - a 150 ms press does nothing) and the screen opens about 11 seconds later; the
Right Flipper Button (59) moves to the next open slot; the Action Button (34) picks. The screen picks
by itself when its 13 seconds run out.

**The port lines** (Godzilla only; a port without them has no roster, and `pm_roster_slots()`
returns 0):

```
site roster_start      0x001220b8 ...   # where the battle rule calls the picked battle's start (r0 = battle, r1 = its mode id)
site roster_done       0x00122014 ...   # the rule's "battle over" for the player up
data rule_battle            0x0079d8e0  # the battle rule: its slot records begin at +8
value roster_slots          7
value roster_vec_at         8
value roster_record_size    12
value roster_id_at          4
value roster_qualified_at   83
value roster_start_after_ms 2500   # the most a pick waits for the screen's close (PAD-733: pm_roster_closing)
data roster_screen_table     0x006fc8a4   # the screen's slot table (.data): 32-byte records, the callout id at +28
value roster_screen_record_size 32
value roster_callout_at      28
site roster_city_done  0x00135394 ...   # the cities rule's "done in this city" (cities, bit), which the battle's stop calls with 1
data rule_cities             0x0079dae8  # the cities rule: the player's city index at +20+4p, the masks' vector at +44
value roster_city_bit        1
value roster_city_index_at   20
value roster_city_vec_at     44
value roster_city_record_size 16
```

Premium 1.16 has the same lines at its own addresses (`roster_start 0x001249c8`, `roster_done 0x00124924`, `rule_battle 0x007b0c70`, `roster_screen_table 0x0070e62c`, `roster_city_done 0x001387ac`, `rule_cities 0x007b0e78`). `roster_start_after_ms` is there for the screen: the selection
screen fades and plays an intro clip after the pick and is gone by about 2.4 s, so a start screen shown AT the
pick is never seen; with 3000 the start screen shows (seen at +3.3 s on Premium 1.16). A port without the value
starts the mode at the pick.

**Measured, in the emulator on Godzilla Pro 1.15 (item 146):** slot 0 renamed MOTHRA and redrawn,
selected and unselected; the other six unchanged. Picking slot 0 started a mode file's mode
(`[mode] MOTHRA START (roster pick)`, `[pad] roster: slot 0 picked (mode id 12): claimed - the game's
battle does not start`, and no start of Ebirah's battle). While it ran, four ramp shots and a held
scoop lit nothing and opened nothing. It ended on its clock and, picked again, on a drain
(`END (ball ended)`), each followed by `[pad] roster: battle over`; the screen then opened again, and
a stock slot picked through the same hook started the game's own battle (`[pad] roster: slot 1
picked (mode id 13): the game's battle`).

Also measured on Pro 1.15, in a two-player game (item 146 run4): a mode started by its trigger and then
picked (`picked while it runs - the pick is taken`) gave the pick back at its end (`[pad] roster: battle
over for player 1`) and the ramps lit a battle again; a pick while another mode ran (`it starts when that
one ends`) started the moment that mode ended; with `roster_start_after_ms 3000` the mode started 3001 ms
after the pick; on a drain the give-back came before the game moved to player 2 (the end-of-ball
callback runs while the draining player is still up); player 2 picked a stock battle through the hook, and
player 1 picked the mode again on the next ball. The pick callback runs on the same thread as tick, shot
and ball_end.

**Measured, in the emulator on Godzilla Premium 1.16 (item 146 run5, a copy of the stock card with the same
edited scene - the stock scene is byte-identical to Pro 1.15's):** MOTHRA selected and unselected on the
glass; picking slot 0 started the mode 3018 ms later with its start screen showing ("MOTHRA 1,000,000" at
+3.3 s); three shots scored; it ended on its clock with `[pad] roster: battle over for player 1`; the ramps
then lit a battle again and a stock pick (Megalon) started the game's battle (`slot 3 picked (mode id 15):
the game's battle`).

**Measured with the runtime alone (item 146 run6, Pro 1.15, no probe loaded - every earlier run also had a
probe hooked on the same instruction):** the claim wrote slot 0's callout 1888 -> 0 (read back from the
game's memory with `PAD_PEEK`); the flippers landed the cursor on slot 0 and the pick started the mode 3017 ms
later, with its start screen ("MOTHRA 1,000,000") on the glass at +3.3 s; three shots scored; it ended on its
clock with `battle over`. `roster_callout 207` in the reloaded file wrote 207; the ramps lit a battle again,
slot 0 picked again started the mode, and a drain ended it with `battle over`. On the next ball a stock slot
(Titanosaurus) started the game's battle ("GODZILLA VS TITANOSAURUS"). Removing the mode file released the
slot and put 1888 back. No crash (segv 0).

**Measured on Premium 1.16 with the runtime alone (item 146 run7, fix-2):** the callout lines run on this build too:
slot 0's id read 1888 -> 0 at the claim, 207 after `roster_callout 207`, and 1888 again when the mode file was
removed (`PAD_PEEK`), while slot 1's stayed 1918. The pick started the mode 3016 ms later with its start screen on
the glass at +3.3 s, and its end on the clock logged `battle over for player 1` then `the pick counts as the battle
of player 1's city 0 (its mask 0 -> 2)`; a watcher built into the same object read the cities rule on its own and
saw the mask go 0 -> 2 at the same moment. A stock pick (Titanosaurus) wrote the city's battle (13) at its start,
which a pick never does. A drain did not end that ball on this build (as item 147 found), so the ball was tilted;
the watcher then stopped reading between balls, so whether the tilted battle's stop set the bit was not seen.

**Measured on Pro 1.15 (item 146 run8, fix-2), with the game's own battle as the control:** the pick's end logged
`the pick counts as the battle of player 1's city 0 (its mask 0 -> 2)` and the watcher saw 0 -> 2. The watcher then
cleared the bit again, a stock pick (Titanosaurus) started the game's battle (the city's battle became 13), and a
drain ended the ball: 15 ms after the end-of-ball callback the game's own battle stop set the same bit, 0 -> 2. So
the runtime's call and the game's stop set the same bit of the city's mask (the city's battle stays 0 for a pick). The
callout lines also ran again (1888 -> 0
-> 207 -> 1888). No crash (segv 0) on either build.

**Not measured** (these paths are tested at the desk only, against the mode-file interpreter compiled
for the host and the runtime's own functions): a give-back that has to wait for its player (a mode ended
while another player is up); a pick the mode cannot start (`starts`/`cooldown`, `stack no`, a mode in C
running); a ball that ends before a waiting pick starts; a waiting pick that lapses because the game
ended or another player is up; a game ending while a pick is held; a real machine. Over a whole game:
whether a city completes with a pick as its battle (the other three bits need the city's tank attack,
bridge attack and tesla strike), what moves a player to the next city, whether the tier-2 slots and the
wizard mode open, and what the game does with a city whose battle is 0. The city advance itself was read
at the desk (Pro 1.15): `0x135bd0` writes the new city index into +20+4p, and its only direct caller is
`0x195288`, which plays the same pick sound as the battle screen (236) and starts show 179 (the battle
screen's pick starts 177), so it looks like a pick on a city screen rather than a score or a battle's stop;
what opens that screen was not read. Not checked on the glass either: the other places the program names or counts the replaced
battle, which a pick does not touch: the operator menu's adjustments ("BATTLE VS EBIRAH TIMER", "GZ VS.
EBIRAH DEFAULT CHAMP SCORE"), its audits ("GODZILLA VS EBIRAH STARTED" / "COMPLETED" - a pick counts in
neither), the champion ("GODZILLA VS. EBIRAH CHAMPION") and the battle's own award lines ("EBIRAH FINAL
BLOW!"). They are program text, which `progtext.py` can rename within each string's length.

**New monsters on the selection screen (MORE KAIJU, PAD-707).** David (2026-10-24): "add in a new monster to the
existing menu but modify the menu to fit it elegantly". The seven places cannot grow in the GAME, but its SCREEN can:
the card build adds tiles of your own to it, and the runtime walks the cursor over them. Each new monster stands in
one place (`slot`, any place no mode claimed for itself): its battle is that place's battle.

```c
static int on_pick(unsigned slot)            /* the same on_pick as a claimed place's */
{
    if (!pm_begin()) return 0;               /* 0: the place's own battle runs */
    start_my_mode();                         /* after pm_roster_start_after(): the game's screen closing */
    return 1;
}

static void on_init(void)
{
    /* KUMONGA, a new monster in Ebirah's place (Biollante's on a Heisei card): its nodes the build adds, its callout */
    pm_roster_more(0, "KUMONGA", "PadSel_kumonga", 0, on_pick);
}
```

- **The screen (the card build, `battle_select.py`).** The build edits the card's OWN selection scene
  (`auto_loaded/cac32730...`: a Heisei card's is DragonRR's, a stock card's Stern's - nothing of either is in the
  app). The seven places are laid out again in GROUPS, each game place followed by the new monsters booked against
  it (David: "pick A | B, C | D, E, F"; a gap between groups that hold new ones), the groups in their places' order
  split into two columns where the taller is shortest (never inside a group), smaller when they must be (at most 5 new
  ones; three make two columns of five at about 80% size), each place's lit tile,
  state box (padlock, claw, city) and "0/4" moved with its tile; the grey sheet (all seven grey tiles in one picture)
  is hidden and each grey tile cut out of it and placed on its own. Each new monster gets, in the scene: its grey tile
  (the place's grey with the monster's picture in the card's own grey, its light fitted to the card's), and groups
  the runtime shows and hides - `PadSel_<folder>_Lit` (the lit tile: the card's tile frame, the picture slanted into
  it), `_Lock`, `_Done` (the card's padlock and claw), `_Portrait` (the card's portrait frame with the picture, and
  the name lettered in the Heisei card's style - orange to red, a dark edge, the katakana below for the names it
  knows - fitted to where the card letters its own) - and each place a new monster stands in gets
  `PadSel_Cover<n>`, its grey tile, to draw over its lit one. A picture the runtime shows must be a GROUP (a Sprite):
  the game's node lookup finds no other (emulator run7: bare pictures were never found and all stayed on the glass).
  The picture is `monster.png` in the mode's folder (the blocks hat's Picture… puts it there), else its own screen's
  picture, else its badge, else a tile lettered with its name.
- **The cursor (the runtime).** The screen's switch handler (`site roster_screen_keys`, LE 1.16 `0x191048`, Pro
  `0x18d3a8`: the flipper buttons 137 back / 139 on, `value roster_screen_left` / `_right`) is vetoed while the
  screen has new monsters, and the runtime walks the screen's order itself (each game place 0-6, then the new
  monsters booked against it, in their names' order), skipping a place the game would skip (its
  state, `site roster_slot_state`, not 0) and a new monster whose place is skipped. Each move does what the game's
  handler does: the screen's clock given 3 more (`site roster_screen_bump`), the sound 271 / 272, the game's cursor
  word (+`roster_cursor_at`) and its landing (`roster_cursor`, the callout - a new monster's own `callout`, swapped
  into the place's entry of the slot table while it lands). The game's own guards hold: nothing moves unless the
  screen's clock runs and the busy one does not (`site roster_timer_on`, timers 83 and 23), and both flippers down
  is the game's pick (`site roster_switch_held`). On a new monster the game's cursor is parked on its place, the
  monster's `_Lit` and `_Portrait` and the place's `PadSel_Cover<n>` are shown and the place's own portrait group
  (`<tile>FullBody_instance`, `text roster_tile_<n>`) hidden; the game draws everything else. The game changes its
  portrait in two steps, the shown place's out and then the new place's in (`site roster_portrait_step`, LE 1.16
  `0x190acc`, its state word `data roster_portrait_state`: 4 shown, 5 going out, 3 coming in, then the place
  shown), so a new monster left for ANOTHER place stays drawn, its place's portrait hidden, until that out is over,
  and goes in the step that starts the in (PAD-733: the out played on the place's own portrait - BIOLLANTE for 6
  frames between KUMONGA and DESTROYAH); one arriving from another place is drawn in the step that starts its
  place's in, after the place it came from has gone out (GIGAN's name going out showed round MINILLA's). A port
  without the two changes at once. Opening (`site
  roster_screen_open`, wrapped) runs the game's open - its cursor on the next open place after the one last played -
  then puts the cursor on the screen's FIRST open entry in its order, the top-left tile (PAD-733, David: "it's in the
  top-right most mode. it's jarring and confusing to figure out the direction to go from there"); a place no pick can
  take is passed over, as the game's walk does; the lock of each new tile follows its
  place's state, and the claw goes on the tile that WON alone (PAD-707, David's v21: "the footprint icons over the
  beaten modes are off"): a place one of ours won shows that monster's `_Done`, none on the others booked against it,
  and the place's own state box (`text roster_box_<n>` under `text roster_box_path`) is hidden - the game's claw for a
  battle it never played; a place the game's own battle won keeps its box and puts no claw on a new tile.
- **The pick.** The game picks as it always does (Action, both flippers, its 13 s): `site roster_screen_pick` notes
  which tile it was, and the battle start it makes for the place (roster_start) is the new monster's when that was
  under the cursor - `on_pick(slot)` exactly as a claimed place's, 1 = taken; the mode's `pm_roster_over(won)` gives
  the place's battle back, won or lost (PAD-706: Completed, the audits, the city). A pick of the place's own tile is
  its own battle; a monster that will not start (0) lets the place's battle run. `pm_roster_more_picked()` names the
  monster inside `on_pick`; `pm_roster_start_after()` is the port's `roster_start_after_ms`.
- **Its count on its tile** (PAD-733, David: "this count also needs to show on the monster select screen like the
  other monsters"). The game letters each place's "0/4" into a text in the overlay (`T1_1Prog_Instance`...); the card
  build gives each new monster a copy of place 0's, `<page>_Prog` (blank), placed on its tile as place 0's sits on
  its own. `pm_roster_more_progress(done, of)` keeps the calling mode's count for the player up until the game ends,
  and each opening of the screen writes "done/of" there (none before a report, none on a locked place, none on a
  card built before PAD-733). On the Modes tab: the *Selection screen count* block (`roster_progress`, its `done`
  and `of` values). A mode that keeps its hits for the game (a variable reset each game) and shows them so resumes a
  lost battle where it was, as the game's own do. A battle LOST is held by the city it was lost in (the game's slot
  state 3; its box stamps that city on the place's own tile - Tokyo, Paris, London, N.Y., labels 3-6 of the box, the
  game's city order): the battle is the monster's, so its tile wears the stamp (`<page>_City<c>`, a group with a copy
  of place 4's box's stamp, its words never rewritten: a stamp's font holds its letters alone - a space written into
  one stopped the game, emulator run fb5) and its count instead of a padlock, and the place's own tile its
  padlock (`PadSel_Lock<n>`, its box hidden and its words blank); the others booked against it keep theirs.
- **Its shots blink while the cursor is on it** (PAD-733, David: "when I overlay the selected monster the respective
  indicators need to be blinking on the play field"). The game blinks the shots of the battle under its cursor
  (yellow; the emulator's lamp probe: slot 1's three powerlines), and on a new monster it blinked its place's battle's
  or nothing. `pm_roster_more_shots(shots)` names the calling mode's: while the cursor is on its tile those inserts
  blink `ffff00` (250 ms), every other shot's insert on the playfield is held dark (the cabinet's, as the Action
  button, and the inserts of no shot stay the game's), and the game has them back as the cursor leaves it, at the pick
  and at the ball's end. A block mode names the shots its Light a shot blocks light while it runs
  (`block_modes.preview_shots`: none dark, none only lit while it is not running).
- **Played again until it is won.** A new monster's battle lost is the one the game's city pick plays again at the
  next lit scoop (`site roster_resume`, PAD-706); won, its tile shows the claw and its place is done: the place's other tiles
  book the same battle, so they are not offered again that game.

In a mode file: `roster_slot <n>` and `roster_more PadSel_<folder>` (`roster_callout` is the monster's callout). On the
Modes tab: blocks, *When the player picks it on the battle selection screen, a new monster in <battle>'s place* (the
battle hat's list offers every place twice: the battle itself, and a new monster in its place) with *Picture…*; a form
mode, *Starts on: the player picking A new monster, in <battle>'s place*. The port lines (Premium/LE 1.16, Pro 1.16,
Pro 1.15, the Heisei 1.99D program the same as Premium/LE 1.16's):

```
site roster_screen_keys   0x00191048 0xe92d4070 0xe1a05000
site roster_screen_open   0x001911dc 0xe92d4038 0xe1a04000
site roster_screen_pick   0x00190c60 0xe3a01000 0xe92d4010
site roster_screen_bump   0x00190ecc 0xe92d4038 0xe1a05000
site roster_slot_state    0x001244bc 0xe3510006 0xda000001
site roster_timer_on      0x0020bb1c 0xe92d4008 0xe30c3154
site roster_switch_held   0x0029643c 0xe59f1000 0xeaffffe2
site roster_portrait_step 0x00190acc 0xe92d4030 0xe30b4480      (Pro 1.16 0x0018ce2c; not on Pro 1.15's port)
data roster_portrait_state 0x007bb480                            (Pro 1.16 0x007aedc0)
value roster_screen_left 137 / roster_screen_right 139 / roster_screen_timer 83 / roster_screen_busy 23 / roster_screen_bump_by 3
text roster_screen_scene  cac32730af42b9d26d26c4bb6e667b07da53113e
text roster_screen_path   SelectOverlay_Textbox.CharacterSelect_Instance.
text roster_tile_0..6     Ebirah Titan Gigan Megalon Ghidorah MegalonGigan GhidorahGigan
```

**Measured (emulator, muted, hidden):**
- **David's Heisei 1.99D base card, run8** (the set built by Try it's own code - Write's - from a project of three
  blocks monsters: KUMONGA in Biollante's place, KAMACURAS in Destoroyah's, KIRYU in Gigan's, the official Godzilla.jp
  stills as their pictures): the screen opened re-laid in two columns of five, the locks and "0/n" with their tiles;
  the right flipper walked Biollante, Destoroyah, Gigan, SpaceGodzilla, KAMACURAS, KIRYU, KUMONGA (the locked tier-2
  places skipped) and back to Biollante, each new monster with its lit tile, portrait and lettered name and the
  place's own portrait and name gone, the place's tile grey; back on Biollante the game's own screen. Action on
  KUMONGA: `the selection screen picks KUMONGA (in slot 0's place)`, `slot 0 picked (mode id 12): claimed - the
  game's battle does not start`, its START, two Buildings: `the pick ends as a WON battle ... completed 1, wins 1,
  city 0's mask 0 -> 2`. Run7 (the same, before the groups): the same walk and win, every new picture on the glass at
  once - the lookup finds Sprites only.
- **Stock Pro 1.16, run9 + run11** (the same three monsters as C, the stock card's scene built with them - the stock
  scene is byte-identical on Premium/LE 1.16 and Pro, md5 fceccfeb): the screen re-laid with Stern's own art, the
  cursor (which opens on the last place played there, Megalon) walked onto KAMACURAS, KIRYU and KUMONGA with their
  tiles, portraits and names; a pick of Gigan's own tile: `slot 2 picked (mode id 14): claimed but not taken - the
  game's battle runs`; run11: the screen's own 13 s timer picked KAMACURAS (`the selection screen picks KAMACURAS (in
  slot 1's place)`), its START 3000 ms later, two Buildings: `completed 1, wins 1, city 0's mask 0 -> 2`.
- **Stock Premium/LE 1.16, run10 + run13**: the same walk and look; run13: KUMONGA picked with Action (`the selection screen picks KUMONGA (in slot 0's
  place)`), its START, two Buildings: `the pick ends as a WON battle ... completed 1, wins 1, city 0's mask 0 -> 2`.
- No segv in any run. Runs from the D: card stalled at the game's start when two rigs read it at once (the known D:
  stall); every run here booted a copy in the rigs' card cache. Not run: Pro 1.15 (archival card; its sites read off
  its program, every one's words checked).

**Known limits:**

- A claimed slot keeps the replaced battle's progress text (0/4 for Ebirah): the game reads it from that
  battle's own counters, which only its shots move. Since PAD-706 the slot does show "Completed" once the
  mode has won it (the stop reason, above).
- Where a port has a roster but no PAD-706 lines (none shipped; a derived port whose drafting could not place them),
  the replaced battle never completes, so the tier-2 slots may stay out of reach; the blocks editor notes it there.
- King of the Monsters starts the four tier-1 battles (Ebirah, Titanosaurus, Gigan, Megalon) itself,
  not through the screen (item 144, seen live), so inside it the replaced battle runs as stock - a place a new
  monster stands in too.
- The battle's own points this time stay 0 (the runtime zeroes them at the pick, as the battle's START does), so
  its END plays no ending clip of the old monster over the mode's ending, and whatever the game keeps from them
  (read at the desk: the END posts them with event 0x1a; the battle's champion is probably fed from there, not
  measured) does not get the mode's points.

## A mode in the place of one of the game's own modes (PAD-710)

PAD-706 made a mode picked in one of Godzilla's battles count as that battle. Every C++ Spike 2 title builds its modes
on the same framework - Stern's mode class (`cmode`; on the later titles a `crule` underneath), with a START and a STOP
that keep the game's books for the mode - so a mode of yours can take the place of any of the game's modes the port
names a start of (PAD-363's `block_start_<id>`, `block_name_<id>`: the ids `block_modes` takes) and the game counts it
as its own:

- **When the game starts that mode** (one of its rules calls the mode's START, as it does when the player earns it),
  the start does not run, and your mode starts instead.
- **At that moment the runtime does the START's bookkeeping**, without running the game's mode (none of its shots,
  lights, screens or music): the player's stopped and reason bytes cleared, the player's start count + 1, and on the
  generations whose mode manager keeps per-mode audits, the manager's "started" notice (its STARTED audit).
- **When your mode ends, the game's own STOP of its mode runs** - the mode object's own stop virtual, so the title's own
  stop logic runs where its class has one - with the outcome: won = completed (non-zero reason), lost = not. The stop
  writes what it writes for the game's own mode: stopped, the reason, the mode's END, its wins, the manager's
  COMPLETED audit, and whatever the title does with a completed mode. A game's rules read those as "completed": its
  wizards and unlocks are gated on them.

In C:

```c
static int on_start(unsigned id)     /* the game's thread, at the moment its mode would have started */
{
    want_start = 1;                  /* start your mode on the next tick (pm_begin there) */
    return 1;                        /* 1: the game's mode does not start; 0: let it */
}

static void my_end(int won)          /* however your mode ends */
{
    pm_end();
    pm_place_over(won);              /* the game's own stop of its mode, with the outcome */
}

static void on_init(void) { pm_place_claim(21, on_start); }   /* Godzilla's 21 is Jet Fighter Attack */
```

`pm_place_counts(id)` says whether it counts as the game's mode there (the port names the framework), and
`pm_game_mode_name(id)` the port's name for it. A start the mode takes while another mode of yours runs is the block's
to decide, as before (PAD-363); a start while the claiming mode runs restarts nothing (on_start is still asked). The
outcome waits for the player who started it to be up again; a game that ends first drops it; a mode that never says by
the end of its ball counts as lost. `pm_game_mode_start(id)` calls the game's START of mode `id` as its rules do - a test's
way to the claim (the C++ titles only).

**In a mode file:** `in_place_of <id>` in place of the trigger (the file needs `seconds` but no trigger): the game
starting that mode starts it, on the next tick. Its end says how it went, as a battle pick's does: its end shot ending it
completes it; with no end shot its clock running out does; any other end (the ball, a tilt) does not. **On the Modes
tab:** Mode > Starts on > *the game starting its* <mode>. **In blocks:** the When block *When the game starts its*
<mode> (put Start the mode in it); End the mode gets *, completed*. With no End the mode, completed block, the mode's own
end (its clock, an End the mode block) completes it. The Modes tab offers the game's modes on the builds it was proven on
(`mode_project.PLACE_PROVEN`), leaving Godzilla's battles to the battle hat (PAD-706).

**Handing it back (PAD-2005).** A mode may let the game's own mode run after all: `pm_place_passable(id)` beside the
claim, then `pm_place_pass()` from the tick (with your own mode ended, or the game's would give way to it). The take's
start count is undone and the game's START runs as its rules run it, so the game's mode plays as if it had never been
taken: its own shots, lights, screens, music and audits, counted once (with `pm_place_passable` the manager's STARTED
notice waits for how the place goes, and a pass leaves it to the game's START). It returns 0, and does nothing, on a
plain-C title, whose starts take arguments a mode cannot give: end it with `pm_place_over` then. **In blocks:** the
block *Let the game's mode run*. In the *When the game starts its* <mode> script with no Start the mode, the blocks
before it run and then the game's mode starts at once. With the mode running in its place, the game's mode starts as
the mode ends instead of being counted (a drain or a tilt ending it still counts as not completed).

**The port lines** (`mode_framework.py` reads them off each build's own program; `framework_lines.py <game ELF>` is the
command line; the card build adds them from the card's own program to a port that lacks them, and a derived port gets
them as it is derived):

```
site  mode_player            the framework's player byte getter (the index its per-player fields are kept by), or
data  mode_player_at         ... the player byte itself, on an older build that reads it inline (PAD-714)
value mode_slot_stop         the STOP's virtual slot
value mode_stopped_at        the per-player stopped byte (mode + this + player)
value mode_reason_at         the per-player reason byte            (Godzilla's, Jaws' and King Kong's generations)
value mode_starts_at         the per-player start count (mode + this + 4 * player)
value mode_wins_at           the per-player completions the STOP counts (the crule generation, Star Wars)
value mode_slot_stopped_get  the mode's own "stopped?" virtual (mode, player), and
value mode_slot_stopped_set  ... its own "mark stopped" (mode, value, player)   (Jurassic Park, PAD-716)
site  mode_started           the manager's "started" notice (STARTED audit), with
data  mode_manager           ... the manager it is called on, and
value mode_id_at             ... where the mode keeps its id       (the generations whose manager keeps audits)
```

The finder keys on the STOP's one shape, the same on every generation read: `mov r4, r0; mov rR, r1; bl <player>; add
r0, r4, r0; ldrb rX, [r0, #<stopped>]; cmp rX, #0; <return when set>`, then `strb <1>, [.., #<stopped>]` and the mode's END
virtual called on the mode; the slot most mode classes hold such a function at is the stop's. The start count is the
`ldr rX, [rB, #<starts>]; add rX, rX, #1; str` with rB = the mode + 4 * `sxth` of the player byte (a `sub #1; uxtb` index
is another, 0-based count) in the START slot's functions and what they call; the wins the same in the STOP; the notice a
`bl` with r0 = the manager constant and r1 = the mode's id (`ldr r1, [r4, #4]`), not a trace print.

**Older builds** (PAD-714: Godzilla LE 1.13, Jaws LE 1.01, Rush LE 1.18, Star Wars LE 1.30, Venom LE 1.06, TMNT Pro 1.58,
and the other older builds of Avengers, Deadpool, Foo Fighters, Iron Maiden, Jurassic Park, Led Zeppelin, Mando,
Munsters and Sword of Rage) have no getter: the STOP reads the player up inline - `movw/movt rA, <the player byte>; ldrb
rX, [rA]`, mostly `sub rX, rX, #1` (a 0-based index, so its offsets are one up: Rush 1.18's stopped byte `[r3, #0x38]` is
the newest build's +0x37), `add rY, <mode>, rX` - and the port names the byte itself (`data mode_player_at`), which the
runtime reads where it would call the getter. Each mode's START there counts words of its own beside the framework's,
so the start count is the one the START most of the mode classes reach keeps (the base class's where it reads). On all
22 older C++ builds on hand every offset is its newest build's; a slot that is only a jump to the STOP (Godzilla 1.13's
v[11]) is followed, and Jurassic Park LE 1.15's stop asks the same own-stopped virtuals as 1.16's (v[32] / v[55],
below). A port derived on a card writes the START slot the framework's start count is read through (`value
stock_slot_start`) off its own program - the scanner's, else (Jurassic Park LE) the same title's shipped port's where
this build's starts count as the START does - and takes `stock_slot_start` / `stock_slot_active` only from a reference
of the same title: they are the title's own mode classes' vtable slots, and a derive from other titles of the
generation copied theirs (Foo Fighters 1.03: 38 / 44, its own 41 / 49; Jurassic Park LE 1.15: 11, its own 21, so no
start was counted).

| generation | builds | stop | stopped | reason | starts | wins | STARTED audit |
|---|---|---|---|---|---|---|---|
| Godzilla's cmode | Godzilla Premium/LE, Pro 1.15 / 1.16 | v[11] | +0x13 | +0x17 | +0x3c | - | the manager's notice |
| Avengers, Deadpool | Avengers LE/Pro 1.10, Deadpool LE/Pro 1.16 | v[14], v[18] | +0x13, +0x17 | - | +0x3c | - | the notice |
| Iron Maiden | LE/Pro 1.18 | v[12] | +0x17 | - | +0x28 | - | the notice |
| Jaws, King Kong | Jaws LE/Pro 1.02, King Kong LE/Pro 0.97 | v[15], v[14] | +0x1b | +0x23 | +0x5c | - | the notice |
| Jurassic Park | LE/Pro 1.16 | v[24] | +0xc3 | - | +0xd8 | - | the notice |
| Star Wars | LE/Pro 1.31 | v[12] | +0x17 | - | +0x48 | +0x64 | none |
| crule | D&D, Foo Fighters, John Wick, Led Zeppelin, Mando, Munsters, Rush, Sword of Rage, TMNT, Venom | v[34]-v[53] | +0x37-+0x5f | - | stopped + 0x11 | starts + 0x1c (Venom + 0x2c) | none |

John Wick's stop takes a third word (1 marks the mode stopped; the game always passes 1): the runtime calls every stop
as `stop(mode, won, 1)`, which the two-word stops never read.

**Modes with their own stop logic (PAD-716).** The stop called is the mode object's own, so a mode whose stop does
more than the framework's does that too - it is the game's own outcome:

- **Jurassic Park** asks the mode's own "stopped?" virtual (v[32]: mode, player) before anything and marks it stopped
  through its own setter (v[55]: mode, value, player); the framework's are the plain byte at +0xc3. JP's (LE and Pro) Trex Chase,
  Trex Encounter, Trex Rampage and the Ctrl Room's System Boot, Virus Attack and Restore Power override both and keep
  their own byte (Trex Chase +0x137, Virus Attack +0x11f, Restore Power +0x117, Trex Rampage +0x123; on a co-op game
  one shared). Their START clears it through the setter, so the take does the same (`value mode_slot_stopped_get 32` /
  `mode_slot_stopped_set 55`, read off the STOP by the finder): before it, the take cleared +0xc3, the byte those
  classes never read, and a second take of one in a game found it stopped already - the game's stop wrote nothing
  (rig, two takes in one game, JP Pro's four and JP LE's six: the COMPLETED audit 0 -> 1 before, 0 -> 2 now).
- **Iron Maiden's Soul Shard Hurry Up** runs the framework stop (stopped, the END, the manager's notice), then tells the
  song that started it how it went (the song's v[42] with the hurry-up's id: Fear of the Dark records a won hurry-up for
  the player) and sets its stopped byte back to 0, so it can come round again. The runtime's log reads that as
  "stopped 0 -> 0 (its own stop set it back)".

**The plain-C titles** (Aerosmith, Batman 66, The Beatles, James Bond, Elvira, Guardians, JP The Pin, Metallica,
Stranger Things, Star Wars ELG, X-Men) have no mode class: their modes are start functions and game flags, and the
game keeps each mode's books in the framework's audits and flags, named after the mode (James Bond LE 1.06's Ahoy Mr
Bond Wizard Mode: `AUD_AHOY_MR_BOND_WIZARD_MODE_STARTED`, `FG_AHOY_MR_BOND_WIZARD_MODE_PLAYED`, `..._COMPLETED`). Both
name tables are in the program (`FG_INVALID` at id 0: a flag's index is its id; an audit's id is its DESCRIPTOR's,
`stock_scan_c.audit_ids` - PAD-714: X-Men 0.98 counts `AUD_FASTBALL_SPECIAL_STARTS` as 165, its name 209th, and until
PAD-714 the ports named the name's place, so a mode in one's place counted another audit: Bond's Ahoy wizard bumped
`AUD_SPECTRE_TARGET_1`, 180, where its own start counts 276), and every build counts an
audit through the same framework function (`push {r4-r9, lr}; subs r5, r0, #0; sub sp, sp, #0x14`: id in r0, the amount
in r1). `mode_framework.plain_books` takes each game mode's stem from the ACTIVE / PLAYED flag its start sets (else from
the port's name, in the spellings the games use: a `MODE_` prefix or `_MODE` suffix, `HURRYUP`, Batman's `MODE_EP_47_48`
for "episodes 47-48") and writes what it finds:

```
site  audit_add                     the framework's audit add
value place_audit_started_<id>      the mode's STARTED (or STARTS, START) audit
value place_audit_completed_<id>    its COMPLETED (or COMPLETIONS) audit
value place_flag_played_<id>        its PLAYED flag
value place_flag_completed_<id>     its COMPLETED flag
site  place_start_<id>              PAD-715: its own start, where the port's block_start is a check before it
```

A mode in one's place then counts it the game's way: the STARTED audit counted and the PLAYED flag set at the take, the
COMPLETED flag set and the COMPLETED audit counted when it completes (nothing on a loss). All 170 game modes the
newest plain-C ports name have books (PAD-715 found the last three: JP The Pin counts Restore Power as
`AUD_RESTORE_POWER_START`; Bond's Bird One Multiball is `ROCKET_MULTIBALL` in the program's names, so where neither the
start's flags nor the name find books, the stem is the one the start's callers set). A plain-C start's own arguments
are its own, so `pm_game_mode_start` calls one only while a claim holds it - the claim refuses it before any of it runs.

**An older plain-C build (PAD-714).** The plain-C titles' game modes (`site block_start_<i>`) come from the start
finder (sdk/cstarts, with each title's hand-checked knowledge), run over the programs on hand when a port ships; a port
derived on a card from an older build had none. `mode_framework.plain_starts` takes the same title's port's modes (the
reference's when it is the same title, else the title's shipped ports, its own model first, newest first) and finds
each on the build by the finder's audit witness: the one function that counts the mode's STARTED audit (by name, at its
id on this build), whose head is the reference start's - a push with lr and the same second instruction, the push's
registers and a `mov`/`movw`'s number left out (Batman 66 1.13 saves r4-r11 and counts 0x31 where 1.14 saves r4-r10
and counts 0x36), its true entry up to six words before the push (a `movw` scheduled first). A mode the witness cannot
place is left out: never a wrong address. Checked against every shipped plain-C start whose program is on hand (175
agree, 0 differ; the ones left out are counted from data - Beatles' songs, Bond's story chapters - or a check before
the start, Bond's Jetpack). Elvira 3 1.11 gets its Houses, X-Men LE 0.97 12 of its 14 modes; James Bond 60th 1.10
none (its one mode, the Villain Mode, keeps no audit).

**A check before the start (PAD-715).** Bond's Jetpack and Bird One Multiballs' `block_start` is not their start but
the lock-open check (PAD-578: refusing it closes the lock, which is what a block wants). The lamps ask that check all
the time and the lock handler asks it at every lock, so a place taken there started the mode at the first lamp
refresh. Where the start's own flags are not the mode's but one of its callers' calls sets them, `plain_books` names
that function `site place_start_<id>` (Bond LE 1.06: Jetpack `0xe650c`, Bird One `0x165f50` - called by the lock
handler at the last lock only). The runtime hooks it on its own (refused with 0) and takes the place there; the check
takes nothing, and a port naming a start it cannot hook offers no place for that mode. After the take the game's lock
count stays where its own start would leave it (all locks made).

**Proven** (emulator, 2026-10-24, the stock cards, hidden, muted; `C:\tmp\PAD-710\rig`, `place_job2.sh` over
rigbatch): a mode file `in_place_of <id>` with an 8 s clock, the game's START of that mode called as its rules call it,
the mode started in its place, its clock ran out (completed), and the game's own STOP wrote the completion, the game
playing on after it - every one of the 36 newest C++ builds (`mode_project.PLACE_PROVEN`; D&D LE 1.10 by PAD-713 once the rig started its game: Mimic Hurry Up, starts 0 -> 1, stopped 0 -> 1, wins 0 -> 1).
Godzilla LE/Pro 1.16 Jet Fighter Attack and Jaws LE 1.02 Super Buoys: STARTED audit 0 -> 1 at the take, COMPLETED
0 -> 1 at the end, stopped 1, reason 1; Avengers, Deadpool and King Kong: the STARTED audit 0 -> 1 (those modes keep no
COMPLETED audit), stopped 1; the crule generation and Star Wars: stopped 1, wins 0 -> 1. Venom starts its Mini Mode 01
by itself as a ball starts: the claim took it there too.

The plain-C titles (run plain2, `place_job4.sh`): all 16 newest builds - the STARTED audit 0 -> 1 at the take on every
one with an audit add, the COMPLETED audit 0 -> 1 at the end on Batman, Beatles, JP The Pin, Metallica and X-Men, the
PLAYED and COMPLETED flags on Bond LE/Pro (Ahoy Mr Bond) and the PLAYED flag on Stranger Things; Star Wars ELG (no
audit add) its COMPLETED flag 67 set and read back. The game played on after each.

PAD-715 (`C:\tmp\PAD-715\rig`, `place715.sh` over rigbatch, Bond LE/Pro 1.06, both lock multiballs): a mode file in
the multiball's place, 20 s of play with nothing taken, the lock lit two short and the game's lock handler called (a
ball locked, nothing taken), then one short: the handler called the multiball's start, the mode took its place there
(STARTED audit 0 -> 1, PLAYED flag set, balls 1: no multiball served), ran its clock out and the game played on. The
v1.252.0 runtime took both places about 4 s into the ball, no lock made. JP The Pin Restore Power (`jp_job.sh`): its
STARTED audit 0 -> 1 (v1.252.0: "counted only as ours"; that was id 189, the name's place - its own start counts
184, PAD-714).

**A challenge that is one of the game's modes.** A challenge (below) whose words lead one of the port's game modes'
names (`mode_framework.challenge_places`: Bond's Ahoy Mr. Bond = Ahoy Mr Bond Wizard Mode, Godzilla's King of the
Monsters, Jaws' 4th of July, Metallica's songs, Rush's 2112) has the line

```
value challenge_place_<n> <id>      challenge n is the game's mode id
```

and a mode of ours taking that challenge counts as the mode: its START's bookkeeping at the take, its stop (C++) or
books (plain-C) with the outcome at the mode's end (`pm_place_over`, from mode_file.c and the blocks' end). Proven on
Bond LE 1.06 (emulator, Default Game Mode = Ahoy Mr. Bond): STARTED audit 180 counted (the name's place: 276 since
PAD-714) and PLAYED flag 86 set at the
take, the mode's clock ran out (won) and COMPLETED flag 89 was set.

## The game's modes completed (PAD-747)

A tester on Uncanny X-Men asked for "a mini-wizard mode after finishing 4 of the stock modes, then my bigger wizard
mode after the completion of the final 4". The runtime keeps, for each player and for the game in play (a new
`game_start` forgets it), which of the game's own modes the player has completed - read the way the game itself
records a completion, so a mode completed by the game's rules, or by a mode of yours in its place (PAD-710), counts:

- **A C++ title** (the mode framework PAD-710 reads: `value mode_slot_stop`, `mode_stopped_at`, the player): each game
  mode object's STOP is hooked once its vtable is set (the first ticks): the function itself where its first two words
  can move, else the object's vtable slot is pointed at a thunk of the runtime's on its way to the STOP (a class's own
  stop that opens `push {.., lr}; bl ...`). The STOP is entered with the mode in r0 and the reason in r1 - non-zero =
  completed - and one that finds the mode already stopped for the player returns at once, so neither counts.
- **A plain-C title**: the mode's COMPLETED audit (`value place_audit_completed_<id>`, PAD-710's books) counted through
  the framework's audit add (`site audit_add`: the audit id in r0), or with no audit its COMPLETED game flag
  (`value place_flag_completed_<id>`), seen rising for the player up. X-Men 0.98's missions are virtuals of their
  own objects whose completion handler calls the audit add with the mission's COMPLETED audit (A Fiery Assault
  `0x5c160`, audit 173).
- **A plain-C title's other modes**: the ones the game keeps books of but the port names no start of (Stranger Things
  1.13's story modes, Elvira's movies, Bond's Story Mode) are ids 128 and up - `text done_name_<n>` with `value
  done_audit_<n>` (an `AUD_<stem>_COMPLETED` / `_COMPLETIONS` beside an `AUD_<stem>_STARTED`) or `value done_flag_<n>`
  (an `FG_<stem>_COMPLETED`). `mode_framework.done_lines` writes them from the build's own audit and flag names, into
  the shipped ports and at card build for any other.

```c
static const unsigned char MISSIONS[] = { 3, 4, 5, 6, 7, 8, 9, 10 };   /* X-Men 0.98: A Fiery Assault .. Juggernaut */

static void on_tick(void)
{
    int n = pm_game_modes_done(MISSIONS, sizeof MISSIONS);   /* -1: none of them is seen completed here */
    if (n >= 4 && !started_this_game) { ... pm_begin() ... }
}
```

`pm_game_mode_done(id)` says whether the player up has completed one (1, 0, -1 not seen here), and
`pm_can(PM_CAN_GAME_DONE)` whether the port names any completion the runtime can see.

A mode file starts on it with `starts_on completed <N> [id ...]` (no ids: every mode the runtime sees completed): the
mode starts at the completion that makes it N; when something is in its way then - another mode of yours, or one of
the game's modes it gives way to or holds off (the mode just completed is often still finishing) - it waits and starts
the moment nothing is, that game, for that player. `after`, `trigger_also` and `starts` hold as for a shot start.
Blocks have **When the player has completed some of the game's modes** (a count and the modes ticked); the form has
Starts on > the player completing N of the game's modes ticked.

Proven in the emulator (PAD-747, the stock cards, hidden, muted): X-Men LE 0.98 - a mode file in A Fiery Assault's
place ended by its clock, `done: player 1 completed the game's A Fiery Assault (mode 3, its COMPLETED audit) - 1 of the
game's modes this game`, and a second file's `MINI WIZ START (1 of the game's modes completed)` 16 ms later; the rig
sweep of every build with a card (`mode_project.DONE_PROVEN`, `C:\tmp\PAD-747\rig\job747.sh`): on a C++ title a mode
in a game mode's place completed through the game's own STOP, on a plain-C one that or the instrument counting a
mode's COMPLETED book through the game's own audit add or flag bitmap - 76 of the 80 builds; Elvira 1.11, Led
Zeppelin LE/Pro 1.20 and Venom LE 1.06 never start a game on the rig, and stay unoffered. A blocks mode (BIG WIZ,
When the player has completed 2 of the eight missions) on X-Men LE 0.98 did not start on A Fiery Assault twice and
started on Mayhem in Midtown, the second mission (`C:\tmp\PAD-747\rig\run_bw.sh`). James Bond 60th keeps no books of its Villain
Mode (nothing to count there).

## An intro and an outro for one of the game's own modes (PAD-1537)

A tester asked to "attach custom video clips, along with their accompanying audio, as Intros and Outros for the
machine's native modes ... ideally ducking or pausing conflicting native audio". A mode file that runs WITH one of the
game's own modes does it, with nothing new to learn about clips and sounds: its start clip and start sound are the
intro, its end sound and end clip the outro.

```
name           JET INTRO
starts_on      with_game 21          # Godzilla's Jet Fighter Attack (block_name_21)
seconds        0                     # until the game's mode ends (where the runtime sees it end)
shots          0x00000000
award          0
clip_start     PadMode_jet_intro_Clip
clip_end       PadMode_jet_intro_Clip2
sound_start    <request>
sound_end      <request>
```

- **The edges.** The runtime counts each of the game's modes starting and stopping (`pm_game_mode_follow`): a start where
  the game's START goes ahead (PAD-363's `block_start_<id>` hook, not one a mode of ours took the place of or held off;
  a check's mode at its own start, PAD-715) - on a C++ title once the mode then runs for the player (not stopped, its
  start count up where the port names it): a START the game enters and turns down (Deadpool 1.16's Disco Loops a
  second time in a ball) is `follow: ... its START ran but did not start it - not a start`, and plays no intro - and
  a stop where the mode's STOP is entered for a mode not stopped already,
  any outcome (the PAD-747 hook, which before counted only a completed one). On a plain-C title there is no STOP of a
  mode class: only the mode's completion (its COMPLETED audit or flag) is seen, so the follower's clock ends it when
  the player does not complete it. Each edge is logged the first few times: `follow: the game's Jet Fighter Attack
  (mode 21) started (its start)`, `... stopped (not completed)`.
- **The mode.** It starts on the tick after the game's START (`START (the game's Jet Fighter Attack started)`) and ends
  as the STOP is seen (`END (the game's Jet Fighter Attack stopped)`), its end sound played first as at a clock's
  end. It always stacks with the game's modes and runs as a layer (`layer 0`), so it never holds a game mode off, takes
  no shots from the modes under it, and runs over a mode of yours. `seconds 0` is valid where the stop is seen.
- **The music.** While its start or end sound plays, every music request of the game's that plays is ducked
  (`pm_sound_duck`, 28 steps over 150 ms) - including the music the game's mode starts a moment after its START - and
  ramped back (400 ms) once the sound is over: `own sound: the game's music 78 turned down under call 1291`, then
  `... back up (call 1291 over)`.
- **The clips.** The game plays a clip of its own as many of its modes start and end, on the one surface, a moment
  after ours (Godzilla 1.16 Jet Fighter Attack: "fighter_intro" 55 ms after the START, "fighter_total" 41 ms after the
  STOP). The game's displays are never held back for a mode (PAD-353), so instead every one-shot clip the game plays
  in the 400 ms after ours plays ours in its place (`pm_clip_swap_next`, the co-op intro's swap of the clip's name,
  PAD-1114): the game's own start or TOTAL screen shows the user's video under its words. `clip swap: the game's own
  clip "fighter_intro" plays "intro4" in its place`. A looped clip (a background's) is never swapped.
- **Test path.** `/dump/game_mode.start` and `/dump/game_mode.stop` (the id in the file) call the game's own START and
  STOP of that mode (`pm_game_mode_start`, `pm_game_mode_stop`: the function its clock running out calls).

**Proven in the emulator** (hidden, muted; `C:\tmp\PAD-1537\job.sh`): Godzilla Premium/LE 1.16, a follower of Jet
Fighter Attack with a start and an end clip and sound: started 50 ms after the game's START, its clip in the place of
"fighter_intro", the game's music 78 ducked under its start sound and back up after it; ended on the game's STOP, its
end sound with the game's music 67 ducked, its end clip; a second start and stop the same way. The other builds of the
sweep (`mode_project.WITH_PROVEN`, 53 of the 69 ports) followed one of the game's modes: the C++ builds its START
and STOP twice (Iron Maiden on Fear of the Dark and John Wick on Job Assassination: the hurry-ups the PAD-710 sweep
used refuse a forced START; Deadpool, Iron Maiden and Venom refuse a second one in a ball, and the follower stays
out; Star Wars once - its STOP returns at once on a mode STARTed a second time in a ball, as its stopped byte +0x17
stays set, so nothing stops it but the ball's end). The plain-C titles: the game's start seen and the mode's clock
ending it (`PAD_TEST_PLAIN_START=1` in the game's environment lets the test path call a plain-C start with no claim;
rig only - X-Men's starts take the mode's object, so there only the start was seen, the test call hangs). Elvira 3
1.13 (PAD-1541) through the game instead: its one start is the House manager's, which takes the manager, so the test
call dies on a null; a game's House Lock started the selected House, the follower with it, its clock ended it. Not
offered: the older builds no card is left of to run (Stern keeps only the current one). Not measured: a game mode that ends at a drain (the emulator's Godzilla
did not end the ball on a lone drain): the follower ends with the ball, as every mode does, and plays no outro then;
a plain-C mode's completion ending it (the same COMPLETED audit or flag PAD-747's sweep saw).

## Mode Select: the player picks the mode (PAD-2107)

A tester asked for "a mode select screen (ie: Godzilla battle select)" on a game that has none. A mode file that
starts on `select` keeps its trigger, but meeting the count opens MODE SELECT instead of starting the mode:

```
name           POWERSLAVE
trigger        0x00000400 1          # the scoop, once
starts_on      select
select_title   PICK YOUR BATTLE      # the heading; none = CHOOSE A MODE
```

- **The list.** Every valid `select` mode whose count that shot met (and that may start: its starts, cooldown,
  `after` and `also`) is listed, up to 12, five rows on the screen at a time. Give the modes on one list the same
  trigger. The heading is the first listed mode's `select_title`.
- **The pick.** The flipper buttons move (and wrap), Action or Start picks; after 10 s the highlighted mode is
  taken. While the list is up the buttons are hidden from the game (`pm_button_hide`) and, where the title can
  (`PM_CAN_SCOOP`), the ball is held in the scoop (`pm_scoop_hold`, 9 s then). The picked mode starts as from its
  trigger; the trigger counts of every mode listed are cleared for that player.
- **Closing.** The ball ending, the game ending or another player up closes the list with nothing started. A mode
  already running when the shot is made keeps the list shut (the trigger counts stay met).
- **The screen.** The Modes tab writes the panel as a menu (`mode_menus.py`, node `PadMode_modeselect_Menu1` in the
  hud scene) whenever a form mode starts on select. A card without those screens still picks, unseen.
- **The log.** `mode select: open N modes ...`, then `mode select: picked i of N, NAME (why, after X ms)`.

## A mode in the game's Challenge list (PAD-615)

Stern's framework has a **Player Challenge** game on every Spike 2 title: the player picks it on the game's own
menu as a game starts (`PLAYER GAME MODE`, "press both flipper buttons to select game mode"), or every game starts
as one when the operator sets the service menu's `DEFAULT GAME MODE` (`AD_DEFAULT_GAME_MODE`: 0 standard,
1 competition, then one value per challenge). It is a ONE-BALL game: the game ends at the first ball's end.

Some builds name the challenges a player can pick, one game flag each, set at the game's start (from the pick, or
from `AD_DEFAULT_GAME_MODE` by the game-start handler, Bond LE `0xaca0c`: `FG_PLAYER_CHALLENGE_MODE_ACTIVE` (18)
and the pick's flag):

| build | the challenges (menu order = slot) | their flags |
|---|---|---|
| James Bond LE / Pro 1.06 | 0 Chaos at Crab Key (Dr. No multiball), 1 Ahoy Mr. Bond, 2 Goldfinger's Jackpot, 3 Duel on the Disco Volante, 4 Her Majesty's Secret Service (the wizard mode multiball) | 185-189 |
| Stranger Things 1.13, LE 1.12, LE 1.13 | 0 Demogorgon, 1 Send It Back, 2 Light the Fire, 3 Final Showdown | 144-147 (LE 1.12: 139-142) |

Each challenge's module starts it from a handler on the ball's start event (bus 38, the last broadcast of the
framework's ball start, after `ball_start` 37): `if (challenge game && its flag) start(...)` (Bond LE: Crab Key
`0x92e44` -> `0x92bd8`, Ahoy `0x207f0` -> `0x20530(1)`, Goldfinger's Jackpot `0xbd6f8`, Disco Volante `0x7e2d8`,
HMSS `0x1d9a24` -> `0x1d97e0(1, 0)`). `portchallenge.py` (command line: `challenge_lines.py <game ELF>`) finds
those handlers by that shape and writes the port lines; a derived port gets them the same way:

```
value challenge_on_flag   18
site  challenge_go_<n>    <the handler> <its first two words>
value challenge_flag_<n>  <the pick's flag>
text  challenge_name_<n>  <its name, from the flag's>
```

The runtime hooks every handler (`hook_veto_n`, refused with the handler's own 1). A mode CLAIMS a challenge
(`pm_challenge_claim(slot, on_pick)`, or `pm_challenge_named("Ahoy Mr. Bond")` for its slot): in a challenge game
with that pick, the hook calls `on_pick(slot)` on the game's thread at the moment the game would have started its
own, and the game's own does not start (on_pick returning 0 lets it). Not a challenge game, another pick, or nothing
claimed: the handler runs as it always did. `pm_challenge_seats(slot, n)` lets players who are logged in by phone
join that game up to n: the game's own add takes them, credit and all, so their names and pictures are on the
score panels and the match screen (PAD-2844). The menu cannot grow; a mode takes a challenge's place under that
challenge's name. **The game still ends the challenge game at the first ball's end** - proven with nothing of the
challenge's own running: Bond LE, `DEFAULT GAME MODE` Ahoy and the handler never letting Ahoy start, the first drain
past the ball save ended the ball and `GAME OVER` followed. A one-ball game whose challenge never ran also has no
challenge ball save (Ahoy's is its own 60 s, `AD_AHOY_MR_BOND_WIZARD_MODE_CHALLENGE_BALL_SAVE_TIMER`, set by its
start): give the mode a ball save of its own if it wants one.

**A challenge game of 2-4 players** (PAD-696): every player plays the pick in turn, one ball each. The runtime keeps the
game's pick for the whole game, and each later player's first ball is handed to the mode as player 1's was (`challenge:
player 2's turn - the game's pick (...) again, for this player's ball`): `on_pick` is called again and the mode starts
for that player. Their mode's end ends their ball; GAME OVER follows the last player's. Before this only player 1 got
the mode and the others played the game's ordinary play. Emulator-proven, the stock cards with a mode file's own
challenge: Godzilla LE 1.16's MODE CHALLENGE with 4 players, Bond LE 1.06's start menu with 2.

**In a mode file:** `challenge <n>` (0-7) in place of the trigger: the file needs `seconds` but no trigger, and only
the pick starts it (on the tick after the pick; a pick while it runs is taken and restarts nothing, a pick while
another of our modes runs starts it when that one ends, the ball ending first lets the pick lapse). A word, `-1` or
a number above 7 logs and claims nothing; a port with no challenge list logs `NOT claimed`. **On the Modes tab:**
Mode > Starts on > *a challenge game of* <challenge>. **In blocks:** the When block *When the player picks the
challenge* <challenge> (its script runs on the tick after the pick: put Start the mode in it; the mode claims the
challenge as it loads).

**Proven** (emulator, 2026-10-19, the stock cards, hidden, muted; the game made a challenge game by its own
`DEFAULT GAME MODE`, set live by the rig instrument `ch615.c`: the adjustment's live value and its check byte
~(sum of its 4 bytes); a control run with the same setting and no mode started the game's own challenge every time):
Bond LE 1.06 (a mode file on challenge 1: `START (challenge pick)` 8 ms after the pick, Ahoy's flag 85 never set,
the drain ended it and the game; a blocks mode lit by its film and holding Ahoy the same), Bond Pro 1.06, Stranger
Things 1.13, LE 1.12 and LE 1.13 (challenge 0, Demogorgon). `mode_project.CHALLENGE_PROVEN` lists them.

**Our names, and challenges of our own: the game's start menu (round 2, Bond LE/Pro 1.06).** Holding both flipper
buttons in attract opens `CHOOSE YOUR MODE OF PLAY`: one entry at a time (STANDARD / NORMAL PLAY, COMPETITION, then
CHALLENGE over each challenge's name), the flippers to change, Start to select. One function of the game's (LE
`0xaccb0`; the Pro its own) builds the list on its own stack - 12-byte entries `{u32 kind, u16 caption message, char
*name}` from `sp+388`, the count at `sp+92` - and then runs the menu; the next local is at `sp+496`, so the list holds
**9 entries**. Bond's own take 7 (Standard, Competition, the five challenges; Tournament and DJ Mixer when switched on
would take two more), which leaves room for **2** of ours. Kinds: 0 Standard, 1 Tournament, 2 Competition, 3-7 the
challenges (names: messages 2882-2886, caption 1921 CHALLENGE), 8 DJ Mixer. Picking jumps on `kind - 1` (`ldrls pc`
on `cmp #7`): 3-7 set flag 18 and the challenge's flag; anything else is a standard game.

`portchallenge.py` finds both points by their words and writes, with the offsets read off the code:

```
site  challenge_menu      0x000ace80 0xe2400001 0xe3500005    # once the list is built (sub r0,r0,#1; cmp r0,#5)
site  challenge_menu_pick 0x000adf74 0xe2433001 0xe3530007    # the jump on the chosen kind (sub r3,r3,#1; cmp r3,#7)
value challenge_menu_list_at   388
value challenge_menu_count_at  92
value challenge_menu_cap       9
value challenge_menu_kind      3
value challenge_menu_caption   1921
```

Both are plain hooks (the logger sees the menu function's stack above the six words the trampoline pushes, and may
change the saved r3). At `challenge_menu` a challenge a mode holds gets the name `pm_challenge_title(slot, words)`
gave it (the menu's lettering: capitals), and each challenge `pm_challenge_add(words, on_pick)` added is appended
(kind `0x100 + k`, the game's own caption) while there is room; the rest are logged once (`no room for ...`). At
`challenge_menu_pick` (the game runs it on every frame of the menu) one of ours is remembered and its kind made 3, so
the game makes a real one-ball challenge game - to the game, Chaos at Crab Key's; at the ball's start Crab Key's own
handler hands it to the mode's `on_pick` instead (`challenge_veto`), so Crab Key never starts. A mode file says
`challenge new` (its `name`, or `challenge_name <words>`, on the menu); a mode file taking a challenge (`challenge
<n>`) shows its name in that challenge's place. The Modes tab: Starts on > a challenge game of > *A new challenge of
its own*; blocks: the same choice in *When the player picks the challenge*.

Proven (emulator, 2026-10-19, the stock cards, hidden, muted; both flipper buttons held 3 s in attract): Bond LE 1.06
- YOLT WIZARD (`challenge new`) the 8th entry, DAF WIZARD (`challenge 1`) in Ahoy's place under its own name; YOLT
picked: `START (challenge pick)` at the ball's start, the game's Ahoy not started, `GAME OVER` after the ball; three
of our own: 9 entries and `no room for EXTRA WIZARD`, the last entry picked and started; the control with no modes:
7 entries, Ahoy picked and the game's own Ahoy played. Bond Pro 1.06 (flipper buttons 62/63): the same.
`mode_project.CHALLENGE_MENU_PROVEN`. Stranger Things' menu is other code: there a mode takes a challenge's place under
the challenge's own name, and cannot add one.

**Every build of Bond's generation (PAD-619).** The same start menu is on Aerosmith, Avengers, Batman 66, The Beatles,
Deadpool, Guardians, Iron Maiden, JP The Pin, Led Zeppelin, The Munsters, Rush, Star Wars ELG, Stranger Things and
Sword of Rage, every version: one function builds the list on its stack (12-byte entries, or 16 on The Beatles, Led
Zeppelin, Rush and Sword of Rage: the same three fields and a word more), reads the buttons every frame and, as the
selection is shown, jumps on its kind to set the game's mode flags. `portchallenge.menu_generic` finds it by those
two points and reads off the code, per build:

```
site  challenge_menu      <the every-frame point: mov rX, r0 ; tst rX, #0x80 - the buttons just read>
site  challenge_menu_pick <the kind jump: sub r3, r3, #1 ; cmp r3, #N>
value challenge_menu_list_at   <the list: the last stack address taken before the index maths, less the load's offset>
value challenge_menu_count_at  <the count: what the cursor's wrap past the last entry reads>
value challenge_menu_cap       <room: up to the first local object above the list the function hands a call>
value challenge_menu_entry     12 | 16
value challenge_menu_kind      <the kind ours become>
value challenge_menu_slot      0 (challenge 0's kind: ours stop it) | -1 (the plain challenge game)
value challenge_menu_caption   <CHALLENGE: the first after CHOOSE YOUR MODE OF PLAY - 1921, 1911 or 1901 by era>
site  challenge_balls     <the framework's balls-per-game getter>
data  game_flags / value game_flags_at / data game_flag_count   <the flag bitmap, from the flag functions>
```

What each kind does is read the same way: the calls of the game's flag-set function in its case. A kind setting only
the challenge game's flag is the **plain** challenge game - on most of these builds the entry the menu adds only once
Stern Insider Connected has sent a challenge (its name is the download's), so the menu never shows it on a machine
without one. A kind setting it and one flag more is a **named** challenge: Rush (Cygnus Book 1 / 2, 2112: flags 29-31;
LE 1.18: 24-26 with 16 for the challenge game) and Sword of Rage (Retro, Ransom: 67/68) have no handler of the shape
above, so `challenge_lines.py` names them by their flags alone:

```
value challenge_flag_<n>  <its flag>            # no site challenge_go_<n>
text  challenge_name_<n>  <its name, from its flag's: Cygnus Book 1, 2112, Retro>
```

The runtime takes those **as the ball starts**: on the game's dispatch of the port's `event ball_start` (its thread,
before any handler of the game's runs), a challenge game with a held challenge's flag set has the flag cleared - the
game's own challenge then sees no pick and never starts - and the holder's on_pick called. A challenge of the modes'
own becomes `challenge_menu_kind`: the plain one where the menu has it (nothing of the game's to stop: the ball's
start hands it to the mode), else challenge 0's (Rush, Sword of Rage: its flag cleared as the ball starts; Stranger
Things: its handler hands it over, as on Bond). The every-frame site appends ours only while the list does not
already hold them, and copies a 16-byte entry's fourth word from the entry ours stand in for.

**One ball.** The plain challenge game does not end after one ball by itself: its length is the Insider challenge's
(Deadpool Pro 1.16, flag 18 alone: ball 2 followed). `site challenge_balls` - `push {r4, r5, lr} ; mov r5, r0 ; sub sp,
sp, #12 ; mov r0, #<AD_BALLS_PER_GAME> ; bl ...`, the same on every Spike 2 build - is hooked to answer 1 from the
moment a mode takes a challenge game until the next game starts, so every challenge game a mode plays is one ball,
as Bond's own are. PAD-1330: a Spike 3 program builds that getter into each of its callers - the whole-function ones
are `site challenge_balls` / `challenge_balls_2` as before, and each copy inside a function is `site
challenge_balls_at_<k>` (k 0-3: the compare of the ball number with it) with `value challenge_balls_at_<k>_reg` (the
register holding it, hook_full's numbering: x19 = 19), which the runtime sets to 1 there (Star Wars ELG 1.10's Spike 3
port: four of them).

Proven (emulator, 2026-10-19, the stock cards, hidden, muted): Deadpool Pro 1.16 - two of our own on the menu
(CHALLENGE over MERC WIZARD and TACO RUN), MERC WIZARD picked: START (challenge pick) as the ball started, GAME OVER
after the one ball. Rush Pro 1.19 - Default Game Mode 2 (Cygnus Book 1) with a mode on challenge 0: START as the ball
started, flag 29 cleared, the game's Cygnus intro (flag 37) never set, GAME OVER after the ball; the control started
the game's own (flags 29, 37). The start menu on every build of the generation: the rigbatch job
(`C:\tmp\PAD-619\job619.sh`) opens the menu, steps to the mode's own entry, starts it, plays one ball and drains -
`mode_project.CHALLENGE_MENU_PROVEN` lists each build that passed, with the entries its own menu took.

**The other titles (PAD-619).** Each other kind of challenge and menu has a route of its own in
`portchallenge.find` (docs/plans/pad619_challenges.md has every build's numbers):

* **A challenge by the game-play mode's index** - Godzilla, Jaws, John Wick, Metallica (the framework's
  `GamePlayModes`: the current mode is the singleton's word +8; the table's 28-byte entries read off its constructor)
  and Venom (the adapter keeps the current mode in a global, +4, and each mode's flag and name in u16 arrays). A
  challenge there sets the challenge game's flag alone; which one is the index:

  ```
  data  game_play_modes     <the singleton / global>
  value game_play_mode_at   8 | 4
  value challenge_mode_plain  1 | 0          # Standard: what a mode's challenge game plays instead
  value challenge_mode_<n>  <the challenge's index>
  text  challenge_name_<n>  <its name, from its own message: 4th of July, Red Circle Reckoning, Challenge Mode Low>
  value challenge_name_msg_<n>  <that message: the start menu shows the mode's name there>
  ```

  The ball's start takes a held one by setting the index to Standard's. Godzilla's two (King of the Monsters and
  its Time Attack) have flags of their own (40 / 41) and are taken by them, as Rush's. Jaws' Default Game Mode cannot
  pick its challenges (they unlock with shark teeth): the rig makes one as the start menu's pick does, by setting
  the index in attract.
* **Start menus of other shapes** - Elvira's count lives in r5 for the whole loop (`value challenge_menu_count_reg`:
  the frame is hooked with every register saved); Star Wars LE/Pro picks with a compare chain and has no challenge
  kind at all; Foo Fighters, Mando 1.45 and Jurassic Park LE/Pro apply the shown entry live and Start only leaves
  the menu (20-byte entries on Mando and JP; Mando LE 1.44 keeps its buttons and cursor in registers, reads the
  buttons at the loop's foot and its pick as a byte); TMNT's entries are 24 bytes with the kind at +4, and its
  challenges are locked until a player unlocks them (Start on a locked one plays Standard), so ours play as
  Standard there too. Where the menu has
  no challenge kind, ours play as Standard (`value challenge_menu_kind 0`, `value challenge_menu_sets_on 1`): the
  pick is hooked where r3 points into the entry (`value challenge_menu_pick_back`), ours is made Standard's kind in
  the entry itself and known after by the name it points to, and the ball's start hands the game to the mode -
  one ball, as every mode's challenge game. Other layouts name their fields: `value challenge_menu_kind_at`,
  `challenge_menu_caption_at`, `challenge_menu_caption2_at`, `challenge_menu_name_at`.
* **One entry for every mode (PAD-686)** - Godzilla Premium/LE 1.16's start menu lists game-mode table indices
  (u32s on its stack, room for nine), not entries of its own, so thirteen modes would not fit. The runtime appends
  ONE more entry, King of the Monsters' own index a second time, at a point inside the menu's loop:

  ```
  site  challenge_menu_frame             <inside the loop, past where it jumps back: the buttons in a register>
  value challenge_menu_frame_buttons_reg 5      # left flipper bit 4, right bit 2
  value challenge_menu_frame_cursor_reg  6
  value challenge_menu_frame_list_at     300    # count at 64, cap 9
  value challenge_menu_frame_entry       4      # the index the entry repeats
  value challenge_menu_slot              0
  data  game_play_modes                  0x007b2814
  value challenge_mode_plain             1
  value challenge_menu_sets_on           1
  ```

  With the cursor on it the name message (`challenge_name_msg_0`) letters the mode shown, and a flipper press steps
  to the next or previous mode instead of moving the cursor; past the last (or before the first) it moves on as the
  game's own would. The menu applies the entry under the cursor live and the game applies the picked index's flags
  again as the game starts, so a pick left on King of the Monsters starts its battle with the game and the mode is
  refused ("a battle is running"): on our entry the pick is Standard's and flag 40 cleared, and the menu's pick alone
  makes it the mode's one-ball challenge game. Back onto the game's own entry, index 4 and flag 40 again.
  Proven (emulator, 2026-10-22, David's Heisei card with 13 modes, hidden, muted): the entry stepped through all 13
  names and on to STANDARD; JET JAGUAR, KING KONG and OXYGEN DESTROYER picked, each START as the ball started, one
  ball; MODE CHALLENGE then left back onto KING OF THE MONSTERS played the game's own challenge (its battle, no mode).
  PAD-1369: the Spike 3 index menus (Fallout LE, Pokemon LE, Star Wars 2025 LE / Pro, Transformers LE) take the same
  entry at Prolonged Competition's frame point, hooked after the frame's press moved the cursor
  (`value challenge_menu_frame_moved 1`: the press is read off the cursor's change, and while a mode is left to step to
  the cursor is put back); their list and count may be in registers (`challenge_menu_frame_list_reg`, `_count_reg`) and
  Pokemon keeps a copy of the last index (`_last_at`). Three of the five have no challenge of their own to repeat, so
  the entry is Standard's index again on all five: `challenge_menu_slot -1`, `challenge_menu_sets_on 1`, and the
  runtime letters Standard's caption (`value challenge_menu_frame_caption_msg`) with the game's own CHALLENGE (`value
  challenge_menu_caption`) and its name (`value challenge_menu_frame_name_msg`) with the mode's. Proven on all five
  (emulator, 2026-11-17): the game's menu showing CHALLENGE / the mode's name, picked, one ball, GAME OVER.
  PAD-2844: King Kong 1.01, Jaws 1.02, John Wick 1.02, Metallica Remastered 1.04 / 1.05, X-Men 0.98 and Godzilla Pro
  1.15 take it too, as Standard's index again, from the lines their ports already had for Prolonged Competition
  (`portchallenge.frame_entry_lines`). Venom 1.07 and D&D 1.11 have a Prolonged Competition of their own and a menu
  shaped as no other, so `portchallenge.own_comp_menu_lines` reads theirs off the program; the hook sits before the
  button tests, whose `tst ; beq` cannot be moved. D&D's entries are 8 bytes, {index, offered} (`value
  challenge_menu_frame_stride 8`): the runtime works on the plain indices and writes the pairs back. `value
  challenge_menu_own_only 1` on all of these: the menu is proven with the modes' own challenges only, so Practice Mode
  keeps to the BALL line and the Start Menu tab leaves the menu alone.
* **An object menu (PAD-2844)** - Bond 60th LE 1.11's start menu is an object its own add function fills
  (`comp_menu_obj_built`, `comp_menu_obj_add_fn`, `comp_menu_obj_pick`, Prolonged Competition's). `value
  challenge_menu_obj 1` has the runtime call that function once for each challenge of the modes' own, as Standard's kind
  captioned CHALLENGE, and read which one the menu shows every frame.
* **No challenge at all** - King Kong 0.97 / 1.00 and D&D 1.00 / 1.10 have none among their game modes and no menu entry
  ported: their profiles say so.

The older builds (Batman 66 1.13, Iron Maiden LE 1.16, ...) dispatch the ball's start before the game's: a pick taken
in the last 2 s survives the game's start, and also has `site challenge_balls_2` (a per-player sum of the setting)
answer 1. A port without a `game_over` event is proven by a `ball_end` and then in_game last going to 0 with no second
ball - the end-of-ball call flickers in_game to 0 without ending anything, so in_game alone is not proof.

The ball's end asks the extra-ball test (`site challenge_extra_ball`, one shape on every build: the count byte, non-zero
takes one and the ball is played again) before the balls-per-game getter. An extra ball earned in a mode's challenge
game is not played: the runtime has the test say none while one runs (Star Wars ELG 1.10 played one as a second ball).

On Star Wars LE/Pro 1.31 a ball that reaches the mission select just as a mode's challenge ends the ball stops on
"USE THE ACTION BUTTON TO SELECT YOUR MISSION" until the player picks: the countdown does not run while the ball ends.
Picked, the game finishes the ball and the game as usual.

**The challenge's end ends the ball (PAD-630).** The game's own challenge, once it is over, ends the ball: Ahoy Mr.
Bond's ending (LE `0x1cda4`), in a challenge game, clears its running flag and calls the framework's "end this ball
now" (LE `0x3f79bc(1, 1)`: the status bits `0x202`, the flippers and devices off by bus 177, as the game's wizard
endings do), so the ball drains dead and `GAME OVER` follows. A mode that took the pick left the ball live, and the
game's own modes could start before the drain. So when THE MODE THAT TOOK THIS CHALLENGE GAME'S PICK ends (its clock,
its own end, a stop) outside a ball end, the runtime calls the same function, and nothing of ours begins again in
that game (`not started: this challenge game's challenge is over`); a mode ended by the drain needs no call. The
site, found by its words (`movw/movt r2` the status, a push, `ldrh r3,[r2]`, `orr #0x200`, `orr #2`, `strh`; one
per build):

```
site  challenge_end_ball  0x003f79bc 0xe305211e 0xe3402082    # Bond LE 1.06 (Pro 0x2665b0, ST 1.13 0x2bd8d4, ...)
```

A port without it logs `this port has no challenge_end_ball, so the ball plays on`.

Proven (emulator, 2026-10-19, Bond LE 1.06 stock card, two challenge games in a row from the start menu): a mode
file on its clock, and a blocks mode (`challenge new`) ended by its last shot (its Super Jackpot award, clip and
sound still played). Before: the ball stayed in play after the end, slings scored, and the game's Goldfinger's
Jackpot and a 2-ball multiball could start. After: the game left play at once (status `0x0202`), nothing scored,
both refused (`no game`), and the next challenge game started its mode.

**The challenge ball's launch, and its start as every other ball's (PAD-643, luvthatapex, Bond LE).** A challenge
game's ball waits in the shooter lane as the mode starts. The game's own challenges play their start and launch it;
a mode's left it for the player, under the mode's start clip. And Bond's skill shot - with it the left flipper button
held at the launch opening the top control gate to the loop - is set up at the ball's serve only OUTSIDE a challenge
game (its bus 34 handler, LE `0x18dd50`: `bl <challenge game?> ; cmp r0, #0 ; bne <out>`, then flags 156-159 and the
super skill shot's process, which keeps `0x81eb90 + 10` at 3904 while the button is held; at the launch the gate's
decision `0x1aff18` opens the gate, device 9 coil 6, for 20 s). So two things, per build (`portchallenge.launch_lines`
/ `plain_lines`):

```
site  ball_launch         0x003f382c 0xe92d4010 0xe30b44d4    # the framework's launch-button handler (bus 197)
value ball_launch_flag       12                                # FG_MBDEV_AUTO_PLUNGER_BALL_IN_DEVICE
value ball_launch_wait_flag  13                                # FG_MBDEV_AUTO_PLUNGER_PLAYER_CONTROL
site  challenge_plain_0   0x0018dd50 0xe92d4038 0xe1a05000    # Bond's skill shot set-up (LE; Pro 0x18c560)
```

The launch handler fires the auto plunger when a ball waits in it and does nothing otherwise; it has one shape on
every Spike 2 build with challenges (61 of them, one hit each). When the mode that took the pick begins, the runtime
calls it for the player, from the tick, every 500 ms while one of the two flags says a ball waits (for 10 s at most: the player-control flag can come before the ball reaches the plunger):
by default once the mode's start clip is over (from 1.5 s after it began, while no clip of ours plays; 30 s at
most; at once with no start clip), else a set time after the mode began, or never. `pm_challenge_launch(slot, ms)`
says which for a challenge the calling mode holds or added: `PM_LAUNCH_CLIP` (0), `PM_LAUNCH_PLAYER` (-1), or ms. A
mode file: `challenge_launch clip | player | <seconds>` (1-60). The Modes tab: under Starts on > a challenge game of,
*its ball launched* when its start clip is over / a set time after it starts / by the player. Blocks: the When the
player picks the challenge hat's second choice. Logged: `challenge ball: launched for the player (its start clip

**Versions of a challenge (PAD-2078).** `pm_challenge_version(slot, base, words)` puts one of the mode's challenges behind another: the MODE CHALLENGE entry shows `base`, Action on it opens a step with NORMAL and each version's words, the flippers walk them, Action takes the one shown and Start begins it. With none taken Start begins `base`; leaving the entry or the menu forgets the pick. Where the menu lists every challenge as an entry of its own, or the port names no Action button, the version stays an entry of its own.

**Menu folders (PAD-1715).** Where the start menu has one MODE CHALLENGE entry that steps through the modes with the flippers (Godzilla), 32 challenges of its own are too many to walk. `pm_challenge_folder(slot, words)` puts a challenge the calling mode added into a folder of that entry (at most 23 letters, A-Z, 0-9 and punctuation; shown in capitals): the entry shows the folder as one step among the modes in none, at the place of its first mode, and the menu's hint line says `USE FLIPPERS TO CHANGE / ACTION TO OPEN`; Action on it opens it (the menu stays); the flippers then step through the folder's modes, a press past either end shuts it again (the cursor back on the folder), and Start begins the one shown. Leaving the entry shuts it too. Action and Start on a folder are the folder's at the switch drain (`coop_hides`, as the style step's Action, PAD-1449): the game never sees the press, so its menu stays up - Godzilla LE 1.16's menu leaves for attract on either press even when the game start it began is held back, and its Start never reaches the menu's own button poll (emulator). So a Start on a folder does nothing, and folders are only where the Action button is known (coop.cfg `action`; elsewhere every mode is a step of its own). A game start the menu did not make (its frame gone for over 3 s) plays no pick the entry left behind. A menu whose entry moves its own cursor (`moved`, Spike 3) shows every mode as a step of its own, as before. Blocks: the When the player picks the challenge hat's *in the menu's folder* box, for a new challenge of its own. Logged: `challenge menu: MODE CHALLENGE shows VIDEO MODES, a folder - Action opens it (14 of 15)`, `challenge menu: Action on a folder of MODE CHALLENGE - opened, kept from the game ...`, `challenge menu: MODE CHALLENGE shows BAY RUN (4 of 4 in VIDEO MODES)`, `challenge menu: Start on the folder VIDEO MODES of MODE CHALLENGE - kept from the game, nothing begins (Action opens it)`. The runtime has room for 32 challenges of its own (`N_OWN_CHALLENGE`).
over, 2021 ms after its mode began)`, or why not. Where no ball waits in the auto plunger at all (Led Zeppelin LE / Pro 1.22: the challenge game's first ball goes to the shooter lane for the player's plunge, the auto plunger only takes the later ones, which the game launches itself) it logs `no ball waited in the auto plunger` and leaves the ball to the player.

Each `challenge_plain_<k>` (0-3) is wrapped (`hook_wrap`): in a challenge game a mode of ours took - or is about to
take (its pick made on the menu, or a held challenge's flag set) - the runtime clears the challenge game's flag for
the call and sets it again after, so the handler runs as at a standard ball's start; anything else passes straight
through. Only Bond LE / Pro 1.06 have one: no other build's skill shot asks the challenge flag that way (PAD-643
sweep of the 69 programs).

Proven (emulator, 2026-10-20, Bond LE 1.06 stock card, the owner's BON APPETIT blocks as `challenge new`, picked on
the start menu, the left flipper button held from the mode's start; C:/tmp/PAD-643 run_a1.sh / run_b1.sh, rig/ch643.c):
after - the skill shot's flag 156 and the left-flipper word 3904 at the serve, the trough eject 0.9 s later, the auto
plunger (node 8 coil 4) 2.0 s after the mode began, `launched for the player`, and the top control gate (node 9 coil
6) pulsed and held for 20 s 100 ms after the launch; the mode's screen stayed on the glass. Before (main): none of
it - no skill shot flags, the gate never moved, and the ball was still in the shooter lane 70 s later.
The same blocks with a 4 s start clip (`clip full` in When the mode starts): the clip at +0.52 s, the launch at
+4544 ms, as it ended. `launch 6`: launched at +6013 ms. `launch player`: `the player launches it (its mode says so)`
and the ball still in the lane 40 s on. Bond Pro 1.06 (left flipper button 63 held): `0x0018c560 runs as at a
standard ball's start`, flag 156, the launch at +2010 ms and the top control gate (node 9 coil 6) 100 ms later.


**Its own high score (PAD-640).** The game keeps a champion per challenge (`CHAOS CHALLENGE`, `AHOY CHALLENGE`,
...; the service menu's `CACK CHALLENGE CHAMPION` and the rest), and a challenge game's score that beats it goes in
there, the initials entered under the challenge's name. A challenge of a mode's own plays, to the game, as Chaos at
Crab Key's, so its score went in as the `CHAOS CHALLENGE` champion; a mode in a challenge's place filed its scores
under that challenge. Now a challenge game a mode took keeps the MODE'S high score: the initials entry, when the
game's score beats it, is under the mode's name (the menu's, in capitals), and the game's own champion is not
touched. The game keeps its champions in one framework (Bond LE/Pro 1.06 and Stranger Things alike): categories
`1..` (`HIGHEST SCORES`, `COMBO CHAMPION`, ..., one `<x> CHALLENGE CHAMPION` per challenge, in the menu's order), 36
bytes each in one table (`{per-player bytes, score getter, reset, compare, qualify, fn, char **titles, u16 *entries,
flags}`, Bond LE `0x7c3980`, the count at `0x5f7f08`), each a list of score entries (`{u32 record, char *initials,
char *name, fn, fn, char *title, char **titles, u16 kind, u16 default-score adjustment, ...}`); a record is 96 bytes:
the initials at +32, the score u64 at +72, `~(the byte sum of the first 88)` u16 at +88. At the game's end one
function (LE `0x4e87dc`, between the game's other game-over calls at `0x1e29cc`) compares each category's score with
its records - in a challenge game the game lets only the pick's challenge through - and runs the initials entry under
the entry's title for each one beaten. `portchallenge.py` writes:

```
site  challenge_scores       0x004e87dc 0xe92d4ff0 0xe24dd0bc    # the end-of-game high scores (wrapped, hook_wrap)
site  challenge_score_entry  0x004e7d10 0xe1a03000 0xe3050750    # (category, n) -> the score entry (called)
value challenge_scores_cat_0  10                                 # DR. NO CHALLENGE CHAMPION ... _4 14 (Stranger Things 9..12)
```

While that function runs for a challenge game whose pick a mode took, the runtime points the challenge's entry at a
record of the mode's own and its title at the mode's name, and puts all three back when it returns. The modes'
records live in `/dump/pad_challenge_scores` (one line each: the record's 96 bytes in hex, a space, the name), a
mode's first one the entry's default initials and a score of 0 (so the mode's first scoring game is its champion).
Two modes under one name share one; the attract mode shows each mode's champion (below, PAD-660). A
port without the lines files the score under the game's challenge, as before, and logs nothing new.

Proven (emulator, 2026-10-20, Bond LE 1.06 stock card, hidden, muted; a blocks mode `challenge new` picked on the
start menu, two challenge games in a row): the first, 14,708,650 points, came to `PLAYER 1 - Enter Initials` under
`BON APPETIT` (the mode's record was its first: 0, MXV) and kept `14708650, AAA` in `/dump/pad_challenge_scores`; the
second read it back and the same score left it standing. The game's own `CHAOS CHALLENGE` record (`0x812ed8`: 25,000,000,
MXV) read the same before, between and after both games. The control on the released runtime: the game's own
`CHAOS CHALLENGE` initials entry, as reported.

**In the attract mode (PAD-660).** The attract mode shows the game's champions one page each (`CHAOS AT CRAB KEY
CHALLENGE` / `CHAMPION` / the initials / the score, ... `HMSS CHALLENGE`); a mode's champion was kept but never shown.
The attract mode runs a list of pages, each a process of the game's own (Bond LE's list `0x7a6864`: `{shown?, page}`
pairs); a champion page reads its champion ONCE, before its first frame - the record (`(category, 0)`'s, with its
check), the entry's score text, and its title, a message (`HMSS CHALLENGE` is message `0xf70`) - and then only draws
frames, yielding between them, until its time is up. `portchallenge.page_lines` finds the LAST challenge's page
(`push {r4-fp,lr}; mov r0,#<cat>; ...; bl <record>; ...; mov r0,#<cat>; bl <entry lookup>`), the message lookup its
title calls (two or three calls with one id) and the yield its frame loop calls (`movw/movt r3 <proc list>; add
r1,r3,#12`):

```
site  challenge_page        0x001d6358 0xe92d4ff0 0xe3a0000e    # HMSS's champion page (wrapped, hook_wrap)
site  challenge_page_text   0x0038c6cc 0xe92d4008 0xe3083474    # the message text lookup (wrapped: the title)
site  challenge_page_yield  0x002fd144 0xe3063df8 0xe3403082    # the frame yield (hooked: the record put back)
value challenge_page_cat    14
value challenge_page_title  3952                                # Stranger Things: FINAL SHOWDOWN CHALLENGE, cat 12
```

The wrapped page runs the game's own first, as it was; then, in the same process, the game's page again for each
mode now on the challenge list (one that took a challenge's place, under its menu name, or one of the modes' own)
whose record in `/dump/pad_challenge_scores` has a score: the category's entry points at a copy of the mode's record
and the title message says `<NAME> CHALLENGE` (the name alone when that is longer than the game's longest title, 27
letters, or already ends in CHALLENGE) - until the page's first yield, where the game's record is put back: the
page's OWN yield (the game's current process, the yield's list head + 4, is the page's), since the game's other
processes run on threads of their own and yield meanwhile (the first rig run, putting back at any yield, showed the
mode's record under HMSS CHALLENGE). The page reads nothing of the record after its first frame,
so the game's record is never read or written for a mode's page; a page cut short (a flipper button, a game start) is
cut at a yield, when it is already back, and the end-of-game high scores put it back first too. The modes' pages
follow the last challenge champion's in its slot of the list (the game's other pages and their order are unchanged),
and only while the game shows its champions at all (its record must check; the champions adjustment). A port
without the lines keeps the mode's champion and does not show it.

Proven (emulator, 2026-10-21, hidden, muted): Bond LE 1.06 stock - a mode's own challenge (`BOND VS SUMO`) picked on
the start menu, its game's 6,216,920 entered as `BOND VS SUMO`'s new high score, then the attract mode's champion pages:
the game's five as before (`HMSS CHALLENGE` still 25,000,000 GG, the game's records unchanged all run), then `BOND VS
SUMO CHALLENGE` / `CHAMPION` / `A` / `6,216,920`, then the attract mode went on. Stranger Things LE 1.13 stock - a mode
in Final Showdown's place, its record seeded: `FINAL SHOWDOWN CHALLENGE` BRE 25,000,000, then `SUMO TEST CHALLENGE` /
`DAV` / `12,345,670`. The first Bond run put the record back at ANY yield: the mode's record showed under
`HMSS CHALLENGE` - hence the page's own. The control on the released runtime: no page of the mode's.

**On every Spike 2 game (PAD-663).** Every Spike 2 build keeps its champions in the same framework - one category
table (category 1 is HIGHEST SCORES on all of them), the entry lookup and one end-of-game function - but most keep no
champion per challenge, so a mode's challenge game went in under the game's own: HIGHEST SCORES, a challenge of the
game's (Avengers' `BATTLE ROYALE CHALLENGE SCORE #3`) or the one CHALLENGE CHAMPION (Mandalorian, Venom). Before
the end-of-game function files a player under a category's entry it asks the bus, the same code on every build:

```
mov r0, #0x5b ; add r1, sp, #0x48 ; ... ; bl <dispatch> ; cmp r0, #0     ; {player, category +2, entry +4} at sp + 0x48
```

and the game's own handlers say no to what does not belong to the kind of game played. The port names that call:

```
site  challenge_scores_gate  0x00392080 0xebff5412 0xe3500000    # Avengers LE 1.10: the bl (hook_call)
value challenge_scores_gate_id       91
value challenge_scores_gate_cat_at   2
value challenge_scores_gate_entry_at 4
value challenge_scores_cat   1                                     # HIGHEST SCORES: every challenge game's place
```

In a mode's challenge game the category's first entry (`challenge_scores_cat_<n>` where the build has one per
challenge, else `challenge_scores_cat`) points at the mode's record as above, its award (entry +0x20: what beating the
GRAND CHAMPION wins) is off for the call, and the gate answers yes only for that entry and no for every other: the
game's own champions and high scores are not touched by a mode's challenge game at all. The initials entry says the
mode's name (`PAD CHALLENGE`). The score belongs to the game its mode began in: Avengers starts the ball, where a
menu pick is taken, before it counts the game's start.

The attract mode: Bond and Stranger Things show a page process per category (PAD-660's route above, also Aerosmith
and Guardians on their last such category). Most builds show every champion through ONE page function instead,
called once per category and returning when the page's time is up - `page(object, category, n, frames, ..)`
(Avengers, Deadpool, Godzilla), `page(category, n)` (Batman 66), `page(category)` (Foo Fighters, John Wick). It
reads the entry's record and its title (the entry's titles list, +0x18, or the entry's own title callback, +0x10):

```
site  challenge_pages_0     0x000214d8 0xe307c8c4 0xe340c075    # Avengers LE 1.10 (it opens with movw/movt ip)
```

The site is the function's first word, before the push where the function sets a register up first: Avengers'
`movw ip ; movt ip`, Sword of Rage's `movw ip ; movt ip ; ldr ip, [ip]`, TMNT's two pairs and a load. Wrapped at the
push, the page runs with that register unset (Sword of Rage crashed in the attract mode).

A build may have more than one function of that shape (Deadpool, Batman 66, Jaws, The Beatles): all are named,
`challenge_pages_0` .. `_3`, and the runtime follows the one the attract mode calls. Jurassic Park The Pin shows
HIGHEST SCORES one row per page, each a small function of its own handing the entry to a page body that reads its
titles: the GRAND CHAMPION's row page is named with them. Teenage Mutant Ninja Turtles and Venom show their other
champions on bespoke pages (the title is in the scene), and HIGHEST SCORES on one list page of five rows, each row
asked of the category's list:

```
site  challenge_list_page   0x000301e8 0xe30b3afc 0xe30d16f0    # TMNT LE 1.59: HIGHEST SCORES' list page
```

The runtime shows no mode's champion on that page: its headings are fixed, so the champion would read as the machine's
GRAND CHAMPION. The score is still kept.

The wrapped page runs the game's own call first, noting (the entry lookup, logged on the same thread) which category
it showed. After the call for the lowest category the attract mode shows (its cycle's first page, the grand
champion's where it has one) the page is called again with the same arguments, once per mode with a champion, the
category's first entry pointed at a copy of the mode's record and titled `<NAME> CHAMPION`, and put back as each
call returns. Nothing is repeated with a game in play; a page cut short gives the entry back on the next tick, and
the end-of-game function's wrap puts it back before anything else.

## Holding the end of a ball (PAD-622)

James Bond's own mini-wizards end on a drain with their TOTAL: the mode's last clip, then its TOTAL under the bar,
and only then the bonus. Measured on the stock LE 1.06 (emulator, Goldfinger's Jackpot started by
`pm_game_wizard_named`, then drained): the award clip about 2.5 s, the TOTAL about 6 s, the BONUS screen 8 s after
the ball ended. The game does it in the process that runs its end of ball: Goldfinger's ending `0xc0928` loops on its
clip, drawing frames and yielding (`0x2fd144`) until it is done, so the bonus (bus `0x27`) and the next ball wait.

A mode does the same with one call from its `.ball_end`:

```c
static void on_ball_end(void)
{
    if (!running) return;
    show_my_total();                       /* on the tick's thread from here on, as at any end */
    if (!pm_ball_end_hold(6000)) take_my_total_down();
}
/* and in the tick: once pm_ball_end_holding() is 0 again, take it down */
```

- Once every mode's `.ball_end` has run, the runtime - inside the game's end-of-ball dispatch, on the game's own
  thread - sleeps a tick at a time (`site proc_sleep`, as the scoop's hold) for the longest time any mode asked
  (10000 ms at most; 45000 ms for the mode that has the whole game), then returns and the game's end of ball goes on exactly as before. The mode's tick runs
  meanwhile on its own thread (Bond LE: dispatch thread 1, ticks another), so what it shows is drawn: the emulator
  shows the TOTAL under the bar and the mode's clip still playing through the hold.
- `pm_ball_end_release()` (from a tick) lets it go early; `pm_ball_end_holding()` is 1 from the ask until the end
  of ball goes on.
- Never on a tilted ball: the port's `tilt` event counted since the last ball ended refuses the ask, and a tilt
  during a hold ends it.
- The flippers are off for the hold (PAD-1521), as at the game's own end of ball: the hold runs before the game
  switches them off, so they stayed live through the total. The runtime switches them off through the game's own
  all-flippers off (`site flippers_off`, PAD-1406) at the hold's start and each tick, and answers the game's flipper
  policy "off" meanwhile; never back on - the game's next ball brings them back, as after any ball.
- The held coils (magnet, building, shield, shaker) still let go at the drain, before the hold; the display
  priority's ending and the backdrop are given back after it.

A blocks mode that the drain ends does it by itself (`drain_end` in its C): it ends as its clock would - an Award it
ended on, then its TOTAL on its HUD or its own screen, its bar kept - and holds the end of ball for `DRAIN_TOTAL_MS`
(6000, the game's own TOTAL) plus that Award, or for the rest of a total already showing. A mode started again
before its drain's TOTAL went takes it down first.

Proven (emulator, 2026-10-19, James Bond LE 1.06 stock card, hidden, muted; the owner's BON APPETIT blocks): main's
code ended the mode at the drain and showed no TOTAL; the branch logged `its TOTAL at the drain: the end of ball
waits 8000 ms` (its When the mode ends Award, then the TOTAL), `ball end: let go after 8015 ms (its time ran out)`,
TOTAL 3,500,000 under the bar for 6 s, then the game's BONUS and ball 2 as ever (the next ball 12.6 s after the
drain, main's 4.6 s). The same mode in Ahoy Mr. Bond's place in a Player Challenge game (`AD_DEFAULT_GAME_MODE` 3):
`START` at the pick, the drain held 8015 ms with its TOTAL up, then the game's GAME OVER and MATCH. Not measured: a
machine; a title other than Bond (every port with `site proc_sleep` offers it).

## Display priority: a mode layered on the game's display (item 154 display)

> **PAD-353 (2026-10-04): the hold is WITHDRAWN.** On a Godzilla Premium, KING GHIDORAH held 180 and
> the Magna-Grab's screen (effect 71, priority 180) waited for it; the game keeps the ball on the
> magnet until that screen has played, so the magnet stayed ON until the machine was switched off.
> Any rule of the game's that waits on a display can stall the same way. `pm_display_priority` now
> only notes a mode's priority: the runtime never raises the game's display priority, never fakes
> it to a waiter, never cuts a waiter short and never hides a display's words. It WATCHES instead:
> `pm_display_covered()` is 1 while a display of the game's has the screen (an effect over the
> layered display, or any layered foreground), and the examples' HUD keeps its middle words blank
> until it is gone. PAD-658: with no priority held (a mode not running) it looks at the game's display
> there and then, so a qualification note waits for the game's words too, its time held. What follows is how the game layers its display (still true, and what the
> watching reads) and the history of the hold.

A mode's screen and clip share the glass with everything the game shows. Without a priority, the
game's own shot awards cover them: the Big loop's full-screen LOOPS, BATTLE IS LIT after the ramps,
a clip a shot starts taking the one video surface from a mode's start clip. A mode that holds a
**display priority** is, to the game's own display arbitration, a display of that priority: what
does not beat it waits, what beats it takes the screen and gives it back.

### How the game layers its display (Godzilla Pro 1.15 and Premium 1.16)

Read off both programs and measured in the emulator with `display_probe.c` (a porting instrument in
this folder, preloaded with `PAD_TRACE_SO`: it logs every request below, every clip played and every
change of the display state, and its header carries Premium 1.16's sites).

1. **Display effects.** A table of 152 effects, each a process with a priority 1-255. ONE runs at a
   time. A new effect starts when its priority is above the running one's (equal only when the running
   one allows it) and ends it; a lower one is refused, or queued when its caller asks. Most of the
   game's award effects are asked for by a **waiter** that asks again every frame, at priority 176, until
   the display is free or its time runs out (about a minute). Background effects run when nothing else
   does: attract (1), the **layered display** (29) during a game, the tilt (31). Measured: BATTLE IS LIT
   128 (177), the ramps' raid award 126 (201), the KAIJU BATTLE SELECT screen 132 (196), a multiball's
   jackpot 79 (184), the tilt warning 33 (241). The game's own mode effects sit at 183-184.
2. **Layered displays**, inside effect 29: a background (the city at 81, a mode's background at 82-86)
   and ONE foreground at a time, from a table of 111 (priorities 99-162). Each foreground is asked for
   by a waiter that waits while the layered priority now is not below its own (about 5 s for a shot
   award, a minute for a mode start). A record's flags: 0x10 **full screen**, 0x40 a **mode start**,
   0x04 a **total** (allowed at the end of a ball), 0x02 a background. Measured: Big loop 40 (113, full
   screen: LOOPS), Maser 37 (111), powerlines 47 (110), Building 101 (116), Godzilla target 48 (117),
   the Godzilla multiball start 56 (135, full screen, a mode start), the Ebirah and Titanosaurus battle
   starts 63 / 64 (105 / 104, full screen, mode starts).

**What draws over what:** the city or a mode's background; a clip played in the "ScoreFrame" crop (the
Maser, powerline, Building and tank clips, the raid award) inside the score frame; OVER those the HUD:
the score panel, the city slide-outs and a mode's own screen (scene `32e6ae28`); OVER all of it a clip
played full screen ("Normal" or no crop: LOOPS, BATTLE IS LIT, a jackpot, the tilt warning, a
multiball's intro); and over everything a clip the runtime draws (layer 0). There is ONE video
surface: whoever plays last owns it.

### The rule

While your mode holds priority P (`pm_display_priority(P)`, or `priority P` in a mode file):

- **An effect** of the game's comes through only when **its own priority beats P**, whether it starts
  directly or through a waiter. One that does not waits (a waiter keeps asking, up to its own time) or
  is refused (a direct start), as it would behind one of the game's own effects. So with P 180 the tilt
  warning (241), the battle select screen (196), the raid award (201) and a jackpot (184) come through;
  BATTLE IS LIT (177) waits.
- **A layered mode start or total** (flags 0x40 or 0x04) counts as one of the game's mode displays
  (184, the port's `value display_mode_level`): it comes through when 184 beats P. So a multiball or a
  battle start beats a mode at 180, and waits for a mode at 184 or above.
- **Any other full-screen layered display** (LOOPS, combos, the bonus) waits. **Since item 157 it is
  DROPPED instead** (not shown at all) on a port with `site layered_waiter`: a waiting one stops the
  game's drawing ("A waiting layered display froze the glass", below).
- **A framed layered display** plays under your screen, as the game layers it, except while your own
  clip plays: then it waits too, so your clip keeps the surface (dropped too since item 157).
- **Your clip** stops being drawn the moment the game plays a clip of its own (before this item the
  runtime went on drawing whatever the surface played, the game's clip over the HUD). While you hold a
  priority and the layered display plays its BACKGROUND (a multiball's loops), the background's clip
  changes are answered with your clip, as a foreground of the game's would keep the surface from them
  (not exercised: in run 6 the multiball's background waited for the mode's clip to end by itself).
- **What comes through** covers your screen for its length; your screen is in view again when it ends
  (`pm_display_covered()` says which). Nothing is hidden or redrawn: it is the game's own layering.
- **At the end** (`pm_display_priority(0)`, `pm_end()`, a ball end, leaving the game) the hold is
  released: the layered display's own priority back, its effect queue run. A display still waiting then
  plays (held off, then shown): run 3's raid award waited out a 45 s mode and started the millisecond
  the mode ended.
- **An ending that keeps the screen** (`pm_end_holding(ms)` in place of `pm_display_priority(0)` +
  `pm_end()`): the mode ends (another may begin at once) but its hold stays `ms` more, for its ending
  clip and total. Run t7 (hud-layers): FINAL WARS released at its end and the POWERLINE ATTACK award
  that waited through it took the one video surface 22 ms later, stopping the ending clip and covering
  the total. The kept hold goes when the time is up, another mode begins (`pm_begin`: the new mode takes
  over at once), the ball or the game ends, or the mode calls `pm_display_priority(0)` (a drain or a
  tilt: the display back at the same tick). The examples' `kit_end_after(ms)` and `kit_end_now()`.
- **An ending gives way to another of our modes** (PAD-413). `pm_begun()` counts our modes' starts; a mode
  remembers it at its end and, when it moves while its ending is still on the glass, drops the ending at once
  (its TOTAL, its own screen, a qualification note). The runtime stops a full-screen clip another mode played
  in `pm_begin` itself. The examples' kit does it in `kit_hud_tick` / `kit_screen_tick`; mode files and blocks
  modes hide their own screen's total. David's Premium, 2026-10-06: BIOLLANTE began 4.8 s into KIRYU's 10 s
  ending. A total shown through a borrowed game message (`total_msg`) is the game's own award screen and plays
  its length.
- A display of the game's that is ALREADY on the screen when the mode starts plays to its end; the
  hold applies to everything asked for after.

Choosing P (the game's own effect numbers):

| P | Waits while the mode runs | Still comes through |
|---|---|---|
| 0, or no `priority` line | nothing: the display as before this item | everything |
| 178-183 (a mode: **180**) | full-screen layered awards (LOOPS), BATTLE IS LIT, framed awards during the clip | the battle select screen, the raid award, jackpots, multiball and battle starts, totals, the tilt warning |
| 184-195 | also multiball and battle starts, totals, jackpots | the battle select screen (196), the raid award (201), the tilt warning |
| 230 | also the select screen and every award effect | the tilt warning (241) and the machine's own (boot 254) |

### In C

```c
static void start(void)
{
    if (!pm_begin()) return;
    pm_display_priority(180);        /* first: before the screen and the clip */
    pm_show(screen, 1);
    pm_clip("PadMode_my_mode_Clip");
}

static void on_tick(void)
{
    char words[48];
    if (!running) return;
    left--;
    /* every tick: pm_set_text sends the game only a CHANGE, so this costs nothing while the
     * words stay the same (a countdown in tenths changes ten times a second) */
    pm_snprintf(words, sizeof words, "%u.%u S  %u HITS", left / 60, left % 60 / 6, hits);
    pm_set_text(screen_words, words);
    if (left == 0) {
        pm_display_priority(0);      /* the game's display order again */
        pm_end();
        running = 0;
    }
}
```

`display_test_mode.c` is this as a rig instrument, beside `mode_file.c`:
`echo "230 25 shin_godzilla" > /dump/display_test.start` starts it (priority, seconds, the screen's folder).

### In a mode file

    priority 180

No line, or 0, is the display as before. Above 255 is 255; a word or a negative number logs and holds
nothing. An older `mode.so` logs `unknown key, skipped: priority 180` and runs the mode as before.

### The port lines

Both Godzilla ports carry them (the two tables are the same on Pro 1.15 and Premium 1.16); Premium's:

```
site display_effect_start 0x00439194 ...   # start(manager, effect, queue, force, 1): hooked to raise a hold first
site display_effect_next  0x00439578 ...   # run the effect queue (at a release)
site display_priority_now 0x00439a0c ...   # the effect priority now, as an effect waiter reads it
site layered_priority     0x0003cfcc ...   # the layered priority now, as a layered waiter reads it
data display_effects      0x007f75a4       # -> the effect manager (checked against the award screen's table)
data layered_displays     0x0070bc3c       # the layered display table
value display_host 29 / display_mode_level 184 / display_now_at 0xc / display_priority_at 0xe
value layered_record_size 16 / layered_priority_at 12 / layered_wait_for_at 0xa0 / layered_fg_at 0x58
value layered_fg_flags_at 0x60 / layered_waiter_call 0x00052efc / effect_waiter_call 0x00052d58
```

A port without them has no `PM_CAN_DISPLAY_PRIORITY`: `pm_display_priority` returns 0 and a mode file
logs `priority N not held`. A title with no layered displays (The Beatles has the framework's effect
start, next and priority-now, and nothing of Godzilla's layered-display library) can name the effect
half alone: `display_effect_start` (and `display_effect_next`, `display_priority_now`), `data
display_effects`, `award_screen_arg`, `event_current` and the four `display_*` values, and no
`layered_priority`. The hold then rides on the display effects only, and the boot log says `display
priority: on, display effects only`. No port names it that way yet: The Beatles' `display_host` is
not measured. The boot log says `[pad] display priority: on - ...`; a hold logs
`display: <mode> holds display priority N`, each display that waits for it once (`the game's layered
display 40 (priority 113, flags 0x11) waits for the hold at 180`), `covered by ...` / `in view again`,
and `priority N released`.

### What is measured (emulator-proven; nothing is flashed)

Premium 1.16 (a copy of the item 143c film-pack card: runs r2, r3, r4, r6, r7) and Pro 1.15 (a stock
card: run r5), with `mode_file.c` (`priority 180`) and `display_test_mode.c` (230). The runs and their
screenshots are the item's evidence (not in the repo); the names below are theirs.

- **The start clip plays through.** Big loop and Maser pressed inside it both waited, and the clip was
  on the glass at +2, +3.4 and +6 s (r2 `P1_0_clip2`, `P1_1_clip3`, `P1_2_panel`; on Pro with a stock
  clip, r5 `S2_0_clip`, `S2_1_clip`).
- **The screen stays readable.** Big loop after the clip: no LOOPS, the screen over the city (r2
  `P1_3_bigloop`; Pro r5 `S2_3_bigloop`); the Maser's framed clip under the screen (r2 `P1_4_maser`);
  four ramps: no BATTLE IS LIT (r2 `P1_5_ramps`, r5 `S2_5_ramps`); a multiball's jackpots (184) refused
  under 230 while the words kept changing (r2 `P2_3_ramp` .. `P2_7_words`).
- **What beats it wins, and the screen comes back.** The tilt warning (241) over the screen (r2
  `P1_6_tiltwarn`), the screen in view 3 s later (`P1_7_after_warn`; r3 `Q1_4_after_warn`); the
  Godzilla multiball start over a mode at 180 (r2 `P1_9_mb13`); at the scoop the KAIJU BATTLE SELECT
  screen (196) and, at the pick, the Titanosaurus battle start (a mode start) over a mode at 180, then the
  screen in view over the battle's own background (r7 `T2_5_scoop8`, `T2_9_pick6`, `T2_10_pick10`); the
  raid award (201, framed) under the screen (r6 `T2_4_scoop3`).
- **The clip during a multiball.** DISPLAY TEST (230) started 5 s into a multiball's background loops:
  its clip on the glass at +2, +4, +6 s, then its screen over the multiball (r6 `T3_clip_2` ..
  `T3_9_panel`).
- **Held off, then shown; the display stock again.** At every release the effect manager's priority
  went back to 1, and what had waited played: the raid award (r3 `Q1_12_total`, r5 `S2_9_end`), BATTLE
  IS LIT (r5), jackpots (r2 `P1_11_after_ramp`, `P2_9_after_ramp`), LOOPS on Pro (r5 `S3_0_bigloop`).
- **A ball end releases it.** A tilt while DISPLAY TEST held 230: `covered by the game's effect 33`,
  `END (ball ended)`, `priority 230 released`, the tilt background at priority 1 (r4).
- **Words every tick.** 1,500 `pm_set_text` calls in 25 s and the words on the glass at 15.6 / 14.3 /
  13.0 / 11.2 / 9.6 s (r2 `P2_3_ramp` .. `P2_7_words`); that only changes reach the game is a lifted
  desk test.
- Every run: throw 6 (every run's baseline), segv 0, fatal 0.

**Not measured:** a ball save, a match, extra ball and replay awards (no run earned one); the effect
queue with anything in it (no award effect asked to be queued in any run); attract after a game with a
held mode (every run's tilt left the emulated game waiting on TILT); a real machine; titles other than
Godzilla (their ports have no display lines).

### A waiting layered display froze the glass (item 157)

Found in the showcase's proof run (Premium 1.16, the showcase card, emulator): while a mode held a
priority and one of the game's full-screen layered displays waited for it with the layered display on
the glass, **the game presented no frames at all**. The emulator's own frame counter (`[eglshim] N
frames` in gzwatch.log, 60 a second otherwise) stopped for 3.8 s (KING GHIDORAH at 180, POWERLINE ATTACK
59 waiting), 5.5 s (ANGUIRUS at 180, LOOPS 40) and 8.1 s (FINAL WARS at 190, LOOPS 40), each ending the
millisecond the hold was released; two screenshots 6 s apart were identical to the pixel, score and all.
The integration branch's run 1 above froze 8.3 s the same way at 180 (LOOPS), ending when the raid
award took over; its evidence was single screenshots, which a frozen frame passes. A waiter of an
EFFECT (BATTLE IS LIT, the POWERLINE ATTACK AWARD 125) did not freeze anything.

The layered waiter is the process body the layered display's start tail-calls with r0 = the display,
r1 = the frames it may wait (3750 for a mode start, less for a shot award) and r2 = its priority; it
asks the layered priority once a frame (the `layered_priority` call that returns to
`layered_waiter_call`) and gives up, returning 0, when its frames run out. The runtime now hooks its
entry (`site layered_waiter`, Premium `0x00052ea4`, Pro `0x00052d54`; words checked against both
programs by `tests/test_spike2_mode_display.py`): a display the hold would keep waiting
(`disp_layered_must_wait`, the same rule) is given r1 = 0, so it returns at once, as when its time runs
out, and is not shown. Logged once a hold: `display: the game's layered display 40 (priority 113, flags
0x11) is dropped for the hold at 180`. What the game counted or paid for it (a loop, an award) is its
own and untouched; what changes is that such a display is no longer "held off, then shown" at the
release: it is not shown. Effects still wait and play after (BATTLE IS LIT at the end of a mode). A port
without the site keeps the old wait, freeze and all (the boot log says so).

### Display priority and named inserts in one mode

The two are independent: `priority` decides what the game may put on the GLASS while the mode runs,
the `light*` keys (and `pm_lamp_*`) which INSERTS show the mode's colours ("Lights: named inserts").
Neither touches the other's part of the game, and a mode may use both:

    name           LIGHTS AND DISPLAY
    seconds        35
    shots          0x00300000
    award          1000000
    clip_start     Mothra_godzilla_attack20
    priority       180
    light_shots    orange blink 400
    light_insert   cyan pulse 1200 BIG LOOP

At the start the hold is taken first (before the screen and the clip), the inserts after the start is
logged; at every end the hold is given up before `pm_end()`, the inserts are handed back after it. In C
the same is `pm_display_priority(180)` first in the start, then `pm_lamp_shot(...)` / `pm_lamp_set(...)`,
and at the end `pm_display_priority(0)` and `pm_lamp_release_all()` before `pm_end()` (as the two
sections' examples do).

**Measured (emulator-proven, nothing flashed): the integration branch's run 1.** A copy of the stock
Premium 1.16 card, launched as the Emulate tab launches it (muted, not cached), the PINNED
`prebuilt/mode.so` of the merged sources with the merged port and the mode file above:

- Before the mode, Big loop played LOOPS full screen (`C1_bigloop`). In the mode, the start clip played
  through a Big loop (`M0_clip`, `M1_bigloop_in_clip`, `M2_panel`; `layered display 40 (priority 113,
  flags 0x11) waits for the hold at 180`); a second Big loop left the score panel on the glass
  (`M3_bigloop`, `M3b_bigloop`); after four ramps the raid award (effect 126, 201) came through framed
  under the panel and BATTLE IS LIT (effect 128, 177) waited (`M4_ramps`, `M4b_ramps`, `M5_panel`).
- Meanwhile the shim's decoded LED block (what the virtual playfield draws, sampled every 100 ms for
  24 s): LEFT RAMP and RIGHT RAMP 255,96,0 half the time and dark half, 120 changes each (the 400 ms
  blink); BIG LOOP cyan, G = B, pulsing 40..255; MASER, not held, the game's (255 / 0, 10 changes); 111
  other channels of nodes 8 and 9 changing 2,418 times (the game's own show). Before the mode: the
  ramps white, BIG LOOP dark, 11 channels moving.
- At the end (its timer): `priority 180 released`, `3 insert(s) handed back to the game`; BATTLE IS LIT
  played at once (`E0_end`), the panel showed BATTLE READY (`E1_after`), and none of the inserts carried
  the mode's colours (the ramps steady dark with the battle lit, BIG LOOP dark and MASER 255 as before,
  14 channels moving). Big loop then played LOOPS again, `LOOPS: 4` (`E3_bigloop`): the two in the mode
  were counted, only their display waited.
- throw 6 (every run's baseline), segv 0, fatal 0. The port was read whole: 43 sites, 88 lamps, no
  `port:` line.

Not proven here: a picture of the virtual playfield window in this run (the capture found no window of
that title; the item mode-leds runs 5 and 6 have them); a ball end or tilt during a mode that holds
both; a card written by the app with both (the mode files reached the guest the rig's way).

## The showcase: five code modes that light their shots and hold a display priority (item 157)

Five intricate modes written for Godzilla (KING GHIDORAH, OXYGEN DESTROYER, MASER BARRAGE, FINAL WARS,
ANGUIRUS; since PAD-691 not in the SDK or the app, kept as test material in `tests/mode_examples/c/`). Item
157 lit them the way a rules designer lights a Stern mode and put them in the game's display order, with
two helpers in `examples/intricate_kit.h`:

- `struct kit_lamps`: every tick a mode says which SHOTS are lit and how (`kit_lamps_shot(&l, mask, rgb,
  pattern, ms)`, or an insert by name), and only a change reaches the game (`pm_lamp_shot` /
  `pm_lamp_set`, and `pm_lamp_release` for what no longer is lit); `kit_lamps_off()` hands everything
  back (`pm_lamp_release_all`) at the mode's end, a drain or a tilt. All five hold their inserts in one
  layer at priority 200, above every show the game ran (its highest measured was 145). One light
  language for the pack: SOLID = lit, no clock; BLINK = lit with a clock, faster as it runs out (700, 400,
  200, then 100 ms in its last 3 s); PULSE = optional (adds time, a head growing back); DIM = in the
  sequence, not next yet. Shots are lit through their shot bits, so the same code lights Pro 1.15's
  inserts (its shield bits name other inserts; the port's `lamp` lines say which).
- `kit_display(P)` right after `kit_begin`, before the screen and the clip; `kit_end` gives it up before
  `pm_end`. 180 for a mode, 190 for FINAL WARS (a wizard mode). ANGUIRUS joins the game's battle, whose
  own screen (timer, shot progress, what to shoot) sits where our panel does, so it YIELDS: it holds 180
  at its join only to watch `pm_display_covered()`, makes its entrance (clip, music, panel) once the
  battle's start screen is over (the screen in view for a second), then holds 180 only for 3 s moments
  (a spike, the roll lit, a roll) and gives the screen back between them; its total waits for the
  battle's own and gives way at once when another of our modes asks to start (`kit_asked`). A flash on
  any panel counts its time only while the panel is in view.
- Every mode ends on the game's `tilt` event too (`kit_is_tilt`).

The port's example light SWEEP (`kit_lights`) is no longer used by the five: the showcase's first proof
run (sc5) shows its light set includes the RGB inserts around the shots (during ANGUIRUS the LEFT RAMP
carried the sweep's 255,120,0 in 924 of 1111 samples; after FINAL WARS every ramp, loop and shield stayed
its gold for 8 s), so it made shots that pay nothing look lit.

**Measured (emulator-proven; nothing is flashed): the showcase card `card2.raw`** (the showcase project
written by the app's Write: `SternWritePipeline`, the object compiled from the five `.c` files with
`mode_file.c`), a copy booted the way the Emulate tab boots a card (`cardmodes.sh` put the card's own
object, port and five `.assets` in the guest), muted, not cached, with the app's virtual playfield
window, every mode played through by switch injection (run sc6, `C:\tmp\pad_parallel\showcase\v2\`):

- The decoded LED block (what the virtual playfield draws) every 100 ms, against the marks: MASER
  BARRAGE's LEFT RAMP 0,90,255 with RIGHT RAMP and BUILDING 0,30,90, the next shot blinking as its window
  ran (RIGHT RAMP 29 changes in the 10 s the chain broke in); OXYGEN DESTROYER's LEFT RAMP green then
  255,200,0 blinking (29 and 25 changes), MAGNA GRAB pulsing, then RIGHT RAMP white blinking (20 changes
  in 3 s); KING GHIDORAH's lit head 255,170,0 and a wounded head pulsing 0,255,60 (BUILDING 117 changes),
  MASER and MASER READY flashing together (15 changes in 2.7 s); FINAL WARS' BUILDING pulsing gold while
  lit, phase 1's ramps and loop 255,80,0 blinking (30-43 changes), the shields pulsing green, phase 2's
  target following MONSTER X, phase 3's BUILDING gold; ANGUIRUS's shields 255,80,0 blinking then solid,
  BIG LOOP 0,230,255 blinking (45 changes). All the while the game's other insert channels of nodes 8
  and 9 kept changing (659 to 2,396 changes a window). At all six ends (a timer, a win, the stop trigger,
  the ball end the tilt caused) none of the mode's colours was left 0.3-0.8 s later (`release_check.txt`).
- The virtual playfield window (`pf_*.png`, `look\sc6_playfield_best.jpg`): the colours on the ramps,
  the Building and the shield dots.
- The display: no frame freeze with the waiter fix (the render counter's only gap past boot is a 5.5 s
  pause at 95.5-101.1 s in MASER BARRAGE with no layered display waiting or dropped, which the first
  run sc5 also had at the same game time: not explained, not the hold's); LOOPS (40), POWERLINE ATTACK
  (59) and 110 dropped under holds and the panel drawn on (`31c`/`31d`, `42`/`42d` differ); the tilt
  warning (241) over OXYGEN DESTROYER's panel and the panel back 3 s later; the battle select screen
  (196) and the battle's start over ANGUIRUS, then its entrance; BATTLE IS LIT held off and played at
  MASER BARRAGE's end.
- The sound (`sc6_score.txt`): 25 plays of our own located in the capture (corr 0.41-0.99), each mode's
  bed in its 1 s windows above an off-phase control (all but one of FINAL WARS's 19; medians 0.54-0.99), only request 125 on the music
  bus while a mode ran and the game's music back after each end; 0 HF bursts at 101 marked points; of 17
  click-detector events, 13 are the game's own, 2 sit inside ours where our record steps 304-2140 and
  the capture 6064-10918, and 2 fall 16-18 ms after an END (OXYGEN DESTROYER, KING GHIDORAH) where our
  records step at most 1515 and 4673 and the capture 6225 and 15603 (the super jackpot's own shot sound
  on top, by that measure; not heard).
- throw 6 (every run's baseline), segv 0, fatal 0, 0 tasks in D state, the rig clean after.

Not proven: a real machine; how it looks or sounds in a cabinet; a drain ending a mode (a drain in sc5
did not end the ball in 25 s); the kit's own tilt path (in the emulator the tilt's ball end reached the
modes first and ended them); the game's battle ending by itself with ANGUIRUS in it (the battle's timer
did not run out in the run's window; the stop trigger ended it, so the total's wait for the battle's
own total is desk-proven only); Pro 1.15.

## A mode that looks like the game's own: the backdrop, the HUD and light shows (hud-layers)

The game presents its own battles in one way: a clip of the monster plays full screen BEHIND the score
panel, the top bar and the timers, and the battle's own words sit at the edges (a title and an
instruction line above the score panel, counters across the top, a timer badge on the left). A mode's
picture in the middle of the glass does not look like that. Three pieces do.

### The backdrop: a clip behind the HUD

```c
pm_backdrop("PadMode_meltdown_Loop");       /* loops in the main-play background's place */
pm_backdrop_once("PadMode_meltdown_Jackpot");   /* once in its place, then the loop again */
pm_backdrop(0);                              /* the city again (pm_end and a ball end do it too) */
```

PAD-658: the backdrop is the mode's that asked for it. A mode that is not running may ask while none of ours runs (a
qualification note over its loop, as the game's own feedback screens letter their lines over a clip); while another
of ours runs `pm_backdrop` answers 0 and changes nothing. An ending held with `pm_end_holding` (a TOTAL) keeps the
loop behind it - on the live city the game's map labels (RAID, BRIDGE, TANKS, POWER) were under the TOTAL's words -
and it goes when the hold does, at a ball's end, or as another mode begins. `pa_end` no longer asks for the city
itself: `pm_end` does, at once for an end that holds nothing.

How the game draws a frame (Godzilla Premium 1.16, measured with `display_probe.c`, docs/plans/hud-layers.md):
the layered display draws its BACKGROUND element first (`BDLBackground::v[8]`): the video bank's player
when the background object has a clip (its video field, +0x54), then the element's own scene; the HUD
scenes are drawn after it, all on display layer 0, in call order. In main play the background is one of
five city objects. A battle's background plays its clip in the "ScoreFrame" crop and its scene is text
only.

A player the runtime puts in the frame's list itself stops the game's display processes (runs h3-h11:
vetoing the city's draw, swapping its argument, drawing over it, drawing from the tick with the HUD shown
again: every one froze the glass until taken away). The route that works is the game's own, taken from
inside the city element's draw: `clip_play(name, 1, "ScoreFrame")` there, and the city object's video field
set to the surface, as `BDLBackground::v[13]` does for a background with a clip. The game's update then
advances the player and its draw shows it; the city's own scene show is handed the player, which is
already in the frame's list, so `display_draw` refuses it and the city is not drawn (h12). The runtime
does exactly that (`on_backdrop_draw`, `on_scene_show`), plays the loop again once the one surface is idle
(a framed award of the game's took it), and while a full-screen clip of the mode's own (`pm_clip`) plays it
sets the field back to 0 so the clip's own draw is not refused. While a backdrop is up the game's FRAMED
layered awards are dropped as its full-screen ones are (a display priority is needed): they would take
the backdrop's place, and their words sit where the mode's title does.

Port lines (godzilla_le 1.16):

```
site backdrop_draw       0x0003fec4 0xe5903054 0xe92d4010   # BDLBackground::v[8]
site scene_show          0x00405d2c 0xe92d4070 0xe306427c   # scene_show(scene, 3)
data backdrop_city_vtable    0x00632ff0                     # BDLMainplayBG
value backdrop_video_at      0x54
value backdrop_scene_at      0x18
text backdrop_crop           ScoreFrame
```

**Measured (emulator, Premium 1.16):** run b1 with `backdrop_test_mode.c`: the intro full screen, then the
loop under the score panel and the top bar; a one-shot in its place and the loop again; the Maser's framed
award over it and the loop back after; LOOPS through; the score live throughout; the city back at the
stop; the renderer presenting every frame. Not measured: a machine; another title (no other port has the
lines); a battle's background (the backdrop only takes the city's place, so ANGUIRUS, inside a battle,
does not use it).

### The backdrop on a clip v2 build: the loop on the bank's surface (PAD-521)

A James Bond owner wanted their own mini-wizards to look like the game's: a video cycling all through the mode and
back again after a shot's video. Bond LE plays a mode's clips on the video bank's own surface (clip v2, "Clips on the
newer builds"), which the game draws in the TV frame above the score panel; it has no background element to take
over, so `pm_backdrop` answered 0 and a loop played once. With

```
value backdrop_surface 1        # james_bond_le-1.06: the clip v2 lines are needed too
```

`pm_backdrop` / `pm_backdrop_once` work there: the runtime plays the loop on the surface again whenever it is idle
while the mode wants it - its own end, a one-shot in its place (played at once), a full-screen clip of the mode's
(`pm_clip`, the same surface: the loop after it), a clip of the game's on that surface. `pm_backdrop(0)`, `pm_end`
and a ball end stop ours, and the game's own clips come back. The boot log says `backdrop: on - a mode's clip loops
on the video bank's surface, behind the game's own videos`; each play is a `backdrop: "<clip>" looped / once / again
on the video bank's surface` line.

**Measured (emulator, stock Bond LE 1.06 card, 2026-10-11, rig 1, the game's own clips by name):** the loop
(`GLDFNGR_Wizard_Mode_Background`) waited for the game's clip then on the surface and played in the TV frame,
on through a Side ramp shot; `Disco_Intro` once in its place and the loop again by itself after it; a full-screen
`MainPlayLoop_DrNo` over it; the game's own main-play loop back when the mode stopped it. No abort. Not measured: a
machine; Bond Pro 1.06 (no line yet).

Just asked for, or right after a full-screen clip of the mode's, the loop takes the surface at once, over whatever the
game has there. The game's own main-play video (`MainPlayLoop_<film>`) can take the surface the moment a clip of ours
ends (end-to-end run e3: the loop played after the intro and the game's dots were back 30 ms later, until they ran
out); with `text backdrop_idle MainPlayLoop` the runtime watches the game's asks for the bank's surface (one hook on
`surface_set_video`, shared with PAD-446's clip variants) and gives the loop the surface back on the next tick. Any
other clip of the game's is waited out. Runs e4-e6 (the same sequence) kept the loop from the intro's end to the mode's;
the game did not ask for its main-play video in them, so the take-back itself has not been seen yet.

**PAD-725: every clip v2 title.** `value backdrop_surface 1` is in all 45 ports whose clips play on the game's own
bank surface (not the 15 whose surface the app grafts into the HUD, which the game never puts a clip on, nor Jaws Pro
1.02 and Godzilla Pro 1.16, which take the older `clip_play` route). Most titles have no name for their main-play
video, and several LOOP a background of their own on the bank's surface in play (Dungeons & Dragons'
`TownBackground_<town>` / `TravelBackground_<path>`, Foo Fighters' `BG_Loop_Van_34`, John Wick's `NY_Night`, Jurassic
Park's `JawsMapProgressBGLooping`, from `/dump/cliplog.on`). Without a name the loop waited behind one of those for good.
So a clip the game loops (`surface_play`'s loop flag, the hook the clip-back already has) is a background on every
title: it gets one pass, its own length and at most 3 s, as it does under a mode's clip, and then the mode's loop takes
the surface back (`backdrop: the game loops "<clip>" - one pass of it, then the loop takes the surface back`).
`text backdrop_idle` still takes it back at once, and on a port without that line the last clip the game looped in a
game is its main-play video, the one put back when a clip of the mode's ends and leaves the surface empty.

### The game's status bar (PAD-521)

James Bond LE shows each of its own modes in a coloured bar under the TV: the mode's name in the game's lettering, the
bar in the mode's colour (Goldfinger's Jackpot gold), and its clock as a wipe draining along it. That bar is the port's
scene `hud` (6fb39344/7de1c159: `StatusBar_Instance` with `bar_Color_Instance`, `Progress_Instance`, `Text_Instance`),
and it belongs to the score display. A mode puts itself there the same way:

```c
pm_status_bar("YOLT WIZARD", PM_RGB(0, 192, 64), percent);   /* percent 0-100 of the wipe, -1 = no wipe */
pm_status_bar(0, 0, 0);                                     /* given back as it was */
```

How the game does it (read off the game program): the score display is a singleton (`site status_bar`, its getter
0x1862dc); its frame update shows the bar, its words, its colour and its wipe from four bytes at +0x11e, and moves the
wipe to frame (+0x11c) + 1. The game's own modes set the words by a message id and the colour by a palette index, and
both setters end in the nodes' own calls: the text node (+0x118) through `set_text`, the bar_Color node (+0x114)
through its vfn +0x4c and +0x44, each (node, r, g, b, 1.0). The runtime makes those calls with the mode's words and any
colour, sets the four bytes, keeps them while it holds the bar (a display of the game's that hides it is answered the
next tick, words and colour sent again) and gives back the bytes it found - unless the game took the bar for a display
of its own since - when the mode gives it back, or once the game has been over 30 s. Port lines (defaults shown):

```
site status_bar       0x001862dc 0xe92d4038 0xe30e48f8    # james_bond_le-1.06
value status_flags_at 0x11e      value status_frame_at 0x11c
value status_text_at  0x118      value status_colour_at 0x114
value status_colour_vfn 0x4c     value status_tint_vfn 0x44
```

**Measured (emulator, stock Bond LE 1.06 card, 2026-10-11, rig 1):** a green bar named YOLT WIZARD with its wipe full
and at 40, the Goldfinger background looping in the TV above it, through a Side ramp shot; a blue DIAMOND DEATH THREAT
with no wipe; the empty bar back when given back. No abort. Not measured: a machine; Bond Pro 1.06 (no line yet).

**End to end (emulator, 2026-10-11, the stock Bond LE 1.06 card, rig 1, runs e2-e6):** a blocks mode YOLT WIZARD built by
Try it's own code (`mode_write.build_tryit_set`: its words-alone screen into the HUD scene, four clips into the bank,
the mode compiled), started by its trigger: "YOLT WIZARD" in large white letters over its intro clip and the green bar
under the TV with its clock full; its loop in the TV after the intro, the bar draining; a Side ramp shot put "JACKPOT"
over the loop and its one-shot in the loop's place, the loop back after; ended, "TOTAL 2,000,000" over its total clip
with the bar full, both given back 3 s later. No abort.

### The Bond Women multiplier (PAD-889)

James Bond LE and Pro 1.06 have a multiplier of their own: each Bond Woman the player collects adds one, and once
collected it runs for a time at 2X (the first) up to 7X (the sixth). While it runs the game counts it into its playfield
multiplier, the one score_add multiplies every award by, so a mode's `pm_score_add` points are multiplied by it already,
as the game's own shots are. A mode can read what it is now (a blocks mode: the value "the Bond Women multiplier"):

```c
unsigned x = pm_bond_women_mult();   /* 2-7 while it runs, else 1 (and 1 on a title without it) */
```

How the game keeps it (read off the game program, LE 1.06): collecting sets the player's bit in a mask (0x52194), the
multiplier is the bits counted plus one, held to 2-7 (0x5211c), and its start (0x8d4d0) stores that at +0x20 of its
record (0x81a064) and runs process 0x1ab (Double Scoring's too) for a time from adjustment 225. Its getter is the port's
`site bond_women_mult` (LE 0x8c9e4, Pro 0x8c89c): the byte while the process runs, 1 otherwise; a hook of the game's
(0x9d334) adds it to `data score_mult`. The 60th Anniversary builds have no Bond Women (no line; the recipe refuses it).

**Measured (emulator, the stock Bond LE 1.06 and Pro 1.06 cards, 2026-10-31, rig 1):** a blocks mode started at the
ball start scored 1000 when the value read 1, and 1000 again when it read 4, after an instrument gave player 1 three Bond
Women and called the game's own start: the game's playfield multiplier went 1 to 4 within the frame, the score 1000 to
5000, and the mode's END said "2 scores, total 5000" on both. No abort.

### A line under its name (PAD-547)

The game's own modes show a running value under their name: James Bond's Duel on the Disco Volante has
"SUPER JACKPOT = 53,200,000" under its status bar, growing as shots are made. A blocks mode ticks "a line under its
name" (`"info": {"on": true, "text": "SUPER JACKPOT", "value": {"k": "var", "name": "superjackpot"}}`) and shows its
words, " = " and the value with commas while it runs, written again only when the value changes, hidden under a display
of the game's and gone at its end (a drain: at once).

Nothing in it is a title's own. The build adds the line as one more screen of the mode's, `PadMode_<slug>_Info` with
its words `PadMode_<slug>_Info.PadMode_<slug>_Info_Words`, so it goes on every title that takes screens, in white in
the HUD scene's lettering. Where it goes is the port's: `text info_line_at <x> <y>`, the middle of the line in glass
pixels. A port that names none gets it centred under where a mode's screen shows its words (680, 450).

```
text info_line_at 679 510      # james_bond_le-1.06: under the status bar, where the game's own mini-wizards put theirs
```

The port's place is where it starts. "Place on the screen…" beside the setting (or "Lay out on the screen…" on a mode's
page) opens the Scenes editor on the title's HUD scene with the line in it beside the mode's screen (PAD-323), where the
build will put it; dragging or sizing it there saves into the mode's `info_layout` (the same keys as `screen_layout`),
and the build places it so. Emulator-proven: a line moved 40 px lower in the layout is drawn 40 px lower on the glass.

A mode in C does the same with `pm_node("hud", "PadMode_<slug>_Info")`, `pm_text` and `pm_set_text`, its assets.json
saying `"info_line": true`.

**Measured (emulator, stock Bond LE 1.06 card, 2026-10-12, rig 1):** a blocks DAF WIZARD built by Try it's own code,
its name in the blue bar and SUPER JACKPOT = 5,000,000 under it at the start, 6,250,000 and 7,500,000 after two Side
ramps, gone with the TOTAL over its end clip. With main's code the same mode showed the bar alone. No abort.

**Its TOTAL as the game's own (PAD-574).** A mode whose screen is words alone also gets two blank screens of its own,
`PadMode_<slug>_TotalName` and `PadMode_<slug>_Total` (assets: `total_name_node` / `total_node`), 12 and 55 px under
the port's `info_line_at`: a blocks mode writes "TOTAL" and its number into them at its end, hides its words screen
and shows them for 3 s, under the bar as James Bond's own modes end. An Award block on a mode with no HUD shows on
its own screen, and an End the mode right after an Award lets it show (and one Award of When the mode ends after it)
before the TOTAL. A mode in C uses the two screens with `pm_node`, `pm_text` and `pm_set_text`. Emulator-proven on the
stock Bond LE 1.06 card (rig 1, 2026-10-14) with the owner's own BON APPETIT blocks: SUPER JACKPOT for 2 s, then TOTAL
14,000,000 under the bar for 3 s, then all gone. No abort.

**A scored number under the bar (PAD-709).** A words-alone mode also gets `PadMode_<slug>_Points` (assets:
`points_node` / `points_text`), a blank screen 110 px under the port's `info_line_at`, its number at 5x the HUD font (the
game's own mini-wizards pop a scored shot up about 140 px high there). While the mode runs, a Words block with a value
(or an Award block with one) writes the number into it instead of over the video, its words if any small over it on
the TOTAL's word line, and hides the mode's info line meanwhile (3 s for Words, the Award's own seconds); it keeps out
of the way of the game's screens. An Award's number holds the TOTAL back as PAD-574's did; a Words block's goes with
the end. A card built before it has no such screen and the number goes over the video as before. The Scenes editor
lays it out as a third part ("Place on the screen..." beside "as words over the video"), saved as assets.json
`points_layout` (the keys of `screen_layout`). Emulator-proven on the stock Bond LE 1.06 card (rig 3, 2026-10-24) with a
BOND VS SUMO like the reporter's: 1,000,000 large under the green bar (about 760 x 95 px), the SUPER JACKPOT line back
3 s later, an Award's JACKPOT over its 2,500,000, the TV clear throughout; main's code drew both over the TV. No abort.

### A full-screen clip on a machine: drawn at the frame hand-over (PAD-301)

On David's Premium 1.16 (2026-10-01, a traced card and a phone video) a mode's full-screen clip (`pm_clip`:
the intros, the endings, ANGUIRUS's spikes and rolls) lost whole frames to the HUD in bursts a few times a
second; the emulator never showed it. The backdrop was clean, and the video surface reported "playing" on
every read: it was not the decoder.

How the game hands a frame to its renderer: the main loop runs the tick, asks whether the renderer is
idle (frame begin), builds its frame only then (frame end, entered with r0 = 0 when it builds), and ends
either way in the KICK that wakes the renderer thread. The renderer takes the whole pending list whenever it
wakes or finishes a frame and finds it pending. The runtime used to advance and draw the clip's player from
the TICK, before the begin: that marks the renderer busy every turn, so the game hardly builds (the
emulator: one frame in a six-second intro, the HUD processes starved under the clip, run h10); and on the
machine, whose GPU needs about two refreshes a frame (the game built ~29 frames a second there), the tick's
draw is refused while the last frame still holds the player, and the next frame the game builds goes to
the glass with the HUD alone.

With `site frame_end` and `site frame_kick` in the port, the runtime advances and draws the player at the
kick of each frame the game built: the last thing in the frame, over the HUD, while the game's display
keeps running under it. Each clip's end logs how many frames the game built while it played and how many
went to the glass without it; once a minute the log says how many frames the game built
(`frames: the game built N of M frame(s) in the last minute`). A port without the lines keeps the tick;
`value clip_draw_at_kick 0` puts a port with them back on the tick while still counting (an A/B).

```
site frame_end           0x00405f34 0xe3500000 0xe92d40f8   # godzilla_le 1.16
site frame_kick          0x002a5530 0xe92d4070 0xe2906008
```

`frame_sites.py <game ELF> <tick address>` finds both from the tick site (the main loop's call after the
tick is the begin; frame end is the call fed the begin's saved answer; the kick is frame end's tail jump).
Both Godzilla Pro ports carry them, found that way and checked against the stock programs.

**A hold also keeps the game's foreground WORDS off the glass.** A layered foreground of the game's (a shot
award, a multiball's start screen) shows its clip, then its own scene, whose words sit where a mode's title
and instruction line do. The hold keeps a new foreground that does not beat it from starting, but one
already up when the mode starts played on: on the machine, MELTDOWN's start showed two instruction lines
on top of each other. While a hold is up, the scene of the foreground now is not shown (`scene_show` is
handed a null scene) unless the foreground's priority beats the hold, as the Maser's award and the battle
select do; its clip and the rest of the game's display are untouched. `value hold_hides_fg_words 0` turns
it off.

While the clip plays, a `scene_show` of the video player by anything of the game's is skipped (a framed
award already up when the mode started draws the one player in its own slot, under the HUD, and the
hand-over's draw would then be refused as a second copy): the hand-over draws it, once, last.

**The emulator at the machine's cadence:** `PAD_SWAP_VBLANKS=2` makes a swap take two refreshes, and
`PAD_REFRESH_HZ` sets the panel's own rate (a real panel is not locked to the game's 60 Hz timer); a
Spike 2 run defaults to 2 (watch.sh; Godzilla only until PAD-357). Measured 2026-10-01 on Premium 1.16 at `PAD_SWAP_VBLANKS=2
PAD_REFRESH_HZ=58` (runs abA/abB, abAfg/abBfg3, abBc3 in C:\tmp\PAD-301): the old route built one frame
per full-screen clip and that frame went out without the clip; the hand-over built 87-305 frames per
clip, every one with it. With the Maser's award up when MASER BARRAGE started, the old runtime showed both
title lines and both instruction lines on top of each other; the hold now leaves only the mode's, and the
intro plays over the HUD. segv 0 in every run.

### The HUD at the glass's edges

A code mode's `assets.json` names a `hud`; the build (`pinball_decryptor/plugins/stern/mode_hud.py`) adds
ONE Sprite group per mode to Godzilla's slide-outs scene `32e6ae28`, laid out as the game lays out a
battle, lettered in the game's own font (GameFont_Primary white and GameFont_Secondary orange, with their
kerning, carried in from the Ebirah battle scene) and hidden until the mode shows it:

```json
"hud": {
  "title": "KING GHIDORAH", "line": "SHOOT THE LIT HEAD",
  "counters": [["LEFT HEAD", "3", "HEALTH"], ["MIDDLE HEAD", "3", "HEALTH"], ["RIGHT HEAD", "3", "HEALTH"]],
  "timer": {"label": "GHIDORAH", "icon": "bolt"},
  "gauge": {"label": "SEVERED", "kind": "diamond", "count": 3, "colours": [[255, 170, 0]]}
}
```

- `title` / `line`: above the score panel (y 444 / 538), the battle's title and instruction line;
- `counters`: up to three across the top (x 17.6 / 573.6 / 1123.6): a label, a big value, a sub-label;
- an award line and a line under it in the middle (for a moment: a jackpot, a head severed);
- `timer`: the stock BATTLE badge's panel with the mode's own green LED label and a glowing disc with its
  icon (`xilien`, `radiation`, `bolt`, `ghidorah`, `oxygen`, `maser`, `anguirus`, `rage`, `crystal`, `snowflake`,
  `rose`, `claw`), in the BATTLE badge's slot (y 267), the seconds in its window. A picture named `badge.png` in
  the mode's folder is its icon instead (PAD-690: its alpha, or its brightness, fitted into the disc). No two modes
  of a card wear the same drawn icon: the build gives a mode whose icon an earlier mode took, or that names none,
  the next free one;
- the progress panel (PAD-680, PAD-690): a column at the right edge, under the rage meter and over the player
  score panels: up to 7 slots, the badges scaled to fill it; the modes' latest progress notes stand in it (each
  mode's badge and the shots it still needs, newest on top, the oldest dropping off) until a mode starts or the
  game ends. It steps down while one of ours runs and while any mode of the game's runs (`pm_aside`: PAD-733, a
  timed mode's TIME LEFT sits there - SUPER TRAIN LOOPS - as a battle's RIGHT spins do). A mode with the timer off
  still has a badge there (its label and icon);
- `gauge`: pips on the right edge (`spike`, `segment` - filled from the bottom - or `diamond`), each a lit
  and a dark picture; or (`"kind": "bar"`, PAD-416) ONE meter in the stock POWERUP meter's manner at the
  glass's top-right corner - a metal frame with the mode's `icon` in a diamond, a glass tube in five cells and
  `count` (up to 40) slices of liquid in `colours` filling it from the left, `words` (two lines) and the label
  (the mode writes it: its percent) beside it, as the stock meter's are beside it in the top-left. GODZILLA
  ANGRY's RAGE meter is one (David: "the whole meter should be 100% towards the mode"). It is drawn, not taken:
  the stock meter is no picture in any of the card's scenes.

Every picture of a HUD goes on the card PREMULTIPLIED, as the game's own are (a half-transparent pixel of the
game's has no channel above its alpha): in plain alpha, whatever fades (a pip's glow, a glass's shine) was
drawn as solid colour - the "colors outside the meter" David took for a glitch (PAD-416).

In C, `intricate_kit.h`'s `struct kit_hud` drives it (`kit_hud_begin`, `kit_hud_title`, `kit_hud_counter`,
`kit_hud_timer`, `kit_hud_gauge`, `kit_hud_award`, `kit_hud_note`, `kit_hud_hide_in`, `kit_hud_tick` every
tick). Texts are written only when they change and hidden by writing a space: only a Sprite may be shown
or hidden (a Text's visibility slot is another virtual), so the badge, the gauge and each pip's pictures
are Sprite groups of their own. The names are `PadMode_<folder>_Hud`, `..._Hud_Title`, `..._Hud_C1_Value`,
`..._Hud_Timer.PadMode_<folder>_Hud_Timer_Num`, `..._Hud_Gauge.PadMode_<folder>_Hud_G1_On` and so on.

### Bar meters and the screen fade (PAD-1405)

On every title that takes a mode's screens (not only Godzilla), a mode can have up to four BAR METERS (a health bar
per character, an energy meter) and up to three SCREEN FADES (the whole glass to a colour: X-Men 2.0's fade to black
with a red glow before the Optic Blast), with no clip. The card build (`mode_meters.py`) adds them as screens of the
mode's own in the title's `hud` scene: a meter `PadMode_<folder>_Meter<k>` is a frame, its words
(`..._Meter<k>_Words`, the game's words font) and 20 fill pictures `..._Meter<k>_L<j>` (the bar filled to j of 20);
a fade `PadMode_<folder>_Fade<k>` is 16 pictures `..._Fade<k>_L<j>` of one colour over the whole glass at stepped
strengths, even (`flat`) or strongest at the edges (`glow`). Each level is a Sprite holding its picture (only a
Sprite can be shown and hidden), premultiplied as the game blends them. A blocks mode names them in its settings
(`meters`) and with Fade the screen blocks (`{"op": "fade", "color", "style", "to": percent, "ms"}`): one fade
per colour and look its blocks use.

In C, `intricate_kit.h`: `struct kit_meter` (`{ .scene = "hud", .node = "PadMode_<folder>_Meter1" }`),
`kit_meter_set(m, value, most, words)` (words 0 = the label the build gave it), `kit_meter_hide`, and
`kit_meter_tick` every tick; `struct kit_fade`, `kit_fade_to(f, percent, ms)` (0 ms = at once; from wherever it is
now), `kit_fade_off`, `kit_fade_tick` every tick. The ticks find the nodes twice a second until the scene has loaded,
hide every one at once (a built screen is visible until a mode hides it) and then write only what changed. A card
built without them finds nothing and shows nothing; the mode runs. Emulator-proven on Uncanny X-Men LE and Pro 0.98.

### Clips by cue

`assets.json` `"clips": {"intro": "intro.mp4", "loop": "loop.mp4", "sever": "sever.mp4", "won": ..., "lost": ...}`:
the build adds each to the video bank as `PadMode_<folder>_<Cue>` (the old `clip` stays the "start" cue,
`PadMode_<folder>_Clip`) and names them in `<folder>.assets` (`clip <cue> <name>`). `pad_mode_assets.h`:
`pa_start` plays the intro (or start) clip full screen and asks for the loop behind the HUD;
`pa_clip_event(&own, "sever")` plays a clip once in the backdrop's place; `pa_clip_full(&own, "won")` plays
one full screen (an ending); `pa_end` gives the city back. Every clip is cut to fill the 1360x768 glass.

### Light shows

`pm_lamp_xy(i, &x, &y)` gives an insert's place on the playfield picture (the port's `at X,Y`: x 0-300 across,
y 0-600 down) and `pm_lamp_paint(i, rgb)` holds it solid in a colour, quietly (only a change reaches the
game). `intricate_kit.h`'s `struct kit_show` runs a list of steps - a burst or an implosion from a place, a
band sweeping up, down or across, a turning beam, a rainbow, a strobe, sparkles, fire, a pulse, a chase
round a point, lightning, a fade - each for its milliseconds in its colours, with the GI strings kept, dark
or flashing. At its end every insert goes back to the game and the mode's own shot lights are sent again.
Each example has its own start and end shows (`SHOW_START`, `SHOW_WON`, `SHOW_LOST` in its C file).

## Watching the game's own rules play (item 158)

To see what one of the game's OWN compiled rules does with each shot (a battle's spinner counts, a
multiball's moving targets), `stock_probe.c` is an instrument, never a card's mode: it reads a config
(`stock_probe.godzilla_le-1.16.cfg` for Godzilla Premium/LE 1.16), finds each watched rule through the
game's manager and wraps three of its vtable slots (start, stop, shot handler). Every call still goes
to the game's function; around it the probe logs the incoming shot, the rule's shot mask and lit shots
before and after, the rule's own counters, its start and stop with the caller, and the award calls.
`/dump/stockprobe.start "<id>"` starts a rule for the player up, from the tick. Build it with
`build_mode.sh -o stockprobe.so stock_probe.c`; read its log with `stock_probe_read.py`. The file
headers say everything; the addresses in the config are desk-read and checked at run time.

`lamp_watch.py` is the matching insert log: the shim's decoded LED block (`dump/padled`) sampled every
100 ms, by the insert names of the port's `lamp` lines. In a game every insert animates, so a rule's
lights read as a change against a window before it (`lamp_watch.py report`).

Emulator-proven on Premium/LE 1.16 (muted): rules 12 (battle vs Ebirah) and 4 (tank attack multiball)
started on demand with a ball in play and played their own start screens; the Ebirah spinners' counts
fell by one on each spinner's middle bit (0x200, 0x2000, 0x20000) while the Left ramp changed nothing;
a tank on the Right ramp was destroyed by it. Every switch dispatches `0x1` too, and a spinner closure
dispatches its three bits separately.


## Stock mode shots as data (item 159)

Item 158 measured that a stock mode's LIT MASK (the `initial_mask` rows of "The game's own modes",
the getter cmode's START stores) is not what two of Godzilla's rules play. Tank attack multiball (4)
never reads it: its shots are a six-entry PATH the tanks walk, and a hit on the entry a tank stands
on destroys it. Battle vs Ebirah (12) rebuilds it from three per-player SPIN COUNTS at every start.
Item 159 puts what those rules really play into the table, so the Modes tab edits it as data, and
marks the rows that do nothing. The audit of all 26 modes (the item's scratch folder,
`START_AUDIT.md`, desk-proven on both builds) found six more whose own start stores the mask again.

### Three more kinds, three marks

The grammar of "The table format (format 1)" grows, read by `pinball_decryptor/plugins/stern/
stock_modes.py` (an older reader skips a kind it does not know and keeps the row read-only):

| kind | tokens | the word(s) | a new value must |
|---|---|---|---|
| `path <va>` | 1 | a 16-byte tank path entry `{u64 position, u16 lamp, u16 id, u32 0}`: four words; the value is the position mask, the lamp and id are kept | be ONE bit the switches send alone, held by no other position; or 0 = NONE (below) |
| `qword <va>` | 1 | a u64 data pair (a spot list entry): two words | fit 64 bits |
| `insn <va>` | 1 | an instruction that LOADS the number from elsewhere (`ldr rd,[rn,#off]`); the table's value is what it loads, measured | be an 8-bit value rotated (1..255 in practice): the load becomes `mov rd,#N` on the same register; back to stock is the load word again |

- **`inert <why>`** after the class: the row is read-only and the tab says why. `inline_copy`: the
  mode's getter slot is cmode's own, and cmode's START uses an inlined copy of the base getter
  (tank attack; emulator-proven, item 158 edited-1). `start_rewrites`: the mode's own start stores
  the field again (Ebirah, emulator-proven; godzilla multiball, planet X multiball, titanosaurus,
  megalon, king of the monsters, planet X hurry-up: desk). A stale staged value for such a row is
  never written; a card that holds an older app's edit of it still goes back to stock.
- **`fixed <why>`** on a `path` row: `seed` (tanks appear there: the position is a word in the
  game's code too, `0x109cbc/0x10a660`, `0x109cd8`, `0x109cd0/0x10a5fc` on Premium/LE 1.16) or
  `goal` (every tank heads there, `0x109c78/0x10a5ec/0x10a654`). Read-only, with the reason; so
  only positions 2 (Left ramp) and 4 (Top spinner) can change.
- **`follows path`** on a row the Write keeps IN STEP with the mode's positions: the counted-shots
  words (v[47], `0x108d84..0x108d8c`: the OR of the six positions, `moveq`/`movteq`) and the spot
  list (v[48], `0x640930`, six u64: a replaced position's entry follows it; a NONE position's entry
  stays, since it is then neither lit nor counted and the game never spots it). Never staged by
  themselves; planned with the family (`stock_modes.family_words`), and back to stock with it.

**NONE** (a `path` row staged at 0): the entry becomes a whole copy of its neighbour AWAY from the
goal (lamp and id included), so the walk skips it: position 4 := position 5 is what item 158's
live-3 proved (no tank ever stood on the Top spinner, TANK 4 stayed dark, the rule ran and ended as
stock). The tab's picker offers none, then every single-bit shot of the port that no other position
holds; Big loop is never offered (the census saw it dispatched with `0x1` in one mask, and the tank
handler needs an exact 64-bit match). A choice whose OR with the other positions does not encode in
the counted-shots `moveq` is refused with the reason.

The rows (both builds; Pro 1.15's addresses desk-read on its ELF, `desk\words159.txt`):

```
number 4 path.0 0x800000000 path 0x640960 00000000,00000008,0b7f0072,00000000 word fixed seed
number 4 path.1 0x100000 path 0x640970 00100000,00000000,0b6d0090,00000000 word
number 4 path.2 0x80000 path 0x640980 00080000,00000000,0b6c0093,00000000 word fixed goal
number 4 path.3 0x800 path 0x640990 00000800,00000000,0b64009a,00000000 word
number 4 path.4 0x200000 path 0x6409a0 00200000,00000000,0b6e00ad,00000000 word fixed seed
number 4 path.5 0x2000000000 path 0x6409b0 00000000,00000020,0b80007b,00000000 word fixed seed
number 4 path.counted.lo 0x380800 movwt 0x108d84 0x108d8c 03a00b02,03400038 word follows path
number 4 path.counted.hi 0x28 imm 0x108d88 03a01028 word follows path
number 4 path.spot.0 0x80000 qword 0x640930 00080000,00000000 word follows path   (.. spot.5)
number 12 spins.left 15 insn 0x81020 e5905078 word
number 12 spins.top 40 insn 0x81028 e594607c word
number 12 spins.shield 15 insn 0x81038 e5945080 word
```
(Pro 1.15: path `0x630240`, spot list `0x630210`, counted `0x10654c 0x106554` / `0x106550`, refill
loads `0x7f850 0x7f858 0x7f868`.) Ebirah's three loads are in the refill `0x81018`, which both refill
paths run (v[5] and king of the monsters' start): the constructor's words `0x80fdc`/`0x80fec` stay,
one of them shared by two spinners, which is why the loads are the rows.

### Measured (item 159, 2026-09-23, emulator-proven on Premium/LE 1.16, muted, the app's rig)

The set built THROUGH the app (`engine.write_overrides` from a project that staged position 4 = none
and left spinner spins = 5) differs from stock at six words: the entry `0x638990/0x638998` (path[3] :=
path[4], lamp 173), `0x100d84` (counted lo `moveq r0,#0`), `0x079020` (`mov r5,#5`) and the two bypass
words. Against a stock control run with the same presses (the item's scratch runs):

- Ebirah started `pw+0x8c 5` (control 15); five single closures of the Left spinner took it 5 -> 0,
  the fifth cleared the bit (field `0x22200 -> 0x22000`) and paid the 5,000,000 stage award (`lr
  0x81858`) at once (control: 15 -> 10, no award); the top and shield spinners, the 10M and 15M
  awards and the 25M final blow (`STOP 12 reason 1 lr 0x81f2c`) followed as stock.
- Tank attack ran 132 s with 54 active states and NO record ever on 0x800 (control: 3 of 47); the
  right-side walk went bit 37 -> Right ramp -> Godzilla target; all four Top spinner presses into the
  handler changed nothing (control: one killed a tank, `w+0xa8 0->1`); the TANK 4 insert lit 5% of
  the samples (the light-show background; control 13%); the rule ended through the tilt / end-of-ball
  path (`lr 0xd6190`) as the control.
- Health both runs: segv 0 (gzwatch.log and game.out), fatal 0, [validation] 0, no GAME VALIDATION
  ERROR; the rig at 0 processes after, the app's own stage untouched.
- Revert (desk): the rows back to Stock write back exactly the four stock words over the edited ELF
  (equal to stock but for the bypass), and the Emulate tab's call says "Nothing to write".

### Not in this item

Ebirah's FINAL shot (Pop bumper or bit 42: `0x81514/0x81518`, the handler's tests `0x8175c/0x81760`,
v[38] `0x80144/0x80164` and the lamp entries) stays code; adding a shot to Ebirah (item 160's remap);
moving a seed or the goal position (the code words above would have to follow); the other 24 modes'
own shot data (each needs an item 158-style reading first). What the live initial_mask rows do in
play (modes 2, 5, 6, 9, 10, 11, 18, 21, 23, 24, 26: their getter IS called) is measured only for
tesla strike (item 144: its lights come from its own `start.lit_mask` field).

## Counts as: a stock rule takes another shot for one of its own (item 160)

Item 158 showed that a rule the game shipped with cannot be given a new shot by data alone: the
battle vs Ebirah's shot handler (Premium 1.16 `v[42]` at `0x816e8`) tests the RAW shot mask for
`0x200`, `0x2000` and `0x20000` (its spinners' middle bits) and `0x40` / bit 42 (the final blow),
and a lit, lamped Left ramp still scored nothing. So a shot the rule does not know has to ARRIVE
as the bit it tests, and that is what the runtime's stock-rules section does, from a table:

```
# stock.cfg, beside the mode files (a card: /usr/local/padmode; the rig: /dump); read twice a second
counts_as 12 Left ramp -> Left spinner
```

**What the runtime does.** The port names each rule (`rule 12 0x00636d78 Battle vs Ebirah`), the
manager's get function (`site stock_rule_get`, checked like every site), the manager (`data
stock_mode_manager`) and this build's slots (`value stock_slot_shot 42`, `stock_slot_active 14`,
`stock_field 0x18`). A rule a row names gets its shot slot WRAPPED, once, the way `stock_probe.c`
wraps it (the vtable word replaced by our function, which calls the original with r0-r3 and four
stack words passed through), and only when the object the manager returns carries the port's
vtable pointer, so a port for another build wraps nothing. In the wrap, a dispatch whose bits are
all inside a row's first shot is REPLACED by the row's second shot, one bit, while that bit is lit
in the rule's own per-player mask (the u64 at obj + 0x18 + 8 x player). It is never ORed in, and
once the rule clears the bit (Ebirah at a spinner's last spin) the shot passes through untouched:
a finished target never receives its bit again (item 158's check: a second decrement past 0 leaves
the battle unwinnable), and the `0x1` "a switch was hit" dispatch and any multi-bit mask are never
touched. An empty table, or a file that is gone, passes every shot through. While the target bit is
lit the first shot's inserts are held on the runtime's own lamp layer (priority 255) in the row's
colour and blink (Ebirah's yellow, 300 ms on / 200 ms off unless a `light <rule> <colour>
[pattern] [ms] [on ms]` line says otherwise), and handed back when the bit clears or the rule
stops; the rule's own lamp table (full, 6 entries on Ebirah) is not touched. The table is a
pointer swapped on the tick after a full rebuild, so the wrap on the game's thread never sees a
half-written row. Every decision is a `[pad] stock:` line in `mode.log`.

**The spin-count trap.** One ramp = one spin. A ramp standing in for Ebirah's left spinner needs
the spinner's 15 hits (200,000 each), unless the count word is lowered (item 159's rows). The
spinners' middle bits are `shot` lines of both Godzilla ports now (`Left spinner`, `Top spinner`,
`Shield ramp spinner` on Premium; `Right spinner` on Pro), so the table names them as it names any
shot; a mode may score on them too.

**In the app.** Modes tab, "Counts as…": a table of rows {rule, shot, counts as} for the project's
card (the rules and shots its port names; a card without a port, or a port without `rule` lines,
says so and takes no row). The rows are the project's `modes/stock.json`; Write renders
`stock.cfg` into the modes' system-partition payload (`mode_install.py --file`), Try it drops the
same file in `/dump`, and a card's own `stock.cfg` rides with its modes into the emulator
(`cardmodes.sh`). The file goes with the project's modes: a card needs the runtime, which Write
installs with at least one mode. A project of rows alone writes no table: the Write list and the
Write log say so ("NOT written ... at least one mode"), and with a mode the table's own line names
the rows ("the game's own rules take another shot (stock.cfg): ...").

**From C** (`pad_mode.h`): `pm_stock_rule_count / _at / _object / _active / _field`,
`pm_stock_counts_as(rule, from, to)` for a row of a mode's own, and for item 161
`pm_stock_rule_hook(rule, fn)`: `fn(rule, &shot, obj)` sees every shot before the game's handler,
may change it, and returns 1 to run the game's handler with it or 0 to keep it from running at
all; `pm_stock_rule_unhook` leaves the wrap passing through. A probe that wraps the same slot from
its tick (`stock_probe.c`) wraps FIRST, because the runtime's wraps go in after the modes' ticks:
the probe then logs what the game's handler receives.

**What is measured** (emulator-proven on Premium/LE 1.16, 2026-09-23, muted, the app's rig, a stock
card copy, two runs back to back with the same presses; the run object = this runtime +
`stock_probe.c` + `mode_file.c`, the probe wrapping Ebirah's `v[42]` first so its `SP SHOT` lines
say what the handler received; the pinned `prebuilt/mode.so` is built from the same runtime
source). The battle (rule 12) started by the probe's trigger with a ball in play:

- REMAP (`counts_as 12 Left ramp -> Left spinner`): the runtime wrapped the slot (`rule 12 Battle
  vs Ebirah obj 0x7b53f0 vtable 0x636d78: shot v[42] ... wrapped`). Every Left ramp closure entered
  the handler as `0x200` (`SP SHOT 12 ... shot 0x200 ... pw+0x8c 15->14`, then 14->13 ... 1->0), each
  paying 200,000 at the spinner's own site (`caward_add val 200000 lr 0x81da8`, 15 of them, all from
  ramp hits); the 15th cleared the bit (field `0x22200 -> 0x22000`) and paid the stage award
  (`val 5000000 lr 0x81858`; the glass read EBIRAH LEFT SPINNER AWARD 5,000,000). With the file
  REMOVED mid-battle (`stock.cfg gone - ... a wrapped rule with no row passes every shot through`)
  the next ramp entered as `0x100000` and changed nothing; put back (`1 counts_as row(s) live`) the
  next one counted (10->9). In the final phase (field `0x40000000040`) a ramp `passed through -
  0x200 is not lit`. The top and shield spinners ripped to 0 (10,000,000 and 15,000,000), the Pop
  bumper paid 25,000,000 and stopped the battle as won (`SP STOP 12 ... reason 1 lr 0x81f2c`; the
  glass: EBIRAH FINAL BLOW 25,000,000, FINISHING BONUS 11,000,000). LEFT RAMP (the insert oracle,
  100 ms samples): yellow 255,255,0 in 62% of the settled window (a 300 on / 200 off blink on the
  runtime's layer at 255; the control: white 100%, the base game's own light), handed back the
  moment the count hit 0 (`1 insert(s) of 0x100000 handed back`; off 100% after). Health: segv 0,
  fatal 0, `[validation]` 0, throw 6 (the boot baseline).
- CONTROL (`stock.cfg` with comments only): `0 counts_as row(s) live`, nothing wrapped; the same
  sixteen ramp closures entered as `0x100000` with `pw+0x8c 15` unchanged and no award; the left
  spinner's rip took 15->0 (its 15 x 200,000 at the same `lr 0x81da8`), the same stage awards, final
  blow and stop. LEFT RAMP white, never yellow.

Not measured: the tank (rule 4: a row is desk-checked only; a tank hit needs the exact position
bit), `light` lines, a C hook (`pm_stock_rule_hook`), a row from C, Pro 1.15 (its port lines are
desk-read from item 158's address pass), a card built by Write with `stock.cfg` on it (the file
goes through the same `mode_install.py` path as the mode files; not booted), the Modes tab's
dialog on the glass (its service is tested in-process).

### Instead of: a stock rule's shot MOVES (PAD-699)

David, 2026-10-23: "change the rules for the modes like gigan and biollante and space Godzilla ... Choose
alternate shots and integrate into the modes." A `counts_as` row ADDS a shot; an `instead_of` row MOVES one:

```
instead_of 14 Big loop -> Left ramp      # battle vs Gigan: the Big loop is its Left ramp now
```

- **The new shot counts as the old one**, exactly as a counts-as row (while the old bit is lit in the rule's
  per-player field). **The old shot alone no longer counts**: while its bit is lit, a dispatch of just that bit
  is dropped and the game's handler is not run for it (as an item 161 handler's `PM_STOCK_DONE`). Rows are tried
  remap first, then drop, so two rows that swap two shots of a rule work.
- **The 0x1 "a switch was hit" bit rides along.** Godzilla's Big loop arrives as `0x1000000001`: the decision
  looks at the shot's own bits, so the loop can stand in, and keeps the 0x1 when it becomes the target (the
  handler saw it so in stock). A dispatch of 0x1 alone is never touched. This applies to counts-as rows too.
- **The light moves with the shot.** Every tick, each insert of the new shot shows what the game is showing on
  the old shot's first insert: the top layer of the game's (none of ours) holding each of its lights - its
  colour, its blink, King Ghidorah's arrows going yellow, green, red. The old shot's inserts are held dark on the
  runtime's layer. An old insert of one light (a powerline) gives its level in the row's colour (yellow unless a
  `light` line says otherwise). `light` lines colour counts-as rows only.
- **Every mode of the game's is named** (`rule` lines, game_mode_blocks.stock_rule_lines, written into the
  Godzilla ports by `stock_rule_lines.py <program> <port>`; a derived port gets them from its own program when
  its reference names rules, portgen REVISION 6). The runtime keeps 32 rules and 24 rows (`N_STOCK_RULES`,
  `STOCK_ROWS`; stock_remap.MAX_ROWS).
- **In the app:** the game mode's page, Shots: `<shot> instead of <shot>` (the default) or `counts as`. A row is
  `{"rule", "from", "to", "instead": true}` in `modes/stock.json` (a row without `instead` is a counts-as row, as
  every older project's).

**What each Godzilla battle tests (the probe, stock Premium/LE 1.16 and the Heisei 1.99D card, which renames
them):** every battle's handler gates a shot on its per-player field, so a moved shot works for all of these.

| rule | stock name (Heisei 1.99D) | stock shots |
|---|---|---|
| 12 | Battle vs Ebirah (BIOLLANTE) | the three spinners' middle bits 15 / 40 / 15, then Pop bumper (or bit 42): final blow |
| 13 | Battle vs Titanosaurus (DESTOROYAH) | Powerline left, center, right in turn (4M, 7M, 10M; shield targets 1M), Maser (15M), Godzilla target (final blow) |
| 14 | Battle vs Gigan (GIGAN) | both ramps lit, 8 hits (alternating = a combo), the 8th wins |
| 15 | Battle vs Megalon (SPACEGODZILLA) | one lit shot hopping (left spinner, Pop bumper, Building, ramps, center spinner), 7 hits, a shot timer multiplies |
| 16 | Battle vs King Ghidorah | multiball: ramps, Building, Big loop, Top spinner all lit; each builds the jackpot; arrows change colour |
| 6 | Megalon and Gigan Multiball (MEGAGUIRUS) | multiball: Building and the shield ramp spinner's first bit jackpots |
| 17 | Ghidorah and Gigan (BATTRA) | its first phase pays ramps, loop and top spinner WITHOUT its field lit (field 0x1): a moved shot cannot land there |

**Emulator-proven (2026-10-23, muted, rig 1; stock_probe.c beside the runtime):** on stock Premium/LE 1.16 and on
David's "Heisei 1.99D + daveyvandy modes v20" card with the app-rendered stock.cfg: every old shot dropped
(`no longer counts - it moved to`), every new one entering the handler as the old bit; Gigan won by 4 Big loops +
4 Buildings (`STOP 14 reason 1 lr 0x909e0`), Destoroyah won through Left ramp / Big loop / Right ramp, Maser and
the Godzilla target, Biollante's 25,000,000 final blow from the Godzilla target (`STOP 12 reason 1 lr 0x81f2c`)
after two Pop bumpers did nothing, SpaceGodzilla's lit ramps taken by the shield targets, King Ghidorah's three
shield targets paying exactly its ramps' and Building's jackpot builds, Megaguirus's Big loop its Building
jackpot. LEDs (lamp_watch.py): Gigan's BIG LOOP and BUILDING in the ramps' own colours, LEFT/RIGHT RAMP 0,0,0;
King Ghidorah's SHIELD inserts yellow, then green after a hit, then red, its ramps and BUILDING dark. No segv.

**The shot slot is each build's own** (`game_mode_blocks.stock_shot_slot`: the first virtual call of the shot
entry v[15], `ldr rX, [rY, #4 * slot]`): Premium/LE 1.16 and the Heisei cards 42, Pro 1.15 and Pro 1.16 41.
Pro 1.16's port had been drafted with Premium/LE's 42 / 45: a wrap of its v[42] saw no shot at all (called once,
at START, with other arguments); with 41 / 44 Gigan won through the Big loop and Building and Ebirah through the
Godzilla target on the emulator. A derived port takes both numbers from its own program (portgen `_stock_slots`).
Pro 1.15's lines are item 158's (its card is archival: not booted here).

## Rewriting a stock rule's shot logic (item 161)

Designed at the desk on 2026-09-23 from item 158's reading of the game's own rules (above), built on
item 160's per-rule wrap of the shot-handler vtable slot (the section above). The pieces in the repo:
`pad_stock.h` (the header an author's C sees), its implementation in `pad_mode_runtime.c` ("STOCK
RULES IN C"), `ebirah_rewrite.c` (a worked example: battle vs Ebirah with three different
shots in order, then the Building), and the port lines the accessors read in both Godzilla ports. The
readable pseudo-C of Ebirah's and tank attack's own code is reference material (Stern's logic) and is
NOT in the repo. What is emulator-proven is at the end of this section.

**What it is.** A stock rule (a battle, a multiball) is a compiled C++ object; its SHOT HANDLER is one
vtable slot (v[42] on Premium 1.16, v[41] on Pro 1.15) that the game calls with every dispatched shot
while the rule is active: `(this, _, shot lo, shot hi, [sp] factor)`. Item 160's wrapper takes that
slot. Item 161 lets a C file REPLACE what the slot does:

```c
#include "pad_stock.h"
static int on_shot(struct pm_stock_rule *r, uint64_t shot, unsigned factor) { ...; return PM_STOCK_DONE; }
PM_STOCK_HANDLER(12, on_shot);          /* rule 12 = battle vs Ebirah on Godzilla */
```

The handler returns `PM_STOCK_DONE` (the game's handler is not run for this shot) or `PM_STOCK_PASS`
(it runs, after item 160's remap table when the card has one). `pm_stock_call_original(r, shot, factor)`
runs the game's handler on purpose from inside yours. A full record (`PM_STOCK_RULE`) adds `started`
(after the rule's own START ran) and `stopped` (before its STOP) callbacks. Everything else about the
rule stays the game's: its start from the select screen, its timer, its screens, its lamps, its ending.

**The stock pieces an author reaches, all through the port** (no address in C):

| Piece | Call | Port lines |
|---|---|---|
| the rule object, the player | `pm_stock_rule(id)`, `pm_stock_player()` | `site stock_get`, `data stock_mode_manager` |
| its per-player lit mask | `pm_stock_field` / `_set` | `value stock_field_at` (+8 x player) |
| lit shots, active, running | `pm_stock_lit`, `pm_stock_active`, `pm_stock_running` | `value stock_slot_lit/active`, `stock_running_at` |
| any word of the rule's own | `pm_stock_pw_get/set` (per player), `pm_stock_w_get/set` | `value <rule>_<what>_at` |
| an award, as the handler pays one | `pm_stock_award(r, value)` = caward_add(rule's award, 0, value, 0) | `site caward_add`, `value stock_award_at` |
| a show, a game event | `pm_stock_show(id)`, `pm_stock_event(id, value)` | `site show_start`, `site game_event` |
| STOP as won / not | `pm_stock_stop(r, won)` = v[11](won ? 1 : 0) | `value stock_slot_stop` |
| Ebirah's spin counters, bits, stage awards | `pm_ebirah_spins`, `pm_ebirah_spin_bit`, `pm_ebirah_stage_award` | `value ebirah_*` |
| Ebirah's FINAL BLOW | `pm_stock_final_blow(r)` | `value ebirah_final_*` |
| tank's records, counters, pieces | `pm_tank_records`, `pm_tank_destroy`, `pm_tank_seed_wave`, ... | `value tank_*`, `site tank_*`, `data tank_path` |

Two of these are worth knowing about: `pm_ebirah_stage_award(r, which)` sets that spinner's counter to
1, lights its bit and runs the GAME'S handler with the spinner's own bit, so the game pays the last spin,
gives its 5M / 10M / 15M award in completion order, shows its stage screen, posts its reminder and,
after the third, writes its final mask itself; `pm_stock_final_blow(r)` sets the field to the final
mask and runs the game's handler with the final shot (the Pop bumper's bit), so the game pays
25,000,000 and the finishing bonus, shows EBIRAH FINAL BLOW, posts its events and STOPS the battle as
WON, i.e. the battle's own ending plays. Replaying the game's handler with a chosen shot is how a
rewrite keeps the game's ending without re-implementing it; item 158 proved (emulator) that those two
paths do exactly this when the real switches drive them.

**What the example does** (`ebirah_rewrite.c`; since PAD-691 test material in `tests/mode_examples/c/`, not
shipped, so the app offers no template for the rule): after the battle's own START it puts the Left
ramp in the field and holds its insert (yellow blink, `pm_lamp_shot`); a Left ramp hit pays what a spin
pays (200,000 x factor, `pm_stock_award`), takes the game's first stage award, and lights the Right ramp;
then the Big loop; then the Building, whose hit is the game's final blow. Any other shot does nothing,
as an unlit shot does in stock. With the file left out of the build the battle is the game's own.

**Port lines and the runtime's tables.** The accessors read about 20 `site` and 47 `value` lines per
build (the engine calls the handlers make, the slot numbers, the cmode fields, and Ebirah's and tank's
own words and pieces), in each Godzilla port right after item 160's `rule` lines. They took the
runtime's tables past their old caps (48 sites, 64 values: Premium's port now has 64 and 105), so
`N_SITES` became 80 and `N_VALUES` 128 (since raised: `N_SITES` 256 for PAD-363's mode starts,
`N_VALUES` 192 when PAD-381's held coils and scoop met PAD-379's shield at 129 Premium/LE values);
`tests/test_stern_mode_runtime.py` reads the caps from the source
and still fails a port that outgrows one. Every `site` word pair was read from the ELF by
`port_words.py`; the Pro 1.15 twins were checked against a decompile of both builds (every function's
shape the same), and nothing on Pro has run.

**How it reaches a card (the app).** A stock-rule rewrite is a CODE MODE of the project
(`modes/<folder>/<folder>.c`, the item 149 path): Write compiles the project's code modes with
`mode_file.c` into the card's `mode.so` in the app's Linux, so nothing new is needed to carry it; it
needs no `assets.json` beyond a name, no screen, no clip (the game's own play). The wrapper installs
only for rule ids a handler registers, so a card without such a file runs stock. What the Modes tab
shows for it, under the preview switch: in "The game's own modes" a CODE row per stock rule beside the
number rows ("Shot logic: the game's own" / "rewritten by <folder>"), a "Rewrite in C..." action on a
rule that copies a per-rule template (the example, for Ebirah) into `modes/<folder>/`, and the code
mode's usual row in the modes list with "replaces the shots of battle vs Ebirah" as its kind. Try it
carries it like any code mode.

**Open at the desk, settled by the implementation:** a handler sees the shot BEFORE the remap table (a
PASS'd shot then goes through it); a rule started by King of the Monsters pays through KOTM's award
in stock, the example pays through Ebirah's own and says so; the game's START rebuilds the mask and
resets the stage index on a second START, and the example's `started` runs after it, so the field is
the example's again.

**What is measured** (emulator-proven on Godzilla Premium/LE 1.16, 2026-09-23, the app's rig muted,
a COPY of the stock LE 1.16 card, nothing flashed): the runtime, the SDK's stock probe (six battles
watched), `mode_file.c` and the example, compiled into ONE `mode.so` the code-mode way
(`modes/ebirah_rewrite/ebirah_rewrite.c`; the app's own compile command built the same source to the
same shape). The run: a boot of 57 s; a game; the battle select opened on GIGAN and the game's own
START of rule 14 ran (`lr 0x1249d4`), so the harness STOPPED it (reason 0) and started Ebirah BY THE
TRIGGER (`SP START 12 ... lr 0x408445e8 field 0x0 -> 0x22200`, the game's own 250,000 start award
paid by its START, `lr 0x8548c`); the natural start of Ebirah with the rewrite present is therefore
NOT measured (the select screen's opening cursor differs between boots and the harness presses no
flipper; the control run whose select opened on Ebirah started it the game's own way). After the
start show: `SP STATE 12 ... field 0x100000` (the example's `started` put the Left ramp in the field;
the glass showed GODZILLA VS EBIRAH, YOUR SCORE 250,000, 15 / 40 / 15 SPINS LEFT). Then, one press
each, 10 s apart: Right ramp and Building OUT OF ORDER: 0 handler entries, 0 awards; Left ramp (stage
1): one entry of the C handler, 200,000 `lr 0x40847a20` (`pm_stock_award`), then the replay of the
game's handler with the left spinner's bit, 200,000 `lr 0x81da8` + 5,000,000 `lr 0x81858` + its
award screen (`caward_build 250,000 lr 0x818ac`), field -> 0x200000 (the Right ramp); Left ramp again
and Big loop OUT OF ORDER: 0 entries; Right ramp (stage 2): 200,000 ours + 200,000 `lr 0x81dc4` +
10,000,000 `lr 0x81f60`, field -> 0x1000000000 (the Big loop); Big loop (84 then 74, stage 3): 200,000
ours + 200,000 `lr 0x81c7c` + 15,000,000 `lr 0x821bc`, field -> `0x40000400040` (the game's own final
mask, written by its third stage, plus the Building); the glass: 00 / 00 / 00 SPINS LEFT, the mode's
score 31,450,000 (= 250,000 + 3 x 400,000 + 5M + 10M + 15M), and the game's OWN words "SHOOT POP BUMPER
FOR FINAL BLOW!" (the BG layer is the game's; see below); Pop bumper (the game's final shot): 0 entries
of rule 12, refused; Building: 25,000,000 `lr 0x81ebc` + 17,000,000 `lr 0x82080` (the finishing bonus)
+ `caward_build 2,100,000 lr 0x820bc`, then `SP STOP 12 battle_ebirah p1 reason 1 lr 0x81f2c` (the
game's handler stopped the battle as WON; the example's `stopped` ran before it), the glass GODZILLA VS
EBIRAH TOTAL 73,450,000. No `SP SHOT` line of the probe for any ramp, loop or Building press: the
game's handler never saw them; its only entries are the three replays (`lr 0x4084b608`, shot 0x200 /
0x2000 / 0x20000) and their `pw+0x8c 1->0` counters. Inserts (`lamp_watch.py`, 100 ms samples): in
each window ONE insert blinks yellow, the shot that is next, the rest held by the game: settled LEFT
RAMP yellow 40% (the others the start show's red / yellow 48 / 48), after stage 1 RIGHT RAMP yellow 39%
(the others orange 100%), after stage 2 BIG LOOP yellow 60%, after stage 3 BUILDING yellow 39%; in the
control none blinks alone (all eight 48 / 48, then all orange). Health: the game's own 6 throws, segv 0
in `game.out` AND `gzwatch.log`, fatal 0, GAME VALIDATION ERROR 0, no rig process left. CONTROL (the
same object built WITHOUT the rewrite, two runs): the ordered ramp / loop / Building presses reached
the game's handler (an `SP SHOT` line each) and changed nothing, the spinners and the Pop bumper won
the battle (`reason 1 lr 0x81f2c` after the Pop bumper, EBIRAH RIGHT SPINNER AWARD 15,000,000 on the
glass); one of them started Ebirah the game's own way (`lr 0x1249d4`, its select opened on Ebirah).
Two rewrite boots before the clean one CRASHED at boot / game start (`libpthread+0x8858`, r0 0x18: the
game's own null-singleton lock, seen by item 158's CONTROL run too) when the boot was slow under other
work on the PC (the probe ready at 127 s / 134 s instead of 57 s); the harness reboots when the probe
is not ready within 110 s. The order in the wrap: the C handler runs FIRST; a PASS'd shot then goes
through item 160's counts-as row (or a mode's `pm_stock_rule_hook`), then the game's handler.

**Not measured:** Ebirah started the game's own way WITH the rewrite (above); Pro 1.15 (its port lines
are desk-only, the twins checked by decompile); the tank accessors (`pm_tank_*`, desk-only: no tank
rewrite ran); a battle started by King of the Monsters; a second START while the battle runs; the
battle's on-screen words (the BG layer's text follows the SPINNER bits, so a rewrite's shots show the
game's default line, "SHOOT POP BUMPER FOR FINAL BLOW!" after the third stage); whether the stage
screens, which name the spinner completed, read well over a ramp. A rewrite's own words would need
the rule's display layer, which this item does not touch.

## The cabinet buttons as shots (PAD-1403)

Every Spike 2 title's modes can use the cabinet buttons as shots, picked like any other shot on the Mode page (start
on, score on, add a ball on, the blocks' "When a shot is made"):

| Shot | When it comes |
|---|---|
| Action button, Left flipper button, Right flipper button, Start button | the press |
| ... released | the release of a press made in a game |
| ... held 1 s, ... held 3 s | once, when the button has been held that long since its press |
| Left flipper + Action button, Right flipper + Action button, Both flipper buttons | the press that makes both held, either order (Cyclops' visor in Uncanny X-Men 2.0) |

Only while a game is played: a press in attract, the press of Start that begins a game, a tilt or the bonus give
none. The Beatles, Iron Maiden, Jurassic Park The Pin and Star Wars ELG have no Action button, so they offer no Action shots (Iron Maiden's program names a LOCKDOWN BUTTON (OPTIONAL) its cabinet lacks, PAD-1447). Each
button shot takes a shot bit the title's port does not use, highest first, in the table's order; a port short of
bits (King Kong: 9) offers the first ones (the presses, the flipper + Action combos, the 1 s holds). Godzilla's
ports already name the Action and flipper buttons' presses as `switch` lines (PAD-228); those stay, the rest are
added. A code mode asks for one by name (`pm_shot_mask("Action button held 1 s")`).

The card carries `buttons.cfg` beside the runtime (`/usr/local/padmode`, or `/dump` on a rig), written from the
card's OWN game program's switch table (LEFT/RIGHT FLIPPER BUTTON, LOCKDOWN/ACTION BUTTON, START BUTTON), so an
older or derived build gets its own ids:

    button <mask> press <id> <name>
    button <mask> release <id> <name>
    button <mask> hold <id> <ms> <name>
    button <mask> combo <id> <id2> <name>

The runtime counts each button's edges from the framework's switch drain (`site switch_edge`, which every Spike 2
port names), whatever the switch's handler bits or the game's mode mask say, and reads a hold's or a combo's level
from the switch's level byte. Its log says `button shots: 18 from buttons.cfg on 4 switch(es) ...` at the gate and
`button shot: <name> (<mask>, press|release|held|both held)` for the first 64 each boot. A write refuses a mode that
uses a button shot whose button the card's program does not name.

Proven in the emulator (C:/tmp/PAD-1403, a blocks mode logging every button shot, started by Left flipper + Action):
every newest library build, 53 of 53 (Uncanny X-Men LE and Pro 0.98 first), gave each button shot its card carries
exactly as often as pressed, none in attract, and the visor combo started the mode on every title with an Action button
(`mode_project.BUTTON_SHOTS_PROVEN`; an older build of a proven title counts as proven: the same drain, its own ids).

## A menu picked with the flippers (PAD-1404)

A list on the screen the player picks from, as Stern's own choose screens do: Uncanny X-Men 2.0's episode through the
portal, a mutant or a roster at the game's start, any "choose your mode". X-Men has no challenge route and the team start
menu skips it, so this is the mode's own, on every title that takes a mode's screens.

- **Moving and picking.** The left flipper button moves up, the right one down (both wrap round); Action or Start takes
  the one highlighted. When its seconds run out the one highlighted is taken: it opens on the default, so a player who
  does nothing gets the default. A title with no Action button (The Beatles, Jurassic Park The Pin, Star Wars ELG) picks
  with Start.
- **No button shots.** A game that names no flipper button shots (most Spike 3 builds) is read with `pm_input()`
  instead, and `pm_input_hide` holds the buttons back. The menu works the same (PAD-2829).
- **Its buttons are its own.** While it is open the runtime holds the menu's switches back from the game
  (`pm_button_hide`, PAD-1051's hider: the level byte reads released, the handler bits are held back), so Start adds no
  player on ball 1, Action launches no ball, a flipper press changes no lanes; the button shots (PAD-1403) still come.
  The flippers still flip: the node boards fire them. The ask lapses 500 ms after the mode stops renewing it. On the
  framework generation the hider does not know (10 of the 69 ports: older builds of Aerosmith, Avengers, Batman,
  Guardians, Iron Maiden, Mandalorian, Rush, Stranger Things, Sword of Rage and TMNT) the game sees the presses too;
  the menu works the same.
- **The ball.** `lane`: a menu at a ball's start, the ball in the shooter lane; the launch button is the menu's, and a
  plunge (any named playfield shot) takes the one highlighted, the game moving on. `scoop`: the ball held in the scoop
  (`pm_scoop_hold`: the running mode, on a title with a scoop; the kick-out comes at most 10 s after it settled, so the
  menu's time is cut to 9 s). `none`: nothing is held. In every case the mode's clock waits while the menu is open.
- **On the glass.** The build (`mode_menus.py`) adds, per menu, `PadMode_<folder>_Menu<k>` (a dark panel in the middle of
  the glass, its words the title in the menu's colour), five rows `..._Menu<k>_R<j>` (an item's words over a highlight bar
  `..._R<j>.<row>_Hi`) and `..._Menu<k>_Foot` ("FLIPPERS MOVE   ACTION PICKS   7"). Twelve items at most; five show and
  the rest scroll. Drawn over every other screen of the modes'.

A blocks mode names its menus in its settings (Menus: a name, its title, its items one a line, the one it opens on, its
seconds, how the ball waits, its colour; up to two), opens one with **Open the menu** (Close the menu takes it away with
nothing picked), runs **When the player picks from a menu** on the pick, and reads **the item picked** (1 = the first; the
player up's last pick this game, 0 before they pick). The mode's end and the ball's close an open menu with nothing
picked; a When the mode ends script may open another. While it is open the menu's buttons reach none of the mode's
scripts.

In C, `intricate_kit.h`:

```c
static struct kit_menu menu = { .scene = "hud", .node = "PadMode_episode_Menu1" };
static const char *const EPISODES[] = { "DAYS OF FUTURE PAST", "DARK PHOENIX", "SENTINELS" };

kit_menu_open(&menu, "CHOOSE YOUR EPISODE", EPISODES, 3, 0 /* the default */, 10000, KIT_MENU_HOLD_LANE);
/* .shot */  if (kit_menu_shot(&menu, shot)) return;      /* one of its buttons: not the mode's */
/* .tick */  int got = kit_menu_tick(&menu);              /* 0..n-1 on the tick it is picked, else -1 */
```

`kit_menu_close` takes it away with nothing picked, `kit_menu_is_open` and `kit_menu_taken` (the last pick, -1 none)
say where it is. The assets.json of a C mode names its menus for the build: `"menus": [{"title": "CHOOSE YOUR EPISODE",
"color": "#ffb000"}]`.

**Godzilla hears Action and Start a second way (PAD-1656).** With switches 34 and 36 held back, Godzilla LE 1.16 still
launched the ball at the first hidden Action press and added a player at a hidden Start (emulator), as its flipper
buttons reach the language select as cabinet keys (PAD-1078). While a menu hides Start, the runtime now also holds back
the game's own add a player (`site coop_add_player`), and while it hides Action the game's launch; Uncanny X-Men hears
neither another way. See "A game on the screen" below.

**Proven in the emulator**, each card built by the app's own Write: on Uncanny X-Men LE and Pro 0.98 every way of
picking (the flippers wrapping and scrolling, Action, Start - no player added - its time, and the launched ball's first
hit) with the ball waiting in the shooter lane meanwhile; and on all 53 newest Spike 2 builds the menu drawn, a flipper
move and Action (Start on the three with no Action button) and its time each taking the one highlighted
(`docs/plans/pad1404_flipper_menus.md`).

**A menu at the game's start (PAD-1410, PAD-1464).** Many games play a film of their own when Start is pressed, over the whole glass with their HUD taken off, so over every screen of the modes' (Uncanny X-Men 0.98's GameIntro about 15 s, Avengers' splash and GameIntro 14 s, Jurassic Park's island flight 24 s, Jaws', King Kong's, Black Knight's title, Godzilla's intro, Foo Fighters', The Beatles', Star Wars ELG's crawl, Stranger Things LE's title). No flipper press skips it, and `pm_display_covered` and `pm_game_words` read 0 through it. `pm_start_film()` is 1 while it plays: the runtime watches the clips the game asks for as its game starts (the video bank's surface, `clip_play`, the video layer), and a port can name its films (`text start_film_clips <names>`, a trailing `*` a prefix) or say its Start plays none over the HUD (`text start_film_clips -`: James Bond, John Wick, Jurassic Park The Pin). The kit's menu waits for it by itself: a `kit_menu_open` under the film (a whole-game mode's roster on the game's first ball; a blocks mode's Open the menu at its start) is not drawn, its time does not run and its buttons stay the game's until the film is over, then it comes up with its whole time; a lane menu's plunge meanwhile takes the one it opened on. In the first 1.5 s of a game, before the game has asked for its film, it reads 1 too, so a menu opened on the game's start tick waits that long at most where there is none. A menu opened later in a game (a mode's start, a scoop) is not affected. Census and proof: `docs/plans/pad1464_start_film.md`.

## The buttons right now (PAD-1656)

The button shots say that something happened. A game played on the screen (a video mode: steer with the flippers,
hold Action to thrust, mash it to pull away, alternate the flippers to charge a meter) asks what the buttons are doing
NOW. `pm_input()` answers, filled once a step (every tick, before your `.tick` runs) from the same press and release
edges the button shots count:

```c
const struct pm_input *in = pm_input();
const struct pm_button_level *act = &in->b[PM_BTN_ACTION];
if (act->down && act->held_steps > 30) thrust();            /* held half a second */
if (in->b[PM_BTN_LEFT].pressed) steer(-1);                  /* a press this step */
if (act->per_sec >= 6) pull_away();                         /* mashed */
meter += in->alt_step;                                      /* flippers alternated this step */
```

| Field | What it is |
|---|---|
| `b[k].known` | 1 = the game has the button and the runtime reads it (`PM_BTN_LEFT`, `_RIGHT`, `_ACTION`, `_START`) |
| `b[k].down` | held now |
| `b[k].pressed`, `released` | how many presses / releases this step: a tap shorter than a step reads 1, 1 and down 0, never lost |
| `press_ms[k]` | when the newest press of button k was, in `pm_ms()` milliseconds: two players' presses in one step have their order (PAD-2844) |
| `b[k].held_steps`, `held_ms` | how long it has been down: steps (1 on the step it went down; a release and a new press in one step start it at 1), and milliseconds since the switch's own press edge, so a slow frame does not stretch it |
| `b[k].last_hold_ms` | how long the last press was held, set at its release: edge to edge, a tap that went down and up between two steps included |
| `b[k].per_sec` | presses in the last second: a mash at 8 a second reads 8 |
| `b[k].presses` | presses since the game began, `pm_input_reset()` or `pm_screen_game(1)` |
| `alternations`, `alt_step`, `alt_per_sec` | flipper presses that were the other flipper from the one before (L R L R = 3), in all, this step, in the last second |

Only while a game is played: out of one every button reads up and nothing counts. A button the title has not (no Action
button on The Beatles, Iron Maiden, Jurassic Park The Pin, Star Wars ELG) reads `known` 0 and never moves. Spike 2
only for now.

The card's `buttons.cfg` names the four switches first, from the card's own program (`cabinet_buttons.input_lines`),
whatever button shots the title had bits for:

    input left 60
    input right 59
    input action 34
    input start 36

A card written before these lines still works: the runtime finds each button by the names of its button shots and the
port's own `switch` lines. Its log says `input: left flipper 60, right flipper 59, Action 34, Start 36 (0 = none) -
buttons.cfg's input lines` at the gate. The desk harness has the same block, run by the same code (`pm__input_fold` in
`pad_mode.h`), with `press`, `release`, `tap <button> [ms]`, `mash <button> <per_s> <secs>`, `alternate <per_s> <secs>`
and `inputlog 1`.

## A game on the screen (PAD-1656)

While a game plays on the screen the pinball game waits. `pm_screen_game(1)` puts it there for the calling mode (it must
be running, as the base or a layer, in an untilted game) and returns the `PM_SG_` bits that took (0 = refused):

| Bit | While it lasts |
|---|---|
| `PM_SG_BUTTONS` | the flipper buttons, Action and Start are hidden from the game (PAD-1051's hider, as `pm_button_hide`; no lapse to renew): Start adds no player, Action launches no ball, a flipper press changes no lanes. `pm_input` and your button shots still see every press |
| `PM_SG_FLIPPERS` | the flippers are dead (the game's all-flippers off, PAD-1406's route; slings, pops and ball devices play on) |
| `PM_SG_BALL` | a ball in the scoop, or one that lands there, is held past `pm_scoop_hold`'s 10 s, for as long as it lasts; a ball in the shooter lane stays there (a cabinet's manual plunger is the player's own hand), and one the game would launch by itself (a ball save's serve) is kept the player's to launch: left with it still there, Action or the plunger launches it |
| `PM_SG_SEARCH` | the game's ball search is put off every step, as its own holds put it off |
| `PM_SG_CLOCK` | the other modes of yours that run (the base under a layer, the layers beside it) read `pm_paused()` 1: their clocks wait (mode_file.c's modes do so by themselves). Your own clock is yours: `pm_screen_game_on()` says it lasts |

`pm_screen_game(0)` leaves it and gives everything back: each button is the game's from its next press or release, the
flippers come back on (unless the game or another mode has them off for its own reason), the ball is let go (the game
kicks it out), the ball search starts its whole time again. It is left by itself, all of it given back, when the mode
ends (its own `pm_end` or ended from outside), the ball ends, the game ends, the ball tilts, or `PM_SG_MAX_MS` (5 minutes)
pass. Each enter calls `pm_input_reset()`.

`pm_ball_in_shooter_lane()` is 1 while a ball waits in the shooter lane (the game's launch flag, or its shooter lane
switch as the switch drain has it), 0 when none does, -1 where the port knows neither. A video mode that starts as the
ball is served enters on the first step it reads 1: some games launch a served ball by themselves about half a second
later (Rush, Godzilla), and from the enter on that launch is held.

`pm_drain_all()` drains every ball and brings none back: the flippers go dead, the ball save ends, and the last
ball's drain ends the ball. Use it when a mode is over with the ball. Its `.ball_end` can then hold the game's end of
ball (`pm_ball_end_hold`) while it draws its ending. With the last ball already kept in the trough (`pm_trough_hold`) it
ends the game's ball there when `pm_trough_end_known()` is 1: the runtime runs the game's own drain handling once, in a
game process of its own (it waits through the whole end of ball), so no ball is served for it (PAD-2844). Where it is 0, give the drain back first (`pm_trough_hold(0)`), or the game waits for a
drain that has already been (Godzilla LE 1.17 waited 38 s before its match).

`pm_trough_hold(1)` keeps drained balls in the trough, for the mode that has the whole game (`pm_own_game`). The
game's drain is answered as handled, so a drain serves no ball and ends no ball, and a drain to one arms no ball save.
A ball save already running still serves. The next serve the mode asks for (`pm_ball_save`, `pm_multiball_start`)
brings a ball back out, and `pm_trough_hold(0)` gives the drain back to the game. `pm_trough_kept()` is 1 while the
hold is on and no ball is in play. It is refused (0) with no game, a tilt, or no drain hook, and given back by itself
when the mode ends or gives the game back. The split flipper battle keeps the ball there through its combos, so no ball
waits in the shooter lane while the players press their buttons (PAD-2078). Spike 2 only.

A save that was already serving as you ask for the hold still puts its ball in the shooter lane. `pm_ball_save_end()`
ends the save, and `pm_lane_launch()`, called at every tick, sends such a ball out: with the flippers off it drains and
stays home. Take the screen game (`pm_screen_game(1)`) only once `pm_trough_kept()` has been 1 and the lane empty for
about 1.5 s. `pm_ball_save_left()` says how long the save running now still lasts, in milliseconds (PAD-2792).

A part a port lacks is missing from the bits: a title with no scoop line holds the ball in the shooter lane only; the
ball search is put off where the port names `ball_search_delay` (12 of the ports today). Uncanny X-Men's game does not
search with the ball in the lane. Spike 2 only for now.

**Godzilla hears Action and Start a second way.** With switches 34 and 36 hidden, Godzilla LE 1.16 still launched the
ball at an Action press and added a player at a Start, so while a screen game lasts (and while a menu hides Start or
Action, PAD-1404) the runtime also holds back the game's own add a player (`site coop_add_player`, wrapped by co-op when
it is on) and the auto plunger's launch. The log says `screen game: the game's add a player held back` when it does.

**The game's own launches.** A ball save's serve, or a ball left in the lane past the game's own time (Guardians LE 1.15
launched one 13 s on), goes by the ball device's own state machine, past every launch routine. Every eject fires its
device's coil by the device kind's handler (`site device_fire_<n>`, four on all 53 newest ports) and the port names the
auto plunger's device (`data plunger_device`), so while a screen game keeps the ball those do nothing for the plunger
(any other device, a scoop or the trough, goes on); the log says `screen game: the game's own fire of the auto plunger
(device N) held back`. A screen game begun with the ball in play holds a ball the game serves to the lane meanwhile the
same way. `PAD_TEST_SG_FIRE_ONLY=1` (an emulator proof only) leaves the launch routines and the launch flag to the game,
so the fire handlers alone keep the ball: Godzilla LE, Guardians LE and Rush Pro kept it through every screen game check.

**Proven in the emulator** on Godzilla LE 1.16 and Uncanny X-Men LE 0.98 (`newbuild/sgjob.sh`, `sgdrive.py`,
`sgcheck.py`; `screen_game_test_mode.c`): a scripted swpoke sequence (taps of all four, an Action hold of 1.5 s, a left
flipper hold of 0.7 s, Action mashed at 8 a second, 24 alternating flipper presses) read exactly (presses 14 / 13 / 26
/ 1, holds 150 / 1501 / 700 ms, 90 steps, mash 8 a second, 26 alternations at 8 a second); the flipper rules cleared in
it and back after; twenty enters and leaves, a layer beside it pausing each time; an end from outside giving it all back;
the scoop holding a ball 13 s and letting go as it ended; and the next ball the same player's. Details:
`docs/plans/pad1656_input_screen_game.md`.

## Co-op play (PAD-1017)

2 to 4 players play one game as a team, on a game without co-op of its own. TMNT, Venom, The Mandalorian, D&D,
Jaws, Jurassic Park, King Kong and Bond 60th have co-op in their own rules, and that code copies each feature's
per-player state across players. No other title can reuse it. Here the game plays ONE player instead. Its progress,
score, lights and flags are the team's, because there is only one of each. The runtime takes the teammates in turn,
one ball each. There is nothing for a mode to call: a card gets it from `coop.cfg` beside the runtime (the Write
tab's **Co-op play**):

    coop on
    button 59        the switch held at Start to add a teammate (the right flipper button; the build reads its id)
    setting 0x...    (round 2) the live value of the game's own CO-OP PLAY row (0 Off, 1 Co-op, 2 Team 2v2, 3 Team
                     2v1): co-op only while it is 1, a team game while it is 2 or 3 (PAD-1042); 4, 5 and 6 are 1, 2
                     and 3 Classic, no character's ability (PAD-1065)
    teams on         (PAD-1042) every game of two or more players is a Team 2v2 game, no menu row needed
    teams 2v1        (PAD-1042) ... a Team 2v1 game
    teams 3v1        (PAD-1224) ... a Team 3v1 game

Round 2 (DoomWalrus666): the Modes tab's "Switch it on and off in the service menu" puts a CO-OP PLAY row in the game's
own menu (menu_settings.COOP_PLAY, on a spare setting, Off to start with) and its live value in coop.cfg. Teammates join
only while it says On. A co-op or team game stays off Insider Connected; every other game is sent, whatever the row says.

On the machine, a Start pressed with the button held, in the first ball of a one-player game (then any Start in that
co-op game), adds a teammate. The game's own add-a-player runs as always (credits, its hooks, the most players it
allows) and counts the player, so the teammate has a score panel. Every panel shows the team's score: the tick and
each ball's end copy player 1's score into every teammate's (`data scores`, or `scores32`). The game still PLAYS one
player, because inside its player change its count of players is 1, so it never changes to player 2's flags and lamps. A plain Start adds a competing player as stock, and a game of competing players takes no
teammates. At each ball's end with teammate t of n up: for t < n, the ball's byte goes one down before the game's
player change, which puts it back up, so the next teammate plays the same ball. An extra ball taken leaves the byte
down; it is put back up and the same teammate shoots again. For t = n the game's change runs as it is (the next ball,
or the game's end). So the game ends after the last teammate's last ball.

- **Each teammate's ball 1 is not a first ball (PAD-1046):** the framework's ball start tells a player's first ball
  by its ball getter reading 1, and on one resets the player's lamps and flags and calls every rule's first-ball
  hook: the rules' per-player setup (Godzilla: a battle back to not started, LIGHT BATTLE's ramps to make again).
  Every teammate plays ball 1, so teammates 2..n set the team's ball-1 progress back to a new game's (DoomWalrus666:
  Gigan's 7 shots on ball 1 gone, both ramps again to light battle; a battle started on ball 2 carried over). That
  one call (`site coop_first_ball`, wrapped where it is made) reads 2 while teammate 2..n is up on ball 1, so the
  setup runs once a game, at teammate 1's, as in a one-player game; the ball byte and its other reads stay the game's.

- **Whose turn:** the game's own top line `BALL %d` (found in the message table by its English words) reads
  `PLAYER 2  BALL %d` while teammate 2 is up. It goes back to the game's own words when the co-op game is over. The
  bonus count keeps the game's head (PLAYER 1, the team): borrowing its `PLAYER %d` for the teammate blanked the
  bonus screen's head and TOTAL SCORE line on Godzilla LE 1.16.
- **Its own boards:** one champion per team size (`2-PLAYER CO-OP` ... `4-PLAYER CO-OP`), kept the way a mode's
  challenge game keeps its own (PAD-640/663: the record in `/dump/pad_challenge_scores`, HIGHEST SCORES' first entry
  pointed at it for the game's end, the game's own records shut for that game). The attract champion pages show
  each board that has a champion.
- **ENHANCED STANDARD's board (PAD-2092, DoomWalrus666: "high scores for co-op, teams, and other alternative
  modes"):** a one-player game whose characters' abilities hold (ENHANCED STANDARD, STANDARD taken ENHANCED on the
  chooser, a team of one) goes on an `ENHANCED STANDARD` board the same way, at the game's end (`coop_scores_end`,
  first in `chg_scores_wrap`). NORMAL and CHARACTERS (no ability) stay on the game's own boards, as they stay on
  Insider Connected; a challenge keeps the boards it had. Its players compete, so only the best is asked for initials.
- **Every teammate's initials (PAD-1441, DoomWalrus666: "the high score is attributed only to player 1"):** the
  end-of-game function walks a category's entry list and, for each entry, files the best player not filed in it yet
  who beats it, asking that player for initials first (its own screen, `PLAYER n - ENTER INITIALS`, once a game;
  Godzilla LE 1.16 0x300d20). With the one entry only player 1 was asked. For a co-op or team board the runtime
  counts every player back in for the call (the game's end counts one: one match draw), each with the team's score
  (a team game: their own team's), and gives the list one entry per player holding the top score, each a copy of
  the board's record: a team that beats it beats them all, and each player is asked in turn. Their initials are
  joined in the board's one record after (`DWL+DAV`, at most 15 letters, what the champion page's width takes:
  longer names get an even share each).
  Emulator-proven on Godzilla LE 1.16: 2 and 4 teammates, and TEAM PLAY 2 VS 2.
- **The lit score box (PAD-1043, DoomWalrus666):** the game lights and enlarges the player up's score box, so with
  the game playing player 1 it lit player 1's box all game. The score panel's own calls of the framework's player-up
  getter (`movw/movt ; ldrb r0, [<player>] ; bx lr`) are wrapped where they are made (`hook_call`) and answer the
  teammate up during a co-op game; every other caller still hears player 1. The panel that lights one box of four
  this way (Godzilla, Avengers, Jurassic Park The Pin, X-Men) is found by its frame update - the getter, then a
  loop to 5 testing `box == up` (`rsb ; clz ; lsr #5`) and setting a Text colour (vtable +0x40) - and its "player
  changed" checks (the getter, then `ldrb rA, [this, #count + 1] ; cmp rA, r0`; X-Men has two). No other title's
  program has a panel of this shape, and those get no lines. A Team 2v2 game (below) is left the game's own: it
  plays a game player per team, so its own player up already lights the team's box.
- **"Player N, you're up" (PAD-1202, DoomWalrus666):** at a ball's start, with more than one player, the game starts a
  process that waits a moment, asks the player-up getter who is up and plays that player's call (Godzilla 1.16:
  `callout_nth(0x470 or 0x471, player - 1)`). With the game playing player 1 (a team game its player 1 or 2) it named
  player one for every teammate. The process's getter call is wrapped where it is made (`hook_call`) and answers the
  player really up: the teammate in a co-op game, the player (1-4) in a team game; mode.log says `co-op: "player N,
  you're up" names player n (the game's player m)`. The process is found by its start: `bl <players getter> ; cmp
  r0, #1 ; (cmphi r4, #1 ;) bls`, then its address into r1 - on Godzilla, Avengers, D&D, Foo Fighters, Iron Maiden,
  Bond, Jaws, Jurassic Park, King Kong, Led Zeppelin, Mandalorian, Star Wars and Venom. Elvira's process of that
  shape is handed the player COUNT ("n-player game") and reads no getter; the other titles have none.

Port lines (portcoop.py; one framework shape on every Spike 2 build, the older ones' count at +0x50 of a struct):

    site  coop_player_change  the player change at a ball's end (wrapped)
    site  coop_add_player     add a player (wrapped)
    data  coop_player         the player up's byte; the ball in play is the next one
    data  coop_players        the count of players' byte
    site  coop_first_ball     the ball start's call of the ball getter that tells a first ball (PAD-1046)
    site  coop_panel_lit      (PAD-1043) the score panel's frame update's call of the player-up getter (hook_call)
    site  coop_panel_up[_n]   (PAD-1043) its "player changed" checks' calls (hook_call; _2 .. _4 for more than one)
    site  coop_up_call        (PAD-1202) the ball start's "player N, you're up" process's getter call (hook_call)
    site  coop_start_game     (PAD-1316) the game start, handed the Insider lobby's size as its fifth word (hook_wrap)
    site  coop_lobby_add      (PAD-1316) its loop's call adding lobby players 2..n after ball 1's start (hook_call):
                              the runtime adds them while the intro and pick hold ball 1, so the panel shows them

plus PAD-640/663's `challenge_scores*` lines for the boards. Emulator-proven on Godzilla LE 1.16 (2 and 4 teammates:
every teammate played balls 1-3 in turn, the game ended after the last, and the team's score went on its own board).

**CO-OP PLAY on the start menu** (PAD-1052, DoomWalrus666: "Can we please make Co-op mode work the same way?"): with CO-OP PLAY at 1 (or Classic 4, or a card of co-op with no such row) the start menu gets a CO-OP PLAY entry at the TEAM PLAY entry's sites (`team_menu_kind` 1). Picked, ball 1's start makes a co-op game of one (coop.n 1, as PAD-1054's held-button start does) and the top line says `CO-OP PLAY`, `START ADDS PLAYERS`, `UP TO 4 PLAYERS`; each Start in that ball then adds a teammate with no button held, and the first join ends the lines. A co-op game has 2-4 players, so one Start cannot add them all as TEAM PLAY's does (stock TMNT's own start counts its logged-in Insider players, not its co-op pick). The right flipper button + Start still adds a teammate. Emulator-proven: Godzilla LE 1.16, Iron Maiden LE 1.18 (teammates 2 and 3 by plain Starts).

### Team 2v2 (PAD-1042)

DoomWalrus666: "a team 2v2 mode. Player 1 and player 2 are on one team against Player 3 and Player 4 ... Scores are
shared within a team, as well as game progression. Character Select should still be available ... the Service Menu
setting for Co-Op mode should now also have a choice for Team 2v2". The CO-OP PLAY row has three values (stored 0 Off,
1 Co-op, 2 Team 2v2, shown as those numbers - the game's own GAME ID kind - with the names in its help line; the row
was Off/On with 0 and 1, so an operator's pick is kept). The game plays TWO players, a team each: its own player 1 is
team 1, its player 2 team 2, so each team has a score panel, a score and a set of progress of its own and the game's
own player change goes between them. The runtime takes each team's players in turn.

PAD-1052 (DoomWalrus666: "you must press the start button 4 times. It would be more clear if you pressed the start
button one time and it said 4 players added: Team 1: Player 1 and Player 3, Team 2: Player 2 and Player 4"): the
players are numbered in the order they play, team 1 the odd ones (`coop_team_of`). Then "you still want to be able
to play 1 player", and daveyvandy: "Make it work like stock Stern co-op 2v2 games work". Stock (TMNT 1.54's symbol
build): TEAM PLAY 2 VS 2 is an entry of the start menu, and `start_button_start_game(credits, ..., players)` adds
players 2..4 itself on the one Start; `team_play_get_player_score` makes players 1 and 3 one team, 2 and 4 the other.

- **The pick:** with CO-OP PLAY at 2 (3, or coop.cfg `teams ...`) the start menu (both flipper buttons in attract)
  gets TEAM PLAY 2 VS 2 (2 VS 1), at Prolonged Competition's sites and with its port lines (PAD-1041): on the entry
  lists (`site challenge_menu` / `challenge_menu_pick`) a copy of Standard's entry with kind `TEAM_KIND` and our
  name, played as Standard (kind 0) once picked; on the index menus (`site comp_menu_frame`) Standard's index again
  (`value comp_menu_end_index`), lettered through Standard's name message (`comp_menu_end_msg`) while the cursor is on
  it (`team_menu_*`). A plain Start is the game's own one-player game, and Start in its first ball adds a competing
  player as stock does. A port that names neither menu: the second Start of a one-player game adds the teams.
- **Joining:** a one-player game whose ball 1 starts within `TEAM_PICK_MS` (20 s) of the menu showing the entry is the team
  game, and as its ball 1 starts (the event bus's dispatch of `ball_start`, `site hook_dispatch`: the game's thread,
  before its handlers) the runtime calls the game's own add for each next player until the teams are full
  (`on_team_dispatch`, `coop_team_fill`). Called from the tick instead, the game's add hung Iron Maiden LE 1.18. Player 2 is team 2 (the game's own player 2), player 3 joins team 1 (the
  game's add runs - credits, its hooks - and its count is put back to 2), player 4 joins team 2 (back to 2). Short of
  credits the game's add refuses and the fill stops there; each later Start in the first ball adds the next player. The top line then reads, `COOP_JOIN_MS` (2 s) each, `4 PLAYERS ADDED`, `TEAM 1: P1 AND P3`, `TEAM 2: P2 AND
  P4` (`coop_join_words`), said three times over (`COOP_JOIN_ROUNDS`: Godzilla's game-start film hid about 10 s of them),
  waiting while a display effect of the game's has the screen; player 1's character pick opens after them.
- **Turns:** the teams alternate, a round of turns a ball: P1, P2, P3, P4, then ball 2. The last team's turn of a round
  that is not the ball's last puts the ball's byte one down before the game's change, as co-op does, so the game goes
  back to its player 1 on the same ball. An extra ball keeps the player who earned it. With three players team 2's
  lone player plays both of its turns, so each team plays as many balls (`coop_team_player`, `coop_team_round`).
- **Whose turn:** the top line reads `TEAM 1 P3  BALL %d` (Godzilla LE 1.16: `TEAM 2 PLAYER 3  BALL` ran into the
  game's credits after 19 characters).
- **Characters, awards, handicaps** go by the player up (1-4), as in co-op: each player picks a character at their
  first ball, no two the same; a character's record holds (`coop_cache_*`) are the team's game player's.
- **The game's end** is the game's own for its two players (one match draw each); the scores go on a `TEAM PLAY`
  board of the runtime's own (PAD-640/663's one-entry filing: the higher team score is the one that can take it),
  never on the game's own boards.
- **Team 2v1** (daveyvandy: "There should be a designated option for 2V1"): CO-OP PLAY 3 (or `teams 2v1`) is the
  same team game for three players at most - players 1 and 3 against player 2, who plays both of team 2's turns each
  ball (P1, P2, P3, P2); TEAM PLAY 2 VS 1 and one Start adds three (`3 PLAYERS ADDED`, `TEAM 1: P1 AND P3`, `TEAM 2:
  P2`), a later Start adding no one (`coop_teams_size`: 4 for 2, 3 for 3; the game keeps its own
  `team_max`). Its scores go on a `TEAM 2V1` board of their own, so a 2v1 champion never sits on the 2v2 board.
- **Team 3v1** (PAD-1224, DoomWalrus666: "Also please add a 3v1 mode"): TEAM PLAY 3 VS 1 (start-menu kind 5, or
  `teams 3v1`) is the team game of four whose team 1 is players 1, 3 and 4 against player 2, who plays all three of
  team 2's turns each ball (P1, P2, P3, P2, P4, P2); one Start adds four (`4 PLAYERS ADDED`, `TEAM 1: P1, P3, P4`,
  `TEAM 2: P2`). `coop.team_kind` (4, 3, 5) says which team game it is; `coop_team_player_in` / `coop_team_of_in`
  give 3v1's layout (player 2 must be the game's player 2: the joins fill the teams in Start order). Its scores go on a
  `TEAM 3V1` board.
- **Enhanced Standard** (PAD-1224, DoomWalrus666: "standard play but with the ability for players to choose a
  character with special abilities ... their own scores and gameplay progress as normal, nothing shared"): CO-OP PLAY
  at Enhanced adds ENHANCED STANDARD (start-menu kind 2) after CO-OP PLAY. It is the game's own game of competing
  players (`coop.standard`): Starts in ball 1 are the game's own adds (`coop.n` follows its count), the player change
  is the game's own (`coop_std_change`) and `coop.turn` is the game's player up, so each player's pick (at their
  first ball) holds while they are up. The abilities' records are the game's player's already. Scores, the score
  panel, the top line, the "you're up" call, Insider logins, first-ball setup, handicap records and the high score
  boards stay the game's own; no co-op awards follow it. Classic has no such entry.
- **Classic** (PAD-1065, DoomWalrus666: "play these modes without any special abilities. The players may select a
  character but none of them will have any special abilities"): CO-OP PLAY 4, 5 and 6 are Co-op, Team 2v2 and Team
  2v1 Classic, the same games as 1, 2 and 3 (now called Enhanced; `coop_menu_game`, `coop_teams_size`). The pick is
  made as before, but `coop_char_up` answers no character, so no adjustment, record hold, count, gift, lit shot or
  Action-button ability holds, and the pick's top line never says what one does. Each character with an ability gets
  a `PadCoopClassic_<n>` patch in the HUD scene beside its pick screen (only when CO-OP PLAY is in the service menu):
  its card as a character with no ability draws it (NO SPECIAL ABILITY, "Plays as the game always does."), cut to
  where the two differ and placed over its card; the runtime shows it with the card while the row says 4-6.
  Emulator-proven on Godzilla LE 1.16 (rig kit `C:/tmp/PAD-1065`: tryset.py builds a Write override set whose row
  defaults to a value - the `default` option is one-based with `from_zero`, so 6 for 5; rig/job.sh sets the slot's
  NVRAM aside so the default shows, and needs 6 coins a player on fresh settings): Team 2v2 Classic (5) - 11 of 11
  patches found, both players picked, GODZILLA 1954's card said NO SPECIAL ABILITY and the game read no adjustment of
  its; the control at 2 read ball save 15 (its own 12) and saved the ball in play at the pick; no faults.
- **Off / Classic / Enhanced** (PAD-1073, DoomWalrus666: "I would like for the service menu options to simply be
  Co-op/Team: Off, Classic, Enhanced"): CO-OP PLAY is now 0 Off, 1 Classic, 2 Enhanced (`coop_play.MENU_VALUES` 3),
  and the game is the start menu's pick alone: at 1 or 2 the menu has CO-OP PLAY, TEAM PLAY 2 VS 2 and TEAM PLAY 2 VS
  1, all three (`team_menu_kinds`). On the entry lists each is a copy of Standard's entry with kind `TEAM_KIND` plus
  what it makes (0x301, 0x304, 0x303), so a pick that hands over only the kind still says which; on the index menus
  Standard's index goes on once for each, and the cursor's place among them picks the name lettered and the game
  (`tm.kind`). The team fill takes its size from that pick (`tm.size`, read by `coop_teams_switched_on`); coop.cfg's
  `teams` still makes its one team game. A store an older card's 0-6 row left reads as near as it can
  (`coop_row_mode`: 3 Enhanced, 4-6 Classic). The right flipper held at Start still makes a co-op game (a team of one
  alone) at 1 or 2, and a later Start in it adds a co-op teammate - only on a build whose start menu the port does not
  know (PAD-1449 round 10, below).
  Emulator-proven with Write-built override sets and their pinned runtime (rig kit `C:/tmp/PAD-1073`: tryset.py
  `<code> <card> <out> <default> <project> [chars]`, rig/job.sh steps the start menu entry by entry to `TARGET`; a
  fresh store so the row reads its default): Godzilla LE 1.16 (an index menu) at 1 Classic - entries 4-6 CO-OP PLAY,
  TEAM PLAY 2 VS 2, TEAM PLAY 2 VS 1 lettered in turn under the cursor, TEAM PLAY 2 VS 1 picked and one Start added
  three players (team 1: 2, team 2: 1), GODZILLA 1954's card said NO SPECIAL ABILITY and its pick read no adjustment;
  Iron Maiden LE 1.18 (an entry list) at 2 Enhanced - entries 3-5 the same three, CO-OP PLAY picked and two more
  Starts added teammates 2 and 3; main's runtime on the same Godzilla card offered CO-OP PLAY alone; no faults.

Emulator-proven on Godzilla LE 1.16 (rig kit `C:/tmp/PAD-1042/rig`: job.sh, team.cfg; tryset.py builds a Write
override set with the row defaulting to 2): 4 players through the game's own CO-OP PLAY row at 2 (read live at Start;
the arm-time log reads the store before the game has loaded it) - turns P1 P3 P2 P4 for balls 1-3, two team panels
with their own scores (11,717,290 / 12,465,960), each player's own character pick, team 2's score on TEAM PLAY with
its initials and the attract mode's TEAM PLAY CHAMPION page, the game's own champions untouched; 3 players (`teams
on`): player 3 played both of team 2's turns each ball; no faults.

### Co-op and Insider Connected (PAD-1108)

DoomWalrus666 (3-player co-op): "achievements earned by player 2 and 3 were shown as earned by Player 1. Player 1
username displayed on End of Ball Bonus for all 3 players". The game plays one player for the team, and it asks its
user manager for that player's login. The manager keeps two tables of the players' logins - player p's entry (a 16-byte
user uuid and a flags word) at table + 20p + 4, the tables at the manager's +A and +B - and the per-player name, the
achievement drivers and the logged-in test all read them. coop.cfg:

    users <manager> <A> <B>     the user manager (a global) and its tables' fields (coop_play.insider_users: the
                                lookup `ldr ip,[r0,#A]; cmp r3,#1; ldr r0,[r0,#B]; movne r0,ip; b <table lookup>`)
    achievements <award>        the game's achievement award (coop_play.achievement_award: the one function counting
                                AUD_CONNECTIVITY_ACHIEVEMENTS_GIVEN)

While teammate t is up in a co-op game the game's player 1 holds teammate t's entry and t's place holds player 1's;
before each of the game's own player changes they go back, so the game's end, its high scores and its session see the
logins as the players made them (and the tick puts them back after a game ended any other way). A team game swaps
too (PAD-1267): the player up holds their team's game player's place (player 3 the game's player 1, player 4 its
player 2) - see below for the entries the game clears there. The award is refused while the gate holds back (the PAD-698 hold on the achievement list only works from boot: a card
of co-op and nothing else holds only while CO-OP PLAY is not Off, and a machine switched to co-op after booting at Off
already has the list). Every Spike 2 build measured has one manager (the tables at +0x160/+0x164, Beatles and Star
Wars ELG +0x150/+0x154) and, but for Star Wars ELG, one award.

Emulator, Godzilla LE 1.16 (marker logins planted in both tables from the host, read back at each turn): in a
3-teammate co-op game the game's player 1 held teammate 2's entry through teammate 2's balls and teammate 3's through
theirs, every entry back as planted after the game; in a team game players 1 and 2 kept theirs and the game itself
cleared players 3 and 4's at player 3's first turn. A test mode calling the award on a scratch table was refused
(the entry's earned byte stayed 0); without the `achievements` line the same call ran.

**The score panel's names and a team game's players 3 and 4 (PAD-1267).** DoomWalrus666: "Co-op mode: Active player
name always appeared on Player 1 scoreboard, while the active highlighted score was the correct score position. Teams
mode, player 3 and 4 names don't appear on scoreboard after ball 1". The swap put the teammate up's login in place 1,
and the score panel's box 1 read place 1. The panel's calls that name a BOX's player are port lines:

    site  coop_panel_name[_n]   the panel's calls of the game's "Insider name of player N" - name(out, player,
                                flags, r3, [sp], [sp + 4]), reaching the user manager's lookup - for a box's
                                player (portcoop.panel_name_sites: near coop_panel_lit, the out string and the two
                                stack arguments set up, r1 not the player-up getter's answer)

wrapped where they are made (hook_call; the six-argument wrapper is entered with the caller's stack and passes the
two stack arguments on) and asked for the place holding that box's player's login now (coop_name_player). The panel's
call naming the player up, and the bonus's, still read the swapped place: the teammate up's. Godzilla LE / Pro 1.15
and 1.16 have two (the box frame update, the "who leads" caption), X-Men LE / Pro 0.98 one; Avengers and Jurassic
Park The Pin name no player in the panel.

A team game counts two game players, and the game clears the first table's entries past its count a tick after each
of its player changes. The runtime keeps a copy of every player's login (before each of the game's own player changes,
the logins as made) and puts back a cleared entry past the count with the login that belongs in that place now (the
swap's, `coop_team_users_back`: in the change, and on the tick); at the team game's end those entries get the game's
own bytes back, so no login is left over for the next game.

Emulator, Godzilla LE 1.16, marker logins: in a 3-teammate co-op game, with teammate 2 up, box 1 read place 2
(player 1's marker) and box 2 place 1 (player 2's), and so for teammate 3. Before: in a Team 2v2 game players 3 and
4's entries in the first table went to 0 as player 3's first turn began and stayed 0 all game; after: the game cleared
them a tick after each of its six player changes and each time they were put back, then left as the game had them at
the game's end. With the team swap, player 3's turns had player 3's login in place 1 and, once the game had cleared
place 3, player 1's put back there (box 1 named player 1's, box 3 player 3's); player 4's turns the same on the game's
player 2; every login back as made after the game.

PAD-2844 (DoomWalrus666, Split Flipper Battle: at the Match "the icon appears in the middle of the username space").
The score panel re-reads its four icon places when a byte of it (+24) says they are stale. In Godzilla, King Kong and
Jaws the switch to the Match's layout marks them stale and then jumps behind the test, so the icons stayed where they
sat in play. The runtime finds that one jump by its shape (`match_icon_jump`, once in each of those programs, in none
of the other 48 latest) and makes it go to the test. Armed by a mode of its own with seats (`pm_challenge_seats`) and by
co-op; the log says "the Match: the players' icons take their places on its name plates".

PAD-1315 (DoomWalrus666: "In co-op mode, Player 1's user icon moves to the scoreboard position of the active player
next to their username"). The boxes' Insider icons are not drawn with the names but by the score frame's Insider
overlay (NetScoreFrameOverlay, every Spike 2 build), whose loop over the four boxes calls its drawer once a box as
draw(this, logins, player 1..4, r3, [sp]; the box's rectangle in s0-s3); the drawer reads that player's login state
and login (the swapped entries) and draws that user's avatar in that user's colour. And re-pointing the name's player
made a guest's box (no login: "PLAYER %d" of the number given) read the number of the place its entry was in.

    site  coop_icon_draw        the overlay's one call of its per-box drawer (portcoop.score_icon_sites: the drawer
                                gives its r2 as r1 to a call reaching the framework's login read and then to the
                                login read, table + 20 * p + 4, itself) - answered with the place holding the box's
                                own player's login; the four floats and the stack word are passed on as they came
    site  coop_panel_name_user  the user-for-player call inside the name function coop_panel_name calls
                                (portcoop.name_user_site) - with it the name is asked for the box's own number and
                                only this lookup is re-pointed while the box's name is made

Godzilla Pro 1.16: drawer 0x483c14 called from 0x484440, the name's user lookup 0x3bc944. All 53 latest builds have
the drawer call; the four with box names (Godzilla LE / Pro, X-Men LE / Pro) the name's lookup. Emulator, Godzilla LE
1.16, marker logins (no Insider user behind them, so the names fall back to "PLAYER n"): teammate 2 up, before box 1
read PLAYER 2 and box 2 PLAYER 1, after PLAYER 1 and PLAYER 2. The emulator has no Insider session, so the overlay
never draws there (its draw gates on the session's state and a feature check); the drawer call's hook arms and full
co-op games run with it.

### Always on the start menu, Insider Connected per game (PAD-1443)

daveyvandy: "I don't think we need to make it a setting in the service menu. I think we can just always have it available
and if you select it then you don't send anything to insider connect." The app no longer puts a CO-OP PLAY row on the
card (`coop_play.menu_asked` is always False), so coop.cfg has no `setting`, and a card of co-op and nothing else says
`only` on its own. With no row the runtime's start menu always has CO-OP PLAY, and with characters ENHANCED CO-OP (kind 6,
each teammate picks a character, its ability holds) and ENHANCED STANDARD, then TEAM PLAY 2 VS 2, 2 VS 1 and 3 VS 1
(`team_menu_kinds`). CO-OP PLAY there is the plain style: `coop.plain`, no pick and no ability. The team games pick with
the abilities. A card with the old row keeps the old behaviour (Off / Classic / Enhanced).

Insider Connected is held back per GAME: at the header of `/api/v3/game/session_start` the runtime reads
`coop_game_now()` (co-op teammates, or the start menu's cursor on one of our entries within TEAM_PICK_MS), and a teammate
joining mid-game holds the rest of the game. Held, the session, high scores, events and (PAD-1108) the award stay on the
machine; a Standard game is the game's own.


### The start menu's play styles (PAD-1449)

DoomWalrus666: "whenever a mode is selected from the start menu ... a dialog box ... would pop up and ask if player wants
to continue in Normal, Normal with Character Selection, or Enhanced ... This would reduce the amount of options needed to
scroll on the start menu." On a card with characters to pick and no CO-OP PLAY row (`sty_wanted`) the start menu has one
entry per game of ours: CO-OP PLAY and TEAM PLAY 2 VS 2, 2 VS 1, 3 VS 1 (ENHANCED CO-OP and ENHANCED STANDARD are off
it). A game begun from the menu holds ball 1's serve (`sty_hold`, first in `ci_serve_wrap`) for a chooser:
**NORMAL** (co-op/team: `coop.plain`, no pick; Standard/challenge: the game's own game), **CHARACTERS** (a pick with no
abilities: `coop.style` 2, which `coop_classic()` reads on a no-row card) or **ENHANCED** (`coop.style` 3). It follows our
entries, the game's STANDARD and its challenges (`tm.own`: `sty_own_of_kind` on the entry lists, kind 0 and the port's
`challenge_menu_kind`; `sty_own_of_index` on the index menus, Standard's index and `value comp_menu_challenge_<k>`, the
game-mode table's entries with FG_PLAYER_CHALLENGE_MODE_ACTIVE, from `prolonged_comp.challenge_indices`) - never
Competition or the DJ MIXER, and never a plain Start.

- A Standard or challenge pick forms an Enhanced Standard game at ball 1 (so a Start in the chooser adds a player through
  the game's own add) and dissolves it at NORMAL.
- The chooser comes up once the game's start film (Godzilla's, with its language bar: `ci_film_up`) is down 0.5 s and no
  co-op intro runs before its ball (`sty_may_show`); until then the flippers are the game's. Its flippers walk it, Action
  takes one (no Action button: the one shown after 20 s).
- It shows `PadCoopStyle_1..3` (`coop_play.style_card`, added with the pick's screens, the Classic patches always with
  them now) and says `<GAME> <STYLE>`, what it is and how to pick on the top line.
- After it the pick opens at once (the team games say their teams' lines once first); the co-op intro, where there is
  one, plays after the chooser for a Standard or challenge game (`ci_film_due` leaves the game's film alone until then).
- Insider Connected: Standard or a challenge stays the game's own while choosing and at CHARACTERS
  (`coop_insider_free`); ENHANCED latches the rest of the game held, as a joining teammate does.

Round 2 (DoomWalrus666: "Can we make this selection appear BEFORE the game starts, while still in the menu? ... the
intro plays, THEN the character selection, which feels weird"). On the index menus (`team_menu_frame`: Godzilla, Jaws,
John Wick, King Kong, Metallica, X-Men) the style is asked on the menu itself. The menus read no Start of their own: the
game's Start button begins the game and the menu goes with it, and Start's switch descriptor has no handler bits to hold
back at the drain (emulator, Godzilla LE 1.16). So the game start waits: `coop_start_game_wrap` (`site
coop_start_game`, the call PAD-1316 wraps for the Insider lobby) first runs `sty_menu_ask`, which, when the menu's frame
was seen in the last 0.5 s (`sty_menu_live`) on an entry the chooser is for (`sty_menu_kind`: ours, Standard, a
challenge), sleeps in the game's `proc_sleep` while the menu keeps drawing:

- the entry's name line (`comp_menu_end_msg`; a challenge's `value comp_menu_challenge_msg_<k>`, its game-mode table
  entry's name message, `prolonged_comp.frame_lines`) says `<GAME> <STYLE>`, then what it is (`sty_menu_words`: THE
  GAME AS IT IS, NO SPECIAL ABILITIES, POWERS UP `team_words`), turn about every 1.5 s, the game's own USE FLIPPERS TO
  CHANGE / START TO SELECT under it. `coop.cfg` `team_words YOUR GODZILLA TEAM` (`coop_play.team_words`, written with
  characters to pick). The chooser's card is not shown there: the pick's scene is not drawn in attract.
- the flippers walk NORMAL, CHARACTERS, ENHANCED (`sty_menu_walk`, taken out of the frame's buttons, so the cursor stays;
  the Competition and MODE CHALLENGE entries leave them to it, `sty_menu_up`).
- the next Start takes the one shown (a press edge from the drain, `sty_menu_edge`, or the switch's level polled in the
  wait); a minute alone, or the menu's frames gone 3 s, takes the one shown (`sty_menu_wait`). The game start then goes
  on with the words it was called with, so an Insider lobby's popup, which comes before the start, is shown once.
- the game that begins takes the style at once (`sty_begin` -> `sty_menu_preset`): Standard or a challenge at NORMAL is
  the game's own game from its start; any other goes in where the card would have closed (the start film and any intro
  over, `sty_tick`), so the pick follows the intro as it always has - with no card at ball 1. A plain Start (no menu)
  never waits; a menu without the game start wrapped asks at ball 1 as before.

Round 3 (DoomWalrus666: "There should not be a single entry for each type ... There should be: Standard, Challenge,
Co-op, Teams ... when choosing one, the dialog opens to select Regular, characters, or enhanced"). Where the menu asks
(`sty_wanted`, the index menus, the game start wrapped) `team_menu_kinds` puts two entries of ours on it, CO-OP PLAY and
one TEAM PLAY (`TEAM_TEAMS`), not the three team games. Its step asks first which team game: the name line says `TEAMS
2 VS 2`, then who plays (`sty_menu_shape_words`), the flippers walk 2 VS 2, 2 VS 1, 3 VS 1 (`smn.shaping`), Start takes
one (`sty_menu_take`: a drain edge counts only once the press before it is let go) and `tm.kind` becomes it; then the
style is asked as above. While the cursor is on one of ours the entry's caption, Standard's (`value
comp_menu_end_caption_msg`, the game-mode table entry's caption message, `prolonged_comp.standard_caption`), says CO-OP
or TEAMS (`team_kind_caption`), so the menu reads STANDARD, COMPETITION, CHALLENGE, ..., CO-OP, TEAMS.

Round 4 (DoomWalrus666: the version asked only after Start, the card at ball 1 anyway, a menu that timed out left stuck
on CO-OP or began the game, "the action button should be the primary selector not the start button", Action picks the
mode, then the version, then Start begins; a version not chosen is regular). Round 2-3's wait inside the game start
(`sty_menu_ask`) is gone: a menu that timed out under it left the call asleep and the step up for good, and its minute
alone began the game. The step is now the menu's own and the game start never waits:

- Action works the step from the menu's frame (`sty_menu_edge` sets `smn.act`; `sty_menu_frame`, `sty_menu_act`): it
  opens the style step (TEAMS: its team step first), Action takes each. Godzilla LE 1.16's Action on the start menu
  begins the entry's game through the game start itself, never the menu's buttons word (emulator), so on the live menu,
  on an entry the chooser is for, with no Start pressed on it since, `coop_hides` keeps Action from the game at the
  drain (`sty_menu_owns_action`; emulator: "switch 34: the game does not see it") - no game start, no Home Team
  screen. A Start on the menu arms its pick first (`go`), so a Home Team screen it brings keeps its own Action (go on
  without logging in). Where the drain cannot hide it, `coop_start_game_wrap` holds back the start Action began
  (`sty_menu_held`, `sty_menu_hold_back`: Action in the last 0.6 s on the live menu, no Start since) and returns
  without starting; the game's callers loop on whatever it answers.
- Round 6 (DoomWalrus666: "Selecting a mode no longer brings up the other options"; "after I used left flipper and
  start button to reset the game, the options are no longer available"; "it never works in the home team screen"): a
  left flipper held alone out of a game (`sty_home_tick`) gives Action to the game - the Home Team screen's, and the
  game's reset (left flipper + Start) ends the game under that hold and brings the Home Team screen too, with the mode
  list under it (his videos). Round 5 kept it so until a game began, where Godzilla's Action on a mode begins the game:
  NORMAL, never a step. Now the mode list's cursor walking after the hold (`smn.home_walk`, from `sty_menu_frame`; a
  login or GAME MODE SELECT walks no mode) gives Action on a mode back to the step, and before that `sty_menu_edge`
  notes the Action (`smn.hold_ms`) so a game it begins from a mode entry is held back (`sty_menu_held`, only a Start on
  the menu - `go` - lets it through) and the step opens on it.
- Round 7 (DoomWalrus666, on v1.561.1: "other times the action button does nothing on the home team screen, and
  sometimes the version options do not appear"; his Home Team profile picker ignored Action): rounds 5/6 guessed the
  Home Team screen from the left flipper, wrong both ways (Start brings it too; a walk outlived it). The game says it:
  its `NetLoginOverlay` (the same on all 12 titles with `comp_menu_frame`) has a state word (`value
  comp_menu_overlay_state`, singleton + 0x9c: 1 the plain menu, 2 attract, 3 Insider player boxes, 4 = 3 + its
  game-mode select, 5 the Home Team roster, 6 = 5 + its game-mode select; forced to 1 each frame with no network) and a
  sub-state word (`comp_menu_overlay_sub`, + 0x4c: 4 the game-mode select is up, 5 PRESS ACTION TO START GAME). Both
  keep their values after the menu, so `sty_overlay_read` reads them at the menu's frame (`team_menu_frame`) into
  `smn.ov` (`sty_overlay_kind`). On the plain menu Action on a mode is the step's as before; on the overlay's own
  screens (logins, roster, profile picker, dialogs) it is the game's; in its game-mode select the Action that opens
  the step is kept from the game and the one that takes the style reaches it too - Action there takes the mode and goes
  back to the roster (it begins no game); at PRESS ACTION TO START GAME Action keeps the pick as Start does
  (`sty_menu_go`). A port without the two values keeps rounds 5/6's left-flipper guess.
- Round 8 (DoomWalrus666, on v1.561.7: "Once a version selection is made, version selection is no longer available
  until a game is started and ended"; he took a version, then added a player): a Start on the live menu arms `go`
  until a game begins, and rounds 4-7 gave the plain menu's Action to the game while it was armed (the Home Team
  screen a Start brings has its own Action). A Start that adds a player begins no game and the menu draws on under the
  Home Team screens, so `go` stayed armed and the plain mode list never opened the step again until a game was played.
  With the overlay read, an armed Start keeps Action from the step only where the overlay is not known, or the plain
  menu is off its mode list (`sty_go_keeps_action`; sub-state 4 is the mode list, kept as `smn.ov_sub`); a style taken
  while it is armed re-arms it with the new pick. Emulator, Godzilla LE 1.16, the overlay forced to the plain menu
  after a Start in the Home Team mode select: v1.561.7 began the game on that Action (NORMAL, no step), round 8 opened
  the step and the game began as the style taken. Godzilla Pro 1.16 (his title) reads 1/4 on its plain menu.
- Round 9 (DoomWalrus666, on v1.564.1: "When on Standard Regular (started via Start Button default), if Start button
  is pressed during the Match screen, co-op intro plays and Enhanced mode is started"): PAD-1054's "held at Start" was
  the right flipper down at the game's start or let go at most 1.5 s before it, and Godzilla LE 1.16 begins the game on
  a Start in the match draw at once (emulator), so a right flipper tapped to hurry the draw along and let go just
  before the Start made a co-op game of one: the co-op intro, then a character with its ability. Where coop.cfg names
  the Start switch (`intro_start`) the drain keeps each Start out of a game and whether the button was down AT it
  (`coop_go_edge`: `coop_go_ms`, `coop_go_held`); a game that starts within `COOP_GO_GAP_MS` (20 s) of that press is
  the button's only when it was down at the press or is down at the start, for the co-op game of one
  (`coop_solo_check`) and the intro's film (`ci_film_due`) both (`coop_start_held`). No such press (a port without
  `intro_start`), as before.
- With no step up the entry's line says the style taken and START TO PLAY, or its name and ACTION TO CHOOSE
  (`sty_menu_rest_words`); leaving the entry forgets the choice.
- Start on the live menu (`sty_menu_go`) keeps what the line says - the style taken, the one shown while a step is up,
  else NORMAL - and the game start takes it (`sty_menu_begin`, no wait, `tm.seen_ms` refreshed so a login between
  keeps the team fill); no card at ball 1.
- A menu whose frames come back after `STY_MENU_GONE_MS` starts every step over (`sty_menu_walk`); `sty_menu_up` reads
  0 once its frames stop, so nothing keeps the flippers. The game's own menu timeout goes to attract; nothing of ours
  starts a game.
- The co-op intro plays only in co-op and team games at CHARACTERS or ENHANCED (`ci_film_due` reads the menu's style
  while the chooser waits, `coop.plain` after; `sty_close` and `coop_pick_open` never begin it for Standard or a
  challenge, `coop.standard`): Standard or a challenge plays the game's own start film, language bar and music, then
  the pick, and `coop_pick_hold` keeps ball 1 out of the lane until the character is taken (an intro begun after the
  film had let it be served under the pick, where TIMED PLUNGER launched it). The handicap pick waits for the
  character's (`hand_waits_for_coop`).
- The game asks for its music right after its serve (`serve_ball`; Godzilla LE 1.16 request 66, 7 ms into a stock
  game), so a Standard or challenge game holding ball 1 for the pick had none under its intro. `value serve_music`
  (Godzilla LE 1.16: 66, from the emulator's sound log; Pro 1.16 too since round 5, where request 66 is the same
  SE GZ MX MAIN PLAY START by the program's own Sound Test names) is asked for as the hold begins (`srv_music_early`,
  `srv_music_wanted`); at the serve the game asks for none while it still plays, so it runs on unbroken.

Round 5 (DoomWalrus666's list per mode: one intro video a game, played first; the co-op/teams intro only for Co-op and
Teams at CHARACTERS or ENHANCED, with its music; language selection only during the intro; only the handicap in the
lane; Challenge with no versions; handicaps never carried to the next game):

- `coop_tick` began the intro for any game with teammates once the chooser closed - Standard at CHARACTERS/ENHANCED
  (`coop.standard`) and co-op/teams at NORMAL (`coop.plain`) included, so it played after the game's own film, under the
  pick. `ci_tick_begins` now asks for a co-op or team game with characters, and lets it begin while the chooser still
  waits when the game's film was just swapped for the intro, so the intro's phase (`CI_FILM`, its sound on the carrier)
  starts with the film; before, it started when the chooser closed, ~9.5 s on (emulator, LE 1.16), and the intro ran
  silent.
- One intro a game: a start film of the game's own that plays unswapped (`ci_film_swap`, `ci.own_film_game`) means no
  intro of ours after it (`coop_intro_begin`).
- No language window of ours with the ball in the lane: `CI_BALL` ends the intro instead of opening `CI_LANG`. On
  Godzilla, the only title with PLAYER LANGUAGE SELECT, the language is the game's own bar over its start film, where
  the intro plays.
- A challenge is the game's own (`sty_chooser_own`): no ACTION TO CHOOSE, no step, Action the game's.
- The handicap pick waits for the lane (`hand_may_open`) and starts at 0 each game (Handicaps, below).

PAD-1558 (David, on his three-image Godzilla card: "if i do this from the stern IC menu, it doesn't have those extra
options. i can only select co-op normal"): a co-op or team game that no step asked a style for plays the card's
default, coop.cfg `style normal|characters|enhanced` (`coop.style_default`; the Modes tab's co-op panel, "Style when
none is chosen"). That is Start pressed on CO-OP or a team game with no Action (`sty_menu_go`), a game begun from the
Insider Connected Home Team screen, whose own game-mode select keeps Action (`sty_begin`, after `sty_default_normal`),
and the right flipper or a held Start where those still begin co-op (`coop_style_held`). `sty_default_for` gives the
game's own STANDARD and challenges NORMAL whatever the line says. No line (or NORMAL, which the app writes as none, or a
project with the characters' pick off) is the game as it was. The style is then what the chooser's would be
(`sty_close`): CHARACTERS and ENHANCED pick a character at the first ball. Emulator: Godzilla LE 1.16 Heisei V2.3
(image 1 of David's card), Start on CO-OP and on TEAM PLAY 2 VS 2 with `style characters`: CHOOSE YOUR GODZILLA at ball 1 (without the line: NORMAL, no pick). The emulator has no Insider login, so the Home Team screen's route is
proven only as the same `sty_begin` path.

### Co-op awards (PAD-1028)

After a co-op game the machine shows who of the team did best at each award: most points, most ball saves, the
longest ball, the jet fighters destroyed. The game plays one player for the team, so what a teammate did is what the
team's counts did during that teammate's turns. The runtime reads each count at every turn's end (inside the player
change, before the game's own) and gives the rise since the last read to the teammate who was up. `coop.cfg` names
the awards, one line each, up to 16; the Modes tab's **Awards…** under **Co-op play** writes them, read off the
card's own program:

    award score - MOST POINTS              the team's points in the teammate's balls (the ball's bonus in)
    award time - LONGEST BALL (SEC)        the teammate's longest ball, in seconds
    award audit 116 MOST BALL SAVES        audits of the game's, added up (ids comma-separated, up to 48): counted
    award audit 168,169 MOST RAMPS         as the game counts them, through its audit add (`site audit_add`, hooked)
    award champion 4 JET FIGHTER CHAMPION  a champion category of the game's own: its value for player 1
                                           (`data challenge_scores_table`, 36 bytes a category, +4 value(player))

At the game's end each award goes to the teammate with the most: `PLAYER 2`, or every one tied (`PLAYERS 1+3`,
`ALL PLAYERS`: short, as the page letter-spaces them); an award nobody has any of is not shown (`mode.log` says so).
They show the way the game shows its own champions, so in each game's own
look: one attract champion page an award, its words as the title, the winner in the initials' place, the count as
the score. They come first among the pages the runtime adds (PAD-660/663), from the game's end until the next game
starts, and only while the game shows its champions at all. `mode.log` has each teammate's count:

    co-op award: MOST RAMPS - PLAYER 2 (1:0 2:12)

What every game offers (coop_play.py): the points and the longest ball; the framework's audits by name
(AUD_TOTAL_BALLS_SAVED, the game's mode STARTED and COMPLETED audits, AUD_TOTAL_EXTRA_BALLS, AUD_SHOT_*RAMP*,
spinner spins, pop bumpers, slingshots, mystery awards, tilt warnings), where the build has its audit add (all the
latest builds but Star Wars Home Edition); and the game's own champion categories but its score boards, challenge
games, co-op boards and times. A category's value is what the game keeps for its one player: a count (Godzilla's JET
FIGHTER CHAMPION, GODZILLA POWERUP CHAMPION) or a best score (GODZILLA MULTIBALL CHAMPION), so those are offered
unticked, for the owner to pick per game.

**On the winners' character cards (round 2).** DoomWalrus666: "the players selected Godzilla character portrait ...
next to their awards at the end of the game". A card with co-op characters (below) also carries an award card per
character in the HUD scene beside the pick's screens: `PadCoopAward_<n>` (1-based, the character's place), the pick
card's look with the character's portrait and name, and a words line `PadCoopAward_<n>_Words` the runtime writes.
coop.cfg says `award_cards on`. When the co-op game is over (inside the game's player change, on its thread, before
its match and high scores) the game's end waits while each award is shown on each winner's card in turn, 3.5 s each,
42 s in all, the game's process sleeping a tick at a time (`site proc_sleep`, as the end-of-ball hold):

    MOST POINTS  PLAYER 2  9,982,980

A winner with no character (no pick) is left out there; the attract pages still show every award.

**Over the bonus's own loop (round 3).** DoomWalrus666: the cards "play over what seems to be active gameplay"; show
them "over the end of ball bonus loop videos". By the player change the bonus screen is gone and the main play is back
on the glass. The cards cannot go into the bonus screen itself: the game does not draw the HUD scene while its bonus
is up (a hold at the bus's `bonus_end` kept TOTAL SCORE on the glass 10 s and no card showed), and the bonus's own
scene is not one the app can write. So the cards stay at the game's end and the backdrop (the clip behind the HUD, in
the city's place) plays the bonus's own loop under them: the game's own looped clip and crop as the bonus ends
(`event bonus_end`; on Godzilla `EndOfBallBonus_BackgroundLoop`, `SquareCrop`), given back when the cards are done. A
port without the event, or a bonus with no looped clip, keeps the main play under them.

### Co-op characters (PAD-1031)

Each teammate picks a character at the start of their first ball (teammate 1 when the team forms; each join opens
it again, since the joiner's held right flipper walked it), and its ability holds while that teammate is up. The game
plays one player for the team, so nothing per player is copied: an ability changes what the game READS. `coop.cfg`
(the Modes tab's **Characters…** under **Co-op play**):

    pick on                                   each teammate picks at their first ball
    pick_time 30                              the seconds to pick (30 when not given; 0: no limit); a flipper
                                              press starts them again
    left 60                                   the left flipper button (the right is `button`)
    action 34                                 the Action button (LOCKDOWN / ACTION BUTTON)
    lane 62                                   the shooter lane (SHOOTER LANE): the save's presses wait for the ball
    character adj:94x200:0:15,bs:94 GODZILLA 1954|LONGER BALL SAVE
    character save:10 GODZILLA 2000|ACTION BUTTON BALL SAVE
    character adj:195x50:4:30 GODZILLA GMK|EASIER HEAT RAY
    char_clip 1 PadCoopClip1                  PAD-1079: character 1's own video (a clip the build added)
    clip_crop Normal                          the bank crop the videos play at (the app writes Normal: 1:1 on the glass;
                                              not given, the port's backdrop_crop - Godzilla's ScoreFrame is x1.065, -43,-98)

PAD-1079: a character with `char_clip` has a see-through window in its pick card's portrait frame (the app cuts it
only on a title whose port has the backdrop, `backdrop_draw`). While its card is on the glass (the pick on it, then
PICKED) the runtime loops its clip as the backdrop, behind the HUD in the city's place, and gives the backdrop back
when the card goes. The app makes the clip the bank's size with the owner's video where the window is on the glass, on
black, so the backdrop stretched over the glass puts the video in the frame.

PAD-1114: the co-op and team games' intro (the dialog's **Intro video...**), with or without characters:

    intro PadCoopIntro 12000                  the intro's clip (a full-screen clip the build added) and its length
                                              in ms; sounds.cfg `cintro <request> <carrier key> <its key> <ms>` is
                                              its sound, on a carrier the game never plays (as PAD-945's shot sounds)
                                              - at priority 255 while the intro plays, so the game's own sounds (a
                                              Start's "player added") cannot take its bus; 3 again after (PAD-1220)

A game that begins as co-op or team (the right flipper held at Start, the start menu's CO-OP PLAY / TEAM PLAY, a
team game's filling Start, a teammate joining before ball 1 is out) plays it once: full-screen over the game's own
start film (`pm_clip`; asked for again once if the game's film takes the surface in its first 1.5 s), its sound on
the carrier with the game's own sounds faded under it (its music asked for again after). Both flipper buttons down
together, each let go once since it began, skip it. From then until the pick the flippers and Action are the
runtime's (the game's language keys and launch do not see them), so the ball waits in the shooter lane
(`ball_launch_flag`, 20 s at most); then, where the game's PLAYER LANGUAGE SELECT is on (`value language_adjustment`, read
as the intro begins; Godzilla's 14 puts its own bar over its start film, under the intro), a language window: the
top line says `LANGUAGE: ENGLISH`, each flipper press flips every player's language word (`data language_player`, +
4 x player; `text language_<n>` names them), and 6 s after the last press it goes on by itself (not on Action: Godzilla
launches the ball at an Action press the runtime holds back, so an Action press, or any launch, ends it too); then the
first pick, held back until here. Godzilla's own bar over its start film is under the intro, so this window is where the language is chosen.

**Round 2: in the game's own intro screen; the ball after the pick.** DoomWalrus666: "add language selection during
the intro video in a small dialogue", "Ball must NOT go to the shooter lane until video, language, and character
selection are all completed". On a port that names its start films (`text start_film_clips`, Godzilla's
intro1/3/4/6, played by its BDLGameIntro screen at a Start), a Start about to be co-op or team (the right flipper held
within 1.5 s with characters to pick, the start menu's entry just picked, or a co-op game already waiting for its
film) has the game's film ask answered with the intro's clip: the game plays it in its own intro screen, with its own
PLAYER LANGUAGE SELECT bar over it, and the flippers flip the language as on a stock Start (the right flipper held
through Start is not a flip). Its own words over the film (`text intro_hide_<k>`: the place, the date, the Japanese
date art) are hidden; the screen's scene is demand-loaded, so its root is the one the game passes its node finders
(`site find_node` / `find_text`) when it looks those words up. The screen is up while the game's state word reads
`value intro_state_up` (`data intro_state` -> + `value intro_state_at`; Godzilla 0, then 4); a film the screen closes
before its end goes on full screen as the runtime's clip. Both flipper buttons stop the film, and the game closes its
screen. A co-op game that formed before the game asked for its film waits up to 2 s for it, then plays full screen as
above. Then the first pick opens at once - no ball wait, no language window. BALL 1'S SERVE (`site serve_ball`: the
ball start's call of the framework's serve, Godzilla LE 0x2a77ec) waits on the game's own process, a tick at a time
(`site proc_sleep`), through the intro and the first pick until a character is taken (or the start menu's
players-added lines and the pick after them); while it waits the pick has the flippers and Action (no ball to launch:
its top line says ACTION PICKS). Not earlier in the ball start: held at its first-ball check the game never put its
intro screen up. The handicap pick (PAD-1033) already waits for the character's.

**PAD-1221: a Start press in the intro adds a player with no sound.** The game answers an add with its own sound about 0.5 s later (Godzilla LE 1.16: request 1161, bus 0x2), which the intro's 250 ms fade let be heard. A Start press while ball 1 waits sets `ci.join_at`, and `ci_quiet` stops outright (`ci_join_cut`) any non-music sound first seen within 3 s of it. (Every teammate's pick holding their serve is PAD-1215's, below.)

**Round 3: players added during the intro; the pick at once.** The game takes Start on its own process, which waits
in the serve, so a Start in the intro was lost: while ball 1's serve waits, a press of the Start button (coop.cfg
`intro_start <id>`, the program's START BUTTON; not with the left flipper held, the game's reset; not the press that
began the game) is the game's own add, called through the co-op wrap (a teammate, or the team game's next player).
The start menu's players-added lines (about 18 s, more while the logo plays) are dropped when an intro played: the
pick opens the moment the intro ends or is skipped.

PAD-1123: a character's clip and sound once picked (the dialog's **When picked...**), and the character on its
teammate's End of Ball Bonus (the dialog's **Show each teammate's character on their End of Ball Bonus**):

    char_picked 1 PadCoopPicked1 4000         character 1's clip once picked (the owner's video, or a picture shown
                                              3 s or as long as its sound, up to 10 s: full screen, fitted whole) and
                                              its length in ms; sounds.cfg `cpick <n> <request> <carrier key> <its key>
                                              <ms>` is its sound (its own file, else the video's), on the intro's carrier
    bonus_loop EndOfBallBonus_BackgroundLoop  the clip the game's bonus loops (found in the bank by name; Godzilla 1.15
                                              and 1.16, at SquareCrop: x1.29, moved -197,-126)
    char_bonus 1 PadCoopBonus1                that loop made again with character 1's video (or picture) and name on
                                              a 360x290 portrait bottom-right (glass 994,472), the
                                              name across the picture's foot

When the teammate up takes a character (its PICKED card on the glass) its sound plays at once; its clip waits until
the card has had its 2.5 s and the card's own video behind it has been given back (the bank's one surface), then plays
full screen over the game with `pm_clip` (asked for again once if a clip of the game's takes the surface in its first
1.5 s). Both flipper buttons down together, each let go once since it began, cut it short, its sound too. A pick for a
teammate who is not up plays neither. The bonus: the game asks for its loop by name through `clip_play` (hooked; a port
on clip v2 or a clip layer has no bonus copies yet), and the runtime answers with the copy of the character of the
teammate whose ball ended - the turn moves on only at the player change, after the bonus (emulator, Godzilla LE 1.16).
A teammate with no character, or one with no picture or video, gets the game's own loop. The award cards' backdrop
(PAD-1028 round 3) plays the game's own loop, never a teammate's copy. The build makes the copies from the project's
own file of the loop (the stock one extracted, or the owner's replacement of it), else the card's.

**The awards ceremony (PAD-1219).** DoomWalrus666 saw the cards over a battle's clip on his machine and asked for the
HUD off and the final score along the bottom. A bonus end seen during the game is no longer needed: the build names
what plays behind the cards in coop.cfg, `ceremony <clip> <crop>` - the owner's Awards video (made into
`PadCoopCeremony`, a silent full-screen clip of the bank's size, crop `Normal`) or else the bank's End of Ball Bonus
loop at its own crop - and the backdrop takes ANY background's place while the cards show (a battle's included, which
bd_place_ok refused before). While they show, `on_scene_show` keeps every scene but the cards' own (the HUD scene the
build put them in) and the video player out of the frame: the score panels, the top bar's words, the background's own
words; the power-up meter goes with them. The build adds `PadCoopFinal` beside the cards, a band across the glass's
foot (y 596, 1360x160) whose words the runtime writes at x1.4 (28 characters fill the glass; x2.1 cut the words' ends on the emulator):
"FINAL SCORE  <player 1's>" in co-op, "TEAM 1  <p1>   TEAM 2  <p2>" in a team game ("T1 <p1>  T2 <p2>" when that is
too long). Emulator, Godzilla LE 1.16: see the ticket's after shots. A port with no
backdrop (`scene_show` unhooked) keeps the HUD and says so.

**The awards ceremony's music (PAD-1317).** DoomWalrus666 asked for a custom audio track during the ceremony. The
Characters dialog's Awards music... keeps a sound file (or a video, its sound taken) as `coop/ceremony_music.<ext>`; a
Write makes it a sound of the card's own (at most 60 s, `coop_play.CEREMONY_SOUND_MAX_SECONDS`: the ceremony is 42 s at
most) built under the pseudo mode `sound_modes.CEREMONY_MODE` (4017) on the co-op intro's carrier, and sounds.cfg names
it: `ccer <request> <carrier key> <its key> <ms>`. As the ceremony begins (`coop_cer_begin`) the runtime fades the
game's sounds playing then (each once, 250 ms), lifts the carrier to priority 255 and plays it, the record lookup
swapped to the music's (as the intro's); the cards' loop fades any sound the game starts while they show, every 100 ms;
at `coop_cer_end` the music fades out over 1.5 s and the carrier goes back to priority 3.

Up to 16 characters, `<name>|<what it does>` 27 characters each. Abilities, comma-separated (`-` none):

- `adj:<id>=<v>` / `adj:<id>x<pct>:<lo>:<hi>`: the game's adjustment `<id>` reads `v`, or its own value x pct / 100
  held to lo..hi, while the teammate is up. The getter (`site adjustment`, on every co-op port) is wrapped; NVRAM is
  never written. Only an adjustment the game reads LIVE changes play: Godzilla reads BALL SAVE TIME (94) when a save
  starts and HEAT RAY SPINS PER LEVEL (195) at each spin; it copies LIGHT BATTLE DIFFICULTY (173) and BUILDING
  DIFFICULTY (168) into the player's record at the game's start, so those need more than the getter.
- `bs:<id>`: `<id>` is the ball save time, read when a ball is served: a pick made with the teammate's ball already
  out gives that ball the save now (`pm_ball_save` of what the getter answers).
- `save:<s>`: two presses of the Action button within 0.6 s give an `s` second ball save, once a ball (one press is
  the game's: Godzilla's heat ray is a hold). With `lane`, the presses count only once the turn's ball is out of the
  shooter lane: none while a ball waits there and none for 1.5 s after one leaves it, since Godzilla's Action button
  is also its launch and a quick second press at a launch spent the ball's save there (PAD-1045, ball 2 on). A save
  the game refuses is not spent.

The pick says itself on the game's top line (PAD-1017's borrow of `BALL %d`): `PLAYER 2 PICK: <name>`, then what it
does, every 1.5 s; the flippers walk (a character another teammate has is skipped; RANDOM after the last), Action
takes it, and when `pick_time` runs out the one shown is taken. RANDOM takes one nobody has. PAD-1044: the seconds
left count down on the top line (`PLAYER 2 PICK  17`) and on the pick's screen (its `_Words` line, in a box the card
draws in its header); the one taken stays on the glass 2.5 s saying PICKED (the top line `PLAYER 2 PICKED`, or
`PLAYER 2 IS <name>` on a title with no screens). While `pm_in_game()` is 0 with a player up (a menu over the game)
the pick and its clock wait; it was dropped there once, leaving that teammate with no character for the turn.
PAD-1066 (DoomWalrus666: "the timer should never be able to force a player to continue"): each flipper press under the
pick starts `pick_time` again from the top, so a player walking the characters can read every one for as long as they
like; the time only runs out on one who has left the flippers alone that long.
PAD-1051 (DoomWalrus666): the game's own PLAYER LANGUAGE SELECT (Godzilla's adjustment 14, `USE FLIPPERS TO SELECT
LANGUAGE:`) walked on the same flippers at the same ball start, and the Action press that took a character launched
the ball. While the pick is open and its ball waits in the plunger - the game's own flags, the port's
`ball_launch_flag` / `ball_launch_wait_flag` (PAD-643's) - the game does not see the pick's buttons (the left flipper,
`button`, `action`): at a press the drain hook leaves the switch's level byte reading released (Godzilla polls it: its
flippers and Action have no handler) and clears its descriptor's handler bits (0x400 / 0x800); the switch is given
back at its first press, or release, after the pick, so the game gets whole presses only. Action takes the character,
then the flippers are the language select's and Action launches; a launch (the flag clearing) takes the one shown. Hiding
also stops at the first `lane` switch edge 1 s or more after the ball began to wait (a launch, whatever the flags
say; either direction, as the lane's sense varies), so the flippers are never held from a ball in play.
PAD-1078 (DoomWalrus666: "holding the right flipper and pressing start button also changes the language to
Japanese", and in co-op "selecting a character is also changing the language"): Godzilla's PLAYER LANGUAGE SELECT
(adjustment 14, armed in the game start, LE 1.16 0x2a78d4 -> 0x225330) is RuleCities' switch method (`site
language_keys`, LE 1.16 0x13f7d0, Pro 1.15/1.16 0x13c3b8): it flips the player up between English and Japanese
(RuleCities + 4 + 4 x player) at each RELEASE of a flipper BUTTON, which reaches it as the cabinet input 137 / 139
(`value language_keys_left/right`), not as the playfield records 60 / 59 that PAD-1051 hides. So PAD-1051 never kept
the pick's presses from it, and a right flipper held through Start and let go flipped it at once (emulator, main: the
flag 0 -> 1 the moment the flipper was let go). The runtime vetoes the method (hook_veto) for a flipper's key while
the pick has that flipper or still hides it (`coop_language_veto`): emulator, the flag stayed 0 through a short and a
long hold and a pick walked with both flippers. Beside it, a pick button already held when the pick comes to want it
is taken mid-press (`edge_take_held`: its level reads released, its handler bits held back through its release), and
the pick also hides from a new game's start (`game_start`) until its first ball waits, at most 10 s
(`COOP_FRESH_MS`): no ball is in play yet. A join in a ball in play is not a new game and stays as above. The top
line's turn (name, what it does) ends with how to take one: `ACTION/LAUNCH PICKS` (`ACTION PICKS` on a port
with no plunger flags; nothing with no `action`).
Co-op, Team 2v2 and Team 2v1 share the pick. A port without the flags, or the ball out: as before.

PAD-1215 (DoomWalrus666, Team 2v2: "using the action button to pick a character on Player 2, 3, or 4 launched the
ball ... letting the character select timeout to 0 also launched the ball"): hiding was never enough - a hidden Action
press still launches (PAD-1114), and the game's TIMED PLUNGER lets a waiting ball go on its own. Ball 1 of player 1
escaped only behind an intro's serve hold. Now the ball start's serve (`site serve_ball`, hooked whenever there is a
pick, intro or not) waits for any turn whose player has a pick to make (`coop_pick_hold`, the game's process asleep a
tick at a time as in PAD-1114's `ci_ball_hold`): no ball is in the lane until the character is taken, and the top
line says `ACTION PICKS`. A pick not open yet is waited for while the start menu's players-added lines run, else
1.5 s; a Start meanwhile is still a join (`intro_start`, now written whenever there is a pick). Emulator, Godzilla LE
1.16, Team 2v2, TIMED PLUNGER 10 s: on main player 2's Action pick and player 3's wait both launched the ball; fixed,
player 1's ball waited 20 s for its pick, player 2's was served at the Action pick and waited for a second press, player 3's came at the time-out and was still in the lane 8 s later.

    co-op: player 2's ball waits to be served until their character is picked
    co-op: player 2's ball is served after 4513 ms (the character is taken)

PAD-1478: only the Godzilla ports had `site serve_ball`, so on every other title ball 1 came to the lane before the
pick. portcoop.serve_ball reads it off each build's own program - the ball start's `mov r0, #3 ; bl <serve> ;
mov r0, #0x26 ; mov r1, #0`, 54 words after its first-ball call (63 on Jaws, Jurassic Park The Pin, Star Wars ELG),
the same on all 53 shipped programs - and it is a generated line (portgen), as `coop_first_ball` is. A Start with
the right flipper held (PAD-1054's co-op game of one) formed on the tick after the serve, so the serve now asks first
(`coop_solo_check`). And our words on the game's BALL line are fitted to `value coop_ball_msg_max` (default 16; 0
none): the older titles strcpy that line into a fixed buffer, and the pick's `PLAYER 1 PICK  20: ALPHA` crashed
Aerosmith, Batman, Bond, Guardians Pro, Star Wars and Stranger Things at a game's start (on main too). Fitting drops
double spaces, keeps a closing `BALL %d` whole, and the pick says `P1 ALPHA 20`. `value serve_music` is on the start
menu's titles too (the request right after the serve in the emulator's sound log: Jaws 66, John Wick
77, King Kong 124, Metallica 65, X-Men 191 - the first of the two long tracks it asks there). Emulator: 53 of 53 builds hold ball 1 until the character is taken.
Not every game asks for none while that music still plays: X-Men asks for 191 again at the serve, and its record was
looked up again (the track started over 6.6 s in). Taking its steal flag away did not help (it was looked up again all
the same), so from our early request until 3 s past the serve, the game's repeat of it while ours plays is not passed
on: the sound worker is given request 0 (no record: nothing plays) and the track plays on (`srv_worker`, `srv_tick`;
the sound worker is hooked at the co-op arm where the port names `serve_music`). Emulator: X-Men LE's 191 is not looked
up again and still plays a second after the repeat.

PAD-1045's guard (an Action press at a launch is not half of the save's double press) reads the same flags: Godzilla
LE's shooter lane level byte reads the opposite sense to its flippers', so the lane said "out" while the ball waited and
a press there counted toward x2 (emulator). Without the flags it reads `lane` as before.

PAD-1054 (DoomWalrus666): a player alone picks too. A game whose start (`game_start`) comes with `button` held, or
let go of at most 1.5 s before (PAD-1449 round 9: where the Start switch is known, down AT the Start that began it, or
at the start itself), is a co-op game of ONE when it plays one player, CO-OP PLAY is not Off (any of Co-op,
Team 2v2, Team 2v1; always, with no `setting`) and there is a pick: player 1 picks at once and the ability holds as a
teammate's. Its score goes on the game's own boards, no co-op awards follow it and the top line stays the game's own
`BALL n`. A Start in its first ball still adds a teammate (any Start, button held or not, as in a co-op game), or with
a team mode on begins the team game, player 1 keeping the character.

    co-op: the right flipper was held at Start - one player with a character (the game's own boards; a Start in ball 1 still adds a teammate)
    co-op: the right flipper was held at Start - no character pick (CO-OP PLAY is Off)

PAD-1449 round 10 (DoomWalrus666, on v1.566.1: "Please remove the function of starting Co-op when holding down right
flipper, it is no longer necessary with the new mode options"): the button held at Start makes no co-op game where the
start menu has CO-OP PLAY to pick one with (the start menu hooked, `tm.armed`). Every place the held button turned a
Start into co-op reads `coop_start_button_held()` instead of the button itself: the team of one above, the co-op intro
(`ci_film_due`, and TIMED PLUNGER answered off for it), the Start that began the game (`coop_go_edge`) and a held Start
in ball 1 of a one-player game adding a co-op teammate (`coop_add_wrap`: now a competing player, as a plain Start). On
a build whose start menu the port does not know the hold is the only way into co-op, and it stays. coop.cfg
overrides either way:

    hold on                   the button held at Start makes a co-op game even with the start menu's CO-OP PLAY
    hold off                  never

The button still walks the character pick and the menus; only its Start meaning goes. `mode.log` says which, once
the start menu is armed:

    co-op: the right flipper held at Start starts no co-op - the start menu's CO-OP PLAY does (the start menu has CO-OP PLAY)

PAD-1449 round 11 (DoomWalrus666: "Sometimes language selection did not appear during the intro. This happened
sporadically"): Godzilla's PLAYER LANGUAGE SELECT bar and its flipper toggle both ask one check each time, has play
begun (`site language_begun`, LE 1.16 0x1712cc, Pro 1.15/1.16 0x16d8f4, their only two callers). It answers the rule's
own cached byte, else `data language_play_begun` (LE 0x712748), which the game clears at a Start. A ball launched, or a playfield
switch the game counts as play, makes it answer yes, and from then on the bar's two lines are written empty and a
flipper flips nothing. A ball still rolling or kicked out after a reset or a quick restart, or a launch, did that during
the intro (emulator, LE 1.16: the ball launched 1 s into a Standard game's film, 3 of 3 games with no bar at all; the
global byte poked alone changed nothing). While the game's intro screen is up in ball 1 (`ci_film_up`), the check is
refused and answers 0 (`lang_bar_kept`), so the bar and its flips last as long as that screen, for our intro swapped in
or the game's own film; after it the game's own answer counts again. Armed with the co-op characters or an intro on the
card (`coop_chars_arm`), as the language keys' veto is:

    language: the game's PLAYER LANGUAGE SELECT bar stays up through the intro screen in ball 1, whatever the playfield switches do
    language: play began (the ball launched, or a playfield switch) while the game's intro screen is up in ball 1 - its PLAYER LANGUAGE SELECT bar and flips are kept until that screen closes

`mode.log`:

    co-op: teammate 1 picks a character (11, and RANDOM): the flippers walk, Action takes one (a launch the one shown), 30 s
    switch 34: the game does not see it (its handler bits 0x0800 held back)
    co-op: teammate 2's pick waits - the game is busy (24 s left)
    co-op: teammate 2's pick goes on (24 s left)
    co-op: teammate 1 is GODZILLA 1954 (LONGER BALL SAVE) - Action took it
    co-op: GODZILLA 1954 - the game reads adjustment 94: 15 (its own 12)

The app offers each power where the card's program has what it needs (`coop_play.POWERS`, by adjustment name). It
ships no characters: the author makes each one. Plan and the proof runs: `docs/plans/pad1031_coop_characters.md`.

The rest of the kinds, each needing its port lines (the app offers an ability only where the build's port names
what it needs):

- `boost:<pct>`: the title's "add n of something" call (`site coop_boost`; Godzilla: its power-up add, `(this, n)`)
  adds n x pct / 100 while the teammate is up.
- `gift:<id>`: at the teammate's pick and at each of their later turns, the game's own one-shot feature adjustment
  `<id>` (Godzilla: LIGHT ALLY 311, which lights the next of Mothra, Rodan and Anguirus): the game's
  adjustment-changed handler (`site coop_adj_changed`, given `{u16 id}`) is called while the getter answers 1 for it,
  once per turn. PAD-1075: a character takes up to four, given in the order named (Godzilla: LIGHT ALLY 311 and START
  HEDORAH 319; LIGHT TRAIN 315; LIGHT LIGHT DESTRUCTION JACKPOT 309). Emulator, LE and Pro 1.16: START HEDORAH at the
  pick put up HEDORAH SMOG MONSTER FRENZY, and START SAUCER ATTACK MB 320 started the multiball, its ball save read
  through the getter as it began (SAUCER ATTACK MULTIBALL BALL SAVE TIMER 210: 60, its own 30) - so the multiballs'
  own save timers (203-227, 200) are `adj:` parts too.
- An `adj:` the game copies into a player's record at the game's start reads the same through the getter but plays
  as the record says. `site coop_cache_<id>` is the method that copies it (hooked to learn the rule's object) and
  `value coop_cache_<id>_at` where (this + player x 4 + at): held at what the getter would answer while the teammate
  is up, given back as the harder of the team's own and what play made of it (Godzilla's LIGHT BATTLE DIFFICULTY 173
  at +0x10 of the battle rule, BUILDING DIFFICULTY 168 at +0x4 of the building rule; each battle or building raises
  its record a notch).
- `count:<name>+<n>`: at the pick, a rule's count for the player raised by n. The rule is found by `site
  coop_count_<name>` (its game-start method, hooked) or `data coop_count_<name>_rule` (where the game keeps its
  pointer); `value coop_count_<name>_at` where (rule + player x 4 + at). Godzilla: `jets` (rule 0x15 of the rule
  table, +0xa8: what JET FIGHTER CHAMPION and the bonus read), `tanks` (the tank rule, +(player - 1) x 4 + 0x48: the
  city map's TANKS n/10).
- `spot:<rules>`: two Action presses within 0.6 s while one of the game's rules in the mask runs (`pm_stock_active`):
  its lowest lit shot (`pm_stock_lit`, not 0x1) goes through the game's own `site shot_dispatch`, once a ball
  (Godzilla `value coop_battle_rules 0x7f000`: the seven battles, ids 12-18).
- `addball:<n>`: two Action presses within 0.6 s in regular play (none of the game's modes runs) serve `n` more balls
  through the game's own serve (`pm_multiball_add`), once a ball.
- `yes:<name>`: a check of the game's (`site coop_yes_<name>`, `(this) -> 0/1`) answers 1 while the teammate is up
  (Godzilla: the tank rule's "in the Maser phase", LE 0x108d20 / Pro 0x1064e8: the Maser lit for all of Tank Attack).
- `keep:<name>=<v>`: a word of the game's (`value coop_keep_<name>_obj` + player x `_stride` + `_at`, `_width` 4 or 1)
  is written v every tick while the teammate is up (Godzilla: MAGNA GRAB lit - the word its MAGNA GRAB LIT AT GAME
  START adjustment sets at game start, 0x7b1d4c LE / 0x7a5714 Pro + 0x14 + 4 x player). `keep:<name>>=<v>` writes it
  only while it is below v (Godzilla's Destruction Jackpot multiplier step, 0x7b1c78 / 0x7a5640 + 0xc + 4 x player,
  0 = 1X: never below 2X for the power-ups character). A count may also be one byte
  (`value coop_count_<name>_width 1`) or one word for every player (`_stride 0`). `keep:<name>|=<mask>` (round 6) keeps
  the mask's bits set in it (Godzilla `perks`: the power-ups a player owns, the perks picked at the scoop, one bit each
  in the word at 0x7b2dd0 LE / 0x7a6738 Pro + 0x44 + 4 x player; each rule tests its own bit, so a character starts
  owning LOOP VALUE 2X (bit 8), RODAN TIMER +15 SECONDS (20), RAGE COMBO +3 SECONDS (11) and the rest; the app folds a
  character's perks into one such part).
- `eb:<n>` (round 6): as the character's teammate begins the game's ball n, the game's own award-extra-ball
  (`site coop_eb_award`; Godzilla LE 0x2b300c / Pro 0x42e154, what the mystery's AWARD EXTRA BALL calls: the player's
  extra ball count up, AUD_TOTAL_EXTRA_BALLS, SHOOT AGAIN) is called once a teammate a game; it answers 2 when the
  game's extra balls are off or at their limit (it gives points instead), and the log says which.
- Room on one character (round 6, the owner composes them in the app): COOP_CHAR_ADJ 24 `adj:` parts, COOP_GIFTS 6,
  COOP_CH_N 4 each of count/keep/steps/lit/yes, COOP_CH_DBL 6 doubles, 767 characters of text; `coop_play.LIMITS`
  mirrors them and the dialog refuses what the runtime would drop.
- `steps:<name>`: a rule's steps come two a shot: `value coop_steps_<name>_obj` is the rule (one object), `_at` its
  vector of `_n` step words, each a percent byte per player (100 = done; Godzilla's building keeps its six stability
  steps so, at 0x7b1d10 + 0x2c on LE, 0x7a56d8 on Pro). Each step the game completes while the teammate is up, the
  one after it is completed too. `_inline 1` when the steps are words in the rule itself, `_done` the value of a step
  done and `_width 4` a word a player (Godzilla's three powerline targets at 0x7b0b90 + 0x38: each hit is two targets).
- `count:<name>=<n>`: as `count:<name>+<n>`, but the word is made n at the pick (Godzilla: the heat ray rule's HEAT RAY
  READY word at +4 + 4 x player, `value coop_count_heatray_obj` 0x7b2d68 LE / 0x7a66d0 Pro). A count's rule may be one
  object (`value coop_count_<name>_obj`) instead of a hooked method or a pointer, and `value coop_count_<name>_stride`
  (default 4) is the bytes between players' words (Godzilla's Mechagodzilla shield keeps its hits left in a u64 a
  player: stride 8). `double:` also doubles a count that counts DOWN (the shield's hits left fall two a hit, to 0),
  and a rise of several in one tick (a ripping spinner) is matched in full.
- `adj:<id>+<n>:<lo>:<hi>` and `adj:<id>-<n>:<lo>:<hi>`: the adjustment reads its own value plus or minus n, held to
  lo..hi (Godzilla: every BATTLE VS ... TIMER + 5; a timer read live through the getter when the mode starts needs no
  record hold).
- `lit:<name>=<mask>`: a shot held lit in one of the game's base-play rules while the teammate is up: `site
  coop_lit_<name>` is the rule's shot handler (hooked to learn the object; Godzilla LE 0x1645ac / Pro 0x160bd8, the
  rule that pays the MASER CANNON AWARD), and `<mask>` is OR-ed into its lit mask (the framework's u64 at this +
  stock_field + 8 x player) every tick, and taken out at the turn's end. With `yes:maser` the Maser is lit the whole
  time the teammate is up.
- `double:<name>`: a rule's count (found as `count:` is) rises two at a time while the teammate is up: each rise of
  one the game makes gets one more from the tick (Godzilla: its tanks and jets).
- `unlock:<id>` / `unlock:<id>@<rules>`: adjustment `<id>` reads 1 while the teammate is up - always, or once one of
  the rules has STARTED on their turn this game (Godzilla: UNLOCK ALL MONSTER BATTLES 334, which the selection
  screen's slot state reads live: every battle open, tier 2 included; DoomWalrus666 asked for always).

**The pick's own screens.** The top line is small (on Godzilla a long name ran into CREDITS), so a card with a pick
gets a screen per character in the HUD scene, as a mode's own screen: `PadCoop_<n>` (1-based) and `PadCoop_Random`,
each the owner's picture (the Characters dialog's Picture..., copied to `<project>/coop/`) or a generated panel with
the name, and `<NAME> - <WHAT IT DOES>` under it. coop.cfg `screens <scene>` names the scene; the runtime finds them
once the scene is up, keeps them hidden, shows the one the pick is on, and the top line then says only `PLAYER 2
PICK`. With modes they go in the modes' own HUD pass (mode_assets.build); co-op alone, Write rewrites the HUD itself.

**The card on a held left flipper at a later ball (PAD-1450).** Beside the pick's screens each character gets a view
card `PadCoopView_<n>` (the pick card's look with only that character: no roster strip, no count, no how to choose,
the title without its CHOOSE, a header box whose words line `PadCoopView_<n>_Words` the runtime fills with `PLAYER 2`
or `TEAM 1 P2`), and the HUD gets a hint pill `PadCoopPeek` ("HOLD LEFT FLIPPER TO SEE CHARACTER CARD") above the
bottom-right score panel. A turn that begins with its teammate's character already taken (never the ball they pick
on) shows the hint until the ball leaves the shooter lane (the plunger flags going from waiting to not, the lane
switch moving after it waited, or with neither 20 s); while the left flipper is held the view card replaces it.
Godzilla's own left flipper hold opens its CITY CONTROL pages over everything, and the card comes first: while the
ball sits in the plunger a left flipper press is kept from the game (the pick's edge hiding, `coop_hides`) with the
card up, and after 4 s of holding the press is handed to the game mid-hold (`edge_give_held`: its level byte reads
pressed again), the card goes and the game's own pages follow. Once the ball is out the flipper is the game's.
Cards built before this have neither node and show nothing.

**The game's start logo stays off the pick (PAD-1107).** A game whose start-of-game logo is a scene of its own, drawn
over the HUD, would cover the card when the pick opens at the game's start (Godzilla: the GODZILLA logo reveal, at a
CO-OP PLAY start with a teammate's Start, or a team start). The port names it:

    text start_logo_scene     43b52a63772ce0a35b7f0e3d4f249566066b55f8
    text start_logo_path      Logo_Instance

and the runtime hides that node every tick a pick card is up, and shows it again once when the card goes, so the next
game's start plays it as stock. A port without the lines leaves the logo alone. Godzilla LE 1.16 and Pro 1.16 carry
them (the same auto-loaded scene, one node, on both cards).

Emulator-proven on Godzilla LE 1.16: the pick (Action, the flipper walk past taken ones, RANDOM, the time), the
screens (12 of 12 found and hidden, the shown one's picture and words, a set built by Write's own override path), the
save time 15 instead of 12 and the heat ray's 10 spins instead of 20 while the right teammate is up, the Action save
giving a drain back, one ramp lighting a battle (BATTLE READY) for the easy teammate and not for another, the ally
record 0/0/0 -> 0/0/1, a power-up counted twice (the meter's two segments), TANKS 7/10 after 4 given and 3 shot down,
the jets count 4. Pro 1.16 carries the same lines (its sites matched to LE's code, not run).

## Handicaps (PAD-1033)

Each player of a game picks a handicap, -3 (hardest) to +3 (easiest), and while they are up the game reads its own
adjustments easier or harder: the adjustment getter (`site adjustment`) is wrapped and answers the player's level's
values. NVRAM never changes, and a level never reaches another player. Nothing for a mode to call: the Modes tab's
**Handicap per player** puts `handicap.cfg` beside the runtime (`plugins/stern/handicap.py` works the levels out of the
card's own program):

    handicap on
    left 60                          the flipper buttons: the pick walks with them (left harder, right easier)
    right 59
    setting 0x007d1234               the service menu's HANDICAP row's live value (Off/On, Off to start with); absent:
                                     always on (no spare setting was left for the row)
    only                             the card has no modes: the runtime arms this before the score gate and nothing
                                     else, so the scores stay on Insider Connected (it is the operator's settings)
    record 173 0x0012406c 0xe92d40f8 0xe1a04000 0x10
                                     adjustment 173 is kept in each player's own record by the method at 0x12406c
                                     (its first two words, checked before it is hooked): this + player x 4 + 0x10
    level -3 adj:94-15:0:15,adj:173+2:0:2,...
    level +1 adj:94+2:0:15,adj:173-1:0:2

A change is `adj:<id>=<v>`, `adj:<id>+<n>:<lo>:<hi>`, `adj:<id>-<n>:<lo>:<hi>` or `adj:<id>x<pct>:<lo>:<hi>` (the
operator's value set, raised, lowered or scaled, held to the adjustment's own range); up to 96 a level.

**A saved player's level (PAD-2655).** The app's Players list keeps a level for each name, and the names answer
("The players' names" below) carries it: `"levels":[2,-2]`. The player it belongs to starts at that level with the
HANDICAP row Off or On, with no pick to make. A pick on the flipper buttons wins for the rest of that game. A name put
right mid-game changes the level at once. Challenge, competition and tournament games take none. With no levels in the
answer nothing here runs. A game reads its ball save and mode times as Start is pressed (Godzilla
LE 1.17 some of them 4 ms before its own game_start), so between games a card with handicaps asks every 3 s who plays
next: `GET /names?game=<title>` with the headers `X-PAD-Names: 1` and `X-PAD-Levels: 1`, answered as the live events are
(204: nobody). Those levels hold until the answer to the game's start confirms or corrects them. `/dump/handlog.on` on the emulator logs every adjustment a level changes as the game reads it.

**The levels.** Godzilla's follow the reporter's list (+1 battles and a longer ball save, +2 the heat ray and
Building Multiball too, +3 tanks, the bridge, the powerline, the jets and Mechagodzilla too; the harder ones the same
way round, -3 with no ball save). Any other game's are worked out of its program: the ball save 2 s a level (none at
-3), every mode and hurry-up time it names, and every adjustment it names `..._DIFFICULTY` with at most 10 steps (each game's menu has the easiest lowest)
in by thirds - level 1 the first third a step, level 2 two thirds two steps, level 3 all of them three steps.

**The pick.** At each player's first ball (the ball byte is 1, the player's pick not yet shown this game) the game's
top line ("BALL %d", co-op's borrow) reads `P2 HANDICAP 0`; the flippers walk it, starting at 0 every game (PAD-1449
round 5, DoomWalrus666: "Any handicap selections should not carry over to the next game ever": `hand_game_check` puts
every level back to 0 at each new game); the ball's first score takes it. It opens only once the ball waits in the
shooter lane with nothing of the start up (`hand_may_open`): not while the game's start film shows (its language bar
has the flippers), a co-op intro plays, the style chooser is up or a character pick is open or to come, nor before ball
1 is served where the plunger flags tell. The player's level holds from the game's first read of an
adjustment in their first ball: the game reads the ball save time as it serves the ball, before the pick shows, so
ball 1's save is the level the pick opened at and every later ball's the one taken. Before their first ball the
getter answers the operator's own values: nothing the game reads for every player before then carries anyone's
level. In a co-op game each teammate picks.

**Records.** Godzilla reads its battle, building, tank, bridge, powerline, jet and Mechagodzilla difficulties once,
at a player's first ball, and keeps each in the player's own record of its rule (`str adj, [this + player x 4 + at]`,
player 1-based), which play then raises (a battle notch each battle). The getter's later answers never reach those,
so `handicap.py` finds each such method in the card's program by its shape - `mov r0, #id`, `bl adjustment`, `mov rV,
r0`, a call to the function that only answers the player byte (`data coop_player`), `add rD, <this>, r0, lsl #2`,
`str rV, [rD, #off]` - and handicap.cfg names it; the runtime hooks it to learn the rule and at the pick writes the
player's record with what the level makes of the operator's value (Godzilla LE 1.16: 0x12406c battles +0x10,
0x12e168 building +0x4, 0x180e44 tanks, 0x1349c4 bridge, 0x1685a4 powerline, 0x158ba0 jets, 0x15c7a8 Mechagodzilla
spins +0x14 and shield +0x4; the battle and building ones are PAD-1031's hand-found lines). Of the other 51 latest
builds the finder sees such records on Avengers, Foo Fighters, Jaws and Rush; elsewhere the game reads its
difficulties as it plays, and the getter's answer is what plays.

**Proof** (Godzilla LE 1.16, rig kit `C:\tmp\PAD-1033\rig`, `/dump/handlog.on` logs the first read of each
adjustment by each player on each ball): two players, player 1 -1 and player 2 +3 with the flippers; their records
written at the pick (battles 2 / 0, the operator's 1), the heat ray read 8 (its own 20) in player 2's turns and 20 in
player 1's, the ball save 11 / 15 (the operator's 12) from ball 2; a second game, both players' ball 1 save at their
kept level.

## Color-blind insert colors and spoken scores (PAD-1589)

Nothing for a mode to call: the Play options tab's two ticks put `access.cfg` beside the runtime
(`plugins/stern/accessibility.py`; docs/plans/pad1589_accessibility.md):

    cvd     <preset> <row>          1 red-green, 2 blue-yellow; the COLOR BLIND row's value (0 Off, 1, 2), 0 = no row
    spoken  <row> <left>,<right>    the SPOKEN SCORES row's value (1 On), 0 = no row; the flipper buttons' switches
    only                            the card carries no modes (no score gate: these change no score)

**Color blind**: every tick, each RGB insert no mode holds is read as the game shows it and, where the preset moves
its color, held in the preset's color on a layer of ours over the game's; a mode's own colors are remapped where
`lamp_write` sends them, so `pm_lamp_*` calls need nothing new. One-color inserts keep their lens's color.
**Spoken scores**: the number words ride a carrier of their own (`sounds.cfg` `sword` lines); at each ball's end the
runtime says "player N <score>" and holds the end of the ball for it (as `pm_ball_end_hold`: a mode asking a longer
hold gets the longer one), and the left flipper button held two seconds in attract says each player's last score.

## Inactivity pauses the timers (PAD-1022)

Every Spike 2 framework offers the operator **ALLOW INACTIVITY TO PAUSE TIMERS** (`AD_INACTIVE_TIMER`, 0..1, on by
default), and the titles honour it in their own timer code: a mode's clock stops when nobody has scored for 372
ticks (6 s) and runs on at the next score (TMNT 1.59 0xadf70, Godzilla 1.16 0x622e8: the adjustment, then a framework
timer the title re-arms at every score). Guardians of the Galaxy 1.15 (Pro and LE) shows the adjustment and never
reads it; nothing else of the 53 latest builds is like it (each other title that shows it reads it once, Munsters
through a wrapper). There is nothing for a mode to call: the runtime arms it whenever the port names the clocks, and
the Modes tab's **Inactivity pauses timers** puts `idle.cfg` beside the runtime so a card with no modes carries it:

    idle on
    only             the card has no modes: the runtime arms this and nothing else (scores stay on Insider Connected)

Guardians' clocks are of two kinds:

- **The song clocks.** A mission's clock (the shared timer process: Pod Chase, Escape Kyln, Knowhere, Quill's Quest,
  Yaka Arrow, Sanctuary, Sibling Rivalry, Antiquities Shop) is its song: the end marker less where the song is, in
  samples. Where the song is comes from a table, by player and song, that the game's song tracker writes each frame
  from the voice. The tracker is wrapped and writes a held position instead: it moves with the song while the player
  is active and stands while they are not, so the song plays on and the clock holds. A song that runs out under a
  hold and comes round again keeps counting from the held position (on Yaka Arrow's 54 s song a 30 s hold first gave
  the clock its full 54 s back). Any other break in the song's play (another song, another player, a jump) starts
  again from the voice, since the game starts a song from where the table says it is. The ball's song is picked at
  the plunge; a mission whose song is not the one playing counts its seconds by itself.
- **The check.** Headphone Hurryup and the value hurry-ups wait while the game's shared "are the timers paused" check
  says so (ball off the playfield, a show in process group 0x88..0xb8, pause process 0x83). It is wrapped to answer
  paused while the player is inactive. Its second word is a `bl`, which the wrap's trampoline calls itself (a bl moved
  into the trampoline would miss its target). Double Scoring calls the check and drops the answer; Super Scoring and
  the Groot lock never ask: those run on, as Stern made them.

Port lines (one set per build):

    site  timers_paused   the shared check (wrapped): nonzero = paused
    site  song_track      the song tracker (wrapped)
    data  song_positions  the table: u32 [song * 4 + player - 1]
    value song_now_at     the tracker's words, this far past the table (0x160): [0] the song (1..20), [2] where
                          the voice is, [3] where it was (an offset: the code names them too seldom to place)
    value inactive_adj    AD_INACTIVE_TIMER's id (175), read at each check: the operator may change it
    value inactive_ms     (optional) the quiet time, 6000

plus `adjustment`, `score_add` and `cur_player`. `idle_test_mode.c` is the rig instrument: it starts the mission
whose song is playing and logs its clock each second.

## Phone Wi-Fi QR codes (PAD-1894)

Stern's game joins Wi-Fi from a scanned QR code (Stern Insider Connected Setup > Scan WiFi QR Code), but reads only
Stern's own layout: fields split on `;`, the network name in `S:<name>` and the password in `P:<password>`. A phone's
share code is `WIFI:S:<name>;T:WPA;P:<password>;H:false;;` (Android puts `S:` first, other phones `T:`), with
`\ ; , : "` escaped by a backslash. Stern's parser misses Android's name (its first field is `WIFI:S:<name>`) and
keeps the backslashes of an escaped password.

    site  wifi_qr_store <addr> <w0> <w1>   the framework's store of a scanned text (bytes, length, in the menu);
                                           read off each build by portwifi.py (generated: not in a recipe's hash)

The runtime wraps the store (`hook_wrap_at(..., 0)`: it opens `cmp r2, #0`, not a push). A text that opens `WIFI:`
(any case) is handed on as `S:<name>;P:<password>;`, unescaped and unquoted; anything else goes on as it came, and so
does a phone's code whose name or password has a `;` of its own (Stern's layout cannot say it). It arms whenever the
port names the site, before the score gate (it scores nothing). The Play options tab's tick puts `wifiqr.cfg` beside
the runtime (`wifiqr on`, and `only` on a card with no modes). A shipped port of an older build gets the line from
the card's own program when the card is written (`mode_write.with_wifi_qr`); a derived port from port_derive.

Proven on the emulator (Godzilla Pro 1.16): the Android code above, scanned in the operator menu, kept by the game as
`TS:Home Net;P:secret123;`; Stern's own `REG:T:WPA;S:..;P:..;` kept as it came.

**Spike 3 (PAD-2143).** The same store in the 64-bit program: `store(x0 = bytes, w1 = length (u16), w2 bit 0 = in the
menu)`, opening `tbz w2, #0` to a `mov wN, #'X'` with `mov wN, #'T'` after it, and assigning the std::string whose
address the parser's caller passes in `x1`. portwifi.lines_a64 finds it from the parser (the one function using
`REG:T:WPA`) and that string: one store on every Spike 3 build in the library. It opens with `adrp`, which
hook_a64.h's `hook_wrap_at` moves. The runtime reads only the length's 16 bits and bit 0 of the menu flag there (the
rest of those registers is whatever the caller left). On `/games/pad/padmode/` beside mode64.so, `wifiqr.cfg` is read
as on Spike 2; spike3_modes.wifi_wanted puts it on the card. A title with no Spike 3 port (AC/DC Remastered) cannot
have it: no runtime reaches its game. Proven on the Spike 3 emulator (Pokemon LE 0.88, Walking Dead Remastered LE
0.92): a phone's code handed to the wrapped store is kept in Stern's layout.

## The Insider Connected notice (PAD-2389)

A card on which some games (or, with added Pokemon, all of them) stay off Insider Connected says so on the power-up
splash, and says why. A Write (and the emulator's
staging) puts `icnotice.cfg` and its font, `icnotice.padgfx`, beside the runtime:

    only                          a card with nothing else for the runtime (Offline Insider alone)
    award 0x........              the game's achievement award, refused in a held game (PAD-2422)
    gfx icnotice.padgfx           the font
    <when> title|text|why <words> one line on the glass, already wrapped to the panel

`<when>` names the case the line is for: `every` (every game is held back: added Pokemon), `game` (only games
with our modes, co-op or teams are) and `offline` (Offline Insider answers the game). The card carries each one it could
need; `icn_pick` reads the live score gate at the first tick and picks one, or none. So a card whose gate never went in shows nothing. The panel comes off after 15 seconds, at Start, when a game starts, or when
another screen is drawn. `mode.log` says which case it was (`insider notice: ...`).

The words are `core/ic_notice.py`'s, the files `plugins/stern/ic_notice.py`'s. Spike 3 reads the same two files from
`/games/pad/padmode/`.

## Prolonged Competition (PAD-1041)

Venom and Dungeons & Dragons offer **COMPETITION GAME PLAY UNTIL POWERED OFF** on their start menu (CHOOSE YOUR MODE OF
PLAY, both flipper buttons held in attract): picked once, every game is a Competition game until the machine is
switched off. Every other Spike 2 build has only the one-game **COMPETITION** entry, and on every latest build that
entry sets `FG_PLAYER_COMPETITION_MODE_ACTIVE` (17) and nothing else. The runtime gives those games the prolonged one;
there is nothing for a mode to call. The Modes tab's **Prolonged Competition** puts `comp.cfg` beside the runtime:

    comp on
    flag 17            FG_PLAYER_COMPETITION_MODE_ACTIVE, read off the card's own flag names
    caption 1919       the menu's COMPETITION caption (the message after CHOOSE YOUR MODE OF PLAY's)
    caption_end 1914   the menu's STANDARD caption
    only               the card has no modes: armed with nothing else (scores stay on Insider Connected)

- The entry is appended through the challenges' start-menu lines (`site challenge_menu`, `site challenge_menu_pick`,
  `value challenge_menu_list_at` / `_count_at` or `_count_reg` / `_cap` / `_entry` and the layout values): COMPETITION
  over `UNTIL POWERED OFF`, and once it is on, STANDARD over `ENDS PROLONGED COMPETITION`. Its kind is 0x200 until the
  pick, which plays it as Standard (kind 0: r3 on the kind-jump menus, the entry itself where the port says
  `challenge_menu_pick_back`).
- PAD-1327, on a Spike 3 card (Star Wars ELG 1.10): the entry's name is a whole pointer (8 bytes at `_name_at`), the
  count is in a callee-saved register (`value challenge_menu_count_reg 22`: the 64-bit hook_full hands x19..x28 by
  their numbers, writable) and the kind at the pick is in the register `value challenge_menu_pick_reg` names (1 there;
  3 when a port says nothing).
- The next `game_start` on the event bus (`site hook_dispatch`) turns it on or off. While on, the flag is set at every
  game's start, before the game's handlers, and again at a `ball_start` that finds it clear; turned off, it is cleared
  at that game's start. It is the runtime's memory only: switching the machine off ends it.
- The log says each game: `prolonged competition: game 2 plays as Competition (flag 17 was 0)` - the game itself
  starts every game after the first with the flag clear - and `game 2 over (flag 17 is 1; prolonged on)`.
- The menus of game-mode table INDICES (Godzilla, Jaws, John Wick, Metallica, King Kong, X-Men) take it through `site
  comp_menu_frame` (hook_full; `value comp_menu_frame_list_at` / `_count_at` / `_count_last` / `_cap` / `_cursor_reg`
  / `_buttons_reg`, `comp_menu_index` / `_index_msg` / `comp_menu_end_index` / `_end_msg`): Competition's index again
  (Standard's once on), its name message lettered UNTIL POWERED OFF from the frame the cursor arrives on. Bond 60th's
  menu object takes it through `site comp_menu_obj_built` / `comp_menu_obj_pick` / `comp_menu_obj_add_fn` and
  `value comp_menu_obj_*`: the game's own add called once more with Competition's kind and flag and our name.
  `prolonged_comp.frame_lines` writes the index-menu lines from a program.

Proven (emulator, Deadpool Pro 1.16): picked, two Competition games, picked again, off; the sweep over the latest builds
is in docs/plans/pad1041_prolonged_comp.md.

## The score feed (PAD-1204)

C0untDeM0net (Pinside): "a high score display external from the games running on a TV ... capture the end game scores
and user info if logged in, then push them to an external server separate from IC". Nothing for a mode to call: the
Play options tab's **Score feed** puts `scorefeed.cfg` beside the runtime (`plugins/stern/score_feed.py`), and at the end of
each game the runtime posts one JSON object to the owner's server:

    {"source":"PAD score feed","game":"Godzilla LE 1.16","port":"godzilla_le 1.16","game_number":1,
     "time":1794510083,"players":2,"scores":[1657980,1657980],
     "insider":["11111111-2222-3333-4444-555555555555","aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"]}

`game` is the `title` line (the app's name for the card), `port` the port's own game and version, `game_number` the
games reported since boot, `time` the machine's clock in Unix seconds (null below 2017: never set), `scores` each
player's final score (`pm_score`, 64- or 32-bit), and `insider` each player's Insider Connected user id, the 16 bytes
at the user manager's table + 20p + 4 (co-op's `users` line, PAD-1108; first table, then the second), in memory
order as 8-4-4-4-12 hex, null for a player not logged in. The players are the most `pm_player()` seen up while
`pm_in_game()` in that game.

PAD-2827 (Jim-Beam): reports and live events carry `"names"` too, one per player, player 1 first: the name typed on
PAD's phone page, else a logged-in player's Insider initials, `""` for neither; left out when nobody has one. The
initials are in the game's memory from the login on. The user manager starts with a vector of pointers to its users'
records; a record starts with the 16-byte id and has the initials' string at the offset scorefeed.cfg's `initials` line
names (`coop_play.insider_initials`: Spike 2 0x40, or 0x3c on older builds; Spike 3 0xb0). `feed_name` reads them once
a second at most, every address checked. They never reach the turn banner or the voice. Without the line, the reports
carry ids and typed names alone.

PAD-1344 (C0untDeM0net: the mini games started from the game selection menu, like "The Shark Is Broken" on Jaws,
were indistinguishable from standard games): after `game_number` come `"game_type"` - what the start menu (CHOOSE
YOUR MODE OF PLAY) made the game: `"standard"`, or `"challenge"`, `"competition"`, `"tournament"`, `"head_to_head"`,
`"team"`, `"cooperation"` (each game offers its own few; null when the runtime cannot read the game's flags) - and
`"challenge"`, the challenge's name (the port's `text challenge_name_<n>`, or the name of a mode of ours that took the
pick; null otherwise). Each type is the game flag its menu entry sets (Jaws LE 1.02: TOURNAMENT_MODE_ON_START 16,
COMPETITION_MODE 17, CHALLENGE_MODE 18, COOP_MODE 19, TEAM_2P 22, TEAM_3P 23), named in scorefeed.cfg's `type` lines
(`score_feed.type_lines`, off the card's flag names, the strongest first). The tick reads them four times a second
while the game runs (`feed_type_sample`); a challenge game (its flag, the port's `value challenge_on_flag`, or a pick
a mode of ours took) outranks every other, and which challenge is the Challenge list's own reading
(`challenge_picked`: the challenge's flag, or the GamePlayModes index on Jaws, John Wick, Metallica...). A type seen
once is kept for that game, or raised: the runtime clears a pick it hands to a mode, and a game may clear its flags
before its end. A TIMED GAME (PAD-2778, `timed_game.h`) is `"timed"`, which outranks every flag, and the report and each
live event of it then carry `"minutes"`, the minutes each player had; any other game has no `minutes` key. mode.log says
`score feed: this game is a challenge game: The Shark Is Broken` when it learns it.

    feed http://192.168.1.50:8080/scores   where to post: http://, an IPv4 address, a port, a path (the app refuses
                                           https, a name, 127.x and 0.0.0.0)
    title Godzilla Premium/LE 1.16         the report's game
    users 0x007bf878 0x160 0x164           the logins' tables (coop_play.insider_users), when the finder sees them
    type 18 challenge                      PAD-1344: a start-menu game type's flag id and the report's name, one
    type 17 competition                    line each (up to 8), the strongest first
    only                                   the card has no modes: armed before the score gate with nothing else

**When a game has ended.** The tick keeps the scores and logins when `pm_in_game()` falls with players known. A port
that names `game_over` (58 of 70) sends at that event, re-reading the scores and keeping any login the game cleared
since the fall; the fall alone is never a game's end there (James Bond's `in_game` also falls at each multiball's
end). A port without it (Elvira 3, D&D, King Kong, TMNT Pro: 12 of 70) sends once play has stayed stopped
`FEED_QUIET_MS` (30 s) with no new ball. On either, a ball start that finds a score below the one kept is the next
game (the game zeroes them) and the kept report goes then; a ball start with every score kept or higher is the same
game going on, and the kept report is dropped. A game reset with Start held mid-game is never reported.

**How it is sent: never waiting.** Rules 1 and 2 hold for the runtime too (`build_mode.sh` refuses `pthread_*`,
sleeping, `poll` and `select`), so the send is a state machine stepped once a tick on the game's tick: a
`SOCK_NONBLOCK` socket whose `connect` is asked again each tick until `EISCONN` (or an error), the request sent with
`MSG_NOSIGNAL | MSG_DONTWAIT` as the socket takes it, the answer's status line read as it comes; 5 s for each, then
up to 3 tries 10 s apart, then the report is dropped. 8 reports wait at most. A name lookup would block, hence the IP
address. `socket`, `connect`, `send` and `__errno_location` are weak: a game process without them logs `score feed:
off - the game's process has no network calls`. The game's scoring is never touched, so it arms before the score
gate; on a card of only this, Insider Connected is left as it was.

mode.log:

    score feed: armed - each game's final scores and Insider logins are posted to http://127.0.0.1:18208/pinball/scores
      (at the game's game_over; bus 0x4d game, 0x25 ball, game_over) (scorefeed.cfg: only)
    score feed: game 1 over (the game's game_over) - 2 player(s): 1657980 1657980 0 0, logged in 1100
    score feed: game 1 posted to http://127.0.0.1:18208/pinball/scores (HTTP 200): {...}
    score feed: game 2 not taken on try 1 of 3 - the server refused the connection (nothing listens on that port)
    score feed: game 2 DROPPED after 3 tries

**Proof** (emulator, rig kit `C:\tmp\PAD-1204\rig`: `feed.sh` builds the runtime, installs it with `scorefeed.cfg`
and the port, and runs `feedlisten.py`, a stand-in server on 127.0.0.1; the rig shares the distro's network).
Godzilla LE 1.16, 1 ball a game, ball save off: game 1, two players with marker logins planted in both tables
(`loginpoke.py`), posted at its game_over (HTTP 200): players 2, scores 1,657,980 and 1,657,980 as the game's own score
panel showed them, both marker ids in player order; game 2 with the server down: refused, refused, refused 10 s
apart, dropped, and the machine played on; game 3, server back: posted as game_number 3.
Elvira 3 1.13 (its port names no game_over), one player, three balls: after the last drain nothing was pressed, and 30 s later `game 1 over (play stopped with no new ball)` posted 2,269,300, the score the game's own end-of-game screen showed; one report, none between balls. An earlier run whose job pressed Start inside the 30 s sent the finished game's 500,100 at the next game's first ball (`the next game started`).

### Room lights (PAD-2465)

The Network tab's **Room lights** page puts these lines in `scorefeed.cfg`, and they work with no `feed` line. The
machine tells the lights itself (`room_lights.h`), at most 4 of them:

    light <n> <wled|post> http://<a.b.c.d>[:port]/<path>
    look <n> <over|playing|multiball|jackpot|tilt|save|normal> <ms> <JSON>
    jackpot audit <id> [<id> ...]
    jackpot text [!]

A `wled` light is read before the game's first look and put back from that at the end. A `post` light (Home Assistant's
webhook) is told to remember itself. Nothing is queued: each tick asks what a light should show now, so a lost post
never leaves a room dark. One non-blocking socket per light, one step a tick.

**A jackpot** is on no game's event bus. The build writes the ids of the game's own audits that count one (their names
hold JACKPOT), and for a game with none it follows the words on the screen (`rl_jackpot_words`: "JACKPOT!" with
`text !`, a line ending in JACKPOT with `text`; "JACKPOT +100,000" is a growing jackpot, not one scored). Sword of Rage
has neither. The live feed sends the same moment as `jackpot`.

The other makers' games read the same lines (PAD-2529), with `jackpot sound <name>` for a game whose jackpots are known
by its own sounds: `docs/plans/room_lights.md`.

### Live events during a game (PAD-1575)

David (idea 9): "a live event feed for streaming ... score, ball and mode events over the network to an OBS overlay or
a second screen". The Network tab's **Also during the game** (under the Score feed's address, off by default) adds a
`live` line to `scorefeed.cfg`, and with it the runtime posts, besides each game's report, one small JSON object for
each thing that happens while a game is played, to the same address:

    {"source":"PAD score feed","event":"ball_start","seq":12,"game":"Godzilla Premium/LE 1.16","game_number":3,
     "ms":81234,"time":1794326400,"players":2,"player":2,"ball":1,"scores":[123450,0]}

| event | when |
|---|---|
| `game_start` | the bus's game_start |
| `ball_start` | the bus's ball_start (after a `player_change` when the player up changed) |
| `player_change` | the player-up byte changed in a game |
| `score` | a score changed: at most twice a second (LIVE_SCORE_MS), while scores change; and at once as a player joins |
| `mode_start` / `mode_end` | with `mode` (its name) and `kind`: `card` a mode of the card's own (the base and its layers, looked at ten times a second), `game` one of the game's own modes where the runtime follows their starts (`block_name_<n>`: a card with modes), `multiball` / `bonus` the port's events of those names, on the bus or a site (Godzilla's `mball_start`: through the runtime's event counters, events_arm, armed for this on a card of only the feed) |
| `mode_result` | how a run of a mode of the card's own went, just before its `mode_end`: `mode`, `kind` `card`, `won` (true or false), `points` (what that run scored), and `player` is whose run it was. Sent wherever the mode calls `pm_board_result` (PAD-2718); a mode that is the whole game sends one for each player who played it |
| `duel` | PAD-2725: a duel (PAD-2600) began, one of its two games ended, its result is known, or a machine left it; and the rival's new score, at most once a second, when no other event carried it. After `game_end` it still has the ended game's number and scores |
| `tilt` | the port's tilt event |
| `ball_end` | the bus's ball_end |
| `game_end` | a game's report is queued: its final scores and number, just before the report itself |

Every event carries the whole state - players, the player up, that player's ball, every score - so an overlay needs
only the latest. `seq` counts events since boot (a gap: some were dropped); `game_number` is the number the game's
report will carry; `ms` the runtime's clock. The players and ball are the game's own bytes when `scorefeed.cfg` has
`players <player> <count>` (the app writes it off co-op's finder, `portcoop.player_change`: the framework's player-up
byte, the ball in play next to it, and the count of players, so a player added with Start shows at once); without it
they are counted (the most players seen up, the ball starts of each player).

While a game is in a duel every event also has the duel as this machine knows it (PAD-2725, `duel_json_of`), so one
machine with a score feed is enough to show both:

    "duel":{"id":"00c0ffee00c0ffee","game":8,"name":"GARAGE","score":123450,"ball":2,"over":false,"state":"on",
            "rival":{"id":"0badcafe0badcafe","game":3,"name":"DEN","score":98000,"ball":2,"over":false}}

`state` is `on`, `over` (my game is done, the rival's goes on), `won`, `lost`, `tied`, `left` (the rival went) or `quit`
(this machine did). The ids are new at every boot, and `game` counts the duel's games, so id and game name one game.
The names are as the two cards have them: empty, or the same twice, when nobody named them.

It never holds the game: its own non-blocking socket, stepped once a tick after the report's own work (so a game's
end goes out before the next game's start), 1.5 s for each part of a post, and no second try. An event the server
does not take is dropped and the next ones wait 5 s; 24 wait at most (the oldest go first), and a score update
waiting is replaced by the next instead of queueing behind it. mode.log:

    score feed: live - while a game is played its events are posted too (bus 0x4d game, 0x25 ball, a ball end, ...)
    score feed: live - the players and each ball read off the game's own bytes
    score feed: live - from the port's site events: multiball start multiball end
    score feed: live - the first event was taken (HTTP 204)
    score feed: live - an event was not taken (the server refused the connection): dropped, as the next ones are ...
    score feed: live - the server takes them again (HTTP 204); 3 event(s) dropped meanwhile
    score feed: live - game 1: 61 event(s) posted, 0 dropped; the live work on 21750 ticks: 4 us a tick on average,
      at most 921 us, 0 tick(s) over 1 ms (two clock reads back to back took up to 34 us: the host's own pauses)

**The players' names (PAD-2467).** Every live event carries the header `X-PAD-Names: 1`. PAD's own server (the app's
phone page, or a league night) answers with the names typed there; any other server answers 204, or anything without
them, and nothing changes. The answer is one line of JSON, headers and all under 1536 bytes:

    {"rev":7,"names":["Ann","Zoë"],"show":["Ann","Zoë"],"voice":"/names/voice/7/"}

A card with Handicap per player also sends `X-PAD-Levels: 1`, and the answer then has `"levels":[2,-2]`, one per name
from -3 to 3, but only when some level isn't 0 (PAD-2655). `rev` covers the levels then. In every other case the answer
is the same bytes as before.

`rev` changes whenever a name does. `show` is each name in the letters the card's font has ("" when it has none of
them: the banner then says only PLAYER 2). `voice` comes once the computer has spoken the names: `GET` that path with
the player's number after it answers a WAV (16-bit mono, 22,050 Hz, 3 s at most), or 404 for a player without one.
At each turn the runtime shows the name over the game's picture for 3.5 s, and mixes the WAV into what the game writes
to its sound card, with the game's own sound at 45% meanwhile. Player 1's waits for the answer to `game_start`, 4 s at
most; when that post fails the names are forgotten, since they may be the last game's. Events and reports carry
`"names":[...]` while names are held (and a logged-in player's Insider initials where none is typed, PAD-2827). A card with the live feed has `captions.padgfx` for the letters; without it
the names are only spoken. mode.log's lines begin `names:`. Tests: `tests/test_pad2467_names_runtime.py`.

The sample overlay (`examples/score_feed_overlay/`: `overlay_server.py`, standard-library Python, takes the posts and
serves `overlay.html`, a transparent page for an OBS Browser source that reads its `/state` four times a second) is
what the Network tab's **Save the sample overlay...** copies out. Tests: `tests/test_pad1575_live_feed.py`. It is for a
server of your own: the app's **TV and stream** page (PAD-2608, `core/live_pages.py`) serves a ready scoreboard and
overlay from the same posts.

**Proof** (emulator, Godzilla LE 1.16, real speed, hidden and muted; the stub server is the sample overlay server on
127.0.0.1): a card of the runtime with two rig instruments (a mode of ours started by a trigger file, the game's own
Battle vs Ebirah started and stopped through its rules) and `scorefeed.cfg` with `live` and `players 0x00713b94
0x007d116c`. Game 1, two players (the second added with Start in ball 1: `players` 2 from the next event on), each
ball tilted and drained: 61 live events in order - game_start, ball_start p1 b1, the card mode and the battle's
mode_start / mode_end, then for each ball tilt, ball_end naming the player and ball that ended, player_change,
ball_start - then game_end with 5,273,940 and 23,940, and the game's own report after it; score updates never closer
than 1000 ms. Game 2, one player, the server stopped for 20 s mid-game: one refusal said, 3 events dropped (seq
67 -> 71), the server taken again, the game played on, its game_end and report posted. The live work: 4 us a tick on
average over 21,750 ticks, at most 921 us, none over 1 ms (game 2, with the outage: 7 us, one tick of 3.9 ms).

## Mode boards (PAD-2293)

Owners who share a mode can rank their machines' best runs of it on a server one of them keeps
(`docs/plans/mode_boards.md` has the design and the message). The Network tab's **Mode boards** card writes a `board`
line to `scorefeed.cfg`; a mode file and a blocks mode need nothing more. A mode in C hands each run over as it ends:

    pm_board_result("KAIJU RUSH", player, points, won, seconds);   /* player 1 up; 1 kept, 0 not */

The name is the mode's own, as the app lists it. Each game's best run of each player is posted at the game's end, signed
with the machine's key. A player with a handicap, a changed GAME DIFFICULTY, and a co-op or teams game are refused.
mode.log's lines start with `mode boards:`.

A board can be a challenge of the week (PAD-2604): its modes take turns, a week each, from Monday. The start menu offers
the week's mode and hides the set's others, so each has to be a challenge of its own (`pm_challenge_add`). A mode needs
nothing else for it. mode.log's lines start with `weekly challenge:`.

## Online co-op (PAD-1479)

Captain Gordon (Discord): "A peer to peer mode for spike 2 co op mode, where asynchronous gameplay effects a shared
target like a high score" - machines in different places, teams (Team Godzilla against Team King Ghidorah, taking over
cities as their scores pass the targets), a Pokemon island that fills up with every Pokemon rescued. It rides on the
score feed above: the Network tab's **Online co-op** points the card's feed at the campaign's server and adds four lines
to `scorefeed.cfg`:

    online Kaiju War                  the campaign the machine plays in
    team Team Godzilla                its team in it
    machine Dave's Godzilla LE        its own name
    key monster-island                the campaign's join key (when the server asks for one)

and each game's report then carries them, and the game's online COUNTS, after `insider`:

    ...,"insider":[null],"campaign":"Kaiju War","team":"Team Godzilla","machine":"Dave's Godzilla LE",
    "key":"monster-island","counts":{"cities_saved":2,"kaiju_hits":14}}

A count is a number a mode of yours adds to through the game - up to 8 names a game, each letters, digits and `_ - .`
(up to 23): `pm_online_add(name, n)` from C, a blocks mode's **Add to online count**, or a mode file's `online` lines
(the Modes tab's Scoring page, **Online co-op counts**):

    online start <count> <n>            as the mode starts
    online shot <count> <n> <mask>      on every hit of <mask> while it runs
    online won <count> <n>              as it ends won: its end shot made, or its clock run out when it has none
    online end <count> <n>              as it ends, however it ends

`pm_online_count(name)` is this game's count so far; `pm_online()` is 1 when the card plays in a campaign. The counts
start from nothing at each game's start and are counted only while a game is played (and only with the score feed or
online co-op on: a card with neither counts nothing). A card whose modes count but which plays in no campaign still
sends `counts` on its score feed.

**The server** (`python -m pinball_decryptor.online_coop_server --campaign campaign.json`) adds every machine's games
up per team: the campaign's goal is each game's score (a co-op game's team score once, every player's otherwise) or one
named count, and the teams race for one region at a time - the first whose progress reaches the region's target takes
it, and every team starts again on the next. It answers 200 for a game counted, 202 for one it takes without counting
(a resend), 400 / 403 for what it refuses (another campaign, a wrong join key, a team the campaign has not), serves
its page, `map.png` and `state.json`, and posts the map to a Discord webhook as regions fall. The **vanilla** campaign
needs nothing designed: one team, every game's score, five rising goals - one shared high score for every machine.
The campaign file (the Network tab's **Save campaign file**) is what the server runs and what the other machines'
owners load (**Load campaign file**) to join it. The machines post plain http:// to an IPv4 address and look no names
up, so the server needs a fixed public IPv4 address (a small cloud server, or a home computer with the port forwarded).

## Records of your own on the high scores (PAD-1280)

The Modes tab's **High scores…** keeps the project's records (`plugins/stern/mode_records.py`, the project sidecar's
`mode_records`): each a name (the title its champion shows under), a description (the app's note), the mode it counts
during (the whole game, one of the game's own modes - multiballs too, every mode the stock scanner reads off a C++
title's program - or a mode of the project's), what it counts (points, or the shots and goals ticked: the game's own
audits and champion counts) and, in a mode, each player's best single play or the whole game's total. Write puts
`records.cfg` beside the runtime (a whole install, as co-op play: the score gate is armed with it; a champion's challenge alone holds no game back):

    rec <n> <points|count> <run|game> <-|g<id>:0x<object>|own> <-|a<id>,c<cat>,...> <NAME>
    own <n> <the mode's name>

- **Counting.** On the game's tick, the player up's score rise (points) or champion counts' rise (`c<cat>`: the
  category's value getter, `data challenge_scores_table` + 36 x cat + 4) is the record's while its mode ran for that
  player at the last tick; the game's audit add (`site audit_add`, hooked) adds the audits named (`a<id>`) the same
  way. A game's mode runs while its object's ACTIVE virtual says so (`value mode_slot_active`, else
  `stock_slot_active`, else read off `site stock_any_running`); a mode of the card's while it is the mode running.
  A play ends when its mode is seen stopped while that player is up; a new game forgets every count.
- **Filing.** At the game's end, after the game's own high scores, the end-of-game function (`site
  challenge_scores`) runs once more for each record a player beat: `value challenge_scores_cat`'s first entry points
  at the record (`/dump/pad_challenge_scores`, under `RECORD:<NAME>`), titled with its name, the category's value
  getter answering the record's values, its list that one entry, the gate (`site challenge_scores_gate`) letting only
  it through, and no credit awarded. The player enters their initials in the game's own look; the game's own records
  are neither read nor written.
- **Shown.** The attract mode shows each record with a champion after the game's own champion pages (with the
  modes' challenge champions, PAD-660/663), unless the Attract tab's Champions tick is off.
- mode.log: `records: <NAME> - player 1 <n>, ...` at each game's end, then `... beats ...: the game's initials entry`
  or `... record stands`.

## Saved progress: what a mode keeps between games (PAD-1402)

A mode's variables last a ball, a mode or a game, `pm_read_file` only reads, and a record (above) is a high-score
entry no mode can read back. Saved progress is the place for what must outlive the game and the power-off: a Story
mode's chapter, New Game Plus, a character unlocked for good. The runtime keeps a small store of numbers by name
(`pad_mode_runtime.c` "SAVED PROGRESS") on the card's data partition, beside the challenge scores:

    long long pm_saved_get(const char *key, unsigned player, long long dflt);   /* the value, or dflt */
    int       pm_saved_put(const char *key, unsigned player, long long value);  /* 1 kept */
    unsigned  pm_saved_stamp(unsigned player);   /* changes when player's owner does, or the store is cleared */

- **Whose.** Player 0 is the machine's: one value for everyone. Players 1-4 are that player's: their Stern Insider
  Connected login while they are logged in (the 16-byte user id the game keeps per player, read where co-op reads it:
  `coop_play.insider_users`), else the game's player slot. So a logged-in player's story follows them to whatever
  player number they start as; a guest's belongs to the slot. Read your values again whenever `pm_saved_stamp(p)`
  changes (a login, a logout, a clear).
- **Keys** are letters, digits and `_ . : -`, up to 47. Values are `long long`.
- **The file**: `/dump/pad_saved_progress`, one `<owner> <key> <value>` line each (owner `m`, `p1`..`p4` or
  `u<32 hex>`), 16 KB at most. A put changes memory; the file is written whole (a new file renamed over the old) about
  two seconds after a change, never on every change. A changed value moves to the end, and when the file would pass its
  size the lines at the front (the values longest unchanged) make room.
- **Clearing it**: the service menu's **SAVED PROGRESS** row (Custom Code page; `menu_settings.SAVED_PROGRESS`),
  `1 = Keep, 2 = Clear`. Whenever it reads Clear (for 5 s: a booting game's records may read a moment's value first)
  the runtime clears every value and puts the row back to Keep. Its default is Clear, so a factory reset (every row
  back to its default) clears the progress with the game's own settings, and so does the row's first boot.
  The Keep the runtime puts back is the game's memory only: the game stores its settings (`/data/nv/<title>/NVM`, a
  ring of numbered generations) only when it saves them - its menu on a change, Guided Setup's Save & Exit, a factory
  reset. Measured on X-Men LE 0.98: two games and a power cycle later the stored row still said Clear. So the store
  keeps a line of its own (`! row <stamp>`): the newest settings generation (number and a hash of its head) when the
  Keep was put back. A boot that reads Clear with that generation still the newest is the old Clear: not cleared
  again. A newer one means the game saved its settings since - with the Keep in them, unless it was a factory reset or
  the operator's Clear - so it clears. A boot that reads Keep, or a new generation saved while the row shows Keep,
  drops the line. On the shared MORE SETTINGS rows (PAD-1382) the value is the runtime's word, which a factory reset
  does not reach: there only the row clears it.
- **On a card** only when one of its modes uses it: the Write looks for `pm_saved_` in each mode's C (a blocks mode's
  is written from its blocks) and puts `saved.cfg` beside the runtime (`saved_progress.cfg_text`):

      on
      clear <the SAVED PROGRESS row's value: an address, or MSET_BASE + 4k on the shared rows>
      nvm /data/nv/<title>/NVM         where the game saves its settings' generations
      users <manager> <A> <B>          where the game keeps its players' Insider logins

  With the store off, `pm_saved_get` answers `dflt` and `pm_saved_put` does nothing (0).

**Use it or start over (PAD-2829).** Play options' "Ask about saved progress" (`plugins/stern/saved_question.py`, the
project's `saved_ask`) puts a small mode of the app's on the card, `saved_question.c`: the kit's flipper menu, YES / NO,
for each player who has something saved, at their first ball with the ball still in the lane. The launch takes the
answer shown (YES first); nobody answering for 15 s is YES. A player with nothing saved is not asked. A mode needs nothing for it:

- Until the answer, `pm_saved_get` answers the saved values, a put is held in memory, and the modes' `game_start` and
  `ball_start` events wait. The kit's menus wait too; one of your own asks `pm_start_busy()`.
- YES: the held puts are kept and everything goes on as ever.
- NO: that player starts over for this game. `pm_saved_get` answers `dflt` (then what this game puts),
  `pm_saved_stamp(p)` changes, and nothing they put is written: the store stays as it was, and the next game asks again.
- Player 0's values (`saved_all`) are everyone's: never asked about, never started over.
- A login with something saved during a ball is asked at that player's next ball. Co-op's own picks come first.

A mode can ask in its own look instead: call `pm_saved_ask(1)` every tick from the first (1 while the player up is to be
asked now), answer with `pm_saved_use(player, 1 or 0)`; `pm_saved_using(player)` is 1 used, 0 started over, 2 not
answered yet. mode.log has each step as `saved progress: ...`.

**Blocks**: a variable's reset **never: saved, each player's** (`"saved"`) or **never: saved, for everyone**
(`"saved_all"`) keeps it between games. It is read when the game starts (and again when a player logs in, or the
store is cleared) and each change is kept; a game's start, a ball's end and the mode's start never zero it. A shared
variable may be saved too (key `shared:<name>`: every mode naming it keeps the same value); a mode's own is
`<slug>:<name>`. New Game Plus is a Set block putting the chapter back to 0.

**Where a variable starts (PAD-2266)**: a blocks variable may give the number it starts at (`"start"`, 0 when it does
not), and every reset goes back to it. A shared variable is one number per player for every mode naming it, and so is
its start: the first mode loaded that gives one sets it, and a mode that gives none leaves it alone. A C mode that
shares a blocks variable declares both, with the name in lower case and `_` for anything but letters and digits:

    __attribute__((weak, visibility("hidden"))) long long pad_shared_drop_target_level[5];   /* by player, 1 to 4 */
    __attribute__((weak, visibility("hidden"))) long long pad_start_drop_target_level[2];    /* the start; 1 once given */

and puts `pad_start_drop_target_level[0]` back at its own resets, never 0.

## The operator's VIDEO MODES (PAD-1668)

A card that carries a video mode (a `modes/<slug>/video_mode.json` of the Video modes tab) gets **VIDEO MODES** in the
game's own service menu (`menu_settings.VIDEO_MODES`, beside CO-OP PLAY and HANDICAP; help line "Video modes: 0 = Off,
1 = Short, 2 = Normal, 3 = Long"), Normal to start with. A mode reads it with

    int pm_video_modes(void);   /* 0 Off, 1 Short, 2 Normal, 3 Long; 2 when the card has no such setting */

read from the row each call, so an operator's change counts at once. The Write puts `videomodes.cfg` beside the
runtime (`video_modes_setting.cfg_text`: `setting <the row's value: an address, or MSET_BASE + 4k on the shared
rows>`); without it (no video mode, no spare row left) or with a value that is not mapped, the answer is 2.

Proof (emulator, X-Men LE and Pro 0.98; `docs/plans/pad1402_saved_progress.md`): a 2-player game and a 1-player game
counted each player's balls and everyone's total on from the store, power cycles kept them, and a factory reset (the
title's NVRAM wiped) put the row back at Clear: the runtime cleared the store and the next game counted from 1. A
power cut before the game had saved its settings after such a clear booted on the same Clear: not cleared again.

## Expression light shows (PAD-1040)

BEN (Led Zeppelin): "if songs are swapped out, the expression lighting is no longer in sync with the replaced audio
track". The cabinet's **expression lights** are the blades down its sides (`EXPRESSIVE LIGHTING L 1`..`R 96`: Led
Zeppelin, Rush, Foo Fighters LE, John Wick, King Kong, Metallica) and the backbox speaker lights (`SPEAKER 1`..`23`,
nearly every title; Batman 66's `LEFT` / `RIGHT SPEAKER n`). They are lights of the game's own light table, so the
mode's lamp layer holds them exactly as it holds an insert: on Led Zeppelin LE 1.22 the game's own cabinet show plays
under them until they are handed back. Led Zeppelin's `ExpressionLights` picks its show by the sound it plays, which is
why a replaced song plays under the old song's show.

**The port** names them on `cablamp` lines (`lamp_map.py --port` writes them after the `lamp` lines; the `lamp` lines
no longer list them, whatever picture a title draws them on):

    cablamp <R,G,B light ids> <u> <name>  # lamp N, I/O group G index I, at X,Y, blade L

`u` is the light's place along its strip, 0..999 (a blade from the bottom up, a speaker ring from the top round
clockwise); `X,Y` its place on the CABINET drawing, the same 0-300 x 0-600 a light show runs over (the left blade down
x 12, the right down x 288, from y 600 up to 140; the speaker ring centred at 150,70). The runtime keeps them after
the inserts (from index 256, up to 160): `pm_lamp_count` and every insert call still see only the inserts.

| To... | Call |
|---|---|
| list them | `pm_cab_count()`, `pm_cab_at(i)`, `pm_cab_xy(i, &x, &y)` |
| hold one solid (a show paints them all every tick) | `pm_cab_paint(i, rgb)` |
| hand them back | `pm_cab_release_all()`; `pm_lamp_release_all()` takes them with the inserts, `pm_lamp_release_inserts()` leaves them |
| run one of the card's shows by name, and stop it | `pm_cab_show(name)`, `pm_cab_show_stop()`; a mode file's `cab_show <name>` runs it while the mode runs |

**The card's shows** (`cabshow.cfg`, beside the runtime or in `/dump`; the app's Expression lights tab writes it):

    only                                       the card carries no modes: armed before the score gate, so a card
                                               of light shows alone stays on Insider Connected
    show <sound ids a,b,c> <loop 0|1> <name>   a show, started whenever the game's sound worker takes a request
                                               whose sound list names one of the ids (0: by name only)
    when <attract|game>                        PAD-2835: the show above (`show 0 ...`) plays in attract mode, or while a
                                               game is played: under every song's or mode's show, which it gives way to
                                               and comes back after. Several for one state take turns; loop 1 = it comes
                                               round again, 0 = once each time the state begins. A tilt, the match and
                                               the operator menu (value mode_mask_menu, 0x100 in the mode mask) are
                                               neither, so the menu's light tests have the lights to themselves
    blades <fx> <ms> <a> <b> <rate> <blend>    a step of the blades' lane (colours 0xRRGGBB)
    speakers <fx> <ms> <a> <b> <rate> <blend>  a step of the speaker lights' lane
    split <blades|speakers>                    this lane's right side has steps of its own (PAD-2675)
    blades_r / speakers_r <the same>           a step of the right side of a split lane (blades / speakers is then the left's)
    tiers speakers                             a Spike 3 cabinet's bottom speakers have steps of their own (PAD-2677)
    speakers_b / speakers_rb <the same>        a step of the bottom speakers, and with a split lane of the right bottom one
                                               (speakers / speakers_r is then the top ones')
    songs <table> <rows> <pixels>              PAD-1063: the game's own song shows (below)
    songreq <r,r,...>                          PAD-2643: the song request of each row of songs, for a table whose
                                               rows do not name theirs (Fallout; one show a song, 184 pixels a frame)
    songspk <p,p,p,p> <p,p,p,p> ...            speaker n's colour: the average of those blade pixels
    blades game <ms> <request> <set> <from> <blend>   a step that plays the game's own show of that song request
                                               (set 0 ORIGINAL, 1 REMIX) from <from> ms into it

    song <g> <sid>[,<sid>...]                  PAD-2637: song g, one that plays files of the owner's too
    file <g> <show|-1> <mode> key <16 hex>     a recording song g plays (in music mode <mode>, 0 any), by its record's
                                               key, and the show (from 0) that plays with it; -1 = the song's own show
    file <g> <show|-1> <mode> sid <id>         the same for a file in a sound bank, by its sound id

Up to 128 shows (32 before PAD-2637), 128 steps a lane, 8 sound ids a show. A lane with no steps leaves its lights to the game, one whose
steps ran out holds them dark.

**A show for each added song (PAD-2637).** A song can play several files of the owner's: a music mode's, and the ones
it plays in turn or at random. They all start from the song's own requests, so the request alone does not say which one
plays. The runtime hears it where the choice is made: the record key the lookup takes after every swap, or the bank
sound id put into the request's list. `song` / `file` lines map those to shows, and the Write makes them off the same
`sounds.cfg` the card carries. A show only an added song uses is written `show 0 ...`, so no request starts it by
itself. A file with no show of its own plays the song's own show. A looped song that moves on to its next file
changes show with it. No name within 300 ms of the request: the show it had last time. A card with no such show has no
`song` / `file` lines and its file is what it was before.

**In step with the song, not a clock.** A show's time is where its song IS: the played-sample count of the voice of
the channel playing its request (voice `+12`, `+24` on Spike 3, `value sound_voice_played`, 44,100 a second; the channel and voice layout
is the framework's, the same on all 68 ports; measured on Led Zeppelin LE 1.22 and Rush LE 1.19). A re-used voice shows
its last sound's count for a tick or two, so the show takes the count once it has moved off its first reading and
advances with the game's clock; until then (and on a port without the channel lines) it runs on its own clock from the
request. So the lights hold while the song is held, start over when the game starts it over or loops it, and follow the
mixer's own cursor whatever the game does with the song; a song the game starts part-way would be followed from where
its voice starts (not yet seen on a machine of ours). No channel playing the request for 250 ms ends the show and the
lights are the game's again. The speaker lights are two rings, left and right (a title that numbers 1-23 with no side:
the first half round the left speaker), each counted from its top, and `alternate` swaps them. The patterns (the runtime's `CAB FX` slice, mirrored by the app's `cabfx.js` and held equal by
`tests/test_pad1040_cab_shows.py`): solid, fade_in, fade_out, crossfade, pulse, strobe, sweep_up, sweep_down,
fill_up, fill_down, chase_up, chase_down, bounce, center_out, center_in, alternate, rainbow, sparkle, fire, meter,
and `game` (PAD-1063: the game's own show, not the slice's arithmetic: SONG SHOWS' `cab_colour` paints it).
`rate` is a pattern's pace in ms; sparkle, fire and meter are a hash of the time and the light, so a show plays the
same every time.

**The game's own shows (PAD-1063).** Led Zeppelin (LE and Pro 1.22) and Rush (LE and Pro 1.19) keep a show for
each song IN the game program: `ExpressionLights` looks up the request a channel is playing in a table of rows
`{u16 request, u16 0, u32 period ms, u32 frames, u32 ORIGINAL frames, u32 REMIX frames}` (LZ LE 1.22: 20 rows at
0x56952c, two requests a song, 25 ms a frame; Rush: 25 rows) and paints frame `song position / period`, a frame being
an R,G,B byte triple for each blade pixel: `EXPRESSIVE LIGHTING n` shows pixel n - 1 (L 1-48, R 49-96). The speaker
lights have no frames of their own: speaker n is the average of four (speaker 12: eight) blade pixels. The two
pointers are zero in the file and a static initialiser fills them. The app's `cab_stock.py` finds the table by its
shape, runs that initialiser under unicorn, takes the frame size from the gaps between the arrays and the speaker
groups from the show's own code, and writes `songs` / `songspk`; the runtime (`cab_game_colour`) then reads the frames
out of the game's memory, every read checked against the process's maps, and a cabinet light finds its pixel by its
port name. The game dims its own show with its brightness settings (90% as shipped) before it lights the lamps; a
card's step plays the frames at their own values, as the other patterns. No other title of the 53 keeps such a table.
On Spike 3, AC/DC Remastered 0.87 (PAD-2150) and Fallout LE 0.82 / 0.83 (PAD-2643) keep theirs in 64-bit rows; Fallout
has one show a song, and its frames carry the outer strips and the speaker lights too.

Emulator-proven (Led Zeppelin LE 1.22, C:/tmp/PAD-1063/verify_game.py): three snapshots of the game's own show
during a game are its frames exactly at 90%, blades and speakers; a card's show on song request 70 stepping request
66 REMIX from 60 s (`blades game 300000 66 1 60000 0`, both lanes) painted that show's frame byte for byte at the
song's place in 202 of 330 snapshots, through the song held, stopped and played again (the rest: the probe's own log
stale after its last line, the song stopped and the lights the game's again, the jump's instant).

**Emulator-proven** (Led Zeppelin LE 1.22, padled node 2 / node 7, C:/tmp/PAD-1040/emu): a mode's `cab_show PROOF`
took all 96 blade pixels magenta and all 23 speaker lights cyan over the game's own show, then a green sweep up the
blades over dim blue with a red chase round the speakers, then a yellow fill rising from the bottom; after 10,000 ms
every light was the game's again and its own show came back.

In step with the song (C:/tmp/PAD-1040/probe/sync_probe.c, a show whose speakers change colour every second of its
song): the colour matched the song's second in every frame away from a second's edge while it played (73 of 79), while
the probe held the song's count for 3 s (25 of 25: the lights held), after it let go (16 of 16: the mixer's own cursor,
13 s, and the lights jumped to it), and from the replay on; the probe's stop handed the lights back 251 ms later.

### Cabinet lights your cabinet adds (PAD-1448)

Friday (Pinside): "add speaker light effects to stern games that don't have them ... stranger things or Munsters".
31 ports name no blades and no speaker lights (Stranger Things, Munsters, Mando, TMNT, Iron Maiden, Avengers,
Aerosmith, Beatles, Guardians, Sword of Rage, Bond 60th, Jurassic Park and Star Wars Home). Their node directory still
lists node 2, Cabinet Lights (520-8511-00, the board Stern's Expression Lighting kit and the game-driven speaker kits
hang off), as device group 1, with nothing on it: a fitted board is registered and never sent a light. A board at an
address the directory does not list is "UNEXPECTED NODE ADDRESS", so node 2 is the one an older cabinet can carry.

`addcab.cfg` (beside the runtime, or /dump on a rig; the Expression lights tab writes it with the shows):

    channels <n>                              the board's channels added, G R B a pixel (at most 360)
    fixture <channel> <u> <x> <y> <name>      a pixel: its first channel, its place on its strip and on the drawing

`addcab_arm` runs right after the port gate, in the constructor, before the game's static initialisers copy its light
and device counts out of read-only data. It checks the build against the port's `value addcab_lights` /
`addcab_devices`, copies the two tables with a light and device per channel appended (each a copy of the port's
`value addcab_clone` light, on group 1, its channel the index, a free `addcab_slot`), repoints `data addcab_light_tab` /
`addcab_dev_tab` and raises `data addcab_light_n` / `addcab_dev_n`. The game then configures node 2 channel by channel
and refreshes it itself, and each fixture is a cabinet light of the runtime's (CAB0 on, `pm_cab_*`, cabshow.cfg).
The port lines are each build's own (lampmap.added_cabinet_lines; addcab_map.py writes the shipped ports'; a derived
port drafts its own), never a recipe's. On a rig, run_game.sh answers node 2 when addcab.cfg is staged.

**Emulator-proven** (docs/plans/pad1448_added_cabinet_lights.md): on all 21 latest builds that take them, 23 added
speaker lights (Godzilla's layout) - 69 channel configs on node 2, and a show's red, green and blue on every pixel in
the game's own colour frames (cmd b6 / 96).

## Moving pictures (PAD-1655)

A mode can draw pictures of its own over the game's display, placed freely every frame: position, scale, turn,
alpha, tint and depth per quad, words in the card's own font, and a switch that covers the game's display. It is
the drawing half of a video mode (the video mode maker, PAD-1654). The calls are in `pad_mode.h` ("moving
pictures"); `gfx_test_mode.c` is a whole example.

```c
static int set, orb, font;
static void on_tick(void)
{
    if (!set) { set = pm_gfx_load("my_mode.padgfx"); orb = pm_gfx_picture(set, "orb"); font = pm_gfx_font(set, ""); }
    if (pm_gfx_begin()) {
        struct pm_quad q = { 0 };
        q.pic = orb; q.x = 680; q.y = 384; q.ax = q.ay = 0.5f; q.turn = pm_ms() / 10 % 360; q.alpha = 1;
        q.tint = PM_RGB(255, 128, 0);
        pm_gfx_quad(&q);
        pm_gfx_text(font, "HIT THE TARGET", 680, 40, 48, PM_ALIGN_CENTER, PM_RGB(255, 255, 255), 1, 1);
        pm_gfx_end();
    }
}
```

**The picture set** is one `.padgfx` file beside `mode.so` (or in `/dump` in the emulator), written by
`pinball_decryptor/plugins/stern/gfx_set.py`: PNGs (each named after its file), PAD's own placeholder shapes
(`--placeholder`), and a font - the card's own from an extract (`--card-font <extract>`, laid out by the same
rule the Scenes preview uses, so the letters are the game's) or a desktop one (`--ttf`). A picture is at most 2048
a side; many small ones go in one sheet, and a quad draws a part of it (`sx, sy, sw, sh`). A quad's anchor
(`ax, ay`, 0..1 inside that part, 0, 0 its top left) lands at `x, y` and it turns and scales about it; `blend`
`PM_GFX_ADD` adds its light (glows, sparks) where `PM_GFX_NORMAL` lays it over. This is the backend contract of the
video mode engine's draw list (docs/plans/video_mode_maker.md section 4): pictures are drawn premultiplied, a set
says whether it stores them so.

**Where it draws.** At the end of every frame the game builds, in its own `eglSwapBuffers` (the import slot is
found from the game program's relocations the first time a mode loads a set, so no port names a site for it). The
pictures go to the GPU there, a few MB a frame; then the newest list the tick finished is drawn with a program of
the runtime's own and every piece of GL state touched is put back. The game's display is never held back: its frame
is built as before and the quads go on top, so nothing of the game (a magnet's hold, a coil) ever waits on a mode's
drawing. A list not replaced is drawn again; `pm_gfx_clear` takes it off.

**When it ends.** When the mode stops running (`pm_end`, its ball, the game's end) its list comes off the glass at
the next frame, the cover with it, and its sets' textures and memory are freed. `pm_gfx_free` frees one sooner.

**The budget**, logged once a minute while armed (`gfx: in the last 60 s ...`): the frames that went to the glass
and how many carried the list, quads a frame, the runtime's part of a frame in microseconds, a list's build time on
the tick, the pictures on the GPU and the process's memory. The numbers measured in the emulator are in
`docs/plans/video_mode_spike2_drawing.md`.

## Video modes for C authors: where to start (PAD-1670)

A video mode needs no C: the Video modes tab makes one from game kinds and rule cards, and New mode > Video mode starts
one from a whole game. This section is for a C author who wants to read how one works, drive one from a mode of their
own, or add code of their own to one.

**Start from a starter.** Three whole games ship with the app, each a `video_mode.json` with its art, sounds and clips
(placeholders made for PAD), in `pinball_decryptor/core/video_mode/starter_games/<id>/`:

| Starter | Its phases (game kinds) |
|---|---|
| `night-harbour` | a chase (steer between lanes, fire, dodge, pick up), a boss (hit its weak points with Action as the sight passes), alternate the flippers to get away |
| `star-hopper` | a thrust flight (hold Action to climb, right flipper fires), a boss (the mothership's engines), a tug (hold the flipper shown and mash Action; alternate to shake off a grab) |
| `rooftop-showdown` | rhythm (press on the beat), a sequence from memory, fast dodges, a shield held |

Each runs intro clip, phases, then a won or a lost clip. The document's format is `video_mode.schema.json` beside the
engine; each key is described in `docs/plans/video_mode_maker.md` section 3.

**The engine** is one C file set, `pinball_decryptor/core/video_mode/engine/` (`vm_engine.h` says how to use it): the
same C runs in mode.so on the machine, in the app's player (WebAssembly) and in the tests. The compiler
(`core/video_mode/compiler.py`) turns a document into a pack; then:

```c
static vm_engine e;                 /* about 0.6 MB: keep it static */
vm_load(&e, pack, pack_len);
vm_start(&e, 1, 0);                 /* the play's seed (the app plays seed 1), the level */
while (vm_step(&e, buttons)) {      /* once every 1/60 s; buttons: VM_IN_LEFT | VM_IN_RIGHT | VM_IN_ACTION held,
                                       VM_IN_CLIP_DONE when the clip the engine asked for has ended */
    /* e.list is this step's draw list; e.events[] and e.cues[] what happened and what to play */
}
```

The engine never draws and never reads a clock: the same pack, seed and buttons give the same draw list, step for
step, on every machine.

**Try one without a machine.** `python -m pinball_decryptor.core.video_mode.harness <video_mode.json> --bot` plays it
with the engine's test player and prints what happened (phases won and lost, clips, the end); `--inputs <file>` plays a
recording (one byte of `VM_IN_*` bits a step, as the app's player saves), `--record <file>` writes one, `--engine wasm`
runs the app's own build (needs Node).

**The match check.** A run's last line is `END steps=N hash=H outcome=O score=S`: H is a hash of every step's draw
list. The same document, seed and buttons give the same H natively, in the app's player and on the Spike 2's ARM build
of mode.so; that is how "what you play in the app is what the machine plays" is checked, with your art in or the
starter's (`tests/test_video_mode_starters.py` swaps every picture of each starter and checks all three). On the
machine the runtime logs the same line (`vm <slug>: END ...`), so a recording replayed there must end on the same H
(below, "A video mode on the machine").

**Play one from your own mode.** A video mode is a code mode of its own in mode.so. Your mode asks for it and hears how
it went through one shared struct (`vm_link.h`, the same a blocks mode's Play video mode step uses):

```c
#include "vm_link.h"
PAD_VM_LINK(night_harbour);         /* pad_vm_night_harbour: the video mode's folder, anything not a letter, digit or _ made _ */
static unsigned asked;
static void play_it(void)
{
    if (!pad_vm_night_harbour.present) { pm_log("no video mode on this card"); return; }
    pad_vm_night_harbour.ask_mult = 1;                  /* a multiplier earned before it, 1 none */
    asked = ++pad_vm_night_harbour.ask;                 /* it starts over your mode, which stands still under it */
}
static void on_tick(void)
{
    if (asked && pad_vm_night_harbour.answered == asked) {
        asked = 0;
        if (pad_vm_night_harbour.won) pm_log("won %d phases", pad_vm_night_harbour.phases_won);
        /* also: played, points, score, kills, pickups, add_a_balls, extra_balls, jackpots, multiplier */
    }
}
```

**Code of your own inside one.** A custom phase calls a step function of yours every play step: "A video mode's own
step" below. It runs only where your C is (the machine), not in the app's player.

**Its sizes and where it plays.** MODE_LIMITS.md, "Video modes": every platform and what it takes.

## A video mode on the machine (PAD-1660)

A video mode (the Video modes tab, `<project>/modes/<slug>/video_mode.json`) goes on the card as a code mode of its
own: Write, Try it, Start mode now, the card's `pad_modes.zip` and Copy to carry it with nothing of their own. Before a
build lists the code modes, `plugins/stern/video_mode_build.py` writes beside the document, where anything changed:

| File | What it is |
|---|---|
| `<slug>.c` | GENERATED: `VM_FOLDER`, `VM_TITLE`, then the data, the engine, its sound and `vm_runtime.h` |
| `assets.json` | GENERATED: its sounds (the machine's files, PAD-1667) and its clips, cue `v<n>` for the engine's clip n |
| `machine/vm_data.h` | the compiled pack, seed 1 (the app's player's), the machine name of each sound and clip |
| `machine/vm_*.c`, `*.h` | the engine's own sources, the same C the app's player is built from |
| `machine/<slug>.padgfx` | its pictures and font sheets, each named `a<atlas>` as the engine names them |
| `machine/*.wav` | its sounds, 48 kHz, each bed baked to keep its loop |

It is compiled as the app's player compiles it (the fonts as baked, the same pictures, seed 1), so the machine's draw
lists are the player's for the same buttons. One video mode of a project carries the engine's code; the others include
only its header (one copy in mode.so). The picture set goes beside mode.so (`/usr/local/padmode/<slug>.padgfx` on a
card, `/dump` under Try it); `pad_modes.zip` carries the source and leaves `machine/` out (the build makes it again).

**A play** (`vm_runtime.h`): Start mode now (`/dump/<slug>.start`) in a game; `pm_begin`, then `pm_screen_game(1)` (the
ball held where it waits, the flippers dead, the four buttons the mode's, the ball search waiting); the picture set
loads (the engine waits for it, at most 3 s); the game's music fades. Each tick the engine steps 60 times a second of
the game's clock, its buttons the flipper buttons and Action as held (a tap inside a step reads held for that step; a cabinet with no Action button, whose buttons.cfg names none, plays Action with Start, which a screen game hides from the game too: PAD-1672);
its sound cues go out through `vm_sound.h`; a clip card plays the mode's clip full screen (`pa_clip_full`) with nothing
of ours over it and tells the engine when it ended (a clip with no file stands as the engine's card 2 s, as in the
app); the newest list is drawn at the game's next frame, the game's display covered while the list says so. The end,
won or lost after its clip, and every end from outside (a tilt or slam, the ball's end, the game's end, the screen
game's cap or the game taking it back) do the same: its music fades, the list comes off, the cover goes, the set is
freed, `pm_screen_game(0)` gives the ball, the flippers and the buttons back, `pm_end`. The log's last line is the
native runner's: `vm <slug>: END steps=N hash=H outcome=O score=S (why)`.

For the emulator only (never on a machine): `/dump/<slug>.replay` (`seed S level L offset O`) plays the buttons of
`/dump/<slug>.inputs` (the app player's recording, one byte a step) instead of the cabinet's; `/dump/<slug>.holds`
names steps the engine stops at (its list stays on the glass) until `/dump/<slug>.go` appears. That is how a frame on
the machine is compared with the app's at the same step (`scripts/proof_pad1660_rig.py`).

Where it can play (PAD-1672): every Spike 2 title's newest version, proven in the emulator (`docs/plans/pad1672_video_modes_every_spike2_title.md`, `modes/newbuild/vmjob.sh`). The title profile's part `video` (`mode_project._video_cannot`) is off on Spike 3 and on a port without the screen game's sites (`VIDEO_SITES`, the buttons read on their own level, `data plunger_device`): the Modes tab marks the video mode's row "not on this game" with the reason, the change scan says Write stops at it, and Write and Try it refuse it (`code_plan`).

What it pays into the pinball game and how a game starts it are PAD-1668's; Try it from the video mode editor is
PAD-1669's.

## A video mode's own step (PAD-1665)

A video mode is made without code: game kinds, and for the rest rule cards (when this happens, then do that;
docs/plans/video_mode_rules.md). A phase whose kind is `custom` is only its things and its cards. For a maker who
wants code of their own there, the video mode engine (`pinball_decryptor/core/video_mode/engine/vm_engine.h`) calls
a step function of yours once every play step of every custom phase, after the phase's cards and before its things
collide:

```c
#include "vm_engine.c"
static vm_engine E;
/* a coin every time Action is pressed; the phase won after two seconds of play */
static void my_step(vm_engine *e, int32_t phase, void *user)
{
    if (vm_button_pressed(e, VM_BTN_ACTION)) { vm_spawn_thing(e, 2, 300 << 16, 300 << 16); vm_add_points(e, 7); }
    if (e->t >= 120) vm_end_phase(e, 1);
}
...
vm_load(&E, pack, len);
vm_set_step_hook(my_step, 0);       /* before vm_start; NULL calls nothing */
vm_start(&E, seed, 0);
```

It may read the buttons (`vm_button_held`, `vm_button_pressed`), the play (`e->t` steps into the phase, `e->score`,
`e->health`, `e->values[]` in 16.16, the things in `e->th[]`, `e->player`), and change it only through
`vm_spawn_thing` (a kind's index, stage px in 16.16; its slot or -1), `vm_remove_thing`, `vm_add_points`,
`vm_set_value` (kept inside the value's range; a timer set runs from it) and `vm_end_phase` (1 win, 0 lose, at the end
of the step). Those keep the engine's bounds. It runs under the engine's rules: no malloc, no floats, no stdio, a
fixed amount of work a step. Two things to know:

- **Only where your C is.** The app's player and Try it play the engine built for the browser, which has no hook:
  there a custom phase plays its cards only. Say so in the phase's objective, or keep what the hook does to what the
  cards cannot.
- **The same everywhere it runs.** A replay is the same only if the hook is: it must decide from the engine's state
  and buttons alone (no clock, no other randomness).

`tests/test_video_mode_rules.py::test_the_step_hook_runs_a_makers_own_c` builds the example above with the engine
and plays it.

## Who is playing (PAD-2341)

The app's Play statistics tab keeps each player's shots and scores apart, so the flight recorder writes down who the
players are. Nothing to call: the runtime does it on every card that carries modes. Each name is a `P` text, then
`MARK` 16 with id = the player (1 to 4) and a = where the name comes from:

| a | The text | When |
|---|---|---|
| 0 | the Insider Connected login, 32 hex digits | at the game's start, or when the login comes in during the game |
| 1 | the initials entered for a high score | after the game over |
| 2 | the name typed on the app's phone page (PAD-2467) | when that player's first turn comes |

The logins are read from the game's user manager (the `users` line saved progress uses; a card without saved progress
gets a `saved.cfg` with only that line). The initials come from the HIGHEST SCORES table: an entry that holds a player's
final score and wasn't there before the game is that player's. Two players with the same score are told apart by order.

The names stay in the recordings on the machine and on the computer that collects them. The crash report doesn't carry
them; the score feed carries the names typed on the phone page and logged-in players' Insider initials (PAD-2827).

## Crash records (PAD-1788)

Every card PAD sets up with modes or remote access records each time the game crashes, starts or hangs, in
`/dump/pad_crashes` on the card. PAD's flight recorder (`pad-rec.so`, PAD-1787) keeps the records, so a card
with none of PAD's modes has them too. When the mode runtime is there, it adds the game's version, which mode
was running and mode.log's last lines. A crash also goes into the flight record as a crash mark.

- `crash-NN.txt`, one for each crash (the last 20 are kept). Each one has the time, the signal and whether the
  processor raised it or another program sent it. It says whose code it was in: PAD's mode library, one of
  PAD's other libraries, the game, or a system library. It also has the mode that was running, the return
  addresses found on the stack (each named as a library plus an offset), the registers, free memory, uptime,
  the versions, and the last lines of mode.log.
- `starts.log`, one line for each game start and why it started. The reasons are: the machine was switched on
  or restarted (by Send to machine or from PAD), a restart after a crash, a hang or the game exiting, a restart
  by Send to machine or from PAD, or the game was stopped from outside with no record.
- `hangs.log`, one line each time the game's tick stopped for 5 s or more without crashing, with what was running.
  The time the game is paused (Send's freeze, the emulator's Pause) does not count. Without PAD's modes, a hang
  is the game not talking to its boards for 5 s.
- `counts` holds the totals, and `run` holds the state of this run.

mode.log now rotates at 4 MB into `mode.log.1` to `.3` instead of stopping after 40000 lines. Save the logs on the
Network tab takes all of it, and the machine's Status shows the totals and the newest crash.

`crash_test_mode.c` is the proof's crasher. Put the word `null` or `hang` in the file `crash_test` in the mode
folder. `null` writes through a null pointer, and `hang` spins in the tick for 8 s.

On the rig the shim reports SIGSEGV itself (`PAD_SEGV_REPORT`), so a proof run sets `PAD_SEGV_HEADER=0
PAD_SEGV_REPORT=0`.

## The input trace (PAD-1786)

Every card with PAD's modes records the switches of its games, so a game played on the machine can be
played again on the emulator (the Emulate tab's **Replay a machine game**). It is on by default; a port's
`value input_trace 0` turns it off. Spike 2 and, since PAD-1804, Spike 3 (its trace adds a `[swmap]` line).
Jersey Jack machines record theirs too (PAD-1805, tools/jjp_emu/MODES.md "The input trace").

- **What.** Every switch edge the game's switch drain sees (playfield, cabinet buttons, coin door, tilt),
  stamped with `pm_ms()`, the clock mode.log is stamped with. On the emulator that is the game's own
  clock: a recorded rig game matched the shim's `[sw]` lines edge for edge, 3 ms apart.
- **Where.** `/dump/pad_input_trace`. Once it passes 2 MB it moves to `/dump/pad_input_trace.1` at the next
  game's start, so the two hold the last games in 4 MB. Grab logs on the Network tab takes both.
- **When.** Outside a game nothing is written; the last 15 s of edges are kept in memory, so the Start press
  and what led to it open each game. In a game the edges are written at each ball's end, at the game's end
  and when the 8192-edge ring is three quarters full. The file is closed between games.
- **Cost.** The drain's hook stores 8 bytes an edge and returns. A Godzilla LE game on the rig: 72 edges,
  1 KB written, 54 ms of the game's ticks over the whole game (the game-over line in mode.log says it).

```
[trace] 325086 ms game 1 start at 1796176494 - godzilla_le 1.16, switches 1..98
[swstate] 325086 ms closed 33,36,66,67,68,69,70,71,86
[sw] 336210 ms +63h
[sw] 336330 ms -63h
[trace] 344660 ms ball_end 1 player 1 scores 5320 0 0 0
[trace] 411808 ms game 1 over scores 15960 0 0 0
```

**The NVRAM chip (PAD-1808).** A replay also needs the machine's NVRAM chip, the 64 KB i2c EEPROM where
the game keeps the mark that Guided Setup was done. Without it the replay boots into Guided Setup. The
runtime never reads the chip itself: the game moves the chip's address as it reads, so an extra read would
hand the game wrong bytes. Instead it watches the game's own open, ioctl, read, write and close calls and
keeps every byte the game reads or writes, from boot on, in `/dump/pad_nvram`: the 65536 chip bytes (0xff
where never seen), then one bit per byte saying it is known. It is saved at each ball's end and the game's
end when it changed, and outside a game once the chip has been quiet for 10 s (at most every 10 minutes).
Grab logs takes it, and Replay a machine game boots the rig with it. It is on by default with the input
trace; a port's `value nvram_copy 0` turns it off. mode.log says `NVRAM chip: N of 65536 bytes known` at
each save.

`[swstate]` is every switch closed as the game starts (the troughs, the coin door); a replay holds those
before it feeds the edges. On Spike 3 a `[swmap] 243017 ms 60:8.35,62:8.40,...` line follows it, and is written
again at each ball's end and at the game's end: each switch the game has seen, as `id:board.bit`, where it
comes in on the machine (board 0 is the CPU board, the others node boards). The Spike 3 rig sets switches by
board and bit, so a replay there needs it; a trace with that line is a Spike 3 game. `ball_end` counts the game's ball ends (a tilted ball can count twice).

**The game's random draws (PAD-1825).** Each game draws from one seed, and the trace keeps it on the line
after the game's start: `[rand] 325086 ms seed 2946157335`. A replay hands the rig that seed (the recording's
`replay_seed`, put in `/dump/pad_replay_seed`), so the game picks what the machine picked: its start film, its
screen clips. Two things draw:

- **The game's own generator.** The Spike 2 and Spike 3 framework keeps one TinyMT32 generator that the game's picks come
  from (Godzilla LE 1.16: at 0x714990, 168 places draw from it). The game seeds it once at boot, from the clock
  and `/dev/urandom`, so by a game's start it holds every draw of the attract mode too. The runtime finds it in
  the game's code (TinyMT's init, by its constants, and the one place the framework seeds a global one with it;
  found on every Spike 2 build tried, Beatles 1.29 to King Kong 1.01) and seeds it again from the game's seed
  inside the game's own game_start call, before the game's handlers of it run. The small LCG the framework
  keeps beside it is set from the seed too.
- **`rand()`.** The C library's, used by the engine (a shuffle). Its slot in the game program points at the
  runtime: in a game each place that calls it draws from its own stream made from the seed, so a place's
  draws do not depend on how the PC's frames interleave with the machine's.

On the machine the seed is new each game (from the clock), so the game is as random as before. A port's
`value random_seeded 0` leaves the draws the game's own. mode.log says `random draws: game N seed S (new)` at
each start, `(the replay's, ...)` on a replay. A card older than PAD-1825 has no seed in its trace: the
divergence check then says the replay could not draw from the machine's seed where a pick differs. After the game's
start, at each ball's start and at its end, mode.log says where the generator stands, as one number
(`random draws: at ball 2's start, the game's generator stands at 8dbc7fbb`). A replay that drew what the machine
drew shows the same numbers.
During play the game draws about once a frame (4342 draws in a 70 s ball), so how far its generator has gone when
a switch's handler picks something hangs on the frame count, which a rig never matches. So each event the game's
logic hands out, on its own thread, seeds the generator again from the game's seed, the event and how many of it
came before: a handler's picks are then the same on the machine and the replay. On Spike 3 the game's draw
function ("a number below n") is hooked too, so each place that picks draws from its own stream. A whole Star
Wars ELG 1.10 game replayed from the machine's seed stood at the machine's number at every ball and at the end,
and played the machine's random films; without the seed it played others.

Spike 3 games (PAD-1845) carry the same framework generator, seeded the same way at boot, and the 64-bit runtime
seeds it the same way. It finds the generator in a different way, by the one place the framework seeds its global
generator. That was found on all 20 Spike 3 builds tried (Pokémon LE 0.82: init at 0x923600, generator at 0x31a0290).
A Spike 3 game can load at a different address on each run, so each place that calls `rand()` is known by its
address inside the game program. Spike 3 has no small LCG beside the generator. `s3replay.sh` hands the rig the
seed as `replayrun.sh` does. Every rig boot (`watch.sh`, `s3run.sh`) removes a seed a cut-short replay left
behind, so an ordinary run never takes a replay's draws. Not covered: generators a game seeds from the clock for
one pick of its own (a local one on the stack).

**Random picks and saved progress (PAD-1824).** The runtime's own random picks (a clip variant, a sound slot's file,
a jukebox song) come from a seed of their own each game, drawn at the game's start; each picker draws from a stream of
its own, so one picking more often does not move another's picks. A mode's saved progress (Mystery Video's
turn counter, a mode's best) is read from `/dump/pad_saved_progress`, each player's own. The trace writes
both at each game's start, after `[swstate]`:

```
[picks] 77579 ms seed 5eed1824 counts 159 0 0 0 clips 10:1
[saved] 77579 ms u67c866452cb84a1f8e0ad78cc096fbfd vm_mystery:next 3
[owner] 77579 ms 1 u67c866452cb84a1f8e0ad78cc096fbfd
```

`[picks]` is the seed and what carries over from the last game (the pickers' sizes and each one's last pick,
so a bag that never plays the same clip twice in a row stays that way). `[saved]` is the store as the game
began, a line a value; its owner is a player's Insider login (`u` and 32 hex) or `p1`..`p4`. `[owner]` says
whose store a player's is, again whenever a login changes in the game. A co-op player's first ball can
write a new `[picks]` line.

A replay hands these to the rig before it boots (replayplan.py): `/dump/pad_replay_plan` with the seeds,
the carry-over and the owners, and `/dump/pad_saved_progress` with the store. The runtime reads the plan
at its start and renames it `pad_replay_plan.used`, so only the first game after the boot is the replay.
The rig's SAVED PROGRESS row can read Clear there (it boots without every byte of the machine's NVRAM);
during a replay the store it was handed is kept. A recording from an older runtime has no `[picks]` line; the report then says the machine's
runtime is older than the one that records its picks.
