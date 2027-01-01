# Multi-boot cards

[← Back to the README](../../README.md)

The Multi-boot tab puts several complete games on one machine at once: the
stock code next to your own build, say. At power-up the machine shows a menu,
you pick a game with the flippers, and START boots it. You don't have to swap
cards.

![The Multi-boot tab: three games and a random pick on one card, the boot menu drawn as the machine will show it, with its countdown](../../docs/screenshots/multi-boot.png)

## At a glance

| | Stern Spike 2 | Jersey Jack | Barrels of Fun |
|---|---|---|---|
| You build | an SD card | an install stick, or the game's SSD | one `.fun` update file |
| Games | up to 16 in the menu | 2, same game version | stock + up to 3 builds |
| Random cards | Yes | No | Yes |
| Compact build | Yes | No | No |
| Run in emulator | Yes | Yes | No |

**What you need:** Windows with WSL2, or Linux. A Mac works too, with
[Docker Desktop](#building-on-a-mac).

## Stern Spike 2: making a card

1. **Add your images.** Each one is a full Spike 2 card image: the stock
   code, a card you built with this app, or another build. The **first image
   is the primary**. The card boots from its files, and the machine falls
   back to it if the menu ever fails.
2. **Dress each one up (optional).** Click **✎** on a row to give it a title,
   a subtitle, a picture or video clip, music, and a confirm sound. The
   dialog draws the card next to the fields, the way the menu will. Tick
   **Fill the whole tile** to let the picture or clip cover the whole tile,
   with the name drawn over it.
3. **Set up the menu (optional).** **Menu settings…** holds everything that
   applies to the whole menu, such as a **Background picture** behind it and
   **Background music** while it is up. See [Menu settings](#menu-settings).
4. **Check the size.** The strip under the list names the SD card size you
   need. See [Card size and Compact build](#card-size-and-compact-build).
5. **Build / flash card…** writes the card. It can also flash it onto an SD
   card in the same run. You pick the SD card in the next dialog, and nothing
   is written until you confirm.

The preview at the top of the tab draws the menu exactly as the machine will.
Use the flipper buttons under it (or the arrow keys) to move the highlight.
Tick **Sound** to hear the music and menu sounds.

**Run in emulator** opens the finished card on the Emulate tab, so you can
try the menu and each game on your PC first.

### On the machine

- The flippers move the highlight and START boots it.
- **The menu moves.** The highlight glides from game to game, and the game you
  start grows to fill the screen.
- A countdown boots the last game you chose if nobody presses anything.
- From five games on, the menu scrolls three at a time and shows a counter
  under the cards.
- **Back to the menu without switching off:** during a game, hold **BACK** on
  the coin door for 3 seconds. The machine restarts and the menu comes up, as
  at power-up. A card built with an older version of the app gets this the
  next time you **Apply to card** or rebuild it.

### Random cards

**Add image or random…** adds one menu card that boots a different game
each time, whether you pick it or the countdown does. It can roll between
games already on the card, or between games of its own, such as forty song
sets of one title that all look like one stock card.

- **Truly random** can give you the same game twice. A tick can stop it
  repeating the last one.
- **Shuffle** plays every game once before any repeats, like a music player.
- The card can show the games' logos fanned out, a big **?**, a slot reel, a
  picture of your own, and more. It has its own music and confirm sound.

**Base card + edits folder:** a song set doesn't need a whole card. Give the
tab the stock card plus a folder holding only the files that set changes,
and everything else is read from the stock card. This turns on Compact
build.

### Menu settings

| Setting | What it does |
|---|---|
| **Heading** | The line across the top: SELECT GAME CODE unless you change it. Leave it empty for no heading. |
| **Count the cards under them** | The `< 3 / 7 >` line under the cards (five cards or more). Untick it for artwork cards. |
| **Countdown says** | The word in `starting The Beatles in 9 s`. Your word also replaces LOADING while the game starts. |
| **Same text size on every card** | Draws every title at one size, so a long name doesn't end up smaller than its neighbours. |
| **Background picture** | A picture of yours behind the whole menu. It is cropped to cover the screen. |
| **Background music** | One song that plays the whole time the menu is up and starts over when it ends. A song over 5 minutes is cut there. An image with its own music plays that while it is highlighted, then the song carries on. |
| **Move / confirm sounds** | *auto* takes a click and a stinger from the primary image, *synth* makes tones, or pick a WAV. |
| **Countdown** | Seconds before the countdown boots. 0 waits for START. |
| **Hold BACK** | Seconds BACK (EXIT on some machines) must be held during a game to restart into the menu. 3 unless you change it; 0 turns it off. Not on Jersey Jack or The Big Lebowski. |
| **End the menu with a SETTINGS card** | See [The SETTINGS card](#the-settings-card). |

Every sound box has a **▶ Play** button so you can hear it on the spot. Each
sound list also offers the WAVs the menu already uses, so putting one clip
on every game is a quick pick from the list.

An image's confirm sound plays when you press **START** on it. Scrolling
plays the menu's move click.

### The SETTINGS card

When a game on the card has an adjustable color profile, the menu ends with
a gear card (on by default). On the machine, **Settings > Color
correction** lets you adjust each game's colors without a computer:
brightness, contrast, saturation, shades, and color levels per channel. A
test card on the glass shows the changes live. Then **Save for this game**
or **Save for every game**.

The new values take effect the next time that game starts. The game's files
on the card are never changed, and if anything goes wrong the game runs as
built. A card built with v1.60.x or older has no SETTINGS card until you
rebuild it.

### Editions: one game, no menu

For **every Stern Spike 2 game at its latest version** (not James Bond 007
Premium/LE, James Bond 60th or Star Wars Premium/LE, whose game programs
cannot grow), and on **Stern Spike 3** for Star Wars ELG 1.10, Fallout 0.81
and 0.82 and Transformers 0.96, a card can hold several
*editions* of one game, such as a Standard look and a 70th Anniversary look,
and skip the menu altogether. The operator picks the edition in the game's
own menu instead:

1. Make each edition as its own project from the same card. On each one's
   Write tab, **Name the editions...** gives them all the same names in the
   same order.
2. Add the images here with edition 1 first.
3. In Menu settings, tick **No menu: boot the edition the game's EDITION
   setting names**.

On the machine, set **EDITION** under *Adjustments > Machine Settings >
Attract Mode* (on a game whose Adjustments have *Standard Adjustments*: the
last row of that list). The chosen edition boots at the next power-up, and edition 1
boots if nothing has been set (on Spike 3, Attract Mode is under Machine
Settings too). All the editions share the game's settings
and high scores. The build refuses an image that is a different game or
version, or that has different edition names.

### Card size and Compact build

The strip under the list names the SD card size you need, and checks again
whenever the list changes. Click it to measure again. It also explains when
the card has to be bigger than the games: free space is kept so an image
can be updated in place later.

**Compact build** (off by default) stores files that the images share only
once. For example, three images of one title that needed a 32 GB card fit
on 16 GB. A song-set variant then costs only its changed songs.

### Two code versions on one card

You can put two code versions of a game on one card, say factory 1.17 beside
your own build on 1.16. It works, but there is a catch.

- **Each code version brings its own node board firmware.** Node boards run
  the flippers, coils and switches. Godzilla LE 1.16 has firmware 1.36.0 and
  1.17 has 1.44.0, so the machine can reflash its node boards every time you
  switch between them.
- **Some settings can reset.** A setting that only one version has goes back
  to its default when you boot the other one.
- **PAD tells you before you build.** It reads the firmware in every image you
  add and shows a note under the list when they differ. When you build, it
  asks **Build anyway?** first.
- **To avoid it, put every image on the same version.** Use **Update to** on
  the machine's row in **My machines** to move your changes onto the newer
  code, then put that card beside the factory one. See
  [Stern updates on a card made with PAD](stern-updates.md).

### Changing a card later

- **A card you built:** point the path box at it and every field fills in.
  A changed title, picture or setting is written in seconds, and a changed
  image writes only its changed files, in about a minute. You don't need
  to rebuild.
- **A new Stern release for the first image:** it goes into the same card
  when the release fits it, and only the files that differ are written. If
  it does not fit, a new card is built beside the old one. A stopped update
  is finished by running it again.
- **The card in the reader:** **From SD card…** reads just the boot menu
  (and writes your changes back onto that card), or reads the whole card
  into a `.raw` file.
- **Menu sounds on a loaded card:** a sound you leave unchanged stays as the
  card had it, even if its source file is gone.
- **A card someone else built:** it loads and draws its menu, but its files
  point at their PC. **Recover images…** writes each game back out as a
  normal card image, install ISO or update, whichever that maker uses. The
  pictures and sounds come out beside them, and from then on the card works
  like one you built.
- **What a recovered game looks like:** an added game on a Spike 1, Chicago
  Gaming, Barrels of Fun or Pinball Brothers multi-boot comes back on a copy
  of the first game's card or update. On The Big Lebowski only the added games
  can be written out, so get the stock game from Dutch Pinball.

> **A Stern update does not install by itself on a Stern card built here.**
> Every game on the card, Stern's own included, downloads the update and
> waits. To install it, press INSTALL twice in the service menu, or use a USB
> stick holding a file named `stern-update-ok.txt`. It installs into the game
> you booted, and on a compact card into every game that shares its files.
> See [Stern updates on a card made with PAD](stern-updates.md).

Every game on the card boots with its game-validation check switched off,
so a GAME VALIDATION ERROR from one game can't carry over to the next.

### Settings, audits and high scores

A Spike 2 machine keeps its settings, audits and high scores on the SD
card, in the card's data partition, apart from the game program. A
multi-boot card takes that partition from the **first image**, so which
card you start from matters:

- **To keep what your machine has now,** read your current SD card into a
  `.raw` (**From SD card…**, whole card) and make it the first image.
- **A fresh download from Stern** has none, so the machine starts from
  factory settings and runs its Guided Setup.
- **Every image of the same game shares them,** across code versions, the
  way a Stern update keeps them.
- **Keep its own settings and audits on the machine** and **Keep its own
  high scores on the machine** (✎ on an image) are two separate choices.
  An image can keep its own settings and still play into the high-score
  table it shares with the other images of the game, or the other way
  round. For example: an original with everything of its own, plus two
  variants that each have their own settings but one table between them.
- **Share with** under each tick puts the image in the same settings, or
  the same high-score table, as other images you pick: say two Original
  images on one table and four Heisei images on another, two of them on
  one set of settings too. Images are the same game when they run the
  same title (every Godzilla build, stock or modded, is Godzilla); images
  of different games never share.
- An image starts from a copy of the shared settings, or of the shared
  table, so reset its high scores once in the service menu when it gets a
  table of its own.
- **The same image more than once** is fine: add it again, say one copy
  per league or event. Each copy you add after the first comes in with
  its own settings, audits and high scores already ticked. Give each copy
  its own title so the menu tells them apart.
- **Copies of one image** take no extra room on the card with **Compact
  build** (Spike 2 only). Jersey Jack and Barrels of Fun take the same
  game twice as well, at its full size. The other platforms take each
  version once.

Flashing the whole card writes the image's copy over the machine's,
unless you tick **Keep the SD card's settings, audits and high scores**
in the flash dialog: it reads them off the card first and puts them back.
When only the menu changed, **Only the boot menu** is quicker and keeps
them too.

## Jersey Jack

The tab takes **two JJP install ISOs of the same game version** (for
example, the stock code and a retheme you built here). **Build / make
stick…** turns them into one multi-boot install stick.

- Install it the way you install any JJP stick, with the purple security
  key in. Like every JJP install, it wipes settings and scores.
- Use a USB port on the computer in the backbox. The cabinet's front slot
  can be thirty times slower.
- At power-up the flippers choose and START (or **Action**) boots. The
  volume buttons set the menu's volume. A maintenance reboot boots the same
  game again without the menu.
- **Back to the menu without switching off:** plug a USB keyboard into the
  computer in the backbox and press **Escape** during a game. The machine
  restarts into the menu.
- **Changing one game** on a multi-boot ISO you already made: open the ISO,
  replace the game and press **Build / make stick…**. The app writes only
  that game and the menu into the same ISO, in about two minutes. Changing
  only the menu takes under a minute, and an update that is cut short carries
  on when you start it again.
- The **Onto:** row can install straight onto the game's SSD in a dock on
  this PC, with no stick. On an SSD that already has the install, **Write:**
  can replace only the boot menu or only one game, and keeps the settings
  and scores.

- **Settings and high scores:** the games share them. Tick **Keep its own
  settings and audits on the machine** or **Keep its own high scores on the
  machine** (✎ on a game) and that game gets its own, which start as a copy of
  the shared ones. Volume, prices, credits, coil strengths and network settings
  are the machine's, whichever game runs.
- **When a new version comes out,** press **Update to** on the machine's row in
  **My machines**. The new version is written into the same ISO. The other
  game and the menu stay.
- The machine is on the network while the menu shows, a few seconds after
  power-up.

Both games must be the same game version because they share one settings
partition. The tab refuses a mismatch and tells you why.

## Barrels of Fun (Labyrinth)

The tab takes the stock `.fun` plus up to three more builds of the same game
(a mod such as the Sarah code, say). **Build update…** writes one `.fun`
under the game's own name (`lab.fun` for Labyrinth).

- Copy it onto a FAT32 USB stick and install it like any Barrels of Fun
  update. The menu appears from the next power-up.
- The flippers choose, START or LAUNCH boots, and the countdown boots the
  last build you chose.
- Each card can have a picture or video clip, music and a confirm sound, and
  **Add random over the images above…** adds a random card. *auto* uses each
  build's own title video and music.
- Every build after the first is stored as its difference from the first, so
  the file stays under FAT32's 4 GB limit. The stock and Sarah code together
  come to about 3.2 GB. The size strip tells you if it won't fit.
- **Settings and high scores:** the builds share them. Tick **Keep its own
  settings and audits on the machine** or **Keep its own high scores on the
  machine** (✎ on a build) and that build gets its own, which start as a copy
  of the shared ones. Credits, volume, prices, coil strengths and network
  settings are the machine's, whichever build runs.
- **When a new version comes out,** press **Update to** on the machine's row in **My machines**. It writes a new
  `.fun` beside the old one, with the new version in it. Your other games, titles, pictures and menu settings stay.
- The machine is offline while the menu shows. The game turns the Wi-Fi on when
  it starts.
- **Back to the menu without switching off:** during a game, hold **EXIT** on
  the coin door for 3 seconds. The machine restarts into the menu.
- A normal update from a stick is not installed over the menu: the game
  carries on and the stick gets a note saying why. To install one anyway
  (the menu and its builds go), put a file named `bof-update-ok.txt` on the
  stick beside it.

| Game | Supported |
|---|---|
| Labyrinth | Yes |
| Dune, Winchester | Not yet (they update differently) |
| Bon Jovi | No (its updates are signed) |

## Dutch Pinball (The Big Lebowski)

The tab takes the stock version plus more builds of the game, and **Build update…** writes one update zip, `TBL-v<version>.zip`.

1. **Install it.** Copy the zip onto a USB stick, then in the service menu pick **USB update** and install it.
2. **Switch to it.** Service menu, **Version Select**, the new version, **YES**. The game restarts into the menu.
3. **Every power-up**: the flippers choose, START boots, and the countdown boots the last build you chose.
4. **Back to the menu without switching off:** Version Select in the service menu, as in step 2.

- All the builds share one set of settings and scores, carried over from the version you switched from.
- If anything goes wrong, the machine starts the stock version.
- **When a new version comes out,** press **Update to** on the machine's row in **My machines**. It writes a new
  update beside the old one, with the new version in it, and your other games, titles, pictures and menu settings stay.
  Install the new stock version on the machine first.
- To take the menu away, Version Select another version and Delete the menu's version and its builds.

## American Pinball

The tab takes up to seven versions of one game (the maker's own, or mods you built here),
and **Build update…** writes one update, such as `lov-gamecode_multi.pkg`.

1. **Install it.** Copy it onto a USB stick as the only update there, and run the
   machine's own code update.
2. **Every power-up**: the flippers choose, START boots, and the countdown boots the
   version you chose last.
3. **Back to the menu:** switch the machine off and on.

- The first version travels whole, and the machine falls back to it if anything goes wrong.
  Every other version carries only the files it changes.
- Each version keeps its own settings and scores. They start as a copy of the first
  version's.
- **When a new version comes out,** press **Update to** on the machine's row in **My machines**. It writes a new
  update beside the old one, with the new version in it. Your other games, titles, pictures and menu settings stay.
- The machine unpacks the update beside the game before it replaces it. The size strip says
  how much free room that takes.
- Pick full updates. An update that holds only part of a game is refused.
- Installing a normal update afterwards takes the menu away. The other versions' settings
  stay on the machine and come back with the next multi-boot update.

## Pinball Brothers

The tab takes up to seven versions of one game, and **Build update…** writes one update,
such as `pbap_multi.upd`.

1. **Install it.** Copy it onto a USB stick as the only `pb*.upd` there, plug it in and
   switch the machine on.
2. **Every power-up**: the flippers choose, START boots, and the countdown boots the
   version you chose last.
3. **Back to the menu:** switch the machine off and on.

- Each version keeps its own settings and scores. They start as a copy of the first
  version's.
- Pinball Brothers sends whole updates (gigabytes) and small ones that hold only what
  changed. Put a whole one first and the small ones are laid over it. A list of small ones
  only is laid over the game already on the machine.
- A normal update installed later goes into the first version, and the menu stays.
- **When a new version comes out,** press **Update to** on the machine's row in **My machines**. It writes a new
  update beside the old one, with the new version in it. Your other games, titles, pictures and menu settings stay.
- **To take the menu away**, put a text file named `pinball.conf` on an empty USB stick with
  the one line `gamedir=/game/abba` (or `/game/alien`, `/game/queen`), plug it in and switch
  the machine on.

| Game | Supported |
|---|---|
| Alien, ABBA, Queen | Yes |
| Predator | No: that machine starts its game another way, with no place for a menu |

## Spooky Pinball

The tab takes a game's stock update plus more builds of the same game (a mod you made
here, say). Halloween and Ultraman are one machine, so those two can share one menu.
**Build update…** writes one update of the game's own kind (a `.scooby`,
`.beetlejuice`, `.looney`, `.ed`, `tcm-*.pkg`, `code_*.pkg`, `rm-gamecode-*.pkg` or
`ac-gamecode.pkg`), under the stock update's own name, into the folder you choose.

1. **Install it** the way every update of that game is installed, from a USB stick.
2. **Every power-up**: the flippers choose, START boots, and the countdown boots the
   build you chose last.
3. **Back to the menu without switching off:** during a game, hold **BACK** on the coin
   door (**EXIT** on Rick and Morty and Alice Cooper) for 3 seconds. The machine restarts
   into the menu.

- The first row is the stock build: it travels whole, and the machine falls back to it if
  anything goes wrong. Every other build carries only the files it changes.
- Settings and scores follow you from build to build. Halloween and Ultraman on one
  machine each keep their own settings and scores.
- **When a new version comes out,** press **Update to** on the machine's row in **My machines**. It writes a new
  update beside the old one, with the new version in it. Your other games, titles, pictures and menu settings stay.
- Beetlejuice installs an update that is not Spooky's own only in its developer mode, as
  with any Beetlejuice mod.
- Alice Cooper's Nightmare Castle restarts once by itself after the install; the menu shows
  from then on.
- Texas Chainsaw Massacre has about 6 GB free, room for about two builds. The size strip
  shows what the update needs.
- Installing a normal update afterwards takes the menu away.

| Game | Supported |
|---|---|
| Beetlejuice, Scooby-Doo, Evil Dead, Texas Chainsaw Massacre, Looney Tunes, Halloween, Ultraman, Rick and Morty, Alice Cooper's Nightmare Castle | Yes |
| America's Most Haunted, Rob Zombie, Domino's, Jetsons | No: the game board holds one game, and only the game can read the flippers |

## Stern Spike 3

Pick a Spike 3 card in the app and the Multi-boot tab takes Spike 3 card images
(`.raw`): Stern's own, or ones you wrote here, say the stock code and your build, or
two versions of a game. **Build / flash card…** writes one SD card image the same size
as the first one (64 GB) and can write it to an SD card.

1. **Flash it** onto a 64 GB (or bigger) SD card and put it in the machine.
2. **Every power-up**: the flippers choose, START or ACTION boots (on a cabinet with no ACTION button, START), and the countdown boots
   the image you chose last. NEXT, PREVIOUS and SELECT on the coin door do the same.
3. **Back to the menu without switching off:** during a game, hold **BACK** on the coin
   door for 3 seconds. The machine restarts into the menu.

- Building needs your own board's Spike 3 key, the one Extract and Emulate use.
- The first row's card is the base: the new card keeps its boot and system partitions
  unchanged. Every image runs on that system.
- The flippers and START work about 4 seconds after the menu appears, and only while the
  coin door is shut. The line under the pictures always names the buttons that work.
- The menu plays music and move and confirm sounds; *auto* and *synth*
  both make tones for move and confirm on Spike 3.
- All the images share one set of settings and audits unless you choose otherwise: an
  adjustment made in one image applies in every image, and the audits add up across
  them. Tick **Keep its own settings and audits on the machine** (✎ on an image) and
  that image keeps its own. The first time it boots, it starts from a copy of the
  shared ones.
- **High scores** are shared too, unless you choose otherwise. Tick **Keep its own high
  scores on the machine** (✎ on an image) and that image gets its own high-score table:
  a score earned in it stays in it when you boot another image, and comes back when you
  boot it again. **Share with** puts several images on one table.
- A new high-score table starts as a copy of the scores already on the machine, so reset
  its high scores once in the service menu.
- If anything goes wrong, the machine starts the first image.
- **Compact** (beside the size bar) keeps a file that several images have only once,
  so more images fit. Two versions of a game, or the LE and Pro of one, share most of
  their files: Pokemon LE 0.88 and Pro 0.88 share about 4 GB.
- **Load card** reads a card you built here back into the list, from the card file or
  from the SD card in the reader. Change it and **Update in place** writes only the
  images that changed, onto the same card.
- **A new Stern release:** use **Update to** on the machine's row in **My machines**.
  A release for the first image brings its new system partitions with it. A stopped
  update carries on when you run it again.
- **Recover** turns each image on a card back into a card of its own, named after the
  card it came from. It keeps the multi-boot card's boot and system partitions.
- The menu can carry a **TEST CARD** entry with the Test card tab's pictures, videos and
  scenes.
 **Show the preview** on that tab runs the menu on this computer: step
  through it with the flipper, Start and Action buttons before you build a card.
- **Send to machine** puts a multi-boot card on a machine over remote access, without
  taking the card out.
- **Run in emulator** boots the card on the Spike 3 emulator, menu first.
- Building a Spike 3 card needs Windows with WSL2, or Linux.

## Changing a multi-boot you already made

This works for Barrels of Fun, Dutch Pinball, American Pinball, Pinball Brothers,
Spooky, Chicago Gaming and Stern Spike 1. Load the file or card on the Multi-boot
tab, change its games or its menu, and press the Build button.

- **Only a changed game is packed again.** The other games are taken over from the
  file as they are. A new title or picture takes seconds.
- **A game you didn't change can be missing from this computer.** On American
  Pinball, Pinball Brothers, Spooky and Barrels of Fun a new first game still needs
  every game's own file, because the others are stored as their difference from it.
  On the first three, a change to another game needs the first game's file too.
- **An update file is replaced only once the new one is finished.** If the update
  stops, the old file is still there and still works.
- **A card is changed directly.** If the update stops, don't use the card yet. Press
  the button again and it carries on.
- **The Big Lebowski's file gets a new name** with a new version number, because the
  machine only installs versions it doesn't have yet.
- A multi-boot made by an older PAD gets every game written again the first time.

## Building on a Mac

The tab's tools are Linux tools, so on a Mac the app runs them in a Linux
container. **Docker Desktop** must be installed and running. If it isn't,
the tab tells you which of the two is wrong and writes nothing.

- The first card you write downloads the container, about 450 MB: a minute or
  two on most connections. After that it is reused, and an app update that
  changes it downloads only the parts that differ.
- If the download doesn't work, the app builds the container on your Mac
  instead. That can take ten minutes or more on Apple silicon.
- No password is asked for.
- **Images on another disk** (under /Volumes) need sharing with Docker. Colima shares only your home folder, so the Log stops before writing and gives the two Terminal lines that share it.
- The preview, the size strip and reading a card all work without Docker.
