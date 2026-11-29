# PAD-1695: video modes on the other Chicago Gaming remakes

PAD-1676 put a project's video mode (dots style) inside Medieval Madness and refused the other remakes by name. This
ticket maps Attack From Mars, Monster Bash and Cactus Canyon, so the CGC Write builds `pad_video_modes.so` for every
remake it can extract. The runtime is `plugins/cgc/vm_cgc_runtime.h`; each title's row is `plugins/cgc/video_modes.py`
TITLES. Pulp Fiction (SDL/GLES, no DMD) is not a remake this covers.

## What starts a video mode

Medieval Madness has its own video mode, and ours takes its place (PAD-1676). The other three have none to take over:
Attack From Mars's SAUCER ATTACK is a random scoop award played on the spot, Monster Bash and Cactus Canyon have no
video mode at all. So on those three every third ball a player puts in the title's hold starts one (counted a player,
from the game's start; `VMC_LIGHT_EVERY 3`): the game holds the ball, ours plays with the game frozen, pays the player,
and the game goes on and kicks the ball out by its own rules.

| Title | Program | Hold (switch, coil) | Score | Players | Player up |
|---|---|---|---|---|---|
| Medieval Madness 3.0 | emumm (6809, WPC-95) | its own video mode lit (0x02CB bit 0x08), LEFT POPPER | 0x16A0, 5 bytes, 6 apart | 0x170D | 0x03B2 |
| Attack From Mars 1.0 | emumm | LEFT POPPER (36, coil 3) | 0x16A0, 6 bytes, 7 apart | 0x1711 | 0x03B5 |
| Monster Bash 1.03 | emumm | RIGHT POPPER (36, coil 16) | 0x16A0, 5 bytes, 6 apart | 0x1715 | 0x03B2 |
| Cactus Canyon 1.13 | pin (CGC's own C engine) | SALOON POPPER (42, coil 8) | `NVP_get_scores` | `nvram_read(0x44)` | `sys+0x11f` |

## How each was read off the rig

The 6809 titles: `ramdump.so` (tools/cgc_emu) preloaded beside the game; a fresh-FRAM two-player game, tilted through
four turns, the 6809's RAM dumped at each. Players is the byte 0 in attract and 2 at every turn; player up the one byte
reading 1, 2, 1, 2; the scores the BCD runs that grow with slingshot hits on player 1 and stay zero for player 2, and
the spacing from player 2's own first points. Two corrections to PAD-1676 came out of it:

- **The scores are 6 bytes apart** (Attack From Mars 7, its scores 6 bytes long), not 5: PAD-1676 paid players 2-4 into
  the wrong bytes.
- **Medieval Madness's player up is 0x03B2** (Monster Bash's too), not 0x1166: 0x1166 read 1 on player 2's turn, so
  player 2's video mode paid player 1. The proof's last check (player 2's play, paid to player 2, player 1 unchanged)
  found it.

Cactus Canyon (`pin`, no 6809) is read through its own functions by name: `z5_sw_get` and its WPC switch map
`z5_sw_wms_to_cgc_map`, `nvram_read`, `NVP_get_scores`, and its `sys` state (+0x4e flippers on, +0x11c tilt, +0x11d
game over, +0x11f player up). It is paused by swapping two of `z5_gameloop`'s hooks (game_gameloop and
game_gameloop_post_sleep): the game's tasks stand still while its 1 ms IRQ still times every coil; its flippers go
off with its own `sys_flippers_off`. Its 256 x 64 panel shows each of our 128 x 32 dots as the 2 x 2 lamps it covers.
Its start script is `service.sh` (no `launch.sh`), and its Action button is Start (there is no launch button).

**Its lockup watchdog.** `sys_exec` (the task loop) zeroes `sys+0x112` every pass; `sys_irq_handler` adds one every
8 ms and at 128 (about a second) calls `fatal(0x8074)`, ER_EXEC_LOCKUP_DETECTED_BY_IRQ. A play holds `sys_exec` still,
so every play longer than a second tripped it and the game was gone soon after (the first proof's tilt to player 2
found nothing answering). The paused hook now zeroes it as `sys_exec` would. Proven: a 95 s play, then a tilt, a drain
and player 2 served, with no FATAL in the game's output (there was one before).

## The proof

`scripts/proof_pad1695_rig.py <runs> <lib> <afm|mb|cc|mm> [--slot N]` (hidden, muted), with the library built as the
CGC Write builds it (`scripts/pad1695_build_lib.py`) and Night Harbour's recordings from `scripts/pad1676_runs.py`:

1. Fresh FRAM, the library preloaded as the card's start script preloads it, a two-player game.
2. The win and the loss replayed: at each held step every dot on the LCD against the desk's dots (exact after the
   LCD's RGB565), the END line against the desk's, the score paid, the coils still while it plays.
3. The game's own way in for player 2: player 1 tilted away, the ball put in the hold three times (kicked out the first
   two), the third starts the play with nothing pressed but Action; it pays player 2 and the game kicks the ball out.

## Results (2026-11-29, the libraries built from this branch)

Every title: the win and the loss replayed with all 15 held steps' 4096 dots exact against the desk, END lines (steps,
hash, outcome, score) equal to the desk's, 3,688,500 and 500,000 paid to player 1, no coil pulse while either played.

| Title | Player 2's own way in | Paid to player 2 (player 1 unchanged at 4,188,500) | Ball out of the hold after |
|---|---|---|---|
| Medieval Madness | start now (its own video mode is PAD-1676's proof) | 500,000: 0 -> 500,000 | (no hold) |
| Attack From Mars | third ball in the LEFT POPPER (the first two kicked out) | 500,000: 15,030 of its own -> 515,030 | 1 s |
| Monster Bash | third ball in the RIGHT POPPER | 500,000: 515,000 of its own -> 1,015,000 | 4 s |
| Cactus Canyon | third ball in the SALOON POPPER, Start pressed three times while it played | 500,000: 320,000 -> 820,000; still 2 players | 1 s |

Attack From Mars logged one pulse of coil 27 (past the ROM's named coils) as player 2's play began, none in either
replay. Cactus Canyon's run logged no FATAL. Before these fixes the same proof found Medieval Madness paying player 2's
play to player 1, Cactus Canyon gone after its first play (the watchdog) and, once that was fixed, 2 players become 3
from the Start presses.
