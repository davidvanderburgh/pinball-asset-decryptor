# Using the app

[← Back to the README](../../README.md)

A walk through the app from launch to a finished card. Emulating a game
and multi-boot cards have pages of their own: [Emulate](emulate.md) and
[Multi-boot cards](multi-boot.md). New to the app? [Getting started: your
first mod](getting-started.md) is a shorter walk through one song swap, and
[Common problems](common-problems.md) lists what new users run into.

**A mod is four steps, one tab each:**

1. **Select card**: pick the card image.
2. **Extract**: copy its files into a project folder.
3. **Replace**: swap the sounds, videos, pictures and text you want.
4. **Write**: build a new card image, then flash it.

The **?** in the top bar opens the tips for the tab you are on.

## Getting started

- **The Getting started page** opens the first time the app starts: a short
  video and a few steps for each common job (extract a card, swap a song,
  build and flash, write an image to an SD card, a multi-boot card, trying
  it in the emulator, moving mods to a new game version). **Getting started**
  in the top bar brings it back, and a tick on the page
  opens it at every start.
- **Show me** on that page walks you through a job on the real screens. It
  lights the control to press, waits for you, then moves on. **Leave** stops
  it, and asks whether to keep what you picked.
- **Find anything:** press Ctrl+K (Cmd+K on a Mac) or the magnifier at the
  top right. Type a few words to go to a sound, video, picture, text line,
  setting or action.
- **To always see the names of the top bar's icons**, tick **Always show button
  names in the top bar** under **Appearance** in the gear menu. Off by default:
  a name slides out when you point at its icon. In a narrow window, names that
  don't fit stay icons.
- **To keep the top bar clean**, untick **Show Getting started in the top bar**
  on the page or under **Appearance** in the gear menu. **Getting started…** in
  the gear menu still opens the page.
- **The loading screen** is a pinball bouncing among lit-up bumpers, targets
  and slingshots, which fade in over three seconds. They are placed at random,
  so it is different every time. When the app is ready, it opens up from the
  ball.
- **The screensaver** shows a pinball table playing itself when nobody
  has touched the app for 10 minutes. It is off by default: tick
  **Screensaver after 10 minutes** under **Appearance** in the gear menu. It
  stays away while a job, the emulator or a dialog is open, and when your
  system is set to reduce motion.
- **Play mini-game** at the bottom of the gear menu lets you play one of those
  tables. The left and right arrow keys (or Z and /) are the flippers. Hold Space for about half a
  second and let go to land the ball in the lanes at the top.
- **To change a table's colors and picture**, press S or **Style** while you
  play. The loading screen and the screensaver use that style too.
- **Tables differ in more than their layout.** Some are wide, and some have a
  third or fourth flipper up on the sides, worked by the same two keys. A
  table can also have a ramp, a captive ball, a magnet or a spinning disc.
- **To hear the game**, press E for **Sound** or M for **Music**. Both are off
  until you turn them on, and the app remembers your choice. The loading
  screen and the screensaver are always silent.
- **To play the same table again**, type its number in the Table box. N makes
  a new table.
- **The picker** shows a card per manufacturer with its games. A greyed,
  struck-through game can't be decrypted yet (Spooky's Total Nuclear
  Annihilation: its key is unknown). Click a card to open that
  manufacturer.
- **My machines** (top bar) opens its own page: one row per machine
  you own, with its card or file, its projects and the build it runs.
  Each row can open the project, extract, write, or change and rename the
  machine, or transfer its mods to a newer build.
- **Plays and coins** (Stern Spike 2 and 3, Jersey Jack, Pinball Brothers, Barrels of Fun, Spooky, American Pinball and Dutch Pinball): the row's **More** menu shows what the machine has counted, such as plays, ball times and coins, now and over time.
  PAD reads the counts over remote access, with each settings backup or with **Read now**. On a Stern, the latest games or coins can be missing until the machine saves them.
- **Service log** (every machine on My machines): the row's **More** menu keeps what you did to the machine: cleaned, waxed, new rubbers, new balls, or a repair with a note.
  Set how many plays or months each job lasts. When one is up, the row says what is due, and **Phone alerts** can tell your phone.
- **Done** in the service log logs a job and starts its count again. Removing a machine deletes its log.
- **Plays for the service log:** PAD reads them by itself where **Plays and coins** works. For any other machine, or one with no network, type the number the machine shows now and then.
- **High scores** (American Pinball, Barrels of Fun, Dutch Pinball, Jersey Jack, Pinball Brothers, Spooky and Stern Spike 2 and 3, with remote access, on My machines and under **Machine care**): **Read the scores** lists them, to change the initials on one or remove it.
  The machine is backed up first, and **Undo the last change** puts it back. Some of the game's own scores can't be removed.
- **Adding a machine:** add one by the card image it runs (a machine remote access found on
  your network is offered there), and tick "Check for new game code once a
  day" to hear when a newer build is out. **Check now** looks right away,
  with or without that box.
- **Power on and off:** put a machine on a smart plug (Home Assistant, Shelly or Tasmota) and its row gets an On / Off button.
  Set it up with **Smart plug and schedule…** in the row's **More** menu. The phone page has the button too.
- **Power schedule:** pick days and times, and the machine goes on and off by itself while PAD is open.
  PAD never switches a machine off while it writes a card, or while it knows a game is being played: the schedule waits for the end.
- **House rules** (every maker, on a machine with remote access): save sets of settings such as Family, Party and
  Tournament, with their own balls per game, extra balls, ball save, tilt warnings and volume. Pick **Switch house rules to** in the
  row's **More** menu, or tap a set on the phone page.
- **A house rules switch** starts the game again, which takes about a minute, and keeps high scores and audits.
  A Chicago Gaming game changes at once and keeps running. Write or Send its card once more first, if PAD asks for that.
- **A game without the exact value** gets the nearest one it has. PAD names the settings a game doesn't have.
  The volume is one scale from 0 to 63, and the window shows what it is on that machine.
- PAD refuses the switch during a game it knows of, and asks first when it can't tell.
- **Change the sets** with **House rules…** in the same menu. It can also make the phone page ask for a PIN: the Play times PIN
  on a Stern machine's card, or four digits you type in the window for the other makers.
- **Add by name…** adds a machine PAD has no card for, of any age or maker, to switch its power.
- **Build updates overnight** (off by default) gets a newer
  build ready while you sleep. Leave PAD open: between 1:00 and 6:00 it
  downloads the new code, moves your changes onto it and builds the new card
  or update file. Your own file stays as it is, and nothing goes to the machine until you
  press **Use this build**.
- **Get 1.17** shows on a machine when newer code is out. It downloads the
  new version from the maker into a folder you pick, and a stopped download
  carries on where it was. You then choose what to do with it:
  - **Update to** moves your project onto it, when the machine has one.
  - Stern: **Send to machine** or **Build / flash SD card**. You can also get
    the update for a USB stick. A Stern machine that was only found on your
    network has the button too.
  - Jersey Jack: **Make USB install stick**.
  - Spooky, Barrels of Fun, American Pinball, Dutch Pinball and Pinball
    Brothers: **Copy to USB stick**.
  - Chicago Gaming: **Build / flash SD card**.
  - Most Pinball Brothers updates hold only the files that changed. If your
    machine needs an older update first, the app gets that one and tells you.
    To put such an update on your project, use **Apply Delta** on the
    **Write** tab.
  - Pedretti has no **Get** button, and neither does Alice's Adventures in
    Wonderland. Download those from the maker yourself.
- **Update to 1.17** shows on a Stern Spike 2 row when newer code is out:
  let the app download the new card image from Stern, or pick one you have,
  and the app carries the machine's whole project onto it: replacements, text, modes, add-ons
  like co-op, split flipper and practice, the Service menu rows, settings,
  themes and changes to the game's own modes. The project's own files
  (random clips, music mode files, pictures) go into the new project too,
  and it says what can't be carried before it builds anything.
- **On the other makers** (Jersey Jack, Spooky, Pinball Brothers, Barrels of
  Fun, American Pinball, Dutch Pinball, Chicago Gaming and Pedretti) the
  same button takes the maker's new install ISO, update file or card image.
  Your sounds, pictures, clips, text, settings and modes move onto it and it
  is built. A small patch that holds only the changed files goes on with
  **Apply Delta** instead.
- **When the update doesn't fit** the new card at its own size, the card is
  built for the smallest SD card size that holds it, and the result says
  which size the machine needs. On a multi-boot card every image of that
  game is updated and the other games stay as they are.
- **Putting the update on the machine:** Send to machine, or Build / flash
  SD card with Keep the card's own settings ticked, keeps its settings,
  audits and high scores. A card built here refuses Stern's own updater.
- **Prerequisites** sit in a row at the top: green ✓ or red ✗ per tool, with
  an install hint on hover. Once all are green the row tucks itself away.
- **The ⚙ settings menu** (top right) keeps the theme, language and zoom,
  the update check, autosave, logs, AI agents, disk space, the
  prerequisites and the downloaded voice models. Every choice and on/off
  switch is in a submenu (▸).
- **The app remembers** the manufacturer you last used and opens straight
  into it. **< Back** returns to the picker.

## Select card tab

**Browse…** to a card image or update file, or read an SD card in a reader
(that needs Administrator on Windows).

- **Is it the right card?** For a Stern Spike 2 card the page shows what
  the machine shows as it starts: the game's loading screen, or a
  multi-boot card's menu.
- **A multi-boot from any maker** shows its boot menu and names its games
  here. The Multi-boot tab loads it, and My machines names the games on its row.
- **Card details** lists firmware, edition, games, asset counts and
  partitions. **Copy** is for bug reports.
- **Official release** (Stern Spike 2) says whether the card is Stern's
  own release or a changed one. After an extract, a deeper check shows the
  verdict in the project's *Stock* row.
- **Another manufacturer's file?** The badge under the box says
  *Looks like &lt;game&gt; (&lt;manufacturer&gt;) — click to switch*, and keeps
  your path.

### What works without an extract

| Tab | Straight from the card |
|---|---|
| Partitions, Compare, Emulate, Multi-boot | Yes |
| Write | Yes on Stern, JJP and CGC (flash an existing image). Others need an extract. |
| Replace tabs, Mod Pack | No. They need an extract. |

Tabs that need an extract show a lock. They still open, under a banner
saying what is missing.

### A card for another project

Pick a card while the open project holds a different card's extract, and
**New project** opens, filled in for the new card. **Stay in
&lt;project&gt;** keeps the open one. A card that already has a project opens
that project instead.

## Extract tab

Choose an output folder and press **Extract**. That folder becomes your
project: the Replace, Write and Mod Pack tabs all work out of it.

- **Work while it runs.** The Audio, Video, Images and Text tabs open before
  Extract ends. You can pick replacements for files still **Waiting…**, and
  **Play** gets that file next. Write needs a finished Extract.
- **Which game is this card?** In **From SD card** mode (Stern Spike 2)
  the line under the dropdown names the game on the card, read in place.
  Plug cards in one by one to sort a stack.
- **Save card as image…** copies the whole card into one file. The card's
  unused space is left blank. Take this backup before you mod a stock card.
  - **Stern:** the button is in **From SD card** mode and saves a `.raw` file.
  - **Chicago Gaming:** it is in **From card** mode and saves an `.img` file
    you can extract. Cactus Canyon is only sold on
    a card, so start there.
  - It checks the free space first and won't save onto the card it reads.
  - The file only gets its name once the whole card is read, so a
    cancelled read can't pass for a backup.
- **Save machine logs…** saves the logs a machine keeps on its SD card or SSD
  into one small zip. Nothing on the card or SSD is changed.
  - Use it when a machine freezes, restarts or won't start, and attach the
    zip to a problem report.
  - Switch the machine off, take the card or SSD out and plug it into this PC
    with a reader or a USB adapter.
  - **Stern, Jersey Jack, Dutch Pinball, Chicago Gaming:** the button is on
    the **Select card** tab beside the drive list, once you pick **From SD
    card**, **From SSD** or **From card**.
  - **Pinball Brothers, Spooky, American Pinball, Barrels of Fun, Pedretti:**
    it is beside the file box on the **Select card** tab.
  - A Stern Spike 3 card is locked, so add its OTP key first.
  - On a Spike 3 multi-boot card the zip also has the boot menu's log of its last two starts.
  - Rob Zombie, America's Most Haunted, Domino's and Jetsons keep no logs on
    their cards.
  - A Chicago Gaming machine that runs from the storage on its board keeps
    its logs there. Use **Save the logs** on the Network tab for those.
  - Do it before you write a new image to the card or SSD. That erases the
    logs.
- **Leave `.checksums.md5` alone.** It is how the Replace tabs and Write
  tell what you changed.
- **Source control** gets the project ready for a team to keep in Git,
  Mercurial or Perforce. **Git: .gitignore only** is the default: every
  extract writes a `.gitignore` that leaves out the build output, logs,
  caches and this PC's settings, so a repository holds the assets and
  your edits. It makes no repository.
  - **Git: .gitignore + git init** also makes the repository, and sends
    videos, sounds and pictures through Git LFS when it is installed.
    Nothing is committed for you.
  - Perforce uses `.p4ignore` once `P4IGNORE` is set to it.
  - Your own lines in the ignore file, outside the app's marked block,
    are kept. **None** writes nothing.
- **Re-extracting overwrites your edits** (after a confirmation). Use one
  project folder per firmware version.
- **"The source image has changed"** means the card image is no longer the
  file you extracted from, so the *Original* names on the Replace tabs may
  be wrong. Re-extract, or **Dismiss** it for that image.

**Editing files by hand** works too: drop your version over the original
in the project folder and Scan shows it as changed. On Barrels of Fun, edit
the friendly copies under `pck/_EDITABLE ASSETS/` (`.wav`, `.webp`, `.ogv`,
`.ttf`); Write turns them back into the game's own formats.

## Replace Audio tab

Pick a new sound for any slot. Almost any file works (mp3, wav, ogg, flac,
m4a…), and it is fitted to the slot's codec, rate and loudness when you
build.

- **Voice studio…** makes a callout in the app. Type a line and a stock voice on
  your computer speaks it, or record one from a microphone. Drag the two handles
  to the part to keep, then **Use in this slot**.
  - The voices are a 172 MB download the first time, and work offline after that.
  - The takes are kept in the project's `Voice studio` folder.
- **Find voices** listens to every callout and groups them by who is speaking. It
  runs on your computer and sends nothing out.
  - Name a voice once and all its lines have the name, in the **Voice** column.
  - Pick a voice to show only its lines.
  - **Replace lines…** replaces them together, from a folder of your recordings
    or spoken by a stock voice.
  - One character can come out as several voices. Give them the same name to make
    them one. Right-click a line to move it to another voice.
- **EQ...** opens an equaliser and compressor for the replacement. **Match the stock sound** sets it to sound like the sound it replaces. The curve at the top shows what the settings do, over the tone of both sounds.
- **Use part of a song...** (right-click a sound, or **Use part...** above the replacement) keeps only a section of a song, such as 29 seconds from the middle.
  - Type where it starts and how long it is, or drag the ends on the waveform. **Play** plays that part round and round until you press **Stop**, also while you move it.
  - **Snap to the beat** puts the ends on a beat of the song when you drag them. It is on by default; hold Alt to put them anywhere. A time you type is used as it is.
  - **As long as the original** makes it the length of the sound it replaces.
  - The part is saved in the project's `Cut songs` folder. Your own file is not changed.
- **Mix desk...** (right-click a sound, or **Mix...** above the replacement) joins several sounds into one, such as a medley of three songs with a callout over it.
  - Put sounds in the row with a cut or a crossfade between them, and lay others over it. Each part has its own loudness and fades.
  - The mix is saved in the project's `Mix desk` folder. Open it on the same sound again to change it.
- **Make a sound…** makes a new effect or a piece of music from your words. See [Making a sound](#making-a-sound).
- **Split vocals and music...** (right-click a sound) makes two files from a song: the vocals on their own, and the music without them. Both are saved in the project's `Split songs` folder, and either one can be the replacement. Each part shows its waveform with level bars as it plays, and a click on it jumps to that spot.

![The Replace Audio tab: 2,540 sound slots from a Godzilla LE card with a spectrogram preview of the selected sound](../../docs/screenshots/replace-audio.png)

### Making a sound

**Make a sound…** makes an effect or a short piece of music from a description.
It is above the replacement and on the right-click menu, for every maker with
the Audio tab.

1. Say what makes the sound and what it is like: "a heavy coin dropping into a
   metal slot, short echo". English works best.
2. Pick **Effect** or **Music**, and the length. It starts at the length of the
   game's own sound and can be 0.5 to 120 seconds.
3. The window says how long this PC needs before you start. You get three takes.
4. Play them, then press **Use as replacement** on the one you want.

- It is good at effects and instrumental music. It cannot speak or sing words.
  For a spoken line, use **Voice studio…**.
- An effect starts right away, without silence before it.
- The first effect and the first piece of music each download their part once
  (1.7 GB each). A stopped download carries on where it was. After that it works
  without the internet, and nothing is ever uploaded.
- The processor does the work, so a graphics card makes no difference. On a fast
  PC three 20 second takes are done in less than a minute.
- You can close the window while it works. **Make a sound…** opens it again.
- The one you use is saved in your project's `Made sounds` folder.
- It needs 4 GB of memory, and Windows, a newer Linux such as Ubuntu 24.04, or a
  Mac with an Apple chip.
- Sexual descriptions are refused.
- Powered by Stability AI. It uses
  [Stable Audio 3 Small](https://stability.ai/community-license-agreement).
- What you make is yours to use and share. If you or your company earn 1 million US
  dollars or more a year, that license asks you to get one from Stability AI.

### Splitting a song

- Your PC does the work: no account, and nothing is uploaded.
- The first split downloads the song splitter (about 180 MB).
- On Windows, a graphics card with 4 GB of memory or more does the work, whoever made it. That adds 25 MB to the download.
- If the card can't do it, your processor does the split instead. A card that fails is not used for splitting again.
- It needs about 5 GB of free memory, and takes a few minutes at most on most PCs.
- It uses [Demucs](https://github.com/facebookresearch/demucs) and [ONNX Runtime](https://github.com/microsoft/onnxruntime), both under the MIT license.

### Finding and naming sounds

- **Type** filters the list to Music, Sound FX, Callouts or Other, where
  the extract names them.
- **Show unused** (Stern): ticked (the default), the list shows every
  sound; unticked, it leaves out sounds that no request in the game code
  plays (Requests shows **None**).
- **Sound Test names** (Stern): on titles with a Sound Test menu, sounds
  arrive named by the game itself (`idx0091 - SE FX MATCH.wav`).
- **Rename** a slot (right-click > **Properties…**). The name follows the
  sound itself, so later extracts, even of a newer version, name it again.
- **Comment** on any sound (right-click > **Properties…** or **Comment…**).
  Comments are kept in the extract's `callouts.csv`, show in a Comment
  column, and the search box finds them.
  If you edited the comments in `callouts.csv`, **More > Update comments
  from callouts.csv…** reads them back in.
- **Show comments**: untick it to hide the Comment column (the search
  still finds comment text); the choice is remembered.

### Listening

- **Original** and **Replacement** play side by side, each with its own
  spectrogram. Starting one pauses the other.
- **While a sound plays**, a playhead moves over its waveform and level bars
  show how loud each channel is.
- **Play sequentially** plays down the list on its own, following your
  sort, search and filter.
- **Play replacements** plays your replacement wherever a row has one, so
  the list sounds like the built card.

### Longer and shorter sounds (Stern Spike 2)

Each replacement plays at its own length, longer or shorter than the
sound it replaces. This is always on; there is nothing to tick. On a
Direct-SD write a longer one is trimmed to the sound it replaces and a
shorter one padded with silence to its length instead.

- Your clip is added at the end of the sound bank; every other sound is
  untouched. It needs an image build, not a direct SD write.
- **Shorter:** a clip at least 0.1 s shorter than the original ends where
  your audio ends, so the next callout comes sooner and a song loops or
  moves on sooner. A sound with files to play in turn keeps the original's
  length.
- **Room:** longer sounds go into extra sound banks beside the main one,
  and the machine has to hold the main bank and the banks it plays from in
  its memory (see [How much audio fits](#how-much-audio-fits-stern-spike-2)).
  They also share the games partition with videos (see
  [SD card size](#sd-card-size-stern-spike-2-and-spike-3)).
- **When room runs short**, longer sounds are trimmed to fit, and the log
  names each one. Right-click a song > **Keep this song whole if the bank
  fills up** to fit it first.

### Leaving sounds out of the game (Stern Spike 2)

A game's sound file can be 2,147 MB at most, and some come close to that:
Dungeons & Dragons LE 1.11 has 5 MB left. Leave out the sounds you don't need
and your own can have their space.

- Right-click a sound > **Leave out of the game**. Its Replacement column says
  **Left out of the game**.
- To leave out many at once, select them first. Shift+click selects a range,
  Ctrl+click adds one, and Ctrl+A selects every sound the list shows.
- The top of the page says how many are left out and how many MB that frees.
- The build takes their audio off the card. The game plays nothing where it
  asks for one of them.
- **Show: Left out** lists them. Untick the menu entry to put one back. Your
  project folder keeps every sound.
- A sound you gave a replacement plays the replacement.
- A sound one of your own modes plays stays in the game. The Write tab names
  the mode and the sound before you build.
- When two sounds share the same audio, it stays on the card until both are
  left out.
- It needs an image build, not a direct SD write.
- Nothing is left out unless you pick it. **Requests** in the list says how
  many places in the game ask for a sound, and **None** means no place does.

Spike 3 games have no limit on their sound file, so there is nothing to leave
out there.

### Music modes (Stern Spike 2)

One card can carry more than one set of sounds, and the machine's service
menu picks the set: **Music Mode** under Adjustments > Machine Settings >
Audio Content.

- **Where:** the latest version of each game, except James Bond 007
  Premium/LE, James Bond 60th and Star Wars Premium/LE (their game
  programs cannot grow).
- **Add a file:** right-click a sound > **Music modes** > **Mode 2 (Custom
  A): choose a sound…**. Modes 2 to 4 are offered; **Add a music mode…**
  goes up to 8.
- **Mode 1** is the sound as it plays now. A sound with no file for the
  chosen mode plays its mode 1 sound.
- **Name the music modes…** puts the names in the setting's help line on
  the machine.
- **Length:** a mode file plays at its own length, as a replacement
  does. **Loudness** is set per mode file (**Music modes** >
  **Loudness of mode 2's sound…**).
- **Songs in parts:** where a song is a short opening plus a longer
  unnamed part, a file for the opening replaces the whole song.
- **Sharing:** **More** > **Save the music modes to a file…** makes a .zip
  another project can load. Extracting a card built with music modes
  brings them back.
- **Lost music modes:** **More** > **Find lost music modes** puts back modes that
  an earlier version dropped when it renamed a sound. It looks in the project's
  settings and log, and asks for the folder of any music files that have moved.
- Needs an image build, not a direct SD write.

### Play in turn and at random (Stern Spike 2 and Spike 3)

On the Audio tab, right-click a sound or a song > **Play in turn** > **Add sounds to play in turn…**
(up to 15 more; pick several at once). Each time the game plays the sound, the next file plays.
The original stays in as one of them.

- **Loudness of all N sounds…** sets one loudness for all of them; each can still be set on its own.
- Under **Music modes**, picking several files for a mode makes the first its song and the
  rest its sounds in turn.

- **At random** in the same menu picks one at random instead, and none of
  them again in the same game until all have played.
- Each file plays for as long as the sound it stands in for.
- Needs an image build, not a direct SD write.

### How much audio fits (Stern Spike 2)

The limits for longer sounds, music modes and sounds in turn or at random,
and how to fit a lot of audio on one card.

| What | Limit |
|---|---|
| Music modes | 8 (mode 1, the card's own sounds, and 7 of yours). 4 are offered; **Add a music mode…** adds the rest. |
| Files in turn or at random, per sound | 16 in all: the sound's own and 15 more. |
| Files in turn or at random, per music mode | 16 in all for each mode's file: the mode's file and 15 more. |
| One sound | About 20 minutes of stereo (218 MB, the biggest sound bank Stern ships). |
| Number of sounds | No limit. |
| All your audio together | The machine's memory (below) and the games partition (see [SD card size](#sd-card-size-stern-spike-2-and-spike-3)). |

**How long each file plays**

- A replacement, a music mode's file, a flipper sound in attract and a sound
  on a shot play whole, at their own length.
- Files in turn or at random under the card's own sound (mode 1) are trimmed
  to the length of the game's original sound in that slot.
- Files in turn or at random under a music mode's file are trimmed to the
  length of that mode's own file. Put the longest one first: it becomes the mode's file
  and the rest can be as long as it.
- The log names every file it trimmed and by how much.

**The machine's memory**

The machine keeps the main sound bank in memory all the time, and beside it
every extra bank it is playing from, up to 8 at once (one per sound
channel). Together they have to stay under about 2,180 MB.

- On Godzilla 1.16 the main bank is about 1,650 MB, which leaves about
  530 MB, roughly 50 minutes of stereo, for the 8 biggest extra banks
  together. Other games leave more or less.
- Sounds under about 3.8 minutes share 40 MB banks; a longer one gets a bank
  of its own. So it is the 8 longest songs that use up the room: 20 songs of
  5 minutes fit, 8 songs of 10 minutes do not.
- Replacing one of the game's own songs takes the original out of the main
  bank, which gives that room back.
- The **Machine memory** line on the Replace Audio tab shows the total
  before you build. A build that would not fit stops and names the bank.

**Sound files**

- Every sound goes on the card as 16-bit audio at 44.1 kHz in its slot's own
  channels, about 10.6 MB a minute in stereo. The size or format of the file
  you pick makes no difference to the room it takes.
- Cut silence from the start and end of songs: it takes room like music does.
- Set loudness per file (**Loudness of sound k…**, **Loudness of mode 2's
  sound…**) instead of re-exporting louder files.

**Fitting a lot of audio**

- Keep long songs in music modes or as replacements, where they play whole.
  Use sounds in turn and at random for callouts, effects and songs that are
  the same length as the game's.
- Keep the 8 longest songs short enough to fit the room together. Many songs
  of a few minutes fit far more easily than a few very long ones.
- One file in several music modes of the same sound is stored once, as long
  as its loudness is the same in each.
- For lots of video and audio, build for a bigger SD card on the Write tab.

### A ball save in a mode

One block starts a ball save, on every game with a Blocks page.

- **Where:** **Modes > New mode > Blocks**, then **Ball save** under **Ball**.
- **What you set:** how long it runs, which light shows it, how long that light
  flashes at the end, the grace time after it, and how many balls it saves.
- **If one is already on:** pick whether it starts over or runs on.
- **Who launches a saved ball:** the game, or the player. Spooky's older games,
  American Pinball and Dutch Pinball always launch it themselves.
- **End it early:** use **Stop the ball save**. The light still flashes and the
  grace time still counts.
- **React to it:** start a script with **When a ball is saved**, or ask whether
  **ball save is on**.

### Blocks of your own

Turn blocks you use often into one block, and use it in every mode of the
project. Change it once and every mode that uses it changes.

- **Where:** **Modes**, on a mode's **Blocks** page, on every game with a Blocks
  page.
- **Make one:** point at the first block of the stack and press the puzzle
  piece. Give it a name and pick how many of the blocks under it go in.
- **Inputs:** tick up to 4 numbers, shots or sounds that should differ from one
  use to the next. The rest is the same everywhere.
- **Use it:** drag it from **My blocks**, at the top of the palette, into any
  script.
- **Change it:** press **Edit** on the block. On a Stern Spike 2 game, a change
  also goes into the game **Try it** is running.
- **Another project:** **Save to a file** in the menu beside the block, then
  **Load from a file** in the other project. A mode you copy or put in a mod
  pack takes its blocks along.
- **Its own clips and sounds:** a file the block plays must be in each mode that
  uses it. Make the sound an input to pick one per mode.

### Watching a Blocks mode run

Every view of a Blocks mode runs with the game **Try it** is playing, and each
one has **Pause** and **Step**.

- **Blocks:** each block lights as it runs.
- **Timeline:** a line follows the mode's clock, and stops when you pause.
- **Story and Node graph:** Story lights the box the mode is in. Node graph
  lights the rule and runs a light along the wire to what it sets.
- **Rule cards, Shot table and Playfield:** the rule that ran lights up.

### A mode from a sentence

Type what a mode should do, such as "a 30 second hurry-up on the left ramp
worth 5 million", and get a normal mode you can change by hand. It works on every
game PAD makes modes for.

- **Where:** **Modes > New mode > Blocks**, then **Write it**.
- **Games with no Blocks** (Spike 1, Chicago Gaming, Pedretti, Alice's
  Adventures in Wonderland): **Modes > New mode**. It fills in the mode's
  settings. These modes can't do hurry-ups, shots in order or multiballs.
- **What to say:** what starts it, what scores, how much and for how long.
  English only.
- **When it's ready:** the blocks land one at a time and the words behind each
  one light up. Click or press Esc to skip to the finished mode.
- **When it can't:** if the game has no such shot, or its modes can't do a
  part, it marks those words, says why and makes nothing.
- **Check it:** read the mode through and play it with **Try it**, where the
  game has it, before you put it on a machine.
- **Change it while it runs:** on a Stern Spike 2 game, a change to a Blocks
  mode goes into the game **Try it** is running within a few seconds.
- The first time, PAD asks to download the writer (about 4 GB, once). It runs
  on this PC's processor, needs 8 GB of memory, and your words never leave
  the PC.

The writer is [Qwen3-4B-Instruct](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507)
(Apache 2.0), run by [CTranslate2](https://github.com/OpenNMT/CTranslate2)
(MIT).

### Sounds on shots in the game's modes (Stern Spike 2 and Spike 3)

While one of the game's modes runs, a hit on a shot you pick plays a sound you pick: one of
the game's own sounds (one it never plays, say) or a file of yours.

- Right-click a sound > **Play on a shot in one of the game's modes…**, or **Sounds on shots** at
  the top of the tab. Pick the mode (the game's own name for it, such as Grendel Mode), the shot
  (the game's own switch name) and the sound, then **Add**. Up to 32.
- **By the color of its light:** pick **lit** or a color (**lit blue**, **lit red**...)
  beside the shot, and its sound plays only when the shot's light showed it at the hit.
  A mode whose lit shots change color with each level (Venom's Grendel Mode) then plays
  one sound per level; a color sound wins over a lit one, which wins over an any-time one.
- The sound plays whole, beside the game's own sounds. A hit while it still plays adds no
  other one, so a spinner does not stack them.
- **Where:** the games whose modes the app can tell running (Venom, Godzilla, Deadpool, TMNT,
  Jaws, Mandalorian and most others). The tab says why on one where it cannot.
- Needs an image build, not a direct SD write.

### More on this tab

- **Attract flipper sounds** gives the flipper buttons your own sounds in
  attract mode (Stern Spike 2, up to 16).
- **Jukebox** (The Beatles 1.29) gives the game's musics songs of your own, drawn at random from a pool each: song modes, multiballs or background, picked at the top of its window. In the Audio list, a music the jukebox plays songs for plays one of its pool's songs under Replacement, a new one after each Stop.
- **Add songs** (Jukebox) takes songs' audio and intro videos
  picked together and pairs them by file name, and a row's video button plays its intro video. Drag its title bar to move its window and its
  corner to resize it; it keeps its place, and a double-click on the title
  bar puts it back.
- **Machine memory** (Stern Spike 2): the status line shows how much of the machine's memory the card's sounds will take, before a Write. Hover it for the main bank, the game's own banks, the biggest extra bank and the limits; a build that would not fit is refused and names the bank.
- **Replace from folder…**, **Find originals…** and clearing picks work
  the same on every Replace tab: see [Bulk picks and
  clearing](#bulk-picks-and-clearing).

## Replace Video tab

Pick a clip for any video slot. A clip that isn't a drop-in is converted
to the slot's format when you build; transparency is kept where the
original has it.

- **Use part of a clip...** (right-click a video, or **Use part...** above the replacement) keeps only a stretch of a clip and crops its picture to the slot.
  - Drag the ends under the picture, or type where the part starts and how long it is.
  - Drag the box on the picture to choose what stays. It has the slot's shape, so there are no black bars. **Whole picture** crops nothing.
  - **In the slot** shows the result, and **Play the part** plays it.
  - The part is saved in the project's `Cut clips` folder. Your own file is not changed.
- **Cutting room...** (right-click a video, or **Cutting room...** above the replacement) joins parts of films, clips and pictures into one clip for the slot.
  - Drop your files in the window, or press **Add...**. One file can be used more than once.
  - Each block on the strip is a part. Drag it to another place. The dashed line shows how long the original is.
  - Press the round button between two parts to choose a cut or a fade.
  - **Trim and crop** sets where a part starts, how long it is and what is seen of it. **Words** puts a line of text over a part.
  - **Match the slot's length** makes all parts longer or shorter by the same share. **Play the clip** plays the clip as it will be.
  - The clip is saved in the project's `Cutting room` folder. Your own files are not changed.
  - The project keeps your parts and their order, so you can open the slot's cutting room again and change it. Keep your own files where they are for that. PAD asks for a file it cannot find.
- **Record a clip...** (right-click a video, or **Record...** above the replacement) films a replacement with your webcam, or records the screen.
  - The outline on the picture is the slot's shape. **Record** counts down from 3, then records until you press **Stop**, for up to 2 minutes.
  - **Stop at the original's length** ends the recording by itself when it is as long as the clip it replaces. It is on by default for the webcam and off for the screen.
  - To record the screen, press **Record**, switch to what you want to show, then come back and press **Stop**.
  - Pick a **Microphone** to record sound too. The bar beside it shows how loud it is. It is off by default.
  - After **Stop**, **Use part of a clip** opens on the recording, so you can trim and crop it.
  - The recording you use is saved in the project's `Recorded clips` folder. One you do not use is deleted. Recordings stay on this computer.
  - A Linux desktop that runs Wayland does not let apps record the screen. The webcam works there.
- **Bring a picture to life...** makes a moving clip from one picture, as long and as large as the clip it replaces. Choose or drop a picture on a row, or right-click a video.
  - Pick a move: **Zoom in**, **Zoom out**, **Pan**, **Depth** or **Still**. **In the slot** shows it as it will play.
  - **Depth** moves the subject more than what is behind it. The first time, PAD asks to download what finds the subject (about 224 MB). It then works on your PC.
  - **There and back** ends the move where it began, so the clip repeats without a jump. **Keep the original's sound** keeps the slot's sound. Both are on by default.
  - The clip is saved in the project's `Moving pictures` folder. Your own picture is not changed. **Change the move...** opens it again.
- **Make a clip…** makes a new clip of 3 to 5 seconds from your own words, at the size of the clip it replaces. Right-click a video to find it.
  - Say what is in the clip, then what moves. English works best. Lettering comes out garbled.
  - **Start from a picture…** makes your own picture move. Say what is in it too. The clip comes close to the picture but is not exact.
  - The window says how many minutes a clip takes on your PC before you start. You can close the window while it works.
  - **Make another** makes a different clip and keeps the ones before. **Use this clip** puts the one you see in the slot and saves it in the project's `Moving pictures` folder.
  - The first time, PAD downloads the clip maker once (about 7.9 GB). It needs a PC with 12 GB of memory or more, and about 9 GB of it free. The processor does the work, and nothing is uploaded.
- **Draft from a movie…** finds a part of your own movie for every clip, a line of it for every callout, and music from it or from your songs for every piece of music. See [Draft from a movie](#draft-from-a-movie-a-first-retheme).
- **Cut out the subject…** removes the background from your replacement, for a slot where the game's own clip is see-through. See [Cut out the subject](#cut-out-the-subject-remove-the-background).
- **Wipe** (the switch over the preview) lays your clip over the original. Drag the line to compare them; one **Play** runs both, and you hear your clip.

### What the build does with your clip

The **Convert** column says it before you build:

| Convert | Means |
|---|---|
| As-is | Already matches the slot: copied straight in |
| Repackage | The slot's video in the wrong container: rewrapped, every frame kept |
| Re-encode | The picture is converted: the only one that costs quality |

- **A clip bigger than its slot** (Stern Spike 2) is converted to the slot's size, even with **Use my files as-is** ticked. Ticking **Keep original size** (for every clip above the list, or for one clip in its row) keeps your size.
- **A clip of another shape** (Stern Spike 2) is stretched to fill its place if it
  goes on untouched. A converted clip keeps its proportions, with black bars.
- **Best size for every clip** (Stern Spike 2) puts every replacement clip on
  at the biggest size that needs no more video memory than the original. For
  most clips that is the original's size.
- **Full frame for all clips** (Stern Spike 2) shows the whole picture of every
  in-game clip, for games such as Godzilla that zoom in on clips and cut off the
  edges. It applies to the game's own clips too. Off by default, and the tick
  appears when the game on the card zooms its clips.
- **Full frame**, a column in the list (Godzilla), does the same for one clip at
  a time.
- **Export zoom list (CSV)…** (Godzilla), under **More**, saves how far the game
  zooms each clip in every part of the game that plays it. "Not known" marks a
  zoom the app couldn't work out.
- **Encode your own?** Right-click > **What this slot needs…** gives the
  container, codec, size and frame rate, plus a ready ffmpeg command.
- **MP4 or QuickTime** makes no difference on Stern Spike 2: the machine
  plays either.
- **A re-encode** is made at the bitrate of the clip it replaces, and the
  log says which property forced it.
- **A long VP9, VP8 or Theora clip** is converted in pieces on every core of
  the processor, so it is ready sooner.
- **Best quality** gives each re-encoded clip the bits its
  picture needs instead. Build for a bigger SD card if they don't fit.
- **Use graphics card** converts replacement clips on an NVIDIA graphics card,
  which takes about half to two thirds of the time. Clips the card can't match
  still use the processor. On by default for Stern Spike 2 only, and your
  choice is saved on this computer.
- **Best quality…** on the toolbar finds your original files for a card
  built elsewhere, by how they look, not by name.
- **Sharpen with AI**, under the preview, is there when your clip is smaller than its slot. It redraws the clip with sharper edges when it is made bigger. See [Sharpen with AI](#sharpen-with-ai-small-clips-and-pictures).
- **Check card…** (**Check image…** for games that come as an update file)
  lists the clips on any built card or update whose bitrate is low enough to
  look blocky. It opens the file read-only.
- **More > Export compare report (CSV)…** writes one row per replacement, random clip and mode copy beside the game's own clip: lengths, the length after Write, resolution, fps and a note when Write cuts, pads or scales.
- **Peek at a clip:** move the pointer across a row to see a small picture of the clip, first frame at the left and last at the right. It shows the Original, and your Replacement where the row has one.
- **Full screen:** the button at the right of a player's bar, or a double-click on the picture, fills the window with it. Esc comes back; the bar and pointer hide while it plays.
- **The Big Lebowski's** `.cdmd` clips are re-encoded back into `.cdmd`
  at the original frame count, so they stay in sync with their sound.

### Colors and Compare (Stern Spike 2)

- **The Color column** attaches a clip's color profile; the players draw
  each clip through its colors as it plays.
- **Original** / **With its color profile**, under each player, switches
  that player between the clip as it is and through its profile.
- **Compare** plays up to four clips side by side beside the Colors bar.
  The one you click is the bar's target and the only one you hear.
- **A game's own clip** is marked **Locked**. **Advanced** unlocks it.

### Random clips (Stern Spike 2)

Right-click a slot > **Random clips** > **Add clips to play at random…**.
Each time the game plays the slot, one of its clips plays at random, and
none of them again in the same game until all have played.

- The slot's own clip is one of them, and the row shows a shuffle badge.
- Only clips the game plays by name (modes, battles, awards). A clip a
  scene plays on its own says **Why not this clip?** instead.
- **More** > **Save the random clips to a file…** makes a .zip another
  project can load. Extracting a card built with them brings them back.
- Needs an image build, not a direct SD write.

### Which mode plays a clip (Stern Spike 2)

The **Played in** column names the battles, multiballs and other modes
that play each clip, read from the game program. The list beside *All /
Changed / Unchanged* shows one mode's clips.

- **Titles:** Godzilla, Uncanny X-Men, Venom, Mandalorian, Star Wars,
  TMNT, D&D, Jaws, King Kong and the other C++ titles, Deadpool, and the
  plain-C titles (Aerosmith, Batman 66, Beatles, Elvira 3, Guardians,
  James Bond, Jurassic Park, Metallica, Star Wars ELG, Stranger Things).
- **Other parts of the game** are clips only main play, attract or the
  select screens use.
- **Not played** clips are never shown by the game, so a replacement there
  changes nothing.
- **A clip two modes share** has a row for each. Give the second row (↳) a
  replacement and only that mode plays yours. It needs an image build.
- **No column?** A line beside the list says why: the card image is not on
  this PC, it could not be read, or the game doesn't tell its modes apart.

### Sounds with a clip (Stern Spike 2)

Under the players, the tab lists the sounds the game plays with the
selected clip, read from its program.

- Each has a play button, and its name links to it on the **Audio** tab.
- A clip with no sure sound lists the ones that *may* be its.
- Not listed: a sound the game picks at random.

### Your clip's own sound (Spike 2 and Spike 3)

The machine never plays the sound inside a clip's file. It plays one of the
game's sounds next to it. Tick **Use my clips' own sound**, above the list, and
PAD takes the sound out of each clip you replace and puts it on the Audio tab in
place of that game sound. It is off by default.

- For one clip only, use the button under its sounds.
- If PAD can't tell which sound goes with a clip, press **Choose its sound…** and
  pick it from the project's audio folder.
- A game sound that other clips use too is left alone, unless you choose it.
- A sound you replaced yourself on the Audio tab is never changed.

### A clip's song (other makers)

For JJP and the other makers, a long clip lists the song whose name ends the same way and runs about as long.

- **Play it with the clip** starts, pauses, seeks and stops the song with whichever player plays.
- One line above the players names the song, shows how the two lengths compare and links it on the **Audio** tab; hover **Song:** for how it was matched.

### Undo and redo

**Undo** and **Redo** at the top of the tab (Ctrl+Z; Ctrl+Y or
Ctrl+Shift+Z) step through your changes: picks, clears, Replace from
folder, a clip's conversion, length, colors or random clips. The history
lasts until the app closes or another project opens.

Audio, Images, Text, Color profile and the Modes tab's blocks have the same
two buttons. After an undo or a redo the tab scrolls to what changed and marks
it for a moment. A search or filter that would hide it is cleared.

## Images, Text and the other tabs

![The Replace Images tab: searching 5,809 on-card images for 'logo' with a preview of the game-logo art](../../docs/screenshots/replace-images.png)

**Replace Images**, **Replace Text**, **Color profile**, **Scenes** and
**Default Settings** work the same way: pick or edit in the
tab, and Write puts it on the card. Which of them you see depends on the
machine, and each tab's **?** explains its own controls.

- **Search by content (Images and Video):** tick it, then type what a picture or clip shows, like *explosion* or a character's name. PAD looks at every picture and clip once, on your computer, and keeps what it learned in the project folder.
- **Search by content (Audio):** tick it, then type what a sound is, like *explosion*, *bell* or *electric guitar*. PAD listens to the sounds the game came with, once, on your computer, and keeps what it learned in the project folder.
- **How long it takes:** 3 minutes for the 2,534 sounds of a Godzilla card, on a PC with 16 processor threads.
- **The sound model:** LAION CLAP, licensed Apache-2.0. PAD downloads it the first time (about 160 MB).
- **Find sounds like this one (Audio):** right-click a sound to list the 50 nearest to it. **Clear** shows every sound again.
- **Animations on Images:** a picture that is one frame of an animation says which one. **Play animation** shows the original beside yours. Stern, Barrels of Fun, Looney Tunes and American Pinball games have this.
- **Wipe on Images:** switch the preview from **Side by side** to **Wipe** to lay your picture over the original, then drag the line.
- **Wipe on Scenes:** switch from **Edit** to **Wipe** to see the scene as it came off the card under yours. It shows still, and on Stern also playing.
- **Fan out on Scenes:** spreads the scene's layers apart so you can see what is under what. Click a layer to pick it, and the scene folds flat again.

### Closing a window while it works

Some windows have a long job: **Make a picture**, **Repaint**, **Make a clip**, **Make a sound**, **Split vocals and music**, **Cut out the subject** on a clip, **Draft from a movie**, and a bot that plays a mode or a battle. You can close them and go on working.

- The job goes on as a round icon in the status bar, at the bottom right. Its ring fills as the job gets on. Several jobs stand side by side.
- Hover over the icon to read how far it is. Click it to open the window again.
- A green tick means it is finished. A red cross means it stopped with a problem, and the window says why.
- The icon goes once you have opened the finished window.

### Auto-name call-outs (Extract)

**Auto-name call-outs** listens to every sound on your computer and writes what is
said in `callouts.csv`, in the project folder. Nothing is sent out. The first time,
it downloads the speech model.

- **Chicago Gaming, Stern and Williams** number their sounds, so each one can also be
  renamed to what it says.
- **American Pinball, Barrels of Fun, Dutch Pinball, Jersey Jack, Pedretti, Pinball
  Brothers and Spooky** find each sound by its file name, so the name stays. The words go in the
  sound's comment on **Replace Audio**, where you can search for them.
- A comment you wrote yourself is kept. Long clips, such as songs with lyrics, get
  their words in the CSV and no comment.
- For a project you already extracted, press **Auto-name now**. Run again, it
  listens only to the sounds that have no words yet.

### Auto-name music (Extract)

**Auto-name music** looks each long sound up in AcoustID, an online song database, and
adds the artist and title. It needs internet. Only a fingerprint of the sound is sent,
not the sound itself.

- **Stern** sounds are renamed to the artist and title.
- **American Pinball, Chicago Gaming, Dutch Pinball and Spooky** sounds keep their names. The artist and
  title go in the sound's comment on **Replace Audio**. A song whose file name already
  says its title gets no comment.
- Songs a game shortened are found too. Music made for the game is not in the
  database, so many games get few names or none.
- **The Big Lebowski** keeps its songs on the machine's drive. The update `.zip` has only
  short clips, so extract from the drive to get song names.

### Translate (Replace Text and Replace Audio)

**Translate…** puts the game in German, French, Spanish or Italian. On
**Replace Text** it proposes words for every line on the display. On **Replace
Audio** it proposes words for every callout and speaks them.

1. Extract the game. For the callouts, tick **Auto-name call-outs** too. If you
   did not, **Translate…** can listen to them for you.
2. Press **Translate…**, pick the language and press **Translate**. Each line
   turns over as it is done, and the list follows until you scroll or click in it.
3. Read the list. Type over any line you want to change.
4. Press **Use lines** or **Speak callouts**, close the window, and build as usual.

- Only ticked lines are used. Those the app is not sure of start unticked and say
  why. Pick **To check** to see only those.
- A line too wide for its place is shortened or drawn smaller. One that still
  does not fit starts unticked.
- Each voice in the game gets its own stock voice. Pick another one above the list,
  and press play on a line to hear it.
- To take a line back, untick it and press the same button again.
- It runs on your computer and sends nothing out. The first time it downloads up to
  136 MB for a language, and 400 MB for the voices.
- It works on every maker with a **Replace Text** or **Replace Audio** tab. Jersey
  Jack games get their callouts translated, not the words on the display.
- Some games keep each word in a space of a fixed size. A line too long for it says
  so and waits for shorter words from you.
- For Barrels of Fun and Spooky's Looney Tunes, tick **Godot project** when you extract
  to get the words on the display.

The translations are made with [Opus-MT](https://github.com/Helsinki-NLP/Opus-MT)
by Helsinki-NLP (CC BY 4.0). The voices are
[Supertonic 3](https://huggingface.co/Supertone/supertonic-3) by Supertone
(OpenRAIL-M).

### Make a picture from a description

On **Replace Images**, **Make a picture…** paints a picture from your words. It
is beside **Choose…** and on the right-click menu, for every maker with that
tab. You get a few at the slot's exact size and shape, and you can watch each one
form while it is painted. Pick one and it becomes the replacement.

- Say what is in the picture, then the style: "a haunted castle on a hill at
  night, full moon, comic book art". English works best.
- It is good at places, creatures and characters. A short word or two in quotes
  often works; long texts, logos and exact shapes don't.
- The first time, PAD asks to download the picture maker (about 6.4 GB with a
  graphics card, 5.2 GB without, once). A
  stopped download carries on where it was. After that it works without the
  internet, and nothing is ever uploaded.
- A graphics card with 4 GB of memory or more paints the pictures, four at a
  time, usually in a few minutes. Close games first.
- Without such a card the processor paints two at a time. That can take 10
  minutes or more for each one, and needs about 6 GB of free memory.
- If the graphics card fails, the processor takes over. **Use the graphics card
  again** gives the card another try.
- It needs 8 GB of memory, and Windows, a newer Linux such as Ubuntu 24.04, or a
  Mac with an Apple chip and macOS 26.
- **Keep the original's see-through shape** makes the new picture see-through
  in the same places as the game's own. It is on by default.
- The picture you use is saved in the project's **Made pictures** folder.
- Sexual pictures are refused.

The graphics card uses
[Z-Image-Turbo](https://huggingface.co/Tongyi-MAI/Z-Image-Turbo) and the
processor uses
[FLUX.2 klein 4B](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B),
both with [Qwen3](https://huggingface.co/Qwen/Qwen3-4B) (all Apache 2.0). They
are run by [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp)
(MIT).

### Repaint a picture: a new style, or one thing changed

On **Replace Images**, **Repaint…** changes the picture that is there. It is
beside **Make a picture…** and on the right-click menu.

- **New style** repaints the whole picture. Name the style and what is typical of
  it: "comic book, bold ink outlines, halftone dots". Everything stays in its
  place, but small lettering can come out wrong.
- **Change one thing** removes or swaps something: "remove the logo", "replace
  the car with a red truck".
- Drag a box around the thing to change. Only the picture in and around the box
  can change. Without a box, small things can be missed and other parts can
  change too.
- You get two versions at the slot's exact size. Pick one and it becomes the
  replacement. **Wipe** in the preview shows the change.
- If the slot already has a replacement, pick which of the two to start from.
- To give several pictures the same style, select them and right-click, then
  **Repaint 12 pictures…**. A group's right-click menu has it for the whole
  group.
- In a set, each picture gets one version. Click the ones you don't want, then
  use the rest. One **Undo** takes them all back.
- You can stop a set and start it again with the same words: it goes on with the
  pictures still to do. Closing the app loses what you have not used yet.
- The processor paints, also on a PC with a graphics card. That can take 5 to 20
  minutes for each picture, and needs about 6 GB of free memory.
- The first time, PAD asks to download what is missing (5.2 GB, or 2.6 GB if
  **Make a picture…** already paints on your graphics card). Nothing is uploaded.
- Sexual pictures and undressing people are refused.

It uses
[FLUX.2 klein 4B](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B).

### Sharpen with AI (small clips and pictures)

A clip or picture smaller than its slot has to be made bigger, and that can
look soft on the machine. Tick **Sharpen with AI** under the preview on
**Replace Video** or **Replace Images** and it is redrawn with sharper edges
first. It is off by default, and offered only where your file is smaller than
its slot, for every maker with those tabs.

- The first time, PAD asks to download the tool (about 45 MB).
- It runs on this computer's graphics card. Your files are not sent anywhere.
- While a clip is made, a row of its frames under the preview turns sharp one
  by one, and the preview shows the newest.
- When it is ready, a bright line passes over the preview and leaves the
  sharpened one behind it. After that **Wipe** lays your file as picked over
  the sharpened one: drag the line to compare them, or pick **Sharpened** to
  see only that one. Small faces and lettering can change, so look before you
  build.
- It is made once and kept with the project. If you build before it is ready,
  the build makes it.
- On a computer that can't run it, the build makes the file bigger the plain
  way and the log says why.
- On Images, ticking it turns **Imported size** off for that picture.

The tool is [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN) by Xintao
Wang and others (BSD 3-Clause), with its ncnn/Vulkan program (MIT). PAD
downloads it from its own release page.

### Cut out the subject (remove the background)

Right-click a picture on the Images tab and pick **Cut out the subject…**, or
press **Cut out…** beside **Choose…**. PAD finds the person or thing in the
picture and makes everything around it see-through.

- **Compare** wipes between the picture before and after.
- **Keep** and **Remove** are brushes for the edge: paint a missing part back in, or a leftover away. Undo and zoom are beside them.
- **Behind the subject** leaves the background see-through, or puts black, white or a color of your own there. JPEG and BMP pictures cannot be see-through, so they always get a color.
- **Use as replacement** saves the picture in the project's `Cut outs` folder and puts it in the slot. Your own file is not changed.

It also works on a clip, on the Video tab, when the game's own clip in that
slot is see-through. Choose your clip as the replacement first, then press
**Cut out…**. You see one frame, then PAD cuts them all. You can
close the window while it works.

- We measured about three seconds a frame on a fast processor, and a third of a second on a fast graphics card (RTX 5090).
- It all happens on your computer, and nothing is uploaded.
- The first use downloads the subject finder once (about 225 MB, a little more if you have never split a song or used another AI tool).
- On Windows, a graphics card with 4 GB of memory or more does the work, whoever made it. That adds 25 MB to the download.
- If the card can't do it, or is slower than your processor, the processor cuts the frames instead. That card is not used for cutting out again.
- It needs about 6 GB of free memory while it works.
- The subject finder is [BiRefNet](https://github.com/ZhengPeng7/BiRefNet) and runs on [ONNX Runtime](https://onnxruntime.ai); both have the MIT license.

### Draft from a movie (a first retheme)

On the Video tab, press **Draft from a movie…**. Choose your movie, your songs
or both, then press **Make the draft**. PAD proposes a part of the movie for
every clip, a spoken line for every callout and music for every piece of the
game's music. Untick **Clips**, **Callouts** or **Music** to leave those out.

- Each part is as long as the clip it replaces, and has the slot's shape. **Match** says how much it looks like the game's clip: Good, Fair or Weak.
- The game's clip and yours play side by side. Pick **Keep** or **Drop** for each one. **Another** shows the next best part, and **Change…** opens the movie so you can pick the moment, the length and the crop yourself.
- The keys K, D and A do the same as **Keep**, **Drop** and **Another**.
- **Keep these** keeps every row in the list you have not decided on. Show only **Good** first to keep just the good ones.
- **Use the clips I kept** cuts them at full quality and puts them in their slots. Nothing is replaced before that. **Undo** on the Video tab takes the clips back, and **Take the songs back** in the window does it for the music and the callouts' lines.
- Clips you have replaced already are left alone, unless you tick **Also draft what I have replaced already**. Clips with see-through parts get no proposal.

**Music from the movie itself**

PAD listens to the movie, finds where music plays and gives every piece of the
game's music its own part: a loud and busy tune gets a loud and busy part. The
voices are taken out, so you hear the music alone.

- The first draft downloads a small model that hears where music plays. Everything runs on your computer, and the movie is never sent anywhere.
- A part shorter than the game's tune repeats until the tune is full.
- No two pieces of music get the same part. A part where somebody still talks louder than the music is replaced by another one.
- **Another** gives the next free part. **From** and **Starts at** let you pick the movie or a song, and the moment, yourself.
- Songs you add fill what the movie has no music for. Untick **Music** to use only your songs.
- It takes about a minute to find the music of a whole movie. The voices are taken out after that, while you look at the draft.

**Callouts from the movie's own lines**

PAD listens to the movie once, cuts what is said into lines and tells the
speakers apart by their voices. The **Callouts** list then shows, for each
callout, a line of about the same length.

- What the game says and what your movie says are side by side, and both play.
- **Match** is Good when the line says much the same as the callout in about the same time, Fair when only the words or only the length fit, and Weak when no line fits well.
- **Another** shows the next best line. **Find a line in the movie…** lists every line that has a word you type, or every line of one speaker. **Use this one** puts a line beside the callout.
- While you choose, you hear the movie as it is. When you press **Use the lines I kept**, PAD takes the movie's music out from under each line and makes it as loud as its callout. A line up to a tenth too long is said a little faster to fit.
- **Take the lines back** puts back what was in the slots before.
- PAD understands English only. A movie with several sound tracks is heard in English, and commentary tracks are left out.
- Callouts with no words in them, and sounds that hold several takes in one file, get no proposal.

Listening to a 94-minute movie took 2 minutes 40 seconds on an 8-core desktop
processor (Ryzen 7 9800X3D), and the 1,955 callouts of a Turtles card took
4 minutes 15 seconds more. A slower computer, or a big movie on a slow drive,
takes longer. PAD remembers what it heard, so a second draft does not listen again.

An NVIDIA card does the listening where its CUDA 12 libraries are installed (see
[Install](install.md)). On an RTX 5090, a two-hour movie took 24 to 36 seconds and
1,955 game sounds about 65 seconds more. The chip of an Apple silicon Mac does the
listening too. The log says which one is used.

The first time, it downloads a speech model (about 500 MB), a voices model (26 MB)
and, when you use the lines, the song splitter (166 MB).

**Time and privacy**

A whole movie takes 1 to 5 minutes for the clips, and you can close the window while it
works. The draft is kept with the project, so you can go on another day. HDR
movies work too. Movies with copy protection, such as a disc you have not
ripped, cannot be read.

On an 8-core desktop processor (Ryzen 7 9800X3D) with the movie on a hard disk, a 6 GB
MP4 took 1 minute and a 75 GB 4K MKV 3 minutes 35 seconds. A slower computer takes
longer.

A few 4K movies have to be played through whole, and the graphics card does that when it
is faster than the processor. One of 42 GB took between 4 and 6 minutes from a hard disk and
4 minutes 30 seconds from an SSD with an RTX 5090, and 19 minutes without the card. The log
says which of the two played the movie.

It all happens on your computer, and nothing is uploaded. It
uses the same picture model as **Search by content**, which downloads once, and
the speech model of **Auto-transcribe**.

### Edit pixels (small pictures, Sonic's ring displays)

Right-click a small PNG on the Images tab (up to 256 x 256) and pick **Edit
pixels…**, or press it beside **Choose…**, to paint it pixel by pixel:
Pencil, Eraser, Fill and Pick, the picture's own colors, Undo, and the
other frames of its folder to step through and play. **Save** makes it the
picture's replacement (kept in the project's `Pixel edits` folder), built
onto the card by the Write like any other.

Jersey Jack's Sonic draws its micro-LED ring displays from the pictures in
`graphics/Mini LED`: each ring is 14 x 14 full-color LEDs, each frame a
14 x 14 picture (a bigger one is a sheet of 14 x 14 frames, marked in
yellow). Sonic keeps every file at the byte size it shipped at, so the
editor saves as small as it can without changing a pixel and shows the
size against the game's; a picture that will not fit is not saved.

**Where the rings are:** beside a ring picture, the editor shows Sonic's
playfield with its five ring displays marked: top left, left ramp, left
orbit, top right and right ramp (all on the upper half). The marks are drawn
on the game's own playfield picture, which was taken before the rings were
fitted. **Ring map** in the toolbar hides or shows it. Which ring shows a
given picture is decided by the game.

### Handicap levels

**Levels**, on the Play options tab's Handicap card, sets what each level from
-3 to +3 does. It is there for Jersey Jack, Spooky, Pinball Brothers, Barrels of
Fun, American Pinball and Dutch Pinball games.

- One row is the time custom modes last.
- The other adds seconds to the game's own ball save, or takes them off. Stern
  Spike 1, Chicago Gaming and Pedretti games do not have it.
- **Defaults** puts the app's own numbers back.

### Lamp colors

**Lamp colors**, on the Play options tab, changes the colors of the playfield
inserts. Each of the game's nine colors (red, orange, yellow, green, cyan, blue,
purple, magenta and white) gets the color you pick, and the game's playfield
picture beside the list shows the result before you Write. Hover over a color to
see every insert in it.

Every game with color inserts has it. The Chicago Gaming remakes, Funhouse 2.0,
Spooky's older games (America's Most Haunted, Rob Zombie, Domino's and The
Jetsons) and Stern's Whoa Nellie, Can Crusher, Primus and Transformers Pin
don't: each of their inserts has one fixed color.

- A color between two of the game's is blended from your two picks, and a dim
  insert shows a dim version of its color.
- An insert that can't show every color stays as it is. Some have one fixed
  color, and a few, like the building fire on Godzilla, have no blue light.
- The colors in your own modes stay as you made them.
- On Stern Spike 1, Tales of the Arabian Nights and Alice's Adventures in
  Wonderland, the colors go on the machine together with a custom mode.
- With **Color-blind insert colors** on the card too, the machine shows the
  color-blind colors while Color Blind is on in the service menu, and yours
  while it is off.

### Timed game (Stern Spike 2)

Every player gets the same minutes of play, however often they drain.

- **Switch it on.** Tick **Timed game** on the Play options tab, pick 2 to 15 minutes, then Write. TIMED GAME goes on the machine's start menu.
- **Start one.** Press both flipper buttons before a game, step to TIMED GAME and press Start. Press Start again for each extra player.
- **No room on the start menu?** That is so on a few games, such as Dungeons & Dragons. Press Start, then hold both flipper buttons for a second before you launch. The screen says TIMED GAME when it is on.
- **The clock** shows on the screen. It runs while a ball is in play and waits while none is. A drained ball comes straight back.
- **When the time is up** the ball in play carries on. The next drain ends that player's turn.
- **A tilt** ends the ball, not the turn. The player shoots again with the time they have left.
- **Change the minutes at the machine** with TIMED GAME in the service menu.
- **Scores** of a timed game stay off the game's high scores and off Insider Connected. The score feed calls it a timed game, so League night and the mode leaderboards leave it out.

### Ask about saved progress (Stern Spike 2 and 3)

Custom modes can keep a player's progress between games, such as a story's
chapter. This asks each player whether to use theirs.

- **Make a mode that saves.** On the Modes tab, give a variable the reset **never: saved, each player's**. A player logged in to Insider Connected keeps their own progress. Everyone else's belongs to their player number.
- **Switch the question on.** Tick **Ask about saved progress** on the Play options tab, then Write. It is off by default, and the option shows only when one of your modes saves progress.
- **At the machine,** the question comes up at each player's first ball if they have something saved. Step with a flipper button, then press the Action button. Launching the ball also picks the answer shown, and Start still adds players.
- **YES** carries on from what is saved. It is the answer shown first, and the one taken after 15 seconds.
- **NO** starts that player from the beginning for this game. What was saved stays, and the next game asks again.

### Captions (Stern Spike 2 and 3)

**Captions**, on the Play options tab, puts each callout's words on the game's
screen as they are said. The words are the callouts' transcripts, from the
Extract tab.

**Word by word** picks how the words come up. On, the default, brings up each
word as it is said. Off shows the whole line at once. The operator can change it
at the machine with the **CAPTION WORD BY WORD** row in the operator menu.

**Check the words** lists every callout. Play one to see its caption the way
the machine shows it, each word as it is said. Fix any words that are wrong,
or clear them and the callout gets no caption.

To know when each word is said, PAD downloads a word timer once (about 110 MB).
**Check the words** offers it, and if you Write a card with captions first, Write
downloads it. It runs on your computer's processor and nothing is uploaded. If
PAD can't time a callout, its caption shows whole.

The word timer is [wav2vec 2.0](https://huggingface.co/facebook/wav2vec2-base-960h)
from Meta (Apache 2.0 license). It runs on
[ONNX Runtime](https://onnxruntime.ai) (MIT license).

### Attract screens (Stern Spike 2 and 3)

The **Attract** tab lists the screens the game shows in attract mode, in
order, named by what they show where the card says so (High Scores,
Replay At, the champions...). Put your own photos, clips and text cards
between them with **Add**, each for as many seconds as you like.

**Play** shows the attract mode screen by screen, without sound, and lights the
row on show. The screen times are measured for Godzilla LE 1.16, LE 1.17 and
Pro 1.17; other games may differ a little from the machine.
On Jersey Jack, Spooky, Pinball Brothers, Barrels of Fun, American Pinball and
Dutch Pinball games, **Play** shows your own
attract items.

On Stern and Jersey Jack games each item can have a sound. Press the button
that says **Silent** on its row and pick the clip's own sound or a sound file
of yours. The sound stops when the item leaves the screen. On Jersey Jack
games **Play** lets you hear it too.

For a whole new game of your own, **Replace the game's attract** takes off
every screen of the game's except its high score and champion screens, and
puts a title card of yours first (type your game's name on it, PRESS START
under it). **Hide** and **Show** on each screen take one off or put it back.
The high score screens keep the game's own words (GRAND CHAMPION, HIGH
SCORE #1...): rename them on the Text tab. **Run in emulator** shows the
result before you Write.

### Start menu (Stern Spike 2 and 3)

The **Start Menu** tab lays out the menu that both flipper buttons open in
attract. Drag its entries and folders on the map, and set how long the menu
waits before it closes. **Play** on the preview steps through the menu with its
countdown running. The tab's **?** explains each control.

- **On Spike 3**, some games can't take every part of this. Star Wars (Elwin)
  and The Walking Dead keep their own menu. The tab says what is left out.

- **Start plays, Action chooses.** Start on a closed folder plays its default,
  or what you pick in the folder's **Start** box. Action opens the folder.
- **The map starts as the game's own menu**, plus what you have switched
  on. Everything else waits in **Not used**.
- **Try the example.** **Example layout** puts a sample menu on the map with
  everything this game can have. It switches nothing on, and **Undo** brings
  yours back.
- **Split Flipper** has a folder of its own, with the normal battle and the
  tournament as separate entries. Each can have its own number
  of rounds, from 1 to 9. A tournament plays every one of its rounds, with a
  fighter picked for each.
- To let the operator pick fewer rounds, set a lower **Minimum number of
  rounds** on the Split Flipper Battle page.
- **Own power bar.** Tick **Own power bar damage to fill** on a fighter to give it its own number. It is off by default.
- **Fighters in the tournament.** With the tournament on, click **Fighters…** and pick **Battle Tournament** to give a fighter another ability, ability strength, power bar number, size or special move there. A value you leave alone is the normal battle's.
- **End of the round.** On the Split Flipper Battle page, pick the color and the seconds the timer flashes for as a round runs out. You can also add a countdown sound and a sound at 0, make each one louder, and turn the playfield lights out until the next round.
- **Tiebreaker.** A battle that ends level goes to one last move. After a wait nobody knows, ATTACK comes up: the first player to press their flipper button wins, and pressing too soon loses. It is on by default, and the Split Flipper Battle page has its words, colors, fonts, background, music, wait, and a sound each for GET READY and ATTACK.
- **Round winner.** After each tournament round the screen says who won and how much health both players had left, while the winner does its special move. **Round winner shows for** sets how long, 3 seconds by default.
- **In front.** Tick **In front** on a fighter to draw it over its rival where the two overlap. Player 1's fighter is in front by default.
- **Recommended health.** Under **The fight** on the Split Flipper Battle page, each health has a recommended number beside it. It follows your rounds, damage, shots and abilities, and aims to leave both players low at the end. It changes nothing by itself: type it in if you want it.
- **Bot play.** **Let a bot play it** on the Split Flipper Battle page plays whole matches in the emulator, on Spike 2 and Spike 3. It shows the health left after each round.
- **Going back.** A folder shows HOLD BOTH FLIPPERS TO GO BACK only with
  **⇄ SWAP TEXT** on for it, which is off by default.

### Practice menu (Jersey Jack, Spooky, Pinball Brothers, Barrels of Fun, American Pinball, Dutch Pinball)

- **Arrange the menu.** The **Start Menu** tab sets the order of the practice menu's lines, puts them in folders, renames them or leaves them off. Tick **Practice menu** to put it on the machine. It lists the game's own modes, so you need no custom modes (The Wizard of Oz lists custom modes only).
- **Try it first.** The preview works like the menu on the machine, and nothing you do there is saved.
- **Open it at the machine.** With no game on, hold both flipper buttons for about 1.5 seconds (1 second on Jersey Jack).

### Quiet hours (Stern Spike 2 and Spike 3)

- **Turn the machine down at night.** On the Service menu tab, put Quiet Hours in the menu and pick a start time, an end time and a night volume. Then Write.
- **Drag it on the dial.** The dial shows a whole day with the quiet part shaded. Drag either end in steps of 15 minutes, or type any time in the boxes.
- **Switch it on at the machine.** Set QUIET HOURS to On in the operator menu (Off by default). Inside the hours the knocker and shaker stay off.

### Themes by date (Stern Spike 2 and Spike 3, Jersey Jack, Spooky, Pinball Brothers, Barrels of Fun, American Pinball, Dutch Pinball)

- **Dress the machine for a holiday or a birthday.** On the Themes tab, tick Show by date on a theme and pick its first and last day. Then Write.
- **See the whole year.** The ring at the top of the tab shows every theme's dates. Drag a handle to change a first or last day, or drag a band to move both.
- **It repeats every year.** The theme goes on at the first start inside its dates, and the usual look comes back at the first start after them. When two themes share a day, the one with fewer days shows.
- **Pick another at the machine.** On Stern, change THEMES in the operator menu; on Jersey Jack, Theme under SETTINGS, CUSTOM CODE. On the others, hold both flippers for 5 seconds with no game going and change the Theme row. Your pick stays until those dates are over.

### Quiet hours (Jersey Jack, Spooky, Pinball Brothers, Barrels of Fun, American Pinball, Dutch Pinball, Stern Spike 1, Chicago Gaming, Pedretti)

- **Turn the machine down at night.** On the Play Options tab, tick Quiet hours and pick a start time, an end time and a night volume. Then put it on the machine with your custom modes.
- **Drag it on the dial.** The dial shows a whole day with the quiet part shaded. Drag either end in steps of 15 minutes, or type any time in the boxes.
- **Switch it on at the machine.** Set Quiet Hours to On on the machine's settings page or menu (Off by default). Inside the hours the knocker and shaker stay off.
- **No settings page?** Spooky's Rob Zombie, Jetsons and Domino's, Pulp Fiction, Funhouse 2.0 and Alice's Adventures in Wonderland keep quiet hours as you set them in the app.
- **Alice's Adventures in Wonderland:** the times are in the time zone of the computer you made the update on. The machine gets the time from the internet, so it must be online.

### Captions (Jersey Jack, Spooky, Pinball Brothers, Barrels of Fun, American Pinball, Dutch Pinball, Stern Spike 1)

- **Show a callout's words on the screen while it plays.** Transcribe the callouts on the Audio tab. Then tick Captions on the Play Options tab and put it on the machine. You don't need a custom mode.
- **Pick the look.** Most games let you choose the size, place, color and background of the words. Spike 1 only has the place, and Alice Cooper has the place and the color.
- **Word by Word.** Each word comes up as it is said (on by default). Off: the whole caption comes up at once. On Spike 1, Rob Zombie, Jetsons, Domino's and Alice's Adventures in Wonderland you choose this in the app, not at the machine.
- **See it first.** Click Check the words and play a callout: its caption comes up as it will on the machine. PAD needs its word timer for this, a one-time download the window offers.
- **Switch it on at the machine.** Set Captions to On on the machine's settings page (Off by default).
- **No settings page?** Alice's Adventures in Wonderland and Spooky's Rob Zombie, Jetsons and Domino's show captions as soon as you tick them in the app.

### Play times and a PIN (Stern Spike 2 and Spike 3)

- **Set the hours the machine can be played.** On the Service menu tab, put Play Times in the menu and pick two times and a PIN of four digits. Then Write.
- **Drag them on the week grid.** The hours are shaded and are the same every day. Drag either end in steps of 15 minutes, or type any time in the boxes.
- **Switch it on at the machine.** Set PLAY TIMES to On in the operator menu (Off by default). Outside the hours, Start asks for the PIN: the flippers change a digit, Start takes it.
- **Limit the minutes a day.** Once they are played, a game needs the PIN until the next day. 0 is no limit.

### Race your best (Stern Spike 2 and Spike 3)

- **See how you are doing against the machine's best game.** On the Service menu tab, put Race Your Best in the menu, then Write.
- **Switch it on at the machine.** Set RACE YOUR BEST to On in the operator menu (Off by default). The first game played becomes the best game.
- **Play.** A small line shows how far ahead or behind you are. It is shown larger at the end of each ball and at game over. A better game becomes the new best.

### Duel (Stern Spike 2)

- **Race another machine live.** Two machines of the same game on your home network show who is ahead during the game and name the winner at the end. A Pro can play a Premium or an LE.
- **Put it on both cards.** On the Network tab's Score feed page, tick Put Duel on the card, give the machine a name, then Write.
- **Switch it on at both machines.** Set DUEL to On in the operator menu (Off by default).
- **Play.** Start a game on one machine, then one on the other while the first is still on ball 1. One player each, standard games only.
- **If a machine drops off,** the duel ends with no winner and the other game carries on.
- **Play a friend anywhere.** In the Duel card, click Make a code and send it to your friend, who types it in theirs. Both write their cards. Two machines with the same code race each other over the internet.
- **If the line drops,** the game goes on and the screen shows the rival's last score until the line is back. After 45 seconds without it the duel ends with no winner.
- **The relay.** The machine's name and its scores go through PAD's relay, which keeps neither. To use your own, run `python -m pinball_decryptor.duel_relay` on a computer both machines can reach and type its address in the Duel card on both computers.
- **Watch it on a TV or in the app.** The TV page and the Duel card draw both scores as bars, with the leader on top, a notch for each ball that ended, and the winner at the end. At least one of the two machines must send its scores to this computer, with Also during the game ticked.

## Play statistics tab

Shows what the games recorded on your machine add up to, for everyone or for one
player. It works on Stern Spike 2 and Spike 3, Jersey Jack, Spooky, Pinball
Brothers, Barrels of Fun, American Pinball and Dutch Pinball machines.

- **What it counts.** Shots made and missed, how long games and balls last, how
  scores change, and where the ball goes. **Collect now** fetches new games.
- **Players.** A Stern machine names a player who signs in to Insider Connected or
  enters high score initials. On the other makers' machines, type the names in. Click a player to see only their numbers.
- **Who played.** Type a name for any game the machine couldn't name. Names stay
  on this computer.
- **One game.** Click a point on a chart to see that game switch by switch.
- **The charts move.** They draw in as you scroll to them, and change into the new
  numbers when you pick another game, time or player. They stay still if your
  computer is set to reduce motion.
- **Your year in pinball.** **Show my year** adds up games, best scores, favorite
  shots, your top machine and best night, by year or player. **Save as video**
  makes a short video of it with sound. In January it opens on the year just ended.

## Retheme Map tab

The last tab in the Replace group shows how much of the game your project has
replaced, and what is left.

- **What it counts.** Callouts, music, other sounds, clips, pictures and text.
  It counts them overall, by kind, and by mode where the mode is known.
- **Open a number.** Click it to see those rows on their own tab. **Show every
  row** puts your filters back.
- **Mark as.** Right-click rows on Audio, Video, Images or Text and pick To do,
  Checked or Needs work. The marks are saved in the project and never go on
  the card.

## Bulk picks and clearing

These work on the Audio, Video and Images tabs.

- **Your picks live in the project folder.** They survive restarts and
  carry on across sessions; extract once and keep iterating.
- **Select several rows** (Shift-click a range, Ctrl-click to add) and
  right-click to drop or revert them together. Sort by **Replacement** to
  see your picks side by side.
- **See it in the game** (right-click a sound, clip or picture) starts the
  emulator and plays it in a running game. No card is built. See
  [Hear or see one replacement in the game](emulate.md#hear-or-see-one-replacement-in-the-game).
- **Clear replacements…** drops every pick on the tab. A slot a build or an
  emulator Start already wrote gets the card's own file back too.
- **Clear replacements identical to the original…** (Images tab, More
  menu) clears only the picks that are the same picture as the game's own,
  pixel for pixel. It says how many before it clears.
- **Revert to original** (per slot) and **Revert all changes…** (Write
  tab) put files back from the extract, without re-extracting.
- **Replace from folder…** picks a whole folder of your files at once, each
  for the slot with its name. File type and capitals don't matter. Keep
  the folder outside the project folder.
- **Find originals…** (Audio and Images) swaps copies taken off a card for
  your own files, matched by how they sound or look. Use it after
  *Transfer Mods to New Version* so the next build converts from your
  originals.

**⚠ not on this card** on a row means a file in your project folder that
this card doesn't have, so the build can't place it. It is usually a mod
pack from an older extract; *Transfer Mods to New Version* carries those
over by content.

## Write tab

Press **Build** (or **Build / flash SD card…**) and the app makes a new
card image with every change since the extract, from every session.

- **The Build Image line** shows the exact file the build makes, in the
  project's `build` folder. **Change…** picks another folder and name; the
  right extension is always kept (Stern Spike 2 = `.raw`, CGC = `.img`).
- **Build / flash SD card…** (Stern Spike 2, CGC) builds a fresh image,
  flashes one onto an SD card, or both in one go. It remembers your last
  ticks. Flashing erases the whole card.
- **Test this card** (in the flash window, every maker with Flash) checks that the card holds as much as it says and how fast it
  writes, and tells you whether to use it. It erases the card, so run it on a new one before you flash.
- **Progress bar:** one bar covers a whole Extract or Write and only moves forward. It names the step, shows **Step N of M**, and gives a time left learned from earlier runs on this PC.
- **Card picture:** while a card is flashed or saved, a picture of it beside the progress bar fills in. It shows skipped parts and the check apart from the write.
- **Send picture:** while a card is sent to a machine, a picture of the machine beside the progress bar fills in. Amber dots were sent, blue ones were already on the machine. A send that stops leaves the picture as it was, so you can see how far it got.
- **Card images in Windows:** a tip under the progress bar offers **Turn on**, which adds Compact, Move and Copy with PAD to a right-click on a card image. Close it to hide it for good.
- **Send to machine** (Stern Spike 2 and Spike 3 cards built with Remote access on; also a card on the Network tab) sends the changes to a machine over remote access, without taking the card out. A PAD build goes up as just what changed.
- **Send while the game runs:** when a build changes only video clips, and sounds that fit where the old ones were, they go in while the game runs: it is not stopped or restarted, and each new clip or sound is there the next time it plays.
- **What you see after a live Send:** a clip the game has loaded at that moment shows its new picture once another clip has played in its place.
- **Any other change** ends a game being played and restarts the game, and the log says which change it was.
- **Any other image** of the same layout is sent in full and the machine reboots. The machine's own data, dump and connectivity folders are never touched, and system files are replaced by copy and rename, never in place.
- **Wi-Fi start-up** (Network tab, Stern Spike 2) makes a machine on a USB Wi-Fi adapter join your Wi-Fi at the first attempt when it starts, in place of the minutes of failed tries the shipped set-up can take. It is one settings file on the card; the network, password and band stay as they are.
- **Machine health** (Network tab, under **Machine care**, every machine with Remote access) shows the machine's switches, coils and how busy it is.
  It changes nothing on the machine. Some games send fewer readings, and the page says so.
- **Phone page** (Network tab, every machine with Remote access, Stern Spike 1 and Tales of the Arabian Nights) puts the machine on your phone: turn it on and scan the code.
  It shows the scores of the game being played, the machine's screen (all but Chicago Gaming) and the remote buttons (Stern Spike 2 and Spike 3, Chicago Gaming except Pulp Fiction and Cactus Canyon 1.1.7, and the Jersey Jack, Spooky, Pinball Brothers, Barrels of Fun, American Pinball and Dutch Pinball games that have remote access).
  It works on your home network only, while PAD is open, and only for phones that have the code.
- **During a game on the phone page:** scores count up, and the player who is up stands on top.
  A new ball, a mode start, a game over and a new high score each show for a moment in dot-matrix letters.
- **Today's best on the phone page:** the three best scores of the day and the champion of the game being played.
  They count from the games sent while the phone page or the TV page is on. **Clear the scores…** under **TV and topper** empties both.
- **No motion:** a phone set to reduce motion gets every change at once.
- **Phone page scores and code:** **Send scores here** sets the score feed to this computer, and it reaches the machine with the next Write or Send.
  **New code** shuts out phones that used the old one.
- **Phone alerts** (Phone page, every machine with **Score feed** but Stern SAM and Whitestar) send your phone a notice when someone beats a score of yours, when a game ends on a new high score, when a machine has a problem, or when it is due for service.
  They reach the phone away from home too, with the phone page closed. PAD must be open on this computer.
- **Setting up phone alerts:** turn them on, install the free **ntfy** app on the phone and scan the code, or type the name shown.
  Then type your initials, so PAD knows which scores are yours, and press **Send a test**.
- **What phone alerts share:** they go through ntfy.sh, a free service. It sees the names, scores, games and service jobs in them, and so does anyone you give the code or the name to.
- **Player names** (Phone page, every machine with **Score feed** but Stern SAM and Whitestar): type up to four on the phone before a game.
  The machine shows and speaks each name when that player's turn starts, and **Play statistics** and **League night** use them too.
- **When player names show:** PAD must be open, and the machine's score feed set to this computer. The names stay until you change or clear them.
- **Players list** (Phone page, every machine with **Score feed** but Stern SAM and Whitestar): keeps a handicap from -3 (hardest) to +3 (easiest) for each name.
  Pick saved names on the phone before a game, and each player gets their own level on their turns.
- **Before a saved handicap works:** on Stern Spike 2 and Spike 3, write the card with **Handicap per player** ticked.
  On the other makers, tick **Handicap** on the Play options tab and install the game again. It makes your custom modes easier or harder for each player.
- **Changing the Players list:** add, rename or remove names in the app or on the phone. Removing a name keeps that player's photo and scores.
- **Suggested handicap:** after five games against other players, the app can suggest a level. It changes only when you say so.
- **Champion photos** (Phone page, every machine with **Score feed** but Chicago Gaming, Tales of the Arabian Nights, Stern Spike 1, SAM and Whitestar): after a high score, the phone page offers to take a photo.
  The machine shows it beside the initials and the score between games. Remove any photo under **Champion photos** on the Phone page.
- **Where champion photos are kept:** on this computer only. The machine shows them while the phone page is on.
- **Keep the phone and TV pages on when PAD is closed** (Network tab): the phone page, TV pages, score alerts, trophies, names, League night and chat votes go on from a small PAD icon by the clock. Off by default.
- **The PAD icon by the clock:** click it to open PAD. A game being played carries on, with its score and names. **Quit** in its menu stops the pages.
- **After a restart of the computer:** open PAD once, and the icon is back. Alerts about machine problems and service, and the smart plugs' schedule, only work while PAD is open.
- **League night** (Network tab, machines with **Score feed** but Stern SAM and Whitestar) runs a night for 2 or more players.
  Add the players and the machines, pick a format, and PAD draws each round.
  Scores fill in when a game ends if the machine's score feed sends to this computer, or you can type them.
- **League night formats:** match play for points, everyone plays everyone, best score on each machine, knockout and pin-golf.
- **Knockout:** two play, the higher score goes on and the other is out. The standings page shows the whole bracket, and each winner moves along its line to the next round.
- **Pin-golf:** every machine has a target score, and the fewest balls to reach them all wins.
  PAD counts the balls when the machine's score feed is set to send during the game too. Otherwise you type them.
- **League night standings:** turn on the standings page and open its address on a TV or a phone on your home network.
  Scores count up there, and each round's winner is shown big when the round is over.
  It has no key and can't change anything.
- **TV and topper** (Network tab, machines with **Score feed**) gives you pages for other screens on your home network.
  Turn them on, press **Send scores here**, and copy the links. There is no file to save and no script to run.
- **Scoreboard for a TV:** open its link in the browser of a TV, a tablet or a phone on your home network.
  It shows the games being played, today's best scores and the champions.
- **Overlay for a stream:** in OBS, add its link as a Browser source, 1280 wide and 300 high.
  It shows the scores, the player up, the ball and the running modes on a see-through background, and nothing while nobody plays.
- **Moments on both pages:** players swap places when the lead changes.
  On the TV, a finished game's score flies into today's best and a new champion fills the screen for a few seconds.
  On the stream overlay, a new champion gets a banner for six seconds.
- **Between games:** after a minute without a game, the TV page shows each champion with their photo, today's best, the latest trophies and "Press Start", one after the other in dot-matrix style.
  A new game brings the scores back at once. So does a tap or a key.
- **Topper screen:** a screen on top of the machine plays your own clips with the game.
  Pick a video, a GIF or a picture for each moment: waiting for a game, game start, each of your modes, game over and a new high score.
- **Set up the topper screen:** open its link there and tap the page once to fill the screen. **Try it** plays a clip there without a game.
- **Topper clips:** a moment's clip plays once and the waiting clip comes back. A picture stays for eight seconds.
  Clips fill the screen from edge to edge, so a wide strip shows the middle part of a normal video.
- **Topper clip files:** PAD keeps its own copy of each clip, so you can move or delete the file you picked.
- **Topper clips for one game:** pick the game under **Clips for**. Its own clips play instead of the ones for every game.
- **Names and handicaps on Stern Spike 1:** the relay needs one more wire to the machine, and **Also during the game** has to be ticked.
  The README saved with the relay program shows the wire. Without it the scores still arrive.
- **Score feed on Tales of the Arabian Nights:** join your Wi-Fi in the machine's own 2026 Remake menu, or plug in a cable.
  Then turn on **Score feed** on the Network tab, write the update and install it. Funhouse 2.0 can't send its scores.
- **Live pages on Stern Spike 1:** the machine sends its scores after each game. On the Score feed page, tick **Also during the game** to send the start, your modes and the scores while it is played. Off by default.
- **Score feed on Stern SAM:** the scores leave by the serial plug on the machine's CPU board (J4), and a small board or a computer beside the machine posts them. Click **Save the relay program...** on the Score feed page. The README in its folder has the parts and the wiring.
  - Tick **Ask players for their initials** and the display asks "Send scores?" after each game. On Yes, each player types initials on the game's own high score page. On No, the final scores are not sent.
- **Score feed on Stern Whitestar** (1999 to 2006, like The Lord of the Rings and Terminator 3): Write makes a new file for the CPU chip, U210, which you burn and fit.
  - The scores then leave by an unused pin of the driver board, J3 pin 11, and a small board or a computer beside the machine posts them. Click **Save the relay program...** on the Score feed page. The README in its folder has the parts and the wiring.
  - Tick **Ask players for their initials** to have the display ask "Send scores?" after each game, with the high score page's music. On Yes, the game's own high score page asks every player. On No, or after 20 seconds without a press, no final scores are sent.
  - Do not use it on a machine with anything plugged into J3. It does not fit in Ripley's Believe It or Not! 3.20 or work in Monopoly.
- **Topper sound:** off by default, so it does not talk over the game. Most browsers need one tap on the page before they play sound.
- **Champions on the scoreboard:** the best score each game has sent to this computer. The machine's own high scores are not read.
- **Trophies** (Network tab, machines with **Score feed**) are goals you make yourself: set a goal, name it and give it a picture.
  Each player who reaches it earns the trophy once. The TV page fills the screen with it, and the phone page lists every player's trophies.
- **What a trophy can be for:** a score, a mode, the best run of a mode, or several games, wins or days in a row.
  Tick **Only for the first player to do it** and only one player can ever earn it.
- **Before a trophy can be earned:** press **Send scores here** on the Trophies page, and type the players' names on the phone page before a game.
  A player without a name earns nothing.
- **Trophies for modes:** a mode you made with PAD can be won, or have a number of points to beat. If an older version of PAD put your modes on the machine, write them again.
  On Stern Spike 2 and Spike 3, a trophy can also be for playing one of the game's own modes to its end.
- **Trophies by initials:** on a machine whose **Score feed** asks for the players' initials, the initials put in after the game count as the names. The modes of that game earn their trophies then.
- **When a trophy is given:** a score counts when the game is over. Challenge games and team games earn no score trophies. Only games played after you made the trophy count.
- **Trophies without the app open:** on Stern Spike 2 and Spike 3 machines that record their games, PAD gives the trophies when it next copies those games. On other machines, trophies for a mode need the app open while you play, or **Keep the phone and TV pages on when PAD is closed** ticked.
- **Twitch chat** (Network tab) lets the viewers of your stream vote on what happens next in the game.
  They type the number of a choice in your chat, and the vote shows on the machine's screen.
  It works on every machine that sends its scores over the network, so Stern Spike 1, Stern SAM and Stern Whitestar machines can't take votes.
- **Setting up Twitch chat:** type your channel's name and tick **Let chat vote**. No password is needed.
  Set the machine's score feed to this computer and to send during the game, then Write the card.
- **While chat votes:** keep PAD open, or tick **Keep the phone and TV pages on when PAD is closed**.
- **What chat can pick:** your own modes, awards such as a ball save, and handicaps such as swapped flippers.
  Untick anything you don't want. The game's own modes and the extra ball are off by default.
- **What each game offers:** PAD lists only what your game can do.
  A Chicago Gaming card needs at least one of your custom modes before chat can vote.
- **When chat votes:** a vote opens by itself every 90 seconds, or when you press **Start a vote now**.
  You can change how long a vote stays open, the time between votes and the number of choices.
- **Watching a vote:** the page shows the time left as a ring, marks the choice in the lead, and shows the winner large when the vote ends.
  When choices end level, PAD draws the winner at random and says so.
- **Posting in your chat** is optional. Sign in to Twitch and PAD posts the choices and the winner in your chat.
- **Mode boards** (Network tab, under **Score feed**) rank machines on a custom mode you share with other owners.
  Join with an invite file from the board's owner, then Write the card. The tab's **?** shows how to start a board.
- **Challenge of the week:** a mode board can have a different mode each week.
  The machine offers the week's mode, and shows its leader and last week's winner between games.
- **Speaker** (Network tab) plays music from your phone through the machine while nobody is playing it.
  Tick it, Write the card, then pick the machine in the AirPlay list, or on Android in an app that plays to
  DLNA speakers, such as BubbleUPnP. It works on Stern Spike 2 and Spike 3
  games and on most Jersey Jack games, and the music stops at Start.
- **Also play over Bluetooth** (Speaker page) plays any app on the phone, Spotify too, with no home network.
  A Spike 2 machine needs a USB Bluetooth adapter, such as a TP-Link UB500. A Spike 3 or Jersey Jack machine can use
  its own Bluetooth, or an adapter.
- **Show a light show on the screen while music plays** (Speaker page) moves bars and a pinball to the beat.
- **Room lights** (Network tab) makes smart lights in the room follow the game.
  They dim at the start, pulse in multiball, flash on a jackpot and go back to how they were after the game.
  The machine tells a WLED light directly, and any other light through Home Assistant.
- **See it before you buy a light:** the Room lights page draws a room. Click a moment to see its light there.
  **Play the game and watch the room** starts the game in the emulator, and the drawn room follows it.
- **Room lights setup:** add each light by its address, pick what each moment does, click **Try**, then Write the card.
  It works on Stern Spike 2 and Spike 3, Jersey Jack, Spooky, Barrels of Fun, American Pinball, Dutch Pinball,
  Pinball Brothers and Chicago Gaming games. The page says which moments your game can't tell.
- **Building again** onto this app's own untouched build updates it in
  place, so only what changed is written. This works on Stern Spike 2 and
  Chicago Gaming cards; other games are always built from the original.
- **Picks made in another folder?** The warning names both folders and says
  which field to change (**Project Folder** on the Extract tab).
- **Building onto another card** than the project came from asks first,
  and says what the build will and won't carry. To move mods to a new game
  version, use *Transfer Mods to New Version*.
- **Picks are converted ahead of time.** While the app is idle it converts
  your picked sounds, clips and pictures, so a build starts sooner.
- **Your project goes with the build.** A card or update PAD writes carries your settings and custom modes,
  so extracting it later gives them back. **Minimum**, **Standard** (on by default) and **Full** pick how
  much goes in. Spike 1, Bon Jovi and Alice can't carry it.
- **Modified Files** previews what the build packs. Click a header to
  sort; **Export CSV** saves the list.
- **Jersey Jack** builds a USB install stick, or writes straight onto the
  game's SSD. The tab's **?** has the steps.
- **A second Jersey Jack Write is faster.** It packs only what changed and updates the last ISO built for
  the project. If that ISO can't be reused, a whole new one is written and the log says why.
- **Chicago Gaming** can write straight onto the card in your reader: pick
  **Write to card** under Destination. No image file is made.
- **Spooky's pinHeck games** (Rob Zombie, Domino's, The Jetsons and America's
  Most Haunted) flash the whole SD card from the Write tab.

### Build queue (every maker)

**Build queue…** under Destination builds several projects one after
another, so you can leave them running overnight.

- **Add** puts the open project on the list, with the file name, build
  location and options you have on the Write tab. **Add another project…**
  lists your other projects. If the file it makes is already there, the app
  asks once, when you add it.
- **Order:** drag a project, or use its arrows, to build it earlier or later.
- **Start building** works down the list. Changes you make to a project are
  picked up when its turn comes. Your open project is back when it ends.
- A build that fails doesn't stop the rest. Neither does one that needs an
  answer from you: it is skipped, and its row shows the question. **Yes, build
  it** puts it back in the queue.
- **Stop after this build** or **Cancel** stops the queue. The rest stay on
  the list, also after a restart. The queue only starts when you start it.
- The queue makes image files. It doesn't write to SD cards or SSDs.

**While any job runs** the computer doesn't go to sleep (the screen still can),
and the app's taskbar button shows the progress on Windows. A desktop notice
tells you when a job of more than a minute has ended while you were in another
window, and after each build in the queue. Both can be turned off under
**Jobs** in the gear menu.

### SD card size (Stern Spike 2 and Spike 3)

Videos and lengthened sounds go into the card's games partition, which has
only the room Stern left: a few hundred MB on a stock 8 GB card.

- **SD card size** builds for a bigger card, and the games partition grows
  to fill it. Spike 3 cards are 64 GB, and can be built for 128 GB or 256 GB.
  Flashing a bigger image takes longer.
- **Smaller 16 GB card** (Spike 2) builds a 14.82 GB image for cards sold as 16 GB
  that hold a little less.
- **Make the image as small as it can be** (Spike 2) cuts the finished image down to
  what it holds, plus some free room.
- **A build that won't fit** stops before writing anything and names the
  smallest card size that could take it. PAD asks whether to build it for that
  size.

### Editions (Stern Spike 2 and Spike 3)

One card can hold several editions of a game (a Standard and a 70th
Anniversary look, say), picked by **Edition** under Adjustments > Machine
Settings > Attract Mode. On Spike 2, the same games as music modes; on
Spike 3, Star Wars ELG 1.10, Fallout 0.81 and 0.82 and Transformers 0.96
(the other Spike 3 games use every setting Edition could take).

1. Make each edition its own project from the same card.
2. On the Write tab, **Name the editions…** gives every project the same
   names in the same order. Write each one.
3. On the Multi-boot tab, add the images (edition 1 first), tick
   **Compact build** (Spike 2), and tick **No menu: boot the edition the game's
   EDITION setting names** in Menu settings.

The card then shows no menu, and a change to Edition takes effect at the
next power-up. A whole new game built on the stock one can be one of the
editions: give it its own name with **Name the editions…**, and its own
title and attract with **Replace the game's attract** on the Attract tab. The editions share the machine's settings, so give every
edition music modes, or none.

## Plugins tab (Stern Spike 2 and Spike 3)

My machines shows what the app has put on a machine's card as a list under **From PAD on this card** (remote
access, remote buttons, the mode runtime, the Bluetooth headphones plugin and its version), so you can see
at a glance whether a plugin is on it.

Optional add-ons that other people made and publish themselves. A plugin is not part of this app: when you
install one, the app downloads the version you pick from its author's own project and keeps it on this
computer beside your settings, so updating the app leaves it installed.

Each plugin has these parts:

- **On this computer.** The versions its author has published, newest first. The newest is the one offered,
    and the tab says when a newer one than yours is out. The ones marked *tested with this app* were proven
    with this release of the app.
  - **Install** downloads and checks it. A version newer than the app has been tested with can be installed too
    and is marked as not tested yet.
  - If gitlab.com answers that this computer must wait, the tab says for how long: gitlab.com allows a set
    number of requests an hour from one internet address, and its pages in a browser count.
  - **Install from files** is for a computer that cannot reach gitlab.com: download the release's two `.tar.gz`
    files and its `SHA256SUMS` elsewhere and pick all three.
  - **Remove** takes it off this computer; cards already written keep it.
- **On your cards.** Tick it for the open project, then Write: cards written from that project carry it.
  Untick it and Write again to take it off. *Exactly what it changes on the card* lists every file.
- **On your machine.** Shown when remote access is set up (Network tab).
  - **Put it on the machine now** makes the same changes on the machine's card over your network, with no card
    to write. **Take it off the machine** undoes them.
  - The machine restarts either way (about a minute). The game, its settings and high scores stay as they are.
  - The open project's tick follows, so a card you write from it later matches.

### Bluetooth headphones

Made by mattlqx (<https://gitlab.com/mattlqx/spike-pinball-bluetooth>). It adds a Bluetooth entry to the game's
own menus, a volume for each headset, and cabinet speakers that can go quiet while headphones play.

- **Spike 2** needs a USB Bluetooth adapter plugged into the machine. A stick that is Wi-Fi and Bluetooth in one
  does both from one port: with the plugin on, this app adds the drivers for Realtek RTL8821CU sticks (such as
  TP-Link's Archer T2UB Nano, 2.4 and 5 GHz), Realtek RTL8851BU Wi-Fi 6 sticks (such as TP-Link's Archer TX10UB
  Nano, 2.4 and 5 GHz) and the Bluetooth half of RTL8822BU ones, plus Realtek Bluetooth 5
  dongles (TP-Link UB500). A stick that arrives as its "driver disc" is switched to the stick by itself.
- **Spike 3** uses the machine's own radio; its card must be unlocked with your own key, as for anything else written to a Spike 3 card.
- **Which games.** The game versions its author lists on his project page. Plugin versions 0.4 and newer find what the menu
  needs in the game each time the game starts, so a game program this app has changed (Music
  Mode rows, editions) can have the Bluetooth entry too. v0.3 knew exact game programs only: on a changed one
  it showed no Bluetooth entry at all, so update the plugin if that is what you see.
- **How it works on the machine** is on the tab itself, with pictures: pairing in Service, using it as a player
  (hold the left flipper with no game running), each headset's volume and the cabinet speakers.
- **Spike 3, v0.4.4 on:** one line of the machine's Bluetooth start-up script is changed as well, so paired
  headphones are still paired after the machine is switched off and on. It is the change the plugin's own
  installer makes; taking the plugin off puts the script back.
- **If the Bluetooth entry goes away** after the game crashed: the plugin switches itself off when a game ends
  badly. With remote access set up (Network tab), **Check it on the machine** on this tab switches it back on.
- Paired headphones and their settings are kept on the machine, not on the card.

## Make a video of your retheme

**Retheme map > Share reel…** makes a video of about a minute, ready to post.

- **Choose clips** fills a strip of film with what the video will show, each clip with its picture and length. Nothing is drawn yet.
- **Leave a clip out:** drag it off the strip, or select it and press Delete. The video gets shorter by that clip. **Put back** brings back every clip you left out.
- **Make video…** asks where to save it and draws what is on the strip. A line runs along the strip to show how far it is. Afterward you can change the strip and make another one.
- **What it shows:** the title you type, your clips beside the originals, up to five new callouts, your music, and a last page that counts what you replaced.
- **Only your work:** a clip or sound you did not replace is never shown as yours, and the game's own music is never used. With no new music, you hear your clips' own sound.
- **Original clips from:** on Stern Spike 2, a project extracted from a custom card has no originals in it. Pick the game's official card image and they are read from there.
- **Originals of other games:** extract the official version into a folder next to your project and the reel finds it. A clip with no known original plays alone.
- The video is an .mp4 that plays in any browser. Making it changes nothing in the project.

## Print the apron cards

**Project ▾ > Apron cards…** makes the two printed cards beside the flippers and saves them as a PDF.

- **Left card:** the rules. Your custom modes are filled in, each with how to start it. Add your own lines, and untick a mode to leave it off.
- **Right card:** free play or your price, and the scores to beat. **Fill in starting scores** reads the scores the game starts with from its card image or game file.
- **Background:** a picture from the project, a file, one from **Make a picture…**, or a plain color.
- **Card size:** filled in for Stern, Williams and Bally, Data East, Sega and Capcom. For other makers, measure a card from your machine and type its size.
- **Long text** is made smaller to fit. If it still does not fit, the window names what was left out.
- **Printing:** both cards are on one Letter or A4 sheet with cut marks. Print it at 100% (actual size), then measure the ruler on the sheet: it should be 50 mm.
- The cards are saved with the project and go into its mod pack.

## Make a translite

**Project ▾ > Translite…** makes the art for the backbox glass and saves it as a PDF for a print shop.

- **Glass size:** filled in for Stern, Jersey Jack, and Williams and Bally WPC. Data East and Sega games came with different sizes, so pick yours from the list. For other makers, measure the glass and type its size.
- **Before you pay for a print,** measure your own glass.
- **Screen opening:** on by default for Jersey Jack, whose screen shows through the glass. Nothing is printed there, and the title and logo keep clear of it. The size comes from a photo of The Hobbit's backglass, so measure yours and type it.
- **Picture:** one from the project, a file, or one from **Make a picture…**. The window warns when it is under 150 dots per inch, too small to print sharp.
- **Sharpen the picture** makes a small picture 4 times as wide and high on your graphics card. **Undo** brings the first one back.
- **Logo:** a picture with a see-through background works best.
- **Title:** your own words, in any font on this PC.
- **Cut marks and bleed:** on by default. The picture then goes 1/4 in past the cut line, so no white edge shows. Untick it for a page that is exactly the size of the glass.
- **Printing:** ask for 100% (actual size) on backlit film.
- The translite is saved with the project and goes into its mod pack.

## Compare two projects

**Project ▾ > Compare projects…** lists how the open project (A) differs from another project (B) of the same game.

- **Compare:** pictures, scenes, themes, text, videos, sounds, music modes, service menu, options and modes, with search, filters and a web page report. Comparing changes nothing in either project.
- **Wipe** lays project A over project B in one frame. Drag the line to compare them. **Side by side** shows the two next to each other.
- **Playing:** two videos play together, and you hear project B. For two sounds, **Hear** picks which one plays.
- **Every maker:** pictures, text, videos, sounds, music modes, service menu, options and packs.
- **Stern Spike 2 and Spike 3 only:** scenes and themes.
- **Stern only:** modes. On other makers PAD keeps one set of modes for the game, so every project of it has the same ones.
- **Options, layouts and modes:** one that is merged takes the place of the one in (A). The two are not mixed. Server addresses, passwords and PINs are never compared or copied.
- **Ticks:** a picture, video or sound that is the same in both projects is still listed when its own ticks differ, such as Loop or Keep original size. A tick for every video or sound is listed but not merged. Change it on its tab.
- **Videos and sounds:** a merge copies them into the folder **Merged files** in (A) and picks them on its tabs.
- **Reference:** add an untouched extract of the original game to see who made each change.
- **Merge into (A):** brings the ticked rows in as ordinary edits and lists what it could not match. The merged rows leave the list and move into project A.
- **Undo merge:** takes the merge back until you close PAD. Its rows move back into the list.
- **Save pack…** keeps the ticked rows in one file (.padpack). **Open pack…** uses it in place of project (B), so it can be merged later or on another PC. A pack holds the changed files, but no folder names from your PC.

## Mod Pack tab

A mod pack is a small zip of only your changed files, to share.

- **Export** packs every change since the folder's last extract. It
  records which card and version it came from.
- **Import** writes only the files this extract has. It names everything
  it skips and why (**Details**), and refuses a pack that fits nothing.
- **A pack also carries** your staged Default Settings, high-score
  defaults, image and scene names, music modes and random clips.
- **Your modes come along** on every maker that has a Modes tab. If you
  already have a different mode of the same name, the app asks which to keep.
- **Files swapped on the Partitions tab** can't be applied by an import.
  Import puts them in the project's `card_files/` folder, ready for one
  right-click **Replace** there.
- **Working files** (decrypted blobs, raw `.img`s) are left out, so a pack
  weighs what its assets weigh.

### Mod library

Lists packs other owners made for your maker's games. **Install** downloads
one and adds it to the open project, after showing what it changes. See
[Mod library](mod-library.md) for the rules and how to share yours.

**Showcase** (the shelf icon at the top of the window) shows whole games people made: the ones you got, yours, and the ones
their creators share. See [Showcase](showcase.md).

### Port + build

Pick one or more stock card images (the .raw from the manufacturer: a new
firmware, the other model, or several) and a folder to build into, then
press **Port + build**: each card is extracted, your mods are transferred
onto it and it is built, in one click. The log names everything skipped.

It works for every maker with a Mod Pack tab. A file with a name of its own
keeps your replacement even when the maker changed the original, and the
log says so. A sound or picture that only has a number goes by its content,
so it never lands on a different sound. Modes move when the app knows the
new version; otherwise they stay in the old project and the log says so.

The page then draws what happened: each kind of change (sounds, videos,
pictures, text and so on) crosses from your project to the new version with
how many went over. The ones that can't go stay on the left, marked. Click
a kind to see which they are and why.

**What's new in this version?** extracts the card (once: Port + build
reuses that extract) and lists the videos, sounds, pictures and on-screen
text the new version adds, changes and drops against your project's
version, so you know what may need a replacement of your own. It says
which of your replaced slots the new version changed or dropped, and
whether your modes can run on its game program. The full list is saved
beside the builds as `<card> - what's new.txt`.

### Transfer Mods to New Version

New game code re-lays-out the card, so a pack can't simply be applied.
This panel (**Advanced**, folded under Port + build) moves your mods from
an old extract onto a fresh one, one step at a time.

| Field | What it is |
|---|---|
| Your old extract | Where your mods come from. Always needed. |
| The new stock extract | Where they go. |
| A stock extract to compare against | Optional. Keeps the factory's own changes from passing as yours. The same version as your old extract is best. |
| The new card image | What the build goes onto. |

- **The page draws the result** like Port + build does: what moved to the
  new version, and what stays behind and why.
- **Sounds are matched by content**, so a replacement follows its sound
  even if its number moved. Its music modes and random clips go with it.
- **Pictures and videos** are matched by their on-card identity, so they
  land on the right slot even when the new firmware renamed every file.
- **Default Settings** come across by the firmware's own names.
- **Pro to Premium/LE** (or back): point it at the two models' extracts
  and whatever they share transfers.
- **The log shows the plan** before you confirm: every sound that moved
  and everything that can't be carried, with the reason. Unmatched text is
  listed in full in `logs/unmatched-text.txt`.
- **Running it again** replaces the last run instead of stacking on it.
  Slots you re-pointed yourself are kept.
- **A folder extracted from a card this app built:** fill the compare
  field with a stock extract, and both the baked-in mods and the folder's
  own picks carry over.
- **No stock copy of your old version:** a stock extract of the new one
  works for Stern sounds and pictures. Sounds are lined up by the game's
  own sound requests.

## Compare tab

Sets two things side by side and lists every sound, video, picture, text
and other file as Added, Modified, Moved or Deleted.

- **Image…** compares two card images: what changed between two versions
  of a game.
- **Folder…** compares two project folders: what differs between two of
  your extracts, including tab settings and color profiles.
- Folders are read as they are now, so a replacement you picked shows as
  Modified. Opening a folder row opens that file.

## Partition Explorer

Shows the partitions and files inside a card image, a disk image or a game
file, with no mounting and no WSL.

![The Partition Explorer tab browsing the 6.4 GB game partition of a Godzilla LE card image](../../docs/screenshots/partition-explorer.png)

- **The map** at the top draws the card to scale, with a block for each
  partition. Click one to see its folders by size, and a folder to look
  inside. The path above the map, or Esc, takes you back.
- **Preview** shows text, images and fonts.
- **Changed** marks the files the app replaced on that image.
- **Replace with…** (right-click) swaps a file in the image for one of
  your own, at any size. It writes into the image at once, with no undo.
  It is hidden where files can't be replaced, and the tab says why.

What each maker's tab opens:

| Maker | Files | Replace files |
| --- | --- | --- |
| Stern Spike 1, 2 and 3 | card images | yes |
| Jersey Jack | game ISOs, disk images | no |
| Pinball Brothers | game ISOs, disk images | in disk images |
| Spooky | game ISOs and ZIPs, disk images | in disk images |
| Dutch Pinball | the Alice in Wonderland image, disk images | in disk images without a backup inside |
| Barrels of Fun | the Bon Jovi update, disk images | in disk images |
| Chicago Gaming | installer images, saved Cactus Canyon cards | on the card's own partitions, not in the game's |

A Chicago Gaming image holds the game in a second image, `emmc.img`. The tab
lists its partitions as `emmc.img p1` and `p2` and opens on the game's files.
Change those on the Replace tabs and use **Write**.

A game ISO or ZIP holds a compressed backup of the machine's drive. PAD
unpacks a partition to a temporary folder before showing it. A big one waits
for you to press **Unpack**, takes minutes and needs as much free space as the
button says. The folder is deleted when you open another file or close PAD.

## Projects, history and the log

Every folder you extract into is a **project**. A hidden file in it keeps
the manufacturer, the stock image and every form on every tab, so opening
it again restores the whole setup.

- **The blue folder button** (next to Home) has **New project…**, **Save
  project as…** (a full copy without the `build\` output) and
  **Projects…** (sizes, notes, and **Archive** to free disk space).
- **The window title** names the project and the detected game and
  version (e.g. "Led Zeppelin v1.22.0 LE"), so several open versions stay
  apart in the taskbar.
- **ⓘ** beside the project folder shows its file counts, sizes and how many
  files are changed.
- **Change history…** (folder button) lists the earlier states of the
  project, with every pick, edit, build and revert between them. **Go back to
  this point** puts the whole project back the way it was then (sounds,
  videos, images, text, fonts, scenes, colors, modes and settings). How it is
  now is kept too, so you can return to it.
- **The timeline** above that list shows the same states, day by day. Drag
  along it to see what changed at each one, and what going back there would
  change. Dragging changes nothing: only the button does.
- **Reading the timeline:** a taller bar is a bigger change, its colors are
  the kinds of change, and a flag is a card you built. The arrow keys go one
  state at a time, Page Up and Page Down one day.
- **When PAD keeps a state:** when you open or close the project, a few
  minutes after a change, and before a Write, an Extract, a Reset, a Revert
  all or an import. The copies take at most 5 GB of the project folder. You
  can change that, or turn it off, at the top of the Change history list.
- **File locations…** (folder button) lists every file you added to the
  project and the folder it is in: replacements, random clips, music modes,
  custom modes and the rest. Double-click one to show it in your file browser.
  The same window opens for one row from its right-click menu on Replace Video,
  Replace Audio and Replace Images.
- **Relink moved files…** (folder button) fixes a project moved to another
  PC or drive. Point it at the folder that holds your files now; nothing
  is copied or written until you press Relink.
- **Export replacement files…** (folder button) copies every video, sound
  and picture the project uses into one folder (`Video`, `Audio`, `Images`)
  with a `replacements.json`, plus the Scenes edits (`Scenes.zip`), the
  modes (`Modes.zip`), text edits, defaults and font changes; **Import
  replacements…** puts all of it back on a fresh extract.
- **Team…** (folder button) lets several people work on one project, each
  on their own PC.
  - Everyone extracts the same card and picks the same team folder, one
    that OneDrive, Dropbox, Google Drive or a network drive keeps the same
    on every PC.
  - Each part of the project (Videos, Images, Sounds, Scenes, Text, Fonts,
    Modes, Color profiles, Defaults and attract) belongs to whoever
    **Take**s it.
  - **Share my parts** copies yours into your own folder of the team
    folder; **Get from the team** replaces each other part with its
    owner's, files copied into the project's `Team files` folder. Nobody
    writes into anyone else's folder, so the sync service never makes
    conflict copies.
  - When someone shares, a **Team: N new** chip shows in the top bar.
  - The team folder can instead be a clone of a Git repository the team
    shares (GitHub, GitLab, your own server). The app does the Git work:
    **Share my parts** commits your folder and pushes it, **Get from the
    team** and the regular check pull.
  - With Git LFS installed, videos, sounds and pictures go into LFS.
    Everyone needs Git (and Git LFS if the team uses it) and a clone they
    can push to.
- **Recent paths:** every file and folder box keeps a dropdown of your
  recent paths, per manufacturer.
- **Drag and drop:** drop a file or folder from the desktop on any
  Browse…/Choose…/Add… button, path box or Replace row to pick it. It is
  checked just like a pick from the picker, and a refused drop says why.

**App-wide settings** describe you or your cabinet, not a card: theme,
window, volumes, the Emulate country and power, and the Default Settings
presets.

**The log** opens with earlier sessions' lines in it, dimmed above a cut
line. ⚙ > **Logs** turns that off or opens the full log history.
Right-click the log > **Copy current session log** copies just this
session.

**Finished messages** form from dots like a pinball display, in the status
bar after an Extract and in the message box after a Build, card write or
Send. They repeat until you use the mouse or keyboard or pick the window.

**Opening a picture or a machine** grows the thumbnail into its preview and
a maker's or machine's card into its page. A system set to reduce motion
switches straight over.

**Bars, windows and the menu** move smoothly too, and a change of theme
cross-fades. Reduced motion switches all of it straight over.

**Sorting or filtering a list** slides its rows to their new places, and
folded groups open smoothly. Nothing moves with reduced motion on.

**Language:** English (US and UK), Spanish, German and French. Switch with
⚙ > **Language** in the top bar.

## Discord

**Discord** in the top bar (also ⚙ > **Join our Discord**) opens the PAD
Discord server in your browser: ask questions, share what you made and hear
about new releases.

## Report a problem

**Report a problem** (the flag in the top bar, also ⚙ > **Report a problem…**, and a
link on every error box) sends what happened straight to the developer.
Write what you did and what you expected; the app fills in the rest.

- **What goes with it:** the app's version, your system, the manufacturer
  and tab, the card and project it has open with their build history, and
  the last 300 lines of its log.
- **A picture** is optional: a file, **Take a picture of the app**, or a
  picture you copied (a Win+Shift+S snip, Print Screen, a copied image):
  press **Ctrl+V** anywhere in the window. Ctrl+V works the same in the box
  you answer a developer's question in.
- **What will be sent** shows the whole record before anything leaves
  your PC. Tick **Leave file paths and my account name out** to have
  those blanked.
- **No email is asked for.** The app remembers the reports it sent and
  asks after them now and then; when a release addresses one, a notice
  at the top says so, with the developer's note if there is one.
- **Your reports** (a button in the window, and on the notice) is a board
  of every report this app sent: Received, In the queue, Being worked on
  (with how far along the fix is), Fix ready and Done. Each card shows its
  ticket number; mention it if you write about the problem elsewhere.
  **Check now** asks for the latest.
- **A question from the developer** shows as a notice at the top and a
  **Needs your answer** card on the board. **Answer it** opens a box to
  write your answer and add up to five files; it goes straight back.
- **Save as a file…** writes the same report as a .zip to attach to a
  Discord post or a mail when the service cannot be reached.
