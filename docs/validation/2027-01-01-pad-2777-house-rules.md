# House rules: switch a machine's settings from the phone (PAD-2777)

Named sets of a Stern machine's own operator settings, put on it over remote access between games. The sets and the
check for a running game are in `core/house_rules.py`; which setting is which, and the writing, are in
`plugins/stern/house_rules.py`, `settings_store.py` and `saved_settings.py`.

## How a setting is changed

The game keeps its live settings in `/data/nv/<title>/LKRAM/<generation>` with a checksum beside it. One block in that
file holds the settings, in the order of the records in the `NVM` file, whose names are hashes of the menu's words.
A switch stops the game, writes the next generation with only those values changed, and starts the game again. The game
then saves the values to `NVM` itself. Editing `NVM` alone does nothing (PAD-1690).

## In the emulator

`scripts/prove_pad2777.py` starts the real app, opens the real phone page in a browser and taps the buttons. The
machine's side is an emulator rig on the same PC (`scripts/rig_machine.py`): the app's own scripts run on the rig's
settings folder with the card's own tools. The connection over the network is the one part left out; it is the same
one Send, Machine health and High scores use.

| | Godzilla LE 1.17 (Spike 2) | AC/DC 0.87 (Spike 3) |
|---|---|---|
| Family, the game's own menu | 5 balls, 5 extra balls, save 0:15, volume 30 | 5 balls, 5 extra balls, save 0:15, 3 warnings |
| Family, played | 5 balls, 3 warnings before a tilt, game over | 5 balls, game over |
| Tournament, the game's own menu | 3 balls, no extra balls, save 0:05, volume 10, competition on | 3 balls, no extra balls, save 0:05, 1 warning |
| Tournament, played | 3 balls, 1 warning before a tilt, game over | 3 balls, game over |
| Volume sent to the sound chip | Family -14.0 dB, Tournament -30.5 dB | not measured |
| A tap during a game | "A game is being played on Basement machine. Switch when it is over." | the same |
| High scores after each switch | the same bytes | the same bytes |
| Everything else in the file after a switch | the same bytes | the same bytes |

The rig's game doesn't report its games, so the "game is on" line PAD's mode runtime writes was put in by hand. On a
stock card nobody writes it: PAD then asks "Switch anyway?" unless the machine's score posts say the game is over.

## Found on the way

Spike 3's system has no `stat` command. PAD used it to see whether the last game was over, so on Spike 3 it never knew
and always asked, for the smart plug too. The high score undo used it to notice that a multi-boot card runs another
image. Both use commands that are on Spike 2 and Spike 3 now.
