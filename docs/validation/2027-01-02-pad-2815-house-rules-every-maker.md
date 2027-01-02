# House rules on every maker with Remote access (PAD-2815)

PAD-2777 switched a Stern machine between named sets of its own settings. This does the same on Jersey Jack, Pinball
Brothers, Barrels of Fun, Spooky, American Pinball, Dutch Pinball and Chicago Gaming. The sets are shared:
`core/house_rules.py` keeps them on one scale, and each maker's `plugins/<maker>/house_rules.py` says where its games
keep each setting and which values they take (`core/live_settings.py`).

## How a setting is changed

Everywhere but Chicago Gaming: stop the game, write its settings file with only those values changed, start it again.
A Chicago Gaming game keeps its settings in its own memory and writes them over the file, so a small library loaded
with the game (`tools/cgc_emu/cgc_house.c`) makes the change from inside, between games, with no restart. It goes on
the card with Remote access, so a card written before this needs writing or sending once more.

## In the emulator

`scripts/prove_pad2815.py` runs the app's own switch against the real game in its maker's emulator. The one part left
out is the network connection: `scripts/rig_maker.py` runs the same commands on the rig. Family first, then Tournament,
and the values are read back after the game has started again.

| Game | Maker | Family, then Tournament | The game's own menu |
|---|---|---|---|
| Guns N' Roses 3.03 | Jersey Jack | right after a restart | not photographed |
| Alien 4.12 | Pinball Brothers | right after a restart | shows Tournament |
| Dune | Barrels of Fun | right after a restart | shows Tournament |
| Ultraman, Looney Tunes, Scooby-Doo, Beetlejuice | Spooky | right after a restart | shows Tournament |
| Houdini | American Pinball | right after a restart | shows Tournament |
| The Big Lebowski 1.15 | Dutch Pinball | right after a restart | shows Tournament |
| Medieval Madness, Pulp Fiction | Chicago Gaming | right, and the game ran on | not photographed |
| Attack from Mars, Monster Bash, Cactus Canyon | Chicago Gaming | library only: right at once, kept over a restart | not photographed |

Other Chicago Gaming checks: a switch during a played game is refused ("A game is being played on ... Switch when it
is over."). A card without the library says it was written before house rules worked. `scripts/prove_pad2815_card.py`
puts the library on Medieval Madness's real card files: with Remote access alone, next to the other libraries, written
twice, and with everything off again; the file system checks clean each time.

## Read and edited as files only

Labyrinth; Halloween, Evil Dead, Texas Chainsaw Massacre, Rick and Morty; Alien 4.0, Queen, ABBA.

## Not proven

- A whole game played to count its balls on the other makers. The game's own stored value and menu are the proof.
- On the makers that restart, the "a game is being played" refusal is covered by tests, not by a played game.
- Nothing here ran on a real machine.

## Found on the way

The Pulp Fiction emulator lost its settings at every restart: it answered reads of the settings chip wrongly. It keeps
them now.
