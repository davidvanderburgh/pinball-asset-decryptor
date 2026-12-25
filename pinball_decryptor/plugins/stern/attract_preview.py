"""PAD-2350: a Stern Spike 2 or Spike 3 (PAD-2371) game's attract mode for the Attract tab's Play (:mod:`...core.attract_play` lays it out).

What comes from where:

* the screens, their order in the table and most of their times: the game's program (:mod:`.attract_items`);
* which of them a machine shows, the times the table does not say, the default words and the clip lists: measured in
  the emulator per build (``data/attract_times.json``, made by ``scripts/attract_census.py``). A build nobody has
  measured shows every screen the game shows unasked, for the table's time (:attr:`Preview.guess`);
* the picture of a screen: the game's own scene, drawn by the scene renderer. The page's code names the scene's label
  and, after it, the boxes its words go in;
* a clip: the project's own (as the owner changed it), else the card's.

The other makers' adapter is plugins/jjp/maker_attract.py; the timeline (core/attract_play.py) and the page's player are
shared."""

import contextlib
import hashlib
import json
import os
import struct
import threading

from ...core import attract_play

#: the picture's size (the machine's 1360 x 768, scaled down for the page)
SHOWN = (1020, 576)
#: the words in the corner of every screen, as a machine on free play has them
CORNER = {"Credits": "FREE PLAY", "Pricing": ""}
#: scenes read for one game at most (their pictures are taken off the card for it)
MOST_SCENES = 4
TIMES = os.path.join(os.path.dirname(__file__), "data", "attract_times.json")

_times = None


# ---- what was measured ------------------------------------------------------------------------------------------
def signature(pages):
    """The attract table of a build, whoever changed its pictures: every entry's page, test and time."""
    text = ";".join("%x,%x,%.3f" % (p.page, p.test, p.seconds) for p in pages)
    return hashlib.sha1(text.encode()).hexdigest()[:12]


def shape(pages):
    """The table without its addresses: the same in a newer build whose attract mode did not change."""
    text = ";".join("%d,%.3f" % (bool(p.test), p.seconds) for p in pages)
    return hashlib.sha1(text.encode()).hexdigest()[:12]


def measured(game_dir, pages):
    """The measured facts of this build, or None."""
    global _times
    if _times is None:
        try:
            with open(TIMES, encoding="utf-8") as f:
                _times = json.load(f)["games"]
        except (OSError, ValueError, KeyError):
            _times = []
    sig, form = signature(pages), shape(pages)
    return next((g for g in _times if g["sig"] == sig), None) or next(
        (g for g in _times if g["shape"] == form and g["game"] == game_dir), None)


def clip_length(data):
    """Seconds of an mp4 / mov (its ``mvhd``), 0 when it has none."""
    i = data.find(b"mvhd")
    if i < 0:
        return 0.0
    try:
        scale, ticks = struct.unpack_from(">IQ", data, i + 24) if data[i + 4] else struct.unpack_from(">II", data, i + 16)
    except struct.error:
        return 0.0
    return ticks / scale if scale else 0.0


@contextlib.contextmanager
def _open(image):
    """A reader of the card *image*'s games."""
    from . import engine as E, spike3
    # parity: dispatch, each era has its own card reader, Spike 3 is encrypted
    if spike3.is_spike3_card(image):
        from . import spike3_card
        from .ext4 import Ext4Reader
        vol = spike3_card.open_games(image)
        try:
            yield Ext4Reader(vol, 0, vol.size)
        finally:
            getattr(vol, "close", lambda: None)()
        return
    with open(image, "rb") as f:
        yield E._locate(f, E._linux_partitions(image))[0]


def _names_of(raw, pages):
    """``{entry: [the C strings the screen's code names, in its order]}`` from the game program *raw*."""
    from . import attract_items as AI
    if raw[4:5] == b"\x02":                             # a 64-bit program: Spike 3
        from .screen_time import _Elf64
        e = _Elf64(raw)
        return {p.entry: AI._a64_strings_of(e, p.page) for p in pages}
    from .portchallenge import Elf
    e = Elf(raw)
    return {p.entry: AI._strings_of(e, p.page) for p in pages}


class _OneScene:
    """:func:`.engine.extract_radium_images`'s reader over scenes already read."""

    def __init__(self, scenes):
        self.scenes = list(scenes.items())

    def iter_regular_files(self, **_kw):
        for n, (path, data) in enumerate(self.scenes):
            yield path, n, {"size": len(data), "n": n}

    def read_file_bytes(self, node):
        return self.scenes[node["n"]][1]


class Preview:
    """One project's attract mode, drawn as the page asks. Safe from any thread."""

    def __init__(self, project, prof, pages, folder):
        """*folder*: an empty one of the caller's, for the pictures and clips."""
        self.project, self.prof, self.pages, self.folder = project, prof, pages, folder
        self.facts = measured(prof.game_dir, pages)
        self.guess = self.facts is None
        self._lock = threading.RLock()
        self._ready = False
        self._labels = {}               # entry -> (scene key, frame, [box names])
        self._clips = {}                # entry -> clip name its code asks for
        self._trees, self._homes = {}, {}
        self._fonts, self._cache, self._inks = {}, {}, {}
        self._lengths, self._stamps = {}, {}
        self._pngs = {}
        self.image = ""

    # -- the steps -------------------------------------------------------------------------------------------------
    def shown(self):
        """The entries the machine shows, in a set."""
        if self.facts:
            return set(self.facts["order"])
        return {p.entry for p in self.pages if p.page and not p.test}

    def film_lists(self, p):
        if self.facts:
            return (self.facts.get("films") or {}).get(str(p.entry)) or []
        return [[self._clips[p.entry]]] if p.entry in self._clips else []

    def steps(self, rec):
        """One round for the project's record *rec*: the game's screens left on, the owner's items between them."""
        from . import attract_items as AI
        shown, hidden = self.shown(), set(rec.hidden)
        secs = {int(k): v for k, v in ((self.facts or {}).get("seconds") or {}).items()}
        turn = (self.facts or {}).get("back_turns")

        def own(entry, where):
            got = []
            for i, it in enumerate(rec.items):
                if it.entry != entry or it.where != where:
                    continue
                clip = it.file if it.kind == "clip" and os.path.isfile(it.file) else ""
                s = AI.clip_ms(AI.clip_seconds(clip), it.seconds, False) / 1000.0 if clip else float(it.seconds or 5)
                got.append({"key": "i%d" % i, "kind": "own", "seconds": s, "file": clip, "item": i,
                            "name": it.label()})
            return got

        def lay(off):
            out, turns = [], False
            for p in self.pages:
                turns = turns or p.entry == turn        # a turn on a screen taken off comes with the next one
                out += own(p.entry, "before")
                if p.entry in shown and p.entry not in off:
                    films = self.film_lists(p)
                    s = secs.get(p.entry) or (p.seconds + 0.067 if p.seconds else 0)
                    out.append({"key": "g%d" % p.entry, "kind": "film" if films else "slide", "seconds": s,
                                "films": films, "entry": p.entry, "name": p.name, "turns": turns})
                    turns = False
                out += own(p.entry, "after")
            return out
        # a round with nothing to show shows the game's own screens again (the runtime's rule)
        return lay(hidden) or lay(set())

    def rounds(self, rec):
        self.prepare()
        steps = self.steps(rec)
        self._measure({c for s in steps for clips in s.get("films") or () for c in clips})
        return attract_play.rounds(steps, (self.facts or {}).get("backs") or (), self._lengths)

    # -- the card --------------------------------------------------------------------------------------------------
    def prepare(self):
        """Read the program's labels and the scenes they are in (some seconds, once)."""
        with self._lock:
            if self._ready:
                return
            self._ready = True
            from . import attract_items as AI, engine as E, layered_test as LT, title_reader as TR
            self.image = AI.project_image(self.project)
            if not self.image:
                return
            clips = self._manifest()
            want = [p for p in self.pages if p.page and p.entry in self.shown()]
            strings = _names_of(bytes(TR.game_program(self.image)[2]), want)
            for entry, ss in strings.items():
                clip = next((s for s in ss if s in clips), "")
                if clip:
                    self._clips[entry] = clip
            scenes = self._scenes(strings)
            if not scenes:
                return
            home = os.path.join(self.folder, "scene")
            os.makedirs(home, exist_ok=True)
            E.extract_radium_images(_OneScene(scenes), home, log=lambda *a, **k: None)
            try:
                own = LT.scene_tree(self.project)       # the project's own scenes first: the owner's changes
            except (LT.Refused, ValueError, OSError):
                own = {}
            for key, man in LT.scene_tree(home).items():
                mine = own.get(key)
                self._trees[key] = mine or man
                self._homes[key] = self.project if mine else home
            for entry, ss in strings.items():
                self._place(entry, ss)

    def _place(self, entry, ss):
        """The scene, the frame and the boxes of a screen: the first of its names that is a label of a scene."""
        for n, s in enumerate(ss):
            for key, man in self._trees.items():
                at = {name: frame for name, frame in man["root"].get("labels") or ()}
                label = s if s in at else ""
                if not label:
                    continue
                boxes = [b for b in ss[n + 1:] if b not in at]
                if n and not boxes:
                    boxes = [b for b in ss[:n] if b not in at]
                self._labels[entry] = (key, at[label], boxes)
                return

    def _scenes(self, strings):
        """The scenes that hold most of the screens' names, ``{card path: bytes}``."""
        names = {s for ss in strings.values() for s in ss if 3 < len(s) < 60 and " " not in s and "/" not in s}
        keys = {s: struct.pack("<Q", len(s)) + s.encode("ascii", "replace") for s in names}
        top, found = "%s/assets/lcd/" % self.prof.game_dir, []
        with _open(self.image) as reader:
            for path, _ino, node in reader.iter_regular_files(max_depth=12):
                if node is None or not path.endswith("/scene.radium") or not path.lstrip("/").startswith(top):
                    continue
                data = bytes(reader.read_file_bytes(node))
                hit = {s for s, k in keys.items() if k in data}
                if hit:
                    found.append((hit, path, data))
        out, left = {}, set(names)
        while found and len(out) < MOST_SCENES:
            best = max(found, key=lambda x: (len(x[0] & left), -len(x[2])))
            if len(best[0] & left) < 1:
                break
            left -= best[0]
            out[best[1]] = best[2]
            found.remove(best)
        return out

    # -- the pictures ------------------------------------------------------------------------------------------------
    def _words(self, entry, boxes):
        got = ((self.facts or {}).get("words") or {}).get(str(entry))
        if isinstance(got, list):                       # title, initials, score: in the order the page fills them
            return dict(zip(boxes, got))
        return dict(got or {})

    def slide(self, key):
        """The picture of step *key* as a PNG file, or "" when the app cannot draw it."""
        self.prepare()
        with self._lock:
            if key not in self._pngs:
                try:
                    self._pngs[key] = self._draw(int(key[1:]))
                except Exception:                       # noqa: BLE001 - the page shows the screen's name
                    self._pngs[key] = ""
            return self._pngs[key]

    def _draw(self, entry):
        got = self._labels.get(entry)
        if got is None:
            return ""
        from PIL import Image
        from . import fontrender, layered_test as LT, scene_eval, scene_render
        key, frame, boxes = got
        man, home = self._trees[key], self._homes[key]
        words = self._words(entry, boxes)
        draws = []
        for d in LT.without_stand_ins(scene_eval.draw_list(man, frame)):
            if d.get("kind") == "text":
                path = "/".join(str(x) for x in d.get("path") or ())
                last = path.rsplit("/", 1)[-1]
                if path in CORNER:
                    text = CORNER[path]
                elif words:                             # only what the machine wrote: the others were left blank
                    text = words.get(path, words.get(last, ""))
                else:
                    text = d.get("text")
                if not text:
                    continue
                d = dict(d, text=text)
            draws.append(d)
        if key not in self._fonts:
            self._fonts[key] = fontrender.load_fonts(home)
        got = scene_render.render_tree(home, man, frame=frame, draws=draws, split=set(range(len(draws))),
                                       fonts=self._fonts[key], cache=self._cache.setdefault(key, {}),
                                       inks=self._inks.setdefault(key, {}))
        layer = (got["sel"] if isinstance(got, dict) else got).convert("RGBA")
        out = os.path.join(self.folder, "g%d.png" % entry)
        layer.resize(SHOWN, Image.LANCZOS).save(out, compress_level=1)
        return out

    # -- the clips -----------------------------------------------------------------------------------------------------
    def _manifest(self):
        from . import clip_variants as CV
        if not hasattr(self, "_man"):
            self._man = {os.path.splitext(os.path.basename(rel))[0]: (rel, path)
                         for rel, path in CV.manifest(self.project).items()}
        return self._man

    def card(self, it):
        """The picture of the owner's photo or text card *it* as a PNG file, or ""."""
        from . import attract_items as AI
        files = [f for f in [it.file] + [p["file"] for p in it.pictures()] if f and os.path.isfile(f)]
        mark = repr((it.kind, it.text, it.file, it.look, [(f, os.path.getmtime(f)) for f in files]))
        out = os.path.join(self.folder, "i%s.png" % hashlib.sha1(mark.encode("utf-8", "replace")).hexdigest()[:16])
        if not os.path.isfile(out):
            try:
                AI.render_card(it, out, SHOWN[0], SHOWN[1], quick=True)
            except Exception:                           # noqa: BLE001 - the page shows the item's name
                return ""
        return out

    def _file(self, name):
        """The project's own file of clip *name*, or ""."""
        rel = (self._manifest().get(name) or ("",))[0]
        mine = os.path.join(self.project, *rel.split("/")) if rel else ""
        return mine if mine and os.path.isfile(mine) else ""

    def _off_card(self, names):
        """``(name, bytes)`` of each clip of *names* that is on the card."""
        from . import mode_write as MW
        if not self.image or not names:
            return
        with _open(self.image) as reader:
            for name in names:
                node = MW.lookup(reader, self._manifest()[name][1])
                if node is not None:
                    yield name, bytes(reader.read_file_bytes(node))

    def clip(self, name):
        """The clip *name* as a file the page can play: the project's, else the card's copy, or ""."""
        if name not in self._manifest():
            return ""
        mine = self._file(name)
        if mine:
            return mine
        self.prepare()
        with self._lock:
            out = os.path.join(self.folder, os.path.basename(self._manifest()[name][0]))
            if os.path.isfile(out):
                return out
            try:
                for _name, data in self._off_card([name]):
                    with open(out + ".part", "wb") as f:
                        f.write(data)
                    os.replace(out + ".part", out)
                    return out
            except Exception:                           # noqa: BLE001 - an unreadable card: the page shows the name
                pass
            return ""

    def _measure(self, names):
        """The lengths of the clips *names*, read once."""
        with self._lock:
            far = []
            for n in sorted(names & set(self._manifest())):
                mine = self._file(n)
                stamp = os.path.getmtime(mine) if mine else 0
                if self._stamps.get(n) == stamp:        # a clip replaced since is measured again
                    continue
                self._stamps[n] = stamp
                if mine:
                    with open(mine, "rb") as f:
                        self._lengths[n] = clip_length(f.read())
                else:
                    far.append(n)
            try:
                for n, data in self._off_card(far):
                    self._lengths[n] = clip_length(data)
            except Exception:                           # noqa: BLE001 - the measured or usual time is taken
                pass
