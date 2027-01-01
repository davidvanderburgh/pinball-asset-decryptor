# Room lights follow the game (PAD-2465)

Smart lights in the room dim at a game's start, pulse in multiball, flash on a jackpot, turn red on a tilt and go back
to how they were at game over. The machine drives them itself, so no computer has to be on.

- **Shared layer:** `core/room_lights.py` has the settings record (`clean`), the two kinds of light (WLED's JSON API, a
  Home Assistant webhook), the looks as JSON, the lines for the machine, the Home Assistant automation, and Test / Try
  from the computer. Nothing in it is Stern's.
- **Spike 2 adapter:** `plugins/stern/room_lights.py` keeps the settings in the project (never in a shared project:
  addresses and webhook ids are private), finds how the game tells a jackpot, and says why a card cannot have it.
- **The machine:** `tools/spike2_emu/modes/sdk/room_lights.h`, driven by `lights_tick` in `pad_mode_runtime.c`. The
  lines are in MODE_SDK.md, "Room lights".
- **The page:** `webui/tabs/network_lights.py`, `static/js/tabs/room_lights.js`.
- **Tests:** `tests/test_pad2465_room_lights.py`, with `tests/wled_stand_in.py` (a WLED light that behaves like the real
  one; it also runs by itself, for the emulator).

## The other makers (PAD-2529)

Each has `plugins/<maker>/room_lights.py` (`load`, `save`, `wanted`, `refusal`, `moments`, `name`, `goes`; `BY_TITLE`
when the settings are a title's and not the project's). Their lines go in the feed's `scorefeed.cfg`, and `off` there is
the feed's alone. A runtime is told `playing` at a game's start, holds multiball until two balls have been out 500 ms and
drops it 300 ms after one is left, and takes sounds less than 400 ms apart as one jackpot.

| Games | What plays the lights | How it knows a jackpot |
|---|---|---|
| Spike 3 | `room_lights.h` in `mode64.so` | the game's audits, else the words on its screen |
| Jersey Jack, Pinball Brothers | `tools/jjp_emu/jjp_room_lights.h` | the game's own jackpot sounds |
| Chicago Gaming | the same piece, in `cgc_feed.so` | the game's own counts, read from its memory |
| American Pinball, Dutch Pinball, Rick and Morty, Alice Cooper | `padlights_proc.py` | the game's own jackpot sounds |
| Barrels of Fun, Looney Tunes | `pad_lights.gd` | the game's own jackpot sounds |
| Spooky's Unity games | `PadRoom.cs` | the game's own jackpot sounds |

`core/jackpot_sounds.py` picks those sounds out of a game's own files by name: a jackpot being lit, built up or missed is
not one. Monster Bash counts no jackpots, so its lights never flash for one.

Alice's Adventures in Wonderland has them in its rules library (PAD-2755, `plugins/dp/aaiw_feed.h`).

They cannot go on Spooky's three pinHeck games (the board has no network), Pedretti's games (no remote access and no score feed), Spike 1 (no runtime of ours that reaches the network) or a
game run from ROMs.

A new engine is proven against the one story in `tests/test_pad2529_lights_on_machine.py`; on the emulator with
`scripts/proof_pad2529_makers.sh` and `proof_pad2529_cgc.py`.

## Things worth knowing

- A segment effect stops a running WLED playlist, so a light that was running one gets its preset again at the end.
- Home Assistant answers 200 to any webhook id. Test can say that Home Assistant is there, not that the automation is.
- A jackpot during a jackpot's flash is part of it, so a light never flashes more than twice a second.
- A power cut during a game leaves the lights as they were at that moment.

## The drawn room (PAD-2616)

The page draws a room and shows each moment in it, with no real light involved. A game in the emulator drives it.

- **What the light looks like:** `static/js/tabs/room_scene.js` (the picture) and `room_light.js` (the page's part).
- **How the game says it:** `room` on a line by itself in `scorefeed.cfg` makes every engine log `room: ready`, then
  `room: playing`, `multiball on`, `multiball off`, `jackpot`, `tilt` and `over`, where it would tell a light. Only an
  emulator run gets the line: `tools/spike2_emu/rig_room.sh` adds it to the run's own copy. A written card never has it.
- **How the app hears it:** `rig_room.sh` marks which log a run writes, and `room_follow.py` (each rig's `roomwatch.sh`)
  passes the lines on. `webui/tabs/network_room.py` looks after it while the page is on screen.
- **A stock start** runs none of PAD's code, so the room says it can't follow it and offers a start that can.
- **Tests:** `tests/test_pad2616_room.py`. Proofs: `scripts/proof_pad2616_app.py` (the page's own button, Stern),
  `scripts/proof_pad2616_follow.py` (what the room heard against what a stand-in light was told).
