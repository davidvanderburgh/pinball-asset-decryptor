"""Project > Apron cards: the window's half on the ``shellx`` service (a mixin of it, PAD-2656).

What the cards say, how they are drawn and the PDF are :mod:`..core.apron_cards`; the window is ``ApronDialog`` in
``static/js/shellx_apron.js``.  Every change is kept in the project straight away and drawn again on a worker, the
newest change winning.
"""

import logging
import os
import re
import shutil
import tempfile
import threading

from . import compat
from ..core import pad_temp
from .rpc import rpc

log = logging.getLogger(__name__)

TITLE = "Apron cards"
#: how many pictures the picker shows at once
MOST = 120
#: how many starting scores are filled in
SCORES = 5
PICTURES = [("Pictures", "*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff"), ("All files", "*.*")]


def rules_of(project, mfr):
    """The project's custom modes as the rules sheet words them: ``{"title", "game", "rows"}``.  Reads and plays the
    modes, so off the window's thread; a project with none has no rows."""
    from ..plugins.stern import rules_sheet as RS
    # parity: dispatch, Stern keeps a project's modes in the project, the other makers keep them per title
    if mfr.key == "stern":
        from ..plugins.stern import mode_project as MP
        _card, profile = MP.project_profile(project, probe=True)
        label = profile.label if profile is not None else ""
        sheet, game = RS.build(project, profile, label), RS.game_name(label)
    else:
        from ..core import title_modes
        home = title_modes.title_of(mfr, project)
        if home is None:
            return {"title": "", "game": "", "rows": []}
        game = getattr(home, "name", "") or home.label
        sheet = RS.build_maker(home.mod, home.label, game)
    rows = [{k: r.get(k) for k in ("slug", "name", "start", "stages")} for r in sheet["rows"]]
    return {"title": sheet["title"] if rows else game, "game": game, "rows": rows}


def starting_scores(res, staged):
    """The scores of a card's high-score board, ``[{"name", "score"}]``: *res* is ``tabs.defaults.read_image``'s
    answer, *staged* the project's own changes, which win."""
    settings, names = (staged.get(k) if isinstance(staged.get(k), dict) else {} for k in ("settings", "high_scores"))
    if res[0] == "ok":
        rows, slots = res[4], res[6].rows if res[6] is not None else []
    elif res[0] == "ok_generic":
        rows, slots = res[1].rows, res[1].slots
    else:
        return []
    by = {r["name"]: r for r in rows}
    out = []
    for slot in slots:
        row = by.get(slot.get("adjustment"))
        if row is not None:
            value = settings.get(row["name"], row.get("default"))
            try:
                score = "{:,}".format(int(value))
            except (TypeError, ValueError):
                continue
        else:
            score = slot.get("score_text") or ""
        if not score:
            continue
        own = names.get(slot["label"]) if isinstance(names.get(slot["label"]), dict) else {}
        who = " ".join(str(own.get("initials", slot.get("initials") or "")).split())
        what = " ".join(slot["display"].split())
        what = what.title() if what.isupper() else what
        out.append({"name": "%s (%s)" % (what, who) if who else what, "score": score})
        if len(out) == SCORES:
            break
    return out


def pictures_of(project):
    """The project's pictures for the picker, ``[(rel, path)]``: the replacements first, then the pictures the app made
    for the user, then the game's own, each largest file first."""
    from ..core import checksums, staged_changes
    from ..core.image import IMAGE_EXTS
    from ..core.image_slots import scan_image_slots

    def size(path):
        try:
            return -os.path.getsize(path)
        except OSError:
            return 0
    slots = scan_image_slots(project, probe=False)
    by_rel = {s.rel_path: s for s in slots}
    live = staged_changes.live_assignments(staged_changes.load(project).get("image"), by_rel)
    mine = {}
    for rel, src in live.items():
        for path in src if isinstance(src, (list, tuple)) else [src]:
            if isinstance(path, str) and os.path.isfile(path):
                mine.setdefault(os.path.normcase(path), (rel, path))
    made = []
    for name in (checksums.MADE_PICTURES_DIR, checksums.PIXEL_EDITS_DIR, checksums.CUTOUTS_DIR):
        for root, _dirs, files in os.walk(os.path.join(project, name)):
            for f in files:
                path = os.path.join(root, f)
                if f.lower().endswith(tuple(IMAGE_EXTS)) and os.path.normcase(path) not in mine:
                    made.append((os.path.relpath(path, project).replace("\\", "/"), path))
    own = [(s.rel_path, s.abs_path) for s in slots if s.rel_path not in live]
    return [p for part in (list(mine.values()), made, own) for p in sorted(part, key=lambda x: size(x[1]))]


class ApronMixin:
    """State: the ``apron`` key, None while the window is closed."""

    _apron_run = 0              # the opening of the window what comes back belongs to
    _apron_rules = None
    _apron_dir = None           # where the previews are
    _apron_pics = None          # the picker's pictures, once found
    _apron_want = None          # the cards to draw next; the worker takes them
    _apron_drawing = False
    _apron_n = 0

    def _apron_say(self, **kw):
        st = self.get("apron")
        if st:
            self.set(apron=dict(st, **kw))

    @rpc
    def apron_open(self):
        from ..core import apron_cards as A
        from ..core import picture_maker
        folder, mfr = self._active_folder() or "", self.mfr
        if not os.path.isdir(folder) or not A.offered(mfr):
            return False
        self._flush_tabs()                              # the open mode's last edit is on the card too
        self._apron_run += 1
        run, self._apron_rules, self._apron_pics = self._apron_run, None, None
        known = A.size_for(mfr.key)
        self.set(apron={
            "project": folder, "key": mfr.key, "maker": mfr.display, "cards": A.load(folder), "rows": [], "reading": True,
            "titles": {"left": "", "right": ""}, "note": "", "pics": {}, "info": {}, "drawing": True, "saving": False,
            "known": {"w": known.w, "h": known.h, "source": known.source, "words": A.size_words(known[:2])}
            if known else None, "sized": "",
            "can_make": picture_maker.offered(mfr), "picker": None})

        def read():
            note = ""
            try:
                rules = rules_of(folder, mfr)
            except Exception as e:                      # noqa: BLE001 - the card still takes the owner's own words
                log.exception("apron cards: the modes of %s", folder)
                rules, note = {"title": "", "game": "", "rows": []}, "The custom modes could not be read: %s" % e
            self.ctx.loop.post(landed, rules, note)

        def landed(rules, note):
            if run != self._apron_run or not self.get("apron"):
                return
            self._apron_rules = rules
            self._apron_say(reading=False, note=note, titles={"left": rules["title"], "right": rules["game"]},
                            rows=[{"slug": r["slug"], "name": r["name"], "start": r["start"] or ""}
                                  for r in rules["rows"]])
            self._apron_draw()

        threading.Thread(target=read, name="apron-rules", daemon=True).start()
        return True

    @rpc
    def apron_close(self):
        self._apron_run += 1
        self._apron_want = self._apron_rules = self._apron_pics = None
        self.set(apron=None)
        svc = self.window.service("images")
        now = svc.get("mkpic") if svc is not None else None
        if now and now.get("target") == "apron" and now.get("open"):
            svc.mp_close()
        return True

    # ---------------------------------------------------------------- the cards
    def _apron_size(self, cards):
        """The size to draw at, or None.  The maker is the one the window was opened with: another can be picked since."""
        known = self.get("apron")["known"]
        return tuple(cards["size"]) if cards["size"] else (known["w"], known["h"]) if known else None

    def _apron_change(self, change):
        """Load the cards, let *change* edit them, keep them and draw them again."""
        from ..core import apron_cards as A
        st = self.get("apron")
        if not st:
            return False
        cards = A.load(st["project"])
        if change(cards) is False:
            return False
        try:
            cards = A.save(st["project"], cards)
        except OSError as e:
            compat.messagebox.showerror(TITLE, "The cards could not be saved in the project: %s" % e)
            return False
        self._apron_say(cards=cards)
        self._apron_draw()
        return True

    @rpc
    def apron_set(self, side, key, value):
        """A field of the card *side* (left, right), or with "" one of both cards."""
        def change(cards):
            part = cards[side] if side in ("left", "right") else cards
            if key not in part or key in ("back", "size", "left", "right"):
                return False
            part[key] = value
        return self._apron_change(change)

    @rpc
    def apron_back(self, side, key, value):
        """How the background looks: shift, dark or color; file "" takes the picture away."""
        def change(cards):
            if side not in ("left", "right") or key not in ("shift", "dark", "color") and (key, value) != ("file", ""):
                return False
            cards["left" if cards["same"] else side]["back"][key] = value
        return self._apron_change(change)

    @rpc
    def apron_same(self, same, side):
        """One background for both cards: the one of the card in view.  Off, each starts with that one."""
        def change(cards):
            if same:
                if side == "right":
                    cards["left"]["back"] = dict(cards["right"]["back"])
            else:
                cards["right"]["back"] = dict(cards["left"]["back"])
            cards["same"] = bool(same)
        return self._apron_change(change)

    @rpc
    def apron_mode(self, slug, on):
        def change(cards):
            off = [s for s in cards["left"]["off"] if s != slug]
            cards["left"]["off"] = off if on else off + [slug]
        return self._apron_change(change)

    @rpc
    def apron_size(self, w, h, unit):
        """The card's size as typed, in *unit*; both empty goes back to the maker's."""
        from ..core import apron_cards as A

        def number(v):
            try:
                return float(str(v).strip().replace(",", ".")) * (25.4 if unit == "in" else 1)
            except ValueError:
                return None
        blank = not str(w).strip() and not str(h).strip()
        size = None if blank else [number(w), number(h)]
        if size and not all(v and A.MIN_SIDE <= round(v, 2) <= A.MAX_SIDE for v in size):
            self._apron_say(sized="Type a width and a height from %s." % (
                "1.6 to 9.8 in" if unit == "in" else "40 to 250 mm"))
            return False
        self._apron_say(sized="")
        known = A.size_for((self.get("apron") or {}).get("key"))
        if size and known and all(abs(a - b) < 0.06 for a, b in zip(size, known[:2])):
            size = None                                 # the maker's own size, typed or only shown rounded

        def change(cards):
            cards["size"], cards["unit"] = size, unit
        return self._apron_change(change)

    # ----------------------------------------------------------------- drawing
    def _apron_draw(self):
        st = self.get("apron")
        if not st or st["reading"]:
            return
        self._apron_want = (self._apron_run, st["project"], st["cards"], self._apron_size(st["cards"]),
                            self._apron_rules)
        if not self._apron_drawing:
            self._apron_drawing = True
            self._apron_say(drawing=True)
            threading.Thread(target=self._apron_work, name="apron-draw", daemon=True).start()

    def _apron_work(self):
        """Draw until nothing newer is wanted."""
        while True:
            want, self._apron_want = self._apron_want, None
            if want is None:
                self.ctx.loop.post(self._apron_rest)
                return
            run, project, cards, size, rules = want
            try:
                got = self._apron_pictures(project, cards, size, rules) if size else ({}, {}, "")
            except Exception as e:                      # noqa: BLE001 - said in the window
                log.exception("apron cards of %s", project)
                got = {}, {}, "The cards could not be drawn: %s" % e
            self.ctx.loop.post(self._apron_drawn, run, *got)

    def _apron_rest(self):
        self._apron_drawing = False
        if self._apron_want is not None:                # asked for as the worker ended
            self._apron_draw()
        else:
            self._apron_say(drawing=False)

    def _apron_pictures(self, project, cards, size, rules):
        from ..core import apron_cards as A
        pics, info, error = {}, {}, ""
        try:
            A.arrange(size, cards["paper"])
        except A.CardError as e:
            error = str(e)
        if self._apron_dir is None or not os.path.isdir(self._apron_dir):
            self._apron_dir = pad_temp.mkdtemp(prefix="pad-apron-")
        self._apron_n += 1
        for side in A.SIDES:
            im, lay = A.draw(project, cards, side, size, rules)
            pics[side] = os.path.join(self._apron_dir, "%s-%d.png" % (side, self._apron_n))
            A.preview(im).save(pics[side], compress_level=1)
            info[side] = {"pt": lay.pt, "small": lay.pt < A.USUAL_PT, "out": lay.left_out, "lost": lay.lost,
                          "empty": not lay.items}
            old = os.path.join(self._apron_dir, "%s-%d.png" % (side, self._apron_n - 3))
            if os.path.isfile(old):
                os.remove(old)
        return pics, info, error

    def _apron_drawn(self, run, pics, info, error):
        if run == self._apron_run:
            self._apron_say(pics=pics, info=info, error=error)

    # -------------------------------------------------------------- background
    def _apron_picture(self, project, side, path):
        """Put the picture *path* behind the card; False with the reason said when it cannot be."""
        from ..core import apron_cards as A
        st = self.get("apron")
        if not st or st["project"] != project:
            compat.messagebox.showinfo(TITLE, "Open the Apron cards window of the picture's project to use it.")
            return False
        try:
            name = A.keep_background(project, path)
        except (A.CardError, OSError) as e:
            compat.messagebox.showwarning(TITLE, str(e))
            return False

        def change(cards):
            cards["left" if cards["same"] else side]["back"]["file"] = name
        if not self._apron_change(change):
            return False
        self._apron_say(picker=None)
        return True

    @rpc
    def apron_pictures(self, query=""):
        """The picker, open on the project's pictures whose name has *query* in it."""
        st = self.get("apron")
        if not st:
            return False
        if self._apron_pics is None:
            run = self._apron_run
            self._apron_say(picker={"finding": True, "query": query, "pics": [], "more": 0})
            self._flush_tabs()

            def find():
                try:
                    pics = pictures_of(st["project"])
                except Exception:                       # noqa: BLE001 - Browse... still works
                    log.exception("pictures of %s", st["project"])
                    pics = []
                self.ctx.loop.post(landed, pics)

            def landed(pics):
                now = self.get("apron")
                if run == self._apron_run and now and now["picker"]:
                    self._apron_pics = pics
                    self.apron_pictures(now["picker"]["query"])

            if not st["picker"]:
                threading.Thread(target=find, name="apron-pictures", daemon=True).start()
            return True
        words = str(query or "").casefold().split()
        hits = [p for p in self._apron_pics if all(w in p[0].casefold() for w in words)]
        self._apron_say(picker={"finding": False, "query": query, "more": max(0, len(hits) - MOST),
                                "pics": [{"rel": rel, "path": path} for rel, path in hits[:MOST]]})
        return True

    @rpc
    def apron_pictures_close(self):
        self._apron_pics = None                         # looked for again next time: a replacement may be new
        self._apron_say(picker=None)
        return True

    @rpc
    def apron_pick(self, side, path):
        st = self.get("apron")
        if not st or side not in ("left", "right") or path not in {p for _r, p in self._apron_pics or ()}:
            return False
        ok = self._apron_picture(st["project"], side, path)
        if ok:
            self._apron_pics = None
        return ok

    @rpc
    def apron_browse(self, side):
        st = self.get("apron")
        if not st or side not in ("left", "right"):
            return False
        path = self.window.ask_open("apron_picture", "Picture for the card", filetypes=PICTURES)
        return self._apron_picture(st["project"], side, path) if path else False

    @rpc
    def apron_make(self, side):
        """Make a picture, at the card's own shape."""
        st, svc = self.get("apron"), self.window.service("images")
        size = self._apron_size(st["cards"]) if st else None
        if svc is None or not size or side not in ("left", "right"):
            return False
        k = 1216 / max(size)
        project = st["project"]
        return svc.mp_open_for("apron", "Apron cards" if st["cards"]["same"] else "Apron cards, %s card" % side, project,
                               (round(size[0] * k), round(size[1] * k)),
                               lambda path: self._apron_picture(project, side, path))

    # ------------------------------------------------------------------ scores
    @rpc
    def apron_scores(self):
        """Fill in the scores the game starts with, off its card image or game file, with the project's changes."""
        from ..core import extract_source, staged_changes
        from .tabs.defaults import read_image
        st = self.get("apron")
        if not st or self.get("job"):
            return False
        project, key = st["project"], st["key"]
        path = (extract_source.read_extract_source(project) or {}).get("input_path") or ""
        if not os.path.isfile(path):
            path = self.window.ask_open("apron_card", "The game's card image or game file")
            if not path:
                return False
        self._flush_tabs()

        def work(_progress, _cancel):
            res = read_image(path, key)
            if res[0] == "err":
                raise res[1]
            return starting_scores(res, staged_changes.load(project))

        def done(scores, error):
            if error is not None or not scores:
                compat.messagebox.showinfo(TITLE, "The starting scores could not be read: %s" % error if error is not None
                                           else "This game's starting scores can't be read. Type them in instead.")
                return
            now = self.get("apron")
            if now and now["project"] == project:
                self._apron_change(lambda cards: cards["right"].update(scores=scores))

        self._start_job(TITLE, "Reading the starting scores...", work, done)
        return True

    # ------------------------------------------------------------------- paper
    def _apron_pdf(self, path, then):
        """Draw both cards at print size and write the PDF to *path* on a worker, then ``then()``."""
        from ..core import apron_cards as A
        st = self.get("apron")
        size = self._apron_size(st["cards"])
        cards, project, rules = st["cards"], st["project"], self._apron_rules
        self._apron_say(saving=True)

        def write():
            try:
                pics = {s: A.draw(project, cards, s, size, rules)[0] for s in A.SIDES}
                data = A.to_pdf(pics, size, cards["paper"], self._apron_name())
                with open(path, "wb") as f:
                    f.write(data)
                err = None
            except Exception as e:                      # noqa: BLE001 - said to the user
                log.exception("apron cards PDF")
                err = e
            self.ctx.loop.post(landed, err)

        def landed(err):
            self._apron_say(saving=False)
            if err is not None:
                compat.messagebox.showerror(TITLE, "The PDF could not be made: %s" % err)
            else:
                then()
        threading.Thread(target=write, name="apron-pdf", daemon=True).start()

    def _apron_ready(self):
        st = self.get("apron")
        return bool(st and not st["reading"] and not st["saving"] and not st.get("error")
                    and self._apron_size(st["cards"]))

    def _apron_name(self):
        game = (self._apron_rules or {}).get("game") or ""
        name = " ".join(re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", "%s apron cards" % game).split()).strip(" .")
        return name[:1].upper() + name[1:]

    @rpc
    def apron_save(self):
        if not self._apron_ready():
            return False
        st = self.get("apron")
        path = self.window.ask_save("apron_cards", "Save the apron cards", initialfile=self._apron_name() + ".pdf",
                                    filetypes=[("PDF", "*.pdf")], defaultextension=".pdf", initialdir=st["project"])
        if not path or not self._apron_ready():
            return False
        self._apron_pdf(path, lambda: self.window.append_log(
            "Saved the apron cards: %s. Print them at 100%% (actual size)." % os.path.normpath(path), "success"))
        return True

    @rpc
    def apron_print(self):
        """Open the PDF in the system's viewer, to print from there: a browser's own print would scale it."""
        from ..core import desktop
        if not self._apron_ready():
            return False
        folder = os.path.join(tempfile.gettempdir(), "pad-apron-cards")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, self._apron_name() + ".pdf")

        def show():
            ok, err = desktop.open_path(path)
            self.ctx.loop.post(self.window.append_log, "Opened the apron cards to print: %s" % path if ok else
                               "Could not open the apron cards to print (%s). They are at %s" % (err, path),
                               "info" if ok else "error")
        self._apron_pdf(path, lambda: threading.Thread(target=show, name="apron-print", daemon=True).start())
        return True

    def _apron_quit(self):
        folder, self._apron_dir = self._apron_dir, None
        if folder:
            shutil.rmtree(folder, ignore_errors=True)
