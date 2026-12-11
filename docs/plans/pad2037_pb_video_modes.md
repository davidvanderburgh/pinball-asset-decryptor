# PAD-2037: video modes on Pinball Brothers games

Split out of PAD-2032 (Pinball Brothers custom modes). Spooky (PAD-1675) and JJP (PAD-1674) are the models: the video
mode's document lives in the title's mode folder beside the `.mode` that starts it, and goes on in the same update.

## The shape

- **Made on the Modes tab.** *New video mode* writes the document (`<title>/<slug>/video_mode.json`) and a `.mode`
  whose `video_mode` names it, started at one of the title's ball holders (Queen's VUKs, Predator's scoop, ...), and
  opens it in the Video modes editor (`webui/tabs/vmodes.py` `use_pb`). The editor works on the title's mode folder,
  so it needs no project (`rail_needs`), as it now does for JJP and Spooky too.
- **Built** by `plugins/pb/video_modes.py` `build_mode`: the app's player compiles it for the title (1920x1080, the
  cabinet's own buttons), into `<slug>.vmcfg` (`by mode`, `start 0`: no flipper start of its own), `.vmpack` and the
  raw sheets. The custom modes' Check builds it; `mkpbmodes.py` copies the files beside `padmodes.cfg` and writes
  `vmode <slug>` and, for a start switch that is a hole with a kick coil, `vkick <switch> <coil>`.
- **Played** on the game's own screen program (vidprog, SDL2) by `tools/padvm/padvm_pbio.so`, the runtime the custom
  modes already use. `load_cfg` loads the game's stand-alone video mode if there is one, else the first `by mode` one;
  a mode starting loads its own by name (`load_slug`) and the play goes back to the default after it.
- **The ball.** While a play holds the ball, an I/O board game's coil pulses and starts are held back (the game would
  kick the ball out of the hole at once); on FAST (Predator) only the kick driver is. When the play ends (won, lost,
  the ball left, a tilt) the mode fires the kick coil itself if the ball is still there (`pm_vkick`). The rules see
  the play's outcome: won pays `complete_points`, as a completed mode does.

## Proof

`tools/pb_modes/proof_pb_video_modes.py` builds Win It (left VUK, won) and Lose It (right VUK, lost) through the app's
Check and update writer; `proof_pb_video_modes.sh` runs Queen on the I/O board rig, hidden and muted: each play draws
on vidprog at 1920x1080, ends won or lost, pays, kicks the ball out, and the game plays on; the ball leaving a VUK and
a tilt each end a play. Predator was run the same way at its scoop, and a stand-alone video mode beside the two
mode-started ones played before and after them (the default reloaded).

The rig's board models were wrong for this and are fixed: Queen's right VUK is kicked by coil 10 (not 5), and
Predator's FAST rig now kicks a ball out of the scoop on driver 22.
