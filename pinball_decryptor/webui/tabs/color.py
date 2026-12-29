"""The Color profile tab (PAD-305): the colour correction a project's build
applies so the machine's display shows what the PC does.

A STAGED CHANGE OF THE PROJECT, like every other Replace tab's: the profile
the controls show is saved in the project's ``.staged_changes.json``
(core/colour_profile.py ``store``) the moment it changes, the Write tab lists
it as pending, the next build or Emulate Start applies it, and Revert all
clears it.  "No change" is the off state; there is no separate switch.
Save a copy / Load move a profile between projects (one per machine).
SAVED PROFILES (PAD-360): the list beside them is the profile files in the
folder they last used and in PAD's own Color profiles folder (Save a copy's
first stop), by file name; picking one loads it.  The list, and the starting
points, show which one is in use.
"See it in the emulator" hands the Emulate tab a run of this project's edits
with the profile, restarting a running game.  (Never "Try it": that is the
preview-gated mode maker's word, and this tab is public.)

TWO PROFILES ON SPIKE 2 (PAD-312).  Where the game draws everything through
the profile, the tab has two modes: "Whole screen" (the profile above) and
"Chosen files", a second profile (core/colour_profile.py ``asset_profile``,
Recommended until changed) baked into the replaced pictures and videos and
the pictures added in Scenes that are switched on.  The mode's switches are
the two tab-wide boxes here; each file's own switch is on the Images and
Video tabs and in the Scenes layers.  The same sliders, preview, Save a
copy and Load serve whichever mode is showing.

THE MACHINE SCREEN (PAD-324).  A third Spike 2 mode: not a correction but
the screen itself, what the machine does to what it is given.  Only the
Scenes preview's "As on the machine" uses it; nothing is written to the
card, the Write tab lists nothing, and Revert all leaves it (it describes
the user's machine, not a change to the card).  Until one is stored the
mode shows the individual files profile, undone, which is what Scenes uses.

ONE PROFILE PER FILE (PAD-368, DragonRR).  With a file clicked on the Images
or Video tab or a layer in Scenes while the Color profiles bar is open there,
the bar's Files mode is THAT file's profile (``set_file``): what it shows is
the profile baked into it now, and a change gives the file a profile of its
own (core/colour_profile.py ``store_own_profile``), attaching it if its
switch was off.  "Same as the other files" drops it again.  With no file
picked, and always on the Color profile tab itself, Files is the project's
individual files profile, which every file without its own gets.

APPLY TO ALL (PAD-439, PAD-462, DragonRR).  On the Images and Video tabs the
bar's file line has two: "Apply to all profiled images / videos", every file
of that kind with a color profile attached, and "Apply to all images /
videos", every one that is not locked (each replaced one, and the game's own
ones unlocked), attached.  After an "Are you sure?" each gets what the file
on show has, its own profile or none (``apply_to_all``).  It is one Undo step
on the file on show, switches and all.

SEVERAL FILES AT ONCE (PAD-462, DragonRR).  With several clips selected on
the Video tab the bar's Files mode is on all of them that are not locked
(``set_file``'s *more*): a change gives each one the profile and attaches
it, one Undo step, and the clip on the players is shown with it.  PAD-463:
the same for several pictures selected on the Images tab.

ALL IMAGES / ALL VIDEOS (PAD-463, DragonRR).  The Which files card (this
tab's Files mode, and the bar's with no file picked) had two boxes, "Every
replaced picture" and "Every replaced video".  They are two buttons now:
every image (or video) that is not locked gets the individual files profile,
attached, after an "Are you sure?" (``apply_to_all`` with a *kind*), one
Undo step.  The stored boxes still count where a project has them ticked.

LINES OF TEXT TOO (PAD-471, DragonRR: "set ALL images and text to BW", and a
plain green line stayed green).  A line's colour is its own, so All images
never reached it.  The Scenes bar's file line on a line of text has Apply to
all profiled lines of text / Apply to all lines of text, and Which files has
All text: every line in every scene that is not locked (``_TextLines``).  A
line in a font with colours of its own whose pictures carry the profile on
the Images tab is corrected with its font already, and is left as it is.

RECOMMENDED FOLLOWS THE SCREEN (PAD-346).  On Spike 2 the overlay's and the
individual files' Recommended is the Machine screen on show, undone
(core/colour_profile.py ``recommended``), worked out again whenever the
screen changes and shown on the same sliders, ranges and curves, so moving
one starts from exactly what it was.  Picking it stores "follow the screen"
rather than numbers; moving a slider stores numbers again ("My profile").

COLOR RANGES AND CURVES (PAD-339, PAD-343).  First the machine screen's
alone, now every mode's: the files bake them (Pillow, ffmpeg .cube tables)
and the Spike 2 overlay draws them in its shaders (shader_profile
``extras_glsl``), so the same cards show whichever mode is open.

The PREVIEW is drawn by the page itself (static/js/tabs/color.js) with the
same maths, so a slider moves the picture as it is dragged; this side only
says which picture: a test card PAD draws, or one of the user's own.
"""

import base64
import io
import json
import logging
import os
import time

from .base import TabService, rpc
from .. import compat
from ...core import colour_profile as cp
from ...core import config, staged_changes

log = logging.getLogger(__name__)

#: limits of the page's controls: the whole range a file accepts (PAD-338)
LIMITS = cp.LIMITS

#: Undo (PAD-354): moves of one slider closer together than this are one step
UNDO_GROUP_S = 1.5
#: and no more steps than this are kept per profile
UNDO_MAX = 100

_CARD_CACHE = []

#: the browse key Save a copy and Load share, so the list follows them
BROWSE_KEY = "colour_profile"


#: PAD-2618: what the page's controls are named after (data-cp in color.js)
CONTROLS = ("name", "gamma", "gain", "brightness", "contrast", "saturation", "lift", "ranges", "curves")


def moved_controls(was, now):
    """The controls whose value differs between two profiles as published: "brightness", "gamma.0" (red),
    "ranges.1.3" (the second color range's hue shift), "ranges.2" (a range that came), "ranges" (one that went),
    "curves.r"."""
    out = []
    for key in CONTROLS:
        a, b = was.get(key), now.get(key)
        if a == b:
            continue
        if key in ("gamma", "gain") and a and b:
            out += ["%s.%d" % (key, i) for i in range(len(b)) if i >= len(a) or a[i] != b[i]]
        elif key == "curves":
            a, b = a or {}, b or {}
            out += ["curves.%s" % ch for ch in ("rgb", "r", "g", "b") if a.get(ch) != b.get(ch)]
        elif key == "ranges":
            a, b = a or [], b or []
            if len(a) == len(b):
                out += ["ranges.%d.%d" % (i, j) for i in range(len(b)) for j in range(len(b[i])) if a[i][j] != b[i][j]]
            else:
                out += ["ranges.%d" % i for i in range(len(b)) if b[i] not in a] or ["ranges"]
        else:
            out.append(key)
    return out


def default_profiles_dir():
    """PAD's own Color profiles folder: where Save a copy goes the first
    time, and always listed (PAD-360)."""
    return os.path.join(os.path.dirname(config.SETTINGS_FILE),
                        "Color profiles")


#: the test card's patches (PAD-864: shared with the AI template, which
#: names each one's exact color so a photo of the card on the machine can be
#: read against them): grey steps, full and half colors, dark sea tones,
#: skin tones, then a smooth black-to-white ramp
CARD_SIZE = (640, 400)
CARD_GREYS = [0, 8, 16, 24, 32, 48, 64, 80, 96, 112, 128, 160, 192, 224,
              240, 255]
CARD_FULL = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (0, 255, 255),
             (255, 0, 255), (255, 255, 0)]
CARD_SEA = [(8, 24, 40), (8, 32, 56), (12, 48, 80), (16, 64, 104),
            (24, 80, 128), (32, 96, 152)]
CARD_SKIN = [(255, 224, 196), (234, 192, 160), (198, 145, 110),
             (160, 105, 75), (110, 70, 50), (70, 45, 32)]


def card_bytes():
    """The test card as PNG bytes."""
    from PIL import Image, ImageDraw
    w, h = CARD_SIZE
    im = Image.new("RGB", (w, h), (24, 24, 24))
    d = ImageDraw.Draw(im)
    x0, cw = 16, (w - 32)
    step = cw / len(CARD_GREYS)
    for i, v in enumerate(CARD_GREYS):
        d.rectangle([x0 + i * step, 16, x0 + (i + 1) * step - 1, 76],
                    fill=(v, v, v))
    step = cw / len(CARD_FULL)
    for i, c in enumerate(CARD_FULL):
        half = tuple(v // 2 for v in c)
        d.rectangle([x0 + i * step, 88, x0 + (i + 1) * step - 1, 138], fill=c)
        d.rectangle([x0 + i * step, 140, x0 + (i + 1) * step - 1, 190],
                    fill=half)
    for y, colours in ((202, CARD_SEA), (254, CARD_SKIN)):
        step = cw / len(colours)
        for i, c in enumerate(colours):
            d.rectangle([x0 + i * step, y, x0 + (i + 1) * step - 1, y + 48],
                        fill=c)
    for x in range(cw):
        v = round(x * 255 / (cw - 1))
        d.line([x0 + x, 314, x0 + x, 384], fill=(v, v, v))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def test_card_png():
    """A small display test card (grey steps, full and half colours, dark
    sea tones, a smooth ramp and skin tones): the shades a display gets
    wrong first.  Drawn here, so it ships with nothing of anyone else's."""
    if _CARD_CACHE:
        return _CARD_CACHE[0]
    _CARD_CACHE.append("data:image/png;base64,"
                       + base64.b64encode(card_bytes()).decode())
    return _CARD_CACHE[0]


def _rgb(c):
    return "%d %d %d" % tuple(c)


def template_text():
    """PAD-864 (DragonRR): a color profile file to hand to an AI with a
    photo of the test card on the machine.  Every line but the values is a
    comment, so Load reads the file as it is (it changes nothing until the
    numbers do) and an AI has all it needs: what each number does, in what
    order, its limits, and the test card's exact colors."""
    lim = cp.LIMITS
    rl = cp.RANGE_LIMITS
    full = ", ".join("%s %s" % (n, _rgb(c)) for n, c in zip(
        ("red", "green", "blue", "cyan", "magenta", "yellow"), CARD_FULL))
    half = ", ".join(_rgb(tuple(v // 2 for v in c)) for c in CARD_FULL)
    lines = [
        "# Pinball Asset Decryptor color profile TEMPLATE",
        "#",
        "# For an AI (or you) to fill in.  Change the numbers at the bottom,",
        "# save the file as plain text (.txt), then on PAD's Color profile tab",
        "# press Load a profile file... and pick it.",
        "#",
        "# WHAT IT IS FOR",
        "# A pinball machine's screen does not show colors the way a PC",
        "# monitor does.  This profile is a CORRECTION: PAD shifts colors the",
        "# opposite way to the machine's screen, so the screen shifts them",
        "# back to what was made on the PC.  Example: if the machine shows",
        "# grey 128 as 164 187 226 (too bright, too blue), the profile must",
        "# darken the middle shades, blue most of all.",
        "# Loaded in PAD's Machine screen mode it is read the other way round:",
        "# as what the screen does to each color, not a correction.",
        "#",
        "# HOW TO MAKE ONE",
        "# 1. Put PAD's test card (Download test card... on the Color profile",
        "#    tab) in a scene, build, and show it on the machine.",
        "# 2. Photograph the machine's screen straight on, in a dim room,",
        "#    with no flash.  Hand the AI the photo, the test card PNG and",
        "#    this file.",
        "# 3. Compare each patch in the photo with its true color below and",
        "#    pick numbers that undo the difference.  A phone photo is not a",
        "#    color meter: judge the patches against each other (greys that",
        "#    turn blue, dark steps that merge, middle shades too bright).",
        "#",
        "# THE TEST CARD (%d x %d PNG; exact colors as red green blue, 0-255)"
        % CARD_SIZE,
        "#   row 1, 16 grey steps, left to right: %s" % " ".join(
            str(v) for v in CARD_GREYS),
        "#   row 2, full colors: %s" % full,
        "#   row 3, the same colors at half: %s" % half,
        "#   row 4, dark sea blues: %s" % ", ".join(
            _rgb(c) for c in CARD_SEA),
        "#   row 5, skin tones: %s" % ", ".join(_rgb(c) for c in CARD_SKIN),
        "#   row 6, a smooth ramp from black (left) to white (right)",
        "#   background: 24 24 24",
        "#",
        "# THE MATHS, in this order, on each pixel (values 0-255, no linear",
        "# light).  Three numbers on a line = red green blue.",
        "#   1. saturation: mix toward the pixel's grey (0.299 R + 0.587 G +",
        "#      0.114 B); 1 = unchanged, 0 = black and white, above 1 = more.",
        "#   2. each channel: x = clip(v / 255 * gain, 0, 1), then",
        "#      out = 255 * (lift + (1 - lift) * x ^ gamma).",
        "#      gamma above 1 darkens the middle shades, below 1 brightens",
        "#      them; gain 0.9 = 10% less of that color, even in white;",
        "#      lift raises the darkest shades (0.05 = black becomes 13).",
        "#      brightness b and contrast c (1 = unchanged) are folded in",
        "#      first: gain becomes b * 2 * 0.5^(1/c) * gain^(1/c) and gamma",
        "#      becomes gamma * c.",
        "#   3. color ranges (optional): range = hue width soft shift",
        "#      saturation brightness protect.  One band of hues (degrees: 0",
        "#      red, 120 green, 240 blue), its width and soft edge in degrees,",
        "#      the hue shift in degrees, its saturation and brightness",
        "#      (1 = unchanged), and how much color a pixel needs before it is",
        "#      touched (0.15 = greys and near-greys left alone).  At most %d."
        % cp.MAX_RANGES,
        "#   4. curves (optional): curve_rgb on all three, then curve_red,",
        "#      curve_green, curve_blue = in out, in out, ... (points 0-255,",
        "#      at most %d, a smooth curve through them)." % cp.MAX_POINTS,
        "#",
        "# LIMITS (a number outside them is refused when the file is loaded)",
    ]
    for k in ("gamma", "gain", "lift", "saturation", "brightness",
              "contrast"):
        lines.append("#   %-11s %g to %g" % (k, lim[k][0], lim[k][1]))
    lines.append("#   range       hue %g-%g, width %g-%g, soft %g-%g, "
                 "shift %g to %g," % (rl["hue"] + rl["width"] + rl["soft"]
                                       + rl["shift"]))
    lines.append("#               saturation %g-%g, brightness %g-%g, "
                 "protect %g-%g" % (rl["saturation"] + rl["brightness"]
                                    + rl["protect"]))
    lines += [
        "#",
        "# Lines starting with # are notes and are ignored.  Take the # off",
        "# the range and curve examples to use them.  As it is, this file",
        "# changes nothing.",
        "",
        "name = My machine",
        "gamma = 1.00 1.00 1.00",
        "gain = 1.00 1.00 1.00",
        "lift = 0.00 0.00 0.00",
        "saturation = 1.00",
        "brightness = 1.00",
        "contrast = 1.00",
        "# range = 200 60 30 0 1 1 0.15",
        "# curve_rgb = 0 0, 128 128, 255 255",
        "",
    ]
    return "\n".join(lines)


def _values(p):
    """A profile's numbers as the page's maths takes them."""
    return dict(gamma=list(p.gamma), gain=list(p.gain), lift=max(p.lift),
                saturation=p.saturation, brightness=p.brightness,
                contrast=p.contrast, ranges=[list(r) for r in p.ranges],
                curves={ch: [list(pt) for pt in pts] for ch, pts in p.curves})


#: PAD-864: the previews whose Machine screen switch the tab's own box sets:
#: (service, its place in the remembered switches)
SCREEN_LOOKS = (("text_scenes", "scenes"), ("images", "images"),
                ("video", "video"))


def _clamp(key, v):
    lo, hi = LIMITS[key]
    return min(max(float(v), lo), hi)


class _TextLines:
    """PAD-471: the lines of text in Scenes as Apply to all reaches them, the
    way the Images and Video tabs answer for their files (``color_targets``,
    ``put_color_switches``): every scene of the project, open in Scenes or
    not."""

    def __init__(self, tab):
        self.tab = tab
        #: lines "all" left out the last time it was asked: in a font whose
        #: pictures have the profile attached, so corrected already
        self.left_out = 0

    def color_targets(self, scope="profiled"):
        """``{rel: attached}``: "profiled", the lines with a color profile
        attached; "all", every line that is not locked, but for one its
        font's pictures already give the profile on show (counted in
        :attr:`left_out`).  PAD-568 (DragonRR): one they give another, No
        change on Black and white pictures, is counted in: it gets its own."""
        from ...plugins.stern import text_colour
        self.left_out = 0
        assets = self.tab._project
        if not (assets and os.path.isdir(assets)):
            return {}
        data = staged_changes.peek(assets)
        resolve, want = None, None
        out = {}
        for rel, sw in text_colour.every_line(assets, data=data).items():
            if sw.get("on"):
                out[rel] = True
            elif scope == "all":
                if sw.get("font_on"):
                    if resolve is None:
                        resolve = cp.asset_resolver(assets, data, identity=True)
                        want = self.tab._shown().key()
                    if all(p is not None and p.key() == want
                           for p in text_colour.font_looks(sw, data, resolve, assets, identity=True)):
                        self.left_out += 1
                        continue
                out[rel] = False
        return out

    def put_color_switches(self, switches):
        """Lines' own switches set at once; returns what each was.  Scenes
        and the Write tab follow (the caller tells Scenes to draw again)."""
        from ...plugins.stern import text_colour
        before = text_colour.put_line_switches(self.tab._project, switches)
        if before:
            for ns, name in (("text", "scenes_lines_changed"),
                             ("write", "_maybe_rescan_write_preview")):
                try:
                    fn = getattr(self.tab.window.service(ns), name, None)
                except Exception:                       # noqa: BLE001
                    fn = None
                if fn is not None:
                    try:
                        fn()
                    except Exception:                   # noqa: BLE001
                        log.exception("color profile lines %s.%s", ns, name)
        return before


class ColorTab(TabService):
    ns = "color"
    key = "Color Profile"
    label = "Color profile"
    group = "Replace"
    icon = "palette"

    def __init__(self, window):
        super().__init__(window)
        self._prof = None            # the project's profile (None = No change)
        self._asset = None           # the chosen-files profile (PAD-312)
        self._screen = None          # the machine screen (PAD-324)
        self._screen_stored = False
        self._mode = "display"       # "display" | "assets" | "screen"
        self._on_display = False
        self._rev = 0
        self._sample = "card"
        self._project = ""
        self._unread = False         # PAD-1546: a change waits for a tab that shows it
        self._mark_seq = 0           # PAD-2618: what the last Undo or Redo moved (core/undomark.js)
        self.set(undo_mark={"seq": 0, "keys": []})
        self._undo = {}              # PAD-354: {stored key: [what it was, ...]}
        self._redo = {}
        self._last_move = {}         # {stored key: (slider, time)}: one drag = one step
        self._file = None            # PAD-368: {kind, rel, label, attach} the bar is on
        #                              (PAD-462: "more", the other files selected with it)
        self._switched = {}          # PAD-462: switches the last change to them attached
        self._lines = _TextLines(self)   # PAD-471: Apply to all lines of text
        self._targets_rev = 0        # a tab has read the project's files: the page counts the Copy again
        self.set(targets_rev=0)
        self.set(sample="card", sample_url="", sample_path="", samples=[],
                 problems=[], rev=0, active=False, project="",
                 has_project=False, try_note="", mode="display",
                 per_file=False, all_images=False, all_videos=False,
                 asset_counts={"images": 0, "videos": 0, "added": 0},
                 asset_active=False, file=None, theme_look=0,
                 own_names={"images": {}, "videos": {}, "text": {}})

    # -- the project ---------------------------------------------------------
    def _assets(self):
        var = getattr(self.window, "write_assets_var", None)
        try:
            return (var.get() or "").strip() if var is not None else ""
        except Exception:                               # noqa: BLE001
            return ""

    def _load(self):
        """Read the project's staged profile into the controls."""
        assets = self._assets()
        if assets != self._project:
            self._undo, self._redo, self._last_move = {}, {}, {}
        self._project = assets
        prof = None
        asset = None
        screen, stored = None, False
        if assets and os.path.isdir(assets):
            try:
                prof = cp.for_project(assets)
                asset = cp.asset_profile(assets)
                screen, stored = cp.screen_shown(assets)
            except Exception:                           # noqa: BLE001
                log.exception("color profile load")
        self._prof = prof
        self._asset = asset
        self._screen = screen
        self._screen_stored = stored
        self._rev += 1
        self._publish(problems=[])

    def _per_file(self):
        """Is the bar's Files mode there: on a machine that colors what it draws, and on the Themes tab on every maker
        with themes (PAD-2572), where it is a theme's video look."""
        return self._on_display or self._theme_bar is not None

    def _assets_mode(self):
        return self._mode == "assets" and self._per_file()

    def _screen_mode(self):
        return self._mode == "screen" and self._on_display

    def _file_mode(self):
        """Files mode on one file (PAD-368): ``(kind, rel)`` or ``None``."""
        f = self._file
        if not (f and self._assets_mode() and self._project
                and os.path.isdir(self._project)):
            return None
        return f["kind"], f["rel"]

    def _file_rels(self):
        """PAD-462: every file the bar's Files mode is on (several clips
        selected together), the one on show first; ``[]`` with none."""
        fm = self._file_mode()
        if fm is None:
            return []
        return [fm[1]] + list(self._file.get("more") or [])

    def _own(self):
        """The file on show's own profile, or ``None`` (it gets the
        project's)."""
        fm = self._file_mode()
        if fm is None:
            return None
        try:
            own = cp.own_profile(self._project, *fm)
            if own is None and fm[0] == "images":
                # a theme's picture with no profile of its own has theme 1's (Simon: themes, scene_variants)
                from ...plugins.stern import scene_variants as SV
                n, base = SV.split_theme_key(fm[1])
                # (Simon, 2026-11-19: not a picture the theme picked itself - that one is new, so raw)
                if n > 1 and SV.theme_falls_back(self._project, n, base):
                    own = cp.own_profile(self._project, "images", base)
            return own
        except Exception:                               # noqa: BLE001
            log.exception("color profile own")
            return None

    def _shown(self):
        if self._screen_mode():
            return self._screen or cp.SCREEN_PRESETS[0][1]
        if self._assets_mode():
            own = self._own()
            if own is not None:
                return own
            return self._asset or cp.recommended(self._project, files=True)
        return self._prof or cp.Profile(name="No change")

    def _follows(self):
        """Is the mode on show the Recommended one following the machine
        screen (PAD-346)?"""
        assets = self._project
        if not (self._on_display and assets and os.path.isdir(assets)):
            return False
        try:
            fm = self._file_mode()
            if fm is not None and self._own() is not None:
                return cp.own_follows_screen(assets, *fm)
            if self._assets_mode():
                return not cp.asset_stored(assets)
            if not self._screen_mode():
                return cp.follows_screen(assets)
        except Exception:                               # noqa: BLE001
            log.exception("color profile follows")
        return False

    def _asset_state(self, assets):
        """The chosen-files mode's switches and counts for the page."""
        out = {"all_images": False, "all_videos": False,
               "asset_counts": {"images": 0, "videos": 0, "added": 0, "text": 0},
               "asset_active": False}
        if not (assets and os.path.isdir(assets)):
            return out
        try:
            st = cp.asset_settings(assets)
            out["all_images"] = st["all_images"]
            out["all_videos"] = st["all_videos"]
            out["asset_counts"] = cp.asset_counts(assets)
            out["asset_active"] = cp.asset_active(assets) is not None
        except Exception:                               # noqa: BLE001
            log.exception("color profile switches")
        return out

    # -- saved profiles (PAD-360) --------------------------------------------
    def _profile_folders(self):
        """The folders the Saved profiles list is read from: the one Save a
        copy / Load last used, then PAD's own."""
        out = []
        try:
            last = self.window.last_browse_dir(BROWSE_KEY)
        except Exception:                               # noqa: BLE001
            last = ""
        for d in (last, default_profiles_dir()):
            if d and os.path.isdir(d) and not any(
                    os.path.normcase(os.path.abspath(d))
                    == os.path.normcase(os.path.abspath(o)) for o in out):
                out.append(d)
        return out

    def _preset_on(self, p, assets, in_use=True):
        """The starting point the profile on show is, or "".  PAD-1217: in
        the Files mode none is lit while nothing is attached (a file whose
        switch is off, or the project's files profile never picked and on
        no file): the Recommended one waiting there is not in use."""
        ok = bool(assets and os.path.isdir(assets))
        if not in_use and self._assets_mode() and (
                self._file_mode() is not None
                or not (ok and cp.asset_stored(assets))):
            return ""
        try:
            if self._screen_mode():
                if ok and cp.screen_follows(assets):
                    return "follow"
                if not self._screen_stored:
                    return "screen_recommended"
                table = cp.SCREEN_PRESETS
            else:
                if self._assets_mode():
                    if self._follows():
                        return "recommended"
                elif self._prof is None:
                    return "none"
                elif self._on_display and ok and cp.follows_screen(assets):
                    return "recommended"
                table = cp.PRESETS
        except Exception:                               # noqa: BLE001
            log.exception("color profile starting point")
            return ""
        for k, prof in table:
            if prof is None or (k == "recommended" and self._on_display):
                continue
            if (prof.is_identity() and p.is_identity()) or (
                    prof.name == p.name and cp.same_numbers(prof, p)):
                return k
        return ""

    def _saved_state(self, p):
        """The Saved profiles list and the one in use: the file whose
        numbers the profile on show has, its own name first."""
        try:
            saved = cp.saved_profiles(self._profile_folders())
        except Exception:                               # noqa: BLE001
            log.exception("color profile saved list")
            saved = []
        same = [(n, path, prof) for n, path, prof in saved
                if cp.same_numbers(prof, p)]
        pick = next((path for n, path, prof in same
                     if p.name in (prof.name, n)), "")
        if not pick and same and p.name not in ("", "No change"):
            pick = same[0][1]
        return [{"value": path, "label": n} for n, path, _p in saved], pick

    def _file_state(self):
        """The file the bar's Files mode is on (PAD-368), for the page."""
        f = self._file
        if not f or self._file_mode() is None:
            return None
        rels = self._file_rels()
        # its OWN profile, not the one shown: a theme's picture shows theme 1's until it has one of its own
        try:
            mine = cp.own_profile(self._project, f["kind"], f["rel"]) is not None
        except Exception:                               # noqa: BLE001
            mine = self._own() is not None
        own_n = int(mine)
        if len(rels) > 1:
            m = self._raw(staged_changes.peek(self._project),
                          "files\n" + f["kind"])
            own_n = sum(1 for r in rels if (
                cp.own_profile(self._project, f["kind"], r) is not None if cp.theme_look_key(r)
                else isinstance(m, dict) and r in m))
        # a theme's picture: the profile theme 1 gives it - what "Same as theme 1" lands on (Simon)
        # - but a picture the theme chose itself is a new picture and falls back to the shared files profile instead
        # (scene_variants.theme_falls_back), so the bar must not say "theme 1's" for it (PR #39 review)
        base_name, falls_back = "", True
        try:
            from ...plugins.stern import scene_variants as SV
            n_t, base = SV.split_theme_key(f["rel"])
            # a theme's video look (the Themes tab, 2026-12-16) is no picture of theme 1's: it falls back to the
            # shared files profile like any clip, so the bar words it as a file of its own
            if n_t > 1 and base != SV.THEME_VIDEO_REL:
                falls_back = bool(self._project) and SV.theme_falls_back(self._project, n_t, base)
                own1 = cp.own_profile(self._project, f["kind"], base) if falls_back else None
                base_name = (own1 or self._asset or cp.recommended(self._project, files=True)).label()
        except Exception:                               # noqa: BLE001
            base_name, falls_back = "", True
        out = {"kind": f["kind"], "rel": f["rel"], "label": f["label"],
               "on": f.get("on"), "own": mine,
                "count": len(rels), "own_n": own_n}
        if base_name:
            out["base_name"] = base_name                # (only a theme's picture has one)
            out["falls_back"] = falls_back
        return out

    def _skips_plain(self):
        """Files with no color profile attached skip the Machine screen in
        the previews (PAD-325; the gear menu's until PAD-844)."""
        var = getattr(self.window, "scenes_own_colours_var", None)
        try:
            return bool(var.get()) if var is not None else False
        except Exception:                               # noqa: BLE001
            return False

    @rpc
    def set_screen_skips_plain(self, on):
        """The Machine screen mode's "Files with no color profile attached
        skip the Machine screen" box (moved here from the gear, PAD-844)."""
        if bool(on) != self._skips_plain():
            toggle = getattr(self.window, "settings_actions", {}).get(
                "toggle_scenes_own_colours")
            if toggle is not None:
                toggle(self.window)
        self.set(screen_skips_plain=self._skips_plain())
        return self._skips_plain()

    def _publish(self, problems=None):
        p = self._shown()
        saved, saved_on = self._saved_state(p)
        assets = self._project
        state = self._asset_state(assets)
        fstate = self._file_state()
        try:
            own_names = cp.own_profile_names(
                assets if assets and os.path.isdir(assets) else "")
        except Exception:                               # noqa: BLE001
            log.exception("color profile own names")
            own_names = {"images": {}, "videos": {}, "text": {}}
        if self._screen_mode():
            active = self._screen_stored
        elif fstate is not None:
            active = bool(fstate["on"] and not p.is_identity())
        elif self._assets_mode():
            active = bool(state["asset_active"]
                          and sum(state["asset_counts"].values()))
        else:
            active = self._prof is not None
        # PAD-1217: the profile this mode really applies now, by name, or ""
        # when it applies none (the Start from row's In use / None set)
        if self._screen_mode():
            in_use = p.label()
        elif fstate is not None:
            in_use = p.label() if fstate["on"] is not False else ""
        else:
            in_use = p.label() if active else ""
        if self._screen_mode():
            presets = [{"key": k,
                        "label": cp.SCREEN_PRESET_LABELS.get(k)
                        or (v.name if v is not None else k),
                        "tip": cp.SCREEN_PRESET_TIPS.get(k, "")}
                       for k, v in cp.SCREEN_PRESETS]
        else:
            tips = dict(cp.PRESET_TIPS)
            if self._on_display:
                tips.update(cp.PRESET_TIPS_SPIKE2)
            presets = [{"key": k, "label": v.name, "tip": tips.get(k, "")}
                       for k, v in cp.PRESETS]
        values = dict(
            name=p.name, gamma=list(p.gamma), gain=list(p.gain),
            lift=max(p.lift), saturation=p.saturation,
            brightness=p.brightness, contrast=p.contrast, rev=self._rev,
            ranges=[list(r) for r in p.ranges],
            curves={ch: [list(pt) for pt in pts] for ch, pts in p.curves},
            active=active, mode=self._mode if self._per_file() else "display",
            per_file=self._per_file(),
            display_active=self._prof is not None,
            display_name=self._prof.label() if self._prof is not None else "",
            asset_name=(self._asset
                        or cp.recommended(assets, files=True)).label(),
            follows_screen=self._follows(),
            screen_stored=self._screen_stored,
            screen_skips_plain=self._skips_plain(),
            screen_look=self._screen_look(), after=self._after(),
            screen_name=(self._screen or cp.SCREEN_PRESETS[0][1]).label(),
            screen_follow=bool(self._screen_mode() and assets
                               and os.path.isdir(assets)
                               and cp.screen_follows(assets)),
            project=assets, file=fstate, own_names=own_names,
            theme_look=self._theme_bar or 0,
            **state,
            has_project=bool(assets and os.path.isdir(assets)),
            presets=presets,
            preset_on=self._preset_on(p, assets, bool(in_use)),
            in_use=in_use,
            saved=saved, saved_on=saved_on,
            parts=self._parts(assets),
            limits={k: list(v) for k, v in LIMITS.items()},
            range_limits={k: list(v) for k, v in cp.RANGE_LIMITS.items()},
            range_new=dict(cp.RANGE_NEW), max_ranges=cp.MAX_RANGES,
            max_points=cp.MAX_POINTS,
            can_undo=bool(self._undo.get(self._mode_key())),
            can_redo=bool(self._redo.get(self._mode_key())))
        if problems is not None:
            values["problems"] = list(problems)
        self.set(**values)

    def _parts(self, assets):
        """Which of the three profiles is in use (the Preview colors row's
        words, cp.preview_parts): the dots on the Color profiles bar's tabs,
        wherever it hangs (PAD-364: the Images tab has no preview row)."""
        try:
            return cp.preview_parts(assets if assets and os.path.isdir(assets)
                                    else "")
        except Exception:                               # noqa: BLE001
            log.exception("color profile parts")
            return cp.preview_parts("")

    # -- Undo / Redo (PAD-354) ----------------------------------------------
    # Each profile (overlay, individual files, machine screen) keeps its own
    # steps: what it was stored as in .staged_changes.json before each change,
    # so Undo puts back exactly that (No change, Recommended following the
    # screen, or numbers).  One slider dragged is one step; a starting point,
    # a Load or a Paste is one step each.
    def _mode_key(self):
        if self._screen_mode():
            return cp.SCREEN_KEY
        fm = self._file_mode()
        if fm is not None:
            rels = self._file_rels()
            if len(rels) > 1:                   # PAD-462: those files' own
                return "group\n%s\n%s" % (fm[0], "\n".join(sorted(rels)))
            return "file\n%s\n%s" % fm            # PAD-368: one file's own
        return cp.ASSET_KEY if self._assets_mode() else cp.KEY

    @staticmethod
    def _raw(data, key):
        if key.startswith("files\n"):          # PAD-439: every file's own
            return data.get(cp.FILE_PROFILES_KEY[key.split("\n", 1)[1]])
        if key.startswith("file\n"):
            _f, kind, rel = key.split("\n", 2)
            if cp.theme_look_key(rel):         # PAD-2256: a theme's line or added picture
                return cp.look_profile_raw(data, rel)
            m = data.get(cp.FILE_PROFILES_KEY[kind])
            return m.get(rel) if isinstance(m, dict) else None
        return data.get(key)

    @staticmethod
    def _put_raw(data, key, value):
        if key.startswith("files\n"):
            # PAD-439: *value* is {rel: own profile or None} for some files;
            # the others keep theirs
            k = cp.FILE_PROFILES_KEY[key.split("\n", 1)[1]]
            m = dict(data.get(k) or {}) if isinstance(data.get(k), dict) \
                else {}
            for rel, v in (value or {}).items():
                if cp.theme_look_key(rel):
                    cp.put_look_profile(data, rel, v)
                elif v is None:
                    m.pop(rel, None)
                else:
                    m[rel] = v
            if m:
                data[k] = m
            else:
                data.pop(k, None)
        elif key.startswith("file\n"):
            _f, kind, rel = key.split("\n", 2)
            k = cp.FILE_PROFILES_KEY[kind]
            m = dict(data.get(k) or {}) if isinstance(data.get(k), dict) \
                else {}
            if cp.theme_look_key(rel):
                cp.put_look_profile(data, rel, value)
            elif value is None:
                m.pop(rel, None)
            else:
                m[rel] = value
            if m:
                data[k] = m
            else:
                data.pop(k, None)
        elif value is None:
            data.pop(key, None)
        else:
            data[key] = value

    def _stored_raw(self, key):
        d = self._raw(staged_changes.peek(self._project), key)
        return json.dumps(d, sort_keys=True) if d is not None else None

    def _files_raw(self, mkey, rels):
        """PAD-439: ``{rel: own profile as stored, or None}`` of *rels* under
        *mkey* ("files\\n<kind>"), as an Undo step keeps it."""
        m = self._raw(staged_changes.peek(self._project), mkey)
        m = m if isinstance(m, dict) else {}
        data = staged_changes.peek(self._project)
        return json.dumps({r: cp.look_profile_raw(data, r) if cp.theme_look_key(r) else m.get(r)
                           for r in rels}, sort_keys=True)

    def _remember(self, key, before, group=None):
        """After a change to the profile stored under *key*: *before* (what
        it was) becomes an Undo step, unless nothing changed or *group* (a
        slider's name) is still being moved."""
        if self._stored_raw(key) == before:
            return
        self._redo.pop(key, None)
        now = time.monotonic()
        last = self._last_move.get(key)
        self._last_move[key] = (group, now)
        if group and last and last[0] == group                 and now - last[1] < UNDO_GROUP_S and self._undo.get(key):
            return
        steps = self._undo.setdefault(key, [])
        steps.append(before)
        del steps[:-UNDO_MAX]

    def _remember_files(self, key, mkey, rels, before, switched, group=None):
        """:meth:`_remember` for a change to several files' own profiles
        (Apply to all, PAD-439; files selected together, PAD-462): the Undo
        step is a tuple of *mkey* ("files\\n<kind>"), *before* (their own
        profiles as they were, :meth:`_files_raw`) and *switched* (the
        switches the change attached, as each was)."""
        if self._files_raw(mkey, rels) == before and not switched:
            return
        self._redo.pop(key, None)
        now = time.monotonic()
        last = self._last_move.get(key)
        self._last_move[key] = (group, now)
        steps = self._undo.setdefault(key, [])
        if group and last and last[0] == group \
                and now - last[1] < UNDO_GROUP_S and steps:
            if switched and isinstance(steps[-1], tuple):
                where, back, was = steps[-1]
                steps[-1] = (where, back, dict(switched, **(was or {})))
            return
        steps.append((mkey, before, switched))
        del steps[:-UNDO_MAX]

    def _publish_undo(self):
        key = self._mode_key()
        self.set(can_undo=bool(self._undo.get(key)),
                 can_redo=bool(self._redo.get(key)))

    @rpc
    def undo(self, redo=False):
        """Undo (or Redo) the last change to the profile on show."""
        if self._theme_locked():
            return False
        assets = self._project
        key = self._mode_key()
        steps = (self._redo if redo else self._undo).get(key)
        if not (steps and assets and os.path.isdir(assets)):
            return False
        step = steps.pop()
        where, back, switches = key, step, None
        if isinstance(step, tuple):
            # PAD-439: Apply to all's step: the own profiles of the files it
            # reached, and the switches it attached
            where, back, switches = step
            now = self._files_raw(where, json.loads(back))
        else:
            now = self._stored_raw(key)
        self._last_move.pop(key, None)
        try:
            data = staged_changes.load(assets)
            self._put_raw(data, where,
                          None if back is None else json.loads(back))
            staged_changes.save(assets, data)
        except Exception as e:                          # noqa: BLE001
            steps.append(step)
            self.set(problems=["could not undo (%s)" % e])
            return False
        if switches:
            switches = self._put_switches(where.split("\n", 1)[1], switches)
        (self._undo if redo else self._redo).setdefault(key, []).append(
            now if where == key else (where, now, switches))
        was = {k: self.get(k) for k in CONTROLS}
        self._load()
        self._changed(display=key in (cp.KEY, cp.SCREEN_KEY))
        self._tell_tabs()
        self._mark_seq += 1
        self.set(undo_mark={"seq": self._mark_seq,
                            "keys": moved_controls(was, {k: self.get(k) for k in CONTROLS}) or ["profile"], "redo": bool(redo)})
        return True

    def _store(self, prof, rev=False, follow=False, group=None):
        """Stage *prof* for the project (``None`` or no change = none;
        *follow*: the machine screen follows the individual files one;
        *group*: the slider moved, so one drag is one Undo step)."""
        if self._theme_locked():
            return False
        assets = self._project
        if not (assets and os.path.isdir(assets)):
            self.toast("Choose a project folder on the Extract tab first.",
                       "error")
            return False
        key = self._mode_key()
        rels = self._file_rels()
        if len(rels) > 1:
            # PAD-462: several files selected: one step for all of them
            mkey = "files\n" + self._file["kind"]
            before = self._files_raw(mkey, rels)
            self._switched = {}
            done = self._store_mode(prof, rev, follow)
            if done:
                self._remember_files(key, mkey, rels, before, self._switched,
                                     group)
                self._publish_undo()
            return done
        before = self._stored_raw(key)
        done = self._store_mode(prof, rev, follow)
        if done:
            self._remember(key, before, group)
            self._publish_undo()
        return done

    def _store_mode(self, prof, rev, follow):
        assets = self._project
        if self._screen_mode():
            # the machine screen: preview only, nothing pending; None goes
            # back to the Recommended screen
            try:
                cp.store_screen_profile(assets, prof, follow=follow)
                self._screen, self._screen_stored = cp.screen_shown(assets)
                # a Recommended overlay or files profile follows the screen
                # (PAD-346)
                self._prof = cp.for_project(assets)
                self._asset = cp.asset_profile(assets)
            except Exception as e:                      # noqa: BLE001
                self.set(problems=["could not save the machine screen "
                                   "(%s)" % e])
                return False
            if rev:
                self._rev += 1
            self._publish(problems=[])
            self._changed()
            self._tell_tabs()
            return True
        if self._assets_mode():
            # the chosen-files profile: No change is stored as itself, so
            # the switches keep their places while the files go on as made
            if prof is None:
                prof = cp.Profile(name="No change")
            fm = self._file_mode()
            if fm is not None:
                return self._store_own(prof, rev)
            self._asset = prof
            try:
                cp.store_asset_profile(assets, prof)
            except Exception as e:                      # noqa: BLE001
                self.set(problems=["could not save the project's profile "
                                   "(%s)" % e])
                return False
            if rev:
                self._rev += 1
                self._files_preview_on()
            self._publish(problems=[])
            self._changed(display=False)
            self._tell_tabs()
            return True
        if prof is not None and prof.is_identity():
            prof = None
        self._prof = prof
        try:
            cp.store(assets, prof)
            # the files' Recommended follows the overlay (PAD-346)
            self._asset = cp.asset_profile(assets)
        except Exception as e:                          # noqa: BLE001
            self.set(problems=["could not save the project's profile (%s)"
                               % e])
            return False
        if rev:
            self._rev += 1
        self._publish(problems=[])
        self._changed()
        self._tell_tabs()
        return True

    def _store_own(self, prof, rev, follow=False):
        """PAD-368: the file on show gets a profile of its own (*follow*: the
        Recommended one), and the profile is attached to it."""
        kind, _rel = self._file_mode()
        rels = self._file_rels()
        try:
            cp.store_own_profiles(self._project, kind, rels, prof,
                                  follow=follow)
        except Exception as e:                          # noqa: BLE001
            self.set(problems=["could not save the file's profile (%s)" % e])
            return False
        if len(rels) > 1:
            self._switched = self._attach_all(kind, rels)
        else:
            self._attach()
        self._show_on_players(kind, rels)
        if rev:
            self._rev += 1
            self._files_preview_on()
        self._publish(problems=[])
        self._changed(display=False)
        self._tell_tabs()
        return True

    def _attach(self):
        """A profile picked for one file is meant for it: a file whose
        switch is off gets it switched on, where it has a switch."""
        f = self._file
        if not f or f.get("on") is not False:
            return
        how = f.get("attach") or {}
        try:
            if how.get("ns") in ("images", "video"):
                done = self.window.service(how["ns"]).set_color(f["rel"], True)
            elif how.get("ns") == "scenes" and how.get("node") is not None:
                done = self.window.service("text").scenes.tree_color(
                    how["node"], True)
            else:
                return
        except Exception:                               # noqa: BLE001
            log.exception("color profile attach")
            return
        if done:
            f["on"] = True

    def _attach_all(self, kind, rels):
        """PAD-462 (DragonRR): a profile picked with several files selected
        is meant for all of them: each one not locked whose switch is off is
        switched on, at once.  Returns the switches as they were (the Undo
        step's)."""
        fn = getattr(self._all_service(kind), "color_targets", None)
        try:
            states = dict(fn("all") or {}) if fn is not None else {}
        except Exception:                               # noqa: BLE001
            log.exception("color profile targets %s", kind)
            states = {}
        off = [r for r in rels if states.get(r) is False]
        if not off:
            return {}
        switched = self._put_switches(kind, {r: True for r in off})
        if self._file and self._file["rel"] in switched:
            self._file["on"] = True
        return switched

    def _show_on_players(self, kind, rels):
        """PAD-462 (DragonRR): the clip on the Video tab's players whose
        profile was just changed is shown with it ("With its color profile"
        on the player of the file that has it: its Original for a game's own
        clip, its Replacement for one replaced).  PAD-463: the picture on the
        Images tab's panes the same way."""
        if kind not in self._ALL_NS:
            return
        fn = getattr(self._all_service(kind), "profile_shown", None)
        if fn is None:
            return
        try:
            fn(list(rels))
        except Exception:                               # noqa: BLE001
            log.exception("color profile players")

    def _files_preview_on(self):
        """PAD-369 (DragonRR): an individual files profile picked (a starting
        point, a saved one or a Load) is meant to be seen, so the Preview
        colors switch for individual files goes on in Scenes and on the Video
        players and the Images tab's panes (PAD-463) where it was off.  It
        stays on until it is turned off again.
        Nothing is drawn here: the redraw that follows the pick does it."""
        from .. import look_switches
        try:
            scenes = getattr(self.window.service("text"), "scenes", None)
        except Exception:                               # noqa: BLE001
            scenes = None
        for where, svc in (("scenes", scenes),
                           ("video", self.window.service("video")),
                           ("images", self.window.service("images"))):
            try:
                if where == "scenes":
                    sw = svc._look_sw() if svc is not None else None
                else:
                    sw = getattr(svc, "_lsw", None)
                if sw is None:
                    sw = look_switches.initial(self.window, where)
                if sw.get("files", True):
                    continue
                sw["files"] = True
                look_switches.save(self.window, where, sw)
                if where == "scenes" and svc is not None and getattr(
                        svc, "_alive", False):
                    svc._publish_look()
            except Exception:                           # noqa: BLE001
                log.exception("color profile preview switch %s", where)

    @rpc
    def set_file(self, kind=None, rel=None, label="", on=None, attach=None,
                 more=None):
        """The Color profiles bar is open beside a clicked file (PAD-368):
        its Files mode shows and changes that file's profile.  No *rel*:
        back to the project's individual files profile.  *more* (PAD-462):
        the other files selected with it, not locked; a change gives every
        one of them the profile, attached."""
        if self._theme_bar is not None:
            if not rel:
                return False            # the bar of the tab just left closing: the Themes tab's stays as it is
            self._theme_bar_end()
        if kind not in cp.FILE_PROFILES_KEY or not rel or not self._on_display:
            if self._file is not None:
                self._file = None
                self._rev += 1
                self._publish()
            return False
        f = {"kind": kind, "rel": str(rel), "label": str(label or "")[:120]
             or os.path.basename(str(rel)), "on": on,
             "attach": attach if isinstance(attach, dict) else None}
        if kind == "images" and f["rel"].startswith("@") and not cp.theme_look_key(f["rel"]):
            # a theme's picture: the theme's own switch, read here (Simon, 2026-11-19: the Scenes bar edits the theme
            # Scenes shows, and Scenes' layers carry theme 1's switch)
            try:
                from ...plugins.stern import scene_variants as SV
                n, base = SV.split_theme_key(f["rel"])
                if n > 1 and self._project:
                    f["on"] = bool(SV.theme_colour(self._project, n, base)[0])
            except Exception:                           # noqa: BLE001
                log.exception("color profile theme switch")
        f["more"] = [r for r in dict.fromkeys(
            str(r) for r in (more if isinstance(more, (list, tuple)) else ())
            if r) if r != f["rel"]]
        same = (self._file is not None and self._file["kind"] == kind
                and self._file["rel"] == f["rel"])
        self._file = f
        if not same or self._mode != "assets":
            self._mode = "assets"
            self._rev += 1
        self._publish(problems=[] if not same else None)
        return True

    @rpc
    def theme_look(self, n=0, label="", on=None):
        """The Colors bar is open on the Themes tab (PAD-2256): it shows and changes theme *n*'s video look and nothing
        else. 0: no theme is picked, and nothing can be changed. The bar left on the overlay or on the shared files
        profile used to take a look meant for the videos and give it to the pictures too."""
        sets = self.window.service("imgsets")
        if not (self._on_display or (sets is not None and sets.get("project"))):     # it names a project only with themes
            return False
        from ...plugins.stern import scene_variants as SV
        try:
            n = max(0, int(n or 0))
        except (TypeError, ValueError):
            n = 0
        if self._theme_bar is None:
            self._before_theme = self._mode
        self._theme_bar = n
        self._mode = "assets"
        self._file = {"kind": "videos", "rel": SV.video_key(n), "label": str(label or "")[:120] or "Theme %d" % n,
                      "on": on, "attach": None, "more": []} if n else None
        self._load()
        return True

    @rpc
    def theme_look_done(self):
        """The Themes tab or its Colors bar is left: the bar goes back to the profile it was on before."""
        if self._theme_bar is None:
            return False
        self._theme_bar_end()
        self._rev += 1
        self._publish(problems=[])
        return True

    def _theme_bar_end(self):
        self._theme_bar = None
        self._file = None
        self._mode = self._before_theme

    def _theme_locked(self):
        """Is the bar on the Themes tab with no theme's video look to put a change in?"""
        return self._theme_bar is not None and not (self._theme_bar and self._file_mode())

    @rpc
    def file_shared(self, themes="this"):
        """"Same as the other files": the file on show drops its own profile
        and gets the project's individual files profile again (PAD-368)."""
        fm = self._file_mode()
        if fm is None:
            return False
        key = self._mode_key()
        rels = self._file_rels()
        mkey = "files\n" + fm[0]
        if themes == "all" and fm[0] == "images":
            # every theme: theme 1's own profile and each theme's go, for the picture(s) on show
            from ...plugins.stern import scene_variants as SV
            bases = {SV.split_theme_key(r)[1] for r in rels}
            svc = self.window.service("imgsets")
            names = (svc.get("names") or []) if svc is not None else []
            rels = sorted({SV.theme_key(t, b) for b in bases for t in range(1, max(2, len(names)) + 1)})
        before = (self._files_raw(mkey, rels) if len(rels) > 1
                  else self._stored_raw(key))
        try:
            cp.store_own_profiles(self._project, fm[0], rels, None)
        except Exception as e:                          # noqa: BLE001
            self.set(problems=["could not save the file's profile (%s)" % e])
            return False
        if len(rels) > 1:
            self._remember_files(key, mkey, rels, before, {})
        else:
            self._remember(key, before)
        self._show_on_players(fm[0], rels)
        self._rev += 1
        self._publish(problems=[])
        self._publish_undo()
        self._changed(display=False)
        self._tell_tabs()
        return True

    # -- Apply to all (PAD-439) ---------------------------------------------
    #: the tab each kind of file is listed on, and its words (PAD-471: lines
    #: of text, in Scenes)
    _ALL_NS = {"images": "images", "videos": "video", "text": "text"}
    _ALL_WORDS = {"images": ("image", "images"), "videos": ("video", "videos"),
                  "text": ("line of text", "lines of text")}

    def _all_service(self, kind):
        if kind == "text":
            return self._lines
        try:
            return self.window.service(self._ALL_NS[kind])
        except Exception:                               # noqa: BLE001
            log.exception("color profile %s tab", kind)
            return None

    def _put_switches(self, kind, switches):
        """Replaced files' own switches set on their tab at once; returns
        what each was (``{rel: True / False / None}``)."""
        fn = getattr(self._all_service(kind), "put_color_switches", None)
        if fn is None:
            return {}
        try:
            return fn(switches) or {}
        except Exception:                               # noqa: BLE001
            log.exception("color profile switches %s", kind)
            return {}

    def _targets_pending(self, kind):
        """Simon (2026-11-19): the Copy count said "0 ASSETS" on Scenes and Video until the Images tab had been
        opened - a tab knows no files until it has scanned the project. True while *kind*'s tab has not read the
        project yet (it starts its scan, and tells :meth:`targets_ready` when it is done)."""
        fn = getattr(self._all_service(kind), "targets_pending", None)
        try:
            return bool(fn()) if fn is not None else False
        except Exception:                               # noqa: BLE001
            log.exception("color profile targets pending %s", kind)
            return False

    def targets_ready(self):
        """The Images or Video tab has read the project's files: the page asks the Copy count again."""
        self._targets_rev += 1
        self.set(targets_rev=self._targets_rev)

    def _still_reading(self, kind):
        """APPLY pressed while the count still reads "...": nothing is copied to a list not read yet."""
        self.toast("Still reading the project's %s - press APPLY again when the count beside it shows."
                   % self._ALL_WORDS[kind][1], "info")
        return False

    #: PAD-462: what each Apply to all reaches, in the question it asks
    _ALL_SCOPES = {
        "profiled": "with a color profile attached",
        "all": "that is not locked",
    }
    _ALL_UNLOCK = {"images": "the game's own pictures while they are unlocked",
                   "videos": "the game's own clips while Advanced is ticked",
                   "text": "the game's own lines while they are unlocked"}
    #: the files of a kind that are never locked
    _ALL_EACH = {"images": "each replaced one", "videos": "each replaced one",
                 "text": "each one added in Scenes"}

    # -- the Colors bar's one Copy (Simon, 2026-11-19, his design) ------------------------------------------------------
    # COPY FROM: the selected file's profile, or the shared files profile (the one every switched-on file without a
    # profile of its own gets - "Recommended" unless picked). WHICH: "all" every file not locked (switched on, own
    # profile replaced), "off" only the ones with no profile attached ("Put the recommended setting only on files that
    # don't have a profile AND are unlocked" - each switched on), "profiled" only the ones switched on (own profile
    # replaced, nothing new switched on); several files selected, "selected": just those ("it must override WHICH").
    # THEMES: "this", or a list of theme numbers ("Choose themes", every one ticked = every theme).
    _WHICH = ("all", "off", "profiled", "selected")
    _WHICH_WORDS = {"all": "that are not locked", "off": "with no profile attached",
                    "profiled": "with a profile attached", "selected": "selected"}

    def _theme_list(self, kind, themes):
        """*themes* as the copy takes it: "this", or the sorted theme numbers (pictures, themes on)."""
        svc = self.window.service("imgsets")
        names = (svc.get("names") or []) if svc is not None and svc.get("enabled") else []
        if kind != "images" or len(names) < 2 or not isinstance(themes, (list, tuple)):
            return "this", names
        # (none ticked: nothing to copy into)
        return sorted({int(t) for t in themes if str(t).isdigit() and 1 <= int(t) <= len(names)}), names

    def _themes_said(self, kind, themes, names, rel=None):
        """" in theme 2 (Dark)" / " in themes 1 and 3" / " in every theme"; "" with no themes."""
        if kind != "images" or len(names) < 2:
            return ""
        if themes == "this":
            from ...plugins.stern import scene_variants as SV
            # (a file on show names its theme by its key - plain is theme 1, as the Scenes bar may show it)
            n = SV.split_theme_key(rel)[0] if rel else self._theme_now()
            return " in theme %d (%s)" % (n, names[n - 1] if n - 1 < len(names) else "")
        if len(themes) == len(names):
            return " in every theme"
        if len(themes) == 1:
            return " in theme %d (%s)" % (themes[0], names[themes[0] - 1])
        return " in themes %s and %d" % (", ".join(str(t) for t in themes[:-1]), themes[-1])

    def _theme_now(self):
        try:
            return int(self.window.service("images")._image_set())
        except Exception:                               # noqa: BLE001
            return 1

    def _copy_plan(self, source, kind, which, themes):
        """What one Copy would do, read and nothing changed: ``{"kind", "targets": {key: on}, "value": {key: raw or
        None}, "attach": [keys], "name", "themes", "names", "rel"}``, or ``{"pending": True}`` while the tab has not read
        the project, or ``{"error": text}``."""
        which = which if which in self._WHICH else "profiled"
        fm = self._file_mode()
        if source == "file":
            if fm is None:
                return {"error": "Select a file first: its profile is the one copied."}
            kind, rel = fm
        else:
            if kind not in self._ALL_WORDS:
                return {"error": ""}
            rel = fm[1] if fm is not None else None
        if self._targets_pending(kind):
            return {"pending": True, "kind": kind}
        if which == "selected" and fm is None:
            return {"error": "Nothing is selected."}
        themes, names = self._theme_list(kind, themes)
        from ...plugins.stern import scene_variants as SV
        svc = self._all_service(kind)
        fn = getattr(svc, "color_targets", None)
        try:
            if svc is not None:
                # the files selected: in the theme(s) their keys name (the Scenes bar's theme need not be the Images
                # tab's)
                svc._targets_themes = (sorted({SV.split_theme_key(r)[0] for r in self._file_rels()})
                                       if which == "selected" and kind == "images" else
                                       "this" if which == "selected" else themes)
            states = dict(fn("profiled" if which == "profiled" else "all") or {}) if fn is not None else {}
        except Exception:                               # noqa: BLE001
            log.exception("color profile targets %s", kind)
            states = {}
        finally:
            if svc is not None:
                svc._targets_themes = "this"
        if which == "selected":
            # the files selected that are not locked (locked ones are not in the list), as they are selected
            states = {r: states[r] for r in self._file_rels() if r in states and fm[0] == kind}
        elif which == "off":
            states = {r: on for r, on in states.items() if not on}
        if source == "file":
            states.pop(rel, None)
        from ...plugins.stern import scene_variants as SV
        mkey = "files\n" + kind
        owns = self._raw(staged_changes.peek(self._project), mkey)
        owns = dict(owns) if isinstance(owns, dict) else {}
        if source == "file":
            mine = owns.get(rel)
            value = {r: mine for r in states}
            name = self._shown().label()
        else:
            # the shared profile: no own profile - except a theme's picture that would fall back to theme 1's, which
            # gets the shared one stored as its own (Simon: a tuned theme really goes back to "Recommended")
            shared = self._asset or cp.asset_profile(self._project)
            stored = ({"recommended": True} if not cp.asset_stored(self._project)
                      else json.loads(json.dumps(cp._profile_dict(shared))))
            value = {}
            for r in states:
                n, base = SV.split_theme_key(r)
                value[r] = stored if (n > 1 and SV.theme_falls_back(self._project, n, base)) else None
            name = shared.label()
        attach = sorted(r for r, on in states.items() if not on) if which != "profiled" else []
        change = [r for r in states if owns.get(r) != value[r]]
        # the ones whose own profile is replaced (a theme's picture given the shared one stored as its own had none)
        lose = [r for r in change if owns.get(r) is not None]
        return {"kind": kind, "targets": states, "value": value, "attach": attach, "change": change, "lose": lose,
                "name": name,
                "themes": themes, "names": names, "rel": rel, "which": which, "source": source}

    def _copy_words(self, plan):
        """The summary line under the Copy choices."""
        kind = plan["kind"]
        one, many = self._ALL_WORDS[kind]
        n = len(plan["targets"])
        where = self._themes_said(kind, plan["themes"], plan["names"], plan["rel"])
        which = self._WHICH_WORDS[plan["which"]]
        what = "the shared profile “%s”" % plan["name"] if plan["source"] == "shared" else "“%s”" % plan["name"]
        if not n:
            return "No %s%s%s%s." % ("other " if plan["source"] == "file" and plan["which"] != "selected" else "",
                                     many if plan["which"] != "selected" else many + " to give it to",
                                     "" if plan["which"] == "selected" else " " + which, where)
        noun = one if n == 1 else many
        return "Will give %s to %d %s %s%s%s." % (
            what, n, noun, which if plan["which"] != "selected" else "(the ones selected)", where,
            " - %d switched on" % len(plan["attach"]) if plan["attach"] else "")

    @rpc
    def copy_profile(self, source="file", kind=None, which="profiled", themes="this"):
        """APPLY in the Colors bar's Copy: :meth:`_copy_plan`, after a WARNING; one Undo step puts it all back."""
        plan = self._copy_plan(source, kind, which, themes)
        if plan.get("pending"):
            return self._still_reading(plan["kind"])
        if "error" in plan:
            if plan["error"]:
                self.toast(plan["error"], "info")
            return False
        kind, targets = plan["kind"], plan["targets"]
        one, many = self._ALL_WORDS[kind]
        if not targets:
            self.toast(self._copy_words(plan), "info")
            return False
        if not (plan["change"] or plan["attach"]):
            self.toast("All %d %s already have “%s”." % (len(targets), many if len(targets) > 1 else one,
                                                         plan["name"]), "info")
            return False
        where = self._themes_said(kind, plan["themes"], plan["names"], plan["rel"])
        msg = "WARNING: THIS WILL GIVE THE PROFILE “%s” TO %d %s %s%s.\n\n" % (
            plan["name"], len(targets), (many if len(targets) > 1 else one).upper(),
            self._WHICH_WORDS[plan["which"]].upper(), where.upper())
        if plan["lose"]:
            msg += ("%d of them lose the profile they have now. " % len(plan["lose"]) if len(plan["lose"]) > 1
                    else "One of them loses the profile it has now. ")
        if plan["attach"]:
            msg += ("%d with no profile attached are switched on. " % len(plan["attach"]) if len(plan["attach"]) > 1
                    else "One with no profile attached is switched on. ")
        msg += self._left_out_words(kind) + self._theme_cost(kind, targets)
        msg += "\n\nUndo in the Colors bar puts them all back."
        if not compat.messagebox.askyesno("Copy a profile to other files", msg.replace(" \n", "\n")):
            return False
        plan = self._copy_plan(source, kind, which, themes)     # read again: the page went on while it was asked
        targets = plan.get("targets") or {}
        if not targets:
            return False
        key = self._mode_key()
        mkey = "files\n" + kind
        before = self._files_raw(mkey, targets)
        try:
            data = staged_changes.load(self._project)
            self._put_raw(data, mkey, {r: json.loads(json.dumps(v)) if v is not None else None
                                       for r, v in plan["value"].items()})
            staged_changes.save(self._project, data)
        except Exception as e:                          # noqa: BLE001
            self.set(problems=["could not save the files' profiles (%s)" % e])
            return False
        switched = self._put_switches(kind, {r: True for r in plan["attach"]}) if plan["attach"] else {}
        if self._file and self._file.get("rel") in switched:
            self._file["on"] = True
        self._last_move.pop(key, None)
        self._remember_files(key, mkey, targets, before, switched)
        self.log("Color profile: “%s” given to %d %s %s%s%s." % (
            plan["name"], len(targets), many if len(targets) > 1 else one, self._WHICH_WORDS[plan["which"]], where,
            " (attached to %d)" % len(switched) if switched else ""), "info")
        self._files_preview_on()
        self._show_on_players(kind, targets)
        self._publish(problems=[])
        self._changed(display=False)
        self._tell_tabs()
        return True

    @rpc
    def copy_preview(self, source="file", kind=None, scope="profiled", themes="this"):
        """The Colors bar's Copy summary (Simon, 2026-11-19: one copy action, its choices spelled out): what Copy
        would change, asked of the same plan the copy itself takes (:meth:`_copy_plan`), nothing changed.
        ``{"n", "text"}``; n 0 when nothing would change, None while the tab has not read the project."""
        try:
            plan = self._copy_plan(source, kind, scope, themes)
            if plan.get("pending"):
                return {"n": None, "text": "Reading the project's %s…" % self._ALL_WORDS[plan["kind"]][1]}
            if "error" in plan:
                return {"n": 0, "text": plan["error"]}
            return {"n": len(plan["targets"]), "text": self._copy_words(plan)}
        except Exception:                               # noqa: BLE001
            log.exception("color copy preview")
            return {"n": 0, "text": ""}

    def _theme_words(self, kind, rel, themes):
        """" in theme 2 (Dark)" / " in every theme" for Apply to all's warning; "" with no themes (images only)."""
        svc = self.window.service("imgsets")
        names = (svc.get("names") or []) if svc is not None and svc.get("enabled") else []
        if kind != "images" or len(names) < 2:
            return ""
        if themes == "all":
            return " in every theme"
        from ...plugins.stern import scene_variants as SV
        n = SV.split_theme_key(rel)[0]
        return " in theme %d (%s)" % (n, names[n - 1] if n - 1 < len(names) else "")

    def _theme_cost(self, kind, targets):
        """What Apply to all costs the card in the themes: each theme's own copy of every scene holding one of its
        pictures (scene_variants.picture_variants)."""
        if kind != "images":
            return ""
        from ...plugins.stern import scene_variants as SV
        themed = {}
        for key in targets:
            n, base = SV.split_theme_key(key)
            if n > 1:
                themed.setdefault(n, set()).add(base)
        if not themed:
            return ""
        rows = SV.picture_rows(self._project or "")
        scenes = sum(len({row[0] for b in rels for row in rows.get(b, ())}) for rels in themed.values())
        return ("\n\nOn the card: each theme gets its own copy of every scene holding one of these pictures - %d "
                "scene file(s) in all, made at the next Write." % scenes)

    def _none_left(self, kind, prefix):
        """The toast for no file of *kind* to give a profile to."""
        if kind == "text":
            return ("%s: add lines in Scenes, or open the Text padlock "
                    "(Advanced, beside Preview colors)." % prefix)
        return ("%s: choose replacements on the %s tab, or unlock %s."
                % (prefix, "Video" if kind == "videos" else "Images",
                   self._ALL_UNLOCK[kind]))

    def _left_out_words(self, kind):
        """PAD-471: what "all" left out, for its question."""
        n = self._lines.left_out if kind == "text" else 0
        if not n:
            return ""
        return (" %s in a font with colors of its own %s left as %s: its "
                "font's pictures have a color profile attached on the Images "
                "tab, so %s corrected with every line in that font already."
                % (("%d lines" % n, "are", "they are", "they are") if n > 1
                   else ("One line", "is", "it is", "it is")))

    @rpc
    def apply_to_all(self, scope="profiled", kind=None, themes="this"):
        """The file on show's color profile for other files of its kind,
        after an "Are you sure?".  *scope* (PAD-462, DragonRR): "profiled",
        every file with a color profile attached (``color_targets``), which
        each keeps attached; "all", every file of its kind that is not locked
        (each replaced one, and the game's own ones unlocked), each attached.
        Each gets the same own profile (none, where this file has none, so
        all get the project's).  One Undo step on this file puts all of it
        back (PAD-439).

        *kind* (PAD-463, DragonRR: the Which files card's All images / All
        videos, in place of its Every replaced boxes): with no file on show,
        every file of that kind that is not locked gets the individual files
        profile on show, attached; the Undo step is that profile's."""
        if kind is not None:
            if not (kind in self._ALL_NS and self._assets_mode()
                    and self._file_mode() is None and self._project
                    and os.path.isdir(self._project)):
                return False
            return self._apply_to_every(kind)
        fm = self._file_mode()
        if fm is None:
            return False
        if scope not in self._ALL_SCOPES:
            scope = "profiled"
        kind, rel = fm
        if self._targets_pending(kind):
            return self._still_reading(kind)
        one, many = self._ALL_WORDS[kind]
        svc = self._all_service(kind)
        fn = getattr(svc, "color_targets", None)
        # Simon (themes): "apply to all in this set ... ALL, SET 1...N" - this theme, or every theme (images)
        themes = "all" if themes == "all" else "this"
        try:
            if svc is not None:
                svc._targets_themes = themes
            targets = dict(fn(scope) or {}) if fn is not None else {}
        except Exception:                               # noqa: BLE001
            log.exception("color profile targets %s", kind)
            targets = {}
        finally:
            if svc is not None:
                svc._targets_themes = "this"
        theme_words = self._theme_words(kind, rel, themes)
        if not set(targets) - {rel}:
            if scope == "profiled":
                self.toast("No other %s has a color profile attached: attach "
                           "one with its palette in the %s, or use "
                           "Apply to all %s." % (
                               one, "Scenes layers" if kind == "text"
                               else "Color column", many), "info")
            else:
                self.toast(self._none_left(
                    kind, "There are no other %s to apply it to" % many),
                    "info")
            return False
        assets = self._project
        mkey = "files\n" + kind
        owns = self._raw(staged_changes.load(assets), mkey)
        owns = dict(owns) if isinstance(owns, dict) else {}
        mine = owns.get(rel)
        change = [r for r in targets if owns.get(r) != mine]
        attach = sorted(r for r, on in targets.items() if not on)
        name = self._shown().label()
        if not (change or attach):
            self.toast("All %d %s %s already have “%s”." % (
                len(targets), many, self._ALL_SCOPES[scope].replace(
                    "is not", "are not"), name), "info")
            return False
        # Simon: "make sure it is very clear - WARNING THIS WILL APPLY THE PROFILE TO ALL ..."
        warn = "WARNING: THIS WILL APPLY THE PROFILE “%s” TO ALL %d %s%s%s.\n\n" % (
            name, len(targets), "PROFILED " if scope == "profiled" else "", many.upper(), theme_words.upper())
        if scope == "profiled":
            msg = (warn + "All %d %s with a color profile attached "
                   "get “%s”, this %s's color profile, in place of the one "
                   "each has now. %s without a color profile attached are "
                   "left as they are." % (len(targets), many, name, one,
                                          many.capitalize()))
        else:
            msg = (warn + "Every %s that is not locked (%s, and "
                   "%s), all %d of them, gets “%s”, this %s's color profile, "
                   "in place of the one each has now."
                   % (one, self._ALL_EACH[kind], self._ALL_UNLOCK[kind],
                      len(targets), name, one))
            if attach:
                msg += (" It is attached to the %d that have none attached."
                        % len(attach) if len(attach) > 1
                        else " It is attached to the one that has none "
                        "attached.")
            msg += self._left_out_words(kind)
        msg += self._theme_cost(kind, targets)
        msg += "\n\nUndo in the Colors bar puts them all back."
        key = self._mode_key()
        title = ("Apply to all profiled %s" if scope == "profiled"
                 else "Apply to all %s") % many
        if not compat.messagebox.askyesno(title, msg):
            return False
        # read again: the page went on turning while the question was up
        before = self._files_raw(mkey, targets)
        try:
            data = staged_changes.load(assets)
            self._put_raw(data, mkey, {r: json.loads(json.dumps(mine))
                                       for r in targets})
            staged_changes.save(assets, data)
        except Exception as e:                          # noqa: BLE001
            self.set(problems=["could not save the files' profiles (%s)" % e])
            return False
        switched = self._put_switches(kind, {r: True for r in attach}) \
            if attach else {}
        if rel in switched and self._file_mode() == (kind, rel):
            self._file["on"] = True
        self._last_move.pop(key, None)
        self._remember_files(key, mkey, targets, before, switched)
        self.log("Color profile: “%s” applied to all %d %s%s%s." % (
            name, len(targets), "profiled " if scope == "profiled" else "",
            many, " (attached to %d)" % len(switched) if switched else ""),
            "info")
        self._files_preview_on()
        self._show_on_players(kind, targets)
        self._publish(problems=[])
        self._changed(display=False)
        self._tell_tabs()
        return True

    def _apply_to_every(self, kind):
        """All images / All videos (PAD-463): every file of *kind* that is not
        locked drops a profile of its own, so it gets the individual files
        profile on show, and is attached; after an "Are you sure?", one Undo
        step on that profile (switches too)."""
        one, many = self._ALL_WORDS[kind]
        if self._targets_pending(kind):
            return self._still_reading(kind)
        fn = getattr(self._all_service(kind), "color_targets", None)
        try:
            targets = dict(fn("all") or {}) if fn is not None else {}
        except Exception:                               # noqa: BLE001
            log.exception("color profile targets %s", kind)
            targets = {}
        if not targets:
            self.toast(self._none_left(
                kind, "There are no %s to give it to" % many), "info")
            return False
        assets = self._project
        mkey = "files\n" + kind
        owns = self._raw(staged_changes.load(assets), mkey)
        owns = dict(owns) if isinstance(owns, dict) else {}
        change = [r for r in targets if r in owns]
        attach = sorted(r for r, on in targets.items() if not on)
        name = self._shown().label()
        if not (change or attach):
            self.toast("All %d %s that are not locked already have “%s”."
                       % (len(targets), many, name), "info")
            return False
        msg = ("Are you sure?\n\nEvery %s that is not locked (%s, and %s), "
               "all %d of them, gets “%s”, the individual files color profile, "
               "in place of the one each has now."
               % (one, self._ALL_EACH[kind], self._ALL_UNLOCK[kind],
                  len(targets), name))
        if change:
            msg += (" %d of them lose a color profile of their own."
                    % len(change) if len(change) > 1
                    else " One of them loses a color profile of its own.")
        if attach:
            msg += (" It is attached to the %d that have none attached."
                    % len(attach) if len(attach) > 1
                    else " It is attached to the one that has none attached.")
        msg += self._left_out_words(kind)
        msg += "\n\nUndo puts them all back."
        if not compat.messagebox.askyesno("All %s" % many, msg):
            return False
        key = self._mode_key()
        before = self._files_raw(mkey, targets)
        try:
            data = staged_changes.load(assets)
            self._put_raw(data, mkey, dict.fromkeys(targets))
            staged_changes.save(assets, data)
        except Exception as e:                          # noqa: BLE001
            self.set(problems=["could not save the files' profiles (%s)" % e])
            return False
        switched = self._put_switches(kind, {r: True for r in attach}) \
            if attach else {}
        self._last_move.pop(key, None)
        self._remember_files(key, mkey, targets, before, switched)
        self.log("Color profile: “%s” given to all %d %s%s." % (
            name, len(targets), many,
            " (attached to %d)" % len(switched) if switched else ""), "info")
        self._files_preview_on()
        self._show_on_players(kind, targets)
        self._publish(problems=[])
        self._changed(display=False)
        self._tell_tabs()
        return True

    def _tell_tabs(self):
        """The Images and Video tabs and an open Scenes editor show the
        chosen-files switches and the corrected pictures."""
        for ns, name in (("images", "color_all_changed"),
                         ("video", "color_all_changed"),
                         ("video", "publish_look"),
                         ("text", "scenes_pictures_changed")):
            try:
                fn = getattr(self.window.service(ns), name, None)
            except Exception:                           # noqa: BLE001
                fn = None
            if fn is not None:
                try:
                    fn()
                except Exception:                       # noqa: BLE001
                    log.exception("color profile %s.%s", ns, name)

    def _tell_scenes(self):
        """An open Scenes editor draws again through the new screen, and the
        Video tab's players follow (PAD-330)."""
        for ns, name in (("text", "scenes_pictures_changed"),
                         ("video", "publish_look"),
                         ("images", "publish_look")):
            try:
                fn = getattr(self.window.service(ns), name, None)
            except Exception:                           # noqa: BLE001
                fn = None
            if fn is not None:
                try:
                    fn()
                except Exception:                       # noqa: BLE001
                    log.exception("color profile %s redraw", ns)

    @rpc
    def set_mode(self, mode):
        """Whole screen / Chosen files / Machine screen (Spike 2): which
        profile the sliders and the preview show."""
        if self._theme_bar is not None:
            return self._mode           # PAD-2256: the Themes tab's bar is on a theme's videos only
        mode = (mode if mode in ("assets", "screen") and self._on_display
                else "display")
        if mode != self._mode:
            self._mode = mode
            self._rev += 1
        self._publish(problems=[])
        return self._mode

    @rpc
    def panel_open(self):
        """The Color profiles bar opened on the Scenes tab (PAD-350), or on
        the Images or Video tab (PAD-364): the profiles are read again from
        the project, as the tab does on show."""
        self.set(try_note="")
        self._load()
        return True

    @rpc
    def set_all(self, kind, on):
        """The chosen-files mode's tab-wide boxes: every replaced picture
        ("images") or video ("videos") without a switch of its own."""
        assets = self._project
        if not (assets and os.path.isdir(assets)) or kind not in (
                "images", "videos"):
            return False
        try:
            cp.set_asset_all(assets, kind, bool(on))
        except Exception:                               # noqa: BLE001
            log.exception("color profile set_all")
            return False
        self._publish(problems=[])
        self._changed(display=False)
        self._tell_tabs()
        return True

    def asset_switches_changed(self):
        """A file's own switch moved on the Images or Video tab or in
        Scenes: the counts here follow."""
        self._publish(problems=[])

    def _changed(self, display=True):
        """The Write tab's pending list, Emulate's offer and a running game's
        note follow a staged change (the Emulate notes are the display-wide
        profile's)."""
        hooks = (("write", "_maybe_rescan_write_preview"),)
        if display:
            hooks = (("emulate", "_refresh_colour_note"),
                     ("emulate", "colour_live")) + hooks
        for ns, name in hooks:
            fn = getattr(self.window.service(ns), name, None)
            if fn is not None:
                try:
                    fn()
                except Exception:                       # noqa: BLE001
                    log.exception("color profile %s.%s", ns, name)

    @rpc
    def set_params(self, params):
        """The page's sliders: any of name, gamma [r g b], gain [r g b],
        lift (one number, all three), saturation, brightness, contrast,
        ranges [[7 numbers], ...] and curves {channel: [[in, out], ...]}
        (PAD-339 on the machine screen, PAD-343 in every mode)."""
        p = self._shown()
        kw = dict(name=p.name, gamma=p.gamma, gain=p.gain, lift=p.lift,
                  saturation=p.saturation, brightness=p.brightness,
                  contrast=p.contrast, ranges=p.ranges, curves=p.curves)
        params = params or {}
        if "name" in params:
            kw["name"] = str(params["name"] or "").strip()[:60]
        for key in ("gamma", "gain"):
            if key in params:
                kw[key] = tuple(round(_clamp(key, v), 3)
                                for v in list(params[key])[:3])
        if "lift" in params:
            v = round(_clamp("lift", params["lift"]), 3)
            kw["lift"] = (v, v, v)
        for key in ("saturation", "brightness", "contrast"):
            if key in params:
                kw[key] = round(_clamp(key, params[key]), 3)
        if "ranges" in params or "curves" in params:
            ranges, curves = cp.extras_from(
                params.get("ranges", [list(r) for r in p.ranges]),
                params.get("curves", {ch: pts for ch, pts in p.curves}))
            kw["ranges"], kw["curves"] = ranges, curves
        if kw["name"] in ("", "No change"):
            kw["name"] = "My screen" if self._screen_mode() else "My profile"
        elif kw["name"] == cp.RECOMMENDED and "name" not in params \
                and self._follows():
            # moved off the Recommended one: from here it keeps its numbers
            # and no longer follows the machine screen (PAD-346)
            kw["name"] = "My profile"
        # one slider dragged (one key moved) is one Undo step
        group = next(iter(params)) if len(params) == 1 else None
        return self._store(cp.Profile(**kw), group=group)

    @rpc
    def preset(self, key):
        if self._screen_mode():
            for k, prof in cp.SCREEN_PRESETS:
                if k == key:
                    return self._store(prof, rev=True, follow=k == "follow")
            return False
        if key == "recommended" and self._on_display:
            return self._store_recommended()
        for k, prof in cp.PRESETS:
            if k == key:
                return self._store(None if k == "none" else prof, rev=True)
        return False

    def _store_recommended(self):
        """Spike 2's Recommended overlay or files profile: the machine
        screen undone, following it from now on (PAD-346)."""
        if self._theme_locked():
            return False
        assets = self._project
        if not (assets and os.path.isdir(assets)):
            self.toast("Choose a project folder on the Extract tab first.",
                       "error")
            return False
        key = self._mode_key()
        before = self._stored_raw(key)
        done = self._store_recommended_mode()
        if done:
            self._remember(key, before)
            self._publish_undo()
        return done

    def _store_recommended_mode(self):
        assets = self._project
        if self._file_mode() is not None:
            return self._store_own(None, True, follow=True)
        try:
            if self._assets_mode():
                cp.store_asset_profile(assets, None)
                self._asset = cp.asset_profile(assets)
            else:
                cp.store(assets, None, follow=True)
                self._prof = cp.for_project(assets)
                self._asset = cp.asset_profile(assets)
        except Exception as e:                          # noqa: BLE001
            self.set(problems=["could not save the project's profile (%s)"
                               % e])
            return False
        self._rev += 1
        if self._assets_mode():
            self._files_preview_on()
        self._publish(problems=[])
        self._changed(display=not self._assets_mode())
        self._tell_tabs()
        return True

    def _save_name(self):
        """Save a copy's file name for the mode on show (PAD-341)."""
        if self._screen_mode():
            return "Machine Color Profile.txt"
        if self._assets_mode():
            return "File Color Profile.txt"
        return "Overlay Profile.txt" if self._on_display             else "Color Profile.txt"

    @rpc
    def save_copy(self):
        p = self._shown()
        path = self.window.ask_save(
            BROWSE_KEY, "Save a copy of this color profile",
            initialfile=self._save_name(), defaultextension=".txt",
            filetypes=[("Color profile", "*.txt"), ("All files", "*.*")],
            initialdir=self._save_dir())
        if not path:
            return False
        try:
            cp.save(p, path)
        except OSError as e:
            self.toast("Could not save the profile: %s" % e, "error")
            return False
        self.toast("Saved %s" % os.path.basename(path), "success")
        self._publish()
        return True

    def _save_dir(self):
        """Save a copy's first folder: the one it last used, else PAD's own
        Color profiles folder (made here), so the list has it."""
        try:
            last = self.window.last_browse_dir(BROWSE_KEY)
        except Exception:                               # noqa: BLE001
            last = ""
        if last:
            return last
        d = default_profiles_dir()
        try:
            os.makedirs(d, exist_ok=True)
        except OSError:
            return None
        return d

    @rpc
    def load_file(self):
        path = self.window.ask_open(
            BROWSE_KEY, "Load a color profile",
            filetypes=[("Color profile", "*.txt"), ("All files", "*.*")],
            initialdir=self._save_dir())
        if not path:
            return False
        return self._load_path(path)

    # -- make your own (PAD-864, DragonRR) ------------------------------------
    @rpc
    def save_test_card(self):
        """Download test card: the preview's test card as a PNG, to put in a
        scene and photograph on the machine."""
        path = self.window.ask_save(
            "colour_test_card", "Save the color test card",
            initialfile="PAD color test card.png", defaultextension=".png",
            filetypes=[("PNG picture", "*.png")])
        if not path:
            return False
        try:
            with open(path, "wb") as f:
                f.write(card_bytes())
        except OSError as e:
            self.toast("Could not save the test card: %s" % e, "error")
            return False
        self.toast("Saved %s" % os.path.basename(path), "success")
        return True

    @rpc
    def save_template(self):
        """Download AI template: a profile file whose notes tell an AI how
        to fill it in from a photo of the test card (:func:`template_text`).
        Load reads it back."""
        path = self.window.ask_save(
            "colour_template", "Save the color profile template",
            initialfile="PAD color profile template.txt",
            defaultextension=".txt",
            filetypes=[("Color profile", "*.txt"), ("All files", "*.*")])
        if not path:
            return False
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(template_text())
        except OSError as e:
            self.toast("Could not save the template: %s" % e, "error")
            return False
        self.toast("Saved %s" % os.path.basename(path), "success")
        return True

    def _screen_look(self):
        """The Machine screen switch of the previews (Scenes, Images, Video
        players): on in every one of them?"""
        from .. import look_switches
        return all(look_switches.initial(self.window, where)["screen"]
                   for _ns, where in SCREEN_LOOKS)

    @rpc
    def set_screen_look(self, on):
        """PAD-864 (DragonRR): the tab's Machine screen box, in every mode:
        the Machine screen switch of every preview at once, and this tab's
        own preview drawn through the screen too."""
        from .. import look_switches
        on = bool(on)
        for ns, where in SCREEN_LOOKS:
            svc = self.window.service(ns)
            fn = getattr(svc, "set_look_part", None)
            try:
                if fn is not None:
                    fn("screen", on)
                    continue
            except Exception:                           # noqa: BLE001
                log.exception("color profile screen look %s", ns)
            sw = look_switches.initial(self.window, where)
            sw["screen"] = on
            look_switches.save(self.window, where, sw)
        self._publish()
        return self._screen_look()

    def _after(self):
        """What the preview draws after the profile on show when the Machine
        screen box is ticked, in order: the whole screen overlay (Files mode,
        when one is set), then the machine screen.  Nothing in the Machine
        screen mode: that preview is the screen already."""
        if not self._on_display or self._screen_mode():
            return []
        out = []
        if self._assets_mode() and self._prof is not None:
            out.append(self._prof)
        out.append(self._screen or cp.SCREEN_PRESETS[0][1])
        return [_values(p) for p in out]

    @rpc
    def use_saved(self, path):
        """The Saved profiles list: load the file picked (PAD-360)."""
        known = {os.path.normcase(os.path.abspath(o))
                 for _n, o, _p in cp.saved_profiles(self._profile_folders())}
        if not path or os.path.normcase(os.path.abspath(path)) not in known:
            self._publish()
            return False
        return self._load_path(path)

    def _load_path(self, path):
        try:
            prof, problems = cp.read_file(path)
        except OSError as e:
            self.toast("Could not read the profile: %s" % e, "error")
            return False
        if prof.name in ("", "My profile", "My screen"):
            # a copy saved without a name of its own goes by its file's
            # (PAD-360), so the tab and the list say which one is in use
            stem = os.path.splitext(os.path.basename(path))[0]
            prof = cp.Profile(name=stem[:60],
                              gamma=prof.gamma, gain=prof.gain,
                              lift=prof.lift, saturation=prof.saturation,
                              brightness=prof.brightness,
                              contrast=prof.contrast, ranges=prof.ranges,
                              curves=prof.curves)
        problems = list(problems)
        self._store(prof, rev=True)
        if problems:
            self.set(problems=problems)
        self.toast("Loaded %s" % prof.label(), "success")
        return True

    @rpc
    def try_emulator(self):
        """"See it in the emulator": the Emulate tab runs this project's
        edits with the profile, restarting a running game."""
        emu = self.window.service("emulate")
        fn = getattr(emu, "try_colour", None)
        if fn is None or not getattr(emu, "_visible", False):
            self.set(try_note="This machine has no emulator in PAD yet.")
            return False
        note = fn()
        self.set(try_note=note or "")
        self.window.select_tab("emulate")
        return True

    def clear_replace_assignments(self, assets_dir):
        """Revert all: the project's profiles go with its other changes.
        The machine screen stays: it is the user's machine, not a change."""
        try:
            cp.store(assets_dir, None)
            cp.store_asset_profile(assets_dir, None)
            cp.set_asset_all(assets_dir, "images", False)
            cp.set_asset_all(assets_dir, "videos", False)
            for kind in cp.FILE_PROFILES_KEY:
                for rel in list(cp.own_profile_names(assets_dir)[kind]):
                    cp.store_own_profile(assets_dir, kind, rel, None)
        except Exception:                               # noqa: BLE001
            log.exception("color profile revert")
        same = (os.path.normcase(os.path.abspath(assets_dir or ""))
                == os.path.normcase(os.path.abspath(self._project or "")))
        if same:
            self._load()

    def refresh_after_revert(self):
        """PAD-569 Reset…: the profiles may be gone; show what the project has now."""
        if self._project:
            self._load()

    # -- the preview picture -----------------------------------------------
    def _replacement_pictures(self):
        """``[(label, path)]`` of the pictures the user has assigned on the
        Images tab of this project, for the preview's picker."""
        assets = self._assets()
        if not assets or not os.path.isdir(assets):
            return []
        try:
            from ...core import staged_changes
            saved = staged_changes.load(assets).get("image") or {}
        except Exception:                               # noqa: BLE001
            return []
        out, seen = [], set()
        for rel, path in sorted(saved.items()):
            if (isinstance(path, str) and os.path.isfile(path)
                    and path not in seen):
                seen.add(path)
                out.append((os.path.basename(path), path))
        return out[:60]

    def _publish_sample(self):
        mine = self._replacement_pictures()
        opts = [{"value": "card", "label": "Test card"}]
        opts += [{"value": p, "label": "Mine: %s" % label}
                 for label, p in mine]
        if self._sample not in ("card",) and not any(
                o["value"] == self._sample for o in opts):
            if os.path.isfile(self._sample):
                opts.append({"value": self._sample, "label": os.path.basename(
                    self._sample)})
            else:
                self._sample = "card"
        self.set(samples=opts, sample=self._sample,
                 sample_url=test_card_png() if self._sample == "card" else "",
                 sample_path="" if self._sample == "card" else self._sample)

    @rpc
    def pick_sample(self, value):
        if value == "browse":
            path = self.window.ask_open(
                "colour_profile_sample", "Preview the profile on a picture",
                filetypes=[("Pictures", "*.png *.jpg *.jpeg *.webp *.bmp"),
                           ("All files", "*.*")])
            if not path:
                self._publish_sample()
                return False
            value = path
        self._sample = value or "card"
        self._publish_sample()
        return True

    # -- hooks ---------------------------------------------------------------
    def rail_needs(self):
        return "project"

    def on_show(self):
        self.set(try_note="")
        # the tab itself is the project's profiles, never one file's
        if self._theme_bar is not None:
            self._theme_bar_end()
        self._file = None
        self._unread = False
        self._load()
        self._publish_sample()

    def forget_project(self):
        """PAD-2343: the project goes back to an earlier state: nothing held here may be shown or written again."""
        self._project, self._unread = None, True
        self._undo, self._redo, self._last_move = {}, {}, {}

    def on_project(self, folder):
        self._file = None
        if self._theme_bar is not None:
            self._theme_bar = 0         # the Themes tab still on screen: no theme of this project is picked yet
        self._load_when_shown()

    #: PAD-2256: the theme whose video look the Themes tab's bar is on (0: none picked; None: the bar is not there), and
    #: the mode the bar was in before that
    _theme_bar = None
    _before_theme = "display"

    #: PAD-1546: the tabs whose page draws from this state: this one, and the Colors bar
    #: and Color column of Images, Video and Scenes (static/js/tabs/color_pane.js)
    SHOWN_ON = ("color", "images", "video", "scenes", "themes")

    def _load_when_shown(self):
        """Read the project's profiles now when a tab that shows them is on screen, else
        when one is next shown (on_tab_changed): opening the last project at start, a
        quarter of a second, does not hold up the tabs coming up."""
        if self.store.get("shell", "tab") in self.SHOWN_ON:
            self._unread = False
            self._load()
        else:
            self._unread = True

    def on_tab_changed(self, ns):
        if ns != "themes" and self._theme_bar is not None:
            self.theme_look_done()
        # this tab's own on_show reads them in any case
        if self._unread and ns in self.SHOWN_ON and ns != self.ns:
            self._unread = False
            self._load()

    def on_manufacturer(self, mfr):
        try:
            on_display = bool(mfr.colour_profile_on_display())
        except Exception:                               # noqa: BLE001
            on_display = False
        if on_display and not self._on_display:
            # PAD-864 (DragonRR): the whole screen overlay is a section of
            # its own now, so a Spike 2 machine opens on individual files
            self._mode = "assets"
        self._on_display = on_display
        if not on_display:
            self._mode = "display"
        self.set(on_display=on_display)
        self._load_when_shown()


TAB = ColorTab
