"""Stern Spike 2's part of watching a Blocks mode run (PAD-2338): the C of the project's blocks modes with a probe
before each block, for Try it's build alone. The project's own C and what a card gets never have them.

The shared part is :mod:`pinball_decryptor.core.block_watch`; what the probes write is ``sdk/blk_watch.h``, and what
reads it beside the game is ``tools/spike2_emu/modes/blkwatch.py``."""
import glob
import os
import shutil

from . import block_modes as BM

FOLDER = "watched"


def watched_sources(project, codes, base, trial=None, under=FOLDER):
    """``(sources, modes)``: *codes* (``[(slug, path)]``, as Try it compiles them) with each blocks mode's file swapped
    for a watched copy under *base*, and ``{slug: ...}`` as :class:`core.block_watch.Watch` takes them. A mode whose
    blocks cannot be read keeps its own file and is not watched. ``trial`` = ``{slug: program}`` played instead of the
    saved ones (PAD-2665). *under*: where in *base* the copies go."""
    out, modes = [], {}
    root = os.path.join(base, under)
    shutil.rmtree(root, ignore_errors=True)
    for slug, path in codes:
        if BM.is_blocks(project, slug):
            try:
                program = BM.normalize((trial or {}).get(slug) or BM.load(project, slug))
                text = BM.to_c(program, slug, probes=True, timer=BM.shows_timer(project, slug, program))
                paths, names, timers = BM.watch_names(program)
                folder = os.path.join(root, slug)
                os.makedirs(folder)
                for h in glob.glob(os.path.join(glob.escape(os.path.dirname(path)), "*.h")):
                    shutil.copyfile(h, os.path.join(folder, os.path.basename(h)))
                mine = os.path.join(folder, slug + ".c")
                with open(mine, "w", encoding="utf-8", newline="\n") as f:
                    f.write(text)
            except (OSError, ValueError):
                out.append(path)
                continue
            path = mine
            modes[slug] = {"program": program, "paths": paths, "vars": names, "timers": timers}
        out.append(path)
    return out, modes
