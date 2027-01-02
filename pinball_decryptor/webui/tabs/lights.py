"""Expression Lights tab (PAD-1040): the cabinet's expression light shows of a Stern Spike 2 card.

BEN (Discord): "if songs are swapped out, the expression lighting is no longer in sync with the replaced audio track"
(Led Zeppelin). David: "an expression light show creator just like the playfield light show creator", and "we should
be able to create and edit these light shows without having to disable IC for users since it does not affect gameplay
scoring".

The page makes the card's own shows for the blades down the cabinet's sides and the backbox speaker lights: the shows
down the left (new from a ready-made one or blank, duplicate, delete), a drawing of THIS game's cabinet in the middle
PLAYING the show picked (its lights read off the card's game program, painted by the runtime's own arithmetic,
static/js/tabs/cabfx.js) with the song it goes with playing under it, and on the right the show's song, its two lanes
of steps on a timeline over the song's waveform, and the step picked. PAD-1063: under the project's shows, the game's
own (Led Zeppelin's, Rush's, AC/DC Remastered's and Fallout's, a show for each song: :mod:`...plugins.stern.cab_stock`), played
here as the game plays them and made into a show of the project's in a press. Everything is the project's (``cab_shows`` in
``.staged_changes.json``, :mod:`...plugins.stern.cab_shows`); Write puts ``cabshow.cfg`` beside the mode runtime and
the game plays each show whenever it plays its song. Not a part of the mode maker: a card carrying only these shows
stays on Insider Connected (the runtime arms them before the score gate and never reaches it).
"""

import hashlib
import json
import os
import re
import threading

from .base import TabService, rpc
from .lights_patterns import PatternCalls

INTRO = ("Light shows of your own for the cabinet's expression lights - the blades down its sides and the speaker "
         "lights. Each one plays with a song, in attract mode or while a game is played.")
INSIDER = ("These shows change only the cabinet's lights, not the game or its scores: a card that carries only these "
           "shows stays on Insider Connected.")
#: PAD-2139: the page's intro on a JJP, Spooky or Pinball Brothers game
MAKER_INTRO = ("Light shows of your own for the cabinet's lights - the strips down its sides and rails and the lights "
               "on its backbox. Each show plays whenever the game plays its song, and goes onto the card with this "
               "game's modes.")
#: PAD-2358: a game with no lights down its cabinet; %s: maker_lights.where (PAD-2639: the maker's own word for the place)
BACKBOX_INTRO = ("Light shows of your own for the lights %s. Each show plays whenever the game plays "
                 "its song, and goes onto the machine with this game's modes.")
#: PAD-2139: a JJP game's intro: JJP calls the cabinet's light strips its Hot Rails
JJP_INTRO = ("Light shows of your own for the game's hot rails, the light strips along its cabinet, and the lights "
             "on its backbox. Each show plays whenever the game plays its song, and goes onto the card with this "
             "game's modes.")
#: the shortest sound the song list offers (audio_categories' music length)
SONG_MIN_SECONDS = 20.0
PEAKS = 600
#: the cached cabinet layout's version (2: the two speaker rings)
LAYOUT_V = 2
#: the cached game's own shows' version (PAD-1063)
STOCK_V = 3                                             # 3: Fallout's are read too (PAD-2643)


def _file_seconds(path):
    """How long the owner's file is, in any format the Audio tab takes (``detect_audio_info`` reads WAV and OGG only;
    an MP3, FLAC or M4A is asked of ffprobe, which keeps its answers). 0.0: not known."""
    from ...core import audio as _A
    try:
        got = _A.detect_audio_info(path)
        return (got.duration if got is not None else 0.0) or _A.probe_duration(path)
    except Exception:                                   # noqa: BLE001 - a file that is gone or cannot be read
        return 0.0


def _added_name(ver, names):
    """PAD-2637: what an added file is to its song, in words (*ver*: sound_modes.eq_key; *names*: the modes')."""
    from ...plugins.stern import sound_modes as SM
    m, _t, k = ver.lstrip("m").partition("t")
    out = []
    if m:
        m = int(m)
        out.append((names[m - 1].strip() if m <= len(names) else "") or SM.default_name(m))
    if k:
        out.append("file %s in turn" % k)
    return ", ".join(out)


def _added_songs(audio, files, names, listed=(), sounds=None):
    """PAD-2637: the songs the owner added to the game's (*files*: cab_shows.song_files), each a row of its own like
    :func:`_songs`'s, ``ver`` saying which file of its slot it is. *listed*: the slots :func:`_songs` lists - a file
    added to one of those is offered however short it is, or when its length cannot be read. *sounds*: ``{slot: (rel,
    name)}``, the game's sounds (PAD-2639: another maker's, whose songs go by name; None: a Stern scan's)."""
    from concurrent.futures import ThreadPoolExecutor
    from ...plugins.stern import sound_modes as SM
    if sounds is None:
        sounds = {SM.slot_key(s.rel_path): (s.rel_path, os.path.splitext(os.path.basename(s.rel_path))[0])
                  for s in list(getattr(audio, "_slots", ()) or ())} if files else {}
    out = []
    paths = sorted({p for slot, by in files.items() if slot in sounds for p in by.values() if os.path.isfile(p)})
    with ThreadPoolExecutor(max_workers=4) as pool:     # an MP3's length is a process of its own: a few at once
        lengths = dict(zip(paths, pool.map(_file_seconds, paths)))
    for slot, by in files.items():
        if slot not in sounds:
            continue
        rel, name = sounds[slot]
        for ver, path in by.items():
            if path not in lengths:                     # the file is gone
                continue
            secs = lengths[path]
            if secs < SONG_MIN_SECONDS and slot not in listed:
                continue
            base = os.path.basename(path)
            stem, what = os.path.splitext(base)[0], _added_name(ver, names)
            out.append({"id": "%d|%s" % (slot, ver), "slot": slot, "ver": ver, "rel": rel,
                        "name": "%s - %s" % (name, what if what.lower() == stem.lower() else "%s: %s" % (what, stem)),
                        "seconds": round(secs, 3), "path": path, "replaced": False, "file": base})
    return out


def _with_added(songs, added):
    """The songs with the added ones after the song each belongs to."""
    out = [dict(s, id=str(s["slot"])) for s in songs] + added
    out.sort(key=lambda r: (r["slot"] < 0, abs(r["slot"])))     # stable: a song first, its added files after it
    return out


def _song_id(show):
    """The song list's ``id`` for *show*'s song ("" with none)."""
    if show.get("slot") is None:
        return ""
    return "%d|%s" % (show["slot"], show["ver"]) if show.get("ver") else str(show["slot"])


def _twin_rank(audio, row):
    """PAD-2693: how surely *row*'s file is the one the machine will play, against another of the same song's: the
    game's own folder (a Spike 3 card's menu sounds, ``audio_spike_menu/``, count from 0 too), then a replacement on
    the Audio tab, then a file changed on disk (one the extract knows first), as a Write picks."""
    rel = row["rel"]
    own = rel.replace("\\", "/").split("/", 1)[0].lower() == "audio"
    changed = rel in (getattr(audio, "_changed", None) or ())
    foreign = rel in (getattr(audio, "_foreign", None) or ())
    replaced = bool(row["file"]) and os.path.basename(row["path"]) == row["file"]     # its file still there
    return own, replaced, changed and not foreign, changed


def _one_each(audio, rows):
    """PAD-2693: one row a song. A project can hold two files for one (``music_cat38_0000.wav`` beside
    ``music_cat38_0000 - Yellow Rose of Texas.wav``: a rename, or files brought back from another extract), and the
    page took the first, the game's own, when the other had the replacement. The row :func:`_twin_rank` puts first
    stays (the first of equals), under the name the other has when its own is only the number."""
    best, names = {}, {}
    for r in rows:
        k = r["slot"]
        if " - " in r["name"]:
            names.setdefault(k, r["name"])
        if k not in best or _twin_rank(audio, r) > _twin_rank(audio, best[k]):
            best[k] = r
    return [r if " - " in r["name"] else dict(r, name=names.get(r["slot"], r["name"])) for r in best.values()]


def _songs(audio, keep=(), seen=None, banks=False):
    """The project's songs, from the Audio tab's scan: ``[{slot, rel, name, seconds, path, replaced}]`` - every sound
    of a sound-bank record at least :data:`SONG_MIN_SECONDS` long (its replacement's length and file when it has
    one), and the records in *keep* however long (PAD-1068: the songs of the game's own shows). *seen*, a set, gets
    every record the scan has a file for. PAD-1379: *banks* takes the songs of the game's music banks too
    (``music_catNN_NNNN``, :func:`.sound_modes.bank_slot_key` below zero): a Spike 3 Write reads the sound ids that
    start them off the banks themselves (most of Fallout's music is in them), and PAD-1414 a Spike 2 Write through
    the game's own bank loader on the emulator (Rush, Foo Fighters, Metallica and the others' licensed songs)."""
    from ...core import audio as _A
    from ...plugins.stern import sound_modes as SM
    if audio is None:
        return []
    assign = dict(getattr(audio, "_assign", {}) or {})
    out = []
    for s in list(getattr(audio, "_slots", ()) or ()):
        slot = SM.slot_key(s.rel_path) if banks else SM.slot_idx(s.rel_path)
        if slot is None:
            continue
        if seen is not None:
            seen.add(slot)
        path, secs, repl = s.abs_path, s.duration, assign.get(s.rel_path)
        if s.info is None:                              # the scan reads no headers: this one's length, now
            try:
                got = _A.detect_audio_info(s.abs_path)
                secs = got.duration if got is not None else 0.0
            except Exception:                           # noqa: BLE001 - unknown length: not offered
                secs = 0.0
        own = secs
        if repl and os.path.isfile(repl):
            secs = _file_seconds(repl) or secs          # its own length unknown: the slot's
            path = repl
        if max(secs, own) < SONG_MIN_SECONDS and slot not in keep:
            continue
        name = os.path.splitext(os.path.basename(s.rel_path))[0]
        out.append({"slot": slot, "rel": s.rel_path, "name": name, "seconds": round(secs, 3), "path": path,
                    "replaced": bool(repl), "file": os.path.basename(repl) if repl else ""})
    out.sort(key=lambda r: (r["slot"] < 0, abs(r["slot"])))     # the idx songs, then the music banks' in order
    return out


def _project_files(project, files=None):
    """``(files, names)``: cab_shows.song_files of *project* (*files*: another maker's, read already) and what its music
    modes are called."""
    from ...core import staged_changes
    from ...plugins.stern import cab_shows as CS
    from ...plugins.stern import sound_modes as SM
    files, names = CS.song_files(project) if files is None else files, []
    if files:
        raw = staged_changes.load(project).get(SM.STAGED_KEY)
        raw = raw.get("names") if isinstance(raw, dict) else None
        names = [n if isinstance(n, str) else "" for n in raw] if isinstance(raw, list) else []
    return files, names


def _plain_songs(audio):
    """PAD-2139: a JJP / Spooky / PB project's songs off the Audio tab's scan, by file: every sound at least
    :data:`SONG_MIN_SECONDS` long (the scan's length, or its header's)."""
    from ...core import audio as _A
    assign = dict(getattr(audio, "_assign", {}) or {})
    out = []
    for s in list(getattr(audio, "_slots", ()) or ()):
        secs = s.duration
        if s.info is None:
            try:
                got = _A.detect_audio_info(s.abs_path)
                secs = got.duration if got is not None else 0.0
            except Exception:                           # noqa: BLE001 - unknown length: not offered
                secs = 0.0
        if secs < SONG_MIN_SECONDS:
            continue
        repl = assign.get(s.rel_path)
        path = s.abs_path
        if repl and os.path.isfile(repl):
            path, secs = repl, _file_seconds(repl) or secs
        out.append({"slot": 0, "rel": s.rel_path, "name": os.path.splitext(os.path.basename(s.rel_path))[0],
                    "seconds": round(secs, 3), "path": path, "replaced": bool(repl),
                    "file": os.path.basename(repl) if repl else ""})
    return out


def peaks(path, n=PEAKS):
    """The waveform of a WAV for the timeline: ``n`` loudness values 0..255 (empty when it cannot be read)."""
    import wave
    try:
        with wave.open(path, "rb") as w:
            ch, width, frames = w.getnchannels(), w.getsampwidth(), w.getnframes()
            if width != 2 or not frames:
                return []
            raw = w.readframes(frames)
    except (OSError, EOFError, wave.Error):
        return []
    import array
    a = array.array("h")
    a.frombytes(raw[:len(raw) - len(raw) % 2])
    step = max(1, len(a) // (n * 64))                  # a sample in every few, enough to see the beats
    per = max(1, len(a) // n)
    out = []
    for k in range(n):
        seg = a[k * per:(k + 1) * per:step]
        out.append(min(255, max((abs(v) for v in seg), default=0) >> 7))
    _ = ch
    return out


def _auto_styles():
    from ...plugins.stern import cab_auto as CA
    return CA.STYLES


#: PAD-2625: the largest file read as an AI's answer (a full show is about 40 KB)
AI_FILE_MAX = 2000000


class LightsTab(PatternCalls, TabService):
    ns = "lights"
    key = "Expression Lights"
    label = "Expression lights"
    group = "Make"
    icon = "lights"

    def __init__(self, window):
        super().__init__(window)
        self._project = ""
        self._shows = []
        self._read_id = 0
        self._songs_id = 0
        self._files = {}                                # PAD-2637: cab_shows.song_files of the project
        from ...plugins.stern import cab_shows as CS
        self.set(project="", available=False, why="", reading=False, lights=[], rows=[], songs=[], shows=[], intro=INTRO,
                 insider=INSIDER, running=False, peaks={}, problems=[], max=CS.SHOWS_MAX, making=False, auto_note="",
                 stock=[], stock_meta={}, stock_why="", song_missing={}, recs=[], recording=False, rec_note="", rec_made=None, whens=[], maker=None,
                 ai={"busy": False, "note": ""}, back=None, grow=None,
                 fx=[{"key": k, "label": v[0], "group": v[1], "uses": v[2]} for k, v in CS.FX.items()],
                 presets=[{"key": p[0], "label": p[1]} for p in CS.PRESETS],
                 styles=[{"key": k, "label": v[0]} for k, v in _auto_styles().items()],
                 limits={"steps": CS.STEPS_MAX, "ms": [CS.STEP_MS_MIN, CS.STEP_MS_MAX], "rate": CS.RATE_MAX,
                         "name": CS.NAME_MAX})

    def rail_label(self):
        """PAD-2139: the rail's name for the page, the maker's own (JJP: Hot rails, Spooky: Backboard lights)."""
        from ...plugins import maker_lights as ML
        return ML.page_name(self._maker()) if self._maker() else self.label

    def _page(self):
        return self.rail_label()

    def _max(self):
        """How many shows this title takes (a maker's player reads fewer than a Stern card's)."""
        from ...plugins import maker_lights as ML
        from ...plugins.stern import cab_shows as CS
        return ML.SHOWS_MAX if self._maker() else CS.SHOWS_MAX

    def _song_of(self, song_id):
        """The song list's row for *song_id* (:func:`_song_id`), or None."""
        return next((x for x in self.get("songs") or [] if (x.get("id") or str(x["slot"])) == song_id), None) \
            if song_id else None

    def _follow_files(self):
        """PAD-2637: a show stays with the file it was made for when the Audio tab moves it to another place."""
        from ...plugins.stern import cab_shows as CS
        for i, s in enumerate(self._shows):
            ver = CS.ver_now(s, self._files) if s.get("ver") else ""
            if ver:
                self._shows[i] = dict(s, ver=ver, file=os.path.basename(self._files[s["slot"]][ver]))

    def rail_needs(self):
        # PAD-2139: a JJP / Spooky / PB title's shows are kept with its modes, not in a project
        return "none" if self._maker() else None

    # -- the project ---------------------------------------------------------------------------------------------
    def _folder(self):
        """The folder the shows are kept in: the Stern project's, or (PAD-2139) the JJP / Spooky / PB title's mode
        folder, the selected card's game."""
        mk = self._maker()
        if mk:
            return self._maker_title()[1]
        return self._project_folder()

    def _project_folder(self):
        var = getattr(self.window, "write_assets_var", None)
        return ((var.get() if var is not None else "") or "").strip()

    # -- PAD-2139: JJP, Spooky and Pinball Brothers ----------------------------------------------------------------
    def _maker(self):
        """``jjp`` / ``spooky`` / ``pb`` when the selected card is one of theirs, else "" (a Stern card)."""
        from ...plugins import maker_lights as ML
        mfr = getattr(self.window, "current_mfr", None)
        caps = getattr(mfr, "capabilities", None)
        if caps is not None and getattr(caps, "modes", False):
            return ""
        return ML.maker_of(mfr)

    def _maker_title(self):
        """``(label, folder)`` of the selected card's title on its maker's Modes tab ("" for none)."""
        from ...plugins import maker_lights as ML
        CM = ML.maker_module(self._maker())
        v = getattr(self.window, "extract_input_var", None)
        try:
            card = ((v.get() if v is not None else "") or "").strip()
        except Exception:                               # noqa: BLE001 - no card picked
            card = ""
        label = CM.label_for_card(card) if CM is not None and card else ""
        if not label:
            return "", ""
        try:
            return label, CM.title_dir(label)
        except Exception:                               # noqa: BLE001 - not a title the app ports
            return label, ""

    def _song_keys(self):
        return {x["slot"]: x.get("key", "") for x in self.get("songs") or []}

    def _maker_norm(self, show):
        from ...plugins import maker_lights as ML
        return ML.norm_show(show, self._song_keys())

    def _maker_read(self, mk):
        """PAD-2139: the title's shows (its mode folder's ``lights.show``) and its cabinet lights (its port's)."""
        from ...plugins import maker_lights as ML
        from ...plugins.stern import cab_patterns as CP
        CM = ML.maker_module(mk)
        label, folder = self._maker_title()
        port = (CM.load_port(label) or {}) if label else {}
        can_run = True
        if label and mk == "jjp":
            can_run = bool(port.get("can_run_modes", True))
        why = ML.title_refusal(mk, label, port, can_run)
        lights = [] if why else ML.layout(port.get("lamps"))
        self._project = folder if not why else ""
        self._maker_label = label
        self._maker_lights = lights
        self._maker_port = port
        self._shows = ML.load(folder) if folder and not why else []
        self._files = self._maker_files(mk) or {}
        self._follow_files()
        self._added = {}
        backbox = bool(lights) and all(x["lane"] == 1 for x in lights)
        self.set(intro=BACKBOX_INTRO % ML.where(mk, lights) if backbox else JJP_INTRO if mk == "jjp" else MAKER_INTRO, insider="", whens=[], project=self._project, reading=False, available=not why, why=why, lights=lights, rows=CP.strips(lights), stock=[],
                 stock_meta={}, stock_why="", addable=False, added={},
                 maker={"key": mk, "name": ML.MAKER_NAMES[mk], "label": label, "page": ML.page_name(mk),
                        "title": getattr(CM, "display_name", lambda x: x)(label) if label else "",
                        "lanes": list(ML.lane_words(mk)), "where": ML.where(mk, lights),
                        "fx": list(ML.FX_KEYS)})
        self._paint()
        self._songs_now()

    def _maker_at(self, mk):
        """A project path -> the end of the game's own path where the two differ, else None (PAD-2358: a BoF
        project's files carry a code after the song's name)."""
        if mk != "bof":
            return None
        from ...plugins import mode_extras
        return mode_extras.game_path(mk, getattr(self, "_maker_label", ""), self._project_folder())

    def _maker_files(self, mk):
        """PAD-2639: the songs the project adds (:func:`.maker_lights.song_files`), or None with no project open."""
        from ...plugins import maker_lights as ML
        folder = self._project_folder()
        if not folder or not os.path.isdir(folder):
            return None
        return ML.song_files(folder, self._maker_at(mk))

    def _maker_songs(self, mk):
        """PAD-2139: the title's songs - the music its port names, and every sound at least
        :data:`SONG_MIN_SECONDS` long of the project the Audio tab has open (its file to hear and to make a show
        from), one entry a :func:`.maker_lights.song_key`. PAD-2639: the songs the owner added to one follow it, each
        an entry of its own. ``(songs, files)``: the list, and the project's added files."""
        from ...plugins import maker_lights as ML
        got = {}
        for x in ML.port_songs(mk, getattr(self, "_maker_port", None)):
            got[x["key"]] = {"slot": ML.song_slot(x["key"]), "key": x["key"], "rel": x["name"], "name": x["name"],
                             "seconds": 0.0, "path": "", "replaced": False, "file": ""}
        audio = self.window.service("audio")
        try:
            scanned = _songs(audio, banks=True) if audio is not None and \
                getattr(audio, "_scan_dir", "") == self._project_folder() else []
        except Exception:                               # noqa: BLE001 - the Stern slot reader refused a name
            scanned = []
        if not scanned and audio is not None and getattr(audio, "_scan_dir", "") == self._project_folder():
            scanned = _plain_songs(audio)
        at = self._maker_at(mk) if scanned else None
        for s in scanned:
            where = at(s["rel"]) if at else s["rel"]
            k = ML.song_key(where)
            if not k:
                continue
            name = os.path.splitext(os.path.basename(where))[0] if at else s["name"]
            row = dict(s, slot=ML.song_slot(k), key=k, name=got.get(k, {}).get("name") or name)
            if not got.get(k, {}).get("path") or _twin_rank(audio, row) >= _twin_rank(audio, got[k]):
                got[k] = row
        songs = [dict(x, id=str(x["slot"])) for x in got.values()]
        files, folder = self._maker_files(mk), self._project_folder()
        if files and audio is not None and getattr(audio, "_scan_dir", "") == folder:
            sounds, keys = {}, {}
            for s in list(getattr(audio, "_slots", ()) or ()):      # a short sound can have a long file added to it
                where = at(s.rel_path) if at else s.rel_path
                slot = ML.song_slot(where)
                sounds[slot] = (s.rel_path, os.path.splitext(os.path.basename(where))[0])
                keys[slot] = ML.song_key(where)
            listed = {x["slot"] for x in songs}
            for x in songs:
                sounds[x["slot"]], keys[x["slot"]] = (x["rel"], x["name"]), x["key"]
            for x in _added_songs(audio, files, _project_files(folder, files)[1], listed, sounds):
                songs.append(dict(x, key=keys[x["slot"]], under=sounds[x["slot"]][1]))
        songs.sort(key=lambda r: (r.get("under", r["name"]).lower(), r["slot"], bool(r.get("ver"))))
        for x in songs:
            x.pop("under", None)
        return songs, files

    def forget_project(self):
        """PAD-2343: the project goes back to an earlier state: nothing held here may be shown or written again."""
        self._project = None
        self.set(grow=None)

    def on_project(self, folder):
        if self.shown():                # PAD-1546: else on_show reads it
            self._read()

    def on_show(self):
        if self._maker() or self._folder() != self._project:      # PAD-2139: a maker's title is read each time
            self._read()
        else:
            self._songs_now()
        self._audio_ready()

    def on_running(self, running, mode):
        self.set(running=bool(running))

    def _audio_ready(self):
        """The songs are the Audio tab's scan of this project: start one when it has not read it (the list comes in
        when it is done, :meth:`on_audio_scanned`)."""
        audio = self.window.service("audio")
        folder = self._project_folder()
        if audio is None or not folder:
            return
        if getattr(audio, "_scan_dir", "") != folder and not getattr(audio, "_scanning", False):
            try:
                audio.scan()
            except Exception:                           # noqa: BLE001 - the list just stays empty
                pass

    def on_audio_scanned(self, folder):
        """PAD-1068: an Audio scan is in, however long it took (BEN's ran past the two minutes this page used to wait,
        and its songs never came: the game's own show played with no sound)."""
        if folder and folder == self._project_folder():
            self._songs_now()

    def on_audio_compared(self, folder):
        """PAD-2693: the Audio tab knows which files were changed on disk. With two files for one song that says which
        of them plays, so the list is read again."""
        from ...plugins.stern import sound_modes as SM
        if not folder or folder != self._project_folder():
            return
        keys = [k for k in (SM.slot_key(s.rel_path) for s in
                            list(getattr(self.window.service("audio"), "_slots", ()) or ())) if k is not None]
        if len(keys) != len(set(keys)):
            self._songs_now()

    def _songs_now(self):
        """The song list off the Audio tab's scan (a worker: it reads the length of each sound the scan has not)."""
        audio = self.window.service("audio")
        self._songs_id += 1
        sid = self._songs_id
        mk = self._maker()
        if mk:                                          # PAD-2139: songs by name
            def mwork():
                try:
                    songs, files = self._maker_songs(mk)
                except Exception:                       # noqa: BLE001 - a scan replaced under it: the next one's
                    return
                self.ctx.loop.post(lambda: self._songs_done(sid, songs, {}, files))
            threading.Thread(target=mwork, daemon=True, name="lights-songs").start()
            return
        keep = {x.get("slot") for x in self.get("stock") or []} - {None}
        project = self._project_folder()
        scanned = audio is not None and not getattr(audio, "_scanning", False)             and getattr(audio, "_scan_dir", "") == self._project_folder()

        def work():
            seen = set()
            try:
                songs = _one_each(audio, _songs(audio, keep, seen, banks=True))     # PAD-1414: Spike 2 cards' too
                files, names = _project_files(project)
                songs = _with_added(songs, _added_songs(audio, files, names, {x["slot"] for x in songs}))
            except Exception:                           # noqa: BLE001 - a scan replaced under it: the next one's
                return
            # PAD-1068: why a game's show has no song here, said on the page (not a bare "not one of its songs")
            missing = {} if not scanned else {
                str(k): ("The project's audio folder has no file for idx%04d: extract the card's audio into this "
                         "project to hear it with the lights." % k) for k in keep if k not in seen}
            self.ctx.loop.post(lambda: self._songs_done(sid, songs, missing, files))
        threading.Thread(target=work, daemon=True, name="lights-songs").start()

    def _songs_done(self, sid, songs, missing=None, files=None):
        if sid != self._songs_id:
            return
        self._files = files or {}
        self._follow_files()
        self.set(songs=songs, song_missing=missing or {})
        self._paint(songs)

    def _read(self):
        """The project's shows now, and the cabinet's lights off its card (a worker: it may open the card)."""
        from ...core import staged_changes
        from ...plugins.stern import cab_shows as CS
        self._read_id += 1
        self.set(grow=None)
        mk = self._maker()
        if mk:
            self._maker_read(mk)
            return
        from ...plugins.stern import cab_shows as CS
        self.set(maker=None, intro=INTRO, insider=INSIDER, whens=[{"key": k, "label": v} for k, v in CS.WHEN.items()])
        folder = self._folder()
        self._project = folder
        rid = self._read_id
        if not folder:
            self._shows = []
            self.set(project="", available=False, reading=False, lights=[], rows=[],
                     why="Set the project folder on the Extract tab first: the shows are the project's.")
            return
        try:
            self._shows = CS.norm(staged_changes.load(folder).get(CS.STAGED_KEY))["shows"]
        except Exception:                               # noqa: BLE001 - an unreadable sidecar: none yet
            self._shows = []
        self._files = _project_files(folder)[0]
        self._follow_files()
        self._added = CS.load_added(folder)
        self.set(project=folder, reading=True)

        def work():
            why, lights, addable = "", [], False
            try:
                why, lights = project_layout(folder)
                addable = project_added(folder)[0]        # PAD-1448: a cabinet with lights the owner adds
            except Exception as e:                      # noqa: BLE001 - said on the page
                why = "The game's cabinet lights could not be read: %s" % e
            self.ctx.loop.post(lambda: self._read_done(rid, lights, why, addable))
            if why:
                return
            try:                                        # PAD-1063: the game's own shows (seconds, once per card)
                swhy, stock = project_stock(folder)
            except Exception as e:                      # noqa: BLE001 - said on the page
                swhy, stock = "The game's own shows could not be read: %s" % e, None
            self.ctx.loop.post(lambda: self._stock_done(rid, swhy, stock))
        threading.Thread(target=work, daemon=True, name="lights-read").start()

    def _read_done(self, rid, lights, why, addable=False):
        if rid != self._read_id:
            return
        from ...plugins.stern import cab_patterns as CP
        self.set(reading=False, available=not why, why=why, lights=lights, rows=CP.strips(lights), stock=[], stock_meta={}, stock_why="",
                 addable=addable, added=dict(self._added))
        self._paint()
        self._songs_now()

    def _stock_done(self, rid, why, stock):
        """PAD-1063: the game's own shows, a song at a time (``stock``: :func:`project_stock`'s, or None)."""
        if rid != self._read_id:
            return
        if not stock:
            self.set(stock=[], stock_meta={}, stock_why=why)
            self._paint()
            return
        self.set(stock_why="", stock=[dict(x) for x in stock["songs"]],
                 stock_meta={"pixels": stock["pixels"], "speakers": stock["speakers"],
                             "sets": list(stock.get("sets") or ("original", "remix")),
                             "rows": {str(x["req"]): {"period": x["period"], "frames": x["frames"]}
                                      for x in stock["songs"]}})
        self._paint()
        self._songs_now()                               # PAD-1068: their songs are kept however short

    def _paint(self, songs=None):
        from ...plugins.stern import cab_shows as CS
        slots = {s["slot"] for s in (songs if songs is not None else self.get("songs") or [])}
        reqs = ({x["req"] for x in self.get("stock") or []} if self.get("stock") or self.get("stock_why")
                else None)
        # a maker's shows are the title's, there with no project open: whose added songs is not known then
        files = None if self._maker() and not os.path.isdir(self._project_folder()) else self._files
        self.set(shows=[dict(s, length=CS.length_ms(s)) for s in self._shows], max=self._max(),
                 problems=[CS.problems(s, slots if slots else None, reqs, files) + self._rec_problems(s) for s in self._shows],
                 recs=self._recs())

    # -- PAD-1516: recordings of a game's own cabinet lights ----------------------------------------------------------
    def _recs(self):
        """The project's recordings for the page, each with its map onto THIS cabinet's lights (the preview's)."""
        from ...plugins.stern import cab_rec as CR
        lights = self.get("lights") or []
        out = []
        for r in CR.listing(self._project):
            ver = self._rec_ver(r["file"])
            out.append({"name": r["name"], "kind": r["kind"], "ver": ver, "shows": self._played_by(r["name"]),
                        "source": r["source"], "seconds": r["seconds"], "period": r["period"],
                        "frames": r["frames"], "lights": r["lights"], "file": r["file"],
                        "speakers": sum(1 for p in r["places"] if p.get("lane") == 1),
                        "blades": sum(1 for p in r["places"] if p.get("lane") == 0),
                        "map": self._rec_map(r, ver, lights)})
        return out

    def _rec_problems(self, show):
        from ...plugins.stern import cab_rec as CR
        from ...plugins.stern import cab_shows as CS
        return ["It plays \"%s\", a pattern or recording this project no longer has." % n
                for n in CS.recs_of(show) if CR.find(self._project, n) is None]

    @rpc
    def record(self, seconds=60):
        """Record what the game in the emulator shows on its cabinet lights now, for *seconds*, as a recording of
        this project's: the card's own lights (its program's), sampled beside the game (cab_rec, cabrec.sh)."""
        if self._maker():  # parity: cabrec.sh reads Stern's node boards on Stern's rig; the others' games drive theirs by code
            return False
        from ...plugins.stern import cab_rec as CR
        if not self._project or self.get("recording"):
            return False
        emu = self.window.service("emulate")
        try:
            running = bool(emu is not None and (getattr(emu, "_last_up", False) or emu._launched()))
        except Exception:                               # noqa: BLE001 - not known: say so below
            running = False
        if not running:
            self.set(rec_note="Start this project's card in the emulator first (Run in emulator), let it reach "
                              "what you want to record (attract, or a game), then record.")
            return False
        seconds = max(5, min(CR.SECONDS_MAX, int(seconds or 60)))
        folder = self._project
        s3 = getattr(emu, "_s3_slot", None)             # PAD-2643: the rig a Spike 3 run is on
        self.set(recording=True, rec_note="Recording the cabinet's lights for %d s..." % seconds)

        def work():
            note, made = "", None
            try:
                made = self._record(folder, seconds, s3)
                note = "Recorded \"%s\": %.0f s of %d light(s). Make a show of it to play it." % (
                    made["name"], made["seconds"], made["lights"])
            except CR.RecError as e:
                note = "Not recorded: %s." % e
            except Exception as e:                      # noqa: BLE001 - said on the page
                note = "Not recorded: %s" % e
            self.ctx.loop.post(lambda: self._record_done(folder, note, made))

        threading.Thread(target=work, daemon=True, name="cab-record").start()
        return True

    @staticmethod
    def _rec_source(folder):
        """What is sampled for project *folder*: ``(game label, the cabinet's places, their channels, whether the game is a
        Spike 3 one)``. Raises RecError."""
        from ...plugins.stern import cab_rec as CR
        from ...plugins.stern import cab_shows as CS
        from ...plugins.stern import lampmap as LM
        from ...plugins.stern import mode_project as MP
        from ...plugins.stern import title_reader as TR
        got = MP.project_card(folder)
        card = getattr(got, "image", "") if got is not None else ""
        if not card or not os.path.isfile(card):
            raise CR.RecError("the card this project was extracted from is not on this PC")
        prof = CS.project_title(folder, probe=True)
        # parity: dispatch, a Spike 3 program's lights are its port's, sampled on the Spike 3 rig (PAD-2643)
        a64 = MP.card_arch(card) == "a64"
        if a64:
            port = MP.port_path(prof) if prof is not None else ""
            places = CS.layout_from_port(MP.read_port(port)) if port and os.path.isfile(port) else []
            chans = CR.channels_from_port(port, places) if places else []
        else:
            elf = LM.Elf(TR.game_program(card)[2], "the game program")
            places = CS.layout(elf)
            chans = CR.channels(elf) if places else []
        if not places:
            raise CR.RecError("this game has no cabinet lights of its own to record")
        return prof.label if prof is not None else "The game", places, chans, a64

    @staticmethod
    def _sample(src, seconds, s3=None):
        """*seconds* of the running game's cabinet lights, as a recording's bytes (*src*: _rec_source). Raises RecError."""
        import subprocess
        import tempfile
        from ...core import rigslot
        from ...plugins.stern import cab_rec as CR
        from .. import emulate_core as EC
        _label, _places, chans, a64 = src
        # parity: dispatch, a Spike 3 run is found by its rig slot
        if a64 and not s3:
            raise CR.RecError("the game in the emulator is not this project's: start its card with Run in emulator")
        fd, tmp = tempfile.mkstemp(prefix="pad_cabrec_", suffix=".bin")
        os.close(fd)
        try:
            env = ["PAD_SLOT=%d" % rigslot.slot()] if rigslot.slot() else []
            # parity: dispatch, each era has its own rig
            cmd = (EC.spike3_cabrec_cmd(s3, EC._wsl_path(tmp), seconds, CR.PERIOD, CR.map_arg(chans)) if a64 else
                   EC.rig_cmd("cabrec.sh", EC._wsl_path(tmp), seconds, CR.PERIOD, CR.map_arg(chans), env=env))
            if not cmd:
                raise CR.RecError("this computer cannot run the Spike 3 emulator")
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=seconds + 120,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            last = ((r.stdout or "").strip().splitlines() or [""])[-1]
            if r.returncode != 0:
                raise CR.RecError(last or (r.stderr or "").strip()[-200:] or "the rig said nothing")
            with open(tmp, "rb") as f:
                return f.read()
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass

    def _record(self, folder, seconds, s3=None, what="", src=None):
        from ...plugins.stern import cab_rec as CR
        src = src or self._rec_source(folder)
        data, label, places = self._sample(src, seconds, s3), src[0], src[1]
        return CR.save(folder, CR.free_name(folder, label + what), label, places, data)

    # -- PAD-2835: the game's own attract lights, in one press ---------------------------------------------------------
    #: the longest the emulator may take to begin, and a card to reach attract, s (a Spike 3 card's first start fills its
    #: cache: many minutes), how long the lights must have been lit by then, and how long a look at them takes
    ATTRACT_START, ATTRACT_WAIT, ATTRACT_LIT, ATTRACT_LOOK = 180, 2400, 20, 2

    @rpc
    def attract_lights(self, seconds=120):
        """Bring in the game's own attract lights: the project's card is started in the emulator as it came (none of the
        project's changes: a show of his already on attract would be what is recorded), its cabinet lights are recorded
        in attract (two minutes: AC/DC's attract comes round every 75 s), and the recording becomes a show for attract mode.
        The emulator is stopped after."""
        if self._maker():  # parity: cabrec.sh reads Stern's node boards on Stern's rig; the others' games drive theirs by code
            return False
        from ...plugins.stern import mode_project as MP
        if not self._project or self.get("recording"):
            return False
        if len(self._shows) >= self._max():
            self.set(rec_note="This project has room for no more shows: delete one first.")
            return False
        emu, folder = self.window.service("emulate"), self._project
        got = MP.project_card(folder)
        card = getattr(got, "image", "") if got is not None else ""
        if emu is None or not card or not os.path.isfile(card):
            self.set(rec_note="Not recorded: the card this project was extracted from is not on this PC.")
            return False
        spike3 = MP.card_arch(card) == "a64"  # parity: dispatch, each era has its own rig
        why = emu.launch_stock(card, spike3)
        if why:
            self.set(rec_note="Not recorded: %s." % why.rstrip("."))
            return False
        seconds = max(5, min(600, int(seconds or 60)))
        self.set(recording=True, rec_note="Starting the game in the emulator, without your changes. Its attract lights are "
                                          "recorded once they are on.")

        def say(text):
            self.ctx.loop.post(lambda: self.set(rec_note=text))

        def work():
            note, made = "", None
            try:
                src = self._rec_source(folder)
                s3 = self._attract_wait(emu, src, spike3)
                say("Recording the attract lights for %d s..." % seconds)
                made = self._record(folder, seconds, s3, " attract", src)
            except Exception as e:                      # noqa: BLE001 - said on the page
                note = "Not recorded: %s." % str(e).rstrip(".")
            self.ctx.loop.post(lambda: self._attract_done(emu, folder, note, made))

        threading.Thread(target=work, daemon=True, name="attract-record").start()
        return True

    def _attract_wait(self, emu, src, spike3):
        """Until the game in the emulator lights its cabinet and goes on doing so: the rig slot of a Spike 3 run."""
        import time
        from ...plugins.stern import cab_rec as CR
        t0, lit, seen = time.monotonic(), None, False
        while time.monotonic() - t0 < self.ATTRACT_WAIT:
            time.sleep(1)
            up, busy, error = emu.run_state()
            seen = seen or up or busy
            if error or (seen and not up and not busy):
                raise CR.RecError(error or "the emulator stopped before the game reached attract mode")
            if not seen and time.monotonic() - t0 > self.ATTRACT_START:
                raise CR.RecError("the emulator did not start")
            if not up:
                continue
            s3 = getattr(emu, "_s3_slot", None) if spike3 else None  # parity: dispatch, each era has its own rig
            if not self._lights_on(src, s3):
                lit = None
            elif lit is None:
                lit = time.monotonic()
            elif time.monotonic() - lit >= self.ATTRACT_LIT:
                return s3
        raise CR.RecError("the game's cabinet lights stayed dark")

    def _lights_on(self, src, s3):
        """Whether the running game's cabinet lights are on and moving now: a short look, kept nowhere."""
        from ...plugins.stern import cab_rec as CR
        try:
            data = self._sample(src, self.ATTRACT_LOOK, s3)
        except CR.RecError:                             # not up yet, or nothing moved
            return False
        return any(data[CR.HEAD:])

    def _attract_done(self, emu, folder, note, made):
        try:
            emu.stop()
        except Exception:                               # noqa: BLE001 - its own page says how the stop went
            pass
        i = -1
        if made and folder == self._project:
            self._record_done(folder, "", made)
            i = self.from_rec(made["name"], "attract")
            note = "Recorded the game's attract lights (%.0f s) and made a show of them for attract mode." % made["seconds"]
        elif made:
            note = ""                                   # another project is open now: it is in the one it was made for
        self.set(recording=False, rec_note=note)
        if i >= 0:
            self.set(rec_made={"n": ((self.get("rec_made") or {}).get("n") or 0) + 1, "i": i})

    def _record_done(self, folder, note, made):
        self.set(recording=False, rec_note=note)
        if folder == self._project:
            if made:
                self.log("Expression lights: recorded \"%s\" (%.0f s)." % (made["name"], made["seconds"]), "info")
            self._paint()

    @rpc
    def from_rec(self, name, when=""):
        """A new show of the project's that plays recording *name* whole, over and over, on each lane it has
        lights for here (*when*: what it plays with, :data:`.cab_shows.WHEN`); returns its index."""
        from ...plugins.stern import cab_rec as CR
        from ...plugins.stern import cab_shows as CS
        r = CR.find(self._project, str(name)) if self._project else None
        if r is None or len(self._shows) >= self._max():
            return -1
        mp = CR.source_map(r["places"], self.get("lights") or [])
        lanes = {L["lane"] for L, m in zip(self.get("lights") or [], mp) if m >= 0}
        ms = max(CS.STEP_MS_MIN, min(CS.STEP_MS_MAX, r["period"] * r["frames"]))
        st = {"fx": CS.REC, "ms": ms, "rec": r["name"], "from": 0}
        s = CS.norm_show({"name": r["name"][:CS.NAME_MAX], "slot": None, "when": when, "loop": True,
                          "blades": [st] if 0 in lanes else [], "speakers": [st] if 1 in lanes else []})
        s["name"] = CS.name_apart(s["name"], {x["name"] for x in self._shows})
        if self._maker():
            s = self._maker_norm(s)
        self._shows.append(s)
        self._save("show \"%s\" added from the %s" % (s["name"], r["kind"] or "recording"))
        return len(self._shows) - 1

    @rpc
    def delete_rec(self, name):
        from ...plugins.stern import cab_rec as CR
        r = CR.find(self._project, str(name)) if self._project else None
        if r is None:
            return False
        CR.remove(self._project, str(name))
        self.log("%s: %s \"%s\" deleted." % (self._page(), r["kind"] or "recording", name), "info")
        self._rec_changed(str(name))
        return True

    def _save(self, what=""):
        from ...core import history_log, staged_changes
        from ...plugins.stern import cab_shows as CS
        if not self._project:
            return False
        if self._maker():                               # PAD-2139: the title's lights.show
            from ...plugins import maker_lights as ML
            before = ML.text(self._maker_lights, ML.load(self._project)) if os.path.isfile(
                ML.path(self._project)) else ""
            ML.save(self._project, self._maker_lights, self._shows)
            after = ML.text(self._maker_lights, self._shows) if self._shows else ""
            if what and before != after:
                self.log("%s (%s): %s." % (self._page(), self._maker_label, what), "info")
            self._paint()
            return True
        data = staged_changes.load(self._project)
        before = json.dumps(data.get(CS.STAGED_KEY), sort_keys=True)
        added = getattr(self, "_added", None) or {}
        if self._shows or added.get("on"):
            data[CS.STAGED_KEY] = {"shows": self._shows}
            if added.get("on"):                         # PAD-1448: the cabinet lights the owner's cabinet adds
                data[CS.STAGED_KEY][CS.ADDED_KEY] = dict(added)
        else:
            data.pop(CS.STAGED_KEY, None)
        staged_changes.save(self._project, data)
        if what and before != json.dumps(data.get(CS.STAGED_KEY), sort_keys=True):
            history_log.record(self._project, ["%s  %s" % (self.rail_label().lower(), what)])
            self.log("%s: %s." % (self.rail_label(), what), "info")
        self._paint()
        return True

    # -- the buttons -----------------------------------------------------------------------------------------------
    @rpc
    def refresh(self):
        self._read()
        self._audio_ready()
        return True

    @rpc
    def set_added(self, on, speakers=None, blades=None):
        """PAD-1448: the cabinet lights the owner's cabinet adds on its Cabinet Lights board (node 2): *on*, the
        speaker lights (both rings) and the blade pixels a side. The page reads the cabinet again with them."""
        if self._maker():                           # PAD-2139: Stern's only
            return False
        from ...plugins.stern import cab_shows as CS
        if not self._project:
            return False
        cur = getattr(self, "_added", None) or CS.norm_added({})
        self._added = CS.norm_added({"on": bool(on),
                                     "speakers": cur["speakers"] if speakers is None else speakers,
                                     "blades": cur["blades"] if blades is None else blades})
        a = self._added
        self._save("cabinet lights added: %d speaker light(s), %d blade pixel(s) a side" % (a["speakers"], a["blades"])
                   if a["on"] else "added cabinet lights removed")
        self._read()
        return True

    @rpc
    def new_show(self, preset="blank", slot=None):
        """A new show from a ready-made one (or blank), for the song in *slot* when given (or the song list's ``id`` of
        one, a file added to a song too: PAD-2637; PAD-2835: or one of cab_shows.WHEN); returns its index."""
        from ...plugins.stern import cab_shows as CS
        if not self._project or len(self._shows) >= self._max():
            return -1
        s = CS.norm_show(CS.preset(str(preset)))
        song = self._song_of(slot) if isinstance(slot, str) else None
        if slot in tuple(CS.WHEN):
            s["when"] = slot
        elif song and song.get("ver"):
            s.update(slot=song["slot"], ver=song["ver"], file=song["file"])
            s["name"] = os.path.splitext(song["file"])[0][:CS.NAME_MAX].strip() or s["name"]
        else:
            if isinstance(slot, str) and re.match(r"^-?\d+$", slot):
                slot = int(slot)
            if isinstance(slot, int) and not isinstance(slot, bool):     # PAD-1379: a music bank's song is below 0
                s["slot"] = slot
                song = self._song_of(str(slot))
                if song:
                    s["name"] = song["name"].split(" - ")[-1][:CS.NAME_MAX] or s["name"]
        if self._maker():
            s = self._maker_norm(s)
            have = {x["lane"] for x in getattr(self, "_maker_lights", None) or []}
            for lane, k in enumerate(("blades", "speakers")):
                if have and lane not in have:      # PAD-2358: no steps for lights the game doesn't have
                    s[k] = []
        s["name"] = CS.name_apart(s["name"], {x["name"] for x in self._shows})
        self._shows.append(s)
        self._save("show \"%s\" added" % s["name"])
        return len(self._shows) - 1

    @rpc
    def from_stock(self, req, which="original"):
        """PAD-1063: a new show of the project's that is the game's own show of song request *req* (set *which*),
        whole, on both lanes, for the same song: one step a lane to cut, move and colour round. Returns its index."""
        if self._maker():                           # PAD-2139: Stern's only
            return -1
        from ...plugins.stern import cab_shows as CS
        req = int(req)
        got = next((x for x in self.get("stock") or [] if x["req"] == req), None)
        if not self._project or got is None or len(self._shows) >= self._max():
            return -1
        sets = (self.get("stock_meta") or {}).get("sets") or ["original", "remix"]
        which = "remix" if which == "remix" and "remix" in sets else "original"
        ms = max(CS.STEP_MS_MIN, min(CS.STEP_MS_MAX, int(got["ms"])))
        song = self._song_of("" if got.get("slot") is None else str(got["slot"]))
        own = (song["name"].split(" - ")[-1] if song else "idx%04d" % got["slot"] if got.get("slot") is not None
               else "Song %d" % req)
        name = "%s (%s)" % (own, which) if len(sets) > 1 else own      # PAD-2643: one set, nothing to tell apart
        s = CS.norm_show({"name": name[:CS.NAME_MAX], "slot": got.get("slot"), "loop": False,
                          "blades": [CS.game_step(req, ms, which)], "speakers": [CS.game_step(req, ms, which)]})
        s["name"] = CS.name_apart(s["name"], {x["name"] for x in self._shows})
        self._shows.append(s)
        self._save("show \"%s\" added from the game's own" % s["name"])
        return len(self._shows) - 1

    # -- PAD-1516: shows from another project ------------------------------------------------------------------------
    def _other_folders(self):
        from ...core import project_registry
        settings = getattr(self.app, "_settings", None) or {}
        try:
            folders = [e.get("folder") or "" for e in project_registry.entries(settings)]
        except Exception:                               # noqa: BLE001 - no registry: no other projects
            folders = []
        own = os.path.normcase(os.path.normpath(self._project)) if self._project else ""
        out, seen = [], {own}
        for f in folders:
            k = os.path.normcase(os.path.normpath(f)) if f else ""
            if k and k not in seen and os.path.isdir(f):
                seen.add(k)
                out.append(f)
        return out

    @staticmethod
    def _title_of(folder):
        from ...plugins.stern import cab_shows as CS
        try:
            return CS.project_title(folder)
        except Exception:                               # noqa: BLE001 - unreadable: no title
            return None

    @rpc
    def other_shows(self):
        """PAD-1516: the shows of the other projects the app knows, for New show's From another project:
        ``[{folder, name, game, same, shows: [{i, name, stays}]}]`` (``stays``: why that show cannot come here, or
        ""), only the projects that have shows."""
        from ...plugins.stern import cab_shows as CS
        if not self._project or self._maker():
            return []
        mine = self._title_of(self._project)
        out = []
        for f in self._other_folders():
            shows = CS.load(f)
            if not shows:
                continue
            prof = self._title_of(f)
            same = bool(mine is not None and prof is not None and prof.key == mine.key)
            label = prof.label if prof is not None else "another game"
            out.append({"folder": f, "name": os.path.basename(os.path.normpath(f)) or f, "game": label, "same": same,
                        "shows": [{"i": i, "name": s["name"],
                                   "stays": "" if same or not CS.uses_game(s) else CS.GAME_ONLY % label}
                                  for i, s in enumerate(shows)]})
        return out

    @rpc
    def copy_in(self, folder, which=None):
        """PAD-1516: copies of another project's shows (*which*: their indexes, None = every one) added to this
        project's; on another game each comes without its song. Returns the first copy's index, -1 for none."""
        if self._maker():                           # PAD-2139: Stern's only
            return -1
        from ...plugins.stern import cab_shows as CS
        if not self._project or not folder or folder not in self._other_folders():
            return -1
        shows = CS.load(folder)
        if which is not None:
            idx = {int(x) for x in which if isinstance(x, int) and not isinstance(x, bool)}
            shows = [s for i, s in enumerate(shows) if i in idx]
        mine, prof = self._title_of(self._project), self._title_of(folder)
        same = bool(mine is not None and prof is not None and prof.key == mine.key)
        from ...plugins.stern import cab_rec as CR
        src = os.path.basename(os.path.normpath(folder)) or folder
        first, left = self._take_in(shows, same, prof.label if prof is not None else "its game",
                                    lambda rec: CR.copy_into(folder, self._project, rec),
                                    "%%d show(s) copied from %s%s" % (src.replace("%", "%%"), "" if same else
                                                                      ", each song's show to have its song picked here"))
        for name, why in left:
            self.log("%s: \"%s\" from %s was not copied: %s." % (self.rail_label(), name, src, why), "warning")
        return first

    def _take_in(self, shows, same, label, bring, what):
        """Shows from elsewhere (another project, PAD-1516; a file, PAD-2676) added to these: ``(the first one's index
        or -1, [(name, why)] left behind)``. *same*: they are this same game's, so they keep their songs. *label*:
        their game. *bring* puts the recording of a name into this project and returns its name here, ""
        when it cannot. *what*: the log's line, with a %d for how many came."""
        from ...plugins.stern import cab_shows as CS
        mk = self._maker()
        left = []
        if mk:                                          # its player has no shows of a game's program
            from ...plugins import maker_lights as ML
            fit, songs = [], {}
            for s in shows:
                if same and CS.uses_game(s):
                    left.append((s["name"], CS.GAME_ONLY % label))
                else:                                   # its song goes by name: the slot is made from it
                    key = ML.song_key(s.get("song")) if same else ""
                    slot = ML.song_slot(key) if key else None
                    songs[slot] = key
                    fit.append(dict(s, slot=slot))
            shows = fit
        copied, stay = CS.copy_shows(shows, same, [x["name"] for x in self._shows], self._max() - len(self._shows),
                                     label, self._max())
        left += stay
        lights = self.get("lights") or []
        if mk or (lights and not CS.has_tiers(lights)):  # PAD-2677: no top and bottom speaker here
            joined = [s["name"] for s in copied if CS.join_tiers(s)]
            if joined:
                self.log("%s: this game has one speaker on each side, so the top speakers' steps play on it and the "
                         "bottom speakers' were left out: %s." % (self._page(), ", ".join(joined)), "info")
        if mk:
            have = {x["lane"] for x in getattr(self, "_maker_lights", None) or []}
            fit, copied = copied, []
            for s in fit:
                s = self._maker_norm(dict(s, song=songs.get(s["slot"], "")))
                had = any(s[k] for k in CS.lanes_of(s))
                for lane, k in enumerate(CS.LANES):
                    if have and lane not in have:       # PAD-2358: no steps for lights the game doesn't have
                        s[k] = []
                        s.pop(CS.RIGHT[k], None)
                if had and not any(s[k] for k in CS.lanes_of(s)):
                    left.append((s["name"], "this game has no %s" % ML.lane_lights(self._maker(), 0 if 1 in have else 1)))
                else:
                    copied.append(s)
        names = {}                                      # a recording comes along once, however many steps play it
        for s in copied:
            for lane in CS.lanes_of(s):
                for st in s[lane]:
                    if st["fx"] == CS.REC and st.get("rec"):
                        if st["rec"] not in names:
                            names[st["rec"]] = bring(st["rec"]) or st["rec"]
                        st["rec"] = names[st["rec"]]
        if not copied:
            return -1, left
        first = len(self._shows)
        self._shows.extend(copied)
        self._save(what % len(copied))
        return first, left

    # -- PAD-2676: shows in a file -----------------------------------------------------------------------------------
    def _game(self):
        """Whose songs this project's shows go with: ``{maker, key, label}``."""
        mk = self._maker()
        if mk:
            return {"maker": mk, "key": getattr(self, "_maker_label", "") or "",
                    "label": (self.get("maker") or {}).get("title") or getattr(self, "_maker_label", "") or ""}
        prof = self._title_of(self._project)
        return {"maker": "stern", "key": prof.key if prof is not None else "",
                "label": prof.label if prof is not None else ""}

    @rpc
    def save_file(self, which=None):
        """The project's shows (*which*: their indexes, None = every one), with the recordings they play, into one
        .json the user names. Returns its path, or None."""
        from ...plugins.stern import cab_file as CF
        from ...plugins.stern import cab_rec as CR
        from ...plugins.stern import cab_shows as CS
        from .. import compat
        shows = self._shows
        if which is not None:
            shows = [self._shows[i] for i in which if isinstance(i, int) and 0 <= i < len(self._shows)]
        if not self._project or not shows:
            return None
        game, title = self._game(), "Save light shows"
        out, recs, gone = [], {}, []
        for s in shows:
            song = self._song_of(_song_id(s))
            out.append(dict(json.loads(json.dumps(s)), song_name=song["name"] if song else ""))
            for n in CS.recs_of(s):
                r = CR.find(self._project, n)
                if n in recs or n in gone:
                    continue
                if r is None:
                    gone.append(n)
                    continue
                with open(r["file"], "rb") as f:
                    recs[n] = (r["source"], r["places"], f.read(), r["kind"])
        name = shows[0]["name"] if which is not None and len(shows) == 1 else "%s light shows" % (
            game["label"] if self._maker() else os.path.basename(os.path.normpath(self._project)))
        try:
            text = CF.dump(out, game, recs)
            path = self.window.ask_save("light_shows", title, initialfile=(
                re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", name).strip(" .") or "Light shows") + ".json",
                filetypes=CF.FILE_TYPES, defaultextension=".json")
            if not path:
                return None
            if not os.path.splitext(path)[1]:
                path += ".json"
            CF.write(path, text)
        except (ValueError, OSError) as e:
            compat.messagebox.showinfo(title, str(e))
            return None
        self.log("%s: %d show(s) saved to %s." % (self._page(), len(out), path), "info")
        for n in gone:
            self.log("%s: the recording \"%s\" is not in this project any more, so it is not in the file."
                     % (self._page(), n), "warning")
        self.toast("Saved %s" % os.path.basename(path), "ok")
        return path

    @rpc
    def load_file(self):
        """The shows in a file :meth:`save_file` wrote, of any project and any game, added to this project's. Returns
        the first one's index, -1 for none."""
        from ...plugins.stern import cab_file as CF
        from ...plugins.stern import cab_rec as CR
        from .. import compat
        title = "Load light shows"
        if not self._project:
            return -1
        path = self.window.ask_open("light_shows", title, filetypes=CF.FILE_TYPES)
        if not path:
            return -1
        src = os.path.basename(path)
        try:
            got = CF.read(path)
        except (ValueError, OSError) as e:
            compat.messagebox.showinfo(title, str(e))
            return -1
        mine, game = self._game(), got["game"]
        same = bool(mine["key"]) and (mine["maker"], mine["key"]) == (game["maker"], game["key"])
        bad = []

        def bring(name):
            try:
                rec = CF.recording(got, name)
                if rec is not None:
                    return CR.bring(self._project, name, *rec)
            except (CR.RecError, OSError):
                pass
            bad.append(name)
            return ""
        if not got["shows"]:                            # PAD-2683: patterns saved on their own
            return self._patterns_in(got, bring, bad, src, title)
        first, left = self._take_in(got["shows"], same, game["label"] or "its game", bring,
                                    "%%d show(s) loaded from %s" % src.replace("%", "%%"))
        stayed = {name for name, _why in left}
        for name, why in left:
            self.log("%s: \"%s\" in %s was not loaded: %s." % (self._page(), name, src, why), "warning")
        for name in bad:
            self.log("%s: %s has no usable copy of \"%s\"." % (self._page(), src, name), "warning")
        if not same:
            for s in got["shows"]:
                if s["song_name"] and s["name"] not in stayed:
                    self.log("%s: \"%s\" played with \"%s\" on %s. Pick its song here."
                             % (self._page(), s["name"], s["song_name"], game["label"] or "its game"), "info")
        n = len(got["shows"]) - len(left)
        if left or bad:
            lines = ["%d of %d shows loaded." % (n, len(got["shows"]))]
            lines += ["\"%s\" was left out: %s." % x for x in left[:8]]
            if len(left) > 8:
                lines.append("%d more were left out. The log lists them all." % (len(left) - 8))
            lines += ["The pattern or recording \"%s\" is missing from the file or damaged." % x for x in bad[:8]]
            compat.messagebox.showinfo(title, "\n\n".join(lines))
        else:
            self.toast("Loaded %d show%s%s" % (n, "" if n == 1 else "s",
                                               "" if same else ". They come from another game, so pick a song for each one that had one."),
                       "ok")
        return first

    @rpc
    def duplicate(self, i):
        from ...plugins.stern import cab_shows as CS
        i = int(i)
        if not 0 <= i < len(self._shows) or len(self._shows) >= self._max():
            return -1
        s = CS.norm_show(json.loads(json.dumps(self._shows[i])))
        if self._maker():
            s = self._maker_norm(dict(s, song=self._shows[i].get("song", "")))
        s["name"] = ("%s copy" % s["name"])[:CS.NAME_MAX]
        self._shows.insert(i + 1, s)
        self._keep_old(None)
        self.set(grow=None)
        self._save("show \"%s\" added" % s["name"])
        return i + 1

    @rpc
    def delete(self, i):
        i = int(i)
        if not 0 <= i < len(self._shows):
            return False
        s = self._shows.pop(i)
        self._keep_old(None)
        self.set(grow=None)
        return self._save("show \"%s\" taken out" % s["name"])

    @rpc
    def save_show(self, i, show):
        """The page's edit of show *i*, whole (normalized here: what is saved is what the card gets)."""
        from ...plugins.stern import cab_shows as CS
        i = int(i)
        if not 0 <= i < len(self._shows) or not isinstance(show, dict):
            return False
        s = self._maker_norm(show) if self._maker() else CS.norm_show(show)
        if s == self._shows[i]:
            return False
        self._shows[i] = s
        return self._save("show \"%s\" changed" % s["name"])

    @rpc
    def song_peaks(self, slot):
        """The waveform of the song in *slot* (its replacement's when it has one; the song list's ``id``, so an added
        song's too), for the timeline."""
        song = self._song_of(str(slot))
        if not song or not song.get("path"):
            return False
        got = dict(self.get("peaks") or {})
        key = str(slot)
        if got.get(key, {}).get("path") == song["path"]:
            return True

        def work():
            try:
                p = peaks(_wav_for(song["path"]))
            except Exception:                           # noqa: BLE001 - a file that cannot be read has no waveform
                p = []
            self.ctx.loop.post(lambda: self._peaks_done(key, song["path"], p))
        threading.Thread(target=work, daemon=True, name="lights-peaks").start()
        return True

    def _peaks_done(self, key, path, p):
        got = dict(self.get("peaks") or {})
        got[key] = {"path": path, "v": p}
        self.set(peaks=got)

    @rpc
    def auto_show(self, i, style):
        """Make show *i*'s steps from its song (cab_auto, a worker: it reads the whole song), in *style*; its old
        steps are replaced (one step of the project's history)."""
        from ...plugins.stern import cab_auto as CA
        i = int(i)
        if not 0 <= i < len(self._shows) or self.get("making"):
            return False
        show = self._shows[i]
        song = self._song_of(_song_id(show))
        if not song:
            self.set(auto_note="Pick the show's song first: the show is made from it.")
            return False
        if not song.get("path"):
            self.set(auto_note="The app has no file of this song to listen to. Open a project with the game's "
                               "audio extracted on the Extract tab, then try again.")
            return False
        style = style if style in CA.STYLES else CA.DEFAULT_STYLE
        gid = self._grow("listen", i, "auto")
        self.set(making=True, auto_note="Listening to %s..." % song["name"])
        name, slot, project = show["name"], show["slot"], self._project

        def work():
            note, made = "", None
            try:
                wav = _wav_for(song["path"])
                heard = CA.analyse(wav)
                self.ctx.loop.post(lambda: self._heard(gid, i, heard))
                made, info = CA.make(wav, style, name=name, slot=slot, info=heard)
                note = "Made from the song: %s, %d blade step(s), %d speaker step(s)." % (
                    CA.describe(info), len(made["blades"]), len(made["speakers"]))
            except CA.AutoError as e:
                note = "The show could not be made from the song: %s." % e
            except Exception as e:                      # noqa: BLE001 - said on the page
                note = "The show could not be made from the song: %s" % e
            self.ctx.loop.post(lambda: self._auto_done(i, name, made, note, project))
        threading.Thread(target=work, daemon=True, name="lights-auto").start()
        return True

    def _auto_done(self, i, name, made, note, project):
        self.set(making=False, auto_note=note)
        if made is None or project != self._project or not 0 <= i < len(self._shows) or self._shows[i]["name"] != name:
            self.set(grow=None)
            return
        if self.get("grow"):
            self.set(grow=dict(self.get("grow"), state="done"))
        self._keep_old(i)
        self._shows[i] = self._with_steps(self._shows[i], dict(made, loop=False))
        if self._maker():
            self._shows[i] = self._maker_norm(self._shows[i])
        self._save("show \"%s\" made from its song" % name)

    # -- PAD-2731: the page shows the show growing out of its song (static/js/tabs/lights_grow.js) -----------------------
    def _grow(self, state, i, how, info=None):
        """Show *i* is being made (*state* ``listen``) or was just written (``done``): what the page draws of it. A
        number of its own each time, so the page plays each once."""
        self._grow_id = getattr(self, "_grow_id", 0) + 1
        self.set(grow=dict({"id": self._grow_id, "project": self._project, "i": i, "how": how, "state": state},
                           **self._heard_of(info)))
        return self._grow_id

    @staticmethod
    def _heard_of(info):
        """What was heard in the song, of cab_auto.analyse's *info* (None: nothing): its beats, its bars and its loud
        parts (``[start, end, opens with a drop]``), in ms."""
        info = info or {}
        return {"beats": list(info.get("beats") or []), "bars": list(info.get("bars") or []),
                "loud": [[x["start"], x["end"], bool(x.get("drop"))] for x in info.get("sections") or [] if x["kind"] == "loud"]}

    def _heard(self, gid, i, info):
        now = self.get("grow")
        if now and now["id"] == gid:                    # not another show's since
            self.set(grow=dict(now, state="heard", **self._heard_of(info)))

    @staticmethod
    def _with_steps(show, steps):
        """*show* with every list of steps of *steps* in place of its own, a split lane's other sides too (PAD-2675)."""
        from ...plugins.stern import cab_shows as CS
        out = {k: v for k, v in show.items() if k not in CS.STEP_KEYS}
        out.update({k: steps[k] for k in (*CS.lanes_of(steps), "loop")})
        return out

    def _keep_old(self, i):
        """PAD-2625: keep show *i* as it is, about to be written over whole (None: the list has moved, nothing kept)."""
        self._old = None if i is None else (self._project, i, json.loads(json.dumps(self._shows[i])))
        self.set(back=None if i is None else {"i": i, "project": self._project})

    @rpc
    def bring_back(self, i):
        """Show *i*'s steps from before Make it from the song or Write with AI wrote over them."""
        project, at, old = getattr(self, "_old", None) or ("", -1, None)
        if old is None or project != self._project or int(i) != at or not 0 <= at < len(self._shows):
            return False
        self._shows[at] = self._with_steps(self._shows[at], old)
        self._keep_old(None)
        self.set(auto_note="", grow=None)
        return self._save("show \"%s\" has its old steps back" % self._shows[at]["name"])

    # -- PAD-2625: a show written with an AI chat ------------------------------------------------------------------
    def _ai_show(self, i):
        """``(show, its song or None)`` of index *i*, or ``(None, None)``."""
        try:
            i = int(i)
        except (TypeError, ValueError):
            return None, None
        if not 0 <= i < len(self._shows):
            return None, None
        show = self._shows[i]
        return show, self._song_of(_song_id(show))

    @staticmethod
    def _ai_key(song):
        """What the song's measuring is kept under: its file as it is now ("" with none to listen to)."""
        path = (song or {}).get("path") or ""
        try:
            return "%s|%d|%d" % (path, os.path.getsize(path), int(os.path.getmtime(path))) if path else ""
        except OSError:
            return ""

    def _ai_lanes(self):
        return tuple(sorted({x["lane"] for x in self.get("lights") or []})) or (0, 1)

    def _ai_sides(self):
        """PAD-2675: the lanes with lights on both sides, which can have steps for each."""
        from ...plugins.stern import cab_words as CW
        return CW.two_sided(self.get("lights") or [])

    @rpc
    def ai_start(self, i):
        """The Write with AI dialog is open on show *i*: listen to its song now (a worker, once a file), so its timing is
        in the text when it is copied."""
        from ...plugins.stern import cab_auto as CA
        show, song = self._ai_show(i)
        if show is None:
            return False
        if not hasattr(self, "_ai_info"):
            self._ai_info = {}
        key = self._ai_key(song)
        if not key or key in self._ai_info:
            self._ai_id = getattr(self, "_ai_id", 0) + 1
            self.set(ai={"busy": False, "note": self._ai_note(song)})
            return True
        self._ai_id = aid = getattr(self, "_ai_id", 0) + 1
        self.set(ai={"busy": True, "note": "Listening to %s..." % song["name"]})

        def work():
            info = None
            try:
                info = CA.analyse(_wav_for(song["path"]))
            except Exception:                           # noqa: BLE001 - the text says the song was not measured
                pass
            self.ctx.loop.post(lambda: self._ai_heard(aid, key, song, info))
        threading.Thread(target=work, daemon=True, name="lights-ai").start()
        return True

    def _ai_heard(self, aid, key, song, info):
        self._ai_info[key] = info
        if aid == self._ai_id:                          # not another show's dialog since
            self.set(ai={"busy": False, "note": self._ai_note(song)})

    def _ai_note(self, song):
        from ...plugins.stern import cab_auto as CA
        if not song:
            return "No song is picked for this show, so the AI only knows the times you write."
        info = getattr(self, "_ai_info", {}).get(self._ai_key(song))
        if not info:
            return "The app could not find this song's beat, so the AI only knows the times you write."
        return "The song's timing goes along: %s." % CA.describe(info)

    @rpc
    def ai_brief(self, i, wish=""):
        """The text to paste into an AI chat, asking for show *i* as *wish* says."""
        from ...plugins.stern import cab_words as CW
        show, song = self._ai_show(i)
        if show is None:
            return ""
        info = getattr(self, "_ai_info", {}).get(self._ai_key(song))
        fx = None
        if self._maker():
            from ...plugins import maker_lights as ML
            fx = ML.FX_KEYS
        return CW.brief(show, self.get("lights") or [], wish, song, info, self._ai_lanes(), bool(self._maker()), fx,
                        [r["name"] for r in self.get("recs") or []], self._pattern_texts(show))

    @rpc
    def ai_agent(self, i, wish=""):
        """The request to give an AI agent connected to PAD (MCP), which then makes show *i* here itself."""
        show = self._ai_show(i)[0]
        if show is None:
            return ""
        wish = str(wish or "").strip() or "Ask me what the show should do before you start."
        return ("Use the pinball-asset-decryptor tools (PAD, open on this PC) to write a light show for me.\n\n"
                "The show: \"%s\", number %d in the list on the %s tab (i = %d in the calls below).\n\n"
                "What I want:\n%s\n\n"
                "How:\n"
                "1. pad_call lights.ai_start with args [%d]. Read pad_state namespace \"lights\" keys [\"ai\"] until "
                "busy is false.\n"
                "2. pad_call lights.ai_brief with args [%d, what I want]. The text it returns lists the lights and the "
                "patterns, and the JSON to write.\n"
                "3. Write the show and pad_call lights.ai_apply with args [%d, the JSON as text, \"replace\"]. If ok is "
                "false, correct the problems it lists and call it again.\n"
                "4. Tell me in a few sentences what the show does.\n"
                % (show["name"], int(i) + 1, self.rail_label(), int(i), wish, int(i), int(i), int(i)))

    @rpc
    def ai_save(self, i, wish=""):
        """The same text, to a file."""
        text = self.ai_brief(i, wish)
        if not text:
            return False
        name = "".join(c if c.isalnum() or c in " -_" else "_" for c in self._ai_show(i)[0]["name"]).strip() or "Show"
        path = self.window.ask_save("lights_ai", "Save the text for the AI", initialfile="%s for AI.txt" % name,
                                    defaultextension=".txt", filetypes=[("Text", "*.txt"), ("All files", "*.*")])
        if not path:
            return False
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        except OSError as e:
            self.toast("Could not save the text: %s" % e, "error")
            return False
        self.toast("Saved %s" % os.path.basename(path), "success")
        return True

    @rpc
    def ai_open(self):
        """The text of an AI's answer kept in a file ("" when none was picked or it cannot be read)."""
        path = self.window.ask_open("lights_ai", "Open the AI's answer",
                                    filetypes=[("Text or JSON", "*.txt *.json *.md"), ("All files", "*.*")])
        if not path:
            return ""
        try:
            with open(path, "rb") as f:
                raw = f.read(AI_FILE_MAX + 1)
        except OSError as e:
            self.toast("Could not read the file: %s" % e, "error")
            return ""
        if len(raw) > AI_FILE_MAX:
            self.toast("That file is too big to be a light show.", "error")
            return ""
        return raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", "replace")

    @rpc
    def ai_apply(self, i, text, how="replace"):
        """The AI's answer *text* made show *i* (its name and song kept), or, *how* ``new``, a show of its own after it
        for the same song. ``{ok, i, notes, problems}``."""
        from ...plugins.stern import cab_shows as CS
        from ...plugins.stern import cab_words as CW
        base, song = self._ai_show(i)
        no = lambda *p: {"ok": False, "i": -1, "notes": [], "problems": list(p)}    # noqa: E731
        if base is None or not self._project:
            return no("This show is no longer in the project.")
        if how == "new" and len(self._shows) >= self._max():
            return no("There is room for %d shows and all are used. Delete one first." % self._max())
        i, mk = int(i), self._maker()
        fx, words, reqs = None, CW.LANE_WORDS, None
        if mk:
            from ...plugins import maker_lights as ML
            fx, words = ML.FX_KEYS, ML.lane_words(mk)
        elif self.get("stock") or self.get("stock_why"):
            reqs = {x["req"] for x in self.get("stock") or []}
        recs = {x["name"] for x in self.get("recs") or []}
        made = {}
        try:
            show, notes = CW.read(text, base, int(round(((song or {}).get("seconds") or 0) * 1000)), self._ai_lanes(),
                                  words, fx, reqs, recs, self._ai_sides(), CS.has_tiers(self.get("lights") or []),
                                  self.get("lights") or [], made)
        except CW.WordsError as e:
            return no(*e.problems)
        if made:
            try:
                self._made_patterns(show, made)
            except (OSError, ValueError) as e:
                return no("The patterns could not be saved: %s" % e)
        if how != "new":
            show["name"] = base["name"]
        show = self._maker_norm(show) if mk else CS.norm_show(show)
        if "remix" not in ((self.get("stock_meta") or {}).get("sets") or ["remix"]):
            show = CW.one_set(show)
        i += how == "new"
        if not self.get("making"):                      # else the page is growing the one being made
            self._grow("done", i, "ai", getattr(self, "_ai_info", {}).get(self._ai_key(song)))
        if how == "new":
            show["name"] = CS.name_apart(show["name"], {x["name"] for x in self._shows})
            self._shows.insert(i, show)
            self._keep_old(None)
            self._save("show \"%s\" added from an AI's answer" % show["name"])
        else:
            self._keep_old(i)
            self._shows[i] = show
            self._save("show \"%s\" written from an AI's answer" % show["name"])
        for n in notes:
            self.log("%s: \"%s\": %s" % (self._page(), show["name"], n), "info")
        return {"ok": True, "i": i, "notes": notes, "problems": []}

    @rpc
    def try_it(self):
        """Run in emulator: the Emulate tab, started with the project's changes (the shows among them)."""
        mk = self._maker()
        if mk:                                          # PAD-2139: the title's Modes Try it, which carries them
            modes = self.window.service("modes")
            go = getattr(modes, {"jjp": "jjp_try", "spooky": "spk_try", "pb": "pb_try"}[mk], None)
            if go is None:
                return False
            return go()
        from ..modes_tryit import run_spike3_project
        handed = run_spike3_project(self.window, self._folder())          # PAD-1379: a Spike 3 card's
        if handed is not None:
            return handed
        emu = self.window.service("emulate")
        if emu is None:
            return False
        var = getattr(emu, "emulate_overrides_var", None)
        if var is not None and not var.get():
            var.set(True)
        self.window.select_tab("emulate")
        try:
            return bool(emu.toggle()) if not (getattr(emu, "_last_up", False) or emu._launched()) else True
        except Exception:                               # noqa: BLE001 - the Emulate tab says why
            return False


def _wav_for(path):
    """A WAV of the song to measure: the file itself, or (a replacement in another format) one ffmpeg makes, kept
    beside the app's other caches by the source's name, size and time."""
    if path.lower().endswith(".wav"):
        return path
    import subprocess
    from ...core import audio as _A
    from ...plugins.stern import title_reader as TR
    key = "%s|%d|%d" % (path, os.path.getsize(path), int(os.path.getmtime(path)))
    out = os.path.join(TR.cache_dir("cab_auto"), hashlib.sha1(key.encode("utf-8")).hexdigest() + ".wav")
    if os.path.isfile(out):
        return out
    ff = _A.find_ffmpeg()
    if not ff:
        from ...plugins.stern.cab_auto import AutoError
        raise AutoError("the song is not a WAV and ffmpeg was not found to read it")
    subprocess.run([ff, "-y", "-v", "error", "-i", path, "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", out],
                   check=True, capture_output=True, timeout=300)
    return out


def _card_key(card):
    return "%s|%d|%d" % (card, os.path.getsize(card), int(os.path.getmtime(card)))


#: the page's word for a game whose program keeps no shows of its own the app can read
NO_STOCK = ("This game has no light shows of its own for these lights. Led Zeppelin, Rush, AC/DC Remastered and "
            "Fallout have them. To reuse what this game shows, run the card in the emulator and Record it.")


def project_stock(project):
    """PAD-1063: ``(why, stock)``: the game's own shows of the card *project* was made from (:mod:`.cab_stock`):
    ``{"pixels", "speakers", "sets", "songs": [{"req", "slot", "period", "frames", "ms", "files": {set: path}}]}``, every
    show's frames written beside the cache for the page's preview; ``(why, None)`` when it keeps none. Cached per
    card (reading it takes seconds: the song each request plays is off the card's sound tables)."""
    from ...plugins.stern import cab_stock as ST
    from ...plugins.stern import mode_project as MP
    from ...plugins.stern import title_reader as TR
    got = MP.project_card(project) if project else None
    card = getattr(got, "image", "") if got is not None else ""
    if not card or not os.path.isfile(card):
        return "", None
    # PAD-2150: a Spike 3 program's are read too (cab_stock.read_a64: AC/DC Remastered and Fallout keep them), its songs placed
    # off the Spike 3 sound tables
    # parity: dispatch, a Spike 3 program has its own 64-bit reader
    a64 = MP.card_arch(card) == "a64"
    key = _card_key(card)
    base = os.path.join(TR.cache_dir("cab_stock"), hashlib.sha1(key.encode("utf-8")).hexdigest())
    cache = base + ".json"
    try:
        with open(cache, encoding="utf-8") as f:
            raw = json.load(f)
        if raw.get("key") == key and raw.get("v") == STOCK_V:
            stock = raw["stock"]
            if stock is None or all(os.path.isfile(p) for x in stock["songs"] for p in x["files"].values()):
                return ("" if stock else NO_STOCK), stock
    except (OSError, ValueError, KeyError, TypeError):
        pass
    elf = TR.game_program(card)[2]
    found = ST.read(elf)
    stock = None
    if found:
        songs = ST.songs(found)
        # parity: dispatch, each era has its own song-slot reader (64-bit vs 32-bit program)
        slots = (ST.request_slots_a64 if a64 else ST.request_slots)(card, [x["req"] for x in songs])
        row_of = {r["request"]: r["row"] for r in found["rows"]}
        for x in songs:
            x["slot"] = slots.get(x["req"])
            x["files"] = {}
            for which in ST.sets_of(found):
                path = "%s-%d-%s.bin" % (base, x["req"], which)
                with open(path, "wb") as f:
                    f.write(ST.frames(elf, found, row_of[x["req"]], which))
                x["files"][which] = path
        stock = {"pixels": found["pixels"], "speakers": found["speakers"], "sets": ST.sets_of(found), "songs": songs}
    try:
        with open(cache, "w", encoding="utf-8") as f:
            json.dump({"v": STOCK_V, "key": key, "stock": stock}, f)
    except OSError:
        pass
    return ("" if stock else NO_STOCK), stock


def project_is_spike3(project):
    """PAD-1379: whether *project* was made from a Spike 3 card (its Run in emulator goes through Try it)."""
    from ...plugins.stern import mode_project as MP
    try:
        got = MP.project_card(project) if project else None
        card = getattr(got, "image", "") if got is not None else ""
        # parity: dispatch, a Spike 3 program has its own 64-bit reader
        return bool(card) and os.path.isfile(card) and MP.card_arch(card) == "a64"
    except Exception:                                   # noqa: BLE001 - unknown: Spike 2's songs
        return False


def project_from_spike3(project):
    """PAD-2355: :func:`project_is_spike3`, and for a card that is not on this PC any more, Stern's own file name for
    it (``..._spike3.Release...``)."""
    from ...plugins.stern import mode_project as MP
    try:
        got = MP.project_card(project) if project else None
        card = getattr(got, "image", "") if got is not None else ""
        if card and not os.path.isfile(card):
            return "spike3" in os.path.basename(card.replace("\\", "/")).lower()
    except Exception:                                   # noqa: BLE001 - unknown: Spike 2
        return False
    # parity: dispatch, a Spike 3 program has its own 64-bit reader
    return project_is_spike3(project)


def project_added(project):
    """PAD-1448: ``(addable, added, why)``: whether the card *project* was made from can take cabinet lights the owner
    adds (its port says where its light tables are: cab_shows.addable), the project's choice (cab_shows.norm_added),
    and the page's words for a cabinet with none of its own."""
    from ...plugins.stern import cab_shows as CS
    from ...plugins.stern import mode_project as MP
    added = CS.load_added(project)
    prof = CS.project_title(project, probe=True) if project else None
    if prof is None:
        return False, added, ""
    try:
        port = MP.read_port(MP.port_path(prof))
    except (OSError, MP.ModeProjectError):
        return False, added, ""
    if port.get("cablamp") or not CS.addable(port):
        return False, added, ""
    return True, added, CS.NO_CAB_ADDABLE % prof.label


def project_layout(project):
    """``(why, lights)``: the cabinet's expression lights of the card *project* was made from (cab_shows.layout),
    cached per card, or (PAD-1448) the ones the project adds on a cabinet with none of its own; ``why`` says why there
    are none ("" when there are)."""
    why, lights = _card_layout(project)
    if lights or (why and why != _NO_LIGHTS()):
        return why, lights
    addable, added, awhy = project_added(project)
    if not addable:
        return why, lights
    if added["on"]:
        from ...plugins.stern import cab_shows as CS
        from ...plugins.stern import mode_project as MP
        prof = CS.project_title(project, probe=True)
        lights = CS.added_layout(MP.read_port(MP.port_path(prof)), added)
        if lights:
            return "", lights
    return awhy, []


def _NO_LIGHTS():
    from ...plugins.stern import cab_shows as CS
    return CS.NO_LIGHTS


def _card_layout(project):
    """``(why, lights)`` off the card's own program (cab_shows.layout), cached per card."""
    from ...plugins.stern import cab_shows as CS
    from ...plugins.stern import mode_project as MP
    from ...plugins.stern import title_reader as TR
    got = MP.project_card(project) if project else None
    card = getattr(got, "image", "") if got is not None else ""
    if not card or not os.path.isfile(card):
        return ("The card this project was extracted from is not on this PC, so the app cannot read its cabinet's "
                "lights. Point the project at its card on the Extract tab."), []
    # parity: dispatch, a Spike 3 program has its own 64-bit reader
    if MP.card_arch(card) == "a64":
        # PAD-1328: a Spike 3 program is not read by the Spike 2 tables' reader (it failed with "list index out of
        # range"). PAD-1379: its cabinet is its port's `cablamp` lines (drafted off the 64-bit tables), the lights
        # the runtime holds; the title's own gate says why one takes no shows
        from ...plugins.stern import clip_variants as CV
        prof = CV.project_title(project, probe=True)
        why = CS.title_refusal(prof)
        if why:
            return why, []
        lights = CS.layout_from_port(MP.read_port(MP.port_path(prof)))
        return ("" if lights else CS.NO_LIGHTS), lights
    key = "%s|%d|%d" % (card, os.path.getsize(card), int(os.path.getmtime(card)))
    cache = os.path.join(TR.cache_dir("cab_layout"), hashlib.sha1(key.encode("utf-8")).hexdigest() + ".json")
    try:
        with open(cache, encoding="utf-8") as f:
            raw = json.load(f)
        if raw.get("key") == key and raw.get("v") == LAYOUT_V:
            lights = raw["lights"]
            return ("" if lights else CS.NO_LIGHTS), lights
    except (OSError, ValueError, KeyError, TypeError):
        pass
    lights = CS.layout(TR.game_program(card)[2])
    try:
        with open(cache, "w", encoding="utf-8") as f:
            json.dump({"v": LAYOUT_V, "key": key, "lights": lights}, f)
    except OSError:
        pass
    return ("" if lights else CS.NO_LIGHTS), lights


TAB = LightsTab
