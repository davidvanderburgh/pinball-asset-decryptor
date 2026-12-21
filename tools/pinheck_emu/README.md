# pinHeck game-CPU emulator (PAD-320, work in progress)

Spooky's DMD games (America's Most Haunted, Rob Zombie's Spookshow
International, Domino's Spectacular Pinball Adventure, Jetsons) run on Ben
Heck's **pinHeck System**: a PIC32MX795F512L runs the game from
`<GAME>_Vnnn.PRG`, and a Parallax Propeller does the DMD and sound from
`PRP_Vnnn.BIN` and the SD card. This tool runs the PRG unmodified on
Unicorn and stands in for the Propeller at the packet level.
Plan and findings: `docs/plans/spooky-pinheck-emulator.md`.

**To play**: the Emulate tab (Spooky Pinball) - pick `Jetsons_Code.zip`,
`DOM_v6.zip` or `rzupdate_V26.zip` (or a game's PRG) and Start; the game
opens in its own window: the DMD, Coin / Start / flippers / Launch or
Plunge / Drain / Tilt and the service buttons (keys 5, 1, Z, /, Enter,
Space, D, T, M, E), every playfield switch (click a hit, right-click to hold),
the lamps, the lighting and flashers, the start lamp, the cabinet lights,
the servos, the scores, the coils firing, the sound (following the app's
Volume / Mute), Pause and Power cycle. Or run the window directly:

```
python tools/pinheck_emu/window.py <update.zip | GAME_Vnnn.PRG> [--mute]
```

Domino's and Rob Zombie ask for a restart on their very first boot (a blank
EEPROM looks like a fresh update): press Power cycle. Their EEPROMs and the
unpacked zip live under `%LOCALAPPDATA%\PinballAssetDecryptor\pinheck`.

Custom modes (PAD-1422): `--prg <modes PRG>` runs a program PAD built (the
Modes tab's Try it) on the update's own card; the runtime and its hooks are in
`tools/spooky_emu/modes/pinheck`, and `prove.py` there runs a modes update
headless and prints what the modes did.

Headless, for tests and reverse engineering:

```
python -m tools.pinheck_emu.run <GAME_Vnnn.PRG> [seconds] --nvram <dir> --sheet <png> [--quiet]
```

prints every packet the game sends the Propeller and the game's serial
monitor; `--sheet` saves one frame of every video played, `--frames`
the screen every N seconds, `--sound-log` what started and how loud (mixed,
never played); `--closed` / `--tap` hold switches and press buttons.

| file | what |
|---|---|
| `pic32.py` | the game CPU on Unicorn: flash/RAM/SFRs, GPIO, UART, timers, interrupts (through an EPC trampoline), I2C1, CP0 Count, the idle skip |
| `proplink.py` | the PIC <-> Propeller link: framing, the sync handshake, the Propeller-side EEPROM |
| `i2c.py` | the PIC-side I2C chips: 24LC256-style EEPROM (0x50), DS1307-style RTC (0x68) |
| `board.py` | switches (cabinet shift register, 8x8 matrix), the balls (trough, shooter lane, play, drain on the game's coils), the lamps, and the other outputs (PAD-2244): the 16 GI strings, the start button lamp, cabinet RGB (the board's WS2801 and the external chain) and servos 0-4 as pulse widths and positions |
| `games.py` | per game: coil names (from each game's SOLENOID TEST), trough, shooter, launch |
| `av.py` | the Propeller's picture: videos from the card, text, scores; a lock so the window can read it from its own thread |
| `propgfx.py` | Jetsons' A/V firmware's display loop (PRP_V002), ported from its code: videos by slot, the text map in the card's .FNT fonts, scores, status line, layouts, the boot title |
| `tinyfont.py` | a 3x5 font for Domino's text (its .FNT fonts are not decoded yet) |
| `audio.py` | the Propeller's sound: a mixer of the card's wavs |
| `machine.py` | a game in real time on a thread, for the window |
| `window.py`, `page/` | the game window (the rig windows' web host, tools/spike2_emu/pfweb.py) |
| `run.py` | headless runs |

Status (2026-10-02): Jetsons V004, Domino's V006 and Rob Zombie V26 boot,
run attract and play - coins, Start, the ball served by the game's own
coils, launched, scored, drained and re-served - at real time with sound.
Jetsons' picture (2026-12-21, PAD-2242) is its Propeller firmware's own
drawing, ported from PRP_V002's code: scores, ball, credits, the attract
pages, the service menu, match and game over are all on the 128x64 DMD.
Checked frame by frame against PinMAME, 93-95% of frames match to the pixel
within 4 frames; the rest are frames caught mid-change. Domino's and Rob
Zombie are still approximate, from watching the games: text positions,
font and scores (listed beside the DMD, not drawn on it). America's Most Haunted cannot run: its update holds
no game program. See docs/plans/spooky-pinheck-emulator.md.

Tests: `tests/test_pinheck_emu.py` (synthetic, no game files) and
`tests/test_webui_emulate_spooky.py`.
