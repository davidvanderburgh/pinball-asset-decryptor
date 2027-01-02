"""PAD-2335 Voices on the Replace Audio tab: find who says each callout, show one voice's lines, name it, and replace its
lines together, from a folder or spoken by a stock voice (``core/voice_groups.py`` hears and keeps them).

The tab's ``voices`` key is what the toolbar shows; ``vsay`` is the state of the dialog that speaks a voice's lines.
"""

import csv
import itertools
import os
import re
import shutil
import threading
import time

from ..core import pad_temp
from . import compat
from .tabs.base import rpc

_MENU_MOST = 14                     # voices the right-click menu lists; the rest are reached by name
_LIVE_EVERY = 0.25                  # seconds between two pictures of the voices while listening
_LIVE_MOST = 8                      # lines named in one of them, or in one move by hand: these are seen to travel


def _lines_word(n):
    return "%s line%s" % (format(n, ","), "" if n == 1 else "s")


def _mark(marks, vid):
    """The number the voice *vid*'s mark is drawn from, kept in *marks*; no two voices have the same."""
    if not vid:
        return 0
    if vid not in marks:
        used = set(marks.values())
        marks[vid] = next(m for m in itertools.count(vid) if m not in used)
    return marks[vid]


class _Picture:
    """What the page is shown of a run while it listens.  Anything that goes wrong in here ends the picture, never the
    run."""

    def __init__(self, voices, marks):
        self.voices, self.error, self._at = voices, "", 0.0
        self.marks = dict(marks)                # a voice from before keeps its mark

    def _try(self, work):
        if not self.error:
            try:
                return work()
            except Exception as exc:                            # noqa: BLE001
                self.error = str(exc) or exc.__class__.__name__
        return None

    def add(self, key, p, new):
        self._try(lambda: self.voices.add(key, p, new))

    def now(self, rel_of):
        """The picture, or None when it is too soon for another or there is nobody in it yet."""
        def work():
            self.voices.look()
            if time.monotonic() - self._at < _LIVE_EVERY:
                return None
            self._at = time.monotonic()
            groups, placed = self.voices.take(_LIVE_MOST)
            return {"end": False, "groups": [{"id": _mark(self.marks, v), "n": n, "name": name} for v, name, n in groups],
                    "placed": [[rel_of[k], _mark(self.marks, v)] for k, v in placed]} if groups else None
        return self._try(work)


class VoicesMixin:
    _vg = None                      # the project's core.voice_groups.Voices
    _vg_dir = None                  # the project folder it is of
    _vg_pick = None                 # the voice id the list is filtered to, or None
    _vg_ids = {}                    # rel -> voice id, of the listed sounds
    _vg_keys = {}                   # rel -> what the project's files know it by, worked out once
    _vg_job = None                  # the run in progress: {"stop", "listener"}
    _vg_end = None                  # PAD-2720: how the last run's picture ends: {"seq", "groups": [voice id], "placed"}
    _vg_moved = None                # the last move by hand, for the page to show
    _vg_marks = {}                  # voice id -> the number its mark is drawn from
    _vg_seq = 0
    _sy = None                      # the open "Speak the lines" dialog's things

    # -- the project's voices -----------------------------------------------------
    def _vg_load(self, project):
        """The list was scanned: *project*'s voices, on the names its sounds have now."""
        from ..core import voice_groups
        if project != self._vg_dir or self._vg is None:
            if self._vg_dir is not None and project != self._vg_dir:
                self._vg_stop()
            self._vg_dir, self._vg_pick, self._vg_keys = project, None, {}
            self._vg_end, self._vg_moved, self._vg_marks = None, None, {}
            self._vg = voice_groups.Voices(project) if project else None
        self._vg_index()

    def _vg_forget(self):
        self._vg_stop()
        self._vg = self._vg_dir = self._vg_pick = self._vg_end = self._vg_moved = None
        self._vg_ids, self._vg_marks = {}, {}
        self.set(voices=None)

    def _vg_index(self):
        """Work out whose line each listed sound is, by the names the sounds have now."""
        ids = {}
        if self._vg:
            from ..core.voice_groups import key_of
            keys, lines = self._vg_keys, self._vg.lines
            for rel in self._by_rel:
                key = keys.get(rel)
                if key is None:
                    key = keys[rel] = key_of(rel)
                if key in lines:
                    ids[rel] = lines[key]
        self._vg_ids = ids
        self._vg_show()

    def _vg_offered(self):
        from ..core import voice_groups
        return self.mfr is not None and voice_groups.offered(self.mfr)

    def _vg_show(self):
        """Publish the toolbar's part."""
        n = {}
        for vid in self._vg_ids.values():
            n[vid] = n.get(vid, 0) + 1
        if self._vg_pick is not None and self._vg_pick not in n:
            self._vg_pick = None
        order = sorted((v for v in n if v), key=lambda v: (-n[v], v)) + ([0] if 0 in n else [])
        job = self._vg_job
        live, end = job and job.get("live"), self._vg_end
        if end and not job:
            live = {"seq": end["seq"], "end": True, "placed": end["placed"],
                    "groups": [{"id": self._vg_mark(v), "n": n[v], "name": self._vg.label(v)}
                               for v in end["groups"] + [v for v in order if v not in end["groups"]] if v in n]}
        self.set(voices={
            "live": live or None, "moved": self._vg_moved,
            "offered": bool(self._vg_offered()), "have": bool(n),
            "pick": "" if self._vg_pick is None else str(self._vg_pick),
            "options": [{"value": str(v), "label": "%s (%s)" % (self._vg.label(v), format(n[v], ","))} for v in order],
            "busy": job["what"] if job else "", "done": job["done"] if job else 0, "total": job["total"] if job else 0})

    def _vg_mark(self, vid):
        """The number the voice's mark is drawn from: the one it had while it was being found."""
        return _mark(self._vg_marks, vid)

    def _vg_label(self, rel):
        vid = self._vg_ids.get(rel)
        return "" if vid is None else self._vg.label(vid)

    def _vg_sort(self, rel):
        """Named voices A to Z, then the others by number, Unsorted, and sounds without a voice last."""
        vid = self._vg_ids.get(rel)
        if vid is None:
            return (3, "", 0)
        if not vid:
            return (2, "", 0)
        name = self._vg.names.get(vid)
        return (0, name.lower(), vid) if name else (1, "", vid)

    def _vg_ok(self, rel):
        return self._vg_pick is None or self._vg_ids.get(rel) == self._vg_pick

    def _vg_count(self, vid):
        return sum(v == vid for v in self._vg_ids.values())

    def _vg_saved(self):
        """Something about the voices changed: keep it and show it."""
        try:
            self._vg.save()
        except OSError as exc:
            self.log("Voices: the names could not be saved in the project folder: %s" % (exc.strerror or exc), "error")
        self._refresh_list()

    # -- finding them -----------------------------------------------------------------
    @rpc
    def voices_find(self):
        """Listen to every callout and put them in groups by voice."""
        from ..core import voice_groups
        if self._running() or self._vg_job is not None or not self._scan_dir or not self._vg_offered():
            return False
        why = voice_groups.why_not()
        if why:
            compat.messagebox.showinfo("Find voices", why)
            return False
        cat = self._cat_key_fn()
        rels = [s.rel_path for s in self._slots if cat(s) == "callouts" and s.rel_path not in self._foreign]
        if len(rels) < voice_groups.SMALLEST:
            compat.messagebox.showinfo("Find voices", "This project has no callouts to listen to yet.")
            return False
        size = sum(p.size for p in voice_groups.missing())
        text = "Listen to the %s callouts of this project and group them by who is speaking?" % format(len(rels), ",")
        text += ("\n\nThe names you gave stay, and so do the lines you moved yourself." if self._vg else
                 "\n\nYou can then name each voice, show only its lines and replace them together.")
        text += "\n\nEverything runs on this computer. No sound is sent anywhere."
        if size:
            text += " The first time, the app downloads a %d MB file that tells voices apart." % round(size / 1e6)
        if not compat.messagebox.askyesno("Find voices", text):
            return False
        job = self._vg_job = {"stop": False, "listener": None, "what": "fetch" if size else "listen", "done": 0,
                              "total": len(rels), "live": None,
                              "picture": _Picture(voice_groups.Live(self._vg, len(rels)), self._vg_marks)}
        self._vg_end = self._vg_moved = None
        self._vg_show()
        threading.Thread(target=self._vg_run, args=(job, self._scan_dir, rels), daemon=True, name="pad-audio-voices").start()
        return True

    def _vg_run(self, job, project, rels):
        from ..core import payloads, voice_groups
        error, got = "", None
        picture, rel_of = job["picture"], {}

        def tick(what, done, total):
            live = picture.now(rel_of) if what == "listen" else None

            def show():
                if self._vg_job is job:
                    job.update(what=what, done=done, total=total)
                    if live:
                        self._vg_seq += 1
                        job["live"] = dict(live, seq=self._vg_seq)
                    self._vg_show()
            self._after(0, show)
        try:
            shown = [-1]

            def fetched(done, total):
                pct = done * 100 // max(1, total)
                if pct != shown[0]:
                    shown[0] = pct
                    tick("fetch", pct, 100)
            voice_groups.fetch(fetched, cancelled=lambda: job["stop"], log=lambda t: self._after(0, lambda: self.log(t)))
            sounds = []
            for rel in rels:
                path = self._stock_path(rel)            # the game's own sound, also where a build has written over it
                if path:
                    sounds.append((voice_groups.key_of(rel), path))
                    rel_of[sounds[-1][0]] = rel
            job["listener"] = voice_groups.Listener()
            prints = voice_groups.listen(project, sounds, job["listener"], cancelled=lambda: job["stop"],
                                         progress=lambda d, t: tick("listen", d, t), heard=picture.add)
            if not job["stop"]:
                keys = [k for k, _p in sounds if k in prints]
                if keys:
                    got = (keys, voice_groups.group([prints[k] for k in keys]))
                else:                                           # PAD-2804: this ended as a green "0 lines in 0 voices"
                    error = ("None of the callouts could be listened to. Their original sounds are missing from this "
                             "project folder. Extract the game again to get them back." if not sounds else
                             "None of the callouts could be listened to. They hold no sound the app can read.")
        except payloads.DownloadCancelled:
            pass
        except Exception as exc:                                # noqa: BLE001
            error = "" if job["stop"] else str(exc) or exc.__class__.__name__
        finally:
            if job["listener"] is not None:
                job["listener"].close()
        if picture.error:
            self._after(0, lambda: self.log("Find voices: the groups could not be shown while listening: %s"
                                            % picture.error, "warning"))
        self._after(0, lambda: self._vg_done(job, project, got, error, rel_of))

    def _vg_done(self, job, project, got, error, rel_of):
        from ..core import voice_groups
        mine = self._vg_job is job
        if mine:
            self._vg_job = None
        if not mine or project != self._vg_dir:                 # another project or maker was picked meanwhile
            self._vg_show()
            return
        if got is None:
            self.log("Find voices: %s" % (error or "stopped. What was already listened to is kept for the next time."),
                     "error" if error else "info")
            self._vg_show()
            if error:
                compat.messagebox.showerror("Find voices", error)
            return
        keys, groups = got
        if self._vg is None:
            self._vg = voice_groups.Voices(project)
        self._vg.regroup(keys, groups)
        if job["live"]:
            try:
                self._vg_ending(job, keys, rel_of)
            except Exception as exc:                            # noqa: BLE001 - the voices are found and must be kept
                self._vg_end = None
                self.log("Find voices: the picture of the voices stopped: %s" % (exc or exc.__class__.__name__), "info")
        loose = len(keys) - sum(map(len, groups))
        self.log("Find voices: %s in %d voices, %d unsorted." % (_lines_word(len(keys)), len(groups), loose), "success")
        self._vg_saved()

    def _vg_ending(self, job, keys, rel_of):
        """The picture ends on the voices the project keeps: each has the mark it had while listening."""
        from ..core import voice_groups
        live, lines = job["picture"].voices, self._vg.lines
        shown = live.match(lines)
        self._vg_marks = {v: _mark(job["picture"].marks, m) for v, m in shown.items()}
        fresh = {}
        for k in keys:
            if lines.get(k) and shown.get(lines[k]) != live.at.get(k, 0):
                fresh.setdefault(lines[k], []).append(k)
        self._vg_seq += 1
        self._vg_end = {"seq": self._vg_seq, "groups": sorted(shown, key=lambda v: live.order.index(shown[v])),
                        "placed": [[rel_of[k], self._vg_mark(v)] for k, v in voice_groups.spread(fresh, _LIVE_MOST)]}

    def _vg_stop(self):
        job, self._vg_job = self._vg_job, None
        if job is not None:
            job["stop"] = True
            if job["listener"] is not None:
                job["listener"].stop()

    @rpc
    def voices_stop(self):
        job = self._vg_job
        if job is not None:                                     # _vg_done says so in the log
            job["stop"] = True
            if job["listener"] is not None:
                job["listener"].stop()
        return True

    # -- the filter and the names --------------------------------------------------------
    @rpc
    def voices_pick(self, value):
        """Show only the lines of one voice ('' = every voice)."""
        try:
            vid = int(value) if str(value or "") else None
        except ValueError:
            return False
        if vid is not None and not self._vg_count(vid):
            return False
        self._vg_pick = vid
        if vid is not None and self.audio_type_var.get() not in ("All types", "Callouts"):
            self.audio_type_var.set("All types")
        self._vg_show()
        self._refresh_list()
        return True

    @rpc
    def voices_name(self, vid=None):
        """Ask for the name of a voice (the one shown when none is given)."""
        from ..core import voice_groups
        vid = self._vg_pick if vid is None else int(vid)
        if not vid or not self._vg or vid not in self._vg.names:
            return False
        name = compat.simpledialog.askstring(
            "Name this voice", "Who is speaking? The name goes on all %s of this voice." % _lines_word(self._vg_count(vid)),
            initialvalue=self._vg.names[vid])
        if name is None or vid not in self._vg.names:
            return False
        other = self._vg.named(name)
        if other is not None and other != vid:
            if not compat.messagebox.askyesno(
                    "Name this voice", "There is already a voice called %s, with %s.\n\nMake the two one voice?"
                    % (self._vg.label(other), _lines_word(self._vg_count(other)))):
                return False
        now = self._vg.rename(vid, voice_groups.clean_name(name))
        if self._vg_pick == vid:
            self._vg_pick = now
        self._vg_saved()
        return True

    def _voice_menu(self, rels):
        """The right-click menu's "Voice" submenu for *rels*, or None before any voice was found."""
        if not self._vg_ids:
            return None
        here = {self._vg_ids.get(r) for r in rels}
        one = next(iter(here)) if len(here) == 1 else None
        n = {}
        for vid in self._vg_ids.values():
            n[vid] = n.get(vid, 0) + 1
        voices = sorted((v for v in n if v), key=lambda v: (not self._vg.names.get(v), -n[v], v))
        shown = voices[:_MENU_MOST]
        if one and one not in shown:
            shown[-1] = one
        items = []
        if one:
            items = [{"label": "Name this voice…", "action": "voice_name", "icon": "edit"},
                     {"label": "Show only this voice", "action": "voice_only", "icon": "search"}, {"sep": True}]
        items.append({"label": "Move to:", "disabled": True})
        items += [{"label": self._vg.label(v), "action": "voice_to_%d" % v, "checked": here == {v}} for v in shown]
        items += [{"label": "Unsorted", "action": "voice_to_0", "checked": here == {0}},
                  {"label": "Another voice…", "action": "voice_to_new"}]
        return {"label": "Voice", "icon": "mic", "submenu": items}

    def _voice_action(self, action, rels):
        if not self._vg:
            return False
        if action == "voice_name":
            return self.voices_name(self._vg_ids.get(rels[0]))
        if action == "voice_only":
            return self.voices_pick(str(self._vg_ids.get(rels[0], "")))
        to, was = action[len("voice_to_"):], dict(self._vg_ids)
        if to == "new":
            name = compat.simpledialog.askstring(
                "Move to another voice", "Who says %s? Type a voice's name, or a new one."
                % ("this line" if len(rels) == 1 else "these %d lines" % len(rels)))
            if not (name or "").strip():
                return False
            vid = self._vg.named(name)
            if name.strip().lower() == "unsorted":
                vid = 0
            self._note_move(was, rels, self._vg.move(rels, vid, name))
        else:
            try:
                self._note_move(was, rels, self._vg.move(rels, int(to)))
            except (KeyError, ValueError):
                return False
        self._vg_saved()
        return True

    def _note_move(self, was, rels, vid):
        """The lines *rels* just went to the voice *vid*: what the page shows of it.  *was*: whose they were."""
        rels = [r for r in rels if was.get(r) != vid]
        if not rels:
            return
        def count(v):
            return sum(x == v for x in was.values())
        left = {}
        for r in rels:
            if was.get(r) is not None:
                left[was[r]] = left.get(was[r], 0) + 1
        def side(v, change):
            return {"id": self._vg_mark(v), "name": self._vg.label(v), "was": count(v), "now": count(v) + change}
        self._vg_seq += 1
        self._vg_moved = {"seq": self._vg_seq, "rels": rels[:_LIVE_MOST], "to": side(vid, len(rels)),
                          "from": [side(v, -left[v]) for v in sorted(left, key=lambda v: (-left[v], v))[:3]]}

    # -- replacing a voice's lines ----------------------------------------------------------
    def _vg_lines(self):
        """The sounds of the voice shown that can be replaced, in the list's order."""
        if self._vg_pick is None:
            return []
        return sorted((r for r, v in self._vg_ids.items() if v == self._vg_pick and r not in self._foreign), key=str.lower)

    @rpc
    def voices_from_folder(self):
        rels = self._vg_lines()
        return self._replace_from_folder(rels, self._vg.label(self._vg_pick)) if rels else False

    def _vg_words(self, rels):
        """``[(words, sure)]`` of what each of *rels* says: its callouts.csv words where its name still has them, else
        its name.  Where no file is renamed (PAD-2360) the name is a code, so its callouts.csv words count alone."""
        from ..core import name_memory, voice_groups
        from ..core.transcribe import CALLOUTS_CSV, CalloutsFile
        labels = [(name_memory.split_decode_name(os.path.basename(r)) or ("", os.path.splitext(os.path.basename(r))[0], ""))[1]
                  for r in rels]
        texts = {}
        path = os.path.join(self._scan_dir or "", CALLOUTS_CSV)
        if os.path.isfile(path):
            try:
                got = CalloutsFile(path)
                find = self._callout_finder(got)
                texts = {find(row): " ".join(got.get(row, "text").split()) for row in got.rows}
            except (OSError, ValueError, csv.Error):
                texts = {}
        renames = getattr(self.mfr, "transcribe_renames", False)
        out = []
        for rel, label, (words, sure) in zip(rels, labels, voice_groups.spoken_words(labels)):
            text = texts.get(rel, "")
            if text and not renames:
                words, sure = text, True
            elif label and voice_groups.code_words(label) is None and self._words_make(rel, text, label):
                words = text
            out.append((words, sure and bool(re.search(r"\w", words))))
        return out

    def _sy_show(self, **values):
        self.set(vsay=dict(self.get("vsay") or {}, **values))

    @rpc
    def voices_say_open(self):
        """The dialog that speaks the lines of the voice shown: what it opens with, or None."""
        rels = self._vg_lines()
        if not rels or self._running():
            return None
        from ..core import voice_tts
        self.voices_say_close()
        self.stop_all_preview_playback()
        self._sy = {"dir": pad_temp.mkdtemp(prefix="pad-voices-"), "speaker": None, "stop": False, "n": 0,
                    "rels": set(rels), "project": self._scan_dir}
        why = voice_tts.why_not()
        self.set(vsay={"busy": "", "error": "", "done": 0, "total": 0, "percent": 0, "heard": None,
                       "download": 0 if why else sum(p.size for p in voice_tts.missing())})
        pref = self._pref("voice_studio", dict) or {}
        voices = [{"value": v, "label": "%s (%s)" % (name, what)} for v, name, what in voice_tts.VOICES]
        lines = []
        for rel, (words, sure) in zip(rels, self._vg_words(rels)):
            slot = self._by_rel[rel]
            has = bool(self._assign.get(rel)) or self._changed_on_disk(rel)
            lines.append({"rel": rel, "name": os.path.splitext(os.path.basename(rel))[0],
                          "text": words[:voice_tts.MAX_TEXT], "on": sure and not has, "has": has,
                          "len": float(slot.duration or 0)})
        return {"voice_name": self._vg.label(self._vg_pick), "lines": lines, "voices": voices, "why": why,
                "max": voice_tts.MAX_TEXT,
                "cut": any(self._compute_preview_limit(r, float("inf")) for r in rels[:50]),
                "voice": pref.get("voice") if pref.get("voice") in {v["value"] for v in voices}
                else voice_tts.DEFAULT_VOICE,
                "speed": pref.get("speed") if isinstance(pref.get("speed"), (int, float)) else 1.0}

    def _sy_job(self, busy, work):
        sy = self._sy
        if sy is None or (self.get("vsay") or {}).get("busy"):
            return False
        sy["stop"] = False
        self._sy_show(busy=busy, error="", done=0, total=0, percent=0)

        def _run():
            try:
                out = work(sy)
            except Exception as exc:                            # noqa: BLE001
                out = {"error": "" if sy["stop"] else str(exc) or exc.__class__.__name__}
            self._after(0, lambda: self._sy is sy and self._sy_show(busy="", **(out or {})))
        threading.Thread(target=_run, daemon=True, name="pad-audio-say").start()
        return True

    def _sy_take(self, sy, text, voice, speed):
        """*text* spoken: ``(file, start, end)`` with the part to keep."""
        from ..core import voice_takes, voice_tts
        if sy["speaker"] is None:
            sy["speaker"] = voice_tts.Speaker()
        if self._sy is not sy:                                  # closed since: nothing would close this one
            sy["speaker"].close()
            raise voice_tts.VoiceError("closed")
        sy["n"] += 1
        path = os.path.join(sy["dir"], "%d.wav" % sy["n"])
        sy["speaker"].say(text, voice, speed, path)
        return (path,) + tuple(voice_takes.even_out(path))

    @rpc
    def voices_say_fetch(self):
        """Download the stock voices."""
        from ..core import payloads, voice_tts

        def work(sy):
            shown = [-1]

            def tick(done, total):
                pct = done * 100 // max(1, total)
                if pct != shown[0]:
                    shown[0] = pct
                    self._after(0, lambda: self._sy is sy and self._sy_show(percent=pct))
            try:
                voice_tts.fetch(tick, cancelled=lambda: sy["stop"] or self._sy is not sy,
                                log=lambda t: self._after(0, lambda: self.log(t)))
            except payloads.DownloadCancelled:
                pass
            return {"download": sum(p.size for p in voice_tts.missing())}
        return self._sy_job("fetch", work)

    @rpc
    def voices_say_hear(self, rel, text, voice, speed=1.0):
        """Speak one line, to listen to."""
        self._vs_keep(voice=voice, speed=float(speed or 1))

        def work(sy):
            path, start, end = self._sy_take(sy, text, voice, float(speed or 1))
            return {"heard": {"id": sy["n"], "rel": rel, "path": path, "start": start, "end": end}}
        return self._sy_job("hear", work)

    @rpc
    def voices_say_start(self, lines, voice, speed=1.0):
        """Speak *lines* (``[{"rel", "text"}]``) and make each one its sound's replacement."""
        sy = self._sy
        if sy is None or self._running():
            return False
        todo = [(x["rel"], " ".join(str(x["text"]).split())) for x in lines or ()
                if x.get("rel") in sy["rels"] and str(x.get("text") or "").strip()]
        if not todo:
            return False
        speed = float(speed or 1)
        self._vs_keep(voice=voice, speed=speed)

        def work(sy):
            from ..core import voice_takes, voice_tts
            made, failed = {}, []
            stopped = ""
            for i, (rel, text) in enumerate(todo):
                if sy["stop"] or self._sy is not sy:
                    break
                self._after(0, lambda i=i: self._sy is sy and self._sy_show(done=i, total=len(todo)))
                try:
                    path, start, end = self._sy_take(sy, text, voice, speed)
                    made[rel] = (voice_takes.save(path, start, end, sy["project"],
                                                  os.path.splitext(os.path.basename(rel))[0]), end - start)
                    os.remove(path)
                except OSError as exc:
                    stopped = "The lines could not be saved in the project folder: %s" % (exc.strerror or exc)
                    break
                except (voice_tts.VoiceError, ValueError) as exc:
                    if sy["stop"] or self._sy is not sy:
                        break
                    if voice_tts.missing():                     # a damaged download: no line will come out
                        stopped = str(exc)
                        break
                    failed.append((rel, str(exc)))
                    if len(failed) >= 3 and not made:           # the voice itself does not work
                        stopped = str(exc)
                        break
            self._after(0, lambda: self._sy_made(sy, made, failed))
            return {"error": stopped, "made": len(made), "asked": len(todo),
                    "failed": [{"name": os.path.splitext(os.path.basename(r))[0], "why": w} for r, w in failed[:5]],
                    "nfailed": len(failed), "download": sum(p.size for p in voice_tts.missing())}
        return self._sy_job("say", work)

    def _sy_made(self, sy, made, failed):
        """The lines that were spoken are their sounds' replacements now."""
        if sy["project"] != self._scan_dir:
            return
        picks = {rel: path for rel, (path, _sec) in made.items() if rel in self._by_rel}
        if picks:
            self._assign.update(picks)
            self._save_staged_changes()
            self.log("Replace Audio: %s spoken and picked as replacements." % _lines_word(len(picks)), "info")
            self._refresh_list()
            if self._current_rel in picks:
                self._load_rep_pane(self._current_rel)
            self._update_clear_all()
        for rel, why in failed:
            self.log("Replace Audio: %s was not spoken: %s" % (rel, why), "warning")

    @rpc
    def voices_say_stop(self):
        """Stop speaking.  The lines already spoken are kept."""
        if self._sy is not None:
            self._sy["stop"] = True
        return True

    @rpc
    def voices_say_close(self):
        sy, self._sy = self._sy, None
        if sy is None:
            return True
        sy["stop"] = True
        self.set(vsay=None)

        def _run():
            if sy["speaker"] is not None:
                sy["speaker"].close()
            shutil.rmtree(sy["dir"], ignore_errors=True)
        threading.Thread(target=_run, daemon=True, name="pad-audio-say-end").start()
        return True
