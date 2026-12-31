"""PAD-2336 Translate: the window that puts a game's text and callouts in another language.

One window, opened from the Text tab for the on-screen lines and from the Audio tab for the callouts.  Python holds the
rows and the work (the tab's "tr" state, ``self._tr`` here); static/js/tabs/translate.js draws them and fetches the rows
that changed.  What is proposed or typed is kept in the project's translation.json (:mod:`..core.translate`), and nothing
reaches the project's edits until the user puts it in the game."""

import csv
import os
import re
import shutil
import threading
import time

from ..core import many_lines, pad_temp
from ..core import translate as T
from ..core.ordered_threads import OrderedThreads
from . import translate_text as X
from .tabs.base import rpc

_SAVE_EVERY = 20.0              # seconds between saves of a long run
_SHOW_EVERY = 0.4
#: a spoken line may run this much over the one it replaces before it is said faster, and this fast at most
_LONGER, _GRACE, _FASTEST = 1.15, 0.25, 1.25


#: what a listener makes of a roar or a crash: words nobody says in a game
_HEARD_WRONG = re.compile(r"^(?:and|you|bye|\d+|okay|(?:okay,? )?thank(?:s| you)\b.*|i'm (?:going to go to|not sure if i can) .*)$", re.I)
#: a sound the game itself names, by its code name
_CODE_NAME = re.compile(r"^(?:SE|MUS|MX|SFX|FX) (?:[A-Z0-9]+ )+[A-Z0-9]+$")


def doubtful(text):
    """Is *text*, written down from a recording, more likely a noise than a line?"""
    t = text.strip(" .!?")
    parts = [p.strip().lower() for p in re.split(r"[.!?]+", t) if p.strip()]
    return bool(_HEARD_WRONG.match(t)) or not any(c.isalpha() for c in t) or (len(parts) > 1 and len(set(parts)) == 1
                                                                              and len(parts[0].split()) > 3)


def callout_texts(project):
    """What the project's callouts.csv says, a line each."""
    from ..core.transcribe import CALLOUTS_CSV, CalloutsFile
    path = os.path.join(project or "", CALLOUTS_CSV)
    if not os.path.isfile(path):
        return []
    try:
        got = CalloutsFile(path)
        return [t for t in (" ".join((got.get(r, "text") or "").split()) for r in got.rows) if t]
    except (OSError, ValueError, csv.Error):
        return []


def game_title(project):
    """Words of the game's name, from the image the project was made of."""
    from ..core import extract_source
    try:
        src = extract_source.read_extract_source(project) or {}
    except Exception:                                           # noqa: BLE001
        return ""
    name = os.path.basename(str(src.get("input_name") or "").replace("\\", "/"))
    return name.split("-")[0].replace("_", " ")


class TranslateMixin:
    """What both halves share.  A tab adds ``_tr_project``, ``_tr_load``, ``_tr_entries``, ``_tr_land``."""

    _tr = None
    _tr_part = ""
    _tr_can = staticmethod(T.offered)

    def _tr_later(self, fn):
        self.ctx.loop.after(0, fn)

    def _tr_show(self, **values):
        self.set(tr=dict(self.get("tr") or {}, **values))

    def _tr_offer(self, mfr):
        self.set(tr_offered=self._tr_can(mfr))

    # -- open and close ------------------------------------------------------------
    @rpc
    def tr_open(self):
        project = self._tr_project()
        if not project or not self._tr_can(self.mfr) or self._tr_blocked():
            return False
        self.tr_close()
        from ..core import voice_world
        book = T.Translation(project)
        if not book.lang:
            book.lang = self._tr_ui_lang()
        self._tr = {"project": project, "book": book, "rows": [], "by": {}, "rev": 0, "stop": False, "model": None,
                    "speaker": None, "ear": None, "dir": None, "n": 0, "lock": threading.RLock(), "mfr": self.mfr}
        self.set(tr={"busy": "", "error": "", "said": "", "done": 0, "total": 0, "percent": 0, "rev": 0, "lang": book.lang,
                     "langs": [{"value": k, "label": "%s (%s)" % v if v[0] != v[1] else v[0]} for k, v in T.LANGS.items()],
                     "why": voice_world.why_not() or "", "download": 0, "heard": None, "voices": [], "need": "",
                     "can_listen": self._tr_listens()})
        return self._tr_reload()

    def _tr_ui_lang(self):
        """The language to begin with: the app's own where the game can be put in it."""
        settings = getattr(self.app, "_settings", None)
        lang = str((settings.get("ui_language") if isinstance(settings, dict) else "") or "")[:2]
        return lang if lang in T.LANGS else next(iter(T.LANGS))

    def _tr_blocked(self):
        return False

    def _tr_listens(self):
        """Does this window write down what the callouts say itself?"""
        return False

    @rpc
    def tr_close(self):
        tr, self._tr = self._tr, None
        if tr is None:
            return True
        self._tr_halt(tr)
        self.set(tr=None)

        def _run():
            with tr["lock"]:
                self._tr_keep(tr)
            for k in ("model", "speaker"):
                if tr[k] is not None:
                    tr[k].close()
            if tr["dir"]:
                shutil.rmtree(tr["dir"], ignore_errors=True)
        threading.Thread(target=_run, daemon=True, name="pad-translate-end").start()
        return True

    def _tr_keep(self, tr):
        """Save translation.json.  A run never fails for it; the words are still on the screen."""
        if not any(p for v in tr["book"].langs.values() for p in v.values()):
            return ""
        try:
            tr["book"].save(self._TR_HALF)
        except OSError as exc:
            return "The translation could not be saved in the project folder: %s" % (exc.strerror or exc)
        return ""

    # -- the work ------------------------------------------------------------------
    def _tr_live(self, tr):
        return self._tr is tr and not tr["stop"]

    def _tr_job(self, busy, work):
        tr = self._tr
        if tr is None or (self.get("tr") or {}).get("busy"):
            return False
        tr["stop"] = False
        self._tr_show(busy=busy, error="", said="", done=0, total=0, percent=0)

        def _run():
            try:
                out = work(tr)
            except Exception as exc:                            # noqa: BLE001
                out = {"error": "" if tr["stop"] else str(exc) or exc.__class__.__name__}
            self._tr_later(lambda: self._tr is tr and self._tr_show(busy="", rev=tr["rev"], **(out or {})))
        threading.Thread(target=_run, daemon=True, name="pad-translate").start()
        return True

    @rpc
    def tr_stop(self):
        """Stop the work in progress.  What is done so far is kept."""
        if self._tr is not None:
            self._tr_halt(self._tr)
        return True

    @staticmethod
    def _tr_halt(tr):
        tr["stop"] = True
        if tr["ear"] is not None:
            tr["ear"].cancel()

    def _tr_each(self, tr, make, rows, take):
        """*make(row)* for each of *rows*, several at once; *take(row, what it made, its error)* runs here, in the order of
        the rows.  No more are started once the user stops it or *take* returns True; those under way are still taken."""
        over = []

        def live():
            return self._tr_live(tr) and not over

        def one(row):
            if not live():
                return None
            try:
                return make(row), None
            except Exception as exc:                            # noqa: BLE001 - *take* decides
                return None, exc

        def taker(row):
            def done(got):
                if got is not None and take(row, *got):
                    over.append(True)
            return done
        with OrderedThreads(many_lines.lanes()[0]) as pool:
            for row in rows:
                if not live():
                    break
                pool.submit(one, row, done=taker(row))

    def _tr_missing(self, tr):
        from ..core import translate_model
        return translate_model.missing(tr["book"].lang)

    def _tr_size(self, tr):
        return sum(p.size for p in self._tr_missing(tr))

    def _tr_reload(self):
        def work(tr):
            out = {"download": self._tr_size(tr)}
            out.update(self._tr_load(tr) or {})
            with tr["lock"]:
                for i, row in enumerate(tr["rows"]):
                    if tr["stop"]:
                        break
                    self._tr_fill(tr, row)
                    if i % 200 == 199:
                        self._tr_tick(tr, i, len(tr["rows"]))
            return out
        return self._tr_job("load", work)

    def _tr_tick(self, tr, done, total):
        rev = tr["rev"]
        self._tr_later(lambda: self._tr is tr and self._tr_show(done=done, total=total, rev=rev,
                                                                percent=done * 100 // max(1, total)))

    def _tr_fill(self, tr, row):
        """Bring *row* up to date with its entry, and mark it as changed for the page."""
        e = self._tr_entries(tr).get(row["key"]) or {}
        row.update(to=e.get("to") or "", source=e.get("source") or "", look=e.get("look") or "", state="", size=100, can=True)
        good = self._tr_land(tr, row, e)
        row["good"] = bool(good and row["to"] and row["look"] != T.UNSURE)
        row["can"] = bool(row["can"] and row["to"])
        row["on"] = row["can"] and (bool(e["on"]) if "on" in e else row["good"] and not row["taken"])
        tr["rev"] += 1
        row["rev"] = tr["rev"]

    @rpc
    def tr_rows(self, since=0):
        """The rows changed after *since*: all of them the first time."""
        tr = self._tr
        if tr is None:
            return {"rev": 0, "rows": []}
        rev = tr["rev"]
        return {"rev": rev, "rows": [{k: v for k, v in r.items() if k not in ("line", "places", "rev")}
                                     for r in list(tr["rows"]) if r.get("rev", 0) > int(since or 0)]}

    @rpc
    def tr_lang(self, lang):
        tr = self._tr
        if tr is None or lang not in T.LANGS or (self.get("tr") or {}).get("busy"):
            return False
        with tr["lock"]:
            self._tr_keep(tr)
            tr["book"].lang = lang
        model, tr["model"] = tr["model"], None
        if model is not None:
            threading.Thread(target=model.close, daemon=True).start()
        self._tr_show(lang=lang)
        return self._tr_reload()

    @rpc
    def tr_edit(self, key, words):
        """The user's own words for one line."""
        tr = self._tr
        row = tr and tr["by"].get(key)
        words = " ".join(str(words or "").replace("\r", "").split(" ")).strip()
        if not row or words == row["to"]:
            return False
        with tr["lock"]:
            where = self._tr_entries(tr)
            if words:
                T.Translation.edit(where, key, words, **self._tr_extra(row))
            else:
                where[key] = dict(where.get(key) or {}, to="", short=[], source="you", look="", edited=True, on=False)
            self._tr_fill(tr, row)
            if words and row["state"] == X.LONG:                # typed, but it does not go in its box: not ticked for them
                where[key]["on"] = False
                self._tr_fill(tr, row)
        self._tr_show(rev=tr["rev"])
        return True

    def _tr_extra(self, row):
        return {}

    @rpc
    def tr_tick(self, keys, on):
        tr = self._tr
        if tr is None:
            return False
        with tr["lock"]:
            where = self._tr_entries(tr)
            for key in keys or ():
                row = tr["by"].get(key)
                if row and row["can"]:
                    where.setdefault(key, {})["on"] = row["on"] = bool(on)
                    tr["rev"] += 1
                    row["rev"] = tr["rev"]
        self._tr_show(rev=tr["rev"], said="")
        return True

    @rpc
    def tr_fetch(self):
        """Download what this language needs."""
        from ..core import payloads

        def work(tr):
            shown = [-1]

            def tick(done, total):
                pct = done * 100 // max(1, total)
                if pct != shown[0]:
                    shown[0] = pct
                    self._tr_later(lambda: self._tr is tr and self._tr_show(percent=pct))
            try:
                self._tr_get(tr, tick, lambda: not self._tr_live(tr), lambda t: self._tr_later(lambda: self.log(t)))
            except payloads.DownloadCancelled:
                pass
            return {"download": self._tr_size(tr)}
        return self._tr_job("fetch", work)

    def _tr_get(self, tr, tick, cancelled, log):
        from ..core import translate_model
        translate_model.fetch(tr["book"].lang, tick, cancelled=cancelled, log=log)

    @rpc
    def tr_start(self):
        """Propose words for every line that has none yet."""
        def work(tr):
            from ..core import translate_model
            lang, project = tr["book"].lang, tr["project"]
            where = self._tr_entries(tr)
            todo = [r for r in tr["rows"] if not (where.get(r["key"]) or {}).get("source")]
            if not todo:
                return None
            said = callout_texts(project)
            if tr["model"] is None:
                tr["model"] = translate_model.Translator(lang)
            if self._tr is not tr:
                tr["model"].close()
                return None
            maker = T.Proposer(lang, stock=tr["mfr"].stock_translations(project, lang), model=tr["model"],
                               names=T.names_in(said, game_title(project)),
                               codes=getattr(tr.get("game"), "codes", None))
            saved = shown = time.monotonic()
            error, n = "", 0

            def take(row, got, exc):
                nonlocal saved, shown, error, n
                if exc is not None:
                    if not isinstance(exc, translate_model.TranslateError):
                        raise exc
                    error = error or ("" if tr["stop"] else str(exc))
                    return True
                n += 1
                with tr["lock"]:
                    T.Translation.put(where, row["key"], got or {"text": "", "short": [], "source": "same", "look": ""},
                                      **self._tr_extra(row))
                    self._tr_fill(tr, row)
                    now = time.monotonic()
                    if now - saved > _SAVE_EVERY:
                        self._tr_keep(tr)
                        saved = now
                if now - shown > _SHOW_EVERY:
                    self._tr_tick(tr, n, len(todo))
                    shown = now
                return False
            self._tr_each(tr, lambda row: maker.propose(row["en"]), todo, take)
            with tr["lock"]:
                error = self._tr_keep(tr) or error
            return {"error": error, "download": self._tr_size(tr)}
        return self._tr_job("translate", work)


class TranslateTextMixin(TranslateMixin):
    """The on-screen lines, on the Text tab."""

    _TR_HALF = "text"
    _tr_can = staticmethod(T.text_offered)

    def _tr_project(self):
        return self._text_scan_dir if self._text_rows else ""

    def _tr_entries(self, tr):
        return tr["book"].text

    def _tr_load(self, tr):
        if tr.get("lines") is None:
            tr["of"] = self._text_rows
            fitter = tr["fitter"] = tr["mfr"].text_fitter(tr["project"])
            shown = tr["mfr"].stock_translations(tr["project"], "en")
            game = tr["game"] = tr["mfr"].game_words(tr["project"])
            tr["lines"] = X.lines(list(tr["of"]), shown, fitter,
                                  lambda r: self._locked(r) or game.leaves(r))
            tr["rows"] = [{"key": ln.en, "en": ln.en, "n": len(ln.rows), "line": ln, "places": []} for ln in tr["lines"]]
            tr["by"] = {r["key"]: r for r in tr["rows"]}
        return {"need": "" if tr["rows"] else "This game has no lines to translate."}

    @staticmethod
    def _tr_landed(tr, key):
        """What Translate put on this line before, in any language."""
        return {w for v in tr["book"].langs.values() for w in (v["text"].get(key) or {}).get("in") or ()}

    def _tr_land(self, tr, row, e):
        line = row["line"]
        row["places"] = []
        landed = self._tr_landed(tr, row["key"])
        row["taken"] = X.taken(line, landed)
        row["used"] = any(r.get("replacement") and r["replacement"] in landed for r in line.rows)
        if row["look"] == T.CODES:
            row["state"], row["can"] = X.CODES, False
            return False
        if not e.get("to"):
            return False
        got = X.land(line, [e["to"]] + list(e.get("short") or ()), tr["book"].lang, tr["fitter"], tr["game"])
        if got is None:
            return False
        state = got["state"]
        if state == X.MAYBE and e.get("source") == "game":      # the maker's own words for this very line
            state = X.FITS
        row.update(to=got["to"], state=state, size=got["size"], places=got["places"])
        row["can"] = state not in (X.CODES, X.SLOT)
        return state in X.GOOD

    @rpc
    def tr_apply(self):
        """Put the ticked lines on the Text tab, and take back those that were put there and are no longer ticked."""
        tr = self._tr
        if tr is None or (self.get("tr") or {}).get("busy"):
            return False
        if tr["of"] is not self._text_rows or tr["project"] != self._text_scan_dir:
            self._tr_show(error="The Text tab has read the project again since this window opened. Close it and open it again.")
            return False
        changes, sizes, put, back = [], [], 0, 0
        with tr["lock"]:
            where = self._tr_entries(tr)
            for row in tr["rows"]:
                landed = self._tr_landed(tr, row["key"])
                e = where.get(row["key"]) or {}
                new = {}
                if row["on"]:
                    new = {id(r): (words, size) for r, words, size, _s in row["places"]}
                sized = any((v["text"].get(row["key"]) or {}).get("sized") for v in tr["book"].langs.values())
                did = False
                for r in row["line"].rows:
                    old = r.get("replacement") or ""
                    words, size = new.get(id(r), ("", 100))
                    if not new and old not in landed:
                        continue
                    if old != words:
                        changes.append((r, words))
                        did = True
                    if X.R.row_is_scene(r) and (size != 100 or sized):
                        sizes.append((r["path"], r["original"], size))
                put += bool(new)
                back += bool(did and not new)
                if new:
                    e["in"] = sorted(set(e.get("in") or ()) | {w for w, _p in new.values()})
                    for v in tr["book"].langs.values():
                        (v["text"].get(row["key"]) or {}).pop("sized", None)
                    if any(p != 100 for _w, p in new.values()):
                        e["sized"] = True
            low = {}                    # a scene has one size a font, and Write keeps the first it is asked for
            for path, _original, size in sizes:
                low[path] = min(size, low.get(path, 100))
            try:
                for path, original, size in sizes:
                    tr["mfr"].set_text_size(tr["project"], path, original, size if size == 100 else low[path])
            except OSError as exc:
                self._tr_show(error="The letter sizes could not be saved in the project folder: %s" % (exc.strerror or exc))
                return False
            name = T.LANGS[tr["book"].lang][0]
            said = "%s in %s." % (_count(put, "line is", "lines are"), name) if put else ""
            if back:
                said = (said + " %s back to the game's own words." % _count(back, "line is", "lines are")).strip()
            if changes:
                self._set_replacements(changes, note="Translate: %s" % said)
            error = self._tr_keep(tr)
            for row in tr["rows"]:
                landed = self._tr_landed(tr, row["key"])
                used = any(r.get("replacement") and r["replacement"] in landed for r in row["line"].rows)
                taken = X.taken(row["line"], landed)
                if (used, taken) != (row.get("used"), row["taken"]):
                    row["used"], row["taken"] = used, taken
                    tr["rev"] += 1
                    row["rev"] = tr["rev"]
        self._tr_show(rev=tr["rev"], error=error, said=said or "Nothing changed.")
        return True


class TranslateCalloutsMixin(TranslateMixin):
    """The callouts, on the Audio tab."""

    _TR_HALF = "callouts"
    _tr_can = staticmethod(T.audio_offered)

    def _tr_project(self):
        return self._scan_dir if self._by_rel else ""

    def _tr_blocked(self):
        return self._running()

    def _tr_listens(self):
        # where listening renames the files (Stern, Chicago Gaming) the Extract tab does it
        return not (getattr(self.mfr.capabilities, "transcribe", False) and self.mfr.transcribe_renames)

    def _tr_entries(self, tr):
        return tr["book"].callouts

    @rpc
    def tr_listen(self):
        """Listen to every sound and write what is said in it to callouts.csv.  No file is renamed: these games find
        their sounds by name."""
        if not self._tr_listens():
            return False
        rels = sorted((r for r in self._by_rel if r not in self._foreign), key=str.lower)

        def work(tr):
            from ..core import transcribe
            end = []
            calls = (tr["project"], lambda t, level="info": self._tr_later(lambda: self.log(t, level)), lambda i: None,
                     lambda d, t, what="": self._tr_tick(tr, d, t), lambda ok, message, *a: end.append((ok, message)))
            # the same run as Auto-name now where the maker has it: the words are each sound's comment too (PAD-2360)
            ear = tr["ear"] = tr["mfr"].make_transcribe_pipeline(*calls) if tr["mfr"].capabilities.transcribe \
                else transcribe.TranscribePipeline(*calls, sounds=rels)
            try:
                if tr["stop"]:
                    return None
                ear.run()
            finally:
                tr["ear"] = None
            ok, message = end[-1] if end else (False, "")
            if tr["stop"]:
                return {"said": "Stopped. Nothing was written down."}
            if not ok:
                return {"error": message}
            self._tr_later(self._refresh_list)      # the comments it wrote
            with tr["lock"]:
                tr["rows"], tr["by"] = [], {}
            out = self._tr_load(tr)
            with tr["lock"]:
                for row in tr["rows"]:
                    self._tr_fill(tr, row)
            return out
        return self._tr_job("listen", work)

    def _tr_missing(self, tr):
        from ..core import voice_world
        return list(super()._tr_missing(tr)) + list(voice_world.missing())

    def _tr_get(self, tr, tick, cancelled, log):
        from ..core import voice_world
        sizes = [sum(p.size for p in TranslateMixin._tr_missing(self, tr)), sum(p.size for p in voice_world.missing())]
        whole = sum(sizes)
        if sizes[0]:
            super()._tr_get(tr, lambda d, t: tick(d * sizes[0] // max(1, t), whole), cancelled, log)
        if sizes[1]:
            voice_world.fetch(lambda d, t: tick(sizes[0] + d * sizes[1] // max(1, t), whole), cancelled=cancelled, log=log)

    def _tr_load(self, tr):
        from ..core import voice_world
        from ..core.transcribe import CALLOUTS_CSV
        if not tr["rows"]:
            self.stop_all_preview_playback()
            rels = sorted((r for r in self._by_rel if r not in self._foreign), key=str.lower)
            rows = []
            for rel, words, sure in self._tr_said(rels):
                rows.append({"key": rel, "en": words[:voice_world.MAX_TEXT], "n": 1, "sure": sure, "voice": self._vg_ids.get(rel) or "",
                             "name": os.path.splitext(os.path.basename(rel))[0],
                             "len": float(self._by_rel[rel].duration or 0)})
            tr["rows"], tr["by"] = rows, {r["key"]: r for r in rows}
        voices = self._tr_voices(tr)
        written = bool(callout_texts(tr["project"]))
        need = "" if written or os.path.isfile(os.path.join(tr["project"], CALLOUTS_CSV)) and self._tr_listens() else "words"
        return {"voices": voices, "need": need if need or tr["rows"] else "none",
                "choices": [{"value": v, "label": "%s (%s)" % (name, what)} for v, name, what in voice_world.VOICES]}

    def _tr_said(self, rels):
        """``[(sound, words, sure)]`` of those of *rels* somebody speaks in: what callouts.csv heard, the name the user
        gave such a line since, or the words in the game's own name for a line."""
        from ..core import name_memory, voice_groups
        from ..core.transcribe import CALLOUTS_CSV, CalloutsFile
        heard = {}
        path = os.path.join(self._scan_dir or "", CALLOUTS_CSV)
        if os.path.isfile(path):
            try:
                got = CalloutsFile(path)
                find = self._callout_finder(got)
                heard = {find(row): " ".join((got.get(row, "text") or "").split()) for row in got.rows}
            except (OSError, ValueError, csv.Error):
                heard = {}
        named = [name_memory.split_decode_name(os.path.basename(r)) for r in rels]
        # a file the game itself names ("vo_0231.ogg") says nothing about what is spoken in it; the app never renames one
        labels = [n[1] if n else os.path.splitext(os.path.basename(r))[0] for r, n in zip(rels, named)]
        out = []
        for rel, n, label, (words, sure) in zip(rels, named, labels, voice_groups.spoken_words(labels)):
            text = heard.get(rel) or ""
            if voice_groups.code_words(label) is not None:
                sure = not doubtful(text) if text else sure
                text = text or words
            elif not text or _CODE_NAME.match(label):
                continue
            else:
                if n and label and not self._words_make(rel, text, label):
                    text = label
                sure = not doubtful(text)
            if re.search(r"[^\W\d_]", text):
                out.append((rel, text, sure))
        return out

    def _tr_voices(self, tr):
        """The game's own speakers and the stock voice each one gets.  Different speakers start with different voices."""
        from ..core import voice_world
        stock = [v[0] for v in voice_world.VOICES]
        n = {}
        for r in tr["rows"]:
            n[r["voice"]] = n.get(r["voice"], 0) + 1
        chosen = tr["book"].voices
        out = []
        for i, vid in enumerate(sorted(n, key=lambda v: (-n[v], v))):
            if chosen.get(vid) not in stock:
                chosen[vid] = stock[(stock.index(voice_world.DEFAULT_VOICE) + i) % len(stock)]
            label = self._vg.label(vid) if vid and self._vg else "Everyone else" if len(n) > 1 else "All callouts"
            out.append({"id": vid, "label": label, "n": n[vid], "voice": chosen[vid]})
        return out

    def _tr_extra(self, row):
        return {"en": row["en"]}

    def _tr_land(self, tr, row, e):
        if e.get("en") and e["en"] != row["en"] and not e.get("edited"):     # the words were put right since: propose again
            e.clear()
            row.update(to="", source="", look="")
        take = e.get("take") or ""
        now = self._assign.get(row["key"]) or ""
        row["used"] = bool(take and now and os.path.normcase(now) == os.path.normcase(self._tr_path(tr, take)))
        row["taken"] = bool(not row["used"] and (now or self._changed_on_disk(row["key"])))
        row["spoken"] = bool(take and e.get("voice") == tr["book"].voices.get(row["voice"])
                             and os.path.isfile(self._tr_path(tr, take)))
        row["state"] = X.LONG if row["spoken"] and e.get("long") else ""
        if row["look"] == T.CODES:
            row["look"] = T.UNSURE
        return row["sure"]

    @staticmethod
    def _tr_path(tr, take):
        return os.path.normpath(os.path.join(tr["project"], take))

    @rpc
    def tr_voice(self, vid, voice):
        """The stock voice that speaks for the game's speaker *vid*."""
        from ..core import voice_world
        tr = self._tr
        if tr is None or voice not in {v[0] for v in voice_world.VOICES} or (self.get("tr") or {}).get("busy"):
            return False
        with tr["lock"]:
            tr["book"].voices[vid] = voice
            for row in tr["rows"]:
                if row["voice"] == vid:
                    self._tr_fill(tr, row)
        self._tr_show(voices=self._tr_voices(tr), rev=tr["rev"], said="")
        return True

    def _tr_take(self, tr, row, words, lang):
        """*words* spoken for *row*: ``(file, start, end, longer than the original)``."""
        from ..core import voice_takes, voice_world
        with tr["lock"]:
            if self._tr is not tr:                              # closed since: nothing would close what is made here
                raise voice_world.VoiceError("closed")
            if tr["speaker"] is None:
                tr["speaker"] = voice_world.Speaker()
            if tr["dir"] is None:
                tr["dir"] = pad_temp.mkdtemp(prefix="pad-translate-")
        room = row["len"] * _LONGER + _GRACE if row["len"] else float("inf")
        voice, speed = tr["book"].voices.get(row["voice"]) or voice_world.DEFAULT_VOICE, 1.0
        path = ""
        while True:
            with tr["lock"]:
                tr["n"] += 1
                last, path = path, os.path.join(tr["dir"], "%d.wav" % tr["n"])
            tr["speaker"].say(words, voice, speed, path, lang)
            start, end = voice_takes.even_out(path)
            if last:
                os.remove(last)
            if end - start <= room or speed > 1.0:
                return path, start, end, end - start > room
            speed = min(_FASTEST, (end - start) / room * 1.02)

    @rpc
    def tr_hear(self, key):
        """Speak one line, to listen to."""
        def work(tr):
            row = tr["by"].get(key)
            if not row or not row["to"]:
                return None
            path, start, end, _long = self._tr_take(tr, row, row["to"], tr["book"].lang)
            return {"heard": {"id": tr["n"], "key": key, "path": path, "start": start, "end": end}}
        return self._tr_job("hear", work)

    @rpc
    def tr_original(self, key):
        """The game's own recording of a line, to listen to."""
        tr = self._tr
        if tr is None or key not in tr["by"] or (self.get("tr") or {}).get("busy"):
            return False
        path = self._stock_path(key)
        if not path or not os.path.isfile(path):
            return False
        tr["n"] += 1
        self._tr_show(heard={"id": tr["n"], "key": key, "path": path, "start": 0, "end": tr["by"][key]["len"] or 600})
        return True

    @rpc
    def tr_apply(self):
        """Speak the ticked callouts and make each one its sound's replacement."""
        if self._running():
            return False

        def work(tr):
            from ..core import voice_takes, voice_world
            lang, where = tr["book"].lang, self._tr_entries(tr)
            picks, failed, error = {}, [], ""
            ticked = [r for r in tr["rows"] if r["on"]]
            todo = [r for r in ticked if not r["spoken"]]
            for r in ticked:
                if r["spoken"] and not r["used"]:
                    picks[r["key"]] = self._tr_path(tr, where[r["key"]]["take"])
            off = [r["key"] for r in tr["rows"] if not r["on"] and r["used"]]
            saved = shown = time.monotonic()
            n = 0

            def take(row, got, exc):
                nonlocal saved, shown, error, n
                n += 1
                now = time.monotonic()
                if now - shown > _SHOW_EVERY:
                    self._tr_tick(tr, n, len(todo))
                    shown = now
                try:
                    if exc is not None:
                        raise exc
                    path, start, end, long = got
                    kept = voice_takes.save(path, start, end, tr["project"], "%s %s" % (row["name"], lang))
                    os.remove(path)
                except OSError as why:
                    error = error or "The callouts could not be saved in the project folder: %s" % (why.strerror or why)
                    return True
                except (voice_world.VoiceError, ValueError) as why:
                    if error or not self._tr_live(tr):
                        return True
                    failed.append((row["name"], str(why)))
                    if voice_world.missing() or (len(failed) >= 3 and not picks):   # no line will come out
                        error = str(why)
                        return True
                    return False
                picks[row["key"]] = kept
                with tr["lock"]:
                    e = where[row["key"]]
                    e["take"] = os.path.relpath(kept, tr["project"]).replace(os.sep, "/")
                    e["voice"] = tr["book"].voices.get(row["voice"])
                    e["long"] = bool(long)
                    if now - saved > _SAVE_EVERY:
                        self._tr_keep(tr)
                        saved = now
                return False
            self._tr_tick(tr, 0, len(todo))
            self._tr_each(tr, lambda row: self._tr_take(tr, row, row["to"], lang), todo, take)
            with tr["lock"]:
                error = self._tr_keep(tr) or error
            self._tr_later(lambda: self._tr_spoken(tr, picks, off, failed, error))
            return {"error": error, "download": self._tr_size(tr)}
        return self._tr_job("say", work)

    def _tr_spoken(self, tr, picks, off, failed, error):
        """The callouts that were spoken are their sounds' replacements now, and *off* are the game's own again."""
        if tr["project"] != self._scan_dir:
            return
        picks = {rel: path for rel, path in picks.items() if rel in self._by_rel}
        off = [rel for rel in off if self._assign.pop(rel, None)]
        name = T.LANGS[tr["book"].lang][0]
        if picks or off:
            self._assign.update(picks)
            self._save_staged_changes()
            self._refresh_list()
            if self._current_rel in picks or self._current_rel in off:
                self._load_rep_pane(self._current_rel)
            self._update_clear_all()
        said = "%s in %s." % (_count(len(picks), "more callout is", "more callouts are"), name) if picks else ""
        if off:
            said = (said + " %s back to the game's own." % _count(len(off), "callout is", "callouts are")).strip()
        if failed:
            said = (said + " %s not be spoken." % _count(len(failed), "callout could", "callouts could")).strip()
        if said:
            self.log("Translate: %s" % said, "info")
        for what, why in failed[:20]:
            self.log("Translate: %s was not spoken: %s" % (what, why), "warning")
        if self._tr is not tr:
            return
        with tr["lock"]:
            for row in tr["rows"]:
                if row["key"] in picks or row["key"] in off:
                    self._tr_fill(tr, row)
        self._tr_show(rev=tr["rev"], said=said or ("" if error else "Nothing changed."))


def _count(n, one, many):
    return "%s %s" % (format(n, ","), one if n == 1 else many)
