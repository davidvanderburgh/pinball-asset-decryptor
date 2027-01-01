"""PAD-2507: "Lay out on the screen" for a Spike 3 mode.

A Spike 3 game has no HUD scene a mode's screen could be put in (the runtime draws it), so the button does not open the
Scenes editor there: it opens the layout editor the other makers' pages use (static/js/tabs/modes_layout.js) on the
display, with the mode's panel, title, value and timer, and a blocks mode's own lines of words, where they are now.
Every drag is saved into the mode at once (:mod:`..plugins.stern.mode_boxes` has the keys and what they mean)."""
import os
import zlib

from ..core import screen_layout as SL
from ..core.lazy_import import lazy_module
from ..plugins.stern import block_modes as BM
from ..plugins.stern import code_modes as CM
from ..plugins.stern import mode_assets as MA
from ..plugins.stern import mode_boxes as MX
from ..plugins.stern import mode_project as MP
from .rpc import rpc

np = lazy_module("numpy")            # loaded on first use, so the app starts without them (PAD-797)
Image = lazy_module("PIL.Image")

#: an element's key -> (the mode's setting it is saved in, the box in it)
ELEMENTS = {"panel_at": ("screen_layout", "panel_at"), "title_at": ("screen_layout", "title_at"),
            "value_at": ("screen_layout", "value_at"), "timer_at": ("screen_layout", "timer_at"),
            "info": ("info_layout", "panel_at"), "points": ("points_layout", "panel_at")}
TIMER_SAMPLE = "30"


def _hex(rgba, default="#ffe600"):      # the runtime's own yellow, for words with no colour of theirs
    try:
        return "#%02x%02x%02x" % tuple(int(round(min(max(float(c), 0.0), 1.0) * 255)) for c in tuple(rgba)[:3])
    except (TypeError, ValueError):
        return default


def load(project, slug):
    """``(is a form mode, its spec)``."""
    path = os.path.join(MP.mode_folder(project, slug), MP.MODE_FILE)
    return (True, MP.load(path)) if os.path.isfile(path) else (False, CM.load(project, slug))


def save(project, slug, form, spec):
    if form:
        MP.save(project, slug, spec)
        return
    CM.save(project, slug, spec)
    BM.regenerate(project, slug)          # a blocks mode's C writes its timer only while it has a place


def is_set(spec):
    """Something of the mode is where the person put it."""
    return any(MX.clean_boxes(getattr(spec, k, None)) for k in ("screen_layout", "info_layout", "points_layout"))


def elements(project, slug, form, spec, prof, tmp=""):
    """``(elements, hint)`` for the editor: what the mode draws on the display, each with its box now."""
    from .scene_mode_layout import POINTS_SAMPLE, info_words
    out, hint = [], ""

    def add(key, kind, label, box, given, **more):
        out.append(dict(more, key=key, kind=kind, label=label, box=box, set=given, where="mode" if given else ""))

    def words(key, label, box, given, text, rgba, **more):
        # em: the letters' size as a part of their box. The app letters the title at its box's height; the runtime's
        # font counts its whole line (measured on the rig)
        add(key, "text", label, box, given, text=text, color=_hex(rgba), em=1.0 if key == "title_at" else 0.887, **more)

    if spec.screen:
        screen = MA.form_screen(project, slug, spec) if form else MA.code_screen(project, slug, spec)
        screen = MA.with_layout(screen, spec.screen_layout)
        panel = MX.panel_of(spec)
        boxes = MX.boxes_of(screen, spec.screen_layout, titled=bool(panel))
        alone = not form and getattr(spec, "screen_style", "") == "words" and not spec.screen_art
        parent = "" if alone else "panel_at"
        if alone:                          # words over the video: no panel to see, so their places are the display's
            boxes = {k: (MX.on_display(b, boxes["panel_at"][0]), s) for k, (b, s) in boxes.items() if k != "panel_at"}
        elif panel:
            add("panel_at", "panel", "Panel", *boxes["panel_at"], color=panel[1], edge=panel[2])
        else:
            pic = ""
            if tmp:
                art = np.asarray(screen["art_rgba"], dtype=np.uint8)
                pic = os.path.join(tmp, "%s_%08x.png" % (slug, zlib.crc32(art.tobytes())))     # a new picture, a new name
                if not os.path.isfile(pic):
                    Image.fromarray(art, "RGBA").save(pic)
            add("panel_at", "picture", "Picture", *boxes["panel_at"], file=pic)
        if panel:
            words("title_at", "Title", *boxes["title_at"], panel[0], MX.rgba(panel[2]), parent=parent)
        words("value_at", "Value", *boxes["value_at"], screen["words"], screen.get("words_rgba"), parent=parent)
        if MX.has_clock(project, slug, spec):
            box, given = boxes["timer_at"]
            words("timer_at", "Timer" if given else "Timer (off)", box, given, TIMER_SAMPLE, screen.get("words_rgba"),
                  parent=parent, ghost=not given, reset="Turn the timer off",
                  reset_tip="Takes the seconds left off the mode's screen.")
            hint = "The timer shows the seconds left. It is off until you drag it into place."
        elif not form and not BM.is_blocks(project, slug):
            hint = "A mode written in C keeps its own time, so there is no timer to place."
        else:
            hint = "This mode has no time limit, so there is no timer to place."
    if not form and getattr(spec, "info_line", False):
        s = MA.with_layout(MA.info_screen(MP.asset_names(slug), prof), getattr(spec, "info_layout", None))
        words("info", "Line under its name", *MX.line_box(s, getattr(spec, "info_layout", None)),
              info_words(project, slug), s.get("words_rgba"))
    if not form and spec.screen and getattr(spec, "screen_style", "") == "words":
        s = MA.with_layout(MA.points_screen(MP.asset_names(slug), prof), getattr(spec, "points_layout", None))
        words("points", "Scored number", *MX.line_box(s, getattr(spec, "points_layout", None)),
              POINTS_SAMPLE, s.get("words_rgba"))
    return out, hint


def play(project, slug, form, spec):
    """What the editor's Play needs to run the mode's screen as the runtime does (PAD-2762, mode_file.c): a form mode's
    value line says what a shot pays, what the last one paid, then the total; a mode with code of its own says what its
    code says, so only its clock runs."""
    clock = MX.has_clock(project, slug, spec)
    if not form:
        secs = int(BM.normalize(BM.load(project, slug)).get("seconds") or 0) if clock else 0
        return {"kind": "mode", "says": "own", "seconds": secs, "points": 0, "code": True}
    own = [int(r[1]) for r in spec.shot_award or ()]
    return {"kind": "mode", "says": "award", "award": int(spec.award), "seconds": int(spec.seconds or 0) if clock else 0,
            "points": int(spec.award) if spec.scoring_shots or not own else own[0],
            "rising": spec.award_ladder != "fixed", "after": int(spec.restore_after or 4)}


def moved(project, slug, form, spec, key, box):
    """*spec* with element *key* at *box* (percent of its parent), or at its default place for None."""
    if key not in ELEMENTS:
        raise ValueError("not a place the layout editor sets: %s" % key)
    attr, name = ELEMENTS[key]
    now = dict(getattr(spec, attr, None) or {})
    if box is None:
        now.pop(name, None)
    else:
        if (attr == "screen_layout" and name != "panel_at" and not form
                and getattr(spec, "screen_style", "") == "words" and not spec.screen_art):
            screen = MA.with_layout(MA.code_screen(project, slug, spec), spec.screen_layout)
            box = MX.in_panel(box, MX.boxes_of(screen, spec.screen_layout)["panel_at"][0])
        now[name] = SL.box_text(SL.clamp_box(box))
    setattr(spec, attr, now)
    return spec


class S3LayoutMixin:
    """The editor's state (``s3_layout``) and calls on the Modes tab."""
    _s3_slug = ""
    _s3_backdrops = ()

    def _s3_open(self, slug):
        """Open the editor on mode *slug*: ``(opened, why not)``."""
        project = self.project()
        try:
            form, spec = load(project, slug)
        except (OSError, ValueError, MP.ModeProjectError) as e:
            return False, str(e)
        prof = self._profile
        if prof is None or not prof.can("screen"):
            return False, "a mode cannot show a screen of its own on this game"
        if not elements(project, slug, form, spec, prof)[0]:
            return False, "%s has no screen of its own: tick Show a screen first" % spec.name
        self._s3_slug = slug
        self._s3_publish()
        return True, ""

    def _s3_publish(self):
        project, slug = self.project(), self._s3_slug
        if not project or not slug or self._profile is None:
            self.set(s3_layout=None)
            return
        if not getattr(self, "_s3_tmp", ""):
            from ..core import pad_temp
            self._s3_tmp = pad_temp.mkdtemp(prefix="pad_mode_layout_")
        try:
            form, spec = load(project, slug)
            els, hint = elements(project, slug, form, spec, self._profile, self._s3_tmp)
            runs = play(project, slug, form, spec)
        except (OSError, ValueError, MP.ModeProjectError) as e:
            self._say("Lay out on the screen: %s" % e)
            self.set(s3_layout=None)
            return
        self.set(s3_layout={"slug": slug, "name": spec.name, "hint": hint, "screen": "spike3", "scope": "mode",
                            "size": [MX.STAGE_W, MX.STAGE_H], "elements": els, "play": runs,
                            "backdrops": SL.backdrops(MP.mode_folder(project, slug), self._s3_backdrops)})

    def _s3_move(self, items):
        project, slug = self.project(), self._s3_slug
        if not project or not slug:
            raise ValueError("no mode's screen open")
        form, spec = load(project, slug)
        for key, box in items:
            moved(project, slug, form, spec, key, box)
        save(project, slug, form, spec)
        self.layout_changed(slug)
        self._s3_publish()
        return True

    @rpc
    def s3_place(self, scope, key, box):
        """An element dragged to ``box`` ([x, y, w, h], % of its parent); None puts its default place back."""
        return self._s3_move([(key, box)])

    @rpc
    def s3_place_many(self, scope, items):
        return self._s3_move(items)

    @rpc
    def s3_backdrop_browse(self):
        """A picture or video from anywhere to lay out over; its path returned."""
        p = self.window.ask_open("s3_layout_backdrop", "Pick a picture or video to lay out over",
                                 filetypes=[("Pictures and videos",
                                             " ".join("*" + e for e in SL.PICTURE_EXTS + SL.VIDEO_EXTS)),
                                            ("All files", "*.*")])
        if not p:
            return ""
        self._s3_backdrops = ([p] + [x for x in self._s3_backdrops if x != p])[:8]
        self._s3_publish()
        return p

    @rpc
    def s3_layout_close(self):
        self._s3_slug = ""
        self.set(s3_layout=None)
