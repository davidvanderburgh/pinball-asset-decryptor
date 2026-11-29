# PAD-1676: video modes on Chicago Gaming's remakes (dots)

Epic: video mode maker (plan and umbrella PAD-1654, `video_mode_maker.md`). Built on PAD-1660 (a video mode inside a real
game on Spike 2), PAD-1657 (the engine), PAD-1658 (packing) and PAD-877 (CGC code mods). The design and "what a full mode
maker on CGC would take beyond this" are in `video_mode_maker.md`, section 4, "Dot-matrix screens" and "Chicago Gaming's
remakes (PAD-1676)"; this file is the ticket's findings and proof.

## What was built

- `core/video_mode/engine/vm_dots.c` / `vm_dots.h` / `vm_dots_tables.h` (`gen_dots.py`): the dots renderer, compiled
  into the WebAssembly (`vmw_dots*`), vmrun (`--dots SET --dots-at N,... --dots-out PREFIX --band TOP --band-phase P:TOP`,
  "DOTS n fnv" and "W n cx cy line_h text" lines) and `vm_run.mjs` (the same options), and into the CGC runtime.
- The engine keeps this step's word runs (`vm_wordrun`, beside the list, never hashed): every golden hash is unchanged.
- `core/video_mode/dots.py`: the band (`stage.dots.band_top`, a phase's `dots_band_top`, new in the schema), the 1/8
  pictures and the set's bytes. The worked example's bands: the stage 300, the chase 428, the boss 200, the charge 400.
- The app: the player's Stage / Dots switch (`vmodes.play_dots`: the set as the machine gets it), the band outlined on
  the stage; the editor's "Dots band" fields (stage and phase) and its Glass overlay following the phase.
- `plugins/cgc/vm_cgc_runtime.h` (the runtime), `plugins/cgc/video_modes.py` (TITLES, the Write's build, `launch.sh`),
  `mods.py` (`.c` under a library's `include/` is #included, not built alone), `pipeline.py` (the build before the diff;
  `modes/` never ships).
- Rig: `tools/cgc_emu/run_game.sh` takes `CGC_PRELOAD` (libraries in front of the shim, as `launch.sh` preloads on the
  card); `tools/cgc_emu/ramdump.c` (a probe: the 6809's memory on request).

Re-proven after merging main (PAD-1668 released the shared pays calculator, `vm_pays.h`; the runtime now pays through
it instead of its own sum): the same END lines, 0 of 4096 dots differing at all 15 held steps, each play paying
exactly the points vmrun's `--pays` reports, and the natural trigger as below.

## Findings on the way

1. **CGC's menu freezes the Williams game.** `exec_loop` skips `Exec6809`/`Irq6809` while `sam_dmd_need_override()`
   (= `sam_spi_need_show_errors() || sam_menu_active()`) is true, and draws CGC's overlay; `io()` and sound go on.
   Reimplemented to add "a video mode is playing": the ball hold and dead flippers for nothing.
2. **The flip is `drmModeSetCrtc`** (emumm's `drm_flip`), on three RGB565 dumb buffers: a preloaded library can draw on
   the frame without patching any code. Medieval Madness draws its DMD at x 0-1279, y 150-469, 10 px a dot.
3. **Medieval Madness's RAM** (read on the rig with `ramdump.so`, each proven): player scores 0x16A0 (5 BCD bytes a
   player; 12,345 written there showed on the DMD), players 0x170D (0 in attract), player up 0x03B2 (PAD-1695 read it off four turns; 0x1166, taken here, only looked right on player 1), its own video mode
   lit at 0x02CB bit 3 (set by the 8th F-I-R-E, "FIRE 8 - VIDEO MODE ENABLED", MM's LANE VIDEO default), F-I-R-E
   completions at 0x0954 and 0x1917.
4. **The RAM is the NVRAM.** WPC's 8 KiB RAM is what the FRAM keeps: a video mode left lit when a game was killed is
   still lit next boot, so the game's own trigger fired at the first game start of a later run. The proof starts from
   a fresh FRAM.
5. **A 4:1 band of a 16:9 stage loses the HUD or the action.** The HUD sits along the stage's top and foot; Night
   Harbour's chase is at the foot and its boss near the top. Hence pinned HUD words and the per-phase band.
6. **One translation unit**: the CGC library is the engine, the renderer and the runtime in one C file, so the
   renderer's private names carry `vmd_` (the engine has its own `S` and `put`).
7. **No clips on a dots panel**: a clip card stands 120 steps, as the app's player does for a clip with no file; the
   recordings carry the clip-ended bit, so a replay is the same either way.

## Proof (emulator, PAD-Runtime, slot 4, hidden, muted; `scripts/pad1676_runs.py`, `scripts/pad1676_build_lib.py`,
`scripts/proof_pad1676_rig.py --natural`)

Night Harbour, the worked example (original placeholder art), its two recordings from PAD-1660's script: the engine's bot
to a win and nothing pressed to a loss. `pad_video_modes.so` built from a scratch Medieval Madness 3.0 project by the
Write's own build and compile command against the card's glibc 2.13 (asks for nothing newer than GLIBC_2.7), preloaded
in front of the rig's shim on a fresh FRAM, a game started, each recording replayed and held at each chosen step while
the LCD was read: every one of the 4096 dots at the middle of its cell against the desk's (vmrun) dots for that step.

| | win | loss |
|---|---|---|
| END on the machine | 3141 steps, 01442fa9ef7e2654, won, 33000 | 5723 steps, 242b9c6419f06780, lost, 4000 |
| END on the desk (vmrun) and in the app (WebAssembly) | the same | the same |
| dots on the LCD vs the desk, at each held step | 0 of 4096 differ at all 7 (60 ... 2904) | 0 of 4096 differ at all 8 (60 ... 4959) |
| the app's WebAssembly dots vs the desk's | identical at all 8 chosen steps | identical at all 9 |
| paid into player 1's score (the ROM's BCD), by PAD-1668's calculator | 3,688,500 (0 -> 3,688,500): vmrun's PAYS points | 500,000 (the document's floor; 3,688,500 -> 4,188,500): vmrun's PAYS points |
| coil pulses while it played | 0 | 0 |

**The game's own way in** (`--natural --natural-only`, a fresh FRAM, a one-player game): F-I-R-E spelt eight times lit
the game's own video mode (RAM 0x02CB bit 3 set); nothing started until the ball was dropped in the LEFT POPPER; then
"START (the game's video mode, the ball in its hold)", the game's flag put out, Night Harbour played with nothing
pressed to its loss (5725 steps, lost, 4000), paid 500,000 (the score 140,320 -> 645,320 with the popper's own 5,000),
and once the freeze lifted the game fired the popper's coil (3) and went on.

Found by that run (fixed, then run again): the LEFT POPPER is an opto, and the switch state holds an opto's bit set
while its beam is clear, so a raw read said "a ball is there" all the time and the mode started the moment the game lit
its video mode. The table now says which holds are optos (`hold_opto`).

The app's dots preview: `scripts/shot_pad1676.py` (after_dots.json): the player's Dots view in the chase draws from the
same set and band (428) through the same WebAssembly.
