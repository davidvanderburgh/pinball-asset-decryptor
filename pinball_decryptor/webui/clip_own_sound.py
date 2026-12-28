"""PAD-2661 (Franken Pinball): a replacement clip's own sound on the Video tab.

The machine plays a sound of the game's next to a clip and never the one inside the clip's file.
With the box "Use my clips' own sound" ticked, or the button in a clip's notes, the sound is taken
out of the user's clip and put on the Audio tab in place of the sound the game plays with that
clip, as an ordinary replacement. "Choose its sound" names that sound by hand where the game's
program does not say.

:meth:`OwnSoundMixin._os_sync` runs after every save of the tab's picks and after the card is
read: it compares what should be on the Audio tab with what it put there, so choosing, clearing,
Undo and Redo all end up right. A sound the user picked on the Audio tab is never touched.

Store keys (namespace ``video``):
  own_sound   the box
  own_offer   whether the box is there (a card whose sounds could be read)
"""
import os
import threading
import time

from ..core import clip_track as CT
from .rpc import rpc
from .video_undo import undoable

#: ms before another look when the Audio tab is being listed or a build runs
LATER_MS = 1500
#: how many clips the log names one by one
NAMED = 8

HOW_CHOSEN = "chosen by you"
CHOSEN_HEAD = "The sound you chose for this clip:"
HAS_TEXT = "Your clip has a sound of its own, but the machine plays the game's sound."
USES_TEXT = "The machine plays your clip's own sound."
KEPT_TEXT = " %s still plays after it, because other clips use it too."
BUSY_TEXT = "Taking the sound out of your clip…"
CHANGED_TEXT = "This clip's sound was changed on the Audio tab, so your clip's own sound is not used."
YOURS_TEXT = ("You replaced this clip's sound on the Audio tab. Clear it there if you want your clip's "
              "own sound.")
TAKEN_TEXT = "Another of your clips already uses this sound."
WHY_TEXT = {
    "unknown": "Your clip has a sound of its own, but PAD can't tell which of the game's sounds goes "
               "with this clip. Choose it to use your clip's sound.",
    "nofile": "Your clip has a sound of its own, but this project has no file for the game's sound. "
              "Choose another one to use your clip's sound.",
    "shared": "Your clip has a sound of its own, but other clips use the game's sound too (%s). "
              "Choose it by hand to replace it for all of them.",
}
USE_BUTTON = "Use my clip's own sound"
BACK_BUTTON = "Use the game's sound"
CHOOSE_BUTTON = "Choose its sound…"
FORGET_BUTTON = "Forget my choice"


def _same(a, b):
    return bool(a and b) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


class OwnSoundMixin:
    """Mixed into :class:`.tabs.video.VideoTab`."""

    def _os_init(self):
        self.video_own_sound_var = self.var("own_sound", "bool", False)
        self.set(own_offer=False)
        self._os_run = 0
        self._os_wait = False
        self._os_reset()

    def _os_reset(self):
        """Another project, or Revert all: nothing is known and nothing is on its way."""
        self._os_run += 1
        self._own = {}                  # clip -> True / False: its own choice, else the box
        self._link = {}                 # clip -> the audio slot the user named
        self._os_done = {}              # clip -> {"key", "put": {audio slot: file}, "kept": [name]}
        self._os_busy = {}              # clip -> the key being made
        self._os_failed = {}            # key -> what went wrong
        self._os_noise = {}             # (file, size, time) -> whether it has a sound
        self._os_said = set()
        self._os_uses = None

    def _os_forget(self):
        """Reset… of the videos: what was put on the Audio tab for them goes too."""
        for rec in self._os_done.values():
            self._os_put({}, {self._os_slot(a) or a: p for a, p in rec["put"].items()})
        self._os_reset()

    # -- the sidecar -----------------------------------------------------------------------
    def _os_load(self, staged):
        self._os_reset()
        self.video_own_sound_var.set(bool(staged.get(CT.BOX_KEY)))

        def of(key):
            got = staged.get(key)
            return got if isinstance(got, dict) else {}
        self._own = {rel: bool(v) for rel, v in of(CT.SLOTS_KEY).items()}
        self._link = {rel: v for rel, v in of(CT.LINKS_KEY).items() if isinstance(v, str) and v}
        self._os_done = {
            rel: {"key": str(v.get("key") or ""), "put": dict(v["put"]), "kept": list(v.get("kept") or [])}
            for rel, v in of(CT.DONE_KEY).items() if isinstance(v, dict) and isinstance(v.get("put"), dict)}

    def _os_save(self, data):
        for key, value in ((CT.BOX_KEY, bool(self.video_own_sound_var.get())), (CT.SLOTS_KEY, dict(self._own)),
                           (CT.LINKS_KEY, dict(self._link)), (CT.DONE_KEY, dict(self._os_done))):
            if value:
                data[key] = value
            else:
                data.pop(key, None)

    def _os_persist(self):
        from ..core import staged_changes
        if self._scan_dir and os.path.isdir(self._scan_dir):
            data = staged_changes.load(self._scan_dir)
            self._os_save(data)
            staged_changes.save(self._scan_dir, data)

    # -- which sound -----------------------------------------------------------------------
    def _os_offered(self):
        clips = self._m_clips
        # parity: which sound goes with a clip is read from a Spike 2 or Spike 3 game program; no other has a reader
        return self._mfr_key() == "stern" and clips is not None and bool(clips.sounds)

    def _os_slot(self, rel):
        """The name audio slot *rel* has now (Auto-name and a rename keep its number), or ""."""
        from ..core.slot_rename import sound_id
        want = sound_id(rel)
        for _look in range(2):
            for now in self._m_sound_names()[1].values():
                if (now == rel or (want and sound_id(now) == want)) and os.path.isfile(
                        os.path.join(self._scan_dir or "", *now.split("/"))):
                    return now
            self._m_names = None                            # renamed since the names were read
        return ""

    def _os_sharers(self):
        """``{request: {clip}}`` over the pairings the emulator proved, a clip's random copies
        counted as the clip."""
        if self._os_uses is None:
            from ..plugins.stern import clip_sounds as CS
            from .video_modes import SOUNDS_HOW
            uses = {}
            for clip, pairs in self._m_sound_reading().pairs.items():
                for req, how, _gap, _at in pairs:
                    if how in SOUNDS_HOW:
                        uses.setdefault(req, set()).add(CS.base_clip(clip) or clip)
            self._os_uses = uses
        return self._os_uses

    def _os_plan(self, rel):
        """The :class:`~..core.clip_track.Plan` for clip *rel*."""
        if rel in self._link:
            slot = self._os_slot(self._link[rel])
            return CT.Plan(track=[slot], sound=CT.Sound([slot], [], os.path.basename(slot))) if slot \
                else CT.Plan(why="nofile")
        from ..plugins.stern import clip_sounds as CS
        from .video_modes import SOUNDS_HOW
        reading = self._m_sound_reading()
        name = self._m_name(rel)
        if reading is None or not name:
            return CT.Plan(why="unknown")
        sounds = [s for s in reading.sounds_of(name) if s["how"] in SOUNDS_HOW]
        if not sounds:
            return CT.Plan(why="unknown")
        best = min(list(SOUNDS_HOW).index(s["how"]) for s in sounds)
        sounds = [s for s in sounds if s["how"] == list(SOUNDS_HOW)[best]]
        in_turn = best == 0 and all(s["gap"] >= 0 for s in sounds)      # a scene's list, in its order
        if in_turn:
            sounds.sort(key=lambda s: s["gap"])
        uses, me = self._os_sharers(), CS.base_clip(name) or name
        made = []
        for snd in sounds:
            text, _tip, files = self._m_sound_words(snd)
            made.append(CT.Sound(files, sorted(uses.get(snd["request"], set()) - {me}), text))
        return CT.plan(made, in_turn)

    # -- what should be there --------------------------------------------------------------
    def _os_wanted(self, rel):
        return bool(self._assign.get(rel)) and rel in self._by_rel \
            and self._own.get(rel, bool(self.video_own_sound_var.get()))

    def _os_noise_key(self, path):
        try:
            st = os.stat(path)
        except OSError:
            return None
        return os.path.normcase(path), st.st_size, int(st.st_mtime)

    def _os_spec(self, rel, path):
        """``(length choice, matched to a length)`` as the build does *rel*'s picture."""
        if self._asis_for(rel):
            from ..core.video_slots import LENGTH_FULL
            return LENGTH_FULL, False
        return self._length.get(rel), bool(self._trim_for(rel))

    def _os_key(self, rel, plan):
        """What *rel*'s sound is made of now; another key makes it again. "" = can't be reached."""
        from ..core.slot_rename import sound_id
        path = self._assign.get(rel)
        noise = self._os_noise_key(path)
        if noise is None:
            return ""
        return "|".join(map(str, noise + self._os_spec(rel, path) + (
            ",".join(sound_id(r) or r for r in plan.track), ",".join(sound_id(r) or r for r in plan.quiet))))

    def _os_audio(self):
        """``(the Audio tab or None, {audio slot: file})``: its picks, or the saved ones where it has
        not listed this project. None while it is being listed."""
        from ..core import staged_changes
        svc = self.window.service("audio")
        if svc is not None:
            if svc._scanning:
                return None
            if svc._folder_matches(self._scan_dir):
                return svc, staged_changes.with_missing(svc._assign, svc._missing)
        return None, dict(staged_changes.load(self._scan_dir).get("audio") or {})

    def _os_later(self):
        if self._os_wait:
            return
        self._os_wait = True
        run = self._os_run

        def again():
            self._os_wait = False
            if run == self._os_run:
                self._os_sync()
        self.ctx.loop.after(LATER_MS, again)

    def _os_in_place(self, rel, audio):
        """Whether every file put on the Audio tab for *rel* is still there."""
        put = (self._os_done.get(rel) or {}).get("put") or {}
        return bool(put) and all(_same(audio.get(self._os_slot(a) or a), p) for a, p in put.items())

    def _os_sync(self):
        """Put the Audio tab in step with the clips: see the module."""
        if not self._scan_dir or not (self._os_done or self._os_offered()):
            return
        wanted = [rel for rel in sorted(self._assign) if self._os_wanted(rel)]
        if not self._os_done and not wanted:
            return
        got = self._os_audio()
        if got is None or self._is_running():
            self._os_later()
            return
        _svc, audio = got
        ready = self._os_offered()
        drop, jobs, unsure = {}, [], []
        plans = {rel: self._os_plan(rel) for rel in wanted} if ready else {}
        for rel, rec in list(self._os_done.items()):
            if rel in self._missing and self._own.get(rel, bool(self.video_own_sound_var.get())):
                continue                                    # its drive is away: what was made stays
            if rel in wanted and (not ready or (not plans[rel].why and self._os_key(rel, plans[rel]) in (rec["key"], ""))):
                continue
            for slot, path in rec["put"].items():
                drop[self._os_slot(slot) or slot] = path
            del self._os_done[rel]
        for rel in wanted if ready else ():
            if rel in self._os_done:
                continue
            plan = plans[rel]
            if plan.why:
                unsure.append((rel, plan.why))
                continue
            key = self._os_key(rel, plan)
            if not key or key in self._os_failed or self._os_busy.get(rel) == key:
                continue
            if self._os_noise.get(self._os_noise_key(self._assign[rel])) is False:
                continue
            if self._os_blocked(rel, plan, {a: p for a, p in audio.items() if a not in drop}):
                continue
            self._os_busy[rel] = key
            jobs.append(self._os_job(rel, key, plan))
        for rel in [r for r in self._os_busy if r not in wanted]:
            del self._os_busy[rel]
        if drop:
            self._os_put({}, drop)
            self._os_persist()
        if jobs:
            threading.Thread(target=self._os_work, args=(self._os_run, self._scan_dir, jobs), daemon=True,
                             name="clip-own-sound").start()
        self._os_say_unsure(unsure)
        if drop or jobs:
            self._os_show()

    def _os_blocked(self, rel, plan, audio):
        """"yours" / "taken" when the sound *plan* wants is replaced already, else ""."""
        for slot in plan.track:
            path = audio.get(slot)
            if path and not CT.is_ours(path, self._scan_dir):
                return "yours"
            for other, rec in self._os_done.items():
                if other != rel and slot in [self._os_slot(a) or a for a in rec["put"]]:
                    return "taken"
        return ""

    def _os_say_unsure(self, unsure):
        """With the box ticked: which clips keep the game's sound, said once."""
        new = [u for u in unsure if u not in self._os_said]
        if not new:
            return
        self._os_said.update(new)
        names = ", ".join(os.path.basename(rel) for rel, _w in new[:NAMED])
        if len(new) > NAMED:
            names += " and %d more" % (len(new) - NAMED)
        self.log("Replace Video: the game's own sound stays for %s. Its notes on the Video tab say why, and "
                 "let you choose the sound by hand." % names, "info")

    # -- making them -----------------------------------------------------------------------
    def _os_job(self, rel, key, plan):
        from ..core.video_slots import pristine_slot
        slot = pristine_slot(self._by_rel[rel], self._stock_path(rel))
        path = self._assign[rel]
        return {"rel": rel, "key": key, "src": path, "track": list(plan.track), "quiet": list(plan.quiet),
                "kept": [s.text for s in plan.kept], "spec": self._os_spec(rel, path),
                "noise": self._os_noise_key(path),
                "stock": float(getattr(getattr(slot, "info", None), "duration", 0) or 0)}

    def _os_work(self, run, project, jobs):
        from ..core.video import detect_video_info
        out, since = [], time.monotonic()
        for job in jobs:
            if run != self._os_run:
                return
            try:
                info = detect_video_info(job["src"])
                if info is None:
                    raise CT.TrackError("%s could not be read" % os.path.basename(job["src"]))
                job["noisy"] = bool(info.has_audio)
                if info.has_audio:
                    spec = CT.fit(job["spec"][0], job["spec"][1], float(info.duration or 0), job["stock"])
                    track = CT.track_path(project, job["src"], CT.signature(job["src"], spec))
                    CT.make_track(job["src"], track, spec)
                    job["put"] = {slot: track for slot in job["track"]}
                    for slot in job["quiet"]:
                        job["put"][slot] = CT.make_silence(
                            project, CT.wav_seconds(os.path.join(project, *slot.split("/"))))
            except CT.TrackError as e:
                job["error"] = str(e)
            except Exception as e:                          # noqa: BLE001 - one clip never stops the rest
                job["error"] = "its sound could not be read (%s)" % e
            out.append(job)
            if time.monotonic() - since > 1.0:
                self.ctx.loop.post(lambda got=out: self._os_apply(run, got))
                out, since = [], time.monotonic()
        self.ctx.loop.post(lambda: self._os_apply(run, out))

    def _os_apply(self, run, jobs):
        """The files are made: put them on the Audio tab, where they are still wanted."""
        if run != self._os_run:
            return
        got = self._os_audio()
        if got is None or self._is_running():               # not now: the next look finds the files made
            for job in jobs:
                self._os_busy.pop(job["rel"], None)
            self._os_later()
            return
        audio, put, said = dict(got[1]), {}, []
        for job in jobs:
            rel, key = job["rel"], job["key"]
            if self._os_busy.get(rel) != key:
                continue
            del self._os_busy[rel]
            if job.get("noisy") is not None and job["noise"]:
                self._os_noise[job["noise"]] = job["noisy"]
            if job.get("error"):
                self._os_failed[key] = job["error"]
                self.log("Replace Video: %s keeps the game's sound: %s." % (rel, job["error"]), "warning")
                continue
            plan = self._os_plan(rel) if self._os_wanted(rel) else None
            if not job.get("put") or plan is None or plan.why or self._os_key(rel, plan) != key \
                    or self._os_blocked(rel, plan, audio):
                continue
            mine = {slot: path for slot, path in job["put"].items()
                    if slot in job["track"] or not audio.get(slot) or CT.is_ours(audio[slot], self._scan_dir)}
            self._os_done[rel] = {"key": key, "put": mine, "kept": job["kept"]}
            put.update(mine)
            audio.update(mine)
            quiet = len([s for s in mine if s not in job["track"]])
            said.append("%s plays its own sound, in place of %s%s" % (
                os.path.basename(job["src"]), os.path.basename(job["track"][0]),
                "" if not quiet else " (and the clip's other sound is silent)" if quiet == 1
                else " (and the clip's %d other sounds are silent)" % quiet))
        if put:
            self._os_put(put, {})
            self._os_persist()
            for line in said[:NAMED]:
                self.log("Replace Video: %s." % line, "info")
            if len(said) > NAMED:
                self.log("Replace Video: %d more clips play their own sound. The Audio tab lists them."
                         % (len(said) - NAMED), "info")
        self._os_show()
        self._os_sync()                                     # a clip changed while its sound was made

    def _os_put(self, put, drop):
        """Put the files *put* on the Audio tab and take the files *drop* back off it, where they still are."""
        got = self._os_audio()
        if got is None:
            return
        svc, have = got
        drop = {rel: p for rel, p in drop.items() if _same(have.get(rel), p) and rel not in put}
        if svc is not None:
            svc.take_clip_sounds(put, drop)
            return
        from ..core import history_log, staged_changes, staged_originals
        data = staged_changes.load(self._scan_dir)
        picks = dict(data.get("audio") or {})
        for rel in drop:
            picks.pop(rel, None)
            staged_originals.revert(self._scan_dir, rel)
        picks.update(put)
        hist = history_log.diff_assignments("audio", data.get("audio"), picks)
        data["audio"] = picks
        staged_changes.save(self._scan_dir, data)
        history_log.record(self._scan_dir, [h for h in hist if h])

    def _os_show(self):
        if self._current:
            self._update_note(self._current)

    # -- the clip's notes ------------------------------------------------------------------
    def _os_hear(self, rel, path):
        """Whether *path* has a sound: True, False, or None until a look at the file says."""
        noise = self._os_noise_key(path)
        if noise is None:
            return None
        if noise not in self._os_noise:
            self._os_noise[noise] = None
            run = self._os_run

            def work():
                from ..core.video import detect_video_info
                try:
                    info = detect_video_info(path)
                except Exception:                           # noqa: BLE001
                    info = None

                def tell():
                    if run == self._os_run:
                        self._os_noise[noise] = bool(info and info.has_audio)
                        if self._current == rel:
                            self._update_note(rel)
                self.ctx.loop.post(tell)
            threading.Thread(target=work, daemon=True, name="clip-has-sound").start()
        return self._os_noise[noise]

    def _os_panel(self, rel):
        """``{text, use, back, choose, forget}`` for the notes of clip *rel* (each a button's words or
        ""), or None where nothing is to be said."""
        if not self._os_offered():
            return None
        plan = self._os_plan(rel)
        out = {"text": "", "use": "", "back": "", "forget": FORGET_BUTTON if rel in self._link else "",
               "choose": CHOOSE_BUTTON if plan.why or rel in self._link else ""}
        path = self._assign.get(rel)
        if path and self._os_hear(rel, path):
            got = self._os_audio()
            audio = got[1] if got is not None else {}
            rec = self._os_done.get(rel)
            if rel in self._os_busy:
                out["text"] = BUSY_TEXT
            elif rec and got is not None and self._os_in_place(rel, audio):
                out["text"] = USES_TEXT + (KEPT_TEXT % ", ".join(rec["kept"]) if rec["kept"] else "")
                out["back"] = BACK_BUTTON
            elif plan.why:
                others = plan.sound.others if plan.sound else []
                out["text"] = WHY_TEXT[plan.why] % (
                    ", ".join(others[:3]) + (" and %d more" % (len(others) - 3) if len(others) > 3 else "")
                ) if plan.why == "shared" else WHY_TEXT[plan.why]
            elif rec:
                out["text"], out["use"] = CHANGED_TEXT, USE_BUTTON
            else:
                why = self._os_blocked(rel, plan, audio)
                failed = self._os_failed.get(self._os_key(rel, plan))
                out["text"] = {"yours": YOURS_TEXT, "taken": TAKEN_TEXT}.get(why) or (
                    "Your clip's sound could not be used: %s." % failed if failed else HAS_TEXT)
                out["use"] = "" if why else USE_BUTTON
        return out if any(out.values()) else None

    def _os_chosen(self, rel):
        """The notes' line for the sound the user chose for *rel*, or None."""
        slot = self._os_slot(self._link[rel]) if rel in self._link else ""
        if not slot:
            return None
        name = os.path.basename(slot)
        return {"text": name, "how": HOW_CHOSEN, "tip": {"head": name, "lines": [slot]}, "rel": slot,
                "path": os.path.join(self._scan_dir, *slot.split("/"))}

    # -- what the page asks for ------------------------------------------------------------
    @rpc
    @undoable("Use my clips' own sound")
    def set_own_sound(self, value):
        """The box over the list."""
        self.video_own_sound_var.set(bool(value))
        self._os_failed = {}
        self._os_said = set()
        self._save_staged()
        self._os_show()
        return True

    @rpc
    @undoable("the own sound of %s")
    def own_sound(self, rel, on=True):
        """The button in a clip's notes."""
        if rel not in self._by_rel or not self._assign.get(rel):
            return False
        self._own[rel] = bool(on)
        self._os_failed = {}
        got = self._os_audio()
        if on and got is not None and rel in self._os_done and not self._os_in_place(rel, got[1]):
            rec = self._os_done.pop(rel)                    # changed on the Audio tab: put again
            self._os_put({}, {self._os_slot(a) or a: p for a, p in rec["put"].items()})
        self._save_staged()
        self._os_show()
        return True

    @rpc
    def choose_clip_sound(self, rel):
        """Name the game's sound that goes with clip *rel*: one of the project's audio files."""
        if rel not in self._by_rel or not self._os_offered():
            return False
        home = os.path.join(self._scan_dir, "audio")
        path = self.window.ask_open("clip_sound", "Choose the game's sound for %s" % os.path.basename(rel),
                                    filetypes=[("The game's sounds", "*.wav"), ("All files", "*.*")], initialdir=home)
        if not path:
            return False
        slot = self._os_slot("audio/" + os.path.basename(path)) if _same(os.path.dirname(path), home) else ""
        if not slot:
            from . import compat
            compat.messagebox.showwarning(
                "Choose its sound", "That file is not one of this game's sounds. Choose one from the project's "
                                    "audio folder:\n\n%s" % home)
            return False
        self._os_link(rel, slot)
        return True

    @rpc
    def forget_clip_sound(self, rel):
        """Drop the choice of :meth:`choose_clip_sound`."""
        if rel not in self._link:
            return False
        self._os_link(rel, None)
        return True

    @undoable("the sound of %s")
    def _os_link(self, rel, slot):
        if slot:
            self._link[rel] = slot
            if self._assign.get(rel):
                self._own[rel] = True                       # choosing it is asking for it
        else:
            self._link.pop(rel, None)
        self._save_staged()
        self._os_show()
