"""FLIPPER TECHNIQUES: a practice of flipper skills beside Practice Mode's game modes (Simon, 2026-12-12).

Simon: "another mode alongside practice called Flipper Techniques. When this is selected the player is then given the
option of Game Length Choices - 10 mins, 5 mins 1min." And for the mode itself: "For the set time the ball save will
be active, Autolaunch waits for 30 seconds. On screen show a video or animation of (for now) one of these techniques
[deadflip.com/tutorials]. Holding action button for five seconds will drop them back to the menu they came from.
Lighting: Ideally only the sling areas are normally lit, everything else is low brightness. However anything a ball
hits which has an LED close to it - that LED should flash. If you have doubt about locations just don't flash anything".

Simon's answers (2026-12-12): under PRACTICE on the start menu, a FLIPPER TECHNIQUES step beside GAME MODES; the clip
is one the owner picks (Dead Flip's GIF, with Dead Flip's OK - PAD carries no such clip of its own, and with none
picked a stand-in drawing of a post pass plays); the lights nearest the slings stay lit (Godzilla has none in its
slings: the return lanes, outlanes and the FIGHTER inserts above the flippers); and when the time is up the ball save
stops and play goes on until the ball drains, then the start menu.

It rides Practice Mode (mode_select.py): it shows while the PRACTICE MODE row is On, its game is a practice game (no
Insider Connected), and it goes back to the start menu the way the practice menu's START MENU does (the game's own
reset: no match, no high scores, no game over). The Write appends :func:`cfg_lines` to ``modeselect.cfg`` and puts
:data:`GFX_NAME` (the clip's frames and a font) beside the runtime (pad_mode_runtime.c "FLIPPER TECHNIQUES").

The project keeps its choices in the sidecar under :data:`STAGED_KEY`: ``{"on": bool, "clip": path, "name": str}``.
"""

import os

STAGED_KEY = "flipper_techniques"
#: the start menu's folder, its entries (minutes), and their words
FOLDER = "FLIPPER TECHNIQUES"
MINUTES = (10, 5, 1)
#: beside the mode runtime on the card: the clip's frames (f000...) and the screen's font
GFX_NAME = "flipper.padgfx"
GFX_FONT_PX = 72
#: the first ball waits this long in the shooter lane, then is launched for the player
LAUNCH_MS = 30000
#: Action held this long goes back to the start menu
HOLD_MS = 5000
#: the inserts left lit (by these words in their port names); every other insert is dimmed
LIT_WORDS = ("OUTLANE", "RETURN LANE", "INLANE", "SLING", "FIGHTER")
#: the clip's frames: each fitted into this box, and no more than this many bytes of pixels in all
FRAME_BOX = (420, 300)
FRAME_BYTES = 24 * 1024 * 1024
MAX_FRAMES = 200
DEFAULT_NAME = "POST PASS"
CLIP_TYPES = (("Animations", "*.gif *.webp *.png"), ("All files", "*.*"))
#: where a chosen clip is kept in the project (a neutral name: the owner's own file name stays on their PC)
CLIP_DIR = ".flipper_techniques"


def clip_path(project, st=None):
    """The full path of the project's chosen clip, or "" (the sidecar keeps it relative to the project)."""
    st = st if st is not None else load(project)
    rel = st.get("clip") or ""
    if not rel:
        return ""
    return rel if os.path.isabs(rel) else os.path.join(project, rel)


def bring_clip(project, src):
    """Copy the clip at *src* into the project (hidden data removed, core.hidden_data) and choose it; the new state."""
    from ...core import hidden_data
    why = clip_ok(src)
    if why:
        raise ValueError(why)
    ext = os.path.splitext(src)[1].lower() or ".gif"
    folder = os.path.join(project, CLIP_DIR)
    os.makedirs(folder, exist_ok=True)
    # PR #101 review: brought in beside the clip there first - *src* may be that very clip, and a copy that fails
    # leaves the old one
    new = os.path.join(folder, "new-clip" + ext)
    try:
        hidden_data.bring_in(src, new)
        for old in os.listdir(folder):
            if old.startswith("clip."):
                try:
                    os.remove(os.path.join(folder, old))
                except OSError:
                    pass
        os.replace(new, os.path.join(folder, "clip" + ext))
    finally:
        if os.path.exists(new):
            os.remove(new)
    return save(project, clip=CLIP_DIR + "/clip" + ext)


def stand_in_gif(path, name=DEFAULT_NAME):
    """The stand-in drawing as an animated GIF at *path* (the page's preview); *path*."""
    frames = stand_in(name)
    imgs = [f.convert("RGB") for f, _ms in frames]
    imgs[0].save(path, save_all=True, append_images=imgs[1:], duration=frames[0][1], loop=0)
    return path


def load(project):
    """The project's Flipper Techniques: ``{"on", "clip", "name"}`` (off, no clip and the stand-in's name when unset)."""
    st = {"on": False, "clip": "", "name": DEFAULT_NAME}
    if not project:
        return st
    from ...core import staged_changes
    try:
        raw = staged_changes.load(project).get(STAGED_KEY)
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: off
        return st
    if isinstance(raw, dict):
        st["on"] = bool(raw.get("on"))
        st["clip"] = str(raw.get("clip") or "")
        st["name"] = name_of(raw.get("name")) or DEFAULT_NAME
    return st


def save(project, **changes):
    """Change the project's Flipper Techniques (any of on, clip, name); returns the new state."""
    from ...core import staged_changes
    st = load(project)
    for k in ("on", "clip", "name"):
        if k in changes:
            st[k] = changes[k]
    st["on"] = bool(st["on"])
    st["name"] = name_of(st["name"]) or DEFAULT_NAME
    data = staged_changes.load(project)
    data[STAGED_KEY] = st
    staged_changes.save(project, data)
    return st


def name_of(text):
    """The technique's name as the screen shows it: capitals, one space between words, 32 characters at most."""
    return " ".join(str(text or "").split()).upper()[:32]


def entry_words(minutes):
    """The start menu entry for *minutes*: 10 MINUTES, 1 MINUTE."""
    return "%d MINUTE%s" % (minutes, "" if minutes == 1 else "S")


def lit_names(port_text):
    """The port's inserts that stay lit: the ones whose names hold one of :data:`LIT_WORDS`."""
    out = []
    for line in (port_text or "").splitlines():
        w = line.split(None, 3)
        if len(w) < 4 or w[0] != "lamp":
            continue
        name = w[3].split("#")[0].strip()
        if name and any(x in name.upper() for x in LIT_WORDS) and name not in out:
            out.append(name)
    return out


def clip_ok(path):
    """The clip's problem in words, or "" when it can be read."""
    if not path:
        return "No clip chosen."
    if not os.path.isfile(path):
        return "The clip is not there any more: %s" % path
    try:
        from PIL import Image
        with Image.open(path) as im:
            im.seek(0)
    except Exception:                                   # noqa: BLE001 - not a picture Pillow reads
        return "PAD cannot read this file as an animation."
    return ""


def frames_of(path):
    """``[(RGBA image, ms)]``: every frame of the animation at *path*, fitted into :data:`FRAME_BOX`."""
    from PIL import Image, ImageSequence
    out = []
    with Image.open(path) as im:
        for fr in ImageSequence.Iterator(im):
            ms = int(fr.info.get("duration") or im.info.get("duration") or 100)
            out.append((_fit(fr.convert("RGBA")), max(20, ms)))
            if len(out) >= 2000:
                break
    return out


def _fit(img):
    from PIL import Image
    bw, bh = FRAME_BOX
    k = min(bw / img.width, bh / img.height, 1.0)
    if k < 1.0:
        img = img.resize((max(1, int(img.width * k)), max(1, int(img.height * k))), Image.LANCZOS)
    return img


def thin(frames, budget=FRAME_BYTES, most=MAX_FRAMES):
    """Every n-th frame, n as small as keeps the pixels within *budget* bytes and *most* frames; each kept frame
    lasts as long as the ones dropped beside it, so the clip runs at its own speed. ``(frames, ms each)``."""
    if not frames:
        return [], 100
    total_ms = sum(ms for _f, ms in frames)
    size = max(f.width * f.height * 4 for f, _ms in frames)
    step = 1
    while (len(frames) + step - 1) // step > most or ((len(frames) + step - 1) // step) * size > budget:
        step += 1
    kept = [f for f, _ms in frames[::step]]
    return kept, max(20, int(round(total_ms / len(kept))))


def stand_in(name=DEFAULT_NAME):
    """``[(RGBA image, ms)]``: PAD's own drawing of a post pass, for a project with no clip chosen. The ball rests on
    the raised left flipper, the flipper drops, the ball rolls onto the left slingshot's post and bounces across to the
    right flipper, which catches it."""
    from PIL import Image, ImageDraw
    w, h = 560, 400                                      # drawn at this size, fitted into FRAME_BOX
    lp, rp = (170, 330), (390, 330)                     # the flippers' pivots
    post = (122, 268)                                    # the left sling's bottom post
    out = []

    def flipper(d, pivot, up, left):
        import math
        ang = math.radians(-25 if up else 28)
        dx = math.cos(ang) * 95
        dy = math.sin(ang) * 95
        tip = (pivot[0] + dx, pivot[1] + dy) if left else (pivot[0] - dx, pivot[1] + dy)
        d.line([pivot, tip], fill=(230, 230, 240, 255), width=18)
        d.ellipse([pivot[0] - 11, pivot[1] - 11, pivot[0] + 11, pivot[1] + 11], fill=(230, 230, 240, 255))
        return tip

    def path(t):
        """the ball at t in 0..1, and whether each flipper is up"""
        if t < 0.25:                                     # cradled on the left flipper
            return (232, 288), True, False
        if t < 0.45:                                     # the left flipper drops: the ball rolls down to the post
            k = (t - 0.25) / 0.2
            return (232 + (post[0] + 14 - 232) * k, 288 + (post[1] + 22 - 288) * k), False, False
        if t < 0.75:                                     # off the post, across to the right flipper
            k = (t - 0.45) / 0.3
            x = post[0] + 14 + (322 - post[0] - 14) * k
            y = post[1] + 22 - 40 * 4 * k * (1 - k) + (300 - post[1] - 22) * k
            return (x, y), False, k > 0.8
        return (322, 290), False, True                   # caught on the right flipper

    n = 40
    for i in range(n):
        t = i / n
        img = Image.new("RGBA", (w, h), (12, 16, 30, 255))
        d = ImageDraw.Draw(img)
        d.polygon([(60, 140), (92, 140), (140, 262), (122, 280)], outline=(90, 120, 200, 255), width=4)   # left sling
        d.polygon([(500, 140), (468, 140), (420, 262), (438, 280)], outline=(90, 120, 200, 255), width=4)
        d.ellipse([post[0] - 9, post[1] - 9, post[0] + 9, post[1] + 9], fill=(255, 200, 40, 255))
        ball, lup, rup = path(t)
        flipper(d, lp, lup, True)
        flipper(d, rp, rup, False)
        d.ellipse([ball[0] - 14, ball[1] - 14, ball[0] + 14, ball[1] + 14], fill=(200, 200, 210, 255),
                  outline=(255, 255, 255, 255))
        d.text((16, 12), "%s (STAND-IN)" % name_of(name), fill=(255, 200, 40, 255))
        out.append((_fit(img), 120))
    return out


def write_set(path, frames, ms):
    """The card's :data:`GFX_NAME` at *path*: pictures ``f000``... (one a frame) and the font ``flipper``."""
    from . import gfx_set
    from . import video_mode_build as VMB
    font = None
    for face in [f for f in VMB.PROMPT_FACES if os.path.isfile(f)] + [None]:
        try:
            font = gfx_set.ttf_font(face, GFX_FONT_PX, name="flipper")
            break
        except Exception:                               # noqa: BLE001 - a face that does not load: the next
            continue
    pics = [("f%03d" % i, f) for i, f in enumerate(frames)]
    gfx_set.write(path, pics, fonts=[font] if font else [])
    return len(pics), ms


def cfg_lines(lit, frames, ms, name, minutes=MINUTES):
    """The lines :func:`.mode_select.cfg_text`'s file takes for Flipper Techniques (pad_mode_runtime.c ftq_arm)."""
    out = ["ftq_gfx %s" % GFX_NAME, "ftq_frames %d %d" % (int(frames), int(ms)), "ftq_name %s" % name_of(name),
           "ftq_launch %d" % LAUNCH_MS, "ftq_hold %d" % HOLD_MS]
    if lit:
        out.append("ftq_lit %s" % ",".join(lit))
    out += ["ftq_time %d" % m for m in minutes]
    return "\n".join(out) + "\n"


def build(project, work, port_text, log=None):
    """The card's Flipper Techniques in *work*: its :data:`GFX_NAME` and the cfg lines (:func:`cfg_lines`), or ""
    when the project has it off. *log*: ``(text, level)``."""
    st = load(project)
    if not st["on"]:
        return ""
    say = log or (lambda *_a: None)
    frames = None
    used = False
    clip = clip_path(project, st)
    if clip:
        why = clip_ok(clip)
        if why:
            say("Flipper Techniques: %s A stand-in drawing plays instead." % why, "warning")
        else:
            try:
                frames = frames_of(clip)
                used = bool(frames)
            except Exception as e:                      # noqa: BLE001 - a clip that does not decode
                say("Flipper Techniques: the clip could not be read (%s). A stand-in drawing plays instead." % e,
                    "warning")
    if not frames:
        frames = stand_in(st["name"])
    kept, ms = thin(frames)
    n, ms = write_set(os.path.join(work, GFX_NAME), kept, ms)
    lit = lit_names(port_text)
    say("Flipper Techniques: %s under PRACTICE on the start menu (%s), %d frames of %s, %d inserts kept lit."
        % (FOLDER, ", ".join(entry_words(m) for m in MINUTES), n,
           "the chosen clip" if used else "the stand-in drawing", len(lit)), "info")
    return cfg_lines(lit, n, ms, st["name"])
