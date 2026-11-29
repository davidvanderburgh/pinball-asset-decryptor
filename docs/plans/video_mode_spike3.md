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

| | Fallout LE 0.81 / 0.82 | Pokemon LE 0.82, Pro 0.87 | Star Wars 2025 LE 0.96, Pro 0.84 | Star Wars ELG 1.10 | Transformers LE 0.96 | Walking Dead Rem. LE 0.92 |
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

## Still to do (the next stages of this ticket)

1. The screen game state on Spike 3 (PAD-1656's `pm_screen_game`, refused on 64-bit today: "not on Spike 3 yet").
   What Star Wars ELG's Spike 3 port has for it: `ball_launch` (0x31b9b0) and its flags 12 / 13, `coop_add_player`,
   the switch drain's edge point (PAD-1322) for reading the buttons. What it lacks, all present on the Spike 2 port of
   the same build: `flippers_off` / `flippers_on` / `flipper_query_call` (PAD-1406), `launch_hold_0..2` and
   `device_fire_0..2` with `plunger_device` (PAD-1656), `ball_search_delay` / `ball_search_time`. And a hider: Spike
   2's (PAD-1051) rewrites its 32-bit descriptor table; on Spike 3 a hidden switch has to be kept from the drain at the
   edge point (its descriptor's handler bits at +0x2e), and the flipper buttons, whose descriptors carry no handler
   bits (flags 0, PAD-1322), reach the game some other way that has to be found first.
2. The video mode build for a Spike 3 card: `video_mode_build` compiled for a64 in `spike3_modes.plan`, the picture set
   under `/games/pad/padmode`, Try it's staging.
3. Sharper art for the higher-resolution screen; the editor's Spike 3 target and budgets measured here.
4. The worked example to a win and a loss on Star Wars ELG, matching the app's player; the verdict per Spike 3 build.
