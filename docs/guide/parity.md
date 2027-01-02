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
| Feature | AP | BoF | Capcom | CGC | DE | DP | JJP | Pedretti | PB | Sega | Spooky | Spike 3 | Spike 2 | Spike 1 | SAM | Whitestar | P2K | WPC |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| Extract | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Replace Audio | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Replace Video | ✓ | ✓ | · | · | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Replace Images | ✓ | ✓ |  | ✓ |  | ✓ | ✓ | ✓ | ✓ |  | ✓ | ✓ | ✓ | ✓ | ✓ |  |  | ✓ |
| Replace Text | ✓ | ✓ |  | ✓ |  | ✓ | · | ✓ | ✓ |  | ✓ | ✓ | ✓ | ✓ | ✓ |  |  | ✓ |
| Scenes | ✓ | ✓ | · | · | · | · | · | · | · | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Color Profile | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | ✓ |
| Themes | ✓ | ✓ | · | · | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Retheme Map | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Play Statistics | ✓ | ✓ | · |  | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · | · |
| Write | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Mod Pack | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Partition Explorer | · | ✓ | · | ✓ | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Default Settings | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | ✓ | · |  | · |
| Compare | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Emulate | ✓ | ✓ |  | ✓ |  | ✓ | ✓ | ✓ | ✓ |  | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| Key Server | · | · | · | · | · | · | ✓ | · | · | · | · | · | · | · | · | · | · | · |
| Multi-boot | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Test Card | · | · | · | · | · | · | · | · | · | · | · | ✓ | ✓ | · | · | · | · | · |
| Modes | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Attract | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Video Modes | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Play Options | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Start Menu | ✓ | ✓ | · |  | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · | · |
| Network | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | · | · |
| Plugins | · | · | · | · | · | · | · | · | · | · | · | ✓ | ✓ | · | · | · | · | · |
| Service Menu | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Expression Lights | · | ✓ | · |  | · | · | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · | · |
| Visual Pinball | ✓ | ✓ |  | ✓ |  | ✓ | ✓ |  | ✓ |  | ✓ | ✓ | ✓ | ✓ |  |  |  |  |
| PinMAME capture | · | · | ✓ | · | ✓ | · | · | · | · | ✓ | · | · | · | · | ✓ | ✓ |  | ✓ |
| Apply Delta | · | · | · | · | · | ✓ | · | · | ✓ | · | · | · | · | · | · | · | · | · |
| Direct card access |  |  | · | ✓ | · | ✓ | ✓ |  |  | · | · | ✓ | ✓ | ✓ | · | · | · | · |
| Flash | · | · | · | ✓ | · | · | ✓ | · | · | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Save card as image | · | · | · | ✓ | · | · | · | · | · | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Save machine logs | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Auto-transcribe | ✓ | ✓ |  | ✓ |  | ✓ | ✓ | ✓ | ✓ |  | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ | ✓ |
| Music ID | ✓ | · |  | ✓ |  | ✓ | · | · | · |  | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |
| Test a card before flashing it | · | · | · | ✓ | · | · | ✓ | · | · | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Build for a bigger SD card | · | · | · |  | · | · | · | · | · | · |  | ✓ | ✓ |  | · | · | · | · |
| Overnight updates | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Compare projects | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Plays and coins report | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Change or remove a high score | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Remote access | ✓ | ✓ | · | ✓ | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · | · |
| Bluetooth | · | · | · | · | · | · | · | · | · | · | · | ✓ | ✓ | · | · | · | · | · |
| Wi-Fi options | · | · | · | · | · | · | · | · | · | · | · | · | ✓ | · | · | · | · | · |
| Remote buttons | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · | · |
| Score feed | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | · | · |
| Attract items with sound |  |  | · |  | · |  | ✓ |  |  | · |  | ✓ | ✓ |  | · | · | · | · |
| Mode boards | ✓ | ✓ | · |  | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · | · |
| Challenge of the week | ✓ | ✓ | · |  | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · | · |
| Shots light up on the playfield | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Room lights | ✓ | ✓ | · | ✓ | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · | · |
| Speaker for a phone's music |  |  | · |  | · |  | ✓ |  |  | · |  | ✓ | ✓ |  | · | · | · | · |
| Room on the card checked before a build starts | · |  | · |  | · |  |  | · | · | · | · | ✓ | ✓ | ✓ | · | · | · | · |
| Machine health | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Machine check | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Machine screen | ✓ | ✓ | · | · | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · | · |
| Phone page | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Phone alerts | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Player names | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Players list with handicaps | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Champion photos | ✓ | ✓ | · |  | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · | · |
| League night | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| TV and stream pages | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | · | · |
| Trophies | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | · | · |
| Topper screen | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | · | · |
| Twitch chat votes | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · | · |
| Music modes | ✓ | ✓ | · |  | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · | · |
| Leave a sound out of the game |  |  | · |  | · |  |  |  |  | · |  | · | ✓ |  | · | · | · | · |
| A light show for attract mode and for a game | · |  | · |  | · | · |  |  |  | · |  | ✓ | ✓ |  | · | · | · | · |
| A light show for each song you added | · | ✓ | · |  | · | · | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · | · |
| Cut a mode's video and sounds from a film | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Place a mode's screen where you want it | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Save and load modes as a file | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Copy a mode to another game | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Write a mode from a sentence | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Make a video mode from a sentence | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Practice mode | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Game controller | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | · |
| Inactivity pauses timers | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | · | · | · | · |
| Accessibility | ✓ | ✓ | · | · | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Lamp colors | ✓ | ✓ | · | · | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Sharpen with AI | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | ✓ | · | · | ✓ |
| Repaint a picture | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | ✓ | · | · | ✓ |
| A clip as a dot-matrix animation | · | · | · | ✓ | · | · | · | · | · | · | · | · | · | ✓ | ✓ | · | · | ✓ |
| Use part of a clip | ✓ | ✓ | · | · | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Cutting room | ✓ | ✓ | · | · | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Record a clip | ✓ | ✓ | · | · | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Bring a picture to life | ✓ | ✓ | · | · | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Draft from a movie | ✓ | ✓ | · | · | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Callouts from a movie | ✓ | ✓ | · | · | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Music from a movie | ✓ | ✓ | · | · | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Cut out a subject | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | ✓ | · | · | ✓ |
| Pick while extracting | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Go back to an earlier state | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Emulator starts without a boot after an edit | ✓ | ✓ | · | ✓ | · | ✓ | · | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Emulate your changes without a Write | ✓ | ✓ | · | · | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Sharper picture in the emulator |  |  | · |  | · |  |  |  |  | · |  | ✓ | ✓ |  | · | · | · | · |
| Sound and video log | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | · |
| Emulator boot shown as steps | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | ✓ | · |
| Emulate a Showcase game | ✓ | ✓ |  | ✓ |  | ✓ | ✓ | ✓ | ✓ |  | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| Make a clip | ✓ | ✓ | · | · | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Make a picture | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | ✓ | · | · | ✓ |
| Make a sound | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Search by content | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | ✓ | · | · | ✓ |
| Search sounds by content | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Callouts by voice | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ |
| Translate | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | ✓ | · | · | · |
| See it in the game | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Watch a Blocks mode run | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| My blocks | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Change a Blocks mode while the game runs | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Let a bot play a mode | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| The bot balances a mode | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| The bot plays several games at once | ✓ | ✓ | · | · | · | ✓ | · | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| The bot's games on the playfield | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Split Flipper Battle | · | · | · | · | · | · | · | · | · | · | · | ✓ | ✓ | · | · | · | · | · |
| Let a bot play the Split Flipper Battle |  |  | · |  | · |  |  |  |  | · |  | ✓ | ✓ |  | · | · | · | · |
| Insider Connected notice | · | · | · | · | · | · | · | · | · | · | · | ✓ | ✓ | · | · | · | · | · |
| Themes by date | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Quiet hours | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Play times and a PIN |  |  | · |  | · |  |  |  |  | · |  | ✓ | ✓ |  | · | · | · | · |
| Race your best |  |  | · |  | · |  |  |  |  | · |  | ✓ | ✓ |  | · | · | · | · |
| Apron cards | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Translite | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Duel |  |  | · |  | · |  |  |  |  | · |  |  | ✓ |  | · | · | · | · |
| Timed game |  |  | · | · | · |  |  | · |  | · |  |  | ✓ | · | · | · | · | · |
| Ask about saved progress |  |  | · | · | · |  |  | · |  | · |  | ✓ | ✓ | · | · | · | · | · |
| Share reel | ✓ | ✓ | · | · | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Voice studio | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Split a song | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Use part of a song | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Mix desk | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Longer replacement sounds | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | · | ✓ | · | · |
| Normalize to full scale | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Profile vs stock | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Before and after wipe | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | ✓ | · | · | ✓ |
| Animated pictures | ✓ | ✓ | · | · | · | · | · | · | · | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Video quality report | ✓ | ✓ | · | · | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Video source search | ✓ | ✓ | · | · | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Random clips | · | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Full frame clips | · | · | · | · | · | · | · | · | · | · | · | ✓ | ✓ | · | · | · | · | · |
| Best size for every clip | · | · | · | · | · | · | · | · | · | · | · | · | ✓ | · | · | · | · | · |
| Clips sized as the game shows them |  |  | · | · | · | · | · | · | · | · |  | ✓ | ✓ | · | · | · | · | · |
| Theme video look and music | ✓ | ✓ | · | · | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Fan out | ✓ | ✓ | · | · | · | · | · | · | · | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Godot projects | · | ✓ | · | · | · | · | · | · | · | · | ✓ | ✓ | · | · | · | · | · | · |
| Build queue | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Write list shows settings, clips and modes | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Copy an update to a USB stick | ✓ | ✓ | · | · | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | · | · | · | ✓ | · |  | · |
| Editions | · | · | · | · | · | · | · | · | · | · | · | ✓ | ✓ | · | · | · | · | · |
| Keep the unpacked game between builds | · | ✓ | · | · | · | · | ✓ | · | · | · | · | · | · | · | · | · | · | · |
| Keep decoded sounds for the next extract | · | · | · | · | · | · | · | · | · | · | · | · | ✓ | · | ✓ | · | · | · |
| Project on the card | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Modes in a mod pack | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Transfer to a new version | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | ✓ | · | · | · |
| Fast multi-boot build and update | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Recover the games off a multi-boot | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Own scores for a multi-boot game with custom modes | · |  | · | · | · | · |  | · | · | · | · | ✓ | ✓ | · | · | · | · | · |
| My machines | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Service log | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| House rules (switch settings from your phone) |  |  | · |  | · |  |  |  |  | · |  | ✓ | ✓ |  | · | · | · | · |
| Power on and off (smart plug) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Get the maker's newer code | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Multi-boot games named on My machines | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Multi-boot updated from My machines | ✓ | ✓ | · |  | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · | · |
| Own settings for a game on a multi-boot | ✓ | ✓ | · | ✓ | · | · | ✓ | · | ✓ | · | · | ✓ | ✓ | ✓ | · | · | · | · |
| Own high scores for a game on a multi-boot | ✓ | ✓ | · | ✓ | · | · | ✓ | · | ✓ | · | · | ✓ | ✓ | ✓ | · | · | · | · |
| Boot menu on the network | ✓ | · | · | ✓ | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · | · |
| Boot menu with music and sounds | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Boot menu shown on Select card | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| A multi-boot picked on Extract opens in Multi-boot | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Captions word by word | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Captions | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Co-op play | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Co-op awards | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Co-op characters | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Handicap | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Editable handicap levels | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Handicap on the game's own ball save | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Competition | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Saved progress | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Write a mode in code | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Change the game's own modes | ✓ | ✓ | · |  | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · | · |
| Hold off the game's own modes | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Start after the game's modes | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Mode sounds by music mode | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Pick a mode from a list in the game | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Light the shots that score | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Mode that runs on after the ball, or ends on an event | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Quiet the game's music or sounds in a mode | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Picture or clip in a mode | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Clip at the end of a mode | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| High score table for your own modes | ✓ | ✓ | · |  | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · | · |
| Video mode from a custom mode | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| A mode's own sounds | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| A mode's lights | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Keep a mode and the game's multiball apart | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Start in place of a game mode | ✓ | ✓ | · |  | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · | · |
| Start after a number of the game's modes | ✓ | ✓ | · |  | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · | · |
| Run alongside a game mode |  |  | · |  | · |  |  |  |  | · |  | ✓ | ✓ |  | · | · | · | · |
| Hand over the game's own mini-wizard |  |  | · |  | · |  |  |  |  | · |  | ✓ | ✓ |  | · | · | · | · |
| Spoken countdown in a mode |  |  | · |  | · |  |  |  |  | · |  | ✓ | ✓ |  | · | · | · | · |
| The game's light shows in a mode |  |  | · |  | · |  |  |  |  | · |  | ✓ | ✓ |  | · | · | · | · |
| Shaker in a mode |  |  | · |  | · |  |  |  |  | · |  | ✓ | ✓ |  | · | · | · | · |
| Held coils in a mode | ✓ | ✓ | · |  | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · | · |
| Drop targets in a mode | ✓ | ✓ | · | · | · | · | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Ball save with its light, grace and limit in a mode | ✓ | ✓ | · | · | · | ✓ | ✓ | · | ✓ | · | ✓ | ✓ | ✓ | · | · | · | · | · |
| Light by light patterns in a light show | · | ✓ | · |  | · | · | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · | · |
| Emulate on a Mac | ✓ | ✓ | · | ✓ | · | ✓ | · | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | · |
| Emulator save states | ✓ | ✓ | · | ✓ | · | ✓ | · | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Rewind in the emulator | ✓ | ✓ | · | ✓ | · | ✓ | · | ✓ | ✓ | · | ✓ | ✓ | ✓ | ✓ | · | · | · | · |
| Replay a machine's game | ✓ | ✓ | · |  | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · | · |
| Replay speed and jump | ✓ | ✓ | · |  | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · | · |
| Video of a recorded game | ✓ | ✓ | · |  | · | ✓ | ✓ |  | ✓ | · | ✓ | ✓ | ✓ |  | · | · | · | · |
| **Share of what applies** | 90% | 89% | 76% | 74% | 77% | 91% | 91% | 70% | 91% | 77% | 90% | 99% | 100% | 72% | 98% | 87% | 81% | 89% |

Why a cell is · (can't apply there):

- **ROM machines** (Capcom, DE, Sega, SAM, Whitestar, P2K, WPC) run a game from a CPU's ROM with no operating system or files, so these can't go on them: A light show for attract mode and for a game, A light show for each song you added, A mode's lights, A mode's own sounds, A multi-boot picked on Extract opens in Multi-boot, Accessibility, Animated pictures, Ask about saved progress, Attract, Attract items with sound, Ball save with its light, grace and limit in a mode, Before and after wipe, Boot menu on the network, Boot menu shown on Select card, Boot menu with music and sounds, Bring a picture to life, Build for a bigger SD card, Callouts by voice, Callouts from a movie, Captions, Captions word by word, Challenge of the week, Champion photos, Change a Blocks mode while the game runs, Change or remove a high score, Change the game's own modes, Clip at the end of a mode, Clips sized as the game shows them, Co-op awards, Co-op characters, Co-op play, Color Profile, Competition, Copy a mode to another game, Cut a mode's video and sounds from a film, Cut out a subject, Cutting room, Direct card access, Draft from a movie, Drop targets in a mode, Duel, Editable handicap levels, Emulate your changes without a Write, Emulator boot shown as steps, Emulator save states, Emulator starts without a boot after an edit, Expression Lights, Fan out, Fast multi-boot build and update, Flash, Get the maker's newer code, Hand over the game's own mini-wizard, Handicap, Handicap on the game's own ball save, Held coils in a mode, High score table for your own modes, Hold off the game's own modes, House rules (switch settings from your phone), Inactivity pauses timers, Keep a mode and the game's multiball apart, Keep decoded sounds for the next extract, Keep the unpacked game between builds, Lamp colors, League night, Leave a sound out of the game, Let a bot play a mode, Let a bot play the Split Flipper Battle, Light by light patterns in a light show, Light the shots that score, Longer replacement sounds, Machine check, Machine health, Machine screen, Make a clip, Make a picture, Make a video mode from a sentence, Mode boards, Mode sounds by music mode, Mode that runs on after the ball, or ends on an event, Modes, Modes in a mod pack, Multi-boot, Multi-boot games named on My machines, Multi-boot updated from My machines, Music from a movie, Music modes, My blocks, My machines, Network, Overnight updates, Own high scores for a game on a multi-boot, Own scores for a multi-boot game with custom modes, Own settings for a game on a multi-boot, Partition Explorer, Phone alerts, Phone page, Pick a mode from a list in the game, Picture or clip in a mode, Place a mode's screen where you want it, Play Options, Play Statistics, Play times and a PIN, Player names, Players list with handicaps, Plays and coins report, Practice mode, Project on the card, Quiet hours, Quiet the game's music or sounds in a mode, Race your best, Random clips, Record a clip, Recover the games off a multi-boot, Remote access, Remote buttons, Repaint a picture, Replace Video, Replay a machine's game, Replay speed and jump, Rewind in the emulator, Room lights, Room on the card checked before a build starts, Run alongside a game mode, Save and load modes as a file, Save card as image, Save machine logs, Saved progress, Scenes, Score feed, Search by content, See it in the game, Service Menu, Service log, Shaker in a mode, Share reel, Sharpen with AI, Sharper picture in the emulator, Shots light up on the playfield, Sound and video log, Speaker for a phone's music, Spoken countdown in a mode, Start Menu, Start after a number of the game's modes, Start after the game's modes, Start in place of a game mode, TV and stream pages, Test a card before flashing it, The bot balances a mode, The bot plays several games at once, The bot's games on the playfield, The game's light shows in a mode, Theme video look and music, Themes, Themes by date, Timed game, Topper screen, Transfer to a new version, Translate, Trophies, Twitch chat votes, Use part of a clip, Video Modes, Video mode from a custom mode, Video of a recorded game, Video quality report, Video source search, Watch a Blocks mode run, Write a mode from a sentence, Write a mode in code, Write list shows settings, clips and modes.
- **Key Server**: only JJP games have a USB key for it to share.
- **Apply Delta**: only Dutch Pinball and Pinball Brothers ship update deltas.
- **PinMAME capture**: only ROM machines run under PinMAME.
- **A clip as a dot-matrix animation**: only games with a dot matrix display have these.
- **Test Card**: only Stern Spike 2 and Spike 3 have a factory test card.
- **Insider Connected notice**: only Stern Spike 2 and Spike 3 games have Insider Connected.
- **Godot projects**: the other makers' games are not made with Godot.
- **Full frame clips**: the crop it takes off is a setting of the video player in Stern's own scenes (PAD-2508).
- **Split Flipper Battle**: it is a mode of Stern's own mode runtime.
- **Bluetooth**: it is another developer's plugin, which only knows Stern's Spike 2 and Spike 3 games.
- **Plugins**: they are made by another developer for Stern's Spike 2 and Spike 3 games.
- **Editions**: it is an EDITION row in the service menu of Stern's own Spike 2 and Spike 3 games.
- **Best size for every clip**: it works out how much video memory a clip takes, and only the video chip in Spike 2 machines has been measured.
- **Wi-Fi options**: they fix Spike 2's own system and its USB Wi-Fi drivers; no other machine has been measured.
- **A clip as a dot-matrix animation** (Capcom, DE, Sega, Whitestar): these games have no Replace Images, so there is no animation to pick.
- **Timed game** (CGC, Pedretti, Spike 1): a mode there is made of rules beside the game's own program, which keeps the start of a game and the end of a ball.
- **Ask about saved progress** (CGC, Pedretti, Spike 1): our modes can't tell which player is signed in there, so there is no saved progress to ask about.
- **Drop targets in a mode** (DP): its games' programs name no coil that moves a drop target.
- **Drop targets in a mode, Ball save with its light, grace and limit in a mode** (CGC, Pedretti, Spike 1): it is a block, and a mode there is made of rules, not blocks.
- **Leave a sound out of the game** (Spike 3): its sounds have no size limit to make room under, so there is nothing to gain.
- **Game controller** (Capcom, DE, Sega, WPC): the app has no Emulate tab for these games, so there is nothing to play.
- **Emulate on a Mac** (Capcom, DE, Sega, WPC): the app has no Emulate tab for these games, so there is nothing to run.
- **Emulate on a Mac** (JJP): the games only run with their purple USB key, which Docker on a Mac can't reach, and their copy protection needs a debugger that Intel programs don't have on Apple silicon.
- **Emulator save states** (JJP): the game watches itself with the system's debugger and stops when anything else looks in, and it holds a live licence from its USB key, so a running game can't be frozen (PAD-2523).
- **Emulator starts without a boot after an edit** (JJP): the game's copy protection holds the game in the system's debugger, and Linux allows only one at a time, so its boot can't be frozen and kept: tried on a running Guns N' Roses and refused (PAD-2626).
- **Emulate your changes without a Write** (CGC, Spike 1): a Write there changes the card image in place, so there is no update to build and unpack again.
- **Rewind in the emulator** (JJP): the game watches itself with the system's debugger and stops when anything else looks in, so its past can't be kept (PAD-2547).
- **Plays and coins report** (CGC): the game keeps its counts in a memory chip on its own board, not in a file (PAD-2628).
- **Plays and coins report** (Spike 1): the machine has no network, so its counts can't be read over remote access (PAD-2628).
- **Change or remove a high score** (CGC): the game keeps its scores in a memory chip on its own board, not in a file (PAD-2798).
- **Change or remove a high score** (Pedretti, Spike 1): the machines have no remote access, so nothing can read or change their scores (PAD-2798).
- **Plays and coins report** (Pedretti): the machines have no remote access, so there is no settings backup to read the counts from (PAD-2628).
- **Remote buttons** (Pedretti): their updaters copy only the game's own files and the machines have no remote access, so nothing can carry a press to the game (PAD-2373).
- **Co-op awards** (CGC, Pedretti, Spike 1): their games keep the screen once a game is over, so nothing can show the awards (PAD-2496).
- **Co-op characters** (CGC, Pedretti, Spike 1): our code there has no list on the screen for a player to pick from (PAD-2496).
- **Handicap on the game's own ball save** (CGC, Pedretti, Spike 1): our code there can't read the game's own ball save, so it can't make it longer or shorter (PAD-2496).
- **Hold off the game's own modes** (CGC, Pedretti, Spike 1): our modes there can't see the game's own modes, so they can't keep one from starting (PAD-2487).
- **Room on the card checked before a build starts** (AP, Pedretti, PB, Spooky): a build there is an update file that can be any size, so there is no card for it to outgrow (PAD-2515).
- **Flash** (AP, BoF, DP, Pedretti, PB): these games update from a USB stick, so there is no card to flash (PAD-2504).
- **Test a card before flashing it** (AP, BoF, DP, Pedretti, PB): these games update from a USB stick that keeps its other files, so nothing is erased and there is no card to test (PAD-2605).
- **Direct card access** (Spooky): Flash makes the whole small card again from the game's update in seconds, and the other Spooky games update from a USB stick (PAD-2504).
- **Machine health** (Pedretti): PAD has no remote access to these machines, so nothing can follow a game on one.
- **Machine health** (Spike 1): the machine has no network, so the app can't follow it.
- **Machine check** (CGC, Pedretti): PAD's modes there write nothing down about a game, so there are no recorded games to check.
- **Machine check** (Spike 1): the machine has no network, so the app can't read its recorded games.
- **Machine screen** (CGC): the machine's Linux tells only the game itself which picture is on show, so nothing else can read it (PAD-2503).
- **Multi-boot** (Pedretti): the updaters there copy only the game's own files, so a menu can't be put in front of the game (PAD-2514).
- **Recover the games off a multi-boot, Multi-boot games named on My machines, Multi-boot updated from My machines, Own settings for a game on a multi-boot, Own high scores for a game on a multi-boot, Boot menu on the network, Boot menu with music and sounds, Boot menu shown on Select card, A multi-boot picked on Extract opens in Multi-boot, Own scores for a multi-boot game with custom modes, Fast multi-boot build and update** (Pedretti): there is no multi-boot for these games to read (PAD-2514).
- **Own settings for a game on a multi-boot, Own high scores for a game on a multi-boot** (DP): The Big Lebowski hands its one database from version to version, so settings and scores follow the player to every build (PAD-2500).
- **Own settings for a game on a multi-boot, Own high scores for a game on a multi-boot** (Spooky): builds of one game share its settings and scores, so they follow the player from build to build; Halloween and Ultraman on one machine are kept apart (PAD-2500).
- **Boot menu on the network** (BoF): the machine's Wi-Fi is turned on by the game itself, so it is off until a game has started (PAD-2500).
- **Get the maker's newer code** (Pedretti): Pedretti's update page is written steps, with no file PAD could fetch (PAD-2446).
- **Cut a mode's video and sounds from a film** (CGC, Pedretti, Spike 1): their modes play the game's own sounds and show no pictures or videos, so there is nothing to put a cut in (PAD-2485).
- **Own scores for a multi-boot game with custom modes** (AP, CGC, DP, PB, Spooky, Spike 1): every version on their multi-boots keeps scores of its own already (PAD-2508).
- **Clips sized as the game shows them** (DP, JJP, Pedretti, PB): these games draw their screens in code, so there is no layout file that says how big a clip is shown (PAD-2508).
- **Place a mode's screen where you want it** (CGC, Pedretti, Spike 1): their modes draw nothing of their own on the display, so there is nothing to place (PAD-2507).
- **Overnight updates** (Pedretti): Pedretti has no public download of a game's code, so there is no newer version PAD could fetch (PAD-2446).
- **Captions word by word** (CGC, Pedretti): those games can't show captions: what PAD adds to them draws nothing of its own on the display (PAD-2489).
- **Captions** (CGC, Pedretti): what PAD adds to those games draws nothing of its own on the display, so there is nowhere to put the words (PAD-2489).
- **Write a mode in code** (CGC, Pedretti, Spike 1): PAD's mode runtime there follows a form and has nothing for code to call (PAD-2495).
- **Watch a Blocks mode run** (CGC, Pedretti, Spike 1): their modes are made from a form, not from blocks, so there are no blocks to light up (PAD-2427).
- **My blocks** (CGC, Pedretti, Spike 1): their modes are made from a form, not from blocks (PAD-2711).
- **Change a Blocks mode while the game runs** (CGC, Pedretti, Spike 1): their modes are made from a form, not from blocks (PAD-2704).
- **Let a bot play a mode** (CGC, Pedretti, Spike 1): their modes are made from a form, not from blocks, and the bot reads the blocks to know what to shoot (PAD-2554).
- **The bot balances a mode, The bot plays several games at once, The bot's games on the playfield** (CGC, Pedretti, Spike 1): the bot can't play their modes, which are made from a form, not from blocks (PAD-2554).
- **The bot plays several games at once** (JJP): the game runs only with its USB key, and the emulator never runs two copies of one title (PAD-2664).
- **Accessibility** (CGC): the inserts on these remakes light in one color each, so there is no color to swap, and modes there can't play a spoken score.
- **Lamp colors** (CGC): the inserts on these remakes light in one color each, so there is no color to change (PAD-2609).
- **Attract** (CGC, Pedretti, Spike 1): a mode of ours only runs while a ball is in play there, so it can't add a screen between games.
- **Practice mode** (CGC, Pedretti): a practice game stops after its one mode, and our modes can't end a ball or a game there.
- **Competition** (CGC, Pedretti, Spike 1): our modes can't switch the game's own random awards to a fixed order there.
- **Saved progress** (CGC, Pedretti, Spike 1): our modes can't tell which player is signed in there, so there is nobody to save progress for.
- **Partition Explorer** (AP): an American Pinball update is a set of loose files, with no disk image to look inside.
- **Partition Explorer** (Pedretti): a Funhouse 2.0 update is a plain zip, with no disk image to look inside.
- **Save card as image** (DP, JJP): the game is on a hard drive of hundreds of gigabytes inside the machine, not on a card you can pull and copy.
- **Save card as image** (BoF, PB): the game is on a drive built into the machine's computer, not on a card you can pull and copy.
- **Expression Lights, Light by light patterns in a light show, A light show for each song you added** (AP, DP): American Pinball's games and The Big Lebowski have no strips of cabinet or backbox lights for a show to paint.
- **A light show for attract mode and for a game** (AP, DP): American Pinball's games and The Big Lebowski have no strips of cabinet or backbox lights for a show to light..
- **Random clips** (AP): Houdini, Oktoberfest and Valhalla draw their animations from pictures, and the newer games play clips in a separate video player that opens each file by itself (PAD-2375).
- **Save card as image** (AP, Pedretti): the app reads these makers' update files, not a drive from the machine, so it couldn't open the copy.
- **Scenes** (DP, JJP, Pedretti, PB): Jersey Jack, Pinball Brothers and Pedretti draw their screens in compiled code, and Dutch Pinball's screens are Python code and encoded clips, so there is no layout file to edit (PAD-2160).
- **Copy an update to a USB stick** (Capcom, DE, Sega, Whitestar, WPC): these take new code as ROM chips, not from a USB stick.
- **Copy an update to a USB stick** (CGC, Spike 3, Spike 2, Spike 1): Write makes a whole card or drive for a Stern Spike or Chicago Gaming machine, not an update file.
- **Default Settings** (Capcom, DE, Sega, Whitestar, WPC): the app builds new sound chips for these, not the game chip the settings are on.
- **Scenes, Replace Video, Themes, Theme video look and music, Themes by date, Share reel, Video quality report, Video source search, Random clips, Use part of a clip, Cutting room, Record a clip, Bring a picture to life, Make a clip, Draft from a movie, Callouts from a movie, Music from a movie, Full frame clips, Best size for every clip, Clips sized as the game shows them, Fan out** (CGC): a Chicago Gaming card holds no video or layout files, the game draws its screen live.
- **Scenes, Color Profile, Replace Video, Themes, Theme video look and music, Themes by date, Share reel, Video quality report, Video source search, Random clips, Use part of a clip, Cutting room, Record a clip, Bring a picture to life, Make a clip, Draft from a movie, Callouts from a movie, Music from a movie, Full frame clips, Best size for every clip, Clips sized as the game shows them, Fan out** (Spike 1): Spike 1 games have a dot matrix display, with no videos, layouts or colors to change.
- **Replace Text** (JJP): a Jersey Jack game's words are inside its sealed program, which can't be read or changed.
- **Inactivity pauses timers** (Spike 3): Spike 3 games have a setting of their own for this.
- **Music ID** (BoF, JJP, PB): these games already name each song in its file name.
- **Music ID** (Pedretti): the online song database knew none of Funhouse 2.0's music, and Tales of the Arabian Nights has no sound long enough to look up.
- **Longer replacement sounds** (SAM): a SAM game file has a fixed size.
- **Keep the unpacked game between builds** (CGC, Spike 3, Spike 2, Spike 1): Stern and Chicago Gaming cards are changed where they are, so nothing is unpacked.
- **Keep the unpacked game between builds** (AP, DP, PB, Spooky): a build packs the project's own files, or copies the original update straight through, so the game is never unpacked again (PAD-2525).
- **Keep the unpacked game between builds** (Pedretti): a build packs the project's own files, or reads the original update straight through in about a second, so a kept copy would save nothing (PAD-2525).
- **Keep decoded sounds for the next extract** (AP, BoF, CGC, DP, JJP, Pedretti, PB, Spooky, Spike 1): the other makers' sounds take no slow decoding, so there is nothing to keep.
- **Keep decoded sounds for the next extract** (Spike 3): a Spike 3 game's sounds are plain samples, so there is no slow decoding to save.
- **Random clips** (Pedretti): a mode on Funhouse 2.0 has no way to start one of the game's clips, and Tales of the Arabian Nights has no clips.
- **Themes by date** (Pedretti): a theme needs a second set of the game's files. An update to Tales of the Arabian Nights has no place for one, and on Funhouse 2.0 our code can't choose which files the game opens.
- **Fan out** (DP, JJP, Pedretti, PB): there is no layout file to take apart, so these have no Scenes tab.
- **Build for a bigger SD card** (AP, BoF, DP, JJP, Pedretti, PB): a build there is an update file or a drive image, not an SD card that could run out of room.
- **Start after the game's modes** (CGC, Pedretti, Spike 1): a mode of ours can't read which of the game's own modes were played there.
- **Pick a mode from a list in the game** (CGC, Pedretti, Spike 1): a mode of ours starts from its own switches there and can't draw a list.
- **Light the shots that score** (CGC, Pedretti, Spike 1): a mode of ours lights the lamps you name there, not the ones at its scoring shots.
- **Mode that runs on after the ball, or ends on an event** (CGC, Pedretti, Spike 1): a mode of ours ends with its ball or its clock there.
- **Quiet the game's music or sounds in a mode** (CGC, Pedretti, Spike 1): a mode of ours can't tell the game's sounds apart from its own there.
- **Mode sounds by music mode** (CGC, Pedretti, Spike 1): a mode of ours can only play the game's own sounds there, and there are no music modes.
- **A mode's own sounds** (CGC, Pedretti, Spike 1): a mode of ours can only play the game's own sounds there.
- **Picture or clip in a mode, Clip at the end of a mode** (CGC, Pedretti, Spike 1): a mode's words are drawn as dots over the game's own display, with no pictures or clips.
- **Keep a mode and the game's multiball apart** (CGC, Pedretti): a mode of ours can't tell there that the game's multiball is running.
- **Video mode from a custom mode** (Pedretti, Spike 1): a mode of ours can't draw a whole screen or read the flipper buttons there.
- **Video mode from a custom mode** (CGC): one video mode fits on a Chicago Gaming card, and the game's own lit shot or ball hold starts it, not a custom mode.
- **Animated pictures** (CGC, DP, JJP, Pedretti, PB, Spike 1): they play in a layout file of the game, and these games have none.
- **See it in the game** (Spike 1): a Spike 1 game's modes can't play a file of your own, and its emulator runs the card as it is, without the project's edits.
- **See it in the game** (CGC): a Chicago Gaming game's modes can only play the game's own sounds, so they can't play a file of your own.
- **See it in the game** (Pedretti): a Pedretti game's modes can only play the game's own sounds, so they can't play a file of your own.
<!-- end of parity matrix -->
