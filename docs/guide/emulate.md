# Emulate: play the game on this PC

[← Back to the README](../../README.md)

The Emulate tabs run a machine's own game program on this PC, so you can
watch what you built before it goes near the machine.

Every Emulate tab shows the start as steps, and the status line names the one
under way.

| Machine | Runs on | Needs | Playfield window | Save states |
|---|---|---|---|---|
| Stern Spike 2 | Windows (WSL2), Linux, macOS (container) | a card image | Clickable playfield | Yes (on Linux, run as root) |
| Stern Spike 3 | Windows (WSL2), Linux | a card image and your own OTP key | Clickable playfield | Yes |
| Stern Spike 1 | Windows (WSL2), macOS (container) | a card image or Stern's update `.iso` | DMD window, switch and LED window | Windows only |
| Stern SAM | Windows, Linux, macOS | the game's `.bin` and PinMAME | Display and switches on the tab | No |
| Stern Whitestar | Windows, Linux, macOS | the game's ROM zip and PinMAME | Display and switches on the tab | No |
| Sega | Windows, Linux, macOS | the game's ROM zip and PinMAME | Display and switches on the tab | No |
| Data East (dot matrix games) | Windows, Linux, macOS | the game's ROM zip and PinMAME | Display and switches on the tab | No |
| Jersey Jack | Windows (WSL2) | the game ISO and its purple USB key | Switch matrix on the playfield photo | No |
| Dutch Pinball | Windows (WSL2), macOS (container) | the disk image | Switch window | Windows only |
| American Pinball | Windows (WSL2), macOS (container) | the `.pkg` | Clickable playfield | Windows only |
| Barrels of Fun | Windows (WSL2), macOS (container) | the `.fun` | Switch window on the game's playfield drawing | Windows only |
| Spooky | Windows (WSL2), macOS (container) | the update file or zip | Clickable playfield | Windows only (DMD games: no) |
| Pinball Brothers | Windows (WSL2), macOS (container) | the update file, or the restore `.iso` for Alien and Queen | Clickable playfield | Windows only |
| Chicago Gaming | Windows (WSL2), macOS (container) | the installer or card `.img` | Switch and lamp window | Windows only (Pulp Fiction: no) |
| Pedretti Gaming (Tales of the Arabian Nights) | Windows (WSL2), macOS (container) | the game's `update.zip` | Switch and lamp lists | Windows only |
| Pinball 2000 (Revenge From Mars, Star Wars Episode I) | Windows (WSL2), macOS (container) | a zip of all the machine's chips | The keyboard, in the game's window | No |

Stern Spike 1, American Pinball, Barrels of Fun, Pinball Brothers, Spooky,
Chicago Gaming, Pedretti Gaming and Pinball 2000 are described with their
manufacturers in [Supported manufacturers](manufacturers.md).

On Windows, the tab checks that the game's window is on your desktop. If it
is not, the tab says so and offers **Restart WSL…**, which closes everything
running in WSL and starts it fresh. Your files and settings are untouched.

## Play your project without a Write

*American Pinball, Barrels of Fun, Spooky, Pinball Brothers, Dutch Pinball,
Pedretti Gaming, Jersey Jack Pinball (Windows)*

With a project open, Start plays the game with your changes in it. You don't
have to Write an update first.

- **Play my project's changes, without a Write** is on by default. The line
  under it says whether Start plays your changes or the file as it is.
- **Your first Start of a game** unpacks the original, which can take a few
  minutes. After that only your changes are put in, so most games are ready
  in under 30 seconds.
- **The original stays as it is.** Your changes go into a copy that is made
  again for each edit.
- **Your custom modes** are put in as well.
- **Another file in the field** plays as it is, without your changes.
  **Play the project** puts your project's original game back.
- **To check an update you built,** pick that file. It plays exactly as it
  would on the machine.
- **Bon Jovi takes longer,** about two minutes after an edit, because its
  sounds and pictures sit in one large packed file.
- **These play from their file only:** Funhouse 2.0, and on a Mac Spooky's
  dot-matrix games. The emulator can't run them there.

## Stern Spike 2

Pick a card image and press **Start emulator**. The real game runs in its
own window at 60 fps, with sound, video, lamps and keyboard. It boots the
way the machine does: splash, boot checks, then attract.

- **The start steps** are marked Full boot or From the saved boot. A step that
  stops the start turns red.
- **The card is never written to.** Its game partition is mounted read
  only. A stock card and your own build both work.
- **No time limit.** It runs until you press Stop, which then checks that
  nothing was left running.
- **What it costs:** about a third of one CPU core while it runs, plus 1–2
  GB of memory, shown live in the status line.
- **Spike 3 cards** run too, once your own OTP key is on file (paste it or
  point at a keyfile). The game plays in the same window; see [Stern Spike
  3](#stern-spike-3) below.

### Getting set up

The tab checks this PC before you press anything. A ready PC shows
nothing; one that isn't gets an amber notice naming each missing piece.

| | What to do |
|---|---|
| Windows | Press **Set up emulator…**. It lists every change first, then installs into WSL. No password needed. |
| macOS | Runs in a container. **Set up emulator…** installs a container engine (Colima) with Homebrew or MacPorts if you have none. |
| Linux | No button (it needs sudo). The notice prints the exact command to run. |

- **Check setup…** changes nothing and writes the full answer to the log:
  packages, the ARM handler, the WSL login user, the display, the sound
  path. When a run goes wrong, this log is the thing to send.
- **The first Start** builds the game's Linux from your card: a few minutes,
  once. The emulator's own programs come ready built. Later runs start in seconds.
- **The first WSL use after a Windows reboot** can take a minute while WSL
  starts. The tab says so and stays usable.
- **Feature-only pieces** are listed under the feature they cost, not as
  "can't emulate": **Save states need:** `busybox-static` and `criu`;
  **Multi-boot cards need:** `make`.
- **Start the app as yourself**, never with `sudo`.

### The card it runs

- **Boot selector** ticks itself on a multi-boot card: pick the game with
  the flipper buttons, as on the machine.
- **Card cache:** the first boot copies the card to a local cache, so later
  boots are quick. The cache keeps under a size limit (64 GB by default on a
  distro disk), dropping the least recently used cards first. **Cache…**
  shows each card's image and whether a rig is using it, sets the limit, and
  deletes cards; deleting is always safe.
- **Kept sounds:** extracting a Spike 2 card or a SAM game file keeps its
  decoded sounds, so the next extract of it is much faster. They count toward
  the same limit.
- **Use the extracted card** and **Use the last build** switch back to the
  project's own cards.

### Hear or see one replacement in the game

Right-click a sound, clip or picture on the Audio, Video or Images tab and
pick **See it in the game**. The app opens the Emulate tab, starts the game
and brings it up. No card is built.

- **Stern Spike 2.** The game runs with your edits, and the app starts the
  mode that uses the file. A sound or clip no mode is known for is played by
  itself. A picture no mode is known for can't be shown, and the menu says
  so.
- **Stern Spike 3, Jersey Jack, Barrels of Fun, Spooky, American Pinball,
  Pinball Brothers and Dutch Pinball.** The app starts a ball and plays your
  file over the game. The rest of the game is as it was on the card.
- **A run you started yourself is left alone.** The message on the Emulate
  tab asks you to stop it first when it can't be used.
- **Some games can't do it yet.** The menu row is grey, or the message says
  why.

### Run your edits without building a card

Tick **Apply my replaced assets on top, without rebuilding the card**, and
Start plays the card plus your edits. Nothing is built, and the card image
is never written to.

- **Your picks count.** Start first applies the picks waiting on the
  Replace tabs to the project folder, as a build would, and the log says
  so.
- **A change to videos or sounds can skip the boot.** The next Start or
  Restart game loads the game saved after its last boot. Other changes boot
  in full, and the log says which happened.
- **Videos and pictures are converted first.** Start says how many and
  about how long, and asks first when it is a minute or more. Converted
  files are kept, so the next Start redoes only what changed.
- **The first Start with edits is the longest.** It lays down the edited files for this card and project, and the State line says "Preparing your edits (first time: the longest)". Later Starts on the same card and project only patch what changed, and app updates keep the converted pictures.
- **Leave out of this run** ticks skip chosen kinds of edit (replaced sounds, videos or pictures, music modes, random clips, modes), so a quick test does not wait on the rest. Write builds always carry everything, and the ticks clear when the app restarts.
- **Start a mode at once.** The card lists the game's own modes. Pick one and press Start to run it now, and the app starts a game first when none is running.
- **Only the files your edits touch are copied** (e.g. `image.bin` and its
  `.sidx` for a replaced sound). A repeat run reuses them.
- **On a card the app built,** the edits are prepared from the card your
  project was extracted from, then run over the built card. Its own build
  changes are kept.
- **On a multi-boot card,** the edits come from the first game image on it
  and run over whichever game you pick at the menu.
- **It refuses rather than half-works.** No assets folder, no baseline to
  compare with, or an edit that traces back to no file on the card: the
  run stops and says which.
- **Show it through the machine's screen** draws the game through your
  Machine screen (Color profile tab), so the PC shows the colors the
  machine will.

### The cabinet: Country, Power, Edition, Topper

The row under the card is the cabinet the card is fitted to.

- **Country (DIP switches)** sets the CPU board's country switches and the
  country stored in the machine. A changed country opens the game's Guided
  Setup, as a real machine does. **As set in the game** changes nothing.
- **Power:** 60 Hz (as the emulator has always run), 50 Hz as a European
  machine, or 50 Hz as a US machine (which some games refuse, as they do
  on a real one).
- **Edition** is which model the machine is. One Premium/LE card runs every
  Premium, LE and (on some titles) SLE, plus named editions such as
  Godzilla 70th Anniversary, and the service menu names that model. Each
  session starts on the card's own model.
- **Topper** opens the second screen above the backbox on the machines
  that have one (Mandalorian, Venom, Stranger Things). Untick it to run
  without.
- Country and Power are remembered for every project and take effect at
  the next Start.

### The virtual playfield

A second window draws the machine's playfield from the card itself, with
every insert lit live and every switch clickable.

- **Click a switch** and the game reacts as if a ball rolled over it.
- **Balls are real to the game:** it serves, re-serves after a save and
  feeds multiballs on its own. The trough strip shows every position;
  click one to take a ball out or bring one home.
- **Buttons:** **Insert coin**, **Start**, **Plunge**, **Drain** and
  **Reset balls**. The status bar says what each press did ("a game needs
  CREDITS").
- **A waiting ball is called out:** after 4 seconds in the shooter lane, the game window's title reads PRESS F TO LAUNCH THE BALL. The ball line says so too, and **Plunge** lights yellow.
- **The coin door** buttons (BACK, -, +, SELECT) open the operator menu.
- **Cabinet lights** (left of the playfield): the topper, the speaker
  lights and the expression-lighting blades, lit live. Untick **Expression
  lights** in the CABINET LIGHTS box to hide them.
- **LEDs or Bulbs:** LEDs switch at once, and Bulbs warm up and fade out. Your pick is kept for each game, and Chicago Gaming remakes start on Bulbs.
- **Insert colors:** an RGB insert shows the color the game gives it. A
  single-color insert is drawn white; set its color in the INSERT COLORS
  box.
- **No playfield drawing** on some games and versions: you get a
  clickable switch-list schematic instead, with the same buttons.
- **Pause** (the Pause key or F9, in either window) freezes the whole game,
  video and sound too. The next press carries on from that frame.
- **Rewind** (F8, in either window) takes the game back about 10 seconds, with
  the ball, score and lit shots as they were. Press again to go back further,
  up to a minute. Saved high scores and settings stay saved.
- **Rewind tick:** on by default, and unticking it saves memory. It works on
  Windows and Linux, not on a Mac.
- **Rewind and save states:** American Pinball, Barrels of Fun, Dutch Pinball,
  Pinball Brothers and Spooky's games without a dot-matrix display need
  **Allow save states** ticked at start. The other makers always have it.
- **Stop emulator** (bottom left, outlined red) stops the run as the tab's Stop does. Closing the playfield window stops it too.

### Play with a game controller

Plug in a controller, or turn on a Bluetooth one, and start the emulator. The **Game controller** card says when
it is found. It works whichever window is in front, and on every maker's **Emulate** tab.

| On the controller | In the game |
|---|---|
| Triggers or bumpers | Flippers |
| A (Cross) | Launch the ball |
| X (Square) | Action button |
| Start (Options) | Start |
| Back (Share) | Insert coin |
| D-pad left, right | Left and right slingshot |
| D-pad up | Pop bumper |
| D-pad down | Drain the ball |

The card draws your controller and lights each button you press. Click a button on the drawing to change what it does.

**Change buttons…** opens the whole list. Pick what each button does, from every shot the running title has. A button's
row lights while you hold it. **Reset buttons** puts them all back.

An action the running game does not have says "(not on this game)" in the list.

The controller rumbles when a flipper, slingshot, pop bumper or other coil fires, and while the shaker motor runs.
Untick **Rumble** to stop that. On Windows only Xbox controllers, and ones that act as one, can rumble. Others play
without it.

This works on every maker's **Emulate** tab, on Windows and Linux. Dutch Pinball games do not rumble.

### Replay a machine game

- **Replay a machine game** takes a game played on the real machine and plays it again in the emulator. Pick the Grab logs zip, the game and the card, then press Start replay.
- **It runs on a free rig, muted.** You can pause, change the speed, jump or stop while it plays.
- **At the end it compares the two games.** It checks the mode logs and the score at each ball end and at game over, and names an extra ball end if there was one.
- **Save a video** makes one .mp4 of the game, ready to share: the game's screen, its playfield lights, the score as it changes, and the sound. Pick the best ball, the whole game, one ball or a part you type in, then press Save a video. The best ball is the one that scored the most.
- **The video plays the game again out of sight.** The app says about how long that takes, and you can stop it. If the replay scores differently from the machine, a note under the video says so.
- **You can watch it being made.** A small live picture shows the game being filmed, and a line under it shows how far the replay has come. When it is done, press play on the picture to watch the video.
- **From a Game timeline**, press Save a video to open that game here.
- This works on Stern Spike 2 and Spike 3, Jersey Jack, Spooky, American Pinball, Barrels of Fun, Dutch Pinball and Pinball Brothers. A Jersey Jack game needs its USB key plugged in.
- **The machine must have PAD's modes on it**, from this version or newer for American Pinball, Barrels of Fun, Dutch Pinball and Pinball Brothers. They write the games down.
- **Alice's Adventures in Wonderland puts its games on a USB stick.** Put a stick in the machine before or after a game. Take it out when the screen says GAME RECORDINGS COPIED. On this computer press Pick logs and pick `info.txt` in the stick's `pad_logs` folder.
- Dutch Pinball videos have no playfield lights yet.
- On a Mac, Jersey Jack, Spooky, American Pinball, Barrels of Fun, Dutch Pinball and Pinball Brothers games cannot be replayed.

### Watch a recorded game

The emulator keeps a recording of the games you play on it, on Stern Spike 2 and Spike 3.

- **Open an emulator game** lists them. Pick one and it opens as a timeline: every switch, coil, mode, ball and score, in order.
- **Press Play and the game runs again at its own speed,** or up to 8 times faster. Each switch and coil has a light that comes on when it did, and the score counts up as it was made.
- **Drag the playhead to any moment.** The lights and the score show how the game stood right then.
- **With reduced motion on, nothing plays.** Dragging the playhead still works.

### Save states

**Save state** on the playfield window checkpoints the whole running game;
**Load state** brings that moment back, mid-game too, even in a later
session.

- **Ten slots per game.** Each one shows a small picture of the game's screen
  as it was when you saved. The tab's shelf also shows each slot's name, game,
  size and time, with **Rename** and **Delete**.
- **Launch** starts the emulator straight into a slot, or loads it into
  the run that is up.
- **After you replace assets,** a load plays the new videos and sounds.
- **Cost:** about 50–150 MB a slot, and a save briefly needs about 1.5 GB
  free. A slot loads only on the same app build, game and firmware.
- They need `busybox-static` and `criu`. **Set up emulator…** gets both
  (criu is built from source, a few minutes). Without them every game
  still runs; only save states are off.
- **On Linux** a game can only be frozen if it runs as root, and the app
  cannot type a password: save states are on when the app itself runs as
  root, or when your account may use `sudo` without a password (the Docker
  image's does). Otherwise the slot list says so and every game still runs.
  A run whose Linux will not let criu work (a container without the rights
  below) starts without save states and the log says why.
- **On a Mac** the emulator's container brings both. Docker Desktop cannot freeze a running game, so there a run starts without save states and the log says why; colima, which **Set up emulator…** installs, can.

Barrels of Fun, American Pinball, Dutch Pinball, Pinball Brothers, Pedretti
and Spooky games can be saved too, on Windows:

- **Tick Allow save states before you start the game.** It is on by default,
  except for Barrels of Fun and Spooky.
- **The processor draws a game started this way,** not the graphics card. A
  game with heavy 3D graphics runs slower. Untick it for full speed.
- **Save now** and **Load** are on the tab. A load works with no game
  running as well.
- **Most saves are 50 MB to 1 GB** and take under a minute. Rick and Morty's is
  about 2 GB and takes two minutes. Predator needs about 11 GB free while it
  saves, for a file of about 320 MB.
- A Barrels of Fun game with **Show each display on its own screen** ticked
  can't be saved.
- Spooky's older DMD games (Rob Zombie, Domino's and The Jetsons) can't be
  saved.

**Faster starts after an edit.** With **Allow save states** ticked, a start of
one of these games keeps its boot, and the next start skips it.

- **Changed pictures, videos and sounds** usually load without a boot. Tales
  of the Arabian Nights does this for sounds that keep their length.
- **A changed game program, setting or anything the game reads while it
  boots** needs a full boot. The log says why.
- **Predator always boots.** That is quicker than loading its saved boot.
- **The kept boot takes up to 6 GB.** Each new one replaces the last.

### Sound and windows

- **Volume** and **Mute** set the emulator's sound on your PC, live, and
  are remembered. They are not the machine's own volume setting.
- **The windows come out in front** of the app by themselves. It can take
  a few seconds: Windows won't jump a window over the one you just
  clicked.
- **Each window reopens where you left it.** A spot that is off every
  screen (an unplugged monitor) is skipped. **Reset windows** puts them all
  back at their defaults.
- **Game display** picks the game window's monitor and whether it sits where you leave it, fills the screen or takes a set window, with or without a frame. A change reaches a running game within a second.
- **Sharper picture** (under **Game display**, on Windows) draws the game's
  screen bigger than the machine does. Off by default. A change counts from
  the next Start.
  - A Spike 2 game can be drawn at 1080p or 4K instead of 1360 x 768.
  - Lines, text and pictures get sharper by themselves.
  - **Make sharper videos…** makes a bigger copy of every video on the card
    with AI, on this computer's graphics card, and says first how many there
    are, how long they run and how much disk space they need. A whole card
    can take many hours: **Stop** keeps what is finished, and the next run
    goes on from there. A small picture shows the video being made, with a
    line that moves as it gets sharp, and the finished ones line up beside
    it.
  - A video without a copy plays at its own size, so you can play before
    the run is done.
  - It also works for VPX tables that run through this emulator.
  - The card and the machine are not changed. A real machine only plays
    videos at their own size.
  - 4K needs a fast graphics card. If the game stutters, pick 1080p.
- **Sound and video log** (**Open** under **Windows the emulator opens**) lists every sound and clip the game starts, in order, named from the project. Play a sound in place (it plays the recording the game picked, and the button turns to **Stop**), or double-click a row to open it on the Audio or Video tab.
- **Reading the log.** The newest row is at the top, and scrolling down holds the list still. A playing sound or clip has a bar that runs for its length, and a clip's picture plays too. **Yours** marks a file you replaced.
- **Every maker's Emulate tab has the log.** Stern Spike 1, Stern SAM, Stern Whitestar, Sega, Data East, Chicago Gaming, Pedretti and Pinball 2000 list sounds only.
- **Silence after the boot chime** usually means it is still at Tech
  Alerts.

### When something goes wrong

| What you see | What to do |
|---|---|
| **Black game window**, sound and switches fine | Usually a WSL that logs in as root. **Check setup…** names it. **Install emulator Linux…** gives the emulator its own Linux with an ordinary user; your own distro is not changed. |
| **No game window** at all | The log says which: opened off screen (Stop, then **Reset windows**) or WSLg not showing it (Stop, then **Restart WSL…**). |
| **Renderer row amber, "no GPU"** | WSL lost the graphics card (often after a driver update). The game runs in software, slower. **Restart WSL…**, then restart Windows if it says so again. |
| **Videos black, everything else fine** | `ffmpeg` is missing *inside* WSL (a different copy from the app's own). The run names the package. |
| **A stuck window, crackly sound** after a long session | **Restart WSL…**. It closes everything in WSL, so stop the game first. |
| **GAME VALIDATION ERROR** | The log's `[validation]` line names which check failed. |
| **Stops at the Stern logo** | The log names the scene file the game could not read, and whether it is one of your edits. |
| **"Update emulator Linux…"** shows | The emulator's own Linux is from an older version. Press it; your cards and save states are kept. |

The log's `picture:` lines say whether the window has a picture at all.
*STILL BLACK* while video frames arrive means the game itself is drawing
black, so restarting WSL won't help.

### On a Mac

- The game runs in a container (Docker Desktop, OrbStack, Rancher Desktop,
  Colima or Podman). Nothing has to be added to Docker's file sharing.
- The first Start downloads the container (about 570 MB for Stern, 320 MB for
  Spooky, and one of about 590 MB shared by American Pinball, Barrels of Fun,
  Dutch Pinball, Pinball Brothers and Pinball 2000; Chicago Gaming, Pedretti and
  Stern Spike 1 share another of the same size). It happens once, and an app update downloads only the parts that
  changed. If the download doesn't work, it is built on your Mac instead.
- The picture opens in macOS **Screen Sharing** once the game is up (VNC
  password `pinball`). Click a window there to give it the keyboard. Stern
  Spike 1 is the exception: its display and switches are the app's own windows.
- Stern Spike 1 reads the card at every start, so keep the file. It needs
  Docker Desktop or Colima.
- Sound plays through `ffplay`, part of the ffmpeg the app already needs.
  **Volume** and **Mute** work there too, live, as on Windows.
- **Start Docker** starts the engine you have; **Get Docker…** opens the
  download page when there's nothing to install with.

## Stern Spike 3

*Windows via WSL2, Linux*

A Spike 3 card runs much like a Spike 2 one, save states included:
**Save state** and **Load state** on the playfield window, and the tab's
slot list (Launch, Rename, Delete), work the same way, ten slots per game.
A slot is about the size of a Spike 2 one once packed.

A load replaces the game in the run that is up, or **Launch** starts a new
run straight from the slot. They need the same `busybox-static` and `criu`
as Spike 2's, which the first Spike 3 setup on a PC fetches and builds;
without them the game still runs and the log says save states are off.

The differences:

- **Faster starts after an edit.** Changed videos, same-size pictures and sounds that keep their packed size load from the saved boot. Text, layout, game settings and a sound that makes the bank grow need a full boot, and the log says why.
- **Your own OTP key unlocks it.** The Emulate and Compare tabs stay locked
  until the key is on file; paste it in the key gate or point at a keyfile.
  The key is verified once and kept per user.
- **Guided Setup runs once at boot.** The emulated machine has no factory
  identity, so the game asks for Guided Setup; the app walks it for you and
  the game reaches attract in about a minute. Some titles list their
  switches in the playfield window instead of a cabinet photo.
- **A second screen gets its own window.** Fallout's Pip-Boy screen opens
  in a smaller window beside the game window.
- **Game display applies here too.** The game window takes the monitor,
  full screen or set window you picked, as on Spike 2.
- **Sharper picture** draws a Spike 3 game in 4K. Its own screen is 1080p
  already, so there is no 1080p to pick. **Make sharper videos…** works for
  these cards too, once the card is unlocked on the Extract tab.
  - A small picture shows the video being made, and the finished ones line up
    beside it.

## Stern SAM

*Windows, macOS, Linux*

Plays a Stern game from 2006 to 2014 from its code file (`.bin`): the
official one, or one you built. The file is only read.

- **It runs in PinMAME**, with no WSL and no container. If PinMAME isn't on
  the computer, the tab says how to get it.
- **The display is on the tab.** Click it, and the keyboard is the machine's
  buttons: 5 coin, 1 Start, the arrow keys for the flippers, F launch,
  B drain. The help lists the rest.
- **There is no ball physics.** Press the switches the ball would hit. Hold
  one with the mouse, or right-click to keep it closed.
- **The service menu works** as on the machine: Enter opens it.
- **Settings and high scores** are kept between runs.
- **The Avengers** checks its mechanisms for about 40 seconds before it takes
  Start. Press it early and the app presses it again until the game answers.

## Stern Whitestar

*Windows, macOS, Linux*

Plays a Stern game from 1999 to 2006 from its ROM zip: the original, or one
you built with Write. The zip is only read.

- **It works like Stern SAM**, in PinMAME, with the display, the switches and
  the keys on the tab.
- **The zip needs all of the game's ROM files.** If one is missing, the tab
  names it.
- **The coin door has three buttons.** Black (Enter) opens the service menu and
  picks a line. Green (+) steps on and Red (-) steps back. Outside the menu,
  Green and Red set the volume.
- **Changed sounds play.** Pick the zip Write made and you hear your own.

## Sega and Data East

*Windows, macOS, Linux*

Plays a Sega game, or a Data East game with a dot matrix display (Checkpoint and
later), from its ROM zip: the original, or one you built with Write. The zip is
only read.

- **They work like Stern SAM**, in PinMAME, with the display, the switches and
  the keys on the tab.
- **The zip needs all of the game's ROM files.** If one is missing, the tab
  names it.
- **You can press Start early.** A Data East game ignores coins and Start for
  its first seconds. The app presses them again until a ball is served.
- **Sega's coin door has three buttons**, like Stern Whitestar's: Black (Enter),
  Green (+) and Red (-). Frankenstein, Maverick, Baywatch and Batman Forever
  have Data East's instead.
- **Data East's coin door has two.** Black (Enter) opens the service menu and
  then moves one line. Green (+) turns around which way Black moves. Start
  changes the setting on the screen.
- **Changed sounds play.** Pick the zip Write made and you hear your own.
- **Not the older Data East games** with a letter display, such as Laser War.

## Stern Spike 1 and Chicago Gaming

*Windows via WSL2*

- **Faster starts after an edit.** The app keeps the game as it was after its
  last boot, and the next Start begins there. That takes 2 to 5 seconds
  instead of up to 40.
- **Spike 1:** changed pictures load this way, and so do sounds of the same
  length. Changed text, game code or sound lengths need a full boot.
- **Chicago Gaming:** changed sounds of the same length load this way. Changed
  boot pictures, game ROMs or sound lengths need a full boot.
- **The log says which one happened,** and why when it is a full boot.
- **Save states keep a moment you pick,** mid-game too, ten slots per game.
  Loading one also puts back the scores, credits and settings of that moment.
- **Always a full boot:** Pulp Fiction and multi-boot cards. Pulp Fiction has
  no save states either.
- **On a Mac** every Chicago Gaming start is a full boot, and there are no save
  states.

## Jersey Jack Pinball

*Windows via WSL2*

A JJP game is a native Linux program, so it simply runs: no CPU
emulation. Pick the game ISO, plug in the key and press Start.

- **The purple JJP USB security key is required.** The game's code is
  encrypted and the key holds its decryption key, so there is nothing to
  work around.
- **Keys are per title:** a Wonka key will not run Guns N' Roses. The tab
  tells a wrong key apart from one WSL simply didn't pick up.
- **Not sure which game a key is for?** Press **Find the key's game** in
  the Security key card. It starts each JJP image the app knows for a few
  seconds, with no window or sound, and picks the one the key opens, even
  for a key on another PC. Press it again to stop after the image it is
  trying.
- **Your project plays without a Write.** With a project open, Start plays the
  original ISO with your changed files over it. The ISO is not changed and no
  new one is built. Later starts prepare only the files you changed since.
- **The app remembers each key.** Every key has an ID of its own, so when
  a game gets past its key check, the app notes which game that key opens.
  Next time Find tries that game first, and a wrong-key message names the
  game the key is for. A key found on another PC is also named in that PC's
  key server, so every PC that borrows it sees its game.
- **Key on another PC?** Pick **On another PC** in the Security key card:
  Start borrows it over the network, Stop hands it back.
- **Key in your JJP machine?** It can stay there. On the Key Server tab choose
  **In the machine** and write the setup stick: it turns on remote access and
  makes the machine lend its key. Then type the machine's address and press
  **Use this machine's key in Emulate**; the machine shows SECURITY KEY MISSING
  while PAD has the key, and its game starts again when you press Stop.
- **The ISO is only read.** The game runs on a temporary overlay, thrown
  away on Stop, so every start begins clean.
- **The switch matrix** draws every switch, lamp and coil on the game's own
  playfield photograph. Click a switch to pulse it, right-click to hold
  it.
- **A ball feeder** answers the trough, so Start plays a whole game: serve,
  plunge, drain, next ball.
- **Fix stuck state** restarts WSL to clear a wedged run (about 15 s).

## Dutch Pinball

*Windows via WSL2, macOS in a container*

Plays The Big Lebowski or Alice's Adventures in Wonderland from the
machine's disk image.

- **The Big Lebowski** can take an update zip on top (the official one or
  one the Write tab built), laid over the image the way the machine
  installs it.
- **The first Start** copies the game out of the image (several GB, a few
  minutes). Later starts are quick, and both files are only read.
- **The switch window** shows every switch. Hold one with the mouse, or
  right-click to latch it.
