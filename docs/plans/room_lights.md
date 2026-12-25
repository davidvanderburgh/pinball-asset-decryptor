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

## Another maker

`core/room_lights.offered` asks for `plugins/<maker>/room_lights.py`. Such an adapter needs `load`, `save`, `refusal`
and `knows_jackpots`, a runtime that includes `room_lights.h` and calls `rl_game`, `rl_multiball`, `rl_shot`, `rl_over`
and `rl_tick`, and a build that writes `cfg_lines`. Spike 3 has the runtime already (`mode64.so`) and is held back by
`refusal` until the jackpot signal is measured there.

## Things worth knowing

- A segment effect stops a running WLED playlist, so a light that was running one gets its preset again at the end.
- Home Assistant answers 200 to any webhook id. Test can say that Home Assistant is there, not that the automation is.
- A jackpot during a jackpot's flash is part of it, so a light never flashes more than twice a second.
- A power cut during a game leaves the lights as they were at that moment.
