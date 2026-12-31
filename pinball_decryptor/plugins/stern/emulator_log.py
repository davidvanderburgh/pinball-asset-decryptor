"""PAD-1071: the Emulate tab's Sound and video log - every sound and clip the game started, in order.

A field request: run the emulator, see what the game played during a game, and open those sounds
and clips afterwards straight from the list, in a window of its own beside the game.

WHERE THE ROWS COME FROM, two files the playfield window appends to beside the Emulate tab's volume
file during a run (and the tab empties at each Start, so they hold the last run until the next):

* the CLIPS: ``clips_seen_<slot>.jsonl`` (PAD-827, ``tools/spike2_emu/clipwatch.py``): one line per
  clip the game asked the video host for, with the Video tab row it is (:mod:`.clip_seen`'s map),
  the switch made just before it, and a line when it is first seen looping;
* the SOUNDS: ``sounds_seen_<slot>.jsonl`` (``tools/spike2_emu/soundwatch.py``): one line per
  request the game's sound worker took, as the mode runtime logs it (``soundlog.on``), and a line
  saying whether this run's sounds are logged at all (``{"log": "on"|"off", "why"}``).

A sound request is a NUMBER in the game's code; the project's ``sound_requests.tsv`` (Extract,
PAD-635) names it - its Sound Test name, the decoded sounds it plays - and :func:`.clip_sounds.audio_files`
finds those on the Audio tab whatever the files were renamed to. A request the map does not name
(a song in a music bank, a project extracted before the map) is listed by its number.

WHICH RECORDING (round 2: "the very short ones are missing here and there"). Every request the game
makes reaches the log (emulator-proven, bursts of four a second too), but nearly half of them play
one of several recordings (Deadpool Pro 1.16: 377 of 853; a spinner's four in turn), and a row that
named and played the first one sent the user looking for the one he heard. The runtime now logs the
record key the engine looked up just after the request (``{"key"}`` lines), and the project's
``sound_keys.tsv`` (Extract writes it) turns the key into the Audio tab file: the row names and plays
that one. A row of several recordings waits up to :data:`HOLD_S` for its key before it is shown, so
a row is whole when the page gets it; a project extracted before the keys file shows the first, and
its tip says so.

AND WHICH REQUESTS DID NOT SOUND. The same run showed the other side: the game asks for sounds it then
does not play - Deadpool's Colossus line four times in a second while a call it ranks higher held the
voice, two requests in one millisecond of which one sounded. With the keys known, a request that plays
always shows its recording's key, so a row of the project's sounds with none within :data:`HOLD_S`
is marked ``unplayed`` ("not played", dimmed), and the list is what was heard.

WHEN IT STARTED (PAD-2722: a bar runs on a playing row for the sound's length). The playfield window
reads the run's logs a few times a second and stamps a whole batch with the time it READ them, up to
half a second late. Each line also carries the clock of the program that wrote it (the runtime's
``ms``, the video host's ``s``), and :class:`_Clock` ties that clock to the wall by the promptest
line read so far, so a row's ``t`` is when it started. The page gets the app's time (``now``), the
game's pauses (``pauses``) and when this boot began (``since``), and places its bars from those.

WHICH ROWS ARE YOURS. At Start the tab notes the project's audio and video files that differ from
the card's own (``sounds_replaced_<slot>.json``): a row of one of them is ``replaced``. It is what
this run plays, not what is assigned since.
"""
from __future__ import annotations

import json
import os
import time

from .clip_seen import seen_file as clips_file


def sounds_file(ctl_dir, slot):
    """What the playfield window heard, one JSON line per sound, beside the volume file."""
    return os.path.join(ctl_dir, "sounds_seen_%d.jsonl" % int(slot or 0))


def replaced_file(ctl_dir, slot):
    """The project files the run plays in place of the card's own, kept for an app started later."""
    return os.path.join(ctl_dir, "sounds_replaced_%d.json" % int(slot or 0))


def clear_sounds(ctl_dir, slot):
    """At Start: the last run's sounds go (its clips go with :func:`.clip_seen.write_names`)."""
    for p in (sounds_file(ctl_dir, slot), replaced_file(ctl_dir, slot)):
        try:
            os.remove(p)
        except OSError:
            pass


def read_replaced(ctl_dir, slot):
    try:
        with open(replaced_file(ctl_dir, slot), encoding="utf-8") as f:
            return {str(r) for r in json.load(f)}
    except (OSError, ValueError, TypeError):
        return set()


def write_replaced(ctl_dir, slot, rels):
    try:
        with open(replaced_file(ctl_dir, slot), "w", encoding="utf-8") as f:
            json.dump(sorted(rels), f)
    except OSError:
        pass


def replaced_rels(project, left_out=()):
    """The Audio and Video tab files of *project* that are not the card's own any more, less the
    kinds this run leaves out (:mod:`.run_leave_out` keys). Hashes what the shared cache does not
    know, so not for the UI thread."""
    from ...core.checksums import changed_rels, read_checksums
    left = set(left_out or ())
    kinds = tuple(k for k, key in (("audio/", "sounds"), ("video/", "videos")) if key not in left)
    base = read_checksums(project) if kinds else None
    rels = [r for r in base or () if r.startswith(kinds)]
    return changed_rels(project, rels, base) if rels else set()


class _Tail:
    """New whole JSON lines of one file since the last look; a file that shrank is a new run's."""

    def __init__(self, path):
        self.path = path
        self.pos = 0
        self.part = b""

    def read(self):
        """``(events, restarted)``."""
        try:
            with open(self.path, "rb") as f:
                st = os.fstat(f.fileno())
                restarted = st.st_size < self.pos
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


class Names:
    """How a row is named from the project: ``sound(request)`` -> ``(name, [audio rels], [their idx])``,
    ``idx_of_key(key)`` -> the decoded sound a recording's record key is (or None)."""

    def __init__(self, project):
        from .clip_sounds import audio_files, read_keys, read_requests
        from .dj_mixer import song_sounds
        self.project = project or ""
        ok = bool(project and os.path.isdir(project))
        self._req = read_requests(project) if ok else {}
        self._files = audio_files(project) if ok else {}
        self._keys = read_keys(project) if ok else {}
        self.songs = song_sounds(project) if ok else set()
        self._secs = {}

    def sound(self, request):
        """``(name, rels, idxs, firsts)``: the request's Audio tab files, the ones it may start with
        first (``firsts`` of them: one is picked), then its later parts (a song's body after its
        opening, round 4)."""
        v = self._req.get(int(request))
        if not v:
            return "", [], [], 0
        rels, idxs, firsts = [], [], 0
        for n, i in enumerate(list(v["idx"]) + list(v["also"] or ())):
            if i in self._files and i not in idxs:
                rels.append(self._files[i])
                idxs.append(i)
                firsts += n < len(v["idx"])
        return v["name"] or "", rels, idxs, firsts

    def add_moved(self, moved):
        """PAD-2710: the run's replaced sounds that play from a record of their own, ``{stock key:
        new key}`` (:func:`.engine.moved_sound_keys`): the new key names the same Audio tab file."""
        for old, new in (moved or {}).items():
            if new and old in self._keys:
                self._keys = dict(self._keys, **{new: self._keys[old]})

    def idx_of_key(self, key):
        idx = self._keys.get(str(key or "").lower())
        return idx if idx in self._files else None

    def rel_of(self, idx):
        return self._files.get(idx, "")

    def has_map(self):
        return bool(self._req)

    def has_keys(self):
        return bool(self._keys)

    def seconds(self, rel):
        """Round 3: how long the Audio tab file *rel* plays (its WAV header), or None."""
        if rel in self._secs:
            return self._secs[rel]
        out = None
        try:
            import wave
            with wave.open(os.path.join(self.project, rel), "rb") as w:
                if w.getframerate() > 0:
                    out = w.getnframes() / float(w.getframerate())
        except Exception:                                  # noqa: BLE001 - not a WAV we can read
            out = None
        self._secs[rel] = out
        return out


def length_text(secs):
    """Round 3: the Length column - "0.4 s", "12.0 s", "1:23"; "" when not known."""
    if secs is None or secs < 0:
        return ""
    if secs < 60:
        return "%.1f s" % secs
    m, s = divmod(int(round(secs)), 60)
    return "%d:%02d" % (m, s)


def _clock(t):
    try:
        return time.strftime("%H:%M:%S", time.localtime(float(t)))
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


#: how long a row of several recordings waits for the key of the one it played (the runtime logs it
#: 1-5 ms after the request; the playfield reads the log four times a second)
HOLD_S = 1.0
#: a part that plays on this long is a song's body, not the next word of a callout (seconds)
SONG_PART_S = 20.0


class _Clock:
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


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


class Log:
    """The window's rows, read as they arrive. ``rows`` is the whole list (oldest first), each
    ``{"i", "t", "at", "kind": "sound"|"video", "name", "what", "rel", "rels", "tip"}``, ``i``
    counting on across runs; ``status`` says what the sound side of this run is ("on", "off", or ""
    before the runtime said, and on a runtime from before PAD-1071, which says nothing)."""

    #: pauses a page is told of: only those since the oldest row that can still be playing matter
    PAUSES = 200

    #: rows kept: a long session's beginning goes first, the window never grows without bound
    KEEP = 20000

    def __init__(self, ctl_dir, slot, project):
        self.sounds = _Tail(sounds_file(ctl_dir, slot))
        self.clips = _Tail(clips_file(ctl_dir, slot))
        self.names = Names(project)
        self.rows = []
        self.first = 0             # the "i" of rows[0]
        self.pending = []          # rows read, not yet shown: a sound of several recordings waits for its key
        self.status, self.why = "", ""
        self.keyed = False         # this run's runtime logs the recording each request played
        self.seen = set()          # round 4: (boot, runtime ms, line) of every sound line taken
        self.replaced = read_replaced(ctl_dir, slot)
        self._reset_clock()

    def _reset_clock(self):
        self.s_clock, self.v_clock = _Clock(), _Clock()
        self.pauses = []           # [from, to] of each pause, to None while it lasts
        self.boot, self.since = "", 0.0

    def reset(self):
        """A new run: the rows go, and the numbering goes on (a page sees ``first`` move)."""
        self.first += len(self.rows)
        self.rows = []
        self.pending = []
        self.status, self.why = "", ""
        self.keyed = False
        self.seen = set()
        self._reset_clock()

    def _timed(self, events, clock, own):
        """Each event's ``t`` as the moment it started; ``read`` keeps when it was read."""
        batches = {}               # the lines of one look at the log share the time they were read
        for ev in events:
            t = _num(ev.get("t"))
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
        t = _num(ev.get("t"))
        if t is None:
            return
        open_ = bool(self.pauses) and self.pauses[-1][1] is None
        if ev["paused"] and not open_:
            self.pauses = self.pauses[-(self.PAUSES - 1):] + [[t, None]]
        elif not ev["paused"] and open_:
            self.pauses[-1][1] = t

    def _booted(self, ev):
        """The game was started again in this run: what the boot before it played is over."""
        boot = ev.get("boot")
        if boot and boot != self.boot:
            if self.boot:
                self.since = ev["t"]
                if self.pauses and self.pauses[-1][1] is None:
                    self.pauses[-1][1] = ev["t"]
            self.boot = boot

    def poll(self, now=None):
        """Read what the files gained; True when anything a page shows changed."""
        now = time.time() if now is None else now
        sev, s_new = self.sounds.read()
        cev, c_new = self.clips.read()
        changed = bool(s_new or c_new)
        if changed:
            self.reset()
        sev = self._timed(self._new_only(sev), self.s_clock,
                          lambda ev: None if _num(ev.get("ms")) is None else ev["ms"] / 1000.0)
        cev = self._timed(cev, self.v_clock, lambda ev: _num(ev.get("s")))
        for ev in sev:
            if "paused" in ev:
                self._pause(ev)
                changed = True
                continue
            if "ms" in ev and "t" in ev:
                self._booted(ev)
            if ev.get("log") == "keys":
                self.keyed = True
            elif "log" in ev:
                self.status = "on" if ev.get("log") == "on" else "off"
                self.why = str(ev.get("why") or "")
                changed = True
            elif "key" in ev:
                if not self._played(ev):
                    self._next(ev)
            elif "next" in ev:
                self._next(ev)
            else:
                row = self._sound_row(ev)
                if row is not None:
                    row["read"] = ev.get("read", row["t"])
                    self.pending.append(row)
        for ev in cev:
            row = self._clip_row(ev)
            if row is not None:
                row["read"] = ev.get("read", row["t"])
                self.pending.append(row)
        return self._release(now) or changed

    def _new_only(self, events):
        """Round 4: the sound lines not taken before. A playfield window reopened during a run reads
        mode.log again from its first line; each line is named by the boot's first bytes and the
        runtime's clock, so a second copy is dropped (lines from before round 4 carry neither)."""
        out = []
        for ev in events:
            if "ms" in ev:
                k = (ev.get("boot"), ev["ms"], ev.get("request"), ev.get("key"), ev.get("next"), ev.get("log"))
                if k in self.seen:
                    continue
                self.seen.add(k)
            out.append(ev)
        return out

    def _played(self, ev):
        """A recording the engine looked up: the newest waiting row of a request that plays it."""
        idx = self.names.idx_of_key(ev.get("key"))
        if idx is None:
            return
        try:
            t = float(ev.get("t") or 0)
        except (TypeError, ValueError):
            return
        for r in reversed(self.pending):
            if (r["kind"] == "sound" and r.get("played") is None and idx in r["idxs"][:r["firsts"]]
                    and t - r["t"] <= HOLD_S):
                k = r["idxs"].index(idx)
                r["played"] = k
                r["rel"] = r["rels"][k]
                if r.pop("named_by_file", False):
                    r["name"] = os.path.splitext(os.path.basename(r["rel"]))[0]
                if r["firsts"] > 1:
                    r["what"] += "  %d of %d" % (k + 1, r["firsts"])
                    r["tip"] = [r["tip"][0]] + ["Played this time: %s (%d of its %d recordings)"
                                                 % (os.path.basename(r["rel"]), k + 1, r["firsts"])] + r["tip"][1:]
                return True
        return False

    #: how far back a song's later part looks for the song it continues (a whole song can run 12 minutes)
    PART_S = 3600.0

    def _next(self, ev):
        """Round 4: a recording the engine looked up with no request of its own - Iron Maiden's RUN
        plays its 7.5 s opening, then (7.55 s later) its body: a row of its own under the song's
        request, "part 2 of 3", with its file and length. A recording no song of this run names is
        listed by its file. One the project does not hold (a music bank's) is not listed."""
        idx = self.names.idx_of_key(ev.get("key") or ev.get("next"))
        if idx is None:
            return
        try:
            t = float(ev.get("t") or 0)
        except (TypeError, ValueError):
            return
        song = None
        for r in reversed(self.pending + self.rows[-400:]):
            if r["kind"] == "sound" and not r.get("part") and idx in r["idxs"] and t - r["t"] <= self.PART_S:
                song = r
                break
        rel = self.names.rel_of(idx)
        if song is not None:
            k = song["idxs"].index(idx)
            req = song["what"].split()[0]
            what = "%s  part %d of %d" % (req, k + 1, len(song["idxs"]))
            name = song["name"]
            tip = ["%s, part %d of %d: the game played it when the part before it ended (no request of "
                   "its own)" % (song["tip"][0], k + 1, len(song["idxs"])),
                   "Its file on the Audio tab: " + os.path.basename(rel)]
        else:
            what, name = "plays on", os.path.splitext(os.path.basename(rel))[0]
            tip = ["A recording the game played with no request of its own: the next part of a sound "
                   "started before this log's first row", "Its file on the Audio tab: " + os.path.basename(rel)]
        self.pending.append({"t": t, "at": _clock(t), "kind": "sound", "name": name, "what": what, "rel": rel,
                             "rels": [rel], "idxs": [idx], "firsts": 1, "played": 0, "part": True,
                             "hold": False, "tip": tip})

    def _is_song(self, r):
        """The game plays one song at a time, so the page ends a song's bar when the next one starts
        (PAD-2722). A song is a sound of the project's DJ Mixer list, or a long part that plays on after
        one. A short song a project does not list keeps its bar for its length."""
        if r.get("unplayed") or not r.get("idxs"):
            return False
        return bool(self.names.songs.intersection(r["idxs"])) or bool(r.get("part") and (r["secs"] or 0) >= SONG_PART_S)

    def _release(self, now):
        """The waiting rows in the order they started, up to the first still waiting for its key."""
        self.pending.sort(key=lambda r: r["t"])
        out = 0
        while self.pending:
            r = self.pending[0]
            if r.get("hold") and r.get("played") is None and now - r.get("read", r["t"]) < HOLD_S:
                break
            self.pending.pop(0)
            if r.get("hold") and r.get("played") is None:
                r["unplayed"] = True
                r["what"] += "  not played"
                r["tip"] = [r["tip"][0]] + ["Asked for, but the game did not play it this time: it was "
                                             "playing a sound it ranks higher, or this one already."] + r["tip"][1:]
            r.pop("hold", None)
            r.pop("read", None)
            if r["rel"] in self.replaced and not r.get("unplayed"):
                r["replaced"] = True
                r["tip"] = r["tip"] + ["You replaced this file, and this run played your version."]
            r.pop("named_by_file", None)
            if r["kind"] == "sound":                       # round 3: the length of the recording named
                r["secs"] = self.names.seconds(r["rel"]) if r["rel"] else None
                if self._is_song(r):
                    r["song"] = True
            r["len"] = length_text(r.get("secs"))
            r["i"] = self.first + len(self.rows)
            self.rows.append(r)
            out += 1
        if len(self.rows) > self.KEEP:
            drop = len(self.rows) - self.KEEP
            self.rows = self.rows[drop:]
            self.first += drop
        return bool(out)

    def _sound_row(self, ev):
        try:
            req = int(ev["request"])
            t = float(ev.get("t") or 0)
        except (KeyError, TypeError, ValueError):
            return None
        name, rels, idxs, firsts = self.names.sound(req)
        what = "Sound request %d%s" % (req, " (a numbered variant)" if ev.get("n") else "")
        tip = [what]
        if name:
            tip.append("Sound Test name: " + name)
        if firsts > 1:
            tip.append("It plays one of %d recordings each time: %s" % (
                firsts, ", ".join(os.path.basename(r) for r in rels[:firsts][:6])
                + (" and %d more" % (firsts - 6) if firsts > 6 else "")))
            if not self.names.has_keys():
                tip.append("Which one played is not known for this project, so the first is the one "
                           "played and opened. Extract the card into it again to see which one played.")
            elif not self.keyed:
                tip.append("Which one played is not known for this run (an emulator from before this "
                           "log named it), so the first is the one played and opened.")
        elif rels:
            tip.append("Its file on the Audio tab: " + os.path.basename(rels[0]))
        if len(rels) > firsts:                             # round 4: a song's later parts
            tip.append("Then its later parts, each listed as it starts: %s"
                       % ", ".join(os.path.basename(r) for r in rels[firsts:][:6]))
            if not (self.names.has_keys() and self.keyed):
                tip.append("They are not listed for this %s, so this row is only the opening."
                           % ("project (extract the card into it again)" if not self.names.has_keys()
                              else "run (an emulator from before this log)"))
        if rels:
            pass
        elif self.names.has_map():
            tip.append("None of the Audio tab's files is this request's: it is most likely a song "
                       "from a music bank, or a sound this project does not hold.")
        else:
            tip.append("This project has no record of the game's sound requests, so the sound is "
                       "not named. Extract the card into it again to name them.")
        label = name or (os.path.splitext(os.path.basename(rels[0]))[0] if rels else "Unnamed sound")
        return {"t": t, "at": _clock(t), "kind": "sound", "name": label, "what": "#%d" % req,
                "rel": rels[0] if rels else "", "rels": rels, "idxs": idxs, "firsts": firsts, "played": None,
                "hold": bool(rels) and self.names.has_keys() and self.keyed,
                "named_by_file": not name and bool(rels),
                "tip": tip}

    def _clip_row(self, ev):
        try:
            t = float(ev.get("t") or 0)
        except (TypeError, ValueError):
            return None
        rel = ev.get("rel") if isinstance(ev.get("rel"), str) else ""
        name = ev.get("name") or (os.path.splitext(os.path.basename(rel))[0] if rel else "") \
            or os.path.basename(str(ev.get("path") or "")) or "a clip"
        loop = bool(ev.get("loop"))
        try:
            secs = float(ev["dur"]) if ev.get("dur") else None    # round 3: frames / rate, clipwatch.py
        except (TypeError, ValueError):
            secs = None
        sw = str(ev.get("switch") or "")
        what = "loops" if loop else ("after " + sw if sw else "")
        tip = ["Clip %s%s" % (name, " (seen looping)" if loop else "")]
        if sw:
            tip.append("Started just after the switch " + sw)
        if rel:
            tip.append("Video tab: " + rel)
        else:
            tip.append("Not one of this project's Video tab rows (the run's card is another "
                       "title's, or the project has no video folder).")
        return {"t": t, "at": _clock(t), "kind": "video", "name": name, "what": what,
                "rel": rel, "rels": [rel] if rel else [], "secs": secs, "loop": loop,
                "ch": ev.get("ch"), "tip": tip}

    def page(self, after=-1):
        """What a page needs to catch up: ``{"first", "rows", "status", "why", "counts"}`` - the
        rows numbered past *after* (all of them for -1). ``first`` is the number of the oldest row
        kept: a page holding rows below it drops them (a new run, or the oldest let go). ``now``,
        ``since`` and ``pauses`` place a playing row's bar (PAD-2722)."""
        rows = [r for r in self.rows if r["i"] > after] if after >= self.first else list(self.rows)
        counts = {"sound": sum(1 for r in self.rows if r["kind"] == "sound"),
                  "video": sum(1 for r in self.rows if r["kind"] == "video")}
        return {"first": self.first, "rows": rows, "status": self.status, "why": self.why,
                "counts": counts, "now": time.time(), "since": self.since, "pauses": self.pauses}
