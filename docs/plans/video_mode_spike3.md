# PAD-1673: video modes on Spike 3

Epic: video mode maker (plan and umbrella PAD-1654, `video_mode_maker.md`). The same engine as Spike 2's (PAD-1657),
in `mode64.so`, with a drawing backend for Spike 3's display, the input block and the screen game state, and the
pictures under `/games/pad/padmode`. Spike 2's road is `video_mode_spike2_drawing.md` (PAD-1655) and
`pad1660_video_mode_in_a_game.md` (PAD-1660); Spike 3's mode plumbing is `spike3_modes.md`.

## Stage 1: moving pictures on Spike 3's glass

### The route: draw at the game's own `drmModePageFlip`

Spike 2 draws at the game's `eglSwapBuffers`. **A Spike 3 game never calls it.** Its display server (Godot 4 under
Stern's glWindow, `tools/spike3_emu/s3egl.c`) runs EGL on the GBM platform with no window surface: it renders each
frame into a GBM buffer it wraps as an EGL image, `glFinish`es, and shows the buffer with `drmModePageFlip`. Every
Spike 3 build in the library imports exactly the same presentation calls through its own program (read off each
program's dynamic symbols, 2026-11-28):

| | Fallout LE 0.81 / 0.82 | Pokemon LE 0.82, Pro 0.87 | Star Wars 2025 LE 0.96, Pro 0.84 | Star Wars ELG 1.10 | Transformers LE 0.96 | more than a port file. The lines are found (`s3port.py screen-game` writes them); its flippers drop (the short rule clear) and its Action is hidden and counted. With every edge logged (`value switch_edge_log`): about a second into its game its right flipper button (switch 55, node 8 input 24, I/O group 7, polarity word 0x0003) takes an edge to level 0 that no rig press made, and the runtime's pressed-level rule (polarity bit 2: pressed at 0) reads that as held from then on; the screen game takes it mid-press, and no left flipper or Start edge reaches the edge point while it lasts, though the board reports both presses (node 8's switch words). The other builds' flipper buttons are group 7 too and pass, ELG with a flipper really held across the start passes, and no shared descriptor is found. Whether that edge is the emulator's or Transformers' own start-of-game code needs Transformers traced | not yet |
|---|---|---|---|---|---|---|
| `drmModeAddFB`, `drmModePageFlip`, `drmModeSetCrtc`, `drmModeRmFB` | yes | yes | yes | yes | yes | yes |
| `gbm_bo_create`, `gbm_bo_get_fd`, `gbm_bo_get_handle` ... | yes | yes | yes | yes | yes | yes |
| GL by name | `glBindFramebuffer`, `glFinish` (the rest through `eglGetProcAddress`) | the same | the same | the same | the same | the same |
| `eglSwapBuffers` | no | no | no | no | no | no |

So the route is as generic as Spike 2's: `gfx_import_slot("drmModePageFlip")` (the program's own `R_AARCH64_JUMP_SLOT`),
re-pointed the first time a mode loads a set, no `site` line in any port. In the wrapper (`flip_wrap`,
pad_mode_runtime.c "Spike 3's route"), on the thread that flips:

1. Only the main screen is drawn on: the crtc whose buffers are the largest (Fallout flips a second, smaller one).
2. With nothing to draw and nothing to upload it calls on at once. With no GL context current on that thread it
   draws nothing (logged once) and calls on.
3. The buffer the flip shows is read back from its fb (`drmModeGetFB`: size, pitch, depth, GEM handle), exported
   (`drmPrimeHandleToFD`) and imported as an EGL image of ours (`EGL_LINUX_DMA_BUF_EXT`, XRGB8888), bound to a texture
   of ours (`glEGLImageTargetTexture2DOES`) behind a framebuffer of ours. Once per buffer: the game keeps three for
   good (fb 101..103 on Star Wars ELG); we keep up to six.
4. `gfx_frame` draws the newest list into it exactly as on Spike 2 (the same state saved and put back, and the read
   framebuffer as well: a GLES 3 game may bind draw and read apart), then `glFinish`, then the real flip.
5. **Upside down.** Scanout reads a buffer's row 0 first (the glass's top) while GL draws row 0 at a framebuffer's
   bottom, so the stage goes in flipped (`gfx_flip_y`); the frames show it the right way up.
6. When nothing is drawn any more (the mode ended), our images, textures and framebuffers are let go: a game buffer
   is never held by us.

The GL calls the game does not export by name (it loads them through `eglGetProcAddress`) are asked of EGL the same
way (`gx_sym`). libdrm's two are looked up in the game's own scope (`dlsym(RTLD_DEFAULT)`), so a preloaded display
library answers first, as it does for the game's own calls.

**The stage on 1920 x 1080**: `s = min(1920 / 1360, 1080 / 768) = 1.40625`, the stage 1912.5 x 1080 centred, bars of
3.75 px at the sides filled by the cover's colour when covered (`video_mode_maker.md` section 4).

### The emulator: one bo, one host texture

The rig's GL bridge (`s3gl.c`) gave every texture bound to a bo's EGL image fresh host storage and presented the LAST
one bound: our texture took the bo over, the game drew into a texture nobody showed, and the frames showed only our
quads, smearing (the run-3 frame). On a real GPU both names sample the buffer's memory. Now the first texture bound
to a bo's image is the bo's pixels and any later one is an alias of it (bind, framebuffer attach; deleting the alias
deletes only its own name). `s3kms.c` answers `drmModeGetFB`, `drmModeFreeFB` and `drmPrimeHandleToFD` as libdrm does
(the export is a dup of the bo's memfd, which `pad_s3_bo_by_fd` finds by inode).

### Proof (emulator, 2026-11-28; `tools/spike3_emu/proofs/gfxrun.sh`)

Star Wars ELG 1.10 from the library, Spike 3 rig slot 86, hidden and muted, this branch's runtime with
`gfx_test_mode.c` (PAD-1655's), the placeholder set (shapes, their atlas, a backdrop, a desktop font baked by
`gfx_set.py --ttf`; 4.9 MB): a real game started and its ball plunged, then 20 s loaded with nothing drawn, 40 s of
300 quads (338 with the words) moving over the game, 30 s with the game covered, then the mode's end.

| | |
|---|---|
| arming | `gfx: armed - drmModePageFlip's slot ... now draws our pictures into each frame the game shows` |
| the buffers | `drawing into fb 102 / 103 / 101 (1920x1080, depth 24, pitch 7680)`: one framebuffer each, made once |
| on the glass | the game's own frame (scores, portraits, BALL 1) with the quads over it, the right way up, no trails; covered: the stage's backdrop and quads only; after the end: the game's LAUNCH THE BALL screen, nothing of ours |
| the minute with the quads | 3059 frames to the glass (50.9 a second), 1990 with our pictures, 338 quads a frame, **4 draw calls**, our part of a frame **67 us** on average (4.8 ms worst), a list built in **103 us** on average |
| pictures on GL | 4,871 KB while the mode ran; let go at its end |

Tests: `tests/test_pad1673_spike3_gfx.py` (the section compiled with its 64-bit branch against PAD-1655's fake GL and a
fake libdrm / EGL: nothing looked up before there is something to draw, each buffer imported once with its own size,
pitch and fd, the stage flipped and scaled whole onto 1920 x 1080, every piece of state put back with glFinish before
the flip, a second smaller screen and a flip with no context left alone, everything let go at the end).
`tests/test_pad1655_gfx.py` still passes: Spike 2's object is byte-for-byte what main's sources build.

## Stage 2: the screen game state on Spike 3

PAD-1656's `pm_screen_game` refused on 64-bit ("not on Spike 3 yet"). It now runs there with the same parts:

- **The sites, read off the 64-bit program beside the Spike 2 build's** (Star Wars ELG 1.10; the cross-build pairing
  placed three, the rest by hand, then a finder for every build, below): the framework's all-flippers off / on
  (0x3ea530 / 0x3ea610: the flipper list's +6 flags, Spike 2 0x17d068 / 0x17d13c), the flipper policy's query
  (0x3ea6e0, `bl hook_dispatch` with id 0x40 and the same two-word block: the 64-bit `hook_call` moves only the
  `bl`, so the `tbz` after it stays), the three routines that fire the auto plunger for a waiting ball (0x31b400,
  0x322630, 0x3233f0: flags 12 / 13 then the eject 0x31b130), the device kinds' fire handlers (0x31c5e0, 0x31ca80,
  0x31c0c0, 0x31cf80: the framework's table at 0x689810 holds 32-byte entries where Spike 2's held 16, the same
  kinds sharing the same handlers) and the auto plunger's device halfword (0x7497c0; Spike 2 0x58bab0).
- **The wraps take and return whole registers** (`pm_reg`): they were `unsigned`, which would cut a 64-bit argument
  in half on Spike 3 (the add-a-player and ball-launch wraps were already armed there, unused). Spike 2's code is
  unchanged (`pm_reg` is `unsigned` there).
- **The hider (PAD-1051) at the 64-bit edge point.** The drain (0x3085c0) writes an edge's level into the record and
  loads the descriptor's handler bits right after the point PAD-1322 hooks (`ldrh w28, [x24, #0x2e]`), so a hidden
  press has its handler bits cleared and its level byte left reading released, as on Spike 2; the table of hidden
  switches is Spike 2's, with 64-bit addresses. A shared descriptor is never touched (checked against every record
  the edges have shown). Rewriting the level byte gives no phantom edges: the node reader keeps its own bitmap (the
  drain computes the level from it). `pm_button_hide` (menus) rides the same hider on Spike 3 now.

**Proof** (`tools/spike3_emu/proofs/sgrun.sh` + `sgcheck64.py`, `screen_game_test_mode.c` built `-a a64`, hidden and
muted, Star Wars ELG 1.10, a game with its first ball left in the shooter lane): screen game on (bits 0x17: buttons,
flippers, ball, clock; ELG has no ball search site, as on Spike 2), taps, holds (0.7 s, 1.5 s), 24 alternating flipper
presses and Start mashed, 15 s, off; then the flippers, a plunge with a scoring switch, the ball save waited out and a
drain.

| check | run |
|---|---|
| presses seen in it, once each | left 14, right 14, Start 7 (no phantom edge), 27 alternations |
| the hider | switches 49, 50, 60 taken at their first press, each given back at its first press after |
| the flipper rules (the bridge's node boards) | coils 0 and 5 cleared at sg.on, none fired through 56 flipper presses, armed again at sg.off, fired at the next presses |
| the ball | stayed in the shooter lane 33 s, launched only by the rig's plunge after |
| the control run (no Start in it, one after) | a Start the game hears adds player 2 (its next ball is player 2's) |

## Stage 3: the video mode on a Spike 3 card

- The Spike 3 write already reached a video mode (`code_mode_list` refreshes it; the plan compiles code modes for
  `a64`, and the payload and the install carry `.assets` and `.padgfx`). What it lacked: **buttons.cfg**. A Spike 3
  profile has no button shots, so `buttons_into` never ran and a video mode had no buttons to read; it now writes the
  `input` lines for a 64-bit card with code modes. And **the Action button**: `coop_play.action_button` read only a
  32-bit switch table, so every Spike 3 title came back without one; it reads the 64-bit device table now (Fallout 79,
  Pokemon LE 77 / Pro 75, Star Wars 2025 26 (LOCKDOWN BUTTON), Transformers 29, Walking Dead Remastered 69).
- **A title with no Action button** (Star Wars ELG; on Spike 2 The Beatles, Jurassic Park, Iron Maiden) plays Action on
  Start (`vm_runtime.h vmr_buttons`; the begin line says so). The screen game hides Start from the game, so a press
  adds no player.
- Try it on a Spike 3 card stages it as the Write does (`_tryit_prepare_s3`): the run below used those very steps.

## Stage 4: the worked example on Star Wars ELG, against the app

`scripts/proof_pad1673_rig.py` (stage / app / pairs) and `tools/spike3_emu/proofs/vmrun3.sh`: Night Harbour (original
placeholder art, sounds and clips) and its two recordings from PAD-1660's maker (the engine's bot to a win, nothing
pressed to a loss); the card's files staged as Try it stages them (the 64-bit mode.so with the video mode built in,
night_harbour.assets / .padgfx, buttons.cfg, the port, its 7 sounds on the card's sound container, its 3 clips'
scenes); booted on rig slot 89, hidden and muted; a game started with its ball in the shooter lane; each recording
played through the runtime and held at each chosen step for the glass's frame; then a live play on the cabinet's
buttons.

| | native engine | app's player | Spike 3 machine (emulator) |
|---|---|---|---|
| win END | 3141 steps, 01442fa9ef7e2654, won, 33000 | the same | the same |
| loss END | 5723 steps, 242b9c6419f06780, lost, 4000 | the same | the same |
| frames at 11 chosen steps (machine's stage cut from the 1920x1080 glass) | | | 0.56 to 1.61 of 255 apart (the scaling) |
| live play | | | 32 presses (Start as Action), ended by itself, lost; the flippers flipped after |

What the run measured for the budgets (now the Spike 3 column of `video_mode_maker.md` section 5, `budgets.py`
`measured`): our part of a frame 77 to 94 us on average at 151 to 169 quads (6.4 ms worst), a list built in 27 to 35 us,
8 to 13 draw calls, 7,753 KB of pictures on GL for the set, the runtime's largest picture side 4096 (the CM4's V3D 4.2
takes 4096). The card holds the set file raw (the same loader as Spike 2), so its card cost is the set's size. The
V3D keeps pictures in system memory (no carve-out), so 128 MB is kept as a share of what the game leaves.

**The stage on the 1920x1080 glass**: `s = 1.40625` (the height decides), the stage 1912.5 x 1080 with 3.75 px bars,
drawn whole with linear filtering. The editor's cost line names the screen ("shown on its 1920 x 1080 screen at
1.41x").

## Verdict per Spike 3 build

`s3port.py screen-game <program> <port>` reads the screen game's sites off any 64-bit program by the shapes ELG's were
matched by (flippers by their +6 flag bits and loop; the policy's 0x40 query; launch routines as small-framed callers
of the eject that read flag 12 or 13 - the serve state machine, with a 208-byte frame, is the fire handlers' to hold;
the fire handlers from the device kinds table; the device from the halfword the launch routines load), and the drain's
edge point where the port lacks it. It finds the whole set on every build in the library. The drawing route is the
same on all (each imports the same presentation calls).

| build | what it needs | done here |
|---|---|---|
| Star Wars ELG 1.10 | the screen game's lines | yes: proven (stages 2 and 4), 15/15 and the control |
| Star Wars 2025 LE 0.96, Pro 0.84 | the drain's edge point lines (0x593414, 0x2b94d4) and the screen game's | yes: `sgrun.sh` 16/16 each (Action is its LOCKDOWN BUTTON, 26) |
| Walking Dead Remastered LE 0.92 | the screen game's lines | yes: 16/16 |
| Pokemon LE 0.82 | the edge point's lines (0x59e444) and the screen game's | yes: 16/16 |
| Pokemon Pro 0.87 | the edge point's lines (0x708144) and the screen game's | yes: 16/16 |
| Fallout LE 0.82 | the screen game's lines | yes: 15/15; and begun with the ball in play (its auto plunger launches the first ball at once: `SG_TRIGGER=sg.save`), the ball served back after a drain inside its save stayed in the shooter lane all 47 s of it (the auto plunger fires 8 s after a ball arrives otherwise), 15/15 |
| Star Wars 2025 LE 0.98 (PAD-2204) | 0.96's lines, carried | yes: 16/16, the control included once the run dropped a coin first: the game is not on free play (Action is its LOCKDOWN BUTTON, 26) |
| Fallout LE 0.83 (PAD-2204) | 0.82's lines, carried | yes: 15/15 begun with the ball in play (`SG_TRIGGER=sg.save`), the hider took Start, Action and both flippers and gave the flippers back. The control passed 15/15 too: a Start after it added player 2, once the run dropped a coin first. The game is not on free play, so the coins that started the game left no credit for player 2. Without the coin the control failed the same way on 0.82, Star Wars LE 0.98 and Pokemon (PAD-2016) |
| Star Wars 2025 Pro 0.98 (PAD-2204) | the LE 0.98's lines (the same code), carried | yes: 16/16, the control included once the run dropped a coin first (Action is its LOCKDOWN BUTTON, 26) |
| Transformers LE 0.96 | the lines are found (and parked); its flippers drop and its ball is held, but **in this emulator none of its flipper or Start presses reaches the game's switch drain** (the board's rules see them; its right flipper button reads held from the game's start, as if its sense were inverted): the buttons cannot be proven here | not yet |
| Pokemon LE 0.87 | the edge point's lines (0x6f63e4) and the screen game's (PAD-1722) | yes: 16/16, the control 16/16 and a flipper held across the start 16/16 |
| Pokemon LE / Pro 0.88 | the edge point's lines and the screen game's, carried from 0.87 (PAD-2016) | yes: 16/16 each. The control 15/16 on both: a Start mid-ball 1 added no player. Pro 0.87 gives the same 15/16 today, so it is the control's timing, not 0.88 |
| Walking Dead Remastered LE 0.95 | the screen game's lines, carried from 0.92 (PAD-2204) | yes: 16/16. The control 15/16, the same control timing as on Pokemon 0.88 |
| AC/DC Remastered 0.87 | the screen game's lines (PAD-2378) | yes: 15/15. The control 14/15: a Start added its player, and the busy rig ran two Action presses into one |

Where a port gains the edge point for its buttons (Pokemon LE 0.82 and 0.87, both Star Wars 2025), `value switch_edge_shots 0`
keeps its shots on the switch_hit sites the rig proved (the runtime's PAD-645 switch; the buttons hook the edge point
on their own). The edge point also makes their flipper buttons readable for the accessibility flipper hold (PAD-1607),
the same path. Co-op's lines stay commented there (not proven).

Each run is `sgbatch.sh` over `sgrun.sh` (`TITLE=` the title's env file, `BTNS=` the ids `cabinet_buttons.switch_ids`
reads off the program, `ACTION_SW=` its Action switch's name), the checks `sgcheck64.py`'s: every press once, the
hider's takes and give-backs, the flipper rules on the bridge, the ball in the lane, the next ball player 1's.

## Sharper art for the 1920x1080 glass

A picture may name `sharp` (document format 7): the same sheet drawn 1 to 4 times larger (`art.sharp_scale` checks
the layout: both sides by one factor within a pixel, 4096 a side at most). The editor's picture inspector has a
**Sharper art** row (Add / Replace / take out; taking it out leaves the file so an undo finds it).

- The machine build writes a second picture set, `<slug>.sharp.padgfx`, where each such picture is its sharper sheet
  marked with its texel scale in the set file's spare word (16.16); a Spike 3 card takes it under the plain name
  (`set_files(..., arch="a64")`), a Spike 2 card the plain set.
- The runtime keeps each picture's size as the mode names it (`lw`, `lh` = texels / scale) beside its texels, and a
  quad samples the same box from the larger texture: the engine, the app's player and every size in the document are
  unchanged, so what plays is the same (the engine's pack is byte for byte the same with or without it).
- Spike 3's cost check counts a picture with sharper art at its sharper size.

Proof: `tests/test_pad1673_sharp_art.py` (the runtime section compiled: a sheet given at 2x with scale 2 gives every
vertex and texture place of the plain one, its texture uploaded 512x256); on the rig, Night Harbour with the boat's
sharper art drawn at 2x (`proof_pad1673_rig.py stage --sharp`): both recordings end on the native hashes, the 11
frames 0.59 to 1.64 of 255 from the app's, and the pictures on GL 8,905 KB against 7,753 KB, exactly the boat's
1,536 KB sheet for its 384 KB one.

**A button held as the screen game begins** (`PRE=hold`: ELG's right flipper held across sg.on, let go 2 s in): taken
mid-press, its release is the screen game's, every other button counted once, 15/15. Transformers' right flipper button
reads closed even at rest on the rig (`PRE=release` does not change it), and after it is taken none of its left
flipper or Start presses reaches the switch drain: a Transformers emulation question, open.

## Pokemon LE 0.87 (PAD-1722)

Its card left the library (`D:\Pinball\images\Stern\spike3` holds Pokemon LE 0.82 and Pro 0.87 only), but the stock
card PAD-1504 extracted was still in Ubuntu's old Spike 3 store (`/var/lib/pad-s3/store/cards/pokemon_le-0_87_0_spike3-aa6f54dd38`,
program sha1 4ea25811..., the port's). It is copied into the shared store under the same id, and `s3store.py path`
takes a stored card's folder as well as a `.raw` (a card whose image has gone has no fingerprint to look up), so
`CARD=/mnt/wsl/cards/spike3/cards/pokemon_le-0_87_0_spike3-aa6f54dd38` boots it through s3proof / sgrun.

`s3port.py screen-game` read the whole set off 0.87's own program: the drain's edge point at 0x6f63e4 (the same
record offsets as 0.82's), flippers_off / on 0x6583c0 / 0x6584a0, the policy query 0x658570, launch holds 0-2 and the
four fire handlers (0x80d...-0x814...), plunger_device 0x338e232. The buttons read off the program are 0.82's: flippers
23 / 24, Action 77 (ACTION BUTTON), Start 78, service 101. `sgbatch.sh` on slots 6-8 (PAD-Runtime, hidden, muted):
16/16 (every press once, the hider took 23 24 77 78 and gave the flippers back, flipper rules 0 and 5 cleared at
sg.on and armed at sg.off, no flipper fired in it, the ball in the lane until the rig's plunge, the next ball player
1's), the control 16/16 (a Start after sg.off adds player 2), `PRE=hold` 16/16. With the edge point its flipper
buttons are readable for the accessibility flipper hold too; its spoken scores still wait on its own carriers.

## The emulator's rule clear (Fallout, Pokemon Pro, Transformers)

Those three frameworks drop a flipper's rule with a SHORT frame, `41 <coil> <checksum>` (Fallout's wire at its
flippers off: `41 05 ef`, `41 00 f4`, `41 07 ed` to node 8; the helper is 0x9f5aa0 there, 0x97a34c on Pokemon Pro,
0x77170c on Transformers; the other builds clear with a whole rule frame of power 0). The emulated node board
(`s3rules.py`) read only the whole frame, so their flippers stayed armed on the rig though the game had dropped them
(the probe: the flippers' flags went armed + pending to 0, the clear sent). It now takes the short frame as the clear;
`tests/test_spike3_coil_rules.py` sends Fallout's own bytes. A real board was never in doubt: the game's frame is
its own.

## Offered in the app (PAD-1728)

The Modes tab, Write and Try it offer a video mode on exactly the builds above marked proven (`mode_project.py`
`VIDEO_PROVEN_SPIKE3`); before, every Spike 3 card refused one ("Video modes do not play on Spike 3 games yet",
PAD-1672). A Spike 3 port needs the screen game's sites (`VIDEO_SITES_SPIKE3`: the edge point's hider, flippers off /
on, a fire handler, the plunger device; not Spike 2's add a player wrap, which Pokemon and Star Wars 2025 lack and whose
control runs showed Start adds no one) and its rig proof. Transformers LE 0.96 says why it cannot (`VIDEO_CANNOT`); a
new Spike 3 build with the sites but no proof says the app has not yet seen it hold the game in the emulator.

## Still to do

Nothing for Spike 3 but Transformers LE 0.96 (above).
