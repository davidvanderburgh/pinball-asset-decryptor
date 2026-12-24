# Parity: what each platform can do

[← Back to the README](../../README.md)

Every feature of the app against every platform it supports. A new feature
usually reaches Stern Spike 2 first, because that is where testing happens.
This page shows where it has not reached yet, so nothing stays Spike 2 only
by accident. The short version per maker is in
[Supported manufacturers](manufacturers.md).

The table is made from the app's own code each release, so it is always up to
date. ✓ means the platform has the feature. A ticket number (PAD-n) means the
work to bring it there is planned. · means it can't apply there; the notes
under the table say why. An empty cell is a gap nobody has picked up yet.
The last row is how much of what could apply each platform has.

<!-- parity matrix: made by scripts/parity.py, do not edit by hand -->
| Feature | AP | BoF | Capcom | CGC | DE | DP | JJP | Pedretti | PB | Sega | Spooky | Spike 3 | Spike 2 | Spike 1 | SAM | Whitestar | WPC |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| Extract | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Replace Audio | ✓ | ✓ |  | ✓ |  | ✓ | ✓ | ✓ | ✓ |  | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |
| Replace Video | ✓ | ✓ | · |  | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · |
| Replace Images | ✓ | ✓ |  | ✓ |  | ✓ | ✓ | ✓ | ✓ |  | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |
| Replace Text | ✓ | ✓ |  | ✓ |  | ✓ | PAD-2159 | ✓ | ✓ |  | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |
| Scenes | ✓ | ✓ | · |  | · | · | · | · | · | · | ✓ | ✓ | ✓ |  | · | · | · |
| Color Profile | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · |
| Themes |  |  | · |  | · |  |  |  |  | · |  | ✓ | ✓ |  | · | · | · |
| Retheme Map | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | ✓ | · | · |
| Play Statistics |  |  | · |  | · |  |  |  |  | · |  | ✓ | ✓ |  | · | · | · |
| Write | ✓ | ✓ |  | ✓ |  | ✓ | ✓ | ✓ | ✓ |  | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |
| Mod Pack | ✓ | ✓ |  | ✓ |  | ✓ | ✓ | ✓ | ✓ |  | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |
| Partition Explorer |  |  | · |  | · |  |  |  |  | · |  | ✓ | ✓ |  | · | · | · |
| Default Settings | ✓ |  |  |  |  | ✓ | ✓ |  | ✓ |  | ✓ | ✓ | ✓ | ✓ |  |  |  |
| Compare | ✓ | ✓ | ✓ | ✓ |  | ✓ | ✓ | ✓ | ✓ |  | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ |
| Emulate | ✓ | ✓ |  |  |  | ✓ | ✓ |  | ✓ |  | ✓ | ✓ | ✓ | ✓ |  |  |  |
| Key Server | · | · | · | · | · | · | ✓ | · | · | · | · | · | · | · | · | · | · |
| Multi-boot |  | ✓ | · |  | · | ✓ | ✓ |  |  | · | ✓ | ✓ | ✓ |  | · | · | · |
| Test Card | · | · | · | · | · | · | · | · | · | · | · | ✓ | ✓ | · | · | · | · |
| Modes | ✓ | ✓ | · | ✓ | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · |
| Attract |  |  | · |  | · |  | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · |
| Video Modes | ✓ | ✓ | · | ✓ | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · |
| Play Options |  |  | · |  | · |  |  |  |  | · |  | ✓ | ✓ |  | · | · | · |
| Start Menu |  |  | · |  | · |  |  |  |  | · |  | ✓ | ✓ |  | · | · | · |
| Network | ✓ | ✓ | · |  | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · |
| Plugins |  |  | · |  | · |  |  |  |  | · |  | ✓ | ✓ |  | · | · | · |
| Service Menu |  |  | · |  | · |  | ✓ |  |  | · |  | ✓ | ✓ |  | · | · | · |
| Expression Lights |  |  | · |  | · |  | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · |
| Visual Pinball | ✓ | ✓ |  |  |  | ✓ | ✓ |  | ✓ |  | ✓ | ✓ | ✓ | ✓ |  |  |  |
| PinMAME capture | · | · | ✓ | · | ✓ | · | · | · | · | ✓ | · | · | · | · | ✓ | ✓ | ✓ |
| Apply Delta | · | · | · | · | · | ✓ | · | · | ✓ | · | · | · | · | · | · | · | · |
| Direct card access |  |  | · |  | · | ✓ | ✓ |  |  | · |  | ✓ | ✓ |  | · | · | · |
| Flash |  |  | · | ✓ | · |  | ✓ |  |  | · |  | ✓ | ✓ | ✓ | · | · | · |
| Save card as image |  |  | · |  | · |  |  |  |  | · |  | ✓ | ✓ |  | · | · | · |
| Auto-transcribe |  |  |  | ✓ |  |  |  |  |  |  |  | ✓ | ✓ | ✓ | ✓ |  | ✓ |
| Music ID |  |  |  |  |  |  |  |  |  |  | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |
| Remote access | ✓ | ✓ | · |  | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · |
| Bluetooth |  |  | · |  | · |  |  |  |  | · |  | ✓ | ✓ |  | · | · | · |
| Wi-Fi options |  |  | · |  | · |  |  |  |  | · |  |  | ✓ |  | · | · | · |
| Remote buttons |  |  | · |  | · |  |  |  |  | · |  | ✓ | ✓ |  | · | · | · |
| Score feed | ✓ | ✓ | · |  | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · |
| Mode boards | ✓ | ✓ | · |  | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · |
| Phone page | ✓ | ✓ | · |  | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · |
| League night | ✓ | ✓ | · |  | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · |
| Music modes |  |  | · |  | · |  | ✓ |  | ✓ | · | ✓ |  | ✓ |  | · | · | · |
| Practice mode |  |  | · |  | · |  | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · |
| Inactivity pauses timers | ✓ | ✓ | · |  | · | ✓ | ✓ |  | ✓ | · | ✓ |  | ✓ |  | · | · | · |
| Accessibility |  |  | · |  | · |  | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · |
| Sharpen with AI | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | ✓ | · | · |
| Pick while extracting | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | ✓ | · | · |
| Emulator starts without a boot after an edit |  |  | · |  | · |  |  |  |  | · |  |  | ✓ |  | · | · | · |
| Emulator boot shown as steps |  |  | · |  | · |  |  |  |  | · |  |  | ✓ |  | · | · | · |
| Search by content | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | ✓ | · | · |
| Callouts by voice |  |  | · | ✓ | · |  |  |  |  | · |  | ✓ | ✓ | ✓ | ✓ | · | · |
| Translate |  |  | · |  | · |  |  |  |  | · |  |  | ✓ |  | · | · | · |
| See it in the game | ✓ | ✓ | · |  | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · |
| Play statistics |  |  | · |  | · |  |  |  |  | · |  | ✓ | ✓ |  | · | · | · |
| Watch a Blocks mode run |  |  | · |  | · |  |  |  |  | · |  |  | ✓ |  | · | · | · |
| Split Flipper Battle |  |  | · |  | · |  |  |  |  | · |  | ✓ | ✓ |  | · | · | · |
| Insider Connected notice | · | · | · | · | · | · | · | · | · | · | · | ✓ | ✓ | · | · | · | · |
| Quiet hours |  |  | · |  | · |  |  |  |  | · |  |  | ✓ |  | · | · | · |
| Copy update to USB stick | ✓ | ✓ | · | · | · | ✓ | · | ✓ | ✓ | · | ✓ | · | · | · |  | · | · |
| Share reel | ✓ | ✓ | · |  | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · |
| **Share of what applies** | 50% | 50% | 23% | 30% | 15% | 53% | 63% | 26% | 59% | 15% | 62% | 86% | 100% | 36% | 79% | 15% | 31% |

Why a cell is · (can't apply there):

- **ROM machines** (Capcom, DE, Sega, SAM, Whitestar, WPC) run a game from a CPU's ROM with no operating system or files, so these can't go on them: Accessibility, Attract, Bluetooth, Callouts by voice, Color Profile, Direct card access, Emulator boot shown as steps, Emulator starts without a boot after an edit, Expression Lights, Flash, Inactivity pauses timers, League night, Mode boards, Modes, Multi-boot, Music modes, Network, Partition Explorer, Phone page, Play Options, Play Statistics, Play statistics, Plugins, Practice mode, Quiet hours, Remote access, Remote buttons, Replace Video, Retheme Map, Save card as image, Scenes, Score feed, Search by content, See it in the game, Service Menu, Share reel, Sharpen with AI, Split Flipper Battle, Start Menu, Themes, Translate, Video Modes, Watch a Blocks mode run, Wi-Fi options.
- **Key Server**: only JJP games have a USB key for it to share.
- **Apply Delta**: only Dutch Pinball and Pinball Brothers ship update deltas.
- **PinMAME capture**: only ROM machines run under PinMAME.
- **Test Card**: only Stern Spike 2 and Spike 3 have a factory test card.
- **Insider Connected notice**: only Stern Spike 2 and Spike 3 games have Insider Connected.
- **Pick while extracting**: these have no Replace tabs to open while an Extract runs.
- **Scenes**: Jersey Jack, Pinball Brothers and Pedretti draw their screens in compiled code, and Dutch Pinball's screens are Python code and encoded clips, so there is no layout file to edit (PAD-2160).
- **Copy update to USB stick**: these take new code as ROM chips, not from a USB stick.
- **Copy update to USB stick**: Write makes a whole card or drive for a Stern Spike or Chicago Gaming machine, not an update file, and Jersey Jack's Write already makes the install stick itself.
- **See it in the game**: a Spike 1 game's modes can't play a file of your own, and its emulator runs the card as it is, without the project's edits.
<!-- end of parity matrix -->
