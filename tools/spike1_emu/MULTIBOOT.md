# Stern Spike 1 multi-boot (PAD-2514)

Several versions of one Spike 1 game on one SD card, and a menu on the dot display at power-up: the flippers choose,
START boots, the countdown boots the version played last. `mks1multi.py` writes the card.

STATUS: proven on the rig with a card built from Game of Thrones LE 1.37 and a changed copy of it. The other six titles
have a menu host that builds from their stock program. Not run on a real machine.

## What starts what

`game_monitor` runs `/games/game` for ever. On these cards that link points at the **menu host**: the title's own stock
program with the menu grown into it (`plugins/stern/spike1_boot.py`, `boot/*.elf`). It has to be a game program: the
flippers are on the node bus and only a game talks to it. It is a separate program because one can be grown only once,
and custom modes grow the game's.

The host draws the menu, takes the choice, lays that version's settings over `/data/nv` and `execve`s its program. The
game sees the same start `game_monitor` gives it after a crash. A program that ends goes straight back to the version
that was playing; the menu comes back at the next power-up. Anything that fails ends on the first version.

## The card

    /games/<TITLE>/              the first version, untouched
    /games/game                  -> pad_boot/game
    /games/pad_boot/game         the menu host
    /games/pad_boot/first        the first version's folder
    /games/pad_boot/images.conf  titles, heading, countdown
    /games/pad_boot/build.json   what PAD built it from (inspect reads it)
    /games/pad_boot/files/<v>/   another version
    /data/pad_boot/<v>/nv        its settings and scores, a copy of the first's when it first runs

## Limits

* Versions of one title for one machine. Different titles, or cards with other node board programs, are refused: the
  boards are flashed by the game and would be flashed again at each change.
* WWE LE has 218 MB free, so a second copy with a changed `image.bin` does not fit.
* Transformers Pin has another card layout.
* The small memory chip on the board (I2C EEPROM) is shared by all versions.
* Only the first version's system files are used.
* A stock program PAD has not seen has no host, and is refused by name.

## Changing a finished multi-boot (PAD-2524)

`mks1multi.py update` takes `build`'s flags on a finished card and writes only the files that differ, in place
on the game partition (root, loop mount). While it runs, build.json has `updating`, the list of games
being written: `verify` fails, `inject` refuses and the machine should not get the card. The next
`update` finishes it.

## Giving the games back (PAD-2699)

`mks1multi.py extract --card MULTI --out-dir DIR [--image N ...]` writes each game back out as a card,
checked against the id the build noted for it. A file is never renamed or written over (a clash goes into `Game N`),
and a game that does not check out is refused with nothing left behind. An added game is put on a copy of the first game's card, so what lies outside the game itself is the first game's.
The `/spk/index` list is rebuilt for the game that is on it.
