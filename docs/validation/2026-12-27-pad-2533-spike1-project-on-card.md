# PAD-2533: the project on a Spike 1 card (2026-12-27)

Write puts the project in the Spike 1 card it builds, and Extract of that card offers it back. It is the same
`pad_project.zip` every other maker's build carries (`core/project_carrier.py`), in the top folder of the partition the
game is on (`plugins/stern/spike1_carry.py`). 16 MB of the partition stay free beside it.

## A card with modes can be written again

A Spike 1 game program has room for PAD's modes once. PAD now adds a record to the end of the program with the few
words it changed (`plugins/stern/spike1_undo.py`), so the next Write takes the earlier modes out first. A card an older
PAD put modes on has no such record: a Write with modes says to pick the original card.

## On real cards

Every built card: `e2fsck -fn` exit 0 on each partition, and the game's index file matches.

| Card | What was done | Result |
| --- | --- | --- |
| Game of Thrones LE 1.37 | Standard: sound, picture, longer text, setting, video mode, custom modes. Extracted and brought back with another PC's empty mode folder | settings, text, pictures and modes back |
| same | written again from the built card, with one more long text | same program size, both texts in it |
| same | modes removed, written again | the game program is the one from before the modes, byte for byte |
| same | Full, brought back over a fresh extract, 19140 files compared | only PAD's own two bookkeeping files and three mode files differ (same values, other spacing) |
| WWE LE | 50 MB free, 73 MB project | Full, then Standard, did not fit; the log says so; the build is good without it |
| WWE LE | written again with a 3 MB project, then with Minimum | it goes on, then comes off |
| Transformers The Pin 1.0.18 (the early card) | Standard with custom modes, extracted, brought back, written again | the same game program both times |

The edited sound comes back quieter at Standard (0.29 times, with no other difference): Write matches a replacement's
loudness to the sound it replaces, and Standard reads it from the card. Full brings the project's own file back.

## In the emulator

The twice-written Game of Thrones and Transformers cards were booted from their card images, with the project on them.
Both reported "2 custom modes ready in the game program", took coins, started a game and played ball 1. Transformers
later shows an IO error about node board 01; the stock card does the same in the emulator.

## Found on the way

Spike 1 cards are ext3, Transformers' ext2. The shared writer's quick way on Windows needs ext4 and failed on them. It
now writes every byte itself on such a card (`ext4_grow._has_extents`).

## Not proven

No machine was used.
