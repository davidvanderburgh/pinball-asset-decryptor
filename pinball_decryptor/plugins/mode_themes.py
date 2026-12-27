"""Themes kept in a title's mode folder (PAD-2497): every maker but Stern.

A theme (:mod:`.stern.scene_variants`, made on the Themes, Images and Video tabs) is a second look for the whole game:
its own pictures and clips, a color look over every clip, and a music mode.  Stern's runtime swaps scene files and
shaders; the makers whose games carry PAD's mode runtime read this instead, kept with the title's custom modes as the
random clips are (:mod:`.mode_clips`)::

    <mode folder>/themes.cfg     TAB-separated lines, each one's first word its kind:
        names    <n>  <name|name|...>    the THEME row's choices, theme 1 (the project as it is) first
        picture  <t>  <key>  <file>      in theme t the game's picture <key> shows themes/<file>
        clip     <t>  <key>  <file>      in theme t the game's clip <key> plays themes/<file>
        music    <t>  <m>                picking theme t sets MUSIC MODE to m
        dates    <t>  <mmdd>  <mmdd>     theme t is worn by itself between the two days, every year (PAD-2577); the
                                         first line that fits the day the game starts on is the one
        look     <t>  <file>             Godot: themes/<file> is the shader drawn over the clips in theme t
    <mode folder>/themes/        the files, one flat folder

A key is the end of the game's own path, as in ``clips.cfg``.  A picture is written at its original's size and format,
so nothing on the machine scales or converts.  Godot draws the look live (:func:`.stern.scene_variants` has the maths);
the other engines have no such place, so there a look is baked into a copy of each clip.  A file's name is made of what
it was made from, so a Write makes only what changed."""
import hashlib
import os
import shutil
from concurrent.futures import ThreadPoolExecutor

CFG_NAME = "themes.cfg"
DIR_NAME = "themes"
#: the engines whose runtime reads themes.cfg
ENGINES = ("godot", "proc", "apiav", "unity", "pb", "dp", "jjp")
#: the engines that draw a look themselves; the rest get it baked into the clips
LIVE_LOOK = ("godot",)
#: where a project has the pictures of a Unity game's data (``spooky/unity.py`` writes them out)
UNITY_PICTURES = "_extracted_assets/textures/"
#: bumped when a picture is made another way from the same file
REV = 1

NO_TITLE = ("The app cannot tell which game and version this project is, so it cannot put themes on it. Extract the "
            "game again with this version of the app.")
NO_PORT = "Themes do not work on %s yet."
# parity: a Domino's, Jetsons or Rob Zombie board has no file system: the game is one program with its pictures packed in
PINHECK = ("Themes do not work on %s. Its pictures and animations are packed into the game's own memory card as one "
           "piece, and there is no room for a second set.")
# parity: Alice Cooper's pictures and clips are inside a player program of their own, which our settings page can't reach
PLAYER = ("Themes do not work on %s. Its pictures and clips are inside a separate screen program, which the machine's "
          "settings page cannot change.")
FRAMES = ("%s plays no video files: its animations are pictures, one for each frame. A theme can have its own of those "
          "on the Images tab.")
#: a look made into a second copy of every clip: the most the game's clips may be for that, in bytes
LOOK_MAX = 1500 << 20
LOOK_BIG = ("%s's video look goes on its own clips only. This game's clips are %.1f GB, and a second copy of them all is too "
            "much for the machine's update.")


#: the makers whose games change theme with our mode runtime: on the machine's settings page (both flippers held), or
#: for Jersey Jack in the game's own menu
# parity: Stern's games have their own (stern/scene_variants.py, a row of the game's service menu)
KEYS = ("ap", "bof", "spooky", "pb", "dp", "jjp")


def by_page(mfr):
    """True when *mfr*'s theme is changed by our mode runtime, not by Stern's service menu rows."""
    return getattr(mfr, "key", "") in KEYS


def menu(mfr):
    """Where the player picks *mfr*'s theme, for the texts: "page", "jjp" (SETTINGS, CUSTOM CODE), "" Stern's menu."""
    return "" if not by_page(mfr) else "jjp" if mfr.key == "jjp" else "page"


def offered(mfr):
    """Whether *mfr*'s current platform has themes: the Themes tab, the theme picker, the Write list's rows."""
    if by_page(mfr):
        return True
    # parity: a Stern DMD of 16 shades (SAM) and Spike 1 have no pictures or clips in files to change
    return getattr(mfr, "key", "") == "stern" and not getattr(getattr(mfr, "capabilities", None), "dmd_shades", False)


def project_refusals(mfr, project):
    """:func:`refusals` for the game in *project*, or ``{}`` (Stern, or no game known yet)."""
    if not by_page(mfr) or not project or mfr.key == "jjp":     # parity: every JJP game carries every part of a theme
        return {}
    key = mfr.key
    label = modes_module(key).label_for_extract(project)
    return refusals(key, label) if label else {}


def cfg_path(mode_dir):
    return os.path.join(mode_dir, CFG_NAME)


def wanted(mode_dir):
    """True when *mode_dir* holds themes for the machine (so a build with no modes still goes)."""
    return bool(mode_dir) and os.path.isfile(cfg_path(mode_dir))


# ---- which titles, and which parts of a theme ----------------------------------------------------------------------
def modes_module(key):
    """The custom modes module of maker *key*, or None (no mode runtime of ours)."""
    from ..core import staged_modes
    return staged_modes.module(key + "_modes")


def engine(key, port):
    """What draws the title's screen, for :data:`ENGINES`."""
    if not port:
        return ""
    if key == "bof":
        return "godot"
    if key == "spooky":
        from .spooky import custom_modes as SM
        return SM.mk().engine(port)
    if port.get("engine") == "padrules":
        return "padrules"
    screen = {"ap": port.get("screen") or "proc", "dp": "dp"}.get(key, key)
    return {"skeletongame": "proc", "dp_display_controller": "dp"}.get(screen, screen)


def refusals(key, label):
    """Why *label*'s themes cannot carry a part: ``{"why", "pictures", "clips", "look", "music"}``, each ``""`` where
    it can.  ``why`` is for the whole of them."""
    out = dict.fromkeys(("why", "pictures", "clips", "look", "music"), "")
    CM = modes_module(key)
    if not label or CM is None:
        return dict(out, why=NO_TITLE)
    port = CM.load_port(label)
    eng = engine(key, port)
    if eng not in ENGINES or label.startswith("alice_cooper"):
        why = PLAYER if label.startswith("alice_cooper") else PINHECK if eng == "pinheck" else NO_PORT
        return dict(out, why=why % ((port or {}).get("title") or CM.display_name(label)))
    if key == "spooky":
        out["clips"], out["music"] = CM.clips_refusal(label), CM.sounds_refusal(label)
    elif key in ("bof", "ap", "dp"):
        from . import mode_extras as MX
        out["clips"], out["music"] = MX.clips_refusal(key, label), MX.sounds_refusal(key, label)
        if key == "ap":
            # parity: Houdini, Oktoberfest and Valhalla draw every animation from png frames, so there is no clip to
            # swap; a theme's pictures can be those frames
            out["clips"] = "" if engine(key, port) == "apiav" else FRAMES % CM.display_name(label)
    if engine(key, port) not in LIVE_LOOK:              # baked into the clips there, so it needs them
        out["look"] = out["clips"]
    return out


def spooky_at(project, port):
    """rel -> where a Spooky game keeps that file.  Looney Tunes' pictures are Godot textures, written out by the name
    Godot imported them as (``foo.png-<md5>.webp``); each one's ``.import`` file sits at the picture's own path."""
    paths = None

    def at(rel):
        nonlocal paths
        rel = rel.replace("\\", "/")
        if engine("spooky", port) != "godot" or not rel.startswith("_extracted_assets/textures/"):
            return rel
        if paths is None:
            paths, pck = {}, os.path.join(project, "_pck_contents")
            for d, dirs, names in os.walk(pck):
                dirs[:] = [x for x in dirs if not x.startswith(".")]
                for fn in names:
                    if fn.endswith(".import"):
                        res = os.path.relpath(os.path.join(d, fn[:-len(".import")]), pck).replace(os.sep, "/")
                        md5 = hashlib.md5(("res://" + res).encode("utf-8")).hexdigest()
                        paths["%s-%s" % (os.path.basename(res), md5)] = res
        return paths.get(os.path.splitext(os.path.basename(rel))[0], "")
    return at


def twins(project, rel):
    """True when the Unity game has another picture of *rel*'s name and size.  A picture inside the game's data has no
    path there: the runtime (unity/PadThemes.cs) knows it by those two."""
    from ..core.image import detect_image_info

    def stem(fn):
        head, cut, tail = os.path.splitext(fn)[0].rpartition("~")
        return head if cut and tail.isdigit() else os.path.splitext(fn)[0]
    d, own = os.path.split(os.path.join(project, *rel.split("/")))
    like = [fn for fn in _listing(d) if stem(fn) == stem(own)]
    if len(like) < 2:
        return False
    sizes = {fn: detect_image_info(_pristine(project, rel.rsplit("/", 1)[0] + "/" + fn)) for fn in like}
    me = sizes.get(own)
    return me is None or any(i and (i.width, i.height) == (me.width, me.height) for fn, i in sizes.items() if fn != own)


def _listing(d, _kept={}):
    key = (d, os.stat(d).st_mtime_ns)
    if _kept.get("key") != key:
        _kept.update(key=key, names=os.listdir(d))
    return _kept["names"]


# ---- the Write -----------------------------------------------------------------------------------------------------
def _stamp(path):
    st = os.stat(path)
    return "%s|%d|%d" % (os.path.abspath(path), st.st_size, st.st_mtime_ns)


def _name(kind, *what):
    return "%s_%s" % (kind, hashlib.sha1("|".join(str(w) for w in what).encode("utf-8")).hexdigest()[:16])


def _pristine(project, rel):
    from ..core import staged_originals
    p = staged_originals.snapshot_path(project, rel) or ""
    return p if os.path.isfile(p) else os.path.join(project, *rel.split("/"))


def _picture(project, n, rel, picks, side, settings, out):
    """Theme *n*'s picture for *rel* made in *out* -> its file name; raises ValueError with why not."""
    from ..core import image_slots as IS
    from ..core.image import detect_image_info
    from .stern import scene_variants as SV
    orig = _pristine(project, rel)
    src = picks.get(rel) or SV.theme1_source(project, rel)
    if not os.path.isfile(orig):
        raise ValueError("the game's own picture is not in the project folder")
    if not os.path.isfile(src):
        raise ValueError("%s is not there any more" % src)
    on, prof = SV.theme_colour(project, n, rel, side, settings, picks)
    if not on or prof is None or prof.is_identity():
        prof = None
    ext = os.path.splitext(rel)[1].lower()
    info = detect_image_info(orig)
    if info is None:
        raise ValueError("the game's own picture cannot be read")
    name = _name("pic", REV, _stamp(src), info.width, info.height, _stamp(orig), prof.key() if prof else "") + ext
    dst = os.path.join(out, name)
    if not os.path.isfile(dst):
        slot = IS.ImageSlot(rel_path=rel, abs_path=orig, ext=ext, info=info, size=os.path.getsize(orig), probed=True)
        ok, detail = IS.stage_replacement(slot, src, original_info=info, colour=prof, out=dst)
        if not ok:
            raise ValueError(detail)
    return name


def _clip(project, n, rel, src, look, out, log, cancel, kept):
    """Theme *n*'s clip for *rel*, made of *src* in the slot's format, *look* baked in -> its file name."""
    from .stern import clip_variants as CV
    # The Big Lebowski's .cdmd is not ffmpeg's: a game's own clip needs no converting, and the look is drawn on after
    dots = rel.lower().endswith(".cdmd")
    if dots and src.lower().endswith(".cdmd"):
        made = src
    else:
        extra = {"colour": look} if look is not None and not dots else {}
        made = CV.stage(project, rel, [src], log=log, cancel=cancel, tag="theme", first=n, what="theme", kept=kept,
                        **extra)[0]
    dots = dots and look is not None
    name = _name("clip", rel, _stamp(made), look.key() if dots else "") + os.path.splitext(made)[1].lower()
    dst = os.path.join(out, name)
    if dots and not os.path.isfile(dst):
        from .dp import cdmd
        cdmd.recolour(made, dst + ".part", look)
        os.replace(dst + ".part", dst)
    if not os.path.isfile(dst):
        shutil.copy2(made, dst + ".part")
        os.replace(dst + ".part", dst)
    return name


def look_shader(prof):
    """*prof* as the shader Godot draws over a clip: the app's own color maths (``shader_profile``)."""
    from .stern import shader_profile
    return ("shader_type canvas_item;\n// PAD-2497: a theme's video look\n%s\n"
            "void fragment() { COLOR = pad_cp(COLOR); }\n" % shader_profile.correction_glsl(prof, False))


def project_clips(project, mfr_key):
    """Every clip of the game in *project*, as the Video tab lists them."""
    from ..core.registry import get_manufacturer
    from ..core.video_slots import scan_video_slots
    m = get_manufacturer(mfr_key)
    return [s.rel_path for s in scan_video_slots(project, roots=m.video_slot_dirs(project),
                                                 exts=m.video_slot_exts(project), probe=False)]


def clear(mode_dir):
    """Take the themes out of *mode_dir* (the project has none now)."""
    if not mode_dir:
        return
    try:
        os.remove(cfg_path(mode_dir))
    except OSError:
        pass
    shutil.rmtree(os.path.join(mode_dir, DIR_NAME), ignore_errors=True)


def any_wanted(project):
    from .stern import scene_variants as SV
    sets = SV.load(project)
    return bool(sets) and any(sets.get(k) for k in ("images", "colour", "clips", "music", "video"))


def sync(key, label, project, mode_dir, log=None, cancel=None, at=None):
    """Make *mode_dir*'s themes the project's.  *at* (rel -> the end of the game's own path, ``""`` unknown) names a
    picture or clip as the game does where a project's path is not the end of it already.  Returns the number of
    themes the machine offers, 0 for none."""
    from ..core import colour_profile as cp, staged_changes
    from .stern import scene_variants as SV
    log = log or (lambda *a, **k: None)
    at = at or (lambda rel: rel)
    if not any_wanted(project):
        if wanted(mode_dir) or os.path.isdir(os.path.join(mode_dir, DIR_NAME)):
            clear(mode_dir)
            log("Themes: none in this project now; taken out of the game's mode folder", "info")
        return 0
    no = refusals(key, label)
    if no["why"]:
        clear(mode_dir)
        log("Themes stay out of this build: " + no["why"], "warning")
        return 0
    sets = SV.load(project)
    names = SV.set_names(project)
    side, settings = staged_changes.peek(project) or {}, cp.asset_settings(project)
    out = os.path.join(mode_dir, DIR_NAME)
    os.makedirs(out, exist_ok=True)
    lines, bad, counts = [], [], {"picture": 0, "clip": 0, "look": 0, "music": 0}

    def left(part, n, why):
        log("Themes: %s's %s left out - %s" % (names[n - 1], part, why), "warning")

    def add(kind, n, *rest):
        lines.append("\t".join((kind, str(n)) + rest))
        counts[kind] += 1

    port = modes_module(key).load_port(label)
    live = engine(key, port) in LIVE_LOOK
    inside = set()                      # a Unity game's pictures that are in its data
    kept, all_clips = [], None
    for n in range(1, len(names) + 1):
        if cancel and cancel():
            return 0
        picks = SV.set_pictures(project, n)
        rels = sorted(set(picks) | set((sets.get("colour") or {}).get(n) or ()))
        if rels and no["pictures"]:
            left("pictures", n, no["pictures"])
        elif rels:
            with ThreadPoolExecutor(max_workers=4) as pool:
                jobs = [(rel, pool.submit(_picture, project, n, rel, picks, side, settings, out)) for rel in rels]
                for rel, job in jobs:
                    where = at(rel)
                    try:
                        name = job.result()
                        if engine(key, port) == "unity" and where.startswith(UNITY_PICTURES):
                            if twins(project, rel):
                                raise ValueError("the game has another picture with the same name and size, and they "
                                                 "cannot be told apart")
                            inside.add(rel)
                    except (ValueError, OSError) as e:
                        bad.append((rel, e))
                        continue
                    if where:
                        add("picture", n, where, name)
                    else:
                        bad.append((rel, "the app does not know where the game keeps it"))
        look = SV.video_look(project, n)
        own = SV.set_clips(project, n)
        if own and no["clips"]:
            left("clips", n, no["clips"])
            own = {}
        if look is not None and no["look"]:
            left("video look", n, no["look"])
            look = None
        if look is not None and live:
            name = _name("look", REV, look.key()) + ".gdshader"
            with open(os.path.join(out, name), "w", encoding="utf-8", newline="\n") as f:
                f.write(look_shader(look))
            add("look", n, name)
            look = None
        if look is not None:
            if all_clips is None:
                all_clips = project_clips(project, key)
                whole = sum(os.path.getsize(os.path.join(project, *rel.split("/"))) for rel in all_clips)
            if whole > LOOK_MAX:
                log("Themes: " + LOOK_BIG % (names[n - 1], whole / 1e9), "warning")
            else:
                own = dict({rel: os.path.join(project, *rel.split("/")) for rel in all_clips}, **own)
        for rel, src in sorted(own.items()):
            if cancel and cancel():
                return 0
            where = at(rel)
            try:
                if not where:
                    raise ValueError("the app does not know where the game keeps it")
                add("clip", n, where, _clip(project, n, rel, src, look, out, log, cancel, kept))
            except (ValueError, OSError) as e:          # clip_variants.VariantError is a ValueError
                bad.append((rel, e))
        m = SV.music_of(project, n)
        if m and no["music"]:
            left("music", n, no["music"])
        elif m and m <= len(SV.music_modes(project)):
            add("music", n, str(m))
    for rel in sorted(inside):          # theme 1's own, for the runtime to go back to
        add("picture", 1, at(rel), _picture(project, 1, rel, {}, side, settings, out))
        counts["picture"] -= 1
    for rel, e in bad[:12]:
        log("Themes: %s stays as theme 1 has it - %s" % (rel, e), "warning")
    if len(bad) > 12:
        log("Themes: and %d more pictures or clips stay as theme 1 has them" % (len(bad) - 12), "warning")
    if not lines:
        clear(mode_dir)
        return 0
    used = {ln.rsplit("\t", 1)[-1] for ln in lines if not ln.startswith("music\t")}
    dates = date_lines(project, len(names))
    for fn in os.listdir(out):
        if fn not in used:
            try:
                os.remove(os.path.join(out, fn))
            except OSError:
                pass
    said = "|".join(" ".join(s.replace("|", " ").split()) for s in names)
    with open(cfg_path(mode_dir), "w", encoding="utf-8", newline="\n") as f:
        f.write("# PAD-2497: themes (the Themes tab). names, picture, clip, look and music lines; the files are in themes/\n")
        f.write("names\t%d\t%s\n" % (len(names), said) + "\n".join(lines + dates) + "\n")
        if engine(key, port) == "apiav":                # another program draws them, from avtheme.sh's folder of links
            f.write("player\t0\tapiav\n")
    if kept:
        log("Themes: %d clip(s) already converted by an earlier build, reused" % len(kept), "info")
    size = sum(os.path.getsize(os.path.join(out, fn)) for fn in used)
    log("Themes: %d on this game (%s): %d picture(s), %d clip(s), %d video look(s), %.1f MB"
        % (len(names), ", ".join(names), counts["picture"], counts["clip"],
           len(SV.video_themes(project)) if not no["look"] else 0, size / 1e6), "success")
    return len(names)


def date_lines(project, count):
    """themes.cfg's ``dates`` lines (PAD-2577) for the first *count* themes, the one that is worn first when two fit."""
    from ..core import theme_dates as TD
    from .stern import scene_variants as SV
    by = {n: SV.dates_of(project, n) for n in range(2, count + 1)}
    return ["dates\t%d\t%04d\t%04d" % (n, TD.day(d["from"]), TD.day(d["to"]))
            for n, d in TD.order({n: d for n, d in by.items() if d})]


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
