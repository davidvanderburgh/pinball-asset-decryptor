"""Project > Translite: the window's half on the ``shellx`` service (a mixin of it, PAD-2713).

The drawing, the sizes and the PDF are :mod:`..core.translite`; the window is ``TransliteDialog`` in
``static/js/shellx_translite.js``.  Every change is kept in the project straight away and drawn again on a worker, the
newest change winning.
"""

import logging
import os
import re
import shutil
import threading

from . import compat
from ..core import pad_temp
from .rpc import rpc
from .shellx_apron import MOST, PICTURES, pictures_of

log = logging.getLogger(__name__)

TITLE = "Translite"
OWN = "own"                 # the cabinet list's "My own size"
PARTS = ("picture", "logo")
SETTABLE = {"picture": ("zoom", "x", "y", "dark", "color"), "logo": ("size", "x", "y"),
            "title": ("text", "font", "size", "x", "y", "color", "edge", "outline"), "": ("unit", "marks")}


def _mm(v, unit):
    try:
        return float(str(v).strip().replace(",", ".")) * (25.4 if unit == "in" else 1)
    except ValueError:
        return None


class TransliteMixin:
    """State: the ``translite`` key, None while the window is closed."""

    _tl_run = 0                 # the opening of the window what comes back belongs to
    _tl_dir = None              # where the previews are
    _tl_pics = None             # the picker's pictures, once found
    _tl_want = None             # what to draw next; the worker takes it
    _tl_drawing = False
    _tl_n = 0
    _tl_stop = None             # the running sharpening's threading.Event

    def _tl_say(self, **kw):
        st = self.get("translite")
        if st:
            self.set(translite=dict(st, **kw))

    @rpc
    def translite_open(self):
        from ..core import picture_maker, sharpen
        from ..core import translite as T
        folder, mfr = self._active_folder() or "", self.mfr
        if not os.path.isdir(folder) or not T.offered(mfr):
            return False
        self._tl_run += 1
        run, self._tl_pics = self._tl_run, None
        known = T.cabinet_for(mfr.key, getattr(mfr, "current_era", ""))
        self.set(translite={
            "project": folder, "maker": mfr.display, "data": T.load(folder), "known": known.key if known else "",
            "cabinets": [{"key": c.key, "label": c.label, "w": c.w, "h": c.h, "words": T.size_words((c.w, c.h)),
                          "source": c.source, "note": c.note, "opening": bool(c.opening)} for c in T.CABINETS],
            "sized": "", "bled": "", "holed": "", "opening": None, "pic": "", "info": None, "error": "", "drawing": True, "saving": False, "saved": "",
            "can_make": picture_maker.offered(mfr), "can_sharpen": sharpen.supported(), "sharp": None, "fonts": [],
            "picker": None})

        def fonts():
            names = sorted(T.faces(), key=str.casefold)
            self.ctx.loop.post(lambda: self._tl_say(fonts=names) if run == self._tl_run else None)
        threading.Thread(target=fonts, name="translite-fonts", daemon=True).start()
        self._tl_draw()
        return True

    @rpc
    def translite_close(self):
        self._tl_run += 1
        self._tl_want = self._tl_pics = None
        if self._tl_stop is not None:
            self._tl_stop.set()
        self.set(translite=None)
        svc = self.window.service("images")
        now = svc.get("mkpic") if svc is not None else None
        if now and now.get("target") == "translite" and now.get("open"):
            svc.mp_close()
        return True

    # ------------------------------------------------------------ what is set
    def _tl_cabinet(self):
        from ..core import translite as T
        st = self.get("translite")
        return T.cabinet(st["data"]["cabinet"] or st["known"])

    def _tl_size(self):
        """The glass to draw, in mm, or None: a typed size, else the picked cabinet's, else the project's maker's."""
        st, cab = self.get("translite"), self._tl_cabinet()
        return tuple(st["data"]["size"]) if st["data"]["size"] else (cab.w, cab.h) if cab else None

    def _tl_change(self, change):
        """Load the translite, let *change* edit it, keep it and draw it again."""
        from ..core import translite as T
        st = self.get("translite")
        if not st:
            return False
        data = T.load(st["project"])
        if change(data) is False:
            return False
        try:
            data = T.save(st["project"], data)
        except OSError as e:
            compat.messagebox.showerror(TITLE, "The translite could not be saved in the project: %s" % e)
            return False
        self._tl_say(data=data, saved="")
        self._tl_draw()
        return True

    @rpc
    def translite_set(self, part, key, value):
        """A field of the picture, the logo or the title, or with "" one of the translite's own."""
        def change(data):
            if key not in SETTABLE.get(part, ()):
                return False
            (data[part] if part else data)[key] = value
        return self._tl_change(change)

    @rpc
    def translite_remove(self, part):
        def change(data):
            if part not in PARTS:
                return False
            data[part]["file"] = ""
            if part == "picture":
                data[part]["original"] = ""
        return self._tl_change(change)

    @rpc
    def translite_cabinet(self, key):
        from ..core import translite as T
        st = self.get("translite")
        if not st or key != OWN and T.cabinet(key) is None:
            return False
        now = self._tl_size()
        self._tl_say(sized="", holed="")

        def change(data):
            if key == OWN:
                data["size"] = list(now) if now else None
            else:
                data["cabinet"], data["size"] = "" if key == st["known"] else key, None
                data["opening"] = None
        return self._tl_change(change)

    @rpc
    def translite_size(self, w, h, unit):
        """The glass's size as typed, in *unit*."""
        from ..core import translite as T
        size = [_mm(w, unit), _mm(h, unit)]
        if not all(v and T.MIN_SIDE <= round(v, 2) <= T.MAX_SIDE for v in size):
            self._tl_say(sized="Type a width and a height from %s." % ("4 to 31 in" if unit == "in" else "100 to 800 mm"))
            return False
        self._tl_say(sized="")
        return self._tl_change(lambda data: data.update(size=size, unit=unit))

    @rpc
    def translite_opening(self, on):
        """Leave room for a screen, or not.  A cabinet with no known opening starts with one to type over."""
        size = self._tl_size() if self.get("translite") else None
        if not size:
            return False
        self._tl_say(holed="")
        cab, (w, h) = self._tl_cabinet(), size
        start = None if cab and cab.opening else {"w": w / 2, "h": h / 2, "left": w / 4, "bottom": h / 4}
        return self._tl_change(lambda data: data.update(opening=start if on else False))

    @rpc
    def translite_opening_size(self, w, h, left, bottom, unit):
        """The opening as typed, in *unit*: its size, and how far it is from the glass's left and bottom edges."""
        from ..core import translite as T
        st = self.get("translite")
        size = self._tl_size() if st else None
        if not size:
            return False
        mm = [_mm(v, unit) for v in (w, h, left, bottom)]
        if any(v is None or not v >= 0 for v in mm) or min(mm[:2]) < T.MIN_OPENING:
            self._tl_say(holed="Type four numbers. The opening is at least %s wide and high."
                         % ("0.79 in" if unit == "in" else "20 mm"))
            return False
        hole = T.Opening(*mm)
        if not T.fits(hole, size):
            self._tl_say(holed="The opening goes past the edge of the glass. Type smaller numbers.")
            return False
        self._tl_say(holed="")
        return self._tl_change(lambda data: data.update(opening=hole._asdict(), unit=unit))

    @rpc
    def translite_bleed(self, v, unit):
        from ..core import translite as T
        mm = _mm(v, unit)
        if mm is None or not 0 <= round(mm, 2) <= T.MAX_BLEED:
            self._tl_say(bled="Type a bleed from %s." % ("0 to 1.18 in" if unit == "in" else "0 to 30 mm"))
            return False
        self._tl_say(bled="")
        return self._tl_change(lambda data: data.update(bleed=mm))

    # ---------------------------------------------------------------- drawing
    def _tl_hole(self):
        """The opening to print, or None."""
        from ..core import translite as T
        now = self.get("translite")["opening"]
        return T.Opening(*(now[k] for k in T.Opening._fields)) if now and now["fits"] else None

    def _tl_draw(self):
        from ..core import translite as T
        st = self.get("translite")
        if not st:
            return
        size, hole = self._tl_size(), T.opening(st["data"], self._tl_cabinet())
        inside = bool(size and hole and T.fits(hole, size))
        self._tl_say(opening=dict(hole._asdict(), fits=inside) if size and hole else None)
        self._tl_want = (self._tl_run, st["project"], st["data"], hole if inside else None, size)
        if not self._tl_drawing:
            self._tl_drawing = True
            self._tl_say(drawing=True)
            threading.Thread(target=self._tl_work, name="translite-draw", daemon=True).start()

    def _tl_work(self):
        """Draw until nothing newer is wanted."""
        while True:
            want, self._tl_want = self._tl_want, None
            if want is None:
                self.ctx.loop.post(self._tl_rest)
                return
            run, *what = want
            try:
                got = self._tl_picture(*what) if what[-1] else ("", None, "")
            except Exception as e:                      # noqa: BLE001 - said in the window
                log.exception("translite of %s", what[0])
                got = "", None, "The translite could not be drawn: %s" % e
            self.ctx.loop.post(self._tl_drawn, run, *got)

    def _tl_rest(self):
        self._tl_drawing = False
        if self._tl_want is not None:                   # asked for as the worker ended
            self._tl_draw()
        else:
            self._tl_say(drawing=False)

    def _tl_picture(self, project, data, hole, size):
        from ..core import translite as T
        if self._tl_dir is None or not os.path.isdir(self._tl_dir):
            self._tl_dir = pad_temp.mkdtemp(prefix="pad-translite-")
        self._tl_n += 1
        im, said = T.preview(project, data, size, hole=hole)
        path = os.path.join(self._tl_dir, "glass-%d.png" % self._tl_n)
        im.save(path, compress_level=1)
        old = os.path.join(self._tl_dir, "glass-%d.png" % (self._tl_n - 3))
        if os.path.isfile(old):
            os.remove(old)

        def low(dots):
            return dots is not None and dots < T.SHARP
        name = data["picture"]["file"]
        info = {"dpi": said.dpi and int(said.dpi), "low": low(said.dpi), "need": "%d x %d" % said.need,
                "logo_dpi": said.logo_dpi and int(said.logo_dpi), "logo_low": low(said.logo_dpi),
                "smaller": said.smaller, "lost": said.lost, "font_gone": said.font_gone, "gone": said.gone,
                "covered": said.covered,
                "sharpens": low(said.dpi) and not data["picture"]["original"] and T.can_sharpen(project, name),
                "page": T.size_words(T.page_size(data, size)), "glass": T.size_words(size)}
        return path, info, ""

    def _tl_drawn(self, run, pic, info, error):
        if run == self._tl_run:
            self._tl_say(pic=pic, info=info, error=error)

    # --------------------------------------------------- the picture and the logo
    def _tl_use(self, project, part, path):
        """Put the picture *path* on the translite; False with the reason said when it cannot be."""
        from ..core import translite as T
        st = self.get("translite")
        if not st or st["project"] != project:
            compat.messagebox.showinfo(TITLE, "Open the Translite window of the picture's project to use it.")
            return False
        try:
            name = T.keep(project, part, path)
        except (T.TransliteError, OSError) as e:
            compat.messagebox.showwarning(TITLE, str(e))
            return False

        def change(data):
            data[part]["file"] = name
            if part == "picture":
                data[part].update(original="", zoom=100, x=50, y=50)
        if not self._tl_change(change):
            return False
        self._tl_pics = None
        self._tl_say(picker=None)
        return True

    @rpc
    def translite_pictures(self, part, query=""):
        """The picker for *part*, open on the project's pictures whose name has *query* in it."""
        st = self.get("translite")
        if not st or part not in PARTS:
            return False
        if self._tl_pics is None:
            run, busy = self._tl_run, st["picker"]
            self._tl_say(picker={"part": part, "finding": True, "query": query, "pics": [], "more": 0})
            if busy:
                return True
            self._flush_tabs()

            def find():
                try:
                    pics = pictures_of(st["project"])
                except Exception:                       # noqa: BLE001 - Browse... still works
                    log.exception("pictures of %s", st["project"])
                    pics = []
                self.ctx.loop.post(landed, pics)

            def landed(pics):
                now = self.get("translite")
                if run == self._tl_run and now and now["picker"]:
                    self._tl_pics = pics
                    self.translite_pictures(now["picker"]["part"], now["picker"]["query"])
            threading.Thread(target=find, name="translite-pictures", daemon=True).start()
            return True
        words = str(query or "").casefold().split()
        hits = [p for p in self._tl_pics if all(w in p[0].casefold() for w in words)]
        self._tl_say(picker={"part": part, "finding": False, "query": query, "more": max(0, len(hits) - MOST),
                             "pics": [{"rel": rel, "path": path} for rel, path in hits[:MOST]]})
        return True

    @rpc
    def translite_pictures_close(self):
        self._tl_pics = None                            # looked for again next time: a replacement may be new
        self._tl_say(picker=None)
        return True

    @rpc
    def translite_pick(self, part, path):
        st = self.get("translite")
        if not st or part not in PARTS or path not in {p for _r, p in self._tl_pics or ()}:
            return False
        return self._tl_use(st["project"], part, path)

    @rpc
    def translite_browse(self, part):
        st = self.get("translite")
        if not st or part not in PARTS:
            return False
        path = self.window.ask_open("translite_" + part, "Picture for the translite" if part == "picture" else "Logo",
                                    filetypes=PICTURES)
        return self._tl_use(st["project"], part, path) if path else False

    @rpc
    def translite_make(self):
        """Make a picture, at the glass's own shape."""
        st, svc = self.get("translite"), self.window.service("images")
        size = self._tl_size() if st else None
        if svc is None or not size:
            return False
        k, project = 1216 / max(size), st["project"]
        return svc.mp_open_for("translite", TITLE, project, (round(size[0] * k), round(size[1] * k)),
                               lambda path: self._tl_use(project, "picture", path))

    # ------------------------------------------------------------- sharpening
    @rpc
    def translite_sharpen(self):
        """Make the picture four times as wide and high with the app's sharpener."""
        from ..core import sharpen
        from ..core import translite as T
        from ..core.keep_awake import KeepAwake
        st = self.get("translite")
        if not st or st["sharp"] or self._tl_stop is not None or not (st["info"] or {}).get("sharpens"):
            return False
        if not sharpen.installed() and not compat.messagebox.askyesno(
                TITLE, "Sharpen this picture?\n\nPAD first downloads the sharpening tool (Real-ESRGAN, free and open "
                "source), about %d MB. It runs on this computer's graphics card, and your picture is not sent anywhere."
                % (sharpen.download_size() // 1_000_000)):
            return False
        run, project, name = self._tl_run, st["project"], st["data"]["picture"]["file"]
        stop = self._tl_stop = threading.Event()
        self._tl_say(sharp={"text": "Getting ready…"})

        def say(text):
            self.ctx.loop.post(lambda: self._tl_say(sharp={"text": text})
                               if run == self._tl_run and not stop.is_set() else None)

        def fetched(done, total):
            say("Downloading the sharpening tool… %d%%" % (100 * done // total) if total
                else "Downloading the sharpening tool…")

        def work():
            made, err = "", None
            try:
                with KeepAwake("Pinball Asset Decryptor is sharpening a picture"):
                    ok, why = sharpen.prepare(progress=fetched, cancel=stop.is_set)
                    if not ok:
                        raise sharpen.Failed(why)
                    say("Sharpening the picture…")
                    path = T.sharpen_job(project, name).run(stop.is_set)
                    if not stop.is_set():
                        made = T.keep(project, "picture", path)
            except Exception as e:                      # noqa: BLE001 - said to the user
                if not stop.is_set():
                    log.warning("translite: not sharpened", exc_info=True)
                    err = e
            self.ctx.loop.post(landed, made, err)

        def landed(made, err):
            self._tl_stop = None
            if run != self._tl_run or not self.get("translite"):
                return
            self._tl_say(sharp=None)
            if err is not None:
                compat.messagebox.showwarning(TITLE, "The picture could not be sharpened: %s" % err)

            def change(data):
                if not made or data["picture"]["file"] != name:
                    return False                        # stopped, or another picture was picked meanwhile
                data["picture"].update(file=made, original=name)
            self._tl_change(change)
        threading.Thread(target=work, name="translite-sharpen", daemon=True).start()
        return True

    @rpc
    def translite_sharpen_stop(self):
        if self._tl_stop is None:
            return False
        self._tl_stop.set()
        self._tl_say(sharp={"text": "Stopping…"})
        return True

    @rpc
    def translite_unsharpen(self):
        def change(data):
            pic = data["picture"]
            if not pic["original"]:
                return False
            pic.update(file=pic["original"], original="")
        return self._tl_change(change)

    # -------------------------------------------------------------------- PDF
    def _tl_ready(self):
        st = self.get("translite")
        return bool(st and not st["saving"] and not st["error"] and self._tl_size())

    @rpc
    def translite_save(self):
        from ..core import translite as T
        if not self._tl_ready():
            return False
        st = self.get("translite")
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", os.path.basename(os.path.normpath(st["project"]))).strip(" .")
        name = ("%s translite" % name).strip()
        path = self.window.ask_save("translite", "Save the translite", initialfile=name + ".pdf",
                                    filetypes=[("PDF", "*.pdf")], defaultextension=".pdf", initialdir=st["project"])
        if not path or not self._tl_ready():
            return False
        run, project, data, size = self._tl_run, st["project"], self.get("translite")["data"], self._tl_size()
        hole = self._tl_hole()
        self._tl_say(saving=True, saved="")

        def write():
            try:
                raw = T.to_pdf(project, data, size, name, hole=hole)
                with open(path, "wb") as f:
                    f.write(raw)
                err = None
            except Exception as e:                      # noqa: BLE001 - said to the user
                log.exception("translite PDF")
                err = e
            self.ctx.loop.post(landed, err)

        def landed(err):
            if run == self._tl_run:
                self._tl_say(saving=False, saved="" if err else os.path.basename(path))
            if err is not None:
                compat.messagebox.showerror(TITLE, "The PDF could not be made: %s" % err)
                return
            self.window.append_log("Saved the translite: %s. The glass is %s. Have it printed at 100%% (actual size)."
                                   % (os.path.normpath(path), T.size_words(size)), "success")
        threading.Thread(target=write, name="translite-pdf", daemon=True).start()
        return True

    def _tl_quit(self):
        if self._tl_stop is not None:
            self._tl_stop.set()
        folder, self._tl_dir = self._tl_dir, None
        if folder:
            shutil.rmtree(folder, ignore_errors=True)
