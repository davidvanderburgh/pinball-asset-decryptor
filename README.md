# Pinball Asset Decryptor

Extract, view and change the sounds, videos, pictures and text inside a
pinball machine's software, then build a card or update the machine will
take back. One app for 130+ games across eleven manufacturers, on Windows,
macOS and Linux.

## Download

<!-- download-links: fixed names in the `installers` prerelease, which every
     release build keeps on its newest file (.github/scripts/mirror_latest_installers.py) -->
### [Download for Windows](https://github.com/davidvanderburgh/pinball-asset-decryptor/releases/download/installers/Pinball_Asset_Decryptor_Windows.exe)

### [Download for macOS (Apple Silicon, M1 or newer)](https://github.com/davidvanderburgh/pinball-asset-decryptor/releases/download/installers/Pinball_Asset_Decryptor_macOS_AppleSilicon.dmg)

### [Download for macOS (Intel)](https://github.com/davidvanderburgh/pinball-asset-decryptor/releases/download/installers/Pinball_Asset_Decryptor_macOS_Intel.dmg)

### [Download for Linux (x86_64 AppImage)](https://github.com/davidvanderburgh/pinball-asset-decryptor/releases/download/installers/Pinball_Asset_Decryptor_Linux_x86_64.AppImage)

[Release notes](https://github.com/davidvanderburgh/pinball-asset-decryptor/releases/latest) · [All releases](https://github.com/davidvanderburgh/pinball-asset-decryptor/releases) · [How to install](#install) · [Guides website](https://davidvanderburgh.github.io/pinball-asset-decryptor/)

Like PAD? A ⭐ star [on GitHub](https://github.com/davidvanderburgh/pinball-asset-decryptor) helps other machine owners find it.

![The manufacturer picker: one card per manufacturer with its supported games and input formats](docs/screenshots/picker.png)

## What you can do with it

- **Extract** a game's assets from its SD card, disk image or update file
  into ordinary files you can open and edit.
- **Replace** sounds, videos, pictures and text, with side-by-side previews
  of the original and yours. Replacements are converted to whatever the
  game needs.
- **Translate** a game's text and callouts into German, French, Spanish or
  Italian.
- **Build** a new card image or update with your changes, or write them
  straight onto the SD card or SSD.
- **Share** your changes as a small mod pack, apply someone else's,
  or compare two projects and merge changes from one into the other.
- **Emulate** the game on your PC to see and hear your changes before they
  go near the machine.
- **Play in Visual Pinball** (Windows, **no longer developed**): the Stern
  Spike 1 and Spike 2 and Spooky emulators can drive a Visual Pinball X
  table, and the **Visual Pinball** tab lists, patches and opens the tables
  and gives table authors a checklist of a game's switches, coils and inserts.
  It keeps working, but gets no new tables, maps, platforms or fixes, and PAD
  does not answer VPX questions or requests. For help, tables and maps, go to
  the spike2-vpx and Unspike communities, which are not part of PAD.
- **Multi-boot**: put several complete games on one Stern Spike 1 or 2 SD card
  (or a Chicago Gaming installer card, a Jersey Jack install stick, or a
  Barrels of Fun or Spooky update) and pick one from a menu at power-up.

<p>
  <a href="docs/screenshots/stern-extract.png"><img src="docs/screenshots/stern-extract.png" width="49%" alt="The Extract tab with a Stern Godzilla LE SD-card image detected and per-type extract checkboxes"></a>
  <a href="docs/screenshots/replace-audio.png"><img src="docs/screenshots/replace-audio.png" width="49%" alt="The Replace Audio tab: 2,540 sound slots from a Godzilla LE card with a spectrogram preview of the selected sound"></a>
  <a href="docs/screenshots/replace-images.png"><img src="docs/screenshots/replace-images.png" width="49%" alt="The Replace Images tab: searching 5,809 on-card images for 'logo' with a preview of the game-logo art"></a>
  <a href="docs/screenshots/multi-boot.png"><img src="docs/screenshots/multi-boot.png" width="49%" alt="The Multi-boot tab: three games and a random pick on one card, the boot menu drawn as the machine will show it"></a>
</p>

## Supported machines

| Manufacturer | Games | What you can do |
|---|---|---|
| American Pinball | 6 | Extract, Write, Mod Pack, Replace Audio/Video/Images/Text, Scenes, Default Settings, Auto-transcribe, Emulate, Multi-boot, Modes, Network, Visual Pinball |
| Barrels of Fun | 4 | Extract, Write, Mod Pack, Replace Audio/Video/Images/Text, Scenes, Default Settings, Partition Explorer, Auto-transcribe, Emulate, Multi-boot, Modes, Network, Visual Pinball. Multi-boot is for Labyrinth. Bon Jovi can be extracted and emulated, but not written. |
| Capcom | 6 | Extract, PinMAME capture, Write, Mod Pack, Replace Audio. Extract saves every sound as a WAV, and Write puts new ones on the sound chips to burn. PinMAME capture records the DMD animations with sound. |
| Chicago Gaming Company | 5 | Extract, Write, Mod Pack, Replace Audio/Images/Text, Default Settings, Partition Explorer, Direct SD, Flash, Auto-transcribe, Emulate, Multi-boot, Modes, Network, Visual Pinball. Multi-boot is for all the remakes except Pulp Fiction. |
| Data East (classic DMD) | 16 | Extract, PinMAME capture, Write, Mod Pack, Replace Audio, Emulate. Sounds and songs can be replaced: Write makes new sound chips to burn. Checkpoint, Teenage Mutant Ninja Turtles and The Simpsons have an older sound board, so those are capture only. |
| Dutch Pinball | 2 | Extract, Write, Apply Delta, Mod Pack, Replace Audio/Video/Images/Text, Default Settings, Partition Explorer, Direct SSD, Auto-transcribe, Emulate, Multi-boot, Modes, Network, Visual Pinball. Multi-boot is for The Big Lebowski. |
| Jersey Jack Pinball | 12 | Extract, Write, Mod Pack, Replace Audio/Video/Images, Default Settings, Partition Explorer, Direct SSD, Flash, Auto-transcribe, Emulate, Multi-boot, Modes, Network, Visual Pinball. Emulate needs the game's own purple USB key. |
| Pedretti Gaming | 2 | Extract, Write, Mod Pack, Replace Audio/Video/Images/Text, Default Settings, Auto-transcribe, Emulate, Modes, Network. Funhouse 2.0 kit: swap its voices, sounds, music, clips and pictures. Tales of the Arabian Nights Remake: swap its sounds and display pictures, and edit its text. |
| Pinball Brothers | 4 | Extract, Write, Apply Delta, Mod Pack, Replace Audio/Video/Images/Text, Default Settings, Partition Explorer, Auto-transcribe, Emulate, Multi-boot, Modes, Network, Visual Pinball. Multi-boot is for Alien, ABBA and Queen. |
| Sega (Whitestar DMD) | 19 | Extract, PinMAME capture, Write, Mod Pack, Replace Audio, Emulate. Sounds and songs can be replaced: Write makes new sound chips to burn. |
| Spooky Pinball | 14 | Extract, Write, Mod Pack, Replace Audio/Video/Images/Text, Scenes, Default Settings, Partition Explorer, Flash, Auto-transcribe, Emulate, Multi-boot, Modes, Network, Visual Pinball |
| Stern Spike 3 | 9 | Extract, Write, Mod Pack, Replace Audio/Video/Images/Text, Scenes, Default Settings, Partition Explorer, Direct SD (read only), Flash, Auto-transcribe, Emulate, Multi-boot, Modes, Network, Plugins, Visual Pinball. Needs your own OTP key, pasted or as a keyfile. Write puts your edits back through the card's own encryption. |
| Stern Spike 2 | 28 | Extract, Write, Mod Pack, Replace Audio/Video/Images/Text, Scenes, Default Settings, Partition Explorer, Direct SD, Flash, Auto-transcribe, Emulate, Multi-boot, Modes, Network, Plugins, Visual Pinball. Extract also reads Stern's own `.spk.zip` download. |
| Stern Spike 1 | 7 | Extract, Write, Mod Pack, Replace Audio/Images/Text, Default Settings, Partition Explorer, Direct SD (read only), Flash, Auto-transcribe, Emulate, Multi-boot, Modes, Network, Visual Pinball |
| Stern SAM | 26 | Extract, PinMAME capture, Write, Mod Pack, Replace Audio/Images/Text, Default Settings, Auto-transcribe, Emulate, Network. Replace Images covers stills, fonts and DMD animation frames. |
| Stern Whitestar | 17 | Extract, PinMAME capture, Write, Mod Pack, Replace Audio, Emulate, Network. Sounds and songs can be replaced: Write makes new sound chips to burn. |
| Williams Pinball 2000 | 2 | Extract, Write, Mod Pack, Replace Audio, Auto-transcribe, Emulate. Sounds only: reads the sound board's chip dumps and writes new ones to burn. Emulate plays the game from all the machine's chips. |
| Williams (WPC) | 45 | Extract, PinMAME capture, Write, Mod Pack, Replace Audio/Images/Text, Auto-transcribe. Extract decodes DMD scenes, animations, fonts and sound from the ROM. Games with the DCS sound board (1993 to 1998) can have their sounds replaced on new chips that Write makes to burn. Changed pictures and words go in a new game ROM. |

Game lists, file formats and what each manufacturer's tabs do in detail:
**[Supported manufacturers](docs/guide/manufacturers.md)**.

## Install

Download the latest release for your computer from the
**[Releases page](https://github.com/davidvanderburgh/pinball-asset-decryptor/releases)**:

- **Windows** - `…_Windows.exe`. Run it and keep **Set up WSL2** ticked
  (it may ask for a restart). Then, if the app's prerequisites row is red,
  press **Install Missing**: it installs the app's own Linux with every tool
  in it, so no Ubuntu or command line is needed.
- **macOS** - `…_macOS_AppleSilicon.dmg` (M1 or newer) or
  `…_macOS_Intel.dmg`. Drag it to Applications; the first launch needs
  **Open Anyway** in System Settings → Privacy & Security, because the app
  is not signed by Apple.
- **Linux** - `…_Linux_x86_64.AppImage`. `chmod +x` it and run it, then
  press **Install Missing** in the app's prerequisites row (apt or pacman).

The app checks for updates itself and, on Windows, installs them in one
click. Step-by-step help, troubleshooting and the tools each manufacturer
needs: **[Installing](docs/guide/install.md)**.

## Quick start

New here? The app opens on a **Getting started** page the first time: a
short video and the steps for each common job, from installing to a
multi-boot card (**Getting started** in the top bar brings it back).
**[Getting started: your first mod](docs/guide/getting-started.md)** walks
through swapping one song, step by step, and
**[Common problems](docs/guide/common-problems.md)** has what new users
most often run into.

1. Launch the app and **pick a manufacturer**. The prerequisites row turns
   green once the tools it needs are installed.
2. On **Select card**, browse to the card image, update file or SD card.
3. On **Extract**, choose a project folder and press **Extract**.
4. Change what you want: on the **Replace** tabs, or by editing the
   extracted files directly.
5. On **Write**, build the new image (or write straight to the card), and
   put it in the machine. Keep a backup of the original first.

The **?** button in the app opens tips for whichever tab you are on.
Something wrong? **Report a problem** (the flag in the top bar) sends the developer
what happened, with the app's log and the card's details, after showing
you exactly what goes. No email needed: the app tells you when a release
addresses your report.

Questions, or something to show off? The **Discord** icon in the top bar
(also ⚙ > **Join our Discord**) opens the PAD Discord server.

## Documentation

| Page | What is in it |
|---|---|
| [Getting started](docs/guide/getting-started.md) | Your first mod, step by step: swap one song and put it on the machine |
| [Common problems](docs/guide/common-problems.md) | What new users most often run into, and what to do |
| [Using the app](docs/guide/using-the-app.md) | Every tab from Extract to Mod Pack, projects, history and the log |
| [Emulate](docs/guide/emulate.md) | Playing a game on this PC: Stern Spike 2, Stern Spike 3, Jersey Jack, Dutch Pinball |
| [Video modes](docs/guide/video-modes.md) | A small game on the machine's screen: start from a starter, swap its art, play it here |
| [Multi-boot cards](docs/guide/multi-boot.md) | Several games on one card with a menu at power-up |
| [AI agents](docs/guide/ai-agents.md) | Letting an AI agent (Claude, Cursor...) use the app for you through MCP |
| [Color profile maths](docs/guide/color-profile-maths.md) | Every step of the Color profile tab, in order, with its limits |
| [Supported manufacturers](docs/guide/manufacturers.md) | Per-manufacturer detail, formats and quirks |
| [Installing](docs/guide/install.md) | Install, prerequisites, troubleshooting, auto-update |
| [Docker](docs/guide/docker.md) | Run it on a server (Unraid, a NAS) and use it from any PC in a browser, sound included |
| [Disclaimer](docs/guide/legal.md) | The full legal notes: DMCA, manufacturer EULAs, no warranty |
| [Development](docs/development.md) | Running from source, architecture, adding a manufacturer, tests, building installers |
| [Architecture notes](docs/architecture/README.md) | How each manufacturer's formats and pipelines work |

## Disclaimer

This is an independent interoperability tool, **not affiliated with or
endorsed by** any pinball manufacturer. It ships **no game content**: no
ROMs, sounds, pictures or keys. It works only on files you supply, and is
meant for personal customisation of a machine you own; don't distribute
modified game assets.

Some manufacturers' license terms (Stern's among them) forbid modifying
the machine's software, and they warn that doing so can stop the machine
working or cut it off from their online services. **Always keep a complete,
working backup** before you change a machine: a bad update can leave it
unable to boot. There is no warranty; use it at your own risk, and don't
contact a manufacturer's support about a machine running modified code.

Read the **[full disclaimer](docs/guide/legal.md)** before use; the app also
shows it on first launch.

## License

[MIT](LICENSE). Each upstream decryptor's reverse-engineering work is
credited in its source project; this is the unification layer. The Mac port
of [DCSExplorer](https://github.com/mjrgh/DCSExplorer) that the macOS app
carries is by Kyle ([sowoky](https://github.com/sowoky)).
