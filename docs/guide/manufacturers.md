# Supported manufacturers

[← Back to the README](../../README.md)

What the app can do for each manufacturer's machines, and the files it
reads. The README has the short table; this page has the detail. How
each tab works is in [Using the app](using-the-app.md), [Emulate](emulate.md)
and [Multi-boot cards](multi-boot.md).

## Mode tools on every maker

- **Save, load and copy:** one mode, or all of a game's modes, goes into one file with the files it uses. Loading keeps the modes already there.
- **Copy to another game:** keeps what the other game can use and lists what it left out.
- **Change the game's own modes:** on Jersey Jack, American Pinball, Dutch Pinball, Barrels of Fun, Spooky and Pinball Brothers, the Modes tab lists them under yours. Pick one to change what that mode can change.
- **Game modes wait for yours:** on those makers, the game's own modes and
  multiballs wait while your mode runs and can start again when it ends. Yours
  pauses for the few that cannot wait, and the mode's form can change all this.
- **Bigger mode rules:** on Jersey Jack, Spooky, Pinball Brothers, Barrels of
  Fun, American Pinball and Dutch Pinball, modes can share a list you pick
  from, light their scoring shots and run on after the ball ends.
- **Cut from a video:** makes a mode's clip, sound or picture from a video file. The Big Lebowski and Alice Cooper take sound only.

## American Pinball

- **Games:** 6 (Houdini, Oktoberfest, Hot Wheels, Legends of Valhalla, Galactic Tank Force, Barry-O's BBQ)
- **Reads:** `.pkg` (AES-256-CBC encrypted ZIP)
- **Tabs:** Extract, Replace Audio, Replace Video, Replace Images, Replace
  Text, Scenes, Color Profile, Themes, Retheme Map, Write, Mod Pack, Default
  Settings, Compare, Emulate, Multi-boot, Modes, Attract, Video Modes,
  Network, Play Statistics, Service Menu, Play Options, Start Menu, Visual
  Pinball
- **Inside the tabs:** Save machine logs, Auto-transcribe, Music ID

- **One key opens every title.** The game tree is an encrypted ZIP behind
  a small header, and a single static key decrypts every title from 2020
  to 2024. Write re-zips the changed tree and encrypts it the same way.
- **Emulate AP** plays a title from its `.pkg` on this PC (Legends of
  Valhalla first), with a virtual playfield of lights and switches. On a Mac
  it runs in a container: see [On a Mac](emulate.md#on-a-mac).
- **Auto-name call-outs** writes what each callout says in its comment on
  Replace Audio. The file keeps its name, which the game needs.
- **Practice and accessibility:** hold both flipper buttons in attract to play one
  mode as a practice game. Color-blind insert colors and spoken scores are set up
  on the Modes tab, with their rows on the game's settings page.
- **Planned:** extracting from the Clonezilla `.iso`.
- Format notes: [docs/AP_PKG_RE.md](../../docs/AP_PKG_RE.md).

## Barrels of Fun

- **Games:** 4 (Labyrinth, Dune, Winchester, Bon Jovi)
- **Reads:** `.fun`
- **Tabs:** Extract, Replace Audio, Replace Video, Replace Images, Replace
  Text, Scenes, Color Profile, Themes, Retheme Map, Write, Mod Pack,
  Partition Explorer, Default Settings, Compare, Emulate, Multi-boot, Modes,
  Attract, Video Modes, Network, Play Statistics, Service Menu, Play
  Options, Start Menu, Speaker lights, Visual Pinball
- **Inside the tabs:** Save machine logs, Auto-transcribe

- **Needed for recent firmware.** From the April 2026 firmware (Winchester
  4/29, Dune 5/13) BOF ships a custom Godot pack no public extractor reads,
  GDRE Tools included. The app reads it natively.
- **Emulate BoF** plays Dune, Winchester, Labyrinth or Bon Jovi on this PC, with the
  cabinet switches in their own window. On a Mac it runs in a container: see
  [On a Mac](emulate.md#on-a-mac).
- **Default Settings** changes what a fresh machine starts with, such as
  free play, balls per game and the high-score names, for Labyrinth, Dune
  and Winchester. Bon Jovi's can be read but not changed.
- **Custom modes** you make on the Modes tab go on Dune and Winchester through
  Write: install its update from a USB stick as usual. For Labyrinth, they go
  on with a Multi-boot card. For Bon Jovi, **Try it** plays them in the
  emulator only.
- **Auto-name call-outs** writes what each callout says in its comment on
  Replace Audio. The file keeps its name, which the game needs.
- **Multi-boot** (Labyrinth): the stock `.fun` and other builds become one
  update with a boot menu. See [Multi-boot cards](multi-boot.md).
- **Practice and accessibility:** hold both flipper buttons in attract to play one
  mode as a practice game. Color-blind insert colors and spoken scores are set up
  on the Modes tab, with their rows on the game's settings page.
- **Bon Jovi can't be written yet.** Its `.fun` is a vendor-signed disk
  image, so the app can read every asset and emulate the game, but can't
  build an update. Image Info says how an owner could help; notes in
  [docs/plans/bonjovi.md](../../docs/plans/bonjovi.md).

### What Extract does

- Decrypts the `.fun`, pulls out the Godot pack and reads its own file
  directory, so every entry lands byte-exact and is checked against its
  MD5.
- Decodes the game's assets into normal files: QOA audio to WAV, textures
  to WebP, fonts out of their Zstd container.
- Lays the game's own tree out under `pck/`, plus friendly copies of the
  imported assets under `pck/_EDITABLE ASSETS/` (`audio/`, `images/`,
  `video/`, `fonts/`).
- No GDRE Tools needed for any current build; only an old Godot 3 pack
  still goes to GDRE.

### Editing

- **Audio, textures, fonts:** edit the copies under `pck/_EDITABLE
  ASSETS/`. Keep each file's name: the 6-character hash in
  `title_card-7787d7.webp` pairs it back to its Godot file.
- **Video and other plain files** sit at their real path under `pck/`
  (videos in `pck/assets/videos/<mode>/`). Replace them in place, keeping
  the name.
- **Replace Video** lists the ~300 Ogg Theora mode clips (Dune: 297 at
  1280x720). A replacement is re-encoded to the slot's size and frame
  rate, and may be any length: Write re-points the pack's offsets.
- **Loop** on Replace Audio (on by default for `*LOOP*` tracks) makes a
  replacement loop to fill its mode instead of going silent.
- **Write** repacks a new `.fun` and dates it a day past the installed
  code (the editable *Update version* field), so the machine accepts it.
  **Modified Files** previews what will ship.
- **Not round-tripped yet:** edited `.ogg` and `.ttf`/`.otf` files, and the
  compiled scripts and scenes. The build log says so.

## Capcom

- **Games:** 6 (Pinball Magic, Airborne, Breakshot, Flipper Football, Kingpin, Big Bang Bar), every version PinMAME runs
- **Reads:** `.zip` (MAME ROM dumps; the zip can have any name, the version is read from the ROMs inside)
- **Tabs:** Extract, Replace Audio, Retheme Map, Write, Mod Pack, Compare
- **Inside the tabs:** PinMAME capture

Basic extract reads every sound out of the sound ROMs (u28-u31) and writes
each one whole as a WAV in `audio/`, with `audio/sounds.csv` listing them
(`u28_017.wav` is sound 17 in u28's sound table). It needs only ffmpeg.

Write puts changed sounds back on the sound ROMs and gives you a zip with
the new chips to burn. Every sound keeps its original length: a longer one
is cut, a shorter one ends in silence.

The capture is the same as Data East's: it runs the game in attract mode
under PinMAME and records the DMD animations with their sound as one MP4
per scene, and needs libpinmame too.  You supply the ROMs.

## Chicago Gaming Company

- **Games:** 5 (Medieval Madness Remake, AFM Remake, MB Remake, Pulp Fiction, Cactus Canyon)
- **Reads:** `.img` (the raw bootable installer image; Cactus Canyon ships on a microSD master, so image the whole card to `.img`)
- **Tabs:** Extract, Replace Audio, Replace Images, Replace Text, Color
  Profile, Retheme Map, Write, Mod Pack, Partition Explorer, Default
  Settings, Compare, Emulate, Multi-boot, Modes, Video Modes, Network,
  Service Menu, Play Options, Visual Pinball
- **Inside the tabs:** Direct SD, Flash, Save card as image, Save machine
  logs, Auto-transcribe, Music ID

The installer `.img` nests three disk images inside each other, with no
encryption. The app opens all three; you get the game's asset tree.

| Game | What you get |
|---|---|
| MM / AFM / MB Remakes | A few hundred `.wav` callouts per game, plus the original WPC ROM and boot bitmaps |
| Pulp Fiction | 6 sound banks decoded into ~1,000 `.wav` files, repacked on Write ([docs/CGC_BNK_RE.md](../../docs/CGC_BNK_RE.md)) |
| Cactus Canyon | The Williams DCS sound ROMs, CGC's 756 added sounds and 2,044 colour display pictures, each repacked on Write ([docs/CC_REVISITED_RE.md](../../docs/CC_REVISITED_RE.md)) |

### Changing the dot-matrix pictures (MM, AFM, MB)

- **Pictures:** Extract puts every picture of the original game's display in `dmd_pictures/`, one pixel a dot. Change one on the Images tab with your own file or dot by dot, or turn a video clip into one of the game's animations.
- **Shades:** 4 shades, and some pictures only 2. A few pictures may show their two middle shades the other way round on the machine.
- **Room:** Write puts them in the game's ROM. A picture it has no room for is named in the log and stays as it was.

### Code mods on Write

- **pad_mods folder:** C files in the project's `pad_mods` folder are built for the machine on Write (`pad_mods/lib/hook.c` becomes `lib/hook.so`). They are linked against the libraries on the card being written, and the sources never ship. Building needs `arm-linux-gnueabihf-gcc`.
- **Video modes (Medieval Madness, Attack From Mars, Monster Bash, Cactus Canyon):** a video mode made in the Video modes tab goes on the card with Write and plays on the remake's dot-matrix display as colored dots. On Medieval Madness it takes the place of the game's own video mode: when the game lights it (spell F-I-R-E) and the ball lands in the left popper.
- **When a video mode starts on the other three:** they have no video mode of their own to replace, so every third ball a player puts in the left popper (Attack From Mars), the right popper (Monster Bash) or the saloon popper (Cactus Canyon) starts one. The game pauses with the ball held, the video mode plays on the flipper buttons and the launch button (Start on Cactus Canyon, which has none), its score is added to the player's, and the game goes on. The player's Dots view shows what the panel will show.
- **Checked before writing:** every program or library going onto the card must be 32-bit ARM hard-float and need nothing newer than the machine's glibc 2.13. One that fails stops the Write before anything changes, since a bad preloaded library boot-loops the machine.

### Remote access and the score feed (Network tab)

- **Games:** Medieval Madness 3.00, Attack From Mars, Monster Bash, Pulp Fiction and Cactus Canyon 1.13. Not Lyman Sheats' Cactus Canyon 1.1.7, which runs on a different system.
- **What you need:** a network cable from the machine's computer board to your router. Install the image PAD builds once, the usual way.
- **Remote access:** lets PAD see the machine, send your changes over the network, start the game again and collect its logs. Only a computer with your key can log in.
- **Send:** copies only the files that changed, then starts the game again.
- **Score feed:** posts each finished game's scores to an address you choose. It can post live scores during a game too.
- **No settings backup:** these games keep settings, audits and high scores in a chip on the board, not in files. A Send doesn't touch them.

### Options on the Extract and Replace tabs

- **Auto-transcribe samples to callouts.csv** names CGC's numbered sounds
  (`S0197_C6.wav`) by what they say, with `faster-whisper` on this PC. The
  CSV is searchable in Excel.
- **…and rename WAVs using transcripts** renames the files too
  (`S0197_C6 - Get the troops ready.wav`). Write still puts each one back
  at the path the game expects.
- **Audio > More > Rename from callouts.csv** renames the sounds to the
  text you corrected in the CSV, the same way Properties renames one. A
  blank row keeps its name, and it reports how many were renamed or
  unmatched.
- **Audio > More > Update callouts.csv from the names** goes the other
  way: it writes the names you gave in Audio into the CSV, adding rows for
  named sounds and keeping rows for sounds the project lacks. A rename in
  Properties also updates that sound's row.
- **Auto-name now** names the sounds in an existing project without
  extracting again. A clip that failed for lack of memory shows as `error`
  in the CSV, not `non-speech`.
- **Group duplicates** (Pulp Fiction, Replace Audio) gathers every slot
  with the same recording under one row. Right-click > **Apply to all
  copies** replaces them all.
- **Decode DMD scenes to PNG/MP4** (MM / AFM / MB, experimental) renders
  the WPC ROM's stills, animations and fonts as big pictures. They are for
  viewing only. To change a picture, use the ones in `dmd_pictures/`. Cactus Canyon's art animations render through a
  colour dot-matrix shader.

### Building and flashing a card

- **Write checks its own build:** it filesystem-checks the game partition
  and verifies the repacked payload byte for byte before handing you an
  image.
- **Build / flash SD card** reads back what it wrote and compares it with
  the image. **Skip verify** leaves that out for one flash.
- **Writing a card again** skips the parts it has checked before and that
  have not changed. Tick **Check the whole card** to read all of it.
- **Keep the SD card's settings, audits and high scores** (Spike 2) reads
  the card's data partition first and puts it back after the image. A
  card with none (a new one) is refused before anything is written.
- **Administrator:** a flash asks for it when it starts (UAC on Windows,
  your password on macOS). On macOS the first flash may also ask for
  **Full Disk Access**; the message gives the steps.
- **Card diagnostics…** (Write tab) reads a failed card's install log back
  off it and checks the payload, read-only. It shows how far the machine's
  install got, e.g. after a "SHELL ERROR".
- **Old modded cards:** a card built by app version 0.35 or older can
  carry the factory's unfinished ext4 journal, which undoes the mod on the
  machine. The diagnostics flag it; rebuild the card.

## Data East (classic DMD)

- **Games:** 16 (Lethal Weapon 3, Jurassic Park, Tales from the Crypt, Star Trek 25th Anniversary, Hook, Teenage Mutant Ninja Turtles, Batman, The Who's Tommy, Guns N' Roses, WWF Royal Rumble, etc.)
- **Reads:** `.zip` (MAME ROM dumps)
- **Tabs:** Extract, Replace Audio, Retheme Map, Write, Mod Pack, Compare
- **Inside the tabs:** PinMAME capture

Basic extract reads the sound chips (U7, U17, U21, U36, U37):

- `audio/songs/`: every song, as the game plays it once through.
- `audio/sounds/`: every callout and effect, each recording once.
- `audio/instruments/`: the recordings only songs use, such as drums.
- `audio/sounds.csv`: what each file is and which sound commands play it.

Replace them on the Audio tab, then Write makes a zip with the new sound
chips in it. The log names the chips that changed: burn those and put each
in the socket the old one came from.

- A new song can be any length that fits in the free room on the chips. The
  Audio tab shows how much is left. If the songs do not fit, Write stops
  and says so.
- Some games' chips are nearly full. Jurassic Park has no room for a new
  song and Monopoly has a few seconds. Callouts and effects always fit.
- More seconds of song means a lower sound quality, from 24 kHz down to
  6 kHz. All new songs on a game share it.
- Every other sound keeps its original length. A longer one is cut and a
  shorter one ends in silence.
- The new chips are tested in PinMAME, not yet on a real machine.
- Checkpoint, Teenage Mutant Ninja Turtles and The Simpsons have an older
  sound board that makes music on a synthesizer chip. Their sounds cannot
  be replaced.

The games keep their DMD animations compressed in the ROM, readable only
by the game's own code. So the PinMAME capture runs the game in attract mode
and records the 4-shade DMD animations with their sound as one MP4 per
scene.

- The capture needs libpinmame and ffmpeg. You supply the ROMs; none are
  bundled.
- Why there is no static decode: [docs/DE_DMD_RE.md](../../docs/DE_DMD_RE.md).

## Dutch Pinball

- **Games:** 2 (The Big Lebowski, Alice's Adventures in Wonderland)
- **Reads:** The Big Lebowski: `.zip` (full + delta updates); Alice: `.img` (Clonezilla auto-installer)
- **Tabs:** Extract, Replace Audio, Replace Video, Replace Images, Replace
  Text, Color Profile, Themes, Retheme Map, Write, Mod Pack, Partition
  Explorer, Default Settings, Compare, Emulate, Multi-boot, Modes, Attract,
  Video Modes, Network, Play Statistics, Service Menu, Play Options, Start
  Menu, Visual Pinball
- **Inside the tabs:** Apply Delta, Direct SSD, Save machine logs,
  Auto-transcribe, Music ID

- **Unencrypted.** Both games ship plain files.
- **The Big Lebowski:** give Extract a full image plus the deltas you need
  and it merges them in version order. Write builds an update one version
  newer, so the machine's USB update accepts it.
- **Its colour-DMD video** (`.cdmd`) decodes to MP4/PNG with its sound,
  with an optional dot-matrix look, and re-encodes back into `.cdmd`.
- **Alice:** the game's files are read straight from the Clonezilla image,
  with no WSL needed. An option converts its ProRes `.mov` videos to H.264 MP4.
- **Alice's updates:** Write builds a USB update with your changed files
  and custom modes. To replace a video, extract without the MP4 option.
- **Auto-name call-outs** writes what each callout says in its comment on
  Replace Audio. The file keeps its name, which the game needs.
- **Network (The Big Lebowski):** with Remote access on, the update you
  build lets this PC log in to the machine, Send it later updates and
  look after its settings and logs. Alice can't take it: PAD has no server
  made for its system.
- **Network (Alice):** the score feed, mode boards, the weekly challenge,
  room lights and trophies go on with the next update you write. The machine
  needs a network cable.
- **Practice and accessibility:** hold both flipper buttons in attract to play one
  mode as a practice game. Color-blind insert colors and spoken scores are set up
  on the Modes tab, with their rows on the game's settings page.
- **Emulate DP** plays either game from its disk image: see
  [Emulate](emulate.md#dutch-pinball).

## Jersey Jack Pinball

- **Games:** 12 (Wonka, GnR, Hobbit, Wizard of Oz, Avatar, Sonic the Hedgehog, etc.)
- **Reads:** `.iso` Clonezilla image, or **directly from the game SSD**
- **Tabs:** Extract, Replace Audio, Replace Video, Replace Images, Color
  Profile, Themes, Retheme Map, Write, Mod Pack, Partition Explorer, Default
  Settings, Compare, Emulate, Key Server, Multi-boot, Modes, Attract, Video
  Modes, Network, Play Statistics, Service Menu, Play Options, Start Menu,
  Hot rails, Visual Pinball
- **Inside the tabs:** Direct SSD, Flash, Save machine logs, Auto-transcribe

- **No dongle needed** to extract or write, on every title including the
  Sonic-era engine. The app recognises each title's scheme from the image.
- **Direct-SSD** reads and writes the game's own SSD with no ISO in
  between. Writes go to both A/B slots, so the change survives the next
  boot.
- **Extract filters:** Graphics, Sounds and File System (the slow full
  dump is opt-in). Extraction runs on every CPU core.
- **Shared engine assets** (sound-test music, menu sounds, the initials
  screen art) come out decrypted in their own `ecoredata/` folder, and
  replace like any other asset.
- **Emulate** runs the real game on this PC with the game's purple USB
  key: see [Emulate](emulate.md#jersey-jack-pinball).
- **Score feed** (Network tab) sends each game's final scores to a server
  of yours. It can ask "Send scores?" on the screen after each game, then
  each player's initials, and send them with the scores, while the name
  page's music and a light effect of your pick play. A service menu row
  turns the asking off.
- **Multi-boot:** two install ISOs of the same game code become one
  install stick with a boot menu. See [Multi-boot cards](multi-boot.md).

### Replacing assets

- **Older titles:** a replacement may be any length. Replace Audio's
  **Full length** keeps a longer clip whole; otherwise it is trimmed to
  its slot.
- **Sonic-era titles:** a replacement must keep its original byte size,
  and the app fits it for you. A PNG or WAV takes the slack in its own
  file; a video is padded with no re-encode, or encoded down to fit first.
- **Pictures** go on the **Replace Images** tab, scaled to the original's
  size. On Sonic-era titles one that comes out bigger than its slot is
  compressed to fit (fewer colors for a PNG, lower quality for a JPEG).
- **`.ogv` and `.avi`** clips can't be padded, so one that isn't the
  slot's exact size is refused, naming the size to hit.
- **Auto-name call-outs** writes what each callout says in its comment on
  Replace Audio. The file keeps its name, which the game needs.
- **Checksums** the game checks on load are re-made for you.

### Getting it onto the machine

- **Build / make USB install stick…** formats a stick FAT32 and copies the
  ISO's files on: the only stick a JJP machine reads. An Etcher or `dd`
  stick fails with *Failed to mount USB stick*.
- **Writing a stick again** copies only the files that changed when it can.
  Tick **Write the whole stick again** to format it and copy everything.
- **Leave the purple key in** while it installs, or the installer stops on
  *Security key not found*.
- **Onto the game's SSD:** the same dialog can write the install straight
  onto the SSD in a dock on this PC.
- **Key Server tab:** keeps the security keys in one PC, and a machine borrows its key over the network. One setup stick turns on remote access and key borrowing, and an undo stick hands the key back. A key can also stay in its machine and be lent to PAD on this PC.
- **ISOs built by app version 0.218.0 or older** carry short file names
  the installer can't find. Build the ISO again before making a stick.

### A brand-new title

The advanced **Decrypt using the game's HASP dongle** box runs the game's
own decryption with its dongle plugged in (Windows/WSL only). It also saves
a `crypto_capture` file a developer can use to add dongle-free support.

If the game hides its crypto entirely, the run saves a `jjp_diagnostics`
archive instead. Sending that file is how a new title gets added; it is how
Sonic's support was worked out.

## Pedretti Gaming

- **Games:** 2 (Funhouse 2.0, "Rudy's Nightmare", the FAST and PinSound kit for a Williams Funhouse; Tales of the Arabian Nights Remake)
- **Reads:** `.code` (the Funhouse 2.0 kit's USB update, e.g. `pinball-fh2-10.code`), `.zip` (a Tales of the Arabian Nights Remake update from Pedretti's support site)
- **Tabs:** Extract, Replace Audio, Replace Video, Replace Images, Replace
  Text, Color Profile, Retheme Map, Write, Mod Pack, Default Settings,
  Compare, Emulate, Modes, Video Modes, Network, Service Menu, Play Options
- **Inside the tabs:** Save machine logs, Auto-transcribe

- **Auto-name call-outs** writes what each callout says in its comment on
  Replace Audio. The file keeps its name.

### Funhouse 2.0

Extract decodes the kit's two sound packs into the `sound packs` folder:
`Funhouse_20` holds the 2.0 game's voices, sounds and music, and
`Funhouse_Original` holds the original 1990 game's sounds, Ed Boon's callouts
included. Swap any 2.0 sound on the Audio tab, with your own file or one of
the original ones.

Write makes a small update holding only what you changed. Copy it to
the root of the kit's USB stick and turn the machine on, as with the kit's
own updates. It goes on top of the installed game, so extract the full 1.0
update (`pinball-fh2-10.code`) rather than the 1.1 patch, which has no
sounds in it.

Its clips and pictures can be swapped too, on the Video and Images tabs. A
new clip is made the same size and frame rate as the old one. The game
checks these files each time it starts, so Write also puts the game program
in the update, with the new files' checks written in. The font pictures
can't be changed.

Keep the update file of the newest version the kit runs (such as 1.1) next
to the one you extracted: Write then builds on that version's program.

### Tales of the Arabian Nights Remake

Extract its update zip. Its 350 sounds come out as WAV files in the
`sounds` folder, and its 1,287 display pictures as PNG files in the
`pictures` folder. Swap any of them on the Audio and Images tabs.

A new sound plays to its end, even when it is longer than the old one. A
new picture is scaled to the old one's size, and its see-through parts stay
see-through.

Write makes a full update zip with your changes in it. Unzip it, copy its
`update` folder to an empty USB drive and plug the drive into the USB cable
inside the coin door. Then pick 2026 REMAKE MENU, NETWORK, UPDATE FROM USB
DRIVE in the machine's menu.

On the Modes tab you can make your own modes for version 0.992. Write puts
them inside the game program in the update. To take them out, delete them and
write the update again, or install the official update.

## Pinball Brothers

- **Games:** 4 (ABBA, Alien, Queen, Predator)
- **Reads:** `.upd`, `.iso` (Clonezilla)
- **Tabs:** Extract, Replace Audio, Replace Video, Replace Images, Replace
  Text, Color Profile, Themes, Retheme Map, Write, Mod Pack, Partition
  Explorer, Default Settings, Compare, Emulate, Multi-boot, Modes, Attract,
  Video Modes, Network, Play Statistics, Service Menu, Play Options, Start
  Menu, Backbox lights, Visual Pinball
- **Inside the tabs:** Apply Delta, Save machine logs, Auto-transcribe

- **Auto-name call-outs** writes what each callout says in its comment on
  Replace Audio. The file keeps its name, which the game needs.

**Emulate PB** plays Predator, Alien, ABBA and Queen from their update
files on this PC, with a virtual playfield. Alien and Queen can also start
from their restore `.iso`. On a Mac it runs in a container: see
[On a Mac](emulate.md#on-a-mac).

## Sega (Whitestar DMD)

- **Games:** 19 (Apollo 13, GoldenEye, Twister, Independence Day, Space Jam, The Lost World, The X-Files, Starship Troopers, Godzilla, South Park, Star Wars Trilogy, plus the Sega-on-Data-East-hardware titles Maverick, Frankenstein, Baywatch, Batman Forever)
- **Reads:** `.zip` (MAME ROM dumps)
- **Tabs:** Extract, Replace Audio, Retheme Map, Write, Mod Pack, Compare
- **Inside the tabs:** PinMAME capture

Songs, callouts and effects are read from the sound chips and written back
to new ones, just as on Data East (see above). The PinMAME capture records the
DMD animations as per-scene MP4s with sound, which needs libpinmame and
ffmpeg. You supply the ROMs.

## Spooky Pinball

- **Games:** 14 (Beetlejuice, Evil Dead, R&M, Halloween, Looney Tunes, etc.)
- **Reads:** `.pkg`, `.ed`, `.scooby`, `.beetlejuice`, `.looney`, `.iso`, `.zip`
- **Tabs:** Extract, Replace Audio, Replace Video, Replace Images, Replace
  Text, Scenes, Color Profile, Themes, Retheme Map, Write, Mod Pack,
  Partition Explorer, Default Settings, Compare, Emulate, Multi-boot, Modes,
  Attract, Video Modes, Network, Play Statistics, Service Menu, Play
  Options, Start Menu, Backboard lights, Visual Pinball
- **Inside the tabs:** Flash, Save card as image, Save machine logs,
  Auto-transcribe, Music ID

- **Replace Video** lists every video the game ships in its own tree, in
  any container (Halloween alone has 242 `.webm`).
- **Auto-name call-outs** writes what each callout says in its comment on
  Replace Audio. The file keeps its name, which the game needs.
- **Emulate Spooky** boots a title from its package to attract, with a
  virtual playfield, Volume and Mute: Beetlejuice, Scooby-Doo, Texas
  Chainsaw Massacre, Evil Dead, Looney Tunes, Halloween, Ultraman, Rick and
  Morty and Alice Cooper's Nightmare Castle.
- **The DMD titles** (Jetsons, Domino's Spectacular Pinball Adventure, Rob
  Zombie's Spookshow International) run from their update zip in a window
  of their own, without WSL.
- **On a Mac** the Spooky emulator runs in a Linux container (Docker or
  Colima) and opens in Screen Sharing; the DMD titles run on Windows and
  Linux only.
- **pinHeck-built games** (Rob Zombie, America's Most Haunted, Domino's,
  Jetsons) install from a freshly formatted SD card, not a USB drive: copy
  every file onto the empty card, never replace single files.
- **America's Most Haunted** can't be emulated or take custom modes: its game
  program is inside the machine's board, and the SD card holds only pictures
  and sounds.
- **Total Nuclear Annihilation** can't be extracted, emulated or take custom
  modes: its updates are locked with a key PAD doesn't have.

## Stern Pinball (Spike 2)

- **Games:** 28 (Godzilla, Jurassic Park, Deadpool, Star Wars, Iron Maiden, Led Zeppelin, James Bond, The Beatles, etc.)
- **Reads:** raw SD-card `.img` / `.bin` / `.raw`, **directly from the SD card**,
  or (Extract only) **Stern's own update download**, the `<title>-<version>.spk.zip`
  from Stern's game-code page: no card or machine needed
- **Tabs:** Extract, Replace Audio, Replace Video, Replace Images, Replace
  Text, Scenes, Color Profile, Themes, Retheme Map, Write, Mod Pack,
  Partition Explorer, Default Settings, Compare, Emulate, Multi-boot, Test
  Card, Modes, Attract, Video Modes, Play Options, Network, Play Statistics,
  Plugins, Service Menu, Start Menu, Expression Lights, Visual Pinball
- **Inside the tabs:** Direct SD, Flash, Save card as image, Save machine
  logs, Auto-transcribe, Music ID

Stern publishes Spike 2 and Spike 3 updates under the same `.spk.zip` name;
the app tells them apart by what is inside. A Spike 2 package is not
encrypted, so it needs no key: Extract takes the same videos, pictures, text
and sounds out of it that it takes from the card. Write, Emulate and the other
build tabs still need a card image to work on.

Spike 2 cards are unencrypted ext4: videos and pictures are loose files.
The sounds are the hard part: each is scrambled with a keystream only the
game's own code makes, so the app runs that code in an ARM emulator to
decode and re-encode them bit-exact.

### What you can change

| Tab | What it does on Spike 2 |
|---|---|
| Replace Audio | Every sound, named by the game's own Sound Test menu where it has one. Longer sounds, music modes, play in turn, attract flipper sounds. |
| Replace Video | Every clip, at full size on the card. Random clips, the modes that play each clip, its sounds. |
| Replace Images | Loose pictures, scene textures, font glyphs (one PNG per letter) and the boot screen. A **Fonts** window imports a desktop font into a game font. |
| Modes | **Let a bot play it** plays a mode made of blocks many times in the emulator, several games at once on a fast Windows PC. It says how often the mode was finished, the scores it gave and any shot that never counted. It draws each game on the playfield: on Spike 2 the way the ball rolled, on Spike 3 a line from the flipper to each shot. |
| Modes | **Balance**, in the same window, makes the mode as hard as you want it: Hard, Medium or Easy. The bot tries other values for the mode's own numbers, such as its seconds and the hits it needs, shows each try on a dial and sliders, and lists what it would change. Nothing changes until you accept it. |
| Scenes | Draws each scene as the machine does; move, resize, tint, hide or add a picture or a line of text. |
| Replace Text | The scenes' text and the game program's own text (mode names, award lines), which may grow longer than the original. |
| Color profile | One colour correction for the whole screen, or a profile baked into chosen files only. |
| Default Settings | The settings and factory high scores a fresh card boots with, including names, and settings the machine's menu hides. |
| Play Options | **Captions** shows each callout's words on the screen as they are said, using your transcripts, and **Check the words** plays a callout with its caption, so you can see it first. The operator menu gets a CAPTIONS row, Off by default, and rows for the size, place, color and background you pick. A sound you replaced needs its new words saved first. |

### Building the card

- **The card passes the machine's checks.** Write refreshes the card's
  `.sidx` validation record for every changed file and switches off the
  game's own self-check, so the machine shows no GAME VALIDATION ERROR.
- **Blip-free callouts:** every replaced sound plays your audio all the
  way through. On a direct SD write about 6 ms of the original plays
  twice inside each replacement.
- **Full-size files** (videos, longer sounds, longer text) need an image
  build through the Linux filesystem driver: WSL2 on Windows, `debugfs` on
  macOS (`brew install e2fsprogs`).
- **A full operator menu** (Spike 2): when it has no room for the practice mode row, practice mode still goes on the card and is always on. The Service menu tab says so.
- **Standard games report to Insider Connected** (Spike 2 and Spike 3). Co-op, team, split flipper, practice and ENHANCED games stay on the machine, as does any game where a custom mode starts or a changed shot rule acts. Added Pokemon keep every game there.
- **The machine says what stays off** in a panel at power-up. Write a card built earlier again to get both.
- **SD card size** builds for a bigger card when the stock card's free
  room runs out: see [SD card size](using-the-app.md#sd-card-size-stern-spike-2-and-spike-3).
- **Rebuilds are quick:** a second build onto the same image updates it in
  place, and unchanged sounds come from a cache.
- **Port + build** puts your mods onto other stock cards (a new version,
  the other model) and builds each, in one click. **What's new in this
  version?** lists what a new card adds before you build.

### Reading cards

- **Image Info** (ⓘ beside the pickers) reads a card without extracting
  it: game, version, edition, partitions, asset counts, settings. **Copy
  Report** is for bug reports.
- **Compare** shows what changed between two cards in seconds, from their
  own validation records. Once both are extracted it compares the sounds
  one by one, by how they sound.
- **Partition Explorer** browses any file on the card, and **Replace
  with…** swaps one at any size.
- **Direct-SD** and **Save card as image…** read and write the physical
  card.
- **Emulate** runs any Spike 2 card on this PC: see [Emulate](emulate.md#stern-spike-2).
- **Multi-boot** puts up to 16 games on one card: see [Multi-boot cards](multi-boot.md).

**Older Stern generations:** the era switcher in the Stern card's header
picks Spike 2, Spike 3, Spike 1, SAM or Whitestar. Architecture notes:
[docs/architecture/stern.md](../../docs/architecture/stern.md).

## Stern Pinball (Spike 3)

- **Games:** 9 (Star Wars 2025 Pro and LE, Star Wars (Elwin), Fallout LE, Pokémon LE and Pro, The Walking Dead Remastered LE, Transformers LE, AC/DC Remastered)
- **Reads:** raw SD-card `.img` / `.bin` / `.raw`, **the SD card in a reader**,
  or (Extract only) Stern's own `.spk.zip` update download
- **Tabs:** Extract, Replace Audio, Replace Video, Replace Images, Replace
  Text, Scenes, Color Profile, Themes, Retheme Map, Write, Mod Pack,
  Partition Explorer, Default Settings, Compare, Emulate, Multi-boot, Test
  Card, Modes, Attract, Video Modes, Play Options, Network, Play Statistics,
  Plugins, Service Menu, Start Menu, Expression Lights, Visual Pinball
- **Inside the tabs:** Direct SD (read only), Flash, Save card as image,
  Save machine logs, Auto-transcribe, Music ID

A Spike 3 card is a Spike 2 card's game files inside an encrypted
partition. The app unlocks it on this PC with keys you supply, so the tabs
then work much as they do on Spike 2.

- **Your own key opens the card.** Paste your board's OTP key or point at a
  keyfile. It is checked once and kept for your user. A `.spk.zip` package
  needs Stern's update keyfile instead.
- **Write puts your edits back through the card's own encryption** onto a
  copy of the card. The boot partition is never touched, so nothing needs
  signing.
- **Extract names the sounds** the game's Sound Test menu names, and
  Auto-transcribe names the rest.
- **Replace Text** lists the lines the game program draws itself, such as
  award and mode lines, and they can grow longer. An older project gains them
  when you open it.
- **The card in a reader** can be extracted in place or saved as an image.
  Writing straight onto it is not offered: Write builds an image, and
  Build / flash puts it on the card.
- **Flashing** can keep the project's network settings on the card.
- **Send to machine** puts a test card or a multi-boot card on a machine over
  remote access.
- **Default Settings** sets the settings and high scores a fresh card boots
  with. The menu-widening, coin-door and topper patches are Spike 2 only.
- **Captions** (Play Options) shows each callout's words on the screen as
  they are said, using your transcripts. The operator menu gets a CAPTIONS row,
  Off by default, and rows for the size, place, color and background you pick.
  Star Wars 2025 (LE 0.96, Pro 0.84) and Walking Dead LE 0.92
  have no room for the row, so captions need a newer build of those games.
- **Emulate** runs the card on this PC: see
  [Emulate](emulate.md#stern-spike-3). **Multi-boot** puts several games on
  one card: see [Multi-boot cards](multi-boot.md#stern-spike-3).

## Stern Pinball (Spike 1)

- **Games:** 7 (WWE WrestleMania, KISS, Whoa Nellie!, Game of Thrones, Spider-Man VE, Ghostbusters)
- **Reads:** Stern's update `.iso` (a raw MBR SD-card image), or a card dump (`.img`/`.bin`/`.raw`)
- **Tabs:** Extract, Replace Audio, Replace Images, Replace Text, Retheme
  Map, Write, Mod Pack, Partition Explorer, Default Settings, Compare,
  Emulate, Multi-boot, Modes, Video Modes, Network, Service Menu, Play
  Options, Visual Pinball
- **Inside the tabs:** Direct SD (read only), Flash, Save card as image,
  Save machine logs, Auto-transcribe, Music ID

- **Fast extract.** Every sound is plain 16-bit PCM, so a whole card
  decodes in seconds, one WAV per sound. An unlisted title still extracts.
- **Write** fits each replacement to its slot, matches its loudness and
  refreshes the card's validation record.
- **The DMD's pictures:** Extract writes every one as a PNG in the DMD's
  16 shades: still pictures (`images/pictures/`), the letters of every
  font (`images/fonts/fontNN (H px)/`, each named by its character) and
  animation frames (`animations/`), numbered in the game's order so an
  animation's frames sort together (KISS LE: 24,195 in all).
- **Replace Images** puts edits back in the game's own formats. A picture
  of another size is scaled to fit. A frame busier than the bytes it had
  goes to free space in `image.bin` on every title but Ghostbusters, which
  has none (there it may lose shades, and the log says so).
- **Use a clip** (Replace Images) turns a video or GIF into one of the game's
  animations: select any of its pictures and press **Use a clip…**. Pick the
  file, drag the ends and the box, and check the dots; a longer clip is cut off
  or sped up, as you pick. One Undo takes the whole animation back.
- **Not in `image.bin`:** the power-up screen (title, version, language)
  draws with fonts built into the game program, so it doesn't change.
- **The words on the DMD** (song names, prompts) are text: edit them on
  Replace Text.
- **Default Settings** edits every operator adjustment (up to 175 on
  Ghostbusters LE).
- **Practice mode** (Play Options) lets a player play one ball of one mode.
  With no game on, hold both flippers for 5 seconds, pick with the right
  flipper and press Start, which needs a credit.
- **Auto-transcribe, Music ID, per-clip loudness, Flash and Save card as
  image** work as on Spike 2.
- **A card in a reader** is named, extracted and saved as an image without
  copying it first. Write never changes that card: it builds an image, and
  Flash puts the image on a card.
- **Partition Explorer** opens a card image and swaps any file on it, of
  any size that fits the card, and updates the card's validation record.
- **Score feed** (Network tab) sends each game's final scores to a server
  of yours. The machine has no networking, so the scores leave by a USB
  serial adapter with an FT232R chip, and an ESP32, an ESP8266, a
  Raspberry Pi or a PC beside it posts them.
- **Initials.** The score feed can ask "Send scores?" on the display after
  each game, then each player's initials, and send them with the scores. An
  operator menu row turns the asking off.
- **Initials sounds.** The page plays the game's high score music, clicks and a
  spoken "Enter your initials". Each can be your own file or no sound.
- **Initials lights.** The playfield lights play a fire while the page is up.
  Sparkle, pulse, chase, rainbow or no lights can be picked instead, with a
  color and a speed from slowest to fast. Flashers stay off.
- **Score feed limits.** PAD saves the program for that board, with the
  wiring. Not on KISS, whose topper uses the port, or Transformers The Pin.

### Emulate (Windows via WSL2)

The game boots to its real attract in its own window, beside a switch and
LED window.

- **Play:** every switch is named; arrows are the flippers, `1` starts
  and `5` adds a coin. The trough answers the game, so Start plays a
  full game with sound.
- **Titles tried:** Game of Thrones, Ghostbusters LE, KISS, WWE, Whoa
  Nellie!, Primus, Can Crusher, and Transformers The Pin.
- **Transformers The Pin** (2012 home model) gets its two 16-segment
  displays drawn in red. Hold both flippers three seconds for test mode.
- **Save states:** save a game mid-ball and load it later. Slots are per
  title.
- **Runs beside a Spike 2 game:** each tab manages only its own emulator.

### The app's own Linux (PAD-Runtime)

**Fix setup** can install a small Linux of the app's own as a private WSL
distro (a one-time ~370 MB download). Your own distro isn't touched or
needed, so a PC with WSL but no distro can emulate.

- **Once it's there, everything** the app does in Linux runs inside it:
  both emulators, extract and write, the multi-boot builder, the
  prerequisite check.
- **Your work is kept apart:** extractions, card caches and save states
  live on their own disk under `LOCALAPPDATA`, so replacing the runtime
  keeps them.
- **Spike 2's Update emulator Linux…** appears when the installed one is
  older than the app.
- **Right-click Fix setup** to delete the emulator's data, the downloads
  or the runtime itself. `PAD_RUNTIME=0` goes back to your own distro.

## Stern Pinball (SAM)

- **Games:** 26 (Mustang, Metallica, AC/DC, TRON: Legacy, The Walking Dead, Star Trek, X-Men, The Avengers, Avatar, Iron Man, Spider-Man, Batman: The Dark Knight, Indiana Jones, CSI, Family Guy, Shrek, Pirates of the Caribbean, World Poker Tour, etc.), every version PinMAME has (375)
- **Reads:** the code update as Stern ships it for the USB stick: the `.bin` (The Walking Dead 1.05: `.ebi`), the `.zip` it comes in, or a MAME romset zip
- **Writes:** a copy of that `.bin` with your sounds, pictures and animation frames in, for the game's USB update
- **Tabs:** Extract, Replace Audio, Replace Images, Replace Text, Retheme
  Map, Write, Mod Pack, Default Settings, Compare, Emulate, Network
- **Inside the tabs:** PinMAME capture, Auto-transcribe, Music ID

| Extracted | Count on TRON | Replace notes |
|---|---|---|
| Sounds (`audio/idxNNNN.wav`) | 1,103, in 8 seconds | Fitted to the slot's rate and length, loudness-matched. Can't be longer than the original. |
| Still pictures and font glyphs (`images/`) | 2,392 pictures, 1,639 glyphs in 44 fonts | Scaled to the picture's size and the DMD's 16 shades. Glyphs are named by number. |
| Animation frames (`animations/imgNNNN.png`) | 4,150 frames | Repacked in the game's own formats. A frame must fit the bytes its animation has; busier art may lose shades, and the log names it. |

- **Write** keeps the `.bin` the same size and fixes its checksums, so it
  installs from the game's update screen like Stern's own.
- **Copy to USB stick…** on the Write tab puts the built `.bin` on a stick
  under Stern's own file name, and lists the DIP switch 8 steps to install it.
- **Score feed** (Network tab) sends each game's final scores to a server
  of yours. The machine has no networking, so the scores leave by the serial
  plug on its CPU board (J4), and an ESP32, an ESP8266, a Raspberry Pi or a
  PC beside it posts them.
- **Score feed relay.** PAD saves the program for that board, with the
  wiring. The feed can also send the scores during a game. With initials ticked
  the display asks "Send scores?" after each game, then every player types
  initials on the game's own high score page.
- **Use a clip** (Replace Images) turns a video or GIF into one of the game's
  animations: select any picture of the animation, press **Use a clip…** and
  pick the file. An animation can't grow on these games, so a film clip is
  often drawn in 2 to 4 shades. A plain or still clip keeps more of them.
- **All four sound-engine generations** work (24 titles, World Poker Tour
  to The Walking Dead); each was proven playing in PinMAME.
- **No animation frames** on the 2006-2008 titles (World Poker Tour,
  Pirates, Family Guy, Wheel of Fortune) or Batman: The Dark Knight.
- **Capture:** tick *Use PinMAME runtime capture* to record the DMD
  animations and sound as MP4s. Needs libpinmame and ffmpeg; pick the
  **SAM** era on the Stern card.
- Details: [docs/plans/sam_compatibility.md](../plans/sam_compatibility.md).

## Stern Pinball (Whitestar)

- **Games:** 17 (Monopoly, Elvis, The Lord of the Rings, The Sopranos, The Simpsons Pinball Party, Terminator 3, Ripley's Believe It or Not!, NASCAR, Austin Powers, Playboy, etc.)
- **Reads:** `.zip` (MAME ROM dumps)
- **Tabs:** Extract, Replace Audio, Retheme Map, Write, Mod Pack, Compare,
  Emulate, Network
- **Inside the tabs:** PinMAME capture

Pick the **WHITESTAR** era on the Stern card. Songs, callouts and effects are
read from the sound chips and written back to new ones, just as on Data East
(see above). The later games (The Lord of the Rings, Ripley's, Elvis, The
Sopranos, NASCAR) have a newer sound board that stores a song in half the
space, so far longer songs fit.

The PinMAME capture records the DMD
animations with their sound as MP4s, which needs libpinmame and ffmpeg. You
supply the ROMs.

The Emulate tab plays the game from its ROM zip, the original or the one Write
made, so you can hear new sounds before you burn the chips.

## Williams (WPC-era)

- **Games:** 45 WPC titles (Attack From Mars, Medieval Madness, Twilight Zone, Theatre of Magic, Fish Tales, etc.)
- **Reads:** `.zip` (MAME ROM dumps)
- **Tabs:** Extract, Replace Audio, Replace Images, Replace Text, Color
  Profile, Retheme Map, Write, Mod Pack, Compare
- **Inside the tabs:** PinMAME capture, Auto-transcribe

Two extract paths, each with its own checkbox on the Extract tab.

### Changing pictures and words

- **Pictures:** Extract puts every picture of the display in `pictures/`, one pixel a dot. Change one on the Images tab with your own file or dot by dot, or turn a video clip into one of the game's animations.
- **Shades:** the display has 4 shades of one color, and some pictures only 2. A few pictures may show their two middle shades the other way round on the machine.
- **Words:** the Text tab lists the lines the game shows. A new line can't be longer than the old one, and the font has capitals only.
- **Write:** saves a zip of the game's ROMs with a new game ROM in it, to burn for the CPU board. A picture the ROM has no room for is named in the log and stays as it was.
- **Not all of it:** Tales of the Arabian Nights stores its full-screen pictures its own way, so only its 13 animation frames and its words can be changed. A few pictures of Black Rose can't be read either.

### Changing sounds (DCS games)

- **Which games:** those with the DCS sound board (1993 to 1998), except Indiana Jones, Judge Dredd and Star Trek: The Next Generation.
- **Replace:** Extract writes every sound as its own WAV. Each replacement keeps the original length.
- **Write:** saves a zip of the game's ROMs with your sounds in it. The log names the sound chips to burn.
- **Room on the chips:** the Audio tab shows what is left. When the chips are full, sounds are stored at a lower quality.

### Static extract (decoded from the ROM)

A Python port of [permartinson/wpcedit.js](https://github.com/permartinson/wpcedit.js)
(after Garrett Lee's WPC Edit) reads the ROM's picture, animation and font
tables.

| Output | What it is |
|---|---|
| `dmd_scenes/scene_*.png` | Every full-frame DMD picture (~800–1,400 a game) |
| `dmd_scenes/pairs/pair_*.png` | 4-shade composites of paired planes |
| `dmd_scenes/browse.mp4` | Every scene at 2 fps, to skim |
| `animations/anim_*.mp4` | The game's animations, one MP4 each |
| `fonts/font_*.png` | Every DMD font as a sprite sheet |
| `sounds/track_*.wav` | Every DCS music cue, voice line and effect (1993+ games only), via [DCSExplorer](https://github.com/mjrgh/DCSExplorer). The Mac app includes it. On Windows PAD downloads it the first time it is needed, because antivirus programs flag it by mistake |

**Auto-transcribe samples to callouts.csv** (DCS games) names the sounds
by their spoken callouts, as on CGC.

### PinMAME runtime capture

[libpinmame](https://github.com/vpinball/pinmame) plays the game: it adds
credits, presses Start and plays scripted shots. Each moment is saved as
an MP4 with its sound (`skill_shot.mp4`, `multiball_start.mp4`…).

- **16 titles** have hand-tuned scripts of 10–21 moments: AFM, MM, ToM,
  FT, WW, TZ, AF, STTNG, IJ, JD, NGG, T2, DM, RS, SS, Dracula.
- **The other 25** use a generic playthrough built from each game's switch
  layout.
- **While it runs,** a live DMD preview and a switch grid show; click a
  switch to press it.

## Williams Pinball 2000

- **Games:** 2 titles (Revenge From Mars, Star Wars Episode I)
- **Reads:** `.zip`, `.rom` or `.bin` dumps of the sound board's chips
- **Tabs:** Extract, Replace Audio, Retheme Map, Write, Mod Pack, Compare,
  Emulate
- **Inside the tabs:** Auto-transcribe

Dump the sound board's three chips (the 28F800 flash, U109 and U110) and
extract them, zipped or as loose files next to each other. Either byte order
works. The U109 and U110 dumps are enough on their own: the flash holds about
175 more of Revenge From Mars's sounds.

Every sound comes out as a WAV. Replace the ones you want on the Replace Audio
tab. Write makes a zip of the chip files, the same size and byte order as your
dumps, ready to burn.

- **Length:** a new sound keeps the length of the one it replaces. Longer audio
  is cut, shorter audio ends in silence.
- **Sounds that end early:** a few sounds in a game update say they are longer
  than they are. Extract keeps them and fills the missing moment with silence.
- **Checksums:** the two sums the game checks on each chip stay right.
- **The flash:** a game update rewrites it, so sounds changed there are lost
  when you update the game. U109 and U110 are not touched by updates.

On Windows the Emulate tab plays the game from its chips, so you can hear your
sounds before you burn them. It needs all of the machine's chips in one zip:
U100 to U107, U109, U110 and the 28F800. The zip Write made works too.

- **The emulator:** the first Start downloads
  [Encore](https://github.com/ThomazPom/Encore-Pinball2000) (about 3 MB) from
  its own page. PAD does not include it.
- **Playing:** the keys are listed on the tab. A game controller works too.
- **No sound:** the game plays in silence when the zip has no 28F800. Some
  shared chip sets leave it out. Add the chip's 1 MB file, or the file ending
  in `_sf.rom` from a game update.
- **Dump size:** U100 to U107 hold 8 MB each. A 4 MB dump is only the first
  half: read the chip again as a 64 Mbit chip.
- **Game version:** the emulator plays the game that is in the chips. To play a
  game update, put its files (`pin2000_50069_0210_game.rom` and the others with
  the same number) in the zip too. Each version keeps its own settings and
  scores.
- **Star Wars Episode I** ignores Start for a few seconds after a coin.

## Per-game lists

The full game lists live in the plugin sources:

- [ap/games.py](../../pinball_decryptor/plugins/ap/games.py)
- [bof/games.py](../../pinball_decryptor/plugins/bof/games.py)
- [cgc/games.py](../../pinball_decryptor/plugins/cgc/games.py)
- [pinmame_classic/capcom.py](../../pinball_decryptor/plugins/pinmame_classic/capcom.py) (Capcom)
- [jjp/games.py](../../pinball_decryptor/plugins/jjp/games.py)
- [pb/games.py](../../pinball_decryptor/plugins/pb/games.py)
- [spooky/games.py](../../pinball_decryptor/plugins/spooky/games.py)
- [stern/games.py](../../pinball_decryptor/plugins/stern/games.py)
- [williams/games.py](../../pinball_decryptor/plugins/williams/games.py)
