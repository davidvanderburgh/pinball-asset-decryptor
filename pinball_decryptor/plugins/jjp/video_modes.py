"""Video modes on a JJP game (PAD-1674, epic PAD-1654).

A video mode is the same document the Stern tab makes (``video_mode.json``, :mod:`...core.video_mode`), kept in the
title's mode folder beside its ``.mode`` files, and played by the same engine, which the JJP runtime carries
(``tools/jjp_emu/jjp_vmode.c``; ``buildmods.sh`` links ``core/video_mode/engine`` into ``jjpmodes.so``):

    <title folder>/<slug>/video_mode.json   the document, its art, sounds and clips (the Video modes editor)
    <title folder>/<n>_<slug>.mode          its settings as a mode of the folder's: what starts it, its title, and
                                            ``video_mode = <slug>`` (the Modes tab's form edits it)

:func:`build` writes, beside them, what the machine reads (carried by ``mkjjpmodes.folder_files`` to an ISO or stick):

    <slug>.vmpack           the compiled pack, compiled as the app's player compiles it for this title (its fonts as
                            baked, seed 1, the cabinet's own button words), so the machine's draw lists are the
                            player's for the same buttons
    <slug>.vmcfg            its pictures, sounds and clips by the engine's numbers, the seed, the third button, the pay
    <slug>.a<N>.png         each picture and font sheet, atlas N (straight alpha: Allegro premultiplies as it loads)
    <slug>.s<N>.wav         each sound the engine cues (48 kHz; a bed baked to keep its loop), <slug>.quiet.wav
    <slug>.v<N>.<ext>       each clip with a file

Nothing is written while the digest of the inputs (``<slug>/jjp/build.json``) is the same.
"""

from __future__ import annotations

import collections
import hashlib
import json
import os
import re
import shutil
import struct
import wave

from . import custom_modes as CM

DOC_FILE = "video_mode.json"
BUILD_VERSION = 3          # 2 (PAD-1715): sounds only rule cards play go on the card; 3 (PAD-1801): wait_banner
STAMP_DIR = "jjp"                 # under the document's folder: the build's own (fonts baked, the stamp)
SEED = 1                          # the app's player plays with seed 1
MACHINE_EXTS = (".vmpack", ".vmcfg")
#: what a ball holder's switch is called on the JJP titles (a VUK, a scoop, a saucer...): New video mode starts it there
HOLDER_WORDS = ("vuk", "scoop", "saucer", "eject", "kickout", "popper", "hole")
#: the cabinet's buttons (MODES.md "Video modes"): both flipper buttons, and the third one each title has
ACTION_SWITCH, START_SWITCH = "dswitch_action_button", "dswitch_start"
_NOT_INPUTS = (STAMP_DIR, "build", "replays")


class VideoModeError(Exception):
    """A video mode that cannot go on the machine, in words for the person."""


# ------------------------------------------------------------------------------------------------ where things are
def doc_dir(label, slug):
    return os.path.join(CM.title_dir(label), slug)


def doc_path(label, slug):
    return os.path.join(doc_dir(label, slug), DOC_FILE)


def video_slugs(label):
    """``[slug]``: the title folder's video modes (a sub-folder holding ``video_mode.json``)."""
    root = CM.title_dir(label)
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    return [n for n in names if not n.startswith(".") and os.path.isfile(os.path.join(root, n, DOC_FILE))]


def mode_file_of(label, slug):
    """The ``.mode`` that plays it (``video_mode = <slug>``), or ""."""
    for fn in CM.mode_files(label):
        if CM.read_mode(label, fn).get("video_mode", "") == slug:
            return fn
    return ""


def _switches(label):
    sw = (CM.load_port(label) or {}).get("switches") or []
    return [s if isinstance(s, str) else (s or {}).get("name", "") for s in sw]


def third_button(label):
    """``(switch, word)``: the cabinet's third button - Action where the title has one, else Start (Wonka, Toy Story 4,
    Dialed In and The Wizard of Oz have only a plunger) - and the word the prompts say for it."""
    return (ACTION_SWITCH, "ACTION") if ACTION_SWITCH in _switches(label) else (START_SWITCH, "START")


def button_words(label):
    """The compiler's button words for this title (:data:`...compiler.START_BUTTON_WORDS` when Start is its third)."""
    from ...core.video_mode import compiler as C
    return {} if third_button(label)[1] == "ACTION" else dict(C.START_BUTTON_WORDS)


def holder_switches(label):
    """The title's ball holders' switches by name, a VUK's first, then a scoop's, a saucer's... (the runtime finds the
    devices themselves at boot, by their class's kick; MODES.md "Video modes")."""
    def rank(s):
        return next(i for i, w in enumerate(HOLDER_WORDS) if w in s), s
    return sorted((s for s in _switches(label) if s.startswith("switch_") and any(w in s for w in HOLDER_WORDS)
                   and "lockup" not in s and "trough" not in s), key=rank)


#: the screens a title's game runs on (its image's own setdisplayconf: the cabinet's monitor picks one; PAD-1674's
#: verdict in docs/plans/video_mode_maker.md): the stage is fitted to each at one scale, centred
SCREENS = ((1920, 1080), (1680, 1050), (1366, 768), (1360, 768))


def screen(w, h, stage_w=1360, stage_h=768):
    """How the stage lands on a ``w`` x ``h`` screen (docs/plans/video_mode_maker.md "The stage on other screens"): one
    scale, centred; the bars each side in screen pixels."""
    k = min(w / float(stage_w), h / float(stage_h))
    bx, by = (w - stage_w * k) / 2.0, (h - stage_h * k) / 2.0
    bars = "none" if bx < 1 and by < 1 else ("%d px left and right" % round(bx) if bx >= 1 else "%d px top and bottom" % round(by))
    return {"w": w, "h": h, "scale": round(k, 4), "bar_x": round(bx, 2), "bar_y": round(by, 2), "bars": bars}


def place(label):
    """What the Video modes editor says about a JJP title: its name, its third button, the screens it may have."""
    p = CM.load_port(label) or {}
    sw, word = third_button(label)
    return {"kind": "jjp", "label": label, "game": CM.display_name(label, p), "button": word, "switch": sw,
            "screens": [screen(w, h) for w, h in SCREENS],
            "holders": holder_switches(label), "can_run": bool(p.get("can_run_modes")),
            # PAD-1674: what a play uses of the game, read off its binary (jjpport.py --video-into): None = not read
            "can_play": (p.get("video") or {}).get("can_play"), "missing": list((p.get("video") or {}).get("missing") or [])}


# ------------------------------------------------------------------------------------------------ a new video mode
def _new_slug(label, title):
    s = re.sub(r"[^a-z0-9]+", "_", (title or "video mode").lower()).strip("_")[:40] or "video_mode"
    if not s[0].isalpha():
        s = "vm_" + s
    base, n = s, 2
    taken = set(video_slugs(label)) | {f[:-5].split("_", 1)[-1] for f in CM.mode_files(label)}
    while s in taken or os.path.exists(doc_dir(label, s)):
        s = "%s_%d" % (base[:40], n)
        n += 1
    return s


def new_video_mode(label, title="My video mode", kind=None, starter=None, look=None):
    """A new video mode on the title: its document (a copy of a starter game when ``starter`` is given, PAD-1670; a
    whole mode of one ready-made phase when ``kind`` is, its placeholder art drawn into the folder) and the ``.mode``
    that plays it. Returns ``(slug, mode file)``."""
    from ...core.video_mode import document as D
    if len(CM.mode_files(label)) >= CM.MAX_MODES:
        raise ValueError("a title takes %d modes; delete one first" % CM.MAX_MODES)
    title = (title or "").strip() or "My video mode"
    slug = _new_slug(label, title)
    md = doc_dir(label, slug)
    os.makedirs(md, exist_ok=True)
    doc_id = slug.replace("_", "-")         # the document's own id takes hyphens; the machine's file names underscores
    if starter:
        from ...core.video_mode import starters as ST
        ST.copy_into(str(starter), md, doc_id, title, look)   # look: its example art (PAD-1757)
    elif kind:
        from ...core.video_mode import kinds as K
        doc, art = K.new_doc(str(kind), doc_id, title)
        K.write_files(md, doc, art)
        D.save(os.path.join(md, DOC_FILE), doc)
    else:
        D.save(os.path.join(md, DOC_FILE), D.new(doc_id, title))
    holders = holder_switches(label)
    start = holders[0] if holders else ((CM.load_port(label) or {}).get("defaults") or {}).get("start", "")
    v = collections.OrderedDict([
        ("name", title), ("title", title.upper()), ("video_mode", slug), ("start", start), ("points", "0"),
        ("seconds", "300"), ("complete", "0"), ("game_modes", "hold")])
    fn = CM._next_file(label, title)
    CM.write_mode(label, fn, v)
    return slug, fn


# ------------------------------------------------------------------------------------------------ the build
def _inputs(folder):
    out = []
    for root, dirs, names in os.walk(folder):
        rel_root = os.path.relpath(root, folder)
        if rel_root == ".":
            dirs[:] = [d for d in dirs if d not in _NOT_INPUTS]
        dirs.sort()
        for n in sorted(names):
            out.append((os.path.normpath(os.path.join(rel_root, n)).replace(os.sep, "/"), os.path.join(root, n)))
    core = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    vm = os.path.join(core, "core", "video_mode")
    for n in sorted(os.listdir(vm)):                  # a new compiler, packer or engine header builds again
        if n.endswith(".py"):
            out.append(("core/" + n, os.path.join(vm, n)))
    out.append(("core/engine/vm_engine.h", os.path.join(vm, "engine", "vm_engine.h")))
    return out


def digest(label, slug):
    h = hashlib.sha256(b"pad jjp video mode build %d\0" % BUILD_VERSION)
    h.update(json.dumps(button_words(label), sort_keys=True).encode() + b"\0")
    for rel, p in _inputs(doc_dir(label, slug)):
        st = os.stat(p)
        h.update(rel.encode("utf-8") + b"\0")
        if st.st_size > (4 << 20):
            h.update(b"big %d %d\0" % (st.st_size, st.st_mtime_ns))
            continue
        with open(p, "rb") as f:
            h.update(f.read())
    return h.hexdigest()


def compile_for_machine(label, slug, doc):
    """``(comp, font_files)``: the document compiled as the app's player compiles it for this title (the fonts as
    baked, the title's button words)."""
    from ...core.video_mode import compiler as C
    from ...core.video_mode import fonts as F
    folder = doc_dir(label, slug)
    try:
        font_files, metrics = F.sheets(folder, doc, os.path.join(folder, STAMP_DIR, "fonts"))
    except Exception:                                        # noqa: BLE001 - as the player: the stand-in grid instead
        font_files, metrics = {}, {}
    return C.compile_doc(doc, folder, fonts=metrics, words=button_words(label)), font_files


def machine_files(label, slug):
    """Every file of the title folder the build writes for ``slug`` (the ``.mode`` is the person's, not these)."""
    root = CM.title_dir(label)
    try:
        names = os.listdir(root)
    except OSError:
        return []
    pre = slug + "."
    return sorted(n for n in names if n.startswith(pre) and not n.endswith(".mode") and os.path.isfile(os.path.join(root, n)))


def _quiet_wav(path, seconds=1.0, rate=48000):
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack("<h", 0) * 2 * int(rate * seconds))


def _write(path, data):
    mode = "wb" if isinstance(data, bytes) else "w"
    kw = {} if isinstance(data, bytes) else {"encoding": "utf-8", "newline": "\n"}
    with open(path + ".tmp", mode, **kw) as f:
        f.write(data)
    os.replace(path + ".tmp", path)


def _wav_name(sid):
    return re.sub(r"[^0-9A-Za-z_]+", "_", sid)[:40] + ".wav"      # what sound.machine_files names each


def _clip_sound(src, out):
    """A clip's own sound as the machine's 48 kHz stereo WAV (the JJP runtime plays a clip's picture through the game's
    FFmpeg, and its sound as a call beside it), or "" when the clip has no sound track (or ffmpeg is missing)."""
    import subprocess
    from ...core.video_mode import sound as SND
    try:
        from ...core.hidden_data import with_clean_args       # Simon (2026-12-04): no hidden personal data
        r = subprocess.run(with_clean_args([SND._ffmpeg(), "-v", "error", "-y", "-i", src, "-vn", "-ar", "48000",
                                            "-ac", "2", "-c:a", "pcm_s16le", out]), capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return ""
    if r.returncode != 0 or not os.path.isfile(out) or os.path.getsize(out) <= 44:
        if os.path.isfile(out):
            os.remove(out)
        return ""
    return out


def build(label, slug, force=False, log=None):
    """Build the video mode ``slug`` of the title for the machine (above). Returns True when it wrote anything. Raises
    :class:`VideoModeError` naming what stops it going on the machine."""
    from ...core.video_mode import document as D
    from ...core.video_mode import pack as PK
    from ...core.video_mode import sound as SND
    from ..stern import video_mode_build as VMB          # the pictures as the player draws them (one place)
    say = log or (lambda *a, **k: None)
    folder = doc_dir(label, slug)
    root = CM.title_dir(label)
    stamp_dir = os.path.join(folder, STAMP_DIR)
    stamp = os.path.join(stamp_dir, "build.json")
    key = digest(label, slug)
    if not force:
        try:
            with open(stamp, encoding="utf-8") as f:
                if json.load(f).get("digest") == key and os.path.isfile(os.path.join(root, slug + ".vmpack")):
                    return False
        except (OSError, ValueError):
            pass
    try:
        doc = D.load(os.path.join(folder, DOC_FILE))
    except Exception as e:                                   # noqa: BLE001 - the person's words for any broken file
        raise VideoModeError("video mode %s: its video_mode.json does not load (%s)" % (slug, e)) from None
    title = doc.get("title") or slug
    os.makedirs(stamp_dir, exist_ok=True)
    comp, font_files = compile_for_machine(label, slug, doc)
    if not comp.ok:
        raise VideoModeError("video mode %s cannot go on the machine: %s" % (slug, "; ".join(comp.problems[:6])))
    try:
        pk = PK.pack(folder, doc, "jjp")
        if not pk.report.get("ok", True):
            raise VideoModeError("video mode %s is over what a JJP game takes: %s" % (
                slug, "; ".join(str(p) for p in pk.report.get("problems", [])[:4])))
    except VideoModeError:
        raise
    except Exception as e:                                   # noqa: BLE001 - the cost check never breaks a build
        say("Video mode %s: its cost could not be checked (%s) - built without it." % (slug, e))
    for n in machine_files(label, slug):                      # an earlier build's files
        os.remove(os.path.join(root, n))
    lines = ["# %s.vmcfg - GENERATED by the app from %s/video_mode.json (PAD-1674): change the video mode in the "
             "Video modes editor, not here" % (slug, slug), "format 1", "title %s" % re.sub(r"[\r\n]", " ", title)[:60],
             "seed %d" % SEED, "action %s" % third_button(label)[0]]
    if ((doc.get("operator") or {}).get("wait_banner")):     # PAD-1801: the banner while it waits, when asked for
        lines.append("wait_banner 1")
    pays = doc.get("pays") or {}
    lines.append("pay %d %d %d" % (int(pays.get("score_scale", 1) or 1), int(pays.get("floor", 0) or 0),
                                   int(pays.get("start_score", 0) or 0)))
    pics = VMB.pictures(folder, doc, comp, font_files)
    nearest = {i for i, p in enumerate((doc.get("assets") or {}).get("pictures") or [])
               if str(p.get("filter", "")).lower() == "nearest"}
    for name, img in pics:
        atlas = int(name[1:])
        fn = "%s.%s.png" % (slug, name)
        img.save(os.path.join(root, fn), format="PNG", compress_level=6)
        lines.append("pic %d %s%s" % (atlas, fn, " nearest" if atlas in nearest else ""))
    tmp = os.path.join(stamp_dir, "sound")
    shutil.rmtree(tmp, ignore_errors=True)
    plan, _fields = SND.machine_files(doc, folder, tmp, machine="jjp")
    roles = {}
    if plan.get("music"):
        roles[plan["music"]["id"]] = "bed"
    for r in plan.get("beds") or []:
        roles[r["id"]] = "bed"
    for r in plan.get("calls") or []:
        roles[r["id"]] = "callout" if r.get("role") == "callout" else "call"
    nsnd = 0
    for i, s in enumerate(SND.sounds(doc)):
        sid = s.get("id")
        src = os.path.join(tmp, _wav_name(sid)) if sid in roles else ""
        if not src or not os.path.isfile(src):
            continue
        fn = "%s.s%d.wav" % (slug, i)
        shutil.copyfile(src, os.path.join(root, fn))
        lines.append("sound %d %s %s" % (i, roles[sid], fn))
        nsnd += 1
    shutil.rmtree(tmp, ignore_errors=True)
    _quiet_wav(os.path.join(root, slug + ".quiet.wav"))
    lines.append("quiet %s.quiet.wav" % slug)
    by_id = {c.get("id"): c for c in (doc.get("assets") or {}).get("clips") or []}
    nclip = 0
    for i, cid in enumerate(comp.names.get("clips") or []):
        rel = str((by_id.get(cid) or {}).get("file") or "")
        src = os.path.join(folder, *rel.split("/")) if rel else ""
        if src and os.path.isfile(src):
            fn = "%s.v%d%s" % (slug, i, os.path.splitext(src)[1].lower())
            from ...core.hidden_data import bring_in            # Simon (2026-12-04): no hidden personal data
            bring_in(src, os.path.join(root, fn))
            wav = _clip_sound(src, os.path.join(root, "%s.v%d.wav" % (slug, i)))
            lines.append("clip %d %s%s" % (i, fn, (" " + os.path.basename(wav)) if wav else ""))
            nclip += 1
    _write(os.path.join(root, slug + ".vmpack"), comp.pack)
    _write(os.path.join(root, slug + ".vmcfg"), "\n".join(lines) + "\n")
    _write(stamp, json.dumps({"digest": key, "version": BUILD_VERSION, "title": title, "pack_bytes": len(comp.pack),
                              "pictures": len(pics), "sounds": nsnd, "clips": nclip,
                              "button": third_button(label)[1]}, indent=1) + "\n")
    say("Video mode %s: built for %s (%d bytes of pack, %d pictures, %d sounds, %d clips; its third button is %s)." % (
        slug, label, len(comp.pack), len(pics), nsnd, nclip, third_button(label)[1]))
    return True


def refresh(label, log=None):
    """Every video mode of the title built where it changed (:func:`build`). Returns the slugs written. Raises
    :class:`VideoModeError` naming each one that cannot go on the machine."""
    out, broken = [], []
    for slug in video_slugs(label):
        try:
            if build(label, slug, log=log):
                out.append(slug)
        except VideoModeError as e:
            broken.append(str(e))
    if broken:
        raise VideoModeError("; ".join(broken))
    return out


def delete(label, slug):
    """The video mode gone: its document folder and its machine files (its .mode is deleted by the Modes tab)."""
    for n in machine_files(label, slug):
        os.remove(os.path.join(CM.title_dir(label), n))
    shutil.rmtree(doc_dir(label, slug), ignore_errors=True)
