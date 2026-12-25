"""Random clips kept in a title's mode folder (PAD-2135): every maker but Stern.

Stern's random clips (:mod:`.stern.clip_variants`, PAD-446) on the makers whose games carry PAD's mode runtime: one of
the game's clips plays one of several at random, the game's own among them, and none of them again until all have
played.  The Video tab keeps the picks in the project (the sidecar's ``video_variants``, as on Stern); the Write turns
each into its slot's own format (:func:`.stern.clip_variants.stage`: its length, the tab's options) and keeps them in
the title's mode folder, so they go to the machine with the title's custom modes, as the score feed does
(:mod:`.mode_feed`)::

    <mode folder>/clips.cfg      a line a clip, TAB-separated: its path in the project, then its files in clips/
    <mode folder>/clips/         the extra clips, converted

A project's path is the end of the game's own path on the machine (``graphics/Attract Mode/Drip_quick.webm`` is
``/jjpe/gen1/Godfather/edata/graphics/...``), so the runtime matches the path the game opens by its end.  The runtimes:
``tools/jjp_emu/padclips.h`` (JJP's ``jjpmodes.c``, Spooky's Unity ``padunity.c``, Pinball Brothers'
``padvm_pbio.c``), ``pad_modes.gd`` (Godot: Looney Tunes and Barrels of Fun), ``padmodes_proc.py``'s ``hook_clips``
(Spooky's P-ROC Rick and Morty) and ``padmodes_dp.py`` (The Big Lebowski)."""
import os
import shutil

CFG_NAME = "clips.cfg"
DIR_NAME = "clips"
#: what the runtimes can play in a clip's place (a clip of the game's, converted to its format)
VIDEO_EXT = (".webm", ".mp4", ".ogv", ".mkv", ".avi", ".mov", ".m4v",
             ".cdmd")                                   # The Big Lebowski's own (PAD-2358)


def cfg_path(mode_dir):
    return os.path.join(mode_dir, CFG_NAME)


def wanted(mode_dir):
    """True when *mode_dir* holds random clips for the machine (so a build with no modes still goes)."""
    return bool(mode_dir) and os.path.isfile(cfg_path(mode_dir))


def is_clip(rel):
    return os.path.splitext(rel)[1].lower() in VIDEO_EXT


def offer(rels, why_none="", slot_why=None):
    """The Video tab's ``video_variants_offer`` for a maker: *why_none* (why none of this project's clips can, or
    ``""``), *slot_why* (rel -> why that one can't, or ``""``)."""
    from .stern.clip_variants import MAX_EXTRA
    if why_none:
        return {"why": why_none, "slots": {}, "max": MAX_EXTRA}
    slots = {}
    for rel in rels:
        if is_clip(rel):
            slots[rel] = (slot_why(rel) if slot_why else "") or ""
    return {"why": "", "slots": slots, "max": MAX_EXTRA}


def _safe(n, k, ext):
    return "clip%03d_%02d%s" % (n, k, ext)


def clear(mode_dir):
    """Take the random clips out of *mode_dir* (the project has none now)."""
    if not mode_dir:
        return
    try:
        os.remove(cfg_path(mode_dir))
    except OSError:
        pass
    shutil.rmtree(os.path.join(mode_dir, DIR_NAME), ignore_errors=True)


def for_card(project):
    """PAD-2482: the project's random clips as a card or update carries them: ``(values, [(rel, path)], lost)``, each
    clip in the form the machine plays it (never the author's own file), under ``Restored files/``."""
    import hashlib
    from .stern import clip_variants as CV
    picks, files, lost = {}, {}, 0
    for rel, srcs in sorted(CV.load(project).items()):
        for src in srcs:
            try:
                got = CV.stage(project, rel, [src], kept=[])[0]
            except (CV.VariantError, OSError, IndexError):
                lost += 1
                continue
            h = hashlib.sha256()
            with open(got, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            to = "Restored files/clip-%s%s" % (h.hexdigest()[:12],
                                               (os.path.splitext(got)[1] or os.path.splitext(rel)[1]).lower())
            files[to] = got
            picks.setdefault(rel, []).append(os.path.join(project, *to.split("/")))
    return {CV.STAGED_KEY: picks}, sorted(files.items()), lost


def sync(project, mode_dir, log=None, cancel=None, can=None, at=None):
    """Make *mode_dir*'s random clips the project's: each slot's extras converted (:func:`.stern.clip_variants.stage`)
    into ``clips/`` and listed in ``clips.cfg``; the files of slots gone taken out.  *can* (rel -> why not, or ``""``)
    leaves out the slots the runtime cannot play; *at* (rel -> the end of the game's own path) names each clip as the
    game does where a project's path is not the end of it already.  Returns the number of clips that play one of several."""
    from .stern import clip_variants as CV
    log = log or (lambda *a, **k: None)
    variants = CV.load(project)
    picks = {}
    for rel, files in sorted(variants.items()):
        why = can(rel) if can else ""
        if why or not is_clip(rel):
            log("Random clips: %s stays one clip - %s" % (rel, why or "it is not a video"), "warning")
            continue
        picks[rel] = files
    if not picks:
        if os.path.exists(cfg_path(mode_dir)) or os.path.isdir(os.path.join(mode_dir, DIR_NAME)):
            clear(mode_dir)
            log("Random clips: none in this project now; taken out of the game's mode folder", "info")
        return 0
    out = os.path.join(mode_dir, DIR_NAME)
    os.makedirs(out, exist_ok=True)
    lines, keep, kept = [], set(), []
    for n, (rel, files) in enumerate(sorted(picks.items()), 1):
        if cancel and cancel():
            return 0
        try:
            made = CV.stage(project, rel, files, log=log, cancel=cancel, kept=kept)
        except CV.VariantError as e:
            log("Random clips: %s stays one clip - %s" % (rel, e), "warning")
            continue
        names = []
        for k, src in enumerate(made, 1):
            name = _safe(n, k, os.path.splitext(src)[1].lower() or os.path.splitext(rel)[1].lower())
            dst = os.path.join(out, name)
            try:
                same = os.path.getsize(dst) == os.path.getsize(src) and os.path.getmtime(dst) >= os.path.getmtime(src)
            except OSError:
                same = False
            if not same:
                shutil.copy2(src, dst)
            names.append(name)
            keep.add(name)
        if names:
            lines.append("\t".join([at(rel) if at else rel] + names))
    for fn in os.listdir(out):
        if fn not in keep:
            try:
                os.remove(os.path.join(out, fn))
            except OSError:
                pass
    if not lines:
        clear(mode_dir)
        return 0
    with open(cfg_path(mode_dir), "w", encoding="utf-8", newline="\n") as f:
        f.write("# PAD-2135: random clips (the Video tab). A line a clip: its path, then its extra clips in clips/\n")
        f.write("\n".join(lines) + "\n")
    if kept:
        log("Random clips: %d clip(s) already converted by an earlier build, reused" % len(kept), "info")
    log("Random clips: %d clip(s) of this game play one of several at random" % len(lines), "success")
    return len(lines)


def files(mode_dir):
    """``[(path in the mode folder, file)]``: what a build copies to the machine with the modes."""
    if not wanted(mode_dir):
        return []
    out = [(CFG_NAME, cfg_path(mode_dir))]
    d = os.path.join(mode_dir, DIR_NAME)
    if os.path.isdir(d):
        out += [(DIR_NAME + "/" + fn, os.path.join(d, fn)) for fn in sorted(os.listdir(d))
                if os.path.isfile(os.path.join(d, fn))]
    return out
