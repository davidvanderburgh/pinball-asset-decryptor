"""The Emulate tab's Sound and video log, the half every maker shares (PAD-1071, PAD-2722, PAD-2754).

:class:`PlayLog` is the list the log window shows: numbered rows, the game's pauses, and what a page
needs to catch up. Spike 2 and 3 fill it from the playfield window's files
(:mod:`..plugins.stern.emulator_log`). Every other maker's emulator writes one plain file, read by
:class:`MakerLog`.

THE PLAIN FILE, ``played.jsonl`` in the rig's own folder, one JSON line per event, appended by the
hook inside the game (made only when the app asked: ``PAD_PLAYLOG=1``)::

    {"s": 1798800000.123, "k": "sound"|"music"|"video", "f": "path or name", "id": 12, "loop": 1, "ch": 0}
    {"s": ..., "log": "on"|"off", "why": "A sentence the window shows above the list."}

``s`` is the time of day in the emulator (seconds since 1970); only ``f`` or ``id`` is needed.
``tools/ap_emu/playtail.py`` follows it beside the game and adds the pauses, and the app keeps what it
says in ``played_<tab>_<slot>.jsonl`` with its own clock (``t``), so the log outlives an app restart.

WHICH FILE A LINE IS comes from the maker's resolver, a :class:`Files` or a subclass of it
(:func:`..webui.emulate_playlog.resolver_for` picks it).
"""
from __future__ import annotations

import json
import os
import time


def replaced_rels(project, left_out=()):
    """The Audio and Video tab files of *project* that are not the card's own any more, less the
    kinds this run leaves out (``plugins.stern.run_leave_out`` keys). Hashes what the shared cache does not
    know, so not for the UI thread."""
    from .checksums import changed_rels, read_baseline_any
    left = set(left_out or ())
    kinds = tuple(k for k, key in (("audio/", "sounds"), ("video/", "videos")) if key not in left)
    base = read_baseline_any(project) if kinds else None
    rels = [r for r in base or () if r.startswith(kinds)]
    return changed_rels(project, rels, base) if rels else set()


class Tail:
    """New whole JSON lines of one file since the last look; a file that shrank is a new run's."""

    def __init__(self, path):
        self.path = path
        self.pos = 0
        self.part = b""
        self.ino = None

    def read(self):
        """``(events, restarted)``."""
        try:
            with open(self.path, "rb") as f:
                st = os.fstat(f.fileno())
                restarted = st.st_size < self.pos or (self.pos > 0 and st.st_ino != self.ino)
                self.ino = st.st_ino
                if restarted:
                    self.pos, self.part = 0, b""
                f.seek(self.pos)
                data = f.read()
                self.pos = f.tell()
        except OSError:
            restarted = self.pos > 0            # taken out at Start
            self.pos, self.part = 0, b""
            return [], restarted
        data = self.part + data
        lines = data.split(b"\n")
        self.part = lines.pop()
        out = []
        for ln in lines:
            try:
                ev = json.loads(ln.decode("utf-8"))
            except ValueError:
                continue
            if isinstance(ev, dict):
                out.append(ev)
        return out, restarted


def length_text(secs):
    """Round 3: the Length column - "0.4 s", "12.0 s", "1:23"; "" when not known."""
    if secs is None or secs < 0:
        return ""
    if secs < 60:
        return "%.1f s" % secs
    m, s = divmod(int(round(secs)), 60)
    return "%d:%02d" % (m, s)


def at_text(t):
    try:
        return time.strftime("%H:%M:%S", time.localtime(float(t)))
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


class WriterClock:
    """When a line was written, from the writer's own seconds and the time it was read. The line
    read soonest after it was written says how far the two clocks are apart; one that seems to have
    been read much later than that means the writer's clock stood still or went back (a pause, a
    rewind), and the count starts again from it."""

    SLIP_S = 0.8

    def __init__(self):
        self.off = {}

    def read(self, t, own, boot=""):
        """The newest line of a batch read at *t* says *own*."""
        off = self.off.get(boot)
        late = t - own
        if off is None or late < off or late - off > self.SLIP_S:
            self.off[boot] = late

    def start(self, t, own, boot=""):
        return min(t, self.off[boot] + own)


def num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


class PlayLog:
    """The list a log window shows. ``rows`` is all of it, oldest first, each numbered ``i``; the
    numbers go on across runs, so a page that holds rows of the run before sees ``first`` move."""

    #: pauses a page is told of: only those since the oldest row that can still be playing matter
    PAUSES = 200

    #: rows kept: a long session's beginning goes first, the window never grows without bound
    KEEP = 20000

    def __init__(self, carry=None):
        self.rows = []
        self.first = carry.first + len(carry.rows) if carry is not None else 0     # the "i" of rows[0]
        self.status, self.why = "", ""
        self.note = ""             # a sentence of the maker's own on what this run's list leaves out
        self.replaced = set()
        self.pauses = []           # [from, to] of each pause, to None while it lasts
        self.since = 0.0

    def _trim(self):
        if len(self.rows) > self.KEEP:
            drop = len(self.rows) - self.KEEP
            self.rows = self.rows[drop:]
            self.first += drop

    def _timed(self, events, clock, own):
        """Each event's ``t`` as the moment it started; ``read`` keeps when it was read."""
        batches = {}               # the lines of one look at the log share the time they were read
        for ev in events:
            t = num(ev.get("t"))
            if t is not None:
                ev["read"] = t
                batches.setdefault((t, str(ev.get("boot") or "")), []).append(ev)
        for (t, boot), evs in batches.items():
            timed = [ev for ev in evs if own(ev) is not None]
            if timed:
                clock.read(t, max(own(ev) for ev in timed), boot)
            for ev in timed:
                ev["t"] = clock.start(t, own(ev), boot)
        return events

    def _pause(self, ev):
        t = num(ev.get("t"))
        if t is None:
            return
        open_ = bool(self.pauses) and self.pauses[-1][1] is None
        if ev["paused"] and not open_:
            self.pauses = self.pauses[-(self.PAUSES - 1):] + [[t, None]]
        elif not ev["paused"] and open_:
            self.pauses[-1][1] = t

    def page(self, after=-1):
        """What a page needs to catch up: ``{"first", "rows", "status", "why", "counts"}`` - the
        rows numbered past *after* (all of them for -1). ``first`` is the number of the oldest row
        kept: a page holding rows below it drops them (a new run, or the oldest let go). ``now``,
        ``since`` and ``pauses`` place a playing row's bar (PAD-2722)."""
        rows = [r for r in self.rows if r["i"] > after] if after >= self.first else list(self.rows)
        counts = {"sound": sum(1 for r in self.rows if r["kind"] == "sound"),
                  "video": sum(1 for r in self.rows if r["kind"] == "video")}
        return {"first": self.first, "rows": rows, "status": self.status, "why": self.why,
                "counts": counts, "note": self.note, "now": time.time(), "since": self.since, "pauses": self.pauses}


class Files:
    """Which of the project's files a line of the plain file is. Base of every maker's resolver: by
    the end of the path the game opened, ignoring case, folders deciding between files of one name."""

    #: the project folders of the Audio and Video tabs
    SOUNDS, CLIPS = ("audio/",), ("video/",)
    #: what the Details column and the tip call the number a game asks by
    ID_WORD = "Sound number"

    def __init__(self, project):
        self.project = project or ""
        self._secs = {}
        self._stem = {}
        for rel in self._rels():
            kind = "sound" if rel.lower().startswith(self.SOUNDS) else "video"
            stem = os.path.splitext(rel.rsplit("/", 1)[-1])[0].lower()
            self._stem.setdefault((kind, stem), []).append(rel)

    def _rels(self):
        if not self.project or not os.path.isdir(self.project):
            return []
        from .checksums import read_baseline_any
        kinds = self.SOUNDS + self.CLIPS
        rels = [r for r in read_baseline_any(self.project) if r.lower().startswith(kinds)]
        if rels:
            return rels
        out = []
        for top in kinds:                       # a project with no record of its files yet
            for base, _dirs, names in os.walk(os.path.join(self.project, top.rstrip("/"))):
                sub = os.path.relpath(base, self.project).replace(os.sep, "/")
                out += [sub + "/" + n for n in names if not n.startswith(".")]
        return out

    def find(self, kind, path):
        """``(rel, several)``: the one project file *path* is, or "" and whether several could be."""
        parts = [x for x in str(path or "").replace("\\", "/").lower().split("/") if x not in ("", ".", "..")]
        if not parts:
            return "", False
        stem = os.path.splitext(parts[-1])[0]
        cands = self._stem.get((kind, stem)) or self._stem.get((kind, parts[-1])) or []
        best, top = [], -1
        for rel in cands:
            have = rel.lower().split("/")
            n = 0
            while n + 1 < min(len(have), len(parts)) and have[-2 - n] == parts[-2 - n]:
                n += 1
            n = n * 2 + (have[-1] == parts[-1])
            if n > top:
                best, top = [rel], n
            elif n == top:
                best.append(rel)
        return (best[0], False) if len(best) == 1 else ("", len(best) > 1)

    def resolve(self, kind, ev):
        """*kind* is "sound" or "video". ``{"name", "rel"}`` and, when there is more to say, ``what``
        (the Details column) and ``tip`` (lines)."""
        path = str(ev.get("f") or "")
        rel, several = self.find(kind, path)
        name = os.path.splitext(os.path.basename((rel or path).replace("\\", "/")))[0]
        out = {"name": name, "rel": rel}
        if several:
            out["tip"] = ["Several of this project's files have this name, so none is opened from here."]
        return out

    def seconds(self, rel):
        """How long the project file *rel* plays, or None."""
        if rel not in self._secs:
            out = None
            path = os.path.join(self.project, rel)
            try:
                import wave
                with wave.open(path, "rb") as w:
                    if w.getframerate() > 0:
                        out = w.getnframes() / float(w.getframerate())
            except Exception:                              # noqa: BLE001 - not a plain WAV
                try:
                    from .audio import probe_duration
                    out = probe_duration(path) or None
                except Exception:                          # noqa: BLE001
                    out = None
            self._secs[rel] = out
        return self._secs[rel]


class MakerLog(PlayLog):
    """The rows of every maker but Stern's Spike 2 and 3, from the file the app keeps of a run."""

    def __init__(self, path, names, carry=None):
        super().__init__(carry)
        self.names = names
        self.tail = Tail(path)
        self.replaced = self._read_replaced()

    def _replaced_file(self):
        return os.path.splitext(self.tail.path)[0] + "_replaced.json"

    def _read_replaced(self):
        try:
            with open(self._replaced_file(), encoding="utf-8") as f:
                return {str(r) for r in json.load(f)}
        except (OSError, ValueError, TypeError):
            return set()

    def set_replaced(self, rels):
        """What this run plays in place of the game's own, kept for an app started later."""
        self.replaced = set(rels)
        try:
            with open(self._replaced_file(), "w", encoding="utf-8") as f:
                json.dump(sorted(self.replaced), f)
        except OSError:
            pass

    def poll(self, now=None):                              # noqa: ARG002 - Spike 2's reader takes it
        events, restarted = self.tail.read()
        if restarted:
            self.first += len(self.rows)
            self.rows, self.pauses, self.since = [], [], 0.0
            self.status, self.note = "", ""
        for ev in events:
            if "paused" in ev:
                self._pause(ev)
            elif "log" in ev:
                self.status = "on" if ev["log"] == "on" else "off"
                self.note = str(ev.get("why") or "")
            elif num(ev.get("t")) is not None and ev.get("k") in ("sound", "music", "video"):
                row = self._row(ev)
                row["i"] = self.first + len(self.rows)
                self.rows.append(row)
        self._trim()
        return bool(events or restarted)

    def _row(self, ev):
        kind = "video" if ev["k"] == "video" else "sound"
        got = self.names.resolve(kind, ev)
        rel = got.get("rel") or ""
        number = ev.get("id")
        name = got.get("name") or (str(number) if number is not None else "") or ("a clip" if kind == "video" else "a sound")
        loop = bool(ev.get("loop"))
        secs = self.names.seconds(rel) if rel else None
        what = [got.get("what") or ("#%s" % number if number is not None else "")]
        what += ["music"] * (ev["k"] == "music") + ["loops"] * loop
        tip = ["%s %s" % ({"video": "Clip", "music": "Music"}.get(ev["k"], "Sound"), name)]
        if number is not None:
            tip.append("%s %s" % (self.names.ID_WORD, number))
        tip += list(got.get("tip") or ())
        if rel:
            tip.append("%s tab: %s" % ("Video" if kind == "video" else "Audio", rel))
        elif not got.get("tip"):
            tip.append("Not one of this project's files.")
        row = {"t": float(ev["t"]), "at": at_text(ev["t"]), "kind": kind, "name": name,
               "what": ", ".join(w for w in what if w), "rel": rel, "rels": [rel] if rel else [],
               "secs": secs, "len": length_text(secs), "loop": loop, "ch": ev.get("ch"), "tip": tip}
        if ev["k"] == "music":
            row["song"] = True
        if rel and rel in self.replaced:
            row["replaced"] = True
            tip.append("You replaced this file, and this run played your version.")
        return row
