"""PAD-2485: three things the Stern Modes page has had for long, on every other maker's page: a mode saved to and
loaded from a file, a mode copied to another game, and a mode's clip, sounds and picture cut from a film.

:func:`share` makes the page mixin a maker's Modes page adds, the way :func:`.modes_places.places` does:
``<ns>_save_file``, ``<ns>_load_file``, ``<ns>_copy_open``, ``<ns>_copy_to``, ``<ns>_share_close`` and
``<ns>_film_open``. The files are core/mode_files.py's; the film is cut by the Stern page's own dialog
(tabs/modes.py ``film_*``, modes_filmcut.py), which hands the cut back here. What a title can take of a film is
core/film_modes.py's to say.

A load or a copy may convert videos, so it runs on a thread: ``modes.share`` holds what the page's dialog shows
meanwhile and after (static/js/tabs/modes_share.js).
"""

import os
import re
import threading

from ..core import film_modes as FM
from ..core import mode_files as MF
from ..core import staged_modes, title_modes
from . import compat
from . import modes_filmcut as FCD
from .rpc import rpc

#: a page's calls -> its Modes capability (core/staged_modes.MODULES)
CAPS = {"jjp": "jjp_modes", "spk": "spooky_modes", "pb": "pb_modes", "bof": "bof_modes", "apm": "ap_modes",
        "dpm": "dp_modes", "cgm": "cgc_modes", "s1m": "spike1_modes", "pgm": "pedretti_modes"}
MAKERS = {"jjp_modes": "Jersey Jack Pinball", "spooky_modes": "Spooky Pinball", "pb_modes": "Pinball Brothers",
          "bof_modes": "Barrels of Fun", "ap_modes": "American Pinball", "dp_modes": "Dutch Pinball",
          "cgc_modes": "Chicago Gaming", "spike1_modes": "Stern Spike 1", "pedretti_modes": "Pedretti Gaming"}
#: the name a cut's file starts with, so a later cut can clear away one nothing uses any more
CUT = "filmcut_"


class MakerFilmForm(FCD.FilmCutForm):
    """The film dialog's form for another maker's mode: what this title can take (``options``), and which of the
    mode's sounds the cut's sound becomes (``moment``)."""

    def __init__(self, mod, port, folder, take="clip", moment="", last=None):
        takes, moments = FM.takes(mod, port), FM.moments(mod, port)
        want = take if takes.get(take, {}).get("ok") else next((k for k in FCD.TAKES if takes[k]["ok"]), "sound")
        FCD.FilmCutForm.__init__(self, take_clip=want == "clip", take_sound=want == "sound",
                                 take_still=want == "still", channels=2, frame=FM.frame(port), **(last or {}))
        self.options = {"takes": takes, "moments": [{"value": k, "label": words} for k, words in moments]}
        self.folder = folder
        for take_, stem in (("clip", "video"), ("still", "picture")):
            if takes[take_]["ok"]:
                self.names[take_] = FM.free_name(folder, CUT + stem, takes[take_]["ext"])
        ext = takes["clip"]["ext"]
        self.encode = (lambda ffmpeg: FM.encode(ext, ffmpeg)) if ext else None
        keys = [k for k, _words in moments]
        self.moment = ""
        self.set_moment(moment if moment in keys else keys[0] if keys else "")

    def set_moment(self, key):
        if key not in [m["value"] for m in self.options["moments"]]:
            return
        self.moment = key
        self.loop = key == "music"
        self.names["sound"] = FM.free_name(self.folder, CUT + key.replace("sound_", ""), "wav")

    def problems(self):
        for attr, take in (("take_clip", "clip"), ("take_sound", "sound"), ("take_still", "still")):
            if getattr(self, attr) and not self.options["takes"][take]["ok"]:
                return [self.options["takes"][take]["why"]]
        return FCD.FilmCutForm.problems(self)


def _safe_name(text):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", text).strip(" .") or "Modes"


def share(ns, api):
    """The mixin for the page whose calls start ``ns``; *api*() is the maker's custom_modes."""
    cap = CAPS[ns]

    def attr(self, name):
        return getattr(self, "_%s_%s" % (ns, name))

    def home(self):
        return title_modes.Home(cap, api(), attr(self, "need")())

    def show(self, **kw):
        """What the page's dialog shows: ``busy`` a line while it works, ``copy`` the games to pick from, ``result``
        what was done."""
        self.set(share=dict(kw, ns=ns) if kw else None)

    def said(self, res, title, verb):
        s = MF.summary(res, title, verb)
        self._say(s["head"])
        for m in s["modes"]:
            for line in m["left"]:
                self._say("%s, left out: %s" % (m["name"], line))
            for line in m["fix"]:
                self._say("%s, to do: %s" % (m["name"], line))
        for x in s["skipped"]:
            self._say("%s was left out: %s" % (x["name"], x["why"]))
        if s["backup"]:
            self._say("Your modes as they were are saved in %s" % s["backup"])
        return s

    def work(self, words, job, done, last=None):
        """*job*() on a thread with *words* on the page, then *done*(what it returned) back on the page's own."""
        if (self.get("share") or {}).get("busy"):
            return False
        show(self, busy=words)

        def run():
            try:
                got, err = job(), ""
            except (ValueError, OSError) as e:
                got, err = None, str(e)
            except Exception as e:                          # noqa: BLE001 - said on the page, never a stuck dialog
                got, err = None, "Something went wrong: %s" % e
            finally:
                if last:
                    last()
            self._post(finish, got, err)

        def finish(got, err):
            if err:
                self._say(err)
                show(self, result={"head": err, "modes": [], "skipped": [], "bad": True})
            else:
                done(got)
        threading.Thread(target=run, name=ns + "-modes-share", daemon=True).start()
        return True

    # ------------------------------------------------------------------ a file
    def save_file(self, which="this"):
        """The open mode ("this") or every mode ("all") of the title, into one .zip the user names."""
        h, fn = home(self), attr(self, "file")
        fns = h.mod.mode_files(h.label) if which == "all" else [fn] if fn else []
        if not fns:
            return None
        name = h.name + " modes" if which == "all" else h.mod.read_mode(h.label, fn).get("name") or fn[:-5]
        path = self.window.ask_save("modes_file", "Save %s to a file" % ("every mode" if which == "all" else "this mode"),
                                    initialfile=_safe_name(name) + ".zip", filetypes=MF.FILE_TYPES,
                                    defaultextension=".zip")
        if not path:
            return None
        if not os.path.splitext(path)[1]:
            path += ".zip"
        try:
            n = MF.save_file(h, fns, path)
        except (ValueError, OSError) as e:
            compat.messagebox.showinfo("Save modes", str(e))
            return None
        self._say("saved %d mode%s to %s" % (n, "" if n == 1 else "s", path))
        self.toast("Saved %s" % os.path.basename(path), "ok")
        return path

    def load_file(self, path=None):
        """The modes in a file :func:`save_file` wrote, beside the title's own; asked about where a mode here has the
        same name and is not the same mode."""
        h = home(self)
        path = path or self.window.ask_open("modes_file", "Load modes from a file", filetypes=MF.FILE_TYPES)
        if not path:
            return None
        shown = os.path.basename(path)
        try:
            opened = MF.open_file(path)
        except (ValueError, OSError) as e:
            compat.messagebox.showinfo("Load modes", str(e))
            return None
        going = False
        try:
            picked = ask(self, h, opened, shown)
            if picked is None:
                return None
            choices, keep = picked
            settings = getattr(getattr(self.window, "app", None), "_settings", None)

            def job():
                return MF.load(h, opened, choices, ffmpeg=self._ffmpeg_fn_for_film(), keep_backup=keep,
                               settings=settings)

            def done(res):
                if res.modes and attr(self, "label") == h.label:
                    setattr(self, "_%s_file" % ns, res.modes[0]["fn"])
                getattr(self, ns + "_refresh")()
                same = sum(1 for c in choices.values() if c == "skip")
                s = said(self, res, h.name, "added")
                if same and not res.modes and not res.skipped:
                    s["head"] = "Nothing was added: you kept your own modes, or already had these."
                show(self, result=s)
            going = work(self, "Loading %s…" % shown, job, done, last=opened.close)
            return going
        finally:
            if not going:
                opened.close()

    def ask(self, h, opened, shown):
        """``(choices, keep a backup)`` for a load, or None to stop it."""
        if opened.has_code and not compat.messagebox.askyesno(
                "Load modes", "%s has a mode with its own code. That code runs on your computer in the emulator, and "
                "in your machine. Load it only if you trust whoever made it.\n\nLoad it?" % shown):
            return None
        found = MF.clashes(h, opened)
        choices = {c["i"]: "skip" for c in found if c["same"]}
        ours = [c for c in found if not c["same"]]
        if not ours:
            return choices, False
        n = len(ours)
        got = self.window.ask_conflicts(
            "Load modes", "%d mode%s in %s %s the same name as a mode here, but %s different. Tick the ones to replace "
            "with the file's, or answer for all of them. Keep both adds the file's under a new name."
            % (n, "" if n == 1 else "s", shown, "has" if n == 1 else "have", "is" if n == 1 else "are"),
            [{"id": str(c["i"]), "what": c["name"], "mine": c["fn"], "theirs": opened.bundles[c["i"]].fn} for c in ours],
            backup_label="Save my modes to a backup file before replacing any",
            buttons=[{"id": "cancel", "label": "Cancel"}, {"id": "copies", "label": "Keep both"},
                     {"id": "skip", "label": "Skip conflicts"}, {"id": "replace", "label": "Replace all"},
                     {"id": "pick", "label": "Replace ticked only", "style": "primary"}])
        if got is None:
            return None
        choice, replace, backup = got
        taken = set()
        for c in ours:
            # two modes of the file by one name: the first takes the place of the one here, the next goes in beside it
            if str(c["i"]) in replace and c["fn"] not in taken:
                choices[c["i"]] = c["fn"]
                taken.add(c["fn"])
            else:
                choices[c["i"]] = "copy" if choice == "copies" or str(c["i"]) in replace else "skip"
        return choices, bool(backup and taken)

    # ------------------------------------------------------------------ another game
    def copy_open(self):
        """The dialog that asks which game the open mode goes to."""
        h, fn = home(self), attr(self, "file")
        if not fn:
            return False
        show(self, copy={"name": h.mod.read_mode(h.label, fn).get("name") or fn[:-5], "from": h.name,
                         "games": [{"value": "%s/%s" % (g["maker"], t["label"]), "label": t["name"],
                                    "group": MAKERS[g["maker"]]} for g in MF.targets(h) for t in g["titles"]]})
        return True

    def copy_to(self, where):
        """The open mode copied to *where* (``<capability>/<title>``, as :func:`copy_open` lists them)."""
        h, fn = home(self), attr(self, "file")
        to_cap, _sep, label = str(where or "").partition("/")
        if not fn or not any(g["maker"] == to_cap and any(t["label"] == label for t in g["titles"])
                             for g in MF.targets(h)):
            raise ValueError("pick a game to copy it to")
        dst = title_modes.Home(to_cap, staged_modes.module(to_cap), label)
        show(self)
        return work(self, "Copying to %s…" % dst.name,
                    lambda: MF.copy_to(h, dst, fn, ffmpeg=self._ffmpeg_fn_for_film()),
                    lambda res: show(self, result=dict(said(self, res, dst.name, "copied"), note=(
                        "It is in %s's own modes: select that game's card or update to see it there." % dst.name))))

    def share_close(self):
        if not (self.get("share") or {}).get("busy"):
            show(self)

    # ------------------------------------------------------------------ a film
    def film_state(self):
        """``{"takes", "moments"}`` for the form's Cut from a video buttons, or None where the title's modes play none
        of their own files."""
        if cap not in FM.CAPS or not attr(self, "label"):
            return None
        port = api().load_port(attr(self, "label")) or {}
        takes = FM.takes(api(), port)
        return {"takes": takes, "any": any(t["ok"] for t in takes.values())}

    def film_open(self, take="clip", moment=""):
        """The "Cut from a video" dialog for the open mode, on the film and times last used."""
        h, fn = home(self), attr(self, "file")
        state = film_state(self)
        if not fn or not state or not state["any"]:
            return False
        port = h.mod.load_port(h.label) or {}
        form = MakerFilmForm(h.mod, port, h.folder, take, moment, getattr(self, "_share_film_last", None))
        self.film_start(form, h.folder, "The mode keeps only the cut, never the film.",
                        target=lambda result: film_cut(self, h, fn, form, result))
        return True

    def film_cut(self, h, fn, form, result):
        """A finished cut made the mode's own, even when another mode was opened meanwhile."""
        self._share_film_last = {"film": form.film, "start": form.start, "length": form.length, "crop": form.crop}
        if fn not in h.mod.mode_files(h.label):
            self._say("The mode was deleted while the cut was made, so nothing uses the cut.")
            return
        values = h.mod.read_mode(h.label, fn)
        old = []
        for made, key in (("clip_file", "video"), ("end_sound", sound_key(result, form)), ("screen_art", "picture")):
            if result.get(made) and key:
                old.append(values.get(key, ""))
                values[key] = result[made]
        h.mod.write_mode(h.label, fn, values)
        for name in old:
            tidy(h, name)
        getattr(self, ns + "_refresh")()
        self._say(result.get("summary") or "cut from the film")

    def sound_key(result, form):
        """The mode's sound the cut was made for: its file says, the dialog may have moved on since."""
        name = os.path.splitext(str(result.get("end_sound") or ""))[0]
        for m in form.options["moments"]:
            if re.match(r"%s%s(_\d+)?$" % (CUT, re.escape(m["value"].replace("sound_", ""))), name):
                return m["value"]
        return ""

    def tidy(h, name):
        """An earlier cut's file (never a file of the person's own) deleted when no mode of the title names it."""
        if not name.startswith(CUT) or os.path.basename(name) != name:
            return
        find = re.compile(r"(?<![\w.-])%s(?![\w-]|\.\w)" % re.escape(name))
        for f in os.listdir(h.folder):
            if f.endswith((".mode", ".cfg", ".json", ".cpp", ".py", ".gd", ".cs", ".c", ".show")):
                try:
                    with open(os.path.join(h.folder, f), encoding="utf-8", errors="replace") as fh:
                        if find.search(fh.read()):
                            return
                except OSError:
                    return
        try:
            os.unlink(os.path.join(h.folder, name))
        except OSError:
            pass

    return type("ShareMixin_" + ns, (), {
        ns + "_save_file": rpc(save_file), ns + "_load_file": rpc(load_file), ns + "_copy_open": rpc(copy_open),
        ns + "_copy_to": rpc(copy_to), ns + "_share_close": rpc(share_close), ns + "_film_open": rpc(film_open),
        "_%s_film_state" % ns: film_state})
