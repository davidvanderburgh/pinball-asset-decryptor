# PAD-2517: parity table round three

`docs/guide/parity.md` is made by `scripts/parity.py`. This round made it say what the code does, and ran the two emulator proofs that were still owed.

## What changed in the table

- Ports that have shipped are ticked. A test reads the merged tickets from git and fails if a shipped one is still listed in `PORTS`.
- JJP, American Pinball and Dutch Pinball no longer show the modes row as partly there.
- Cells that can never apply give their reason, and six missing rows were added.
- Gate markers that gave a false reason were corrected.

## Points that needed no change

- PAD-2372 had already merged.
- The wrong American Pinball and Dutch Pinball video mode message was already fixed by PAD-2492.
- JJP fast multi-boot is a tick, not "can't apply": PAD-2454 shipped it.

## Cells left blank on purpose

- Spike 1 network rows: the card carries Wi-Fi and DHCP parts, so "can't" would be wrong, and nothing has been built.
- Pedretti network rows: Arabian Nights joins Wi-Fi by its own menu and has the score feed (PAD-2736). Funhouse 2.0: no network found.
- Build for a bigger SD card on Chicago Gaming, Spooky and Spike 1: not proven either way.

PAD-2508 and PAD-2509 merged first, so full frame clips and bigger SD cards are ticked on Spike 3 too, each with one row and no `PORTS` entry.

## Emulator proofs

All runs were hidden and muted. The mode, "Pack Proof", was made in one project, exported, and imported into another before it was played.

A changed option (PAD-2370) and a received mode (PAD-2363), one game per maker:

| Game | Changed option | Received mode |
|---|---|---|
| Spooky, Looney Tunes 2025.10.08 | saved and used | started by its switch |
| Pinball Brothers, Queen 2.1G | saved and used | started by its switch |
| Barrels of Fun, Labyrinth 2026.01.30 | saved and used | started by its switch |
| American Pinball, Houdini 21.10.25 | saved and used | started by its switch |
| Dutch Pinball, The Big Lebowski 1.15 | saved and used | started by its switch |

A received mode only:

| Game | Result |
|---|---|
| JJP, Guns N' Roses 3.03 | played, name on screen |
| Chicago Gaming, Medieval Madness 3.0 | started and ended in the log. The picture caught the game's own screen, not the mode's |
| Spike 1, KISS LE 1.41 | started by its switch, scored a shot, ended on time (log) |
| Spike 2, Godzilla Pro 1.17 | started by the Start trigger, name on screen, ended on time |
| Spike 3, Fallout LE 0.83 | started by the Start trigger, ended on time (log, no picture) |

- Chicago Gaming and Spike 1 modes play the game's own sounds only, so their received mode has no sound file of its own.
- Fallout's port cannot hold the game's own modes off, so the mode gives way to them. The log says so.
- Pedretti did not run: its emulator (PAD-2510) was not on this branch when the proofs ran. Its received mode only went through the checker.

## Run them again

- Spooky, Pinball Brothers, Barrels of Fun, American, Dutch: `scripts/proof_pad2517_stage.py`, then `scripts/proof_pad2517.sh`.
- JJP, Chicago Gaming, Spike 1: `scripts/proof_pad2517_stage.py`, then `scripts/proof_pad2517_more.sh`.
- Spike 2, Spike 3: `scripts/proof_pad2517_stern.py`, then `scripts/proof_pad2517_stern.sh`. Spike 3 needs the card's key file.
