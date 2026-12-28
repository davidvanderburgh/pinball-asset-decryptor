"""PAD-444: the Video tab's "Played in": which of the game's modes plays each clip, the clips
the game never plays, a filter to list one mode's clips, and a ROW FOR EACH MODE of a clip two
modes share.

The reading is :mod:`..plugins.stern.clip_modes`' (the card's game program, read once per card
off the UI thread and cached on disk); this mixin is the tab's side.

A CLIP TWO MODES SHARE (Godzilla's battle vs Gigan and the Ghidorah and Gigan tag team play two
of the same clips) is listed once per mode. The first mode's row is the clip itself; each other
mode's row is a FOLLOWER: it plays the same clip ("Same clip as <mode>") until a replacement is
chosen for it. Choosing one makes the follower a clip of its own - the shared clip's file copied
to ``video/<clip>_<mode slug>.<ext>`` and recorded in ``.staged_changes.json`` (``own_clips``),
which Write turns into a new clip on the card and that mode alone plays. Clearing that
replacement makes it a follower again (the copy and its record go). A follower has no file of
its own until then: its row reads the shared clip's slot (the Original pane plays that clip).

A copy an earlier build put on the card, extracted again, is a real slot recognised by its name;
"Use the same clip as <mode> again" (row menu, and the callout) points its mode back at the
shared clip on the next Write (a ``state: "shared"`` record), and choosing a replacement for it
undoes that.

Store keys (namespace ``video``):
  modes        {ready, busy, note, list: [{id, label, n}], filter}; filter ids are mode classes,
               OTHER (code that is no one mode's) and UNPLAYED (nothing plays it)
  rows[i]      + modes (labels), pair (a row of a shared clip), follow (the lead mode's label: a
               follower), copy (a mode's own clip), unplayed, other
  preview      + modes: {rel, kind: lead|follow|copy|unplayed, text, back} or None
               + sounds: {rel, head, items: [{text, how, tip, rel, path}], more, maybe_head,
               maybe: [...], maybe_more, none, foot} or None - the sounds the game plays
               with the clip (:mod:`..plugins.stern.clip_sounds`), named by the extract's
               ``sound_requests.tsv`` and audio files; each item's ``rel`` is its Audio row
               (``open_sound`` shows it there) and ``path`` the file the page plays. A clip
               with no sure sound lists the ones that MAY be its (PAD-592); one the reading
               can't pair says why in ``none``, never nothing (PAD-627)
"""

import os
import shutil
import threading
from dataclasses import replace

from . import compat
from .clip_own_sound import CHOSEN_HEAD
from .tabs.base import rpc

#: the filter's two lists beside the modes
OTHER = "__other__"
UNPLAYED = "__unplayed__"
OTHER_LABEL = "Other parts of the game"
UNPLAYED_LABEL = "Not played by the game"

#: what the callout under the panes says (one place, for the tests)
LEAD_TEXT = "%s play this clip, so it has a row for each. This row is %s's. %s"
LEAD_ONE = ("%s's row below plays whatever this row plays until you choose a replacement "
            "in it.")
LEAD_MANY = ("The rows of %s below play whatever this row plays until you choose a "
             "replacement in them.")
FOLLOW_TEXT = ("%s plays the same clip as %s until you choose a replacement in this row. Then "
               "only %s plays your clip: the card gets it as a new clip of its own on an image "
               "build (a direct SD write leaves it out).")
COPY_TEXT = ("%s has a clip of its own: only it plays this replacement (the card gets it as a "
             "new clip on an image build). Clear the replacement and it plays the same clip as "
             "%s again.")
CARD_COPY_TEXT = ("%s plays a clip of its own that an earlier build gave it; %s plays %s.")
BACK_TEXT = ("%s plays the same clip as %s again after the next Write. Choose a replacement in "
             "this row to keep a clip of its own.")
#: PAD-1989: a moment of a mode (the Planet X Hurry Up jackpot) that plays one of a mode's
#: clips: its row under that clip, and its own clip once it has one
MOMENT_FOLLOW_TEXT = ("%s, %s, plays %s. Choose a replacement in this row and it plays your "
                      "clip every time instead. The card gets it as a new clip on an image build "
                      "(a direct SD write leaves it out).")
MOMENT_COPY_TEXT = ("%s, %s, plays this clip every time. The card gets it as a new clip on an "
                    "image build. Clear the replacement and it plays %s again.")
MOMENT_CARD_TEXT = ("%s, %s, plays this clip, which an earlier build gave it. Without it, it "
                    "plays %s.")
MOMENT_BACK_TEXT = ("%s plays %s again after the next Write. Choose a replacement in this row "
                    "to keep a clip of its own.")
MOMENT_BACK_BUTTON = "Go back to the random jackpot clips…"
UNPLAYED_TEXT = ("The game never plays this clip: nothing in its program asks for it by name, "
                 "so a replacement here changes nothing on the machine.")
#: the callout's sounds part: the kinds of :mod:`..plugins.stern.clip_sounds` pairing the
#: emulator proved (record 38 of 38, next 16 of 18, name 94 of 106), each in words
SOUNDS_HEAD = "Sounds the game plays with this clip (read from its program):"
SOUNDS_MAX = 8
NO_FILE_TEXT = "a sound this project has no file for (number %d)"
SOUNDS_HOW = {"record": "kept with the clip", "next": "asked for right after it",
              "name": "named after it"}
#: PAD-1190: a clip's song where the game's program is not read (JJP)
SONG_HEAD = "The song that goes with this clip (a sound named after it, about as long):"
SONG_FOOT = ("Matched by the files' names and lengths. Tick \"Play it with the clip\" to hear "
             "it while either player plays.")
SONGS_MAX = 3
#: PAD-1266 (Ben): the song note is one row - this label, the song, the "Play it with the clip" box -
#: and SONG_HEAD / SONG_FOOT are the label's tooltip instead of two lines of their own
SONG_LABEL = "Song:"
SOUNDS_FOOT = ("Extract the card again to see which sound files these are: the extract writes "
               "sound_requests.tsv.")
#: PAD-827: the callout's part for what the emulator saw the game do with the clip
SEEN_HEAD = "Seen in the emulator (Emulate tab runs of this project):"
#: PAD-827: the callout's part for what the game program says about how the clip is played
PROG_HEAD = "From the game program:"
#: PAD-592: a clip with none of those - the sounds that MAY be its, each kind in words
MAYBE_HEAD = "No sound is sure for this clip. These may be its:"
MAYBE_MAX = 12
MAYBE_HOW = {"function": "asked for in the same part of the program",
             "names": "named like it", "part": "named like part of its name"}
NONE_TEXT = ("No sound found for this clip in the game's program. It may have none (a loop or a "
             "backdrop), or the game picks its sound in a way the program does not show.")
#: PAD-627: the clips no bank names, each in words (a callout always says why it lists no sound)
SCENE_TEXT = ("This clip belongs to a scene that plays it on its own, so the game's program "
              "never asks for it by name and does not say which sound goes with it.")
UNKNOWN_TEXT = ("This clip is not one the app found in the card's clip banks, so it can't tell "
                "which sound goes with it.")
UNREAD_TEXT = "The sounds that go with the clips were not read: %s."
#: a sound's link and play button (the page's words, here for the tests)
OPEN_TIP = "Show this sound on the Audio tab"
#: PAD-624: the toolbar's one line when the card gives the tab nothing to show (the card is not
#: on this PC, can't be read, or names no mode), and its tooltip's lines
WHY_GONE = "Played in and clip sounds: the project's card is not on this PC"
WHY_GONE_TIP = ("The card image this project was extracted from is not on this PC, so the app "
                "can't read which part of the game plays each clip, or the sounds it plays with "
                "them. Put the card back where it was, or extract it again.")
WHY_UNREAD = "Played in and clip sounds: the card could not be read"
WHY_NO_MODES = "Played in: not shown for this game"
WHY_NO_MODES_TIP = ("The app can't tell which part of this game plays each clip from its "
                    "program, so the Played in column is not shown.")
WHY_SOUNDS_OK = "The sounds the game plays with a clip are shown under it."
WHY_SOUNDS_NONE = "The sounds the game plays with its clips can't be read from it either."


def _sentence(text):
    text = (text or "").strip()
    return (text[:1].upper() + text[1:] + ("" if text.endswith(".") else ".")) if text else ""


def _and(words):
    words = list(words)
    if len(words) <= 1:
        return "".join(words)
    return ", ".join(words[:-1]) + " and " + words[-1]


class ModesMixin:
    """Mixed into :class:`.tabs.video.VideoTab`."""

    def _m_init(self):
        self._m_clips = None          # clip_modes.CardClips of the project's card
        self._m_key = None            # (project, card, its size and time) it was read for
        self._m_run = 0
        self._m_filter = ""           # a mode class, OTHER, UNPLAYED, or "" for every clip
        self._m_clear_state()
        self.set(modes={"ready": False, "busy": False, "note": "", "list": [], "filter": "",
                        "why": None})

    def _m_clear_state(self):
        self._m_modes = {}            # rel -> [mode class] the row stands for
        self._m_lead = {}             # rel of a shared clip -> [follower mode classes]
        self._m_follow = {}           # rel -> the mode whose clip it plays (a follower)
        self._m_virtual = {}          # follower rel with no file yet -> its record-to-be
        self._m_copy = {}             # rel -> the record of a mode's own clip
        self._m_unplayed = set()
        self._m_other = set()
        self._m_of = {}               # follower / copy rel -> the shared clip's rel
        self._m_sr = None             # clip_sounds.SoundReading of the card, read once
        self._m_names = None          # (sound_requests.tsv rows, {idx: audio file}, {name: audio
        #                               file}) of the project

    def _m_reset(self):
        self._m_run += 1
        self._m_clips = None
        self._m_key = None
        self._s_cache = None          # PAD-1190: clip songs of the project
        self._m_filter = ""
        self._m_drop_virtual()
        self._m_clear_state()
        self.set(modes={"ready": False, "busy": False, "note": "", "list": [], "filter": "",
                        "why": None})

    # -- reading the card ------------------------------------------------------------------
    def _m_card(self, project):
        try:
            from ..plugins.stern import mode_project as MP
            card = MP.project_card(project)
        except Exception:                                   # noqa: BLE001
            card = None
        return getattr(card, "image", "") or ""

    def _m_kick(self, project):
        """After a scan: read which mode plays each clip, once per card (Stern only)."""
        # (a game program's mode clips: a Spike 2 card's 32-bit program, and PAD-2000 a
        # Spike 3 card's 64-bit one, read off its games partition)
        caps = getattr(getattr(self, "mfr", None), "capabilities", None)
        # parity: which game mode plays a clip is read from a Spike 2 or Spike 3 game program; no other has a reader
        if (self._mfr_key() != "stern" or not project
                or not getattr(caps, "modes", False)):
            self._m_reset()
            return
        card = self._m_card(project)
        try:
            st = os.stat(card) if card else None
        except OSError:
            st = None
        key = (os.path.normcase(project), card, st.st_size if st else 0,
               int(st.st_mtime) if st else 0)
        if key == self._m_key and self._m_clips is not None:
            self._m_publish()
            return
        self._m_run += 1
        run = self._m_run
        self._m_key = key
        cur = dict(self.get("modes") or {})
        cur.update(busy=True, ready=False)
        self.set(modes=cur)

        def _work():
            from ..plugins.stern import clip_modes as CM
            try:
                got = CM.read_card(card, CM.manifest_rows(project),
                                   cancel=lambda: self._m_run != run)
            except Exception as e:                          # noqa: BLE001 - never break the tab
                got = CM.CardClips(card=card, note="the card could not be read (%s)" % e)

            def _apply():
                if self._m_run != run:
                    return
                self._m_clips = got
                self._m_publish()
                self._refresh_list()
                if self._current:
                    self._update_note()
            self.ctx.loop.post(_apply)

        threading.Thread(target=_work, daemon=True, name="video-modes").start()

    def _m_records(self):
        from ..plugins.stern import clip_modes as CM
        return CM.records(self._scan_dir) if self._scan_dir else []

    def _m_label(self, mode):
        clips = self._m_clips
        if clips is not None:
            return clips.reading.label(mode)
        from ..plugins.stern import clip_modes as CM
        return CM.mode_label(mode)

    def _m_sorted(self, modes):
        return sorted(set(modes), key=lambda m: (self._m_label(m).lower(), m))

    def _m_publish(self):
        self._m_publish_modes()
        self._os_uses = None                                # PAD-2661
        self.set(own_offer=self._os_offered())
        self._os_sync()

    def _m_publish_modes(self):
        """Each row's modes - the project's copies counted as they will be on the card after
        the next Write - the followers of each shared clip, and the toolbar's list."""
        from ..plugins.stern import clip_modes as CM
        clips = self._m_clips
        self._m_drop_virtual()
        self._m_clear_state()
        if clips is None:
            return
        reading = clips.reading
        real = set(s.rel_path for s in self._slots)
        by_name = {n: rel for rel, n in clips.name_of.items()}
        for rel, name in clips.name_of.items():
            ms = reading.modes_of(name)
            if ms:
                self._m_modes[rel] = list(ms)
            if reading.elsewhere(name):
                self._m_other.add(rel)
        self._m_unplayed = {by_name[n] for n in clips.unplayed if n in by_name}
        recs = self._m_records()
        named = {r["name"] for r in recs}
        self._m_moments(clips, by_name, named)
        for rel, name in clips.name_of.items():
            # a copy an earlier build put on the card, extracted again: still a copy
            got = None if name in named else CM.copy_of(name, by_name, reading.labels)
            if got and got[1] in self._m_modes.get(rel, ()):
                self._m_copy[rel] = {"name": name, "clip": got[0], "mode": got[1], "rel": rel,
                                     "of": by_name.get(got[0], ""), "state": "own"}
        back = {}                                   # (shared rel, mode) -> on-card copy rel
        for rec in recs:
            of = rec.get("of") or by_name.get(rec["clip"])
            mine = rec.get("rel") or by_name.get(rec["name"])
            if rec.get("state") == "shared":
                if of:
                    self._m_modes[of] = self._m_sorted(self._m_modes.get(of, []) + [rec["mode"]])
                if mine:
                    self._m_modes[mine] = [rec["mode"]]
                    self._m_unplayed.discard(mine)
                    back[(of, rec["mode"])] = mine
                continue
            if of in self._m_modes:
                self._m_modes[of] = [m for m in self._m_modes[of] if m != rec["mode"]]
            if mine:
                self._m_modes[mine] = [rec["mode"]]
                self._m_copy[mine] = rec
        for rel, rec in self._m_copy.items():
            self._m_of[rel] = rec.get("of") or by_name.get(rec["clip"], "")
        # a shared clip: its first mode's row is the clip, every other mode follows it
        taken = set(clips.bank_of) | named
        for rel in sorted(self._m_modes):
            ms = self._m_sorted(self._m_modes[rel])
            if len(ms) < 2 or rel in self._m_copy or rel not in real or not clips.own_clips:
                continue
            # the first mode leads; a mode the project pointed back here from a clip of its
            # own on the card follows, in that clip's row
            lead = ([m for m in ms if (rel, m) not in back and not CM.is_moment(m)]
                    or ms)[0]
            ms = [lead] + [m for m in ms if m != lead]
            self._m_modes[rel] = [lead]
            self._m_lead[rel] = ms[1:]
            clip = clips.name_of.get(rel)
            for mode in ms[1:]:
                mine = back.get((rel, mode))
                if mine is None:
                    name = CM.own_name(clip, mode, taken)
                    taken.add(name)
                    mine = "%s/%s%s" % (os.path.dirname(rel) or "video", name,
                                        os.path.splitext(rel)[1])
                    if mine in real:            # its file is in the folder already
                        continue
                    self._m_virtual[mine] = {"name": name, "clip": clip, "mode": mode,
                                             "rel": mine, "of": rel, "state": "own"}
                self._m_follow[mine] = ms[0]
                self._m_modes[mine] = [mode]
                self._m_of[mine] = rel
        self._m_sync_virtual()
        counts = {}
        for rel, ms in self._m_modes.items():
            if rel in self._by_rel:
                for m in ms:
                    counts[m] = counts.get(m, 0) + 1
        modes = sorted(counts, key=lambda m: (reading.label(m).lower(), m))
        extra = []
        n_other = sum(1 for r in self._m_other if r in real and not self._m_modes.get(r))
        n_un = sum(1 for r in self._m_unplayed if r in real)
        if n_other:
            extra.append({"id": OTHER, "label": OTHER_LABEL, "n": n_other})
        if n_un:
            extra.append({"id": UNPLAYED, "label": UNPLAYED_LABEL, "n": n_un})
        ids = set(counts) | {e["id"] for e in extra}
        if self._m_filter and self._m_filter not in ids:
            self._m_filter = ""
        note = clips.note or ("" if modes else "no clip of this card is one of its modes'")
        self.set(modes={"ready": True, "busy": False, "note": note,
                        "list": [{"id": m, "label": reading.label(m), "n": counts[m]}
                                 for m in modes] + extra,
                        "filter": self._m_filter, "why": self._m_why(clips, modes or extra)})

    def _m_moments(self, clips, by_name, named):
        """PAD-1989: each moment of the card's program joins its shared clip's row (so it gets a
        row of its own under it), or, when a build gave it its own clip, is that clip's."""
        from ..plugins.stern import clip_modes as CM
        for mode, m in (getattr(clips, "moments", None) or {}).items():
            of = by_name.get(m.get("clip") or "")
            if not of:
                continue
            mine = by_name.get(m.get("own") or "")
            if mine and m["own"] not in named:
                self._m_modes[mine] = [mode]
                self._m_unplayed.discard(mine)
                self._m_other.discard(mine)
                self._m_copy[mine] = {"name": m["own"], "clip": m["clip"], "mode": mode,
                                      "rel": mine, "of": of, "state": "own"}
            elif not mine:
                self._m_modes[of] = self._m_sorted(self._m_modes.get(of, []) + [mode])

    def _m_moment_words(self, mode):
        """``(label, when, what it plays without its own clip)`` of a moment, or None."""
        from ..plugins.stern import clip_moments as MO
        spec = MO.moment_spec(mode)
        return (spec["label"], spec["what"], spec["shared"]) if spec else None

    def _m_why(self, clips, listed):
        """PAD-624: ``{line, tip}`` for the toolbar when the card gives the tab nothing (no Played
        in column, maybe no sounds either), so the page says why instead of showing nothing;
        None when it lists something."""
        if listed:
            return None
        if not clips.game:
            gone = not clips.card or not os.path.isfile(clips.card)
            return {"line": WHY_GONE if gone else WHY_UNREAD,
                    "tip": {"head": WHY_GONE if gone else WHY_UNREAD,
                            "lines": [WHY_GONE_TIP] if gone else
                            [_sentence(clips.note or "the card could not be read")]}}
        sounds = clips.sound_reading
        return {"line": WHY_NO_MODES,
                "tip": {"head": WHY_NO_MODES,
                        "lines": [WHY_NO_MODES_TIP,
                                  WHY_SOUNDS_OK if sounds.pairs else WHY_SOUNDS_NONE]}}

    # -- the followers' rows ---------------------------------------------------------------
    def _m_drop_virtual(self):
        for rel in list(getattr(self, "_m_virtual", {}) or {}):
            slot = self._by_rel.get(rel)
            if slot is not None and getattr(slot, "_pad_virtual", False):
                del self._by_rel[rel]

    def _m_sync_virtual(self):
        """A follower with no file yet reads its shared clip's slot (the metadata the probe
        filled in since included)."""
        for rel, rec in self._m_virtual.items():
            orig = self._by_rel.get(rec["of"])
            if orig is None or getattr(orig, "_pad_virtual", False):
                continue
            slot = replace(orig, rel_path=rel)
            slot._pad_virtual = True
            self._by_rel[rel] = slot

    def _m_slots(self):
        """The list's slots: the scanned ones and each follower that has no file yet."""
        self._m_sync_virtual()
        return list(self._slots) + [self._by_rel[r] for r in self._m_virtual
                                    if r in self._by_rel]

    def _m_meta(self, rel):
        """The shared clip *rel* was probed: its followers' rows show the same."""
        for vrel, rec in self._m_virtual.items():
            if rec["of"] == rel:
                self._m_sync_virtual()
                i = self._index.get(vrel)
                if i is not None:
                    self._put_row(i, self._row(self._by_rel[vrel]))

    def _m_real(self, rels):
        """*rels* less the followers that have no file (no pick can be made for those)."""
        return [r for r in rels if r not in self._m_virtual]

    def _m_sort_key(self, rel):
        """PAD-1524: the Played in sort: rows naming modes first, by what the cell says, then
        "Other parts of the game", then "Not played", then the rows with nothing in the cell
        (at the bottom going A-Z, at the top going Z-A). The file name breaks ties (the
        caller sorts by it first, so the ties keep that order both ways)."""
        ms = self._m_modes.get(rel) or []
        if ms:
            return (0, ", ".join(self._m_label(m) for m in ms).lower())
        if rel in self._m_other:
            return (1, "")
        if rel in self._m_unplayed:
            return (2, "")
        return (3, "")

    def _m_row(self, rel):
        """The row's Played in cells (they override the slot's own where a follower shows
        its shared clip's name and the clip it follows)."""
        ms = self._m_modes.get(rel) or []
        out = {"modes": [self._m_label(m) for m in ms],
               "pair": bool(rel in self._m_lead or rel in self._m_follow or rel in self._m_copy),
               "follow": "", "copy": bool(rel in self._m_copy),
               "unplayed": rel in self._m_unplayed and not ms,
               "other": rel in self._m_other and not ms}
        of = self._m_of.get(rel)
        if of:
            out["name"] = os.path.basename(of)
        lead = self._m_follow.get(rel)
        if lead and not self._assign.get(rel):
            out["follow"] = self._m_label(lead)
            words = self._m_moment_words(ms[0]) if ms else None
            out["rep"] = (words[2][:1].upper() + words[2][1:] if words
                          else "Same clip as %s" % self._m_label(lead))
            out["rep_cls"] = "follow"
        out.update(self._m_seen_row(rel))
        return out

    # -- PAD-827: what the emulator saw the game do with each clip -----------------------------
    def _m_seen_all(self):
        """``{rel: record}`` of :func:`..plugins.stern.clip_seen.load`, read again when the
        project's file changed."""
        from ..plugins.stern import clip_seen
        folder = self._assets_path()
        path = clip_seen.seen_path(folder) if folder else ""
        try:
            m = os.path.getmtime(path) if path else None
        except OSError:
            m = None
        if getattr(self, "_m_seen_key", None) != (path, m):
            self._m_seen_key = (path, m)
            self._m_seen = clip_seen.load(folder) if m else {}
        return self._m_seen

    def _m_seen_parts(self, rel):
        """``(emulator cell, emulator lines, program cell, program lines)`` for *rel*: what the
        project's Emulate runs saw (:mod:`..plugins.stern.clip_seen`) and what the card's game
        program says (:mod:`..plugins.stern.clip_static`, read with the modes). A follower with
        no file of its own has neither."""
        from ..plugins.stern import clip_seen, clip_static
        if rel in self._m_virtual:
            return "", [], "", []
        c = self._m_seen_all().get(rel)
        clips = self._m_clips
        name = (clips.name_of or {}).get(rel) if clips is not None else None
        fact = (clips.static or {}).get(name) if name else None
        pcell, plines = clip_static.words(name, fact)
        return clip_seen.cell(c), clip_seen.lines(c), pcell, plines

    def _m_seen_row(self, rel):
        """The row's When it plays cell (the emulator's words, then the program's) and its
        tooltip lines ("" / [] for a clip neither says anything about)."""
        ecell, elines, pcell, plines = self._m_seen_parts(rel)
        tip = list(elines)
        if plines:
            tip += ([PROG_HEAD] if elines else []) + plines
        return {"seen": " · ".join(x for x in (ecell, pcell) if x), "seen_tip": tip,
                "seen_head": "Seen in the emulator" if elines else "From the game program"}

    def _m_seen_preview(self, rel):
        """The callout's When it plays part for the row on show, or None: every switch the
        emulator saw before the clip, in full (the cell keeps to the commonest), then what the
        game program says."""
        if not rel:
            return None
        _e, elines, _p, plines = self._m_seen_parts(rel)
        if not (elines or plines):
            return None
        return {"rel": rel, "head": SEEN_HEAD if elines else "", "lines": elines,
                "prog_head": PROG_HEAD if plines else "", "prog_lines": plines}

    def _m_seen_changed(self):
        """Whether the record changed since the rows were made (the tab shows again after a
        run): the caller repaints them."""
        before = getattr(self, "_m_seen_key", None)
        self._m_seen_all()
        return before is not None and before != self._m_seen_key

    def _m_seen_any(self):
        return bool(self._m_seen_all())

    def _m_keep(self, rel):
        """Whether the mode filter keeps *rel* in the list."""
        f = self._m_filter
        if not f:
            return True
        ms = self._m_modes.get(rel) or ()
        if f == OTHER:
            return rel in self._m_other and not ms
        if f == UNPLAYED:
            return rel in self._m_unplayed and not ms
        return f in ms

    def _m_unused(self, rel):
        """PAD-1532: *rel* is a clip the game never plays (Played in: Not played)."""
        return rel in self._m_unplayed and not self._m_modes.get(rel)

    def _m_hiding_unused(self):
        """PAD-1532: "Show unused" is unticked and leaves the unplayed clips out. Picking "Not
        played by the game" in the mode filter shows them all the same (it asks for them)."""
        return bool(self.video_hide_unused_var.get()) and self._m_filter != UNPLAYED

    def _m_follow_text(self, rel):
        """The Replacement pane's words on a follower with no replacement, or None."""
        lead = self._m_follow.get(rel)
        if not lead or self._assign.get(rel):
            return None
        ms = self._m_modes.get(rel) or []
        words = self._m_moment_words(ms[0]) if ms else None
        if words:
            return "%s until you choose one for this row" % words[2]
        return "same clip as %s until you choose one for this row" % self._m_label(lead)

    def _m_preview(self, rel):
        """The callout's Played in part for the row on show, or None."""
        if not rel or self._m_clips is None:
            return None
        ms = self._m_modes.get(rel) or []
        if rel in self._m_lead:
            mine = self._m_label(ms[0]) if ms else ""
            others = [self._m_label(m) for m in self._m_lead[rel]]
            tail = LEAD_ONE % others[0] if len(others) == 1 else LEAD_MANY % _and(others)
            return {"rel": rel, "kind": "lead", "back": "",
                    "text": LEAD_TEXT % (_and([mine] + others), mine, tail)}
        lead = self._m_follow.get(rel)
        words = self._m_moment_words(ms[0]) if ms else None
        if lead and not self._assign.get(rel) and words:
            if rel in self._m_virtual:
                return {"rel": rel, "kind": "follow", "back": "",
                        "text": MOMENT_FOLLOW_TEXT % words}
            return {"rel": rel, "kind": "follow", "back": "",
                    "text": MOMENT_BACK_TEXT % (words[0], words[2])}
        if lead and not self._assign.get(rel):
            label = self._m_label(ms[0]) if ms else ""
            if rel in self._m_virtual:
                return {"rel": rel, "kind": "follow", "back": "",
                        "text": FOLLOW_TEXT % (label, self._m_label(lead), label)}
            return {"rel": rel, "kind": "follow", "back": "",
                    "text": BACK_TEXT % (label, self._m_label(lead))}
        copy = self._m_copy.get(rel)
        words = self._m_moment_words(copy["mode"]) if copy is not None else None
        if words:
            on_card = rel in ((self._m_clips.name_of or {}))
            return {"rel": rel, "kind": "copy", "back": words[2] if on_card else "",
                    "back_label": MOMENT_BACK_BUTTON if on_card else "",
                    "text": (MOMENT_CARD_TEXT if on_card else MOMENT_COPY_TEXT) % words}
        if copy is not None:
            label = self._m_label(copy["mode"])
            of = self._m_of.get(rel) or ""
            others = [self._m_label(m) for m in self._m_modes.get(of, ()) if m != copy["mode"]]
            on_card = rel in ((self._m_clips.name_of or {}))
            if on_card:
                return {"rel": rel, "kind": "copy", "back": _and(others) or "",
                        "text": CARD_COPY_TEXT % (label, _and(others) or "every other mode",
                                                  copy["clip"])}
            return {"rel": rel, "kind": "copy", "back": "",
                    "text": COPY_TEXT % (label, _and(others) or "the other modes")}
        if rel in self._m_unplayed and not ms:
            return {"rel": rel, "kind": "unplayed", "back": "", "text": UNPLAYED_TEXT}
        return None

    # -- the sounds the game plays with a clip -----------------------------------------------
    def _m_sound_reading(self):
        if self._m_sr is None and self._m_clips is not None:
            self._m_sr = self._m_clips.sound_reading
        return self._m_sr

    def _m_sound_names(self):
        """``(sound_requests.tsv rows, {idx: "audio/<file>"}, {Sound Test name: "audio/<file>"})``
        of the project, read once."""
        if self._m_names is None:
            from ..plugins.stern import clip_sounds as CS
            project = self._scan_dir or ""
            audio = CS.audio_files(project)
            self._m_names = (CS.read_requests(project), audio, CS.audio_names(audio))
        return self._m_names

    def _m_name(self, rel):
        """The name the game's program has for clip *rel*, or None. A clip a second bank holds too
        plays as its name does (PAD-627)."""
        clips = self._m_clips
        if clips is None:
            return None
        names = clips.name_of
        return (names.get(rel) or names.get(self._m_of.get(rel) or "")
                or (clips.twin_of or {}).get(rel))

    def _m_sound_words(self, snd):
        """``(text, tip, files)`` for one of a clip's sounds: its audio file where the extract
        mapped its request (or, before it did, the one file named after its Sound Test name),
        else its Sound Test name, else its request number."""
        from ..plugins.stern import clip_sounds as CS
        req, audio, by_name = self._m_sound_names()
        r = snd["request"]
        row = req.get(r) or {}
        files = [audio[i] for i in row.get("idx", ()) if i in audio]
        name = snd["name"] or row.get("name", "")
        if not files and name and CS.name_key(name) in by_name:
            files = [by_name[CS.name_key(name)]]
        if files:
            text = os.path.basename(files[0])
            if len(files) > 1:
                text += " (+%d)" % (len(files) - 1)
        else:
            text = name or (NO_FILE_TEXT % r if req else "sound request %d" % r)
        lines = ["Sound request %d" % r]
        if name:
            lines.append("Sound Test: %s" % name)
        lines += [os.path.basename(f) for f in files]
        if not files and row.get("idx"):
            lines.append("idx " + ", ".join("%04d" % i for i in row["idx"]))
        return text, {"head": text, "lines": lines}, files

    def _m_sound_item(self, snd, how):
        text, tip, files = self._m_sound_words(snd)
        rel = files[0] if files else ""
        path = os.path.join(self._scan_dir, *rel.split("/")) if rel and self._scan_dir else ""
        return {"text": text, "how": how, "tip": tip, "rel": rel, "path": path}

    def _m_sounds(self, rel):
        """The callout's sounds part for the row on show, or None."""
        clips = self._m_clips
        # parity: dispatch, other makers play songs, Stern plays mode sounds
        if rel and self._mfr_key() != "stern":
            return self._s_songs(rel)          # PAD-1190
        if not rel or clips is None:
            return None
        out = {"rel": rel, "head": SOUNDS_HEAD, "items": [], "more": "", "maybe_head": "",
               "maybe": [], "maybe_more": "", "none": "", "foot": ""}
        if not clips.sounds:
            out.update(head="", none=UNREAD_TEXT % (clips.note or "the card was not read"))
            return out
        reading = self._m_sound_reading()
        name = self._m_name(rel)
        out["own"] = self._os_panel(rel)                    # PAD-2661
        chosen = self._os_chosen(rel)
        if chosen:
            out.update(head=CHOSEN_HEAD, items=[chosen])
            return out
        if not name:
            out.update(head="", none=SCENE_TEXT if rel in (clips.scene_of or {})
                       else UNKNOWN_TEXT)
            return out
        sounds = reading.sounds_of(name)
        if not sounds:
            if reading.note and not reading.pairs and rel not in self._m_unplayed:
                out["foot"] = "None found: %s." % reading.note
                return out
            if rel in self._m_unplayed and not out["own"]:
                return None
            out.update(head="", none="" if rel in self._m_unplayed else NONE_TEXT)
            return out
        # "function" (a call elsewhere in the code naming the clip) was right 6 times in 28:
        # with nothing surer it is one that MAY be the clip's (PAD-592)
        shown = [snd for snd in sounds if snd["how"] in SOUNDS_HOW]
        maybe = [] if shown else [snd for snd in sounds if snd["how"] in MAYBE_HOW]
        out["items"] = [self._m_sound_item(snd, SOUNDS_HOW[snd["how"]])
                        for snd in shown[:SOUNDS_MAX]]
        out["maybe"] = [self._m_sound_item(snd, MAYBE_HOW[snd["how"]])
                        for snd in maybe[:MAYBE_MAX]]
        more = len(shown) - SOUNDS_MAX
        out["more"] = "And %d more." % more if more > 0 else ""
        more = len(maybe) - MAYBE_MAX
        out["maybe_more"] = "And %d more." % more if more > 0 else ""
        if not shown:
            out["head"] = ""
            out["maybe_head"] = MAYBE_HEAD if maybe else ""
            out["none"] = "" if maybe else NONE_TEXT
        if rel in self._m_unplayed and not shown and not maybe:
            return None
        if any(not it["rel"] for it in out["items"] + out["maybe"]) and not self._m_sound_names()[0]:
            out["foot"] = SOUNDS_FOOT
        return out

    # -- PAD-1190: the song a long clip plays with, where no program is read ---------------
    def _s_songs(self, rel):
        """The callout's sounds part for a clip of a maker whose program is not read (JJP):
        the long sound named after it and about as long, or None. Measured on a worker the
        first time; the callout comes up when it is."""
        from ..core import clip_songs as CS
        slot = self._by_rel.get(rel)
        secs = float(getattr(getattr(slot, "info", None), "duration", 0) or 0)
        if secs < CS.MIN_SECONDS or not self._scan_dir:
            return None
        cache = getattr(self, "_s_cache", None)
        if cache is None or cache.get("") != self._scan_dir:
            cache = self._s_cache = {"": self._scan_dir}
        key = (rel, round(secs, 2))
        if key not in cache:
            cache[key] = None
            project = self._scan_dir

            def _work():
                try:
                    if "audio" not in cache:
                        cache["audio"] = CS.audio_files(project)
                    got = CS.songs_for(project, rel, secs, audio=cache["audio"])
                except Exception:                           # noqa: BLE001 - never break the tab
                    got = []

                def _apply():
                    if getattr(self, "_s_cache", None) is not cache:
                        return
                    cache[key] = got
                    if self._current == rel:
                        self._update_note(rel)
                self.ctx.loop.post(_apply)
            threading.Thread(target=_work, daemon=True, name="video-songs").start()
        got = cache.get(key)
        if not got:
            return None
        items = []
        for srel, ssecs in got[:SONGS_MAX]:
            name = os.path.basename(srel)
            items.append({"text": name, "how": CS.how_words(secs, ssecs),
                          "tip": {"head": name, "lines": [srel, "Length %s (the clip: %s)"
                                                          % (CS.clock(ssecs), CS.clock(secs))]},
                          "rel": srel, "path": os.path.join(self._scan_dir, *srel.split("/")),
                          "sync": True})
        return {"rel": rel, "head": SONG_LABEL, "head_tip": {"head": SONG_HEAD, "lines": [SONG_FOOT]},
                "items": items, "more": "", "maybe_head": "", "maybe": [], "maybe_more": "",
                "none": "", "foot": "", "sync": True, "inline": True}

    @rpc
    def open_sound(self, rel):
        """PAD-592: a clip sound's link - its row on the Audio tab."""
        fn = getattr(self.window, "reveal_audio_slot", None)
        return bool(fn and rel and fn(str(rel)))

    # -- the filter ------------------------------------------------------------------------
    @rpc
    def set_mode_filter(self, mode):
        self._m_filter = str(mode or "")
        cur = dict(self.get("modes") or {})
        cur["filter"] = self._m_filter
        self.set(modes=cur)
        self._refresh_list()
        return True

    # -- a follower gets a clip of its own, and gives it back --------------------------------
    def _m_materialize(self, rel):
        """A replacement was chosen for the follower *rel*: make its clip its own (the shared
        clip's file copied under its own name, and the record Write reads). A copy the card
        already has that the project had pointed back at the shared clip keeps its file and
        only loses that record. Returns whether *rel* is now a clip of its own."""
        from ..plugins.stern import clip_modes as CM
        project = self._scan_dir
        recs = self._m_records()
        rec = self._m_virtual.get(rel)
        if rec is None:
            if rel not in self._m_follow:
                return True
            # an on-card copy pointed back: keep it
            CM.save_records(project, [r for r in recs if not (
                r.get("state") == "shared" and (r.get("rel") == rel))])
            self._m_history("video  %s plays its own clip %s again"
                            % (self._m_label(self._m_modes[rel][0]), os.path.basename(rel)))
            return True
        src = os.path.join(project, *rec["of"].split("/"))
        dst = os.path.join(project, *rel.split("/"))
        label = self._m_label(rec["mode"])
        if os.path.exists(dst):
            compat.messagebox.showerror(
                "A clip of its own for %s" % label,
                "%s is already in the project folder, so %s's own clip can't be made under "
                "that name. Move it out of the video folder and try again." % (rel, label))
            return False
        try:
            shutil.copy2(src, dst)
        except OSError as e:
            compat.messagebox.showerror("A clip of its own for %s" % label,
                                        "%s's own clip could not be made: %s" % (label, e))
            return False
        recs = [r for r in recs if not (r["clip"] == rec["clip"] and r["mode"] == rec["mode"])]
        recs.append(dict(rec))
        CM.save_records(project, recs)
        # the row is a slot with a file of its own now, not its shared clip's
        slot = replace(self._by_rel[rel], rel_path=rel, abs_path=dst,
                       size=os.path.getsize(dst))
        self._by_rel[rel] = slot
        self._slots.append(slot)
        self._slots.sort(key=lambda s: s.rel_path.lower())
        del self._m_virtual[rel]
        self._m_copy[rel] = dict(rec)
        self._ff_inherit(rel, rec)
        self._m_history("video  %s gets a clip of its own (%s) instead of %s"
                        % (label, rec["name"], rec["clip"]))
        self.log("%s gets a clip of its own (%s) instead of sharing %s: the next image build "
                 "puts it on the card as a new clip." % (label, rec["name"], rec["clip"]),
                 "info")
        return True

    def _m_after_clear(self, rels):
        """Replacements were cleared: a mode's own clip that only this project made follows
        its shared clip again (its file and record go)."""
        from ..plugins.stern import clip_modes as CM
        project = self._scan_dir
        on_card = (self._m_clips.name_of if self._m_clips else {}) or {}
        gone = [r for r in rels if r in self._m_copy and r not in on_card
                and not self._assign.get(r)]
        if not gone or not project:
            return
        drop = {self._m_copy[r]["name"] for r in gone}
        CM.save_records(project, [r for r in self._m_records() if r["name"] not in drop])
        for rel in gone:
            try:
                os.remove(os.path.join(project, *rel.split("/")))
            except OSError:
                pass
            self._m_history("video  %s plays the shared clip %s again"
                            % (self._m_label(self._m_copy[rel]["mode"]),
                               self._m_copy[rel]["clip"]))
        self._m_after_change(gone)

    @rpc
    def shared_again(self, rel, confirm=True):
        """"Use the same clip as <mode> again" on a mode's own clip an earlier build put on the
        card: the next Write points its mode back at the shared clip (the card keeps the file,
        unplayed). A copy only this project made goes back by clearing its replacement."""
        from ..plugins.stern import clip_modes as CM
        copy = self._m_copy.get(rel)
        project = self._scan_dir
        on_card = rel in ((self._m_clips.name_of if self._m_clips else {}) or {})
        if copy is None or not project or self._is_running():
            return False
        if not on_card:
            # a clip of its own only this project made: clearing it is the way back
            if self._assign.get(rel):
                self._clear_picks([rel])
            else:
                self._m_after_clear([rel])
            return True
        label = self._m_label(copy["mode"])
        of = self._m_of.get(rel) or ""
        lead = _and([self._m_label(m) for m in self._m_modes.get(of, ())
                     if m != copy["mode"]]) or "the other modes"
        words = self._m_moment_words(copy["mode"])
        ask = ("%s plays %s again after the next Write. The card keeps its own clip, unplayed."
               % (label, words[2]) if words else
               "%s plays the same clip as %s (%s) again after the next Write. The card keeps "
               "its own clip, unplayed." % (label, lead, copy["clip"]))
        if confirm and not compat.messagebox.askyesno("Use the same clip again", ask):
            return False
        recs = [r for r in self._m_records()
                if not (r["name"] == copy["name"] and r["mode"] == copy["mode"])]
        recs.append(dict(copy, state="shared", rel=rel))
        if self._assign.pop(rel, None):
            self._save_staged()
        CM.save_records(project, recs)
        self._m_history("video  %s plays the shared clip %s again" % (label, copy["clip"]))
        self._m_after_change([rel])
        return True

    def _m_history(self, line):
        try:
            from ..core import history_log
            history_log.record(self._scan_dir, line)
        except Exception:                                   # noqa: BLE001
            pass

    def _m_after_change(self, select):
        """A clip of its own made or dropped: rescan, then show *select*."""
        self._m_select_after = [r for r in select if r]
        self.scan()
