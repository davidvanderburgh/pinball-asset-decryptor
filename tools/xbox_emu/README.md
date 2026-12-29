# Save states for the PC-program rigs (PAD-2523)

Barrels of Fun, Spooky (Godot, Unity and proc games), American Pinball, Dutch
Pinball, Pinball Brothers (both rigs) and Pedretti. One set of scripts for all
of them; `boxrigs.sh` is the table of what differs (folders, name, sound).

A game is saved with [criu](https://criu.org), which writes a process tree to
files and brings it back. It can only do that to processes that hold nothing
from outside: no graphics card, no sound server, no window of the desktop. So
with `PAD_SAVES=1` a rig's own `run_game.sh` runs inside a container, the
**box**, and the picture and the sound come out of it through files:

- **Picture:** the box has its own Xvfb, drawn by the processor (llvmpipe). Its
  framebuffer is a file, which `boxview.py` shows in a window outside and
  whose keys it sends back.
- **Sound:** the game plays into `$BOX/audio.fifo`; `pbio_emu/pbioaudio.py`
  outside reads it and plays it at the app's Volume and Mute.
- **Everything else** (`status.sh`, `ctl.sh`, `sw.sh`, `shot.sh`) goes into the
  box by itself (`box_hook`), which needs root. The stop scripts end the box
  from outside (`box_kill`).

| File | Does |
|---|---|
| `box.sh` | starts a rig's `run_game.sh` in a new box |
| `boxinit.sh` | the first process inside the box |
| `boxsave.sh <rig> <slot> [name]` | saves the running game; it plays on |
| `boxload.sh <rig>[,<rig>] <title/slot>` | loads a save in place of the running game, or with none running |
| `boxslots.sh <rig>[,<rig>] list\|label\|delete` | the list of saves |
| `boxlib.sh`, `boxrigs.sh`, `boxtool.py` | shared parts |
| `criufix.c` | preloaded into criu, which asks every socket for two options newer kernels refuse on some; `build.sh` builds the `.so` |

`$BOX` is `<rig root>/box<slot>`. A save is
`<rig root>/saves/<title>/<slot>/`: the frozen processes and the files the game
had written, packed with zstd, and links to the unpacked game, which is not
copied. A save loads only on the rig slot it was made on, with the same
unpacked game, and only while PAD's Linux programs are the ones it was made
with.

Not here: **JJP**. Its game's copy protection traces the game from a child
process, and Linux allows one tracer, so criu can't attach. Tried on a running
Guns N' Roses 3.03 (PAD-2626): `criu dump` stops at its first step with
"Unable to interrupt task: Operation not permitted", 23 of the game's 24
threads already have a tracer, and the game plays on. That rules out starting
from the last boot (below) too.

## Starting from the last boot (PAD-2591)

With `PAD_WARM=1` next to `PAD_SAVES=1`, a start keeps its boot in
`<rig root>/saves/.boot<slot>/` once the game has settled and nobody has
pressed anything. The next start of the same game loads it when the edit
allows it. `boxwarm.py` does the work, `core/box_warm.py` and
`core/warm_start.py` hold the rules:

- **Media the boot never opened** (pictures, sounds, videos) may differ. The
  new files are linked in; a Godot pack's new entries are written into the
  saved memory's file table.
- **Tales of the Arabian Nights' sound bank** may differ in sounds that keep
  their length (`core/criu_swap.py`).
- **Anything else that differs boots:** the program, a file the boot read, a
  setting, an option, these scripts. Audit counters don't count.
- **The start log says which:** `Starting from the saved boot: ...` or
  `Booting: ...`.
- **Predator is left out.** It boots quicker than its save loads.

A load that fails falls back to a normal boot.
