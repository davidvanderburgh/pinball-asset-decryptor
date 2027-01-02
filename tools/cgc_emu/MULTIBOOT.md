# Chicago Gaming multi-boot (PAD-2514)

Several versions of one remake on one installer card, and a menu on the display at power-up: the flippers choose, START
boots, the countdown boots the version played last. `mkcgcmulti.py` writes the card.

STATUS: proven on the rig with Medieval Madness, Attack from Mars, Monster Bash and Cactus Canyon. Not run on a real
machine.

## What starts what

The first version's `init.sh` starts `pad_boot/start.sh` in place of the game. That runs the first version's own program
with `pad_boot.so` in it: the menu. Only the game program can read these machines' buttons (their pins are not
documented), which is why the menu lives in one. When a version is picked the menu hands the settings chip over and ends,
and `start.sh` starts the version the chip now belongs to, laid over the first one's folder. So whatever goes wrong, a
game starts with its own settings.

## The card

`emmc.img` on the data partition is what the installer copies into the machine. In its second partition:

    /home/debian/<emumm|pin>             the first version (its init.sh has the one changed line)
    /home/debian/pad_boot/start.sh       the launcher
    /home/debian/pad_boot/pad_boot.so    the menu
    /home/debian/pad_boot/images.conf    titles, heading, countdown
    /home/debian/pad_boot/media/         the menu's sounds: WAV files and media.json
    /home/debian/pad_boot/<v>/           another version
    /home/debian/pad_boot/nv/            owner, journal, <v>.fram

The partition is made larger when the versions need it (it ends about 400 MB short of the image's end), and then the
image itself, up to what the card's data partition and a 4 GB chip hold. ext4 keeps 16 MB back that not even root can
use, so the builder leaves 24 MB spare.

## Settings

They are in one chip (SPI FRAM). At a change the chip is saved to `<running>.fram`, the chosen version's file is written
in and read back, and `owner` is written last. A journal says which version is going in, so a power cut part way is
finished at the next power-up. `boot/test_fram.c` cuts the power at every write of a model chip.

## Sounds (PAD-2794)

Music under the list, one per version if wanted, a click when the choice moves and a sound when one is chosen. They are
made and written the way the other makers' are (`mkcgcmulti.py media`, then `--media-dir`), and mixed by
`core/video_mode/engine/pb_sound.h`, which the Spike 1 menu shares. `pad_boot.so` stands in front of the program's own
SDL audio: while the menu is up the ROM's sounds are not heard, and the menu answers in whatever rate the program opened
(33000 Hz on Attack from Mars, 48000 on the others). A missing or bad file is silent; the menu comes up all the same.

The menu is as loud as the machine is set. The programs play far below full scale, each by its own amount, and scale
that by the operator's volume, 0 to 31, kept in the settings chip:

    title               address of the volume   loudest sample at volume 12, of 32767
    Medieval Madness    1d5d                    1300
    Attack from Mars    1d24                    1800
    Monster Bash        1ccf                    2400
    Cactus Canyon       016c                    480

On the first three the byte two further on is 255 less the volume, and is checked. A chip no game has written yet is all
zeros there and counts as 12, the factory's. The tab's own volume goes on top.

To hear it on the rig without a speaker, set `CGC_AUDIO_FILE` for `run_game.sh`: raw 16-bit stereo goes there.

## Limits

* Versions of one title, 7 at most. Installer cards only.
* Pulp Fiction and Cactus Canyon 1.1.7 are refused: other programs, with no place found for the menu.
* Only the first version's system files are used.
* Chicago Gaming's next installer card replaces everything, the menu too.

## Changing a finished multi-boot (PAD-2524)

`mkcgcmulti.py update` takes `build`'s flags on a finished card and writes only the files that differ, in place
on the game partition (root, loop mount). While it runs, build.json has `updating`, the list of games
being written: `verify` fails, `inject` refuses and the machine should not get the card. The next
`update` finishes it.

## Giving the games back (PAD-2699)

`mkcgcmulti.py extract --card MULTI --out-dir DIR [--image N ...]` writes each game back out as a card,
checked against the id the build noted for it. A file is never renamed or written over (a clash goes into `Game N`),
and a game that does not check out is refused with nothing left behind. An added game is put on a copy of the first game's card, so what lies outside the game itself is the first game's.
