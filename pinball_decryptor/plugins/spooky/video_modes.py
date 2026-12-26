"""Video modes on a Spooky game (PAD-1675, epic PAD-1654).

A video mode is the same document the Stern and JJP tabs make (``video_mode.json``, :mod:`...core.video_mode`), kept in
the title's mode folder beside its ``.mode`` files, and played by the same engine. Spooky's mode runtimes cannot draw
the engine's quads on their own GPU path, so they load ``libpadvm.so`` (``core/video_mode/engine/vm_host.c``: the engine
and a software drawing backend, one native library) and show the frames it draws:

    <title folder>/<slug>/video_mode.json   the document, its art, sounds and clips (the Video modes editor)
    <title folder>/<n>_<slug>.mode          its settings as a mode of the folder's: what starts it, its title, and
                                            ``video_mode = <slug>`` (the Modes tab's form edits it)

:func:`build` writes, beside them, what the machine reads (``mkspkmodes.pad_files`` carries them into ``pad/modes``):

    <slug>.vmpack           the compiled pack, compiled as the app's player compiles it for this title (its fonts as
                            baked, seed 1, the cabinet's own button words), so the machine's draw lists are the player's
    <slug>.vmcfg            the seed, the cabinet's three buttons by switch name, the pay, each picture sheet (raw
                            premultiplied RGBA and its size), each sound and clip by the engine's numbers
    <slug>.a<N>.rgba        each picture and font sheet, atlas N, premultiplied (the library reads them as they are)
    <slug>.s<N>.wav         each sound the engine cues (48 kHz; a bed baked to keep its loop)
    <slug>.v<N>.webm|mp4    each clip with a file, in the runtime's codec (Unity on Linux: VP8; P-ROC: H.264; The Big
                            Lebowski: its own .cdmd; none for American Pinball's apiav games, which show its card)

Which titles take one (``spkblocks.VIDEO_RUNTIMES``, the plan's verdict table in docs/plans/video_mode_maker.md): a runtime whose
glue gives the play the flippers, the switch levels and the ball hold. pinHeck cannot (its display is a separate
Propeller chip that plays named card videos and text lines: nothing can be drawn on it from the game's program), nor
Alice Cooper (its screen is a separate Unity player the game sends commands to).
"""

from __future__ import annotations

import collections
import hashlib
import json
import os
import re
import shutil
import subprocess

from . import custom_modes as SM
from ..jjp import video_modes as JV

DOC_FILE = JV.DOC_FILE
BUILD_VERSION = 3          # 2: clips in the runtime's codec (P-ROC: H.264); 3 (PAD-1715): rule-card sounds
STAMP_DIR = "spooky"              # under the document's folder: the build's own (fonts baked, the stamp)
SEED = JV.SEED
MACHINE = "spooky"
#: the cabinet's buttons by the names each framework gives its switches
LEFT = ("left_flipper_button", "leftFlipper", "flipperLwL", "flipper_button_ll")
RIGHT = ("right_flipper_button", "rightFlipper", "flipperLwR", "flipper_button_lr")
ACTION = ("action_button", "actionButton", "action")
#: PAD-2492: the third button of an American Pinball or Dutch Pinball cabinet, in the order the stand-alone video mode
#: looks for it (plugins/ap/video_modes.py NAMES): Magna-Grab and the diverter button are called ACTION there too
PROC_ACTION = ("ActionButton", "magnaGrab", "diverter")
LAUNCH = ("launchButton",)
START = ("start_button", "startButton", "start")
#: the screens a Spooky title's game runs on (its cabinet's monitor); the stage is fitted to whatever it is, centred
SCREENS = ((1920, 1080),)
#: PAD-2492: American Pinball's, by the start of the game's name; the rest run at 1366 x 768. The Big Lebowski's is its
#: 272 x 102 dots at five pixels a dot
AP_SCREENS = (("barry", (1920, 1080)), ("galactic", (1920, 1080)))
AP_SCREEN = (1366, 768)
DP_SCREEN = (1360, 510)
#: words of a switch near a holder that is not where the ball rests (a lock, the trough, a made-it or entry sensor)
NOT_HOLDERS = ("lock", "trough", "entry", "exit", "good", "made", "opto", "enter")


class VideoModeError(JV.VideoModeError):
    """A video mode that cannot go on the machine, in words for the person."""


# ------------------------------------------------------------------------------------------------ the title
def _is_bof(label):
    from ..bof import custom_modes as BM
    return bool(label) and label in BM.labels()


def _proc_key(label):
    """"ap" or "dp" for an American Pinball or Dutch Pinball title, else "" (PAD-2492)."""
    from .. import proc_modes as PM
    return next((k for k in PM.MAKERS if label and any(t["label"] == label for t in PM.maker(k).titles())), "")


def _cm(label):
    """The mode folder functions of the title's maker: Barrels of Fun's games play this runtime too (PAD-2358), and
    American Pinball's and Dutch Pinball's play the P-ROC one (PAD-2492)."""
    k = _proc_key(label)
    if k:
        from .. import proc_modes as PM
        return PM.maker(k)
    if _is_bof(label):
        from ..bof import custom_modes as BM
        return BM
    return SM


def _switches(label):
    sw = (_cm(label).load_port(label) or {}).get("switches") or []
    return [s if isinstance(s, str) else (s or {}).get("name", "") for s in sw]


def runtime_of(label):
    """``(engine, build)``: the title's runtime and the build of it (Unity: its runtime_dll folder)."""
    p = _cm(label).load_port(label) or {}
    eng = p.get("engine") or ""
    if eng == "unity":
        return eng, (p.get("runtime_dll") or "").replace("\\", "/").split("/")[0]
    return eng, eng


def can_play(label):
    """``(True, "")`` when the title's runtime plays video modes, else ``(False, why)`` in the person's words."""
    p = _cm(label).load_port(label) or {}
    eng, build = runtime_of(label)
    if not p:
        return False, "this game has no mode runtime"
    if eng == "pinheck":
        return False, ("its screen is a dot-matrix display run by a chip of its own, which plays the card's videos "
                       "and lines of text: a video mode cannot be drawn on it")
    if eng == "padrules":       # Alice's Adventures in Wonderland, on Dutch Pinball's page (PAD-2516)
        return False, "its rules run beside the game program, which keeps the screen: a video mode cannot be drawn on it"
    if p.get("screen") == "unity_player":
        return False, "its screen is a separate player the game sends commands to: a video mode cannot be drawn on it"
    if SM.mk().video_ok(p):              # spkblocks.VIDEO_RUNTIMES: the one table of them
        return True, ""
    return False, "video modes are not on %s yet" % (p.get("title") or label)


def _pick(names, have):
    low = {n.lower(): n for n in have}
    for n in names:
        if n.lower() in low:
            return low[n.lower()]
    return ""


def buttons(label):
    """``(left, right, third, word)``: the cabinet's three buttons by switch name, and what the prompts call the third
    (ACTION where the title has an Action button, else START: Halloween and Ultraman have none)."""
    have = _switches(label)
    proc = bool(_proc_key(label))
    act = _pick(PROC_ACTION if proc else ACTION, have)
    launch = _pick(LAUNCH, have) if proc else ""
    third, word = (act, "ACTION") if act else (launch, "LAUNCH") if launch else (_pick(START, have), "START")
    return _pick(LEFT, have), _pick(RIGHT, have), third, word


def button_words(label):
    from ...core.video_mode import compiler as C
    return {"START": dict(C.START_BUTTON_WORDS), "LAUNCH": {"ACTION": "LAUNCH"}}.get(buttons(label)[3], {})


def holder_switches(label):
    """The title's ball holders' switches by name, a VUK's first, then a scoop's... (the ball rests there while the
    mode plays: the runtime holds back the game's coils)."""
    def rank(s):
        return next(i for i, w in enumerate(JV.HOLDER_WORDS) if w in s.lower()), s
    never = (_cm(label).load_port(label) or {}).get("video_mode_never") or ()       # PAD-2358: Dune's sand trap
    return sorted((s for s in _switches(label) if any(w in s.lower() for w in JV.HOLDER_WORDS) and s not in never
                   and not any(w in s.lower() for w in NOT_HOLDERS)), key=rank)


def maker_of(label):
    """``(kind, name)`` of the title's maker: the editor's place, and the machine its cost is counted for."""
    k = _proc_key(label)
    if k:
        return k, {"ap": "American Pinball", "dp": "Dutch Pinball"}[k]
    return ("bof", "Barrels of Fun") if _is_bof(label) else ("spooky", "Spooky")


def screens(label):
    k = _proc_key(label)
    if k == "dp":
        return (DP_SCREEN,)
    if k == "ap":
        game = ((_cm(label).load_port(label) or {}).get("title") or label).lower()
        return (next((wh for w, wh in AP_SCREENS if game.startswith(w)), AP_SCREEN),)
    return SCREENS


def place(label):
    """What the Video modes editor says about a Spooky title: its name, its buttons, the screens it may have."""
    p = _cm(label).load_port(label) or {}
    left, right, third, word = buttons(label)
    ok, why = can_play(label)
    kind, maker = maker_of(label)
    return {"kind": kind, "maker": maker, "label": label, "game": _cm(label).display_name(label, p), "button": word,
            "switch": third, "left": left, "right": right, "screens": [JV.screen(w, h) for w, h in screens(label)],
            "holders": holder_switches(label), "can_run": bool(p.get("can_run_modes", True)) and ok, "why": why}


# ------------------------------------------------------------------------------------------------ where things are
def doc_dir(label, slug):
    return os.path.join(_cm(label).title_dir(label), slug)


def doc_path(label, slug):
    return os.path.join(doc_dir(label, slug), DOC_FILE)


def video_slugs(label):
    root = _cm(label).title_dir(label)
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    return [n for n in names if not n.startswith(".") and os.path.isfile(os.path.join(root, n, DOC_FILE))]


def mode_file_of(label, slug):
    for fn in _cm(label).mode_files(label):
        if _cm(label).read_mode(label, fn).get("video_mode", "") == slug:
            return fn
    return ""


def machine_files(label, slug):
    root = _cm(label).title_dir(label)
    try:
        names = os.listdir(root)
    except OSError:
        return []
    pre = slug + "."
    return sorted(n for n in names if n.startswith(pre) and not n.endswith(".mode") and os.path.isfile(os.path.join(root, n)))


def state(label, slug):
    """What a Modes page shows of the open video mode: its title and phases, how it was last built, the buttons."""
    out = {"slug": slug, "title": slug, "phases": 0, "built": None, "place": place(label), "broken": ""}
    try:
        from ...core.video_mode import document as D
        doc = D.load(doc_path(label, slug))
        out.update(title=doc.get("title") or slug, phases=len(doc.get("phases") or []))
    except Exception as e:                                   # noqa: BLE001 - said on the page
        out["broken"] = str(e)[:300]
    try:
        with open(os.path.join(doc_dir(label, slug), STAMP_DIR, "build.json"), encoding="utf-8") as f:
            out["built"] = json.load(f)
    except (OSError, ValueError):
        pass
    return out


# ------------------------------------------------------------------------------------------------ a new video mode
def _new_slug(label, title):
    s = re.sub(r"[^a-z0-9]+", "_", (title or "video mode").lower()).strip("_")[:40] or "video_mode"
    if not s[0].isalpha():
        s = "vm_" + s
    base, n = s, 2
    taken = set(video_slugs(label)) | {f[:-5].split("_", 1)[-1] for f in _cm(label).mode_files(label)}
    while s in taken or os.path.exists(doc_dir(label, s)):
        s = "%s_%d" % (base[:40], n)
        n += 1
    return s


def new_video_mode(label, title="My video mode", kind=None, starter=None, look=None):
    """A new video mode on the title: its document (a copy of a starter game when ``starter`` is given, PAD-1670) and
    the ``.mode`` that plays it. Returns ``(slug, mode file)``."""
    from ...core.video_mode import document as D
    ok, why = can_play(label)
    if not ok:
        raise ValueError("No video modes on this game: " + why)
    if len(_cm(label).mode_files(label)) >= _cm(label).MAX_MODES:
        raise ValueError("a title takes %d modes; delete one first" % _cm(label).MAX_MODES)
    title = (title or "").strip() or "My video mode"
    slug = _new_slug(label, title)
    md = doc_dir(label, slug)
    os.makedirs(md, exist_ok=True)
    doc_id = slug.replace("_", "-")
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
    start = holders[0] if holders else ((_cm(label).load_port(label) or {}).get("defaults") or {}).get("start", "")
    v = collections.OrderedDict([
        ("name", title), ("title", title.upper()), ("video_mode", slug), ("start", start), ("points", "0"),
        ("seconds", "300"), ("complete", "0"), ("panel", "none")])
    fn = _cm(label)._next_file(label, title)
    _cm(label).write_mode(label, fn, v)
    return slug, fn


# ------------------------------------------------------------------------------------------------ the build
def digest(label, slug):
    h = hashlib.sha256(b"pad spooky video mode build %d\0" % BUILD_VERSION)
    h.update(json.dumps([buttons(label), button_words(label)], sort_keys=True).encode() + b"\0")
    for rel, p in JV._inputs(doc_dir(label, slug)):
        if rel.split("/")[0] in (STAMP_DIR,):
            continue
        st = os.stat(p)
        h.update(rel.encode("utf-8") + b"\0")
        if st.st_size > (4 << 20):
            h.update(b"big %d %d\0" % (st.st_size, st.st_mtime_ns))
            continue
        with open(p, "rb") as f:
            h.update(f.read())
    return h.hexdigest()


def compile_for_machine(label, slug, doc):
    """``(comp, font_files)``: compiled as the app's player compiles it for this title (fonts baked, its words)."""
    from ...core.video_mode import compiler as C
    from ...core.video_mode import fonts as F
    folder = doc_dir(label, slug)
    try:
        font_files, metrics = F.sheets(folder, doc, os.path.join(folder, STAMP_DIR, "fonts"))
    except Exception:                                        # noqa: BLE001 - as the player: the stand-in grid instead
        font_files, metrics = {}, {}
    return C.compile_doc(doc, folder, fonts=metrics, words=button_words(label)), font_files


def premultiplied(img):
    """RGBA bytes of a PIL image, premultiplied (each colour x its alpha / 255, rounded): what libpadvm draws from."""
    im = img.convert("RGBA")
    try:
        import numpy as np
        arr = np.asarray(im).astype(np.uint32)
        al = arr[..., 3:4]
        arr[..., :3] = (arr[..., :3] * al + 127) // 255
        return arr.astype(np.uint8).tobytes()
    except ImportError:                                     # pragma: no cover - the app ships numpy
        from PIL import Image, ImageChops
        r, g, b, a = im.split()
        return Image.merge("RGBA", (ImageChops.multiply(r, a), ImageChops.multiply(g, a), ImageChops.multiply(b, a), a)).tobytes()


#: the clip each runtime plays (mkspkmodes.MEDIA's video_file): Unity's VideoPlayer on Linux VP8 webm only,
#: SkeletonGame's movie layer (ffpyplayer) H.264 mp4, Godot 4.1's VideoStreamPlayer Theora ogv
CLIP_FORMATS = {"unity": ("webm", ["-c:v", "libvpx", "-b:v", "2M", "-crf", "10", "-deadline", "good"]),
                "proc": ("mp4", ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-preset", "medium"]),
                "godot": ("ogv", ["-c:v", "libtheora", "-q:v", "7"])}


def clip_format(label):
    """``(extension, ffmpeg arguments)`` of the runtime's clips. PAD-2492: ("", None) where a play shows a clip's card
    instead (apiav, whose screen is drawn by a program of its own); The Big Lebowski's are its own ``.cdmd``."""
    scr = (_cm(label).load_port(label) or {}).get("screen")
    if scr == "apiav":
        return "", None
    if scr == "dp_display_controller":
        return "cdmd", None
    return CLIP_FORMATS.get(runtime_of(label)[0], CLIP_FORMATS["unity"])


def _webm(src, dst, log, args=None):
    """A clip in the runtime's codec (VP8 webm for Unity by default); True when it was written."""
    from ...core.video_mode import sound as SND
    ff = SND._ffmpeg()
    try:
        from ...core.video import theora_args
        args = args or CLIP_FORMATS["unity"][1]
        from ...core.hidden_data import with_clean_args       # Simon (2026-12-04): no hidden personal data
        r = subprocess.run(with_clean_args([ff, "-y", "-v", "error", "-i", src, "-an"] + args + theora_args(ff, args) + [dst]),
                           capture_output=True, timeout=600,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode == 0 and os.path.isfile(dst) and os.path.getsize(dst) > 0:
            return True
        log("a clip could not be made for the machine (%s): its card stands 2 s there" % (r.stderr or b"").decode("utf-8", "replace")[-200:])
    except (OSError, subprocess.SubprocessError) as e:
        log("a clip could not be made for the machine (%s): its card stands 2 s there" % e)
    return False


def _cdmd(src, dst, log):
    """A clip as The Big Lebowski plays its own (PAD-2492); True when it was written."""
    from ..dp import cdmd
    why = cdmd.attract_clip(src, dst)
    if why:
        log("a clip could not be made for the machine (%s): its card stands 2 s there" % why)
    return not why and os.path.isfile(dst)


def build(label, slug, force=False, log=None):
    """Build the video mode ``slug`` of the title for the machine (above). Returns True when it wrote anything. Raises
    :class:`VideoModeError` naming what stops it going on the machine."""
    from ...core.video_mode import document as D
    from ...core.video_mode import pack as PK
    from ...core.video_mode import sound as SND
    from ..stern import video_mode_build as VMB
    say = log or (lambda *a, **k: None)
    ok, why = can_play(label)
    if not ok:
        raise VideoModeError("video mode %s cannot go on this game: %s" % (slug, why))
    folder = doc_dir(label, slug)
    root = _cm(label).title_dir(label)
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
        kind, maker = maker_of(label)
        pk = PK.pack(folder, doc, kind if kind in ("ap", "dp") else MACHINE)
        if not pk.report.get("ok", True):
            raise VideoModeError("video mode %s is over what a %s game takes: %s" % (
                slug, maker, "; ".join(str(p) for p in pk.report.get("problems", [])[:4])))
    except VideoModeError:
        raise
    except Exception as e:                                   # noqa: BLE001 - the cost check never breaks a build
        say("Video mode %s: its cost could not be checked (%s) - built without it." % (slug, e))
    for n in machine_files(label, slug):
        os.remove(os.path.join(root, n))
    left, right, third, word = buttons(label)
    lines = ["# %s.vmcfg - GENERATED by the app from %s/video_mode.json (PAD-1675): change the video mode in the "
             "Video modes editor, not here" % (slug, slug), "format 1", "title %s" % re.sub(r"[\r\n]", " ", title)[:60],
             "seed %d" % SEED, "buttons %s %s %s" % (left or "-", right or "-", third or "-")]
    pays = doc.get("pays") or {}
    lines.append("pay %d %d %d" % (int(pays.get("score_scale", 1) or 1), int(pays.get("floor", 0) or 0),
                                   int(pays.get("start_score", 0) or 0)))
    pics = VMB.pictures(folder, doc, comp, font_files)
    nearest = {i for i, p in enumerate((doc.get("assets") or {}).get("pictures") or [])
               if str(p.get("filter", "")).lower() == "nearest"}
    for name, img in pics:
        atlas = int(name[1:])
        fn = "%s.%s.rgba" % (slug, name)
        JV._write(os.path.join(root, fn), premultiplied(img))
        lines.append("pic %d %s %d %d%s" % (atlas, fn, img.width, img.height, " nearest" if atlas in nearest else ""))
    tmp = os.path.join(stamp_dir, "sound")
    shutil.rmtree(tmp, ignore_errors=True)
    plan, _fields = SND.machine_files(doc, folder, tmp, machine=MACHINE)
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
        src = os.path.join(tmp, JV._wav_name(sid)) if sid in roles else ""
        if not src or not os.path.isfile(src):
            continue
        fn = "%s.s%d.wav" % (slug, i)
        shutil.copyfile(src, os.path.join(root, fn))
        lines.append("sound %d %s %s" % (i, roles[sid], fn))
        nsnd += 1
    shutil.rmtree(tmp, ignore_errors=True)
    by_id = {c.get("id"): c for c in (doc.get("assets") or {}).get("clips") or []}
    nclip = 0
    ext, cargs = clip_format(label)
    for i, cid in enumerate(comp.names.get("clips") or []):
        rel = str((by_id.get(cid) or {}).get("file") or "")
        src = os.path.join(folder, *rel.split("/")) if rel else ""
        if ext and src and os.path.isfile(src):
            fn = "%s.v%d.%s" % (slug, i, ext)
            with open(src, "rb") as f:
                sig = hashlib.sha1(f.read()).hexdigest()[:16]
            # ".2": an ogv kept before PAD-2289 may be a damaged one (theora_encoder_broken)
            cache = os.path.join(stamp_dir, "clips", "%s.%s%s.%s" % (sig, i, ".2" if ext == "ogv" else "", ext))
            os.makedirs(os.path.dirname(cache), exist_ok=True)
            if os.path.isfile(cache) or (_cdmd(src, cache, say) if ext == "cdmd" else _webm(src, cache, say, cargs)):
                shutil.copyfile(cache, os.path.join(root, fn))
                lines.append("clip %d %s" % (i, fn))
                nclip += 1
    JV._write(os.path.join(root, slug + ".vmpack"), comp.pack)
    JV._write(os.path.join(root, slug + ".vmcfg"), "\n".join(lines) + "\n")
    JV._write(stamp, json.dumps({"digest": key, "version": BUILD_VERSION, "title": title, "pack_bytes": len(comp.pack),
                                 "pictures": len(pics), "sounds": nsnd, "clips": nclip, "button": word}, indent=1) + "\n")
    say("Video mode %s: built for %s (%d bytes of pack, %d pictures, %d sounds, %d clips; its third button is %s)." % (
        slug, label, len(comp.pack), len(pics), nsnd, nclip, word))
    return True


def refresh(label, log=None):
    """Every video mode of the title built where it changed. Returns the slugs written; raises naming each broken one."""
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
    for n in machine_files(label, slug):
        os.remove(os.path.join(_cm(label).title_dir(label), n))
    shutil.rmtree(doc_dir(label, slug), ignore_errors=True)


def library():
    """The native library the runtimes load (core/video_mode/engine/prebuilt/libpadvm.so)."""
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(here, "core", "video_mode", "engine", "prebuilt", "libpadvm.so")
