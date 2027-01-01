"""The Modes tab on a Jersey Jack game (PAD-1350): custom modes for JJP titles.

On Stern Spike 2 the Modes tab edits a card project's modes.  On JJP there is no project to
edit: a JJP custom mode is a ``key = value`` file the JJP mode SDK's runtime reads inside the
retail game (tools/jjp_emu/MODES.md), and a title's modes are one folder of them.  So on JJP
the tab is this instead (``JjpModesMixin``, the ``jjp`` key of the ``modes`` state):

* the title is the selected card's (PAD-1412: custom_modes.label_for_card - its file name,
  else its volume ID; no game picker), a card no port report knows says so, a title that
  cannot run modes says why;
* the title's modes, each a form: what starts it (the game's switches, its events, a game
  mode ending, a score, a combo), the scoring shots,
  points, timer, completion, the game's sounds (heard from an extract folder), its lamps and
  lamp groups, the game's fonts and colours for the panel - every name picked from the port
  report, so nothing can be misspelt;
* the checker (the build's own, ``mkjjpmodes.check_modes``) after every edit;
* Build: the stock install ISO in, the same ISO with the modes out
  (``mkjjpmodes.py build``, as root in WSL - it loop-mounts the ISO's root), run on a worker
  with its lines shown as they come.
* three ways to make a mode (PAD-1384), as on Stern: the form; its own C++ against the JJP
  mode SDK's ``jjp_mode.h`` (edited here, built to a library the runtime loads in the game);
  or blocks (the Stern Blocks editor with JJP's palette, plugins/jjp/block_modes.py), which
  write that C++.  A changed mode's code is built in the app's Linux at once (one build at a
  time, ``mkjjpmodes.py code`` as root: it installs g++ the first time), its result in Check;
* Try it (PAD-1605): the stock ISO started in the Emulate tab with these modes preloaded,
  as on Spike 2 and Spooky - nothing built but the mode runtime, once per ISO (the stick's).
* Write to USB stick (PAD-1375): the everyday way in - a ``hotfix`` folder the game's own
  Update USB hot fix runs (``mkjjpmodes.py stick``), no reinstall, scores kept; or a stick that
  turns the modes off, back on, or takes them out.  The steps at the machine are shown with it.
  Its runtime is built from the stock ISO once (as root in WSL) and kept; the stick itself is
  plain files written in-process.

The Stern half of the tab is untouched: every Stern hook returns early on JJP (``_jjp_on``).
"""
import contextlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time

from ..core import block_watch as BW   # PAD-2392
from ..core import mode_groups as MG   # PAD-2264
from ..core import mode_notes as MN
from ..core import name_order as NO   # PAD-2265
from ..core import shot_places as SP
from ..core import space_keeper
from ..core import stock_files   # PAD-2494
from ..plugins.jjp import custom_modes as CM
from ..plugins.jjp import score_feed as JSF
from ..plugins.jjp import room_lights as JRL
from ..plugins.jjp import machinestick as MS
from ..plugins.jjp import mode_packs as MP
from ..core import screen_layout as SL
from . import emulate_jjp_core as jjpc
from ..plugins import mode_sounds as MSND, title_store
from ..plugins import mode_access as _MA
from .modes_myblocks import MyBlocksMixin   # PAD-2711
from . import modes_maker_views as MV
from .modes_balance import TRIAL_UNBUILT
from .modes_blockwatch import rig_helper
from .modes_own import own   # PAD-2494
from .modes_share import share
from .tabs.base import rpc

#: app settings key: {"iso": {label: path}, "out": {label: path},
#: "sounds": {label: folder}, "stick": the stick last written to, "stick_action": {label: action}}
SETTINGS_KEY = "jjp_modes"

#: why the pages that RUN a JJP game refuse on a Mac (PAD-2321)
NO_GAME_ON_MAC = ("Jersey Jack games do not run in the app on a Mac: they need their USB security key and Linux "
                  "devices a Mac cannot give them. Use the app on Windows or Linux for this, or try the modes on "
                  "the machine from a USB stick.")



def _has_stock(label):
    """PAD-2494: some of the title's own modes are changed (``.stock`` files): enough to go without a mode."""
    return bool(stock_files.files(CM.title_dir(label, seed=False)))


def _has_lights(label):
    """PAD-2139: the title has light shows of its own (its mode folder's lights.show)."""
    from ..plugins import maker_lights as ML
    try:
        return os.path.isfile(ML.path(CM.title_dir(label, seed=False)))
    except Exception:                                       # noqa: BLE001 - no folder: none
        return False

class JjpModesMixin(share("jjp", lambda: CM), own("jjp", lambda: CM), MyBlocksMixin):
    _jjp_label = ""
    _jjp_file = ""
    _jjp_proc = None
    _jjp_build_lines = None
    #: which job holds _jjp_proc: "build" or "stick" (one Linux job at a time)
    _jjp_job = ""
    _jjp_stick = None
    _jjp_stick_lines = None
    #: the code build (PAD-1384): {"running", "lines", "ok", "msg"}; _jjp_code_again: a change
    #: came in while it ran, so it runs once more
    _jjp_code = None
    _jjp_code_again = False
    #: Try it (PAD-1605): {"lines", "done", "ok", "msg"} and the runtime build's lines
    _jjp_try = None
    _jjp_pack = None        # PAD-1948: how the last pack added went
    _jjp_try_lines = None

    # ------------------------------------------------------------------ gate
    def _jjp_on(self):
        mfr = getattr(getattr(self, "window", None), "current_mfr", None)
        return bool(mfr is not None and getattr(mfr.capabilities, "jjp_modes", False))

    def _jjp_seed_defaults(self, label):
        """PAD-2140: put the Default Settings tab's changes for this title (the active preset,
        then the project's staged ones) in its mode folder as pad_defaults.seed, which the runtime
        writes on a fresh machine; removed when there are none.  Only when the selected card is
        this title, so another title's staging never lands here.  -> how many it carries."""
        card = self._jjp_card()
        if not (card.lower().endswith(".iso") and CM.label_for_card(card) == label):
            return 0
        want = None
        app = getattr(self, "app", None)
        proj = getattr(self.window, "write_assets_var", None)
        try:
            proj = (proj.get() if proj is not None else "").strip()
            if hasattr(app, "_defaults_for_run"):
                want = app._defaults_for_run(proj)
            from ..plugins.jjp import settings as JS
            n = JS.write_seed(label, want, log=self.log)
        except Exception as e:                              # noqa: BLE001
            self.log("JJP modes: the default settings could not be added (%s)." % e, "warning")
            return 0
        if n:
            self.log("JJP modes: %d default setting(s) and name(s) go with the modes." % n, "info")
        return n

    def _jjp_access_words(self, label, log=None):
        """PAD-2138: the spoken scores' words into the title's mode folder when its title.cfg asks for them
        (plugins/mode_access.py), so the build carries them."""
        from ..plugins import mode_access as MA
        try:
            return MA.sync(CM.title_dir(label), log=log or self.log, project=self.project(), title=(CM, label))
        except Exception as e:                              # noqa: BLE001
            self.log("JJP modes: the words for spoken scores and captions could not be made (%s)." % e, "warning")
            return 0

    def _jjp_card(self):
        """The selected card (Select card's path), or ""."""
        v = getattr(self.window, "extract_input_var", None)
        try:
            return (v.get() if v is not None else "").strip()
        except Exception:                                   # noqa: BLE001
            return ""

    def _jjp_hook_card(self):
        """Follow the selected card: another card is another title (PAD-1412)."""
        v = getattr(self.window, "extract_input_var", None)
        if v is None or v is getattr(self, "_jjp_card_hooked", None):
            return
        self._jjp_card_hooked = v

        def changed(*_a):
            if self._jjp_on() and getattr(self, "_visible", False):
                self._post(self.jjp_refresh)
        v.trace_add("write", changed)

    def _jjp_settings(self):
        s = getattr(self.app, "_settings", None)
        if not isinstance(s, dict):
            s = self.__dict__.setdefault("_jjp_local_settings", {})
            return s.setdefault(SETTINGS_KEY, {})
        d = s.get(SETTINGS_KEY)
        if not isinstance(d, dict):
            d = s[SETTINGS_KEY] = {}
        return d

    def _jjp_remember(self, kind, value):
        self._jjp_settings().setdefault(kind, {})[self._jjp_label] = value

    def _jjp_recall(self, kind):
        return (self._jjp_settings().get(kind) or {}).get(self._jjp_label, "")

    # ------------------------------------------------------------------ state
    def jjp_refresh(self):
        """Publish the whole JJP state (title list, the title's modes, the open form, check)."""
        titles = CM.titles()
        self._jjp_hook_card()
        card = self._jjp_card()
        label = CM.label_for_card(card)
        if label != self._jjp_label:
            # PAD-1412: the game is the selected card's - a new card is a new title
            self._jjp_label, self._jjp_file = label, ""
            self._jjp_build = self._jjp_stick = self._jjp_try = None
            self._jjp_pack = None
        st = {"on": True, "titles": titles, "label": self._jjp_label, "max": CM.MAX_MODES,
              "card": card, "card_name": os.path.basename(card),
              "groups": [{"title": g, "keys": list(ks)} for g, ks in CM.FORM_GROUPS],
              "title_keys": list(CM.TITLE_FORM), "fields": self._jjp_fields()}
        port = (CM.load_port(self._jjp_label) or {}) if self._jjp_label else {}
        title_store.quiet_form(st, port)                    # PAD-2488
        title_store.caption_form(st, port)                  # PAD-2489
        if self._jjp_label:
            title = next((t for t in titles if t["label"] == self._jjp_label), None)
            st["title"] = title
            st["can_run"] = bool(title and title["can_run"])
            if st["can_run"]:
                modes = NO.by_name(CM.list_modes(self._jjp_label), lambda m: m["name"])      # PAD-2265
                if self._jjp_file not in [m["file"] for m in modes]:
                    self._jjp_file = modes[0]["file"] if modes else ""
                st["modes"] = modes
                st["mode_groups"] = MG.load(CM.title_dir(self._jjp_label))   # PAD-2264
                st["open"] = self._jjp_file
                st["form"] = dict(CM.read_mode(self._jjp_label, self._jjp_file)) if self._jjp_file else {}
                st["kind"] = CM.mode_kind(self._jjp_label, self._jjp_file) if self._jjp_file else ""
                # PAD-2221: the mode maker's own notes on it, beside it as <name>.notes.md
                st["notes"] = MN.read_notes(MN.notes_path(CM.title_dir(self._jjp_label), self._jjp_file)) if self._jjp_file else ""
                st["blocks"] = self._jjp_blocks_state(port) if st["kind"] == "blocks" else None
                st["video"] = self._jjp_video_state() if st["kind"] == "video" else None   # PAD-1674
                from ..plugins.jjp import video_modes as JV
                st["video_place"] = JV.place(self._jjp_label)
                st["code"] = self._jjp_code_state()
                st["api"] = CM.api_header()
                st["title_cfg"] = dict(CM.read_title(self._jjp_label))
                st["field_shots"] = SP.placed(port, st["title_cfg"].get("shot_lamp", ""))   # PAD-2593: picked on the playfield
                st["music_modes"] = MSND.names_on_form(self)          # PAD-2492: sound_by_mode
                st["film"] = self._jjp_film_state()
                st["folder"] = CM.title_dir(self._jjp_label)
                st["names"] = {k: CM.names_for(port, k, st["folder"]) for k in (
                    "switches", "lamps", "sound", "font", "events", "after", "played",
                    "sound_or_file", "sound_file", "picture_file", "video_file", "coil_pulse", "coil_hold")}
                st["check"] = self._jjp_check_state()
                st["own"] = self._jjp_own()                              # PAD-2494: the game's own modes
                st["layout"] = self._jjp_layout()
                st["screens"] = self._jjp_screens_state()
                st["sounds"] = self._jjp_sounds_state(port)
                st["build"] = self._jjp_build_state()
                st["stick"] = self._jjp_stick_state()
                st["try"] = self._jjp_try_state()
                # PAD-1948: ready-made modes for this game, and how the last one added went
                st["packs"] = MP.list_packs(self._jjp_label)
                st["pack"] = getattr(self, "_jjp_pack", None)
        self.set(jjp=st)
        self._watch_show()                                  # PAD-2392: another mode may be open, or this one saved

    def _jjp_fields(self):
        """{key: {label, kind, default, choices}} for every key the form shows."""
        out = {}
        port = (CM.load_port(self._jjp_label) if self._jjp_label else None) or {}
        defaults = CM.title_defaults(self._jjp_label)       # PAD-2028: the menu hint names Action where there is one
        for k in list(CM.mk().KEYS) + [t for t in CM.mk().TITLE_KEYS if t != "game"]:
            kind = CM.key_kind(k)
            choices = list(kind) if isinstance(kind, tuple) else []
            default = defaults.get(k, "")
            if k == "game_modes" and port.get("engine") == "proc":
                # PAD-1365: no Mode class to hold off (The Wizard of Oz): a game mode pauses ours
                choices, default = [c for c in choices if c != "hold"], "pause"
            out[k] = CM.GF.field(k, {"label": CM.LABELS.get(k, k), "kind": "choice" if choices else kind,
                                     "choices": choices, "default": default}, hold=port.get("engine") != "proc")
        return out

    def _jjp_blocks_state(self, port):
        """The open blocks mode: its program, the names the editor offers, what is wrong with it
        and the C++ it makes (PAD-1384)."""
        folder = CM.title_dir(self._jjp_label)
        prog, mine = self._mine_open("jjp", self._jjp_file, CM.read_blocks(self._jjp_label, self._jjp_file))   # PAD-2711
        choices = dict(CM.blocks_names(port, folder), mine=mine)
        choices["playfield_rpc"] = "modes.jjp_blocks_playfield"   # PAD-2041
        choices["field_shots"] = SP.placed(port, CM.read_title(self._jjp_label).get("shot_lamp", ""))   # PAD-2574
        try:
            with open(CM.code_path(self._jjp_label, self._jjp_file), encoding="utf-8") as f:
                cpp = f.read()
        except OSError:
            cpp = ""
        names = {"switches": choices["shots"], "lamps": choices["lamps"], "sound": choices["sounds"],
                 "coil_pulse": choices["coils"], "files": choices["own_sounds"] + choices["own_clips"],
                 "drops": choices["drops"]}
        try:                                    # PAD-2040: its own operator-menu rows, for a Setting value
            rows = CM.read_mode(self._jjp_label, self._jjp_file).get("setting") or ""
        except OSError:
            rows = ""
        rows = rows if isinstance(rows, list) else str(rows).splitlines()
        choices["settings"] = [r.split("|")[0].strip() for r in rows if r.split("|")[0].strip()]
        # PAD-2240: the title's other blocks modes, which a Start or End the mode block may name (by file, no .mode)
        choices["modes"] = [{"slug": m["file"][:-5], "name": m["name"]} for m in NO.by_name(CM.list_modes(self._jjp_label), lambda m: m["name"])
                            if m["file"] != self._jjp_file]                 # PAD-2240: Start / End another mode
        names["modes"] = [m["slug"] for m in choices["modes"]]
        marks = []
        return {"program": prog, "choices": choices, "cpp": cpp,
                "problems": CM.BM.problems(prog, names, marks=marks),
                "marks": [dict(m, kind="problem") for m in marks if m["paths"]],   # PAD-2223
                "code": CM.code_of(self._jjp_label, self._jjp_file)}

    def _jjp_code_state(self):
        c = dict(self._jjp_code or {})
        c["stale"] = [code for _f, code in CM.code_stale(self._jjp_label)] if self._jjp_label else []
        return c

    def _jjp_check_state(self):
        try:
            modes, problems = CM.check(self._jjp_label)
        except Exception as e:                              # noqa: BLE001
            return {"ok": False, "problems": [str(e)], "n": 0}
        return {"ok": not problems, "problems": problems, "n": len(modes),
                "when": time.strftime("%H:%M:%S")}

    def _jjp_sounds_state(self, port):
        folder = self._jjp_recall("sounds") or self._jjp_guess_sounds()
        idx = CM.sound_index(folder) if folder else {}
        have = [n for n in port.get("sounds") or () if CM.sound_file(idx, n)] if idx else []
        return {"folder": folder or "", "have": have, "total": len(port.get("sounds") or ())}

    def _jjp_guess_sounds(self):
        """The JJP project (Extract output) when it is this title's extract: its
        .extract_source.json names an input whose file name is the title's label."""
        try:
            folder = self.project()
        except Exception:                                   # noqa: BLE001
            folder = ""
        if not folder or not os.path.isdir(folder):
            return ""
        src = os.path.join(folder, ".extract_source.json")
        try:
            import json
            with open(src, encoding="utf-8") as f:
                name = (json.load(f).get("input_name") or "")
        except (OSError, ValueError):
            return ""
        return folder if name.lower().startswith(self._jjp_label.lower()) else ""

    def _jjp_build_state(self):
        card = self._jjp_card()
        if not (card.lower().endswith(".iso") and CM.label_for_card(card) == self._jjp_label):
            card = ""
        iso = self._jjp_recall("iso") or card or CM.find_stock_iso(self._jjp_label, self._jjp_iso_folders())
        out = self._jjp_recall("out") or (CM.default_out(iso, self._jjp_out_folder(iso)) if iso else "")
        b = dict(getattr(self, "_jjp_build", None) or {})
        b.update({"iso": iso, "out": out, "running": self._jjp_proc is not None and self._jjp_job == "build",
                  "busy": self._jjp_proc is not None})
        return b

    def _jjp_iso_folders(self):
        """Where a stock ISO is looked for: the Select card pick's folder, then the library."""
        out = []
        for attr in ("extract_input_var",):
            v = getattr(self.window, attr, None)
            try:
                p = v.get().strip() if v is not None else ""
            except Exception:                               # noqa: BLE001
                p = ""
            if p:
                out.append(p if os.path.isdir(p) else os.path.dirname(p))
        out += [r"D:\Pinball\images\JJP"] if sys.platform == "win32" else []
        return out

    def _jjp_out_folder(self, iso):
        """The Write tab's output folder, else the ISO's own - never the image library, which the
        build refuses to write into (mkmulticard.FORBIDDEN_OUTPUT_PREFIXES)."""
        cands = []
        v = getattr(self.window, "write_output_var", None)
        try:
            cands.append(v.get().strip() if v is not None else "")
        except Exception:                                   # noqa: BLE001
            pass
        cands += [os.path.dirname(iso), os.path.join(os.path.expanduser("~"), "Documents")]
        for d in cands:
            n = (d or "").replace("\\", "/").lower()
            if d and os.path.isdir(d) and not n.startswith("d:/pinball/images"):
                return d
        return os.path.expanduser("~")

    def _jjp_publish(self, **parts):
        st = dict(self.get("jjp") or {})
        st.update(parts)
        self.set(jjp=st)
        self._watch_show()                                  # PAD-2392: another mode may be open, or this one saved

    def _jjp_need(self):
        if not self._jjp_label:
            raise ValueError("select a Jersey Jack card first")
        return self._jjp_label

    # ------------------------------------------------------------------ rpcs
    @rpc
    def jjp_open(self, fn):
        self._jjp_file = os.path.basename(fn or "")
        self.jjp_refresh()

    @rpc
    def jjp_new(self, name="New Mode", how="form"):
        """A new mode (PAD-1384: made with blocks, in C++ or with the form)."""
        self._jjp_file = CM.new_mode(self._jjp_need(), (name or "New Mode").strip() or "New Mode", how or "form")
        self.jjp_refresh()
        if how in ("blocks", "cpp"):
            self.jjp_build_code()
        return self._jjp_file

    # ------------------------------------------------------------------ video modes (PAD-1674)
    @rpc
    def jjp_new_video_mode(self, name="My video mode", kind=None):
        """New mode's Video mode way: the document (one ready-made phase when ``kind`` is given) in the title's
        mode folder and the .mode that plays it, opened in the Video modes editor."""
        from ..plugins.jjp import video_modes as JV
        label = self._jjp_need()
        slug, fn = JV.new_video_mode(label, (name or "").strip() or "My video mode", kind or None)
        self._jjp_file = fn
        self.jjp_refresh()
        self._jjp_open_editor(label, slug)
        return fn

    @rpc
    def jjp_open_video(self):
        """The open mode's video mode, in the Video modes editor (its game: phases, art, sounds, Play)."""
        label = self._jjp_need()
        slug = CM.read_mode(label, self._jjp_file).get("video_mode", "") if self._jjp_file else ""
        if not slug:
            raise ValueError("This mode plays no video mode")
        return self._jjp_open_editor(label, slug)

    def _jjp_open_editor(self, label, slug):
        vm = self.window.service("vmodes")
        if vm is None:
            return False
        vm.use_jjp(label)
        vm.refresh()
        vm.select(slug)
        self.window.select_tab("vmodes")
        return True

    def _jjp_video_state(self):
        """The open video mode: its document's title and phases, how it was last built, the cabinet's buttons."""
        from ..plugins.jjp import video_modes as JV
        label = self._jjp_label
        slug = CM.read_mode(label, self._jjp_file).get("video_mode", "")
        out = {"slug": slug, "title": slug, "phases": 0, "built": None, "place": JV.place(label), "broken": ""}
        try:
            from ..core.video_mode import document as D
            doc = D.load(JV.doc_path(label, slug))
            out.update(title=doc.get("title") or slug, phases=len(doc.get("phases") or []))
        except Exception as e:                              # noqa: BLE001 - said on the page
            out["broken"] = str(e)[:300]
        try:
            with open(os.path.join(JV.doc_dir(label, slug), JV.STAMP_DIR, "build.json"), encoding="utf-8") as f:
                out["built"] = json.load(f)
        except (OSError, ValueError):
            pass
        return out

    @rpc
    def jjp_notes_save(self, text, fn=""):
        """PAD-2221: the Notes page's text, written as the open mode's notes. *fn* is the mode it was typed
        for: one opened since is left alone. ``{"ok", "error", "notes"}``."""
        if not self._jjp_label or not self._jjp_file or (fn and os.path.basename(fn) != self._jjp_file):
            return {"ok": False, "error": "That mode is not open.", "notes": ""}
        res = MN.save(MN.notes_path(CM.title_dir(self._jjp_label), self._jjp_file), text)
        self._jjp_publish(notes=res["notes"])
        return res

    @rpc
    def jjp_group(self, op, args=None):
        """PAD-2264: a change to the list's folders (core.mode_groups.act): ``set``, ``remove`` or ``move``."""
        res = MG.act(CM.title_dir(self._jjp_label) if self._jjp_label else "", op, args)
        self._jjp_publish(mode_groups=res["groups"])
        return res

    @rpc
    def jjp_duplicate(self):
        if self._jjp_file:
            self._jjp_file = CM.duplicate_mode(self._jjp_need(), self._jjp_file)
        self.jjp_refresh()
        if self._jjp_file and CM.code_of(self._jjp_label, self._jjp_file):
            self.jjp_build_code()

    # ------------------------------------------------------------------ packs (PAD-1948)
    @rpc
    def jjp_add_pack(self, pack):
        """Add a ready-made mode (tools/jjp_emu/modes/packs) to the person's modes for this game.
        The game's own pictures and videos it uses come from their extract of the game."""
        label = self._jjp_need()
        extract = self._jjp_recall("sounds") or self._jjp_guess_sounds()
        if not extract or not os.path.isdir(extract):
            extract = self.window.ask_folder("jjp_modes_sounds", "Pick this game's extract folder")
            if not extract:
                return None
            self._jjp_remember("sounds", extract)
        res = MP.add_pack(label, pack, extract)
        self._jjp_pack = {"id": os.path.basename(pack or ""), "name": res["name"], "ok": res["ok"],
                          "kept": res["kept"], "missing": res["missing"], "extract": extract}
        if res["ok"] and res["modes"]:
            self._jjp_file = res["modes"][0]
        self.jjp_refresh()
        if res["ok"] and self._jjp_file and CM.code_of(label, self._jjp_file):
            self.jjp_build_code()
        return res["ok"]

    # ------------------------------------------------------------------ C++ and blocks (PAD-1384)
    @rpc
    def jjp_code_text(self):
        """The open mode's C++ (CEditor's read)."""
        try:
            return {"text": CM.read_code(self._jjp_need(), self._jjp_file),
                    "file": os.path.basename(CM.code_path(self._jjp_label, self._jjp_file))}
        except (OSError, ValueError) as e:
            return {"text": "", "error": str(e)}

    @rpc
    def jjp_code_save(self, text):
        try:
            CM.write_code(self._jjp_need(), self._jjp_file, text or "")
        except (OSError, ValueError) as e:
            return {"ok": False, "error": str(e)}
        self._jjp_publish(check=self._jjp_check_state(), code=self._jjp_code_state())
        self.jjp_build_code()
        return {"ok": True}

    def _jjp_sheet_source(self):
        """PAD-2041: the Rules sheet of this title's modes (webui/modes_sheet.py); None with no title open."""
        from .modes_sheet import _MakerSheet
        if not self._jjp_label:
            return None
        title = next((t for t in CM.titles() if t["label"] == self._jjp_label), None) or {}
        return _MakerSheet(CM, self._jjp_label, title.get("name") or "")

    @rpc
    def jjp_blocks_script(self, program):
        """PAD-2041: the Script page's text for this blocks mode. ``{"text"}``."""
        return MV.script_text(CM.BM, program)

    @rpc
    def jjp_blocks_read_script(self, text):
        """PAD-2041: the program typed script text is: ``{"program"}``, or ``{"error", "line"}``."""
        return MV.read_script(CM.BM, text)

    @rpc
    def jjp_blocks_playfield(self):
        """PAD-2041: the Playfield page's field. PAD-2574: the lamps and shots at their places, where PAD has them."""
        label = getattr(self, "_jjp_label", "")
        return MV.shot_playfield(CM.load_port(label) if label else None, CM.read_title(label).get("shot_lamp", "") if label else "",
                                 "PAD doesn't know where this game's lights sit yet, so its shots and light shows can't be "
                                 "drawn here. They still play on the machine. Pick shots from the list.")

    @rpc
    def jjp_blocks_save(self, fn, program):
        """The Blocks editor's whole program (after each change): saved, its C++ written again,
        built.  *fn* is the mode it was made for: one opened since is left alone."""
        label = self._jjp_need()
        if os.path.basename(fn or "") != self._jjp_file:
            return
        program = self._mine_saved("jjp", self._jjp_file, program or {})   # PAD-2711
        CM.save_blocks(label, self._jjp_file, program)
        self._blocks_clock("jjp", label, CM, self._jjp_file, program)          # PAD-2665
        self._change_saved("jjp", label, CM.read_mode(label, self._jjp_file).get("name") or self._jjp_file)   # PAD-2746
        port = CM.load_port(label) or {}
        self._jjp_publish(form=dict(CM.read_mode(label, self._jjp_file)), blocks=self._jjp_blocks_state(port), check=self._jjp_check_state(),
                          code=self._jjp_code_state())
        self.jjp_build_code()

    @rpc
    def jjp_blocks_to_cpp(self):
        """Edit as C++ (one way): the blocks mode becomes a C++ mode for good."""
        from . import compat
        if not compat.messagebox.askyesno(
                "Edit as C++", "Turn this mode into C++ for good? Its blocks are kept beside it as a "
                "backup, but C++ can't be turned back into blocks."):
            return
        CM.blocks_to_cpp(self._jjp_need(), self._jjp_file)
        self.jjp_refresh()

    @rpc
    def jjp_open_api(self):
        """The C++ API (jjp_mode.h) in the system's editor (the Stern tab's open_sdk_doc)."""
        self.open_path(CM.api_header())
        return True

    @rpc
    def jjp_build_code(self):
        """Build every changed mode's C++ in the app's Linux (one build at a time: a change while
        one runs builds once more after it)."""
        label = self._jjp_need()
        if not CM.code_stale(label):
            self._jjp_publish(code=self._jjp_code_state(), check=self._jjp_check_state())
            return
        if self._jjp_code and self._jjp_code.get("running"):
            self._jjp_code_again = True
            return
        self._jjp_code = {"running": True, "lines": [], "ok": False, "msg": "Building the C++..."}
        self._jjp_code_again = False
        self._jjp_publish(code=self._jjp_code_state())
        threading.Thread(target=self._jjp_code_worker, args=(label, self.jjp_code_argv(label)),
                         daemon=True, name="jjp-modes-code").start()

    def jjp_code_argv(self, label):
        from . import multiboot_core as MC
        return MC.root_command(CM.code_args(label, MC.wsl))

    # ------------------------------------------------------------------ the Mac's container (PAD-2321)
    @contextlib.contextmanager
    def _jjp_toolbox(self, paths, reads, lines=None, tick=None):
        """The app's Linux, ready for one run: on a Mac the container is started when it is not up
        and kept up until the run is over (multiboot_docker.acquire); elsewhere nothing to do.
        *paths* is every file and folder the run touches, *reads* the files it reads; *lines* and
        *tick* show the first set-up's progress and make it cancelable.  Worker thread only."""
        from . import multiboot_core as MC
        from . import multiboot_docker as D
        if not D.enabled():
            yield
            return
        job = lines is not None
        last = [0.0]

        def say(line):
            for ln in str(line).splitlines() if job else ():
                if ln.strip():
                    lines.append(ln.rstrip())
            if job and time.time() - last[0] > 0.5:
                last[0] = time.time()
                self.ctx.loop.post(tick)

        def cancelled():
            return job and bool(getattr(self, "_jjp_cancelled", False))
        if job:
            self._jjp_preparing = True
        try:
            say("Getting the Linux toolbox ready (the first time takes a few minutes)...")
            release = D.acquire(paths, reads, MC.rig_repo_dir(), log=say, cancelled=cancelled)
        except D.Cancelled:
            raise _Stop("Canceled.") from None
        except (D.Unshared, D.Unreadable, D.Busy) as e:
            raise _Stop(str(e)) from None
        except Exception as e:                              # noqa: BLE001
            said = [ln.strip() for ln in str(e).splitlines() if ln.strip()]
            raise _Stop(" ".join([said[0], said[-1]] if len(said) > 1 else said)
                        or "The Linux toolbox did not start.") from None
        finally:
            if job:
                self._jjp_preparing = False
        try:
            if cancelled():
                raise _Stop("Canceled.")
            yield
        finally:
            release()

    @staticmethod
    def _jjp_resolved(argv):
        """*argv* as it is run: a callable resolved (worker thread), and on a Mac a file the
        container cannot read named by its copy."""
        from . import multiboot_docker as D
        if callable(argv):
            argv = argv([])
        return D.remap_argv(argv) if D.enabled() else argv

    def _jjp_cancel(self, job, pattern):
        """Cancel the *job* that is running: its Linux tool, or a Mac's container still being set up."""
        p = self._jjp_proc
        if self._jjp_job != job or p is None:
            return
        if p is True:
            if getattr(self, "_jjp_preparing", False):
                from . import multiboot_docker as D
                self._jjp_cancelled = True
                threading.Thread(target=D.cancel_build, daemon=True).start()
            return
        self._jjp_cancelled = True
        # the tool runs inside Linux as root: stopping wsl.exe leaves it running, so it is
        # asked to stop there (it unmounts and deletes its scratch on SIGTERM), then wsl.exe
        threading.Thread(target=self._jjp_stop_linux, args=(p, pattern), daemon=True).start()

    def _jjp_code_worker(self, label, argv):
        lines = []
        try:
            kw = {}
            if sys.platform == "win32":
                kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            with self._jjp_toolbox([CM.modes_root()], ()):
                r = subprocess.run(self._jjp_resolved(argv), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   text=True, encoding="utf-8", errors="replace", timeout=900, **kw)
            lines = [ln.rstrip() for ln in (r.stdout or "").splitlines() if ln.strip()]
            ok = r.returncode == 0
            msg = "Built." if ok else "The C++ did not build: see the lines below."
        except _Stop as e:
            ok, msg = False, str(e)
        except Exception as e:                              # noqa: BLE001
            ok, msg = False, "The C++ build could not start: %s" % e
        self.ctx.loop.post(self._jjp_code_end, label, ok, msg, lines)

    def _jjp_code_end(self, label, ok, msg, lines):
        self._jjp_code = {"running": False, "ok": ok, "msg": msg, "lines": lines[-40:]}
        if not ok:
            self.log("JJP modes: " + msg, "error")
        if label != self._jjp_label:
            return
        self._jjp_publish(code=self._jjp_code_state(), check=self._jjp_check_state(),
                          modes=CM.list_modes(label))
        if self._jjp_code_again:
            self._jjp_code_again = False
            self.jjp_build_code()

    @rpc
    def jjp_delete(self):
        if not self._jjp_file:
            return
        from . import compat
        name = (CM.read_mode(self._jjp_label, self._jjp_file).get("name") or self._jjp_file)
        if not compat.messagebox.askyesno("Delete mode", "Delete the mode \"%s\"?" % name):
            return
        CM.delete_mode(self._jjp_label, self._jjp_file)
        self._jjp_file = ""
        self.jjp_refresh()
        return True

    @rpc
    def jjp_set(self, key, value):
        """One field of the open mode (saved at once), or of title.cfg when the key is a title
        key (``title:<key>``)."""
        label = self._jjp_need()
        value = "" if value is None else str(value).strip()
        if key.startswith("title:"):
            k = key[6:]
            vals = CM.read_title(label)
            vals[k] = value
            CM.write_title(label, vals)
        else:
            if not self._jjp_file:
                raise ValueError("no mode open")
            if CM.key_kind(key) is None or key in CM.NOT_ON_FORM:
                raise ValueError("unknown key %s" % key)
            vals = CM.read_mode(label, self._jjp_file)
            vals[key] = value
            CM.write_mode(label, self._jjp_file, vals)
        self._change_saved("jjp", label, (CM.read_mode(label, self._jjp_file).get("name") if self._jjp_file else "")
                           or self._jjp_file or "The title")       # PAD-2746
        self._jjp_publish(form=dict(CM.read_mode(label, self._jjp_file)) if self._jjp_file else {},
                          title_cfg=dict(CM.read_title(label)), modes=CM.list_modes(label),
                          check=self._jjp_check_state(), layout=self._jjp_layout())

    # ------------------------------------------------------------------ the layout editor (PAD-1515)
    def _jjp_layout(self):
        """The layout editor's screens: the open mode's screen and progress board, and title.cfg's
        mode screen (every mode's defaults) and attract game type menu (core/screen_layout.py)."""
        label = self._jjp_label
        if not label:
            return {}
        folder = CM.title_dir(label)
        title = dict(CM.read_title(label))
        defaults = CM.title_defaults(label)
        form = dict(CM.read_mode(label, self._jjp_file)) if self._jjp_file else {}
        types = []
        for m in CM.list_modes(label):
            gt = (CM.read_mode(label, m["file"]).get("game_type") or "").strip()
            if gt:
                types.append(gt)
        out = {"size": list(SL.SCREEN),
               "backdrops": SL.backdrops(folder, self._jjp_recall("layout_backdrops") or ()),
               "title_mode": SL.mode_screen({}, title, folder, scope="title", defaults=defaults),
               "game": SL.game_screen(folder, title, self.__dict__.get("_jjp_screen_label", "")),
               "menu": SL.game_menu(title, types, folder, defaults=defaults)}
        if self._jjp_file:
            # parity: dispatch, the Wizard of Oz has no Mode timer: the runtime's own clock ends at 0
            zero = (CM.load_port(label) or {}).get("engine") != "proc"
            out["mode"] = SL.mode_screen(form, title, folder, scope="mode", defaults=defaults, zero=zero)
            if (form.get("progress") or "").strip():
                out["progress"] = SL.progress_board(form, folder)
        return out

    @rpc
    def jjp_place(self, scope, key, box):
        """A box dragged in the layout editor: ``key`` of the open mode (``scope`` "mode") or of
        title.cfg ("title") set to ``box`` ([x, y, w, h], % of its parent); ``box`` None puts the
        default place back.  ``progress#<i>`` is progress line i's own box."""
        label = self._jjp_need()
        b = SL.clamp_box(box) if box is not None else None
        if key.startswith("screen#"):                 # a part of the game's own screen: screen#<census>#<name>#<i>
            _, census, name, _i = key.split("#", 3)
            if b is None:
                return self.jjp_screen_part(name, "back")
            c = next((c for c in SL.censuses(CM.title_dir(label)) if c["label"] == census), None)
            if not c:
                raise ValueError("no census of the game's screen called %s" % census)
            move = SL.move_for(SL.read_census(c["json"]), name, b)
            return self._jjp_screen_write(SL.with_screen_line(CM.read_title(label), name, move=move))
        if key.startswith("progress#"):
            if scope != "mode" or not self._jjp_file:
                raise ValueError("no mode open")
            old = CM.read_mode(label, self._jjp_file).get("progress")
            return self.jjp_set("progress", SL.progress_with_box(old, int(key[9:]), b))
        if key not in SL.BOX_KEYS:
            raise ValueError("not a place the layout editor sets: %s" % key)
        return self.jjp_set(("title:" if scope == "title" else "") + key, SL.box_text(b) if b else "")

    @rpc
    def jjp_backdrop_browse(self):
        """A picture or video from anywhere to lay out over (a frame of an extracted attract video, a
        photo of the machine's screen): remembered for the title, its path returned."""
        self._jjp_need()
        p = self.window.ask_open("jjp_layout_backdrop", "Pick a picture or video to lay out over",
                                 filetypes=[("Pictures and videos", " ".join("*" + e for e in SL.PICTURE_EXTS + SL.VIDEO_EXTS)),
                                            ("All files", "*.*")])
        if not p:
            return ""
        have = [x for x in (self._jjp_recall("layout_backdrops") or []) if x != p]
        self._jjp_remember("layout_backdrops", [p] + have[:7])
        self._jjp_publish(layout=self._jjp_layout())
        return p

    @rpc
    def jjp_place_many(self, scope, items):
        """Several dragged boxes at once ([[key, box], ...]): a group of the game's parts in one write."""
        label = self._jjp_need()
        parts = [(k, b) for k, b in items if str(k).startswith("screen#")]
        for k, b in items:
            if not str(k).startswith("screen#"):
                self.jjp_place(scope, k, b)
        if not parts:
            return
        title = CM.read_title(label)
        lines = {k: title.get(k, "") for k in SL.SCREEN_KEYS}
        cs = {c["label"]: c for c in SL.censuses(CM.title_dir(label))}
        for key, box in parts:
            _, census, name, _i = key.split("#", 3)
            if census not in cs:
                raise ValueError("no census of the game's screen called %s" % census)
            move = SL.move_for(SL.read_census(cs[census]["json"]), name, SL.clamp_box(box))
            lines = SL.with_screen_line(lines, name, move=move)
        self._jjp_screen_write(lines)

    def _jjp_screen_write(self, lines):
        label = self._jjp_need()
        vals = CM.read_title(label)
        vals.update(lines)
        CM.write_title(label, vals)
        self._jjp_publish(title_cfg=dict(CM.read_title(label)), check=self._jjp_check_state(), layout=self._jjp_layout())

    @rpc
    def jjp_screen_part(self, name, action):
        """A part of the game's own screen: ``hide`` it, ``show`` it again, or put it ``back`` where the
        game draws it (its move and its hide taken away)."""
        title = CM.read_title(self._jjp_need())
        if action == "hide":
            lines = SL.with_screen_line(title, name, hide=True)
        elif action == "show":
            lines = SL.with_screen_line(title, name, hide=False)
        elif action == "back":
            lines = SL.with_screen_line(title, name, move=(0, 0, 1), hide=False)
        else:
            raise ValueError("no such action %s" % action)
        self._jjp_screen_write(lines)

    # ---------------------------------------------- Show it in the game (PAD-1515)
    @staticmethod
    def _jjp_need_a_pc():
        from . import multiboot_docker as D
        # parity: a Mac's container has no USB, so no security key, and none of the game's Linux devices
        if D.enabled():
            raise ValueError(NO_GAME_ON_MAC)

    def jjp_screens_argv(self, iso, runtime):
        """The screens run's argv, as root in the app's Linux (see jjp_build_argv)."""
        from . import multiboot_core as MC
        return MC.root_command(CM.screens_args(iso, runtime, self._jjp_label, MC.wsl, self._jjp_file), exe="bash")

    def _jjp_screens_state(self):
        s = dict(getattr(self, "_jjp_screens", None) or {})
        s["running"] = self._jjp_job == "screens"
        s["iso"] = (self._jjp_build_state() or {}).get("iso") or ""
        return s

    @rpc
    def jjp_show_in_game(self):
        """The game's own screens for the layout editor: the stock ISO (Build's) booted hidden and
        muted on the app's emulator with this title's modes; a census in attract and with a ball in
        play names every part it draws (jjpmodes.c, tools/jjp_emu/jjpscreens.sh).  The runtime is
        built for the ISO first when it has not been (the USB stick's, kept per ISO)."""
        self._jjp_need_a_pc()
        label = self._jjp_need()
        if self._jjp_proc is not None:
            raise ValueError("a build, a stick or a screens run is going")
        iso = (self._jjp_build_state() or {}).get("iso") or ""
        if not iso or not os.path.isfile(iso):
            raise ValueError("Pick the stock install ISO of %s under Build first: the game runs from it"
                             % CM.display_name(label))
        runtime = CM.runtime_path(iso)
        steps = []
        if not os.path.isfile(runtime):
            os.makedirs(os.path.dirname(runtime), exist_ok=True)
            steps.append(("Building the runtime for %s..." % os.path.basename(iso), self.jjp_runtime_argv(iso, runtime)))
        steps.append(("Running the game, hidden and muted...", self.jjp_screens_argv(iso, runtime)))
        self._jjp_screens_lines = []
        self._jjp_screens = {"lines": [], "done": False, "ok": False, "msg": steps[0][0], "started": time.time()}
        self._jjp_proc = True
        self._jjp_job = "screens"
        self._jjp_publish(screens=self._jjp_screens_state())
        threading.Thread(target=self._jjp_screens_worker, args=(steps,), daemon=True, name="jjp-screens").start()

    def _jjp_screens_worker(self, steps):
        ok, msg = False, ""
        try:
            for say, argv in steps:
                self._jjp_screens_lines.append(say)
                rc = self._jjp_stream(argv, self._jjp_screens_lines, self._jjp_screens_tick)
                if getattr(self, "_jjp_cancelled", False):
                    msg = "Stopped."
                    break
                if rc != 0:
                    refused = [ln for ln in self._jjp_screens_lines if ln.startswith("refused:")]
                    msg = (refused[-1][len("refused:"):].strip() if refused
                           else "It stopped (exit %d): %s" % (rc, self._jjp_screens_lines[-1]))
                    break
            else:
                ok, msg = True, "The game's screens are in: drag its parts where you want them."
        except Exception as e:                              # noqa: BLE001
            msg = "It could not start: %s" % e
        self.ctx.loop.post(self._jjp_screens_end, ok, msg)

    def _jjp_screens_tick(self):
        if self._jjp_screens is None:
            return
        self._jjp_screens["lines"] = list(self._jjp_screens_lines[-10:])
        self._jjp_screens["msg"] = self._jjp_screens_lines[-1] if self._jjp_screens_lines else ""
        self._jjp_publish(screens=self._jjp_screens_state())

    def _jjp_screens_end(self, ok, msg):
        self._jjp_proc = None
        self._jjp_job = ""
        self._jjp_cancelled = False
        self._jjp_screens = dict(self._jjp_screens or {})
        self._jjp_screens.update({"lines": list((self._jjp_screens_lines or [])[-10:]), "done": True, "ok": ok, "msg": msg,
                                  "secs": int(time.time() - self._jjp_screens.get("started", time.time()))})
        if ok:
            self.__dict__["_jjp_screen_label"] = "game"
        self.log("JJP modes: " + msg, "info" if ok else "error")
        self._jjp_publish(screens=self._jjp_screens_state(), layout=self._jjp_layout())

    # ------------------------------------------------------------------ Try it (PAD-1605)
    def _jjp_try_state(self):
        t = dict(getattr(self, "_jjp_try", None) or {})
        t["running"] = self._jjp_job == "try"
        t["busy"] = self._jjp_proc is not None
        t["iso"] = (self._jjp_build_state() or {}).get("iso") or ""
        t["have"] = self.window.service("emulate_jjp") is not None
        return t

    @rpc
    def jjp_try(self):
        """The Modes tab's Try it (:meth:`_jjp_try_start`)."""
        if self._change_press("jjp", self._jjp_need()):     # PAD-2746: a change is going into the game that is up
            return True
        return self._jjp_try_start()

    def _jjp_room_lines(self, label, runtime):
        """PAD-2616: the file with how the drawn room knows this title's jackpots, or ``""``: beside the built runtime, as
        the rig takes the title's own folder, which is what an install disc carries too."""
        folder = runtime + ".room"
        path = os.path.join(folder, "scorefeed.cfg")
        try:
            os.makedirs(folder, exist_ok=True)
            if os.path.isfile(path):
                os.remove(path)
            JRL.room_into(label, folder)
        except OSError as e:
            self.log("JJP modes: the drawn room will not see this run's jackpots: %s" % e, "warning")
        return path if os.path.isfile(path) else ""

    def _jjp_try_start(self, room=False):
        """These modes in the Emulate tab: the stock ISO (Build's) started there with the mode
        runtime and the mode folder preloaded, for that start only, as on Spike 2 and Spooky.
        The runtime is built for the ISO first when it has not been (the stick's, kept per ISO).
        -> True when the start was handed over, False while the runtime is being built.
        *room*: the Room lights page's start (PAD-2616), which needs no mode."""
        self._jjp_need_a_pc()
        label = self._jjp_need()
        if self._jjp_proc is not None:
            raise ValueError("a build, a stick or a screens run is going")
        iso = (self._jjp_build_state() or {}).get("iso") or ""
        if not iso or not os.path.isfile(iso):
            raise ValueError("Pick the stock install ISO of %s under Build first: the game runs from it"
                             % CM.display_name(label))
        self._jjp_access_words(label)
        seeded = self._jjp_seed_defaults(label)
        modes, problems = CM.check(label)
        if problems:
            raise ValueError("Fix the %d problem(s) the check found first" % len(problems))
        from ..plugins import mode_clips as _MC, mode_themes as _MT
        if not room and not modes and not _has_stock(label) and not JSF.wanted(label) and not JRL.wanted(label) and not seeded and not _has_lights(label) \
                and not _MC.wanted(CM.title_dir(label, seed=False)) and not _MT.wanted(CM.title_dir(label, seed=False)):   # PAD-2101 feed, PAD-2140 seed, PAD-2135 clips, PAD-2139 light shows, PAD-2529 room lights: each alone goes too
            raise ValueError("Make a mode or a light show first. Or turn on the score feed or the room lights on the Network tab, or add random clips on the Video tab or a theme on the Themes tab and Write the card")
        if (self._jjp_code or {}).get("running") or CM.code_stale(label):
            self.jjp_build_code()
            raise ValueError("A mode's C++ is being built: Try it again once Check says it is built")
        if self.window.service("emulate_jjp") is None:
            raise ValueError("the Emulate tab is not in this app")
        runtime = CM.runtime_path(iso)
        have = os.path.isfile(runtime)
        watch = BW.Watched()                    # PAD-2392: the blocks modes say which block runs
        try:
            stale = CM.stage_watch(label, watch, self._trial_modes(("jjp", label)))
        except OSError as e:                    # no room for it, a file held open: the modes play without it
            self.log("JJP modes: the running blocks will not light up: %s" % e, "warning")
            watch, stale = BW.Watched(), False
        if have and not stale:
            return self._jjp_try_hand_over(label, iso, runtime, watch)
        os.makedirs(os.path.dirname(runtime), exist_ok=True)
        self._jjp_try_lines = []
        self._jjp_try = {"lines": [], "done": False, "ok": False, "started": time.time(),
                         "msg": ("Building your blocks modes for the emulator..." if have else
                                 "Building the mode runtime for %s (once for this ISO)..." % os.path.basename(iso))}
        self._jjp_proc = True
        self._jjp_job = "try"
        self._jjp_publish(**{"try": self._jjp_try_state(), "build": self._jjp_build_state()})
        threading.Thread(target=self._jjp_try_worker, args=(label, iso, runtime, None if have else self.jjp_runtime_argv(iso, runtime),
                                                                watch, self.jjp_watch_argv(label) if stale else None),
                         daemon=True, name="jjp-modes-try").start()
        return False

    def jjp_watch_argv(self, label):
        """The watched modes' build, as :meth:`jjp_code_argv` (PAD-2392)."""
        from . import multiboot_core as MC
        return MC.root_command(CM.watch_args(label, MC.wsl))

    def _jjp_try_hand_over(self, label, iso, runtime, watch=None):
        emu = self.window.service("emulate_jjp")
        if emu is None or not hasattr(emu, "launch_iso"):
            raise ValueError("the Emulate tab is not in this app")
        self.window.select_tab("emulate_jjp")
        modes = (runtime, CM.title_dir(label))
        watch = watch or BW.Watched()
        began = self._jjp_change_now(label)
        for fn in CM.watch_built(label, watch):
            self.log("JJP modes: %s plays, but its running blocks will not light up: that build of it failed" % fn, "warning")
        if self._trial_unbuilt(("jjp", label), watch.files.values()):       # PAD-2665
            raise ValueError(TRIAL_UNBUILT)
        if watch.modes:
            watch.mark(CM.watch_dir(label), self._bot_fast)
            modes += (CM.watch_dir(label),)
        room = self._jjp_room_lines(label, runtime)
        ok = bool(emu.launch_iso(iso, modes=modes, **({"room": room} if room else {})))
        if ok:
            self._watch_begin("jjp", label, watch, rig_helper(jjpc, watch.run),
                            clocks=self._run_clocks("jjp", label, CM))
            if began is not None and began.blocks.keys() == watch.modes.keys():     # one that did not build: not watched
                self._change_begin("jjp", label, began, lambda _folder, watched: self._jjp_change_now(label, watched),
                                   build=lambda key, text: self._jjp_change_build(label, watch.files[key], text))
        self._jjp_try = {"done": True, "ok": ok, "lines": [],
                         "msg": ("Started in the Emulate tab with your modes." if ok else
                                 "The Emulate tab is starting or stopping a game: Try it again when it is done.")}
        self._jjp_publish(**{"try": self._jjp_try_state()})
        return ok

    def _jjp_change_now(self, label, watched=None):
        """PAD-2746: what the game is given of the title as it is now. Without *watched* (the start itself): None when
        a mode of it cannot be read."""
        try:
            return CM.stage_change(label, watched or BW.Watched())
        except (OSError, ValueError):
            if watched is not None:
                raise
            return None

    def _jjp_change_build(self, label, fn, text):
        """PAD-2746: one mode's changed C++, built for the running game -> the library. On a worker."""
        from . import multiboot_core as MC
        folder, so = CM.change_source(label, fn, text)
        kw = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if sys.platform == "win32" else {}
        with self._jjp_toolbox([CM.modes_root()], ()):
            r = subprocess.run(self._jjp_resolved(MC.root_command(CM.watch_args(label, MC.wsl, folder))),
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True,
                               encoding="utf-8", errors="replace", timeout=900, **kw)
        if r.returncode or not os.path.isfile(so):
            said = [ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip()]
            raise ValueError("its C++ did not build" + (": " + said[-1] if said else ""))
        with open(so, "rb") as f:
            data = f.read()
        shutil.rmtree(folder, ignore_errors=True)
        return data

    def _jjp_try_worker(self, label, iso, runtime, argv, watch=None, watch_argv=None):
        """*argv*: the runtime's build, None when it is there; *watch_argv*: the watched modes' (PAD-2392), whose
        failure only leaves them unwatched."""
        ok, msg = False, ""
        try:
            rc = self._jjp_stream(argv, self._jjp_try_lines, self._jjp_try_tick) if argv else 0
            if rc == 0 and watch_argv and not getattr(self, "_jjp_cancelled", False):
                self._jjp_stream(watch_argv, self._jjp_try_lines, self._jjp_try_tick)
            if getattr(self, "_jjp_cancelled", False):
                msg = "Stopped."
            elif rc != 0 or not os.path.isfile(runtime):
                refused = [ln for ln in self._jjp_try_lines if ln.startswith("refused:")]
                msg = (refused[-1][len("refused:"):].strip() if refused
                       else "The mode runtime did not build (exit %d): %s"
                       % (rc, self._jjp_try_lines[-1] if self._jjp_try_lines else "no output"))
            else:
                ok = True
        except Exception as e:                              # noqa: BLE001
            msg = "The mode runtime build could not start: %s" % e
        self.ctx.loop.post(self._jjp_try_end, label, iso, runtime, ok, msg, watch)

    def _jjp_try_tick(self):
        if getattr(self, "_jjp_try", None) is None:
            return
        self._jjp_try["lines"] = list(self._jjp_try_lines[-10:])
        self._jjp_try["msg"] = self._jjp_try_lines[-1] if self._jjp_try_lines else ""
        self._jjp_publish(**{"try": self._jjp_try_state()})

    def _jjp_try_end(self, label, iso, runtime, ok, msg, watch=None):
        self._jjp_proc = None
        self._jjp_job = ""
        self._jjp_cancelled = False
        if ok and label == self._jjp_label:
            try:
                self._jjp_try_hand_over(label, iso, runtime, watch)
            except Exception as e:                          # noqa: BLE001
                ok, msg = False, str(e)
        if not ok:
            self._jjp_try = {"done": True, "ok": False, "msg": msg,
                             "lines": list((self._jjp_try_lines or [])[-10:])}
            self.log("JJP modes: " + msg, "error")
        self._jjp_publish(**{"try": self._jjp_try_state(), "build": self._jjp_build_state(),
                             "stick": self._jjp_stick_state()})

    @rpc
    def jjp_try_cancel(self):
        self._jjp_cancel("try", CM.RUNTIME_PATTERN)

    @rpc
    def jjp_screens_cancel(self):
        self._jjp_cancel("screens", CM.SCREENS_PATTERN)

    @rpc
    def jjp_screen_label(self, census):
        """Which of the game's screens (a census) the editor lays out over."""
        self.__dict__["_jjp_screen_label"] = census or ""
        self._jjp_publish(layout=self._jjp_layout())

    @rpc
    def jjp_panel_word(self, scope, word):
        """A panel place picked in the layout editor (middle, bottom, top, none): the panel goes
        there, its own box (panel_at) taken away; its text keeps its places in it."""
        if word not in SL.PANEL_PLACES and word != "none":
            raise ValueError("no panel place %s" % word)
        pre = "title:" if scope == "title" else ""
        self.jjp_set(pre + "panel_at", "")
        return self.jjp_set(pre + "panel", word)

    @rpc
    def jjp_check(self):
        self._jjp_publish(check=self._jjp_check_state())
        if self._jjp_label and CM.code_stale(self._jjp_label):
            self.jjp_build_code()

    @rpc(loop=False)
    def jjp_sound_path(self, name):
        folder = self._jjp_recall("sounds") or self._jjp_guess_sounds()
        return CM.sound_file(CM.sound_index(folder), name) if folder else ""

    @rpc
    def jjp_sounds_browse(self):
        d = self.window.ask_folder("jjp_modes_sounds", "Pick this game's extract folder (its sounds)")
        if d:
            self.jjp_set_sounds(d)

    @rpc
    def jjp_set_sounds(self, folder):
        self._jjp_need()
        self._jjp_remember("sounds", folder or "")
        port = CM.load_port(self._jjp_label) or {}
        self._jjp_publish(sounds=self._jjp_sounds_state(port))

    @rpc
    def jjp_set_iso(self, path):
        self._jjp_need()
        self._jjp_remember("iso", (path or "").strip())
        if path and not self._jjp_recall("out"):
            pass
        self._jjp_publish(**{"build": self._jjp_build_state(), "try": self._jjp_try_state()})

    @rpc
    def jjp_iso_browse(self):
        p = self.window.ask_open("jjp_modes_iso", "Pick the stock install ISO",
                                 filetypes=[("JJP install ISOs", "*.iso"), ("All files", "*.*")])
        if p:
            self.jjp_set_iso(p)

    @rpc
    def jjp_set_out(self, path):
        self._jjp_need()
        self._jjp_remember("out", (path or "").strip())
        self._jjp_publish(build=self._jjp_build_state())

    @rpc
    def jjp_out_browse(self):
        b = self._jjp_build_state()
        p = self.window.ask_save("jjp_modes_out", "Where the ISO with your modes goes",
                                 initialfile=os.path.basename(b.get("out") or "modes.iso"),
                                 filetypes=[("Install ISO", "*.iso")], defaultextension=".iso")
        if p:
            self.jjp_set_out(p)

    @rpc
    def jjp_reveal(self, what="folder"):
        from .shellx_common import reveal
        if what == "out":
            p = (self._jjp_build_state().get("out") or "")
            reveal(os.path.dirname(p))
        else:
            reveal(CM.title_dir(self._jjp_need()))

    # ------------------------------------------------------------------ build
    def jjp_build_argv(self, iso, out):
        """The argv of the build, as root in the app's Linux (a callable on Windows - the WSL
        home is two wsl.exe probes, resolved on the worker)."""
        from . import multiboot_core as MC
        return MC.root_command(CM.build_args(iso, self._jjp_label, out, MC.wsl))

    @rpc
    def jjp_build(self):
        label = self._jjp_need()
        if self._jjp_proc is not None:
            raise ValueError("a build or a stick is being written")
        b = self._jjp_build_state()
        iso, out = b.get("iso") or "", b.get("out") or ""
        if not iso or not os.path.isfile(iso):
            raise ValueError("Pick the stock install ISO of %s first" % CM.display_name(label))
        if not out:
            raise ValueError("Say where the new ISO goes first")
        if os.path.normcase(os.path.abspath(iso)) == os.path.normcase(os.path.abspath(out)):
            raise ValueError("The new ISO cannot replace the stock one")
        self._jjp_access_words(label, _MA.said_later)
        self._jjp_seed_defaults(label)
        modes, problems = CM.check(label)
        if problems:
            raise ValueError("Fix the %d problem(s) the check found first" % len(problems))
        argv = self.jjp_build_argv(iso, out)
        self._jjp_build_lines = []
        self._jjp_build = {"lines": [], "done": False, "ok": False, "msg": "Starting the build...",
                           "started": time.time(), "modes": len(modes)}
        self._jjp_proc = True                               # taken: the worker fills it in
        self._jjp_job = "build"
        self._jjp_publish(build=self._jjp_build_state(), stick=self._jjp_stick_state())
        threading.Thread(target=self._jjp_build_worker, args=(argv, label, iso, out), daemon=True,
                         name="jjp-modes-build").start()

    def _jjp_build_worker(self, argv, label, iso, out):
        ok, msg = False, ""
        try:
            lines = self._jjp_build_lines
            self._jjp_access_words(label, lambda t, *_a, **_k: lines.append(t))   # with when each word is said, which takes a while (PAD-2578)
            with self._jjp_toolbox([iso, out, CM.modes_root()], [iso], lines, self._jjp_build_tick):
                rc = self._jjp_stream(argv, lines, self._jjp_build_tick)
            refused = [ln for ln in lines if ln.startswith("refused:")]
            if rc == 0 and os.path.isfile(out):
                ok, msg = True, "Built %s (%.1f GB)." % (os.path.basename(out), os.path.getsize(out) / 1e9)
            elif getattr(self, "_jjp_cancelled", False):
                msg = "Build canceled."
            else:
                msg = (refused[-1][len("refused:"):].strip() if refused
                       else "The build stopped (exit %d): %s" % (rc, lines[-1] if lines else "no output"))
        except _Stop as e:
            msg = "Build canceled." if getattr(self, "_jjp_cancelled", False) else str(e)
        except Exception as e:                              # noqa: BLE001
            msg = "The build could not start: %s" % e
        self.ctx.loop.post(self._jjp_build_end, ok, msg)

    def _jjp_stream(self, argv, lines, tick):
        """Run *argv* (a callable on Windows: resolved here, on the worker), its lines into
        *lines*, *tick* posted to the UI loop at most twice a second.  -> the exit code."""
        argv = self._jjp_resolved(argv)
        kw = {}
        if sys.platform == "win32":
            kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                encoding="utf-8", errors="replace", **kw)
        self._jjp_proc = proc
        last = 0.0
        for line in proc.stdout:
            line = line.rstrip()
            if not line:
                continue
            lines.append(line)
            if time.time() - last > 0.5:
                last = time.time()
                self.ctx.loop.post(tick)
        return proc.wait()

    def _jjp_build_tick(self):
        if self._jjp_build is None:
            return
        self._jjp_build["lines"] = list(self._jjp_build_lines[-14:])
        self._jjp_build["msg"] = self._jjp_build_lines[-1] if self._jjp_build_lines else ""
        self._jjp_publish(build=self._jjp_build_state())

    def _jjp_build_end(self, ok, msg):
        self._jjp_proc = None
        self._jjp_job = ""
        self._jjp_cancelled = False
        self._jjp_build = dict(self._jjp_build or {})
        self._jjp_build.update({"lines": list((self._jjp_build_lines or [])[-14:]), "done": True, "ok": ok,
                                "msg": msg, "secs": int(time.time() - self._jjp_build.get("started", time.time()))})
        self.log(("JJP modes: " + msg), "info" if ok else "error")
        self._jjp_publish(build=self._jjp_build_state(), stick=self._jjp_stick_state())
        if ok:
            space_keeper.trim_games_soon()      # the build may have kept one more game

    @rpc
    def jjp_build_cancel(self):
        self._jjp_cancel("build", CM.BUILD_PATTERN)

    def _jjp_stop_linux(self, p, pattern=CM.BUILD_PATTERN):
        try:
            from ..core import runtime
            from . import multiboot_docker as D
            line = "pkill -TERM -f '%s'" % pattern
            if D.enabled():
                D.signal_running(pattern)
            else:
                argv = (runtime.wsl_head(root=True) + ["-e"] if sys.platform == "win32" else []) + ["bash", "-c", line]
                subprocess.run(argv, timeout=60, capture_output=True)
        except Exception:                                   # noqa: BLE001
            pass
        try:
            p.wait(timeout=60)
        except Exception:                                   # noqa: BLE001
            try:
                p.terminate()
            except Exception:                               # noqa: BLE001
                pass

    # ------------------------------------------------------------------ USB stick (PAD-1375)
    def _jjp_stick_path(self):
        """The stick: the one last written to while it is still there, else the first removable
        drive Windows has now."""
        drives = CM.removable_drives()
        want = self._jjp_settings().get("stick") or ""
        if want and os.path.isdir(want):
            return want, drives
        return (drives[0] if drives else ""), drives

    def _jjp_stick_state(self):
        path, drives = self._jjp_stick_path()
        action = self._jjp_recall("stick_action")
        s = dict(self._jjp_stick or {})
        iso = self._jjp_build_state().get("iso") or ""
        rt = ""
        if iso and os.path.isfile(iso):
            try:
                rt = CM.runtime_path(iso)
            except OSError:
                rt = ""
        # a stick's file system matters; a folder to copy to one (on C:, say) is not a stick
        target = os.path.normcase(os.path.abspath(path)) if path else ""
        roots = [os.path.normcase(os.path.abspath(d)) for d in drives]
        on_stick = bool(target) and any(
            target == root or target.startswith(root.rstrip(os.sep) + os.sep)
            for root in roots)
        s.update({"path": path, "drives": drives, "fs": CM.stick_filesystem(path) if on_stick else "",
                  "action": action if action in dict(CM.STICK_ACTIONS) else "install",
                  "actions": [{"value": k, "label": v} for k, v in CM.STICK_ACTIONS],
                  "owner": CM.hotfix_on(path) if path and os.path.isdir(path) else "",
                  "runtime_ready": bool(rt and os.path.isfile(rt)), "iso": iso,
                  "running": self._jjp_proc is not None and self._jjp_job == "stick",
                  "busy": self._jjp_proc is not None, "steps": list(CM.STICK_STEPS),
                  # PAD-1997: the one stick - remote access and key borrowing in the same hot fix
                  "whole": self._jjp_recall("stick_whole") == "yes",
                  "whole_can": (action if action in dict(CM.STICK_ACTIONS) else "install") in MS.ACTIONS})
        if s["whole"] and s["whole_can"]:
            s["steps"] = [st.replace("padmodes_install.log", MS.LOG) for st in s["steps"]]
        return s

    @rpc
    def jjp_set_stick(self, path):
        self._jjp_need()
        self._jjp_settings()["stick"] = (path or "").strip()
        self._jjp_stick = None
        self._jjp_publish(stick=self._jjp_stick_state())

    @rpc
    def jjp_stick_browse(self):
        p = self.window.ask_folder("jjp_modes_stick", "Pick the USB stick (or a folder to copy to one)")
        if p:
            self.jjp_set_stick(p)

    @rpc
    def jjp_stick_action(self, action):
        self._jjp_need()
        if action not in dict(CM.STICK_ACTIONS):
            raise ValueError("unknown stick action %r" % action)
        self._jjp_remember("stick_action", action)
        self._jjp_stick = None
        self._jjp_publish(stick=self._jjp_stick_state())

    @rpc
    def jjp_stick_whole(self, on):
        """PAD-1997: tick = the stick sets up remote access and key borrowing too (or takes them out)."""
        self._jjp_need()
        self._jjp_remember("stick_whole", "yes" if on else "")
        self._jjp_stick = None
        self._jjp_publish(stick=self._jjp_stick_state())

    @rpc
    def jjp_stick_refresh(self):
        """The drives again (a stick plugged in after the tab opened)."""
        if self._jjp_label:
            self._jjp_publish(stick=self._jjp_stick_state())

    def jjp_runtime_argv(self, iso, out):
        """The runtime build's argv, as root in the app's Linux (see jjp_build_argv)."""
        from . import multiboot_core as MC
        return MC.root_command(CM.runtime_args(iso, out, MC.wsl))

    @rpc
    def jjp_write_stick(self):
        label = self._jjp_need()
        if self._jjp_proc is not None:
            raise ValueError("a build or a stick is being written")
        s = self._jjp_stick_state()
        path, action = s["path"], s["action"]
        if not path or not os.path.isdir(path):
            raise ValueError("Put in a USB stick, or pick a folder to copy to one")
        if s["owner"] == "other":
            raise ValueError("%s already has a hot fix that is not a modes stick: use another stick, "
                             "or delete its hotfix folder first" % path)
        rt_argv, rt = None, ""
        if action == "install":
            self._jjp_access_words(label, _MA.said_later)
            seeded = self._jjp_seed_defaults(label)
            modes, problems = CM.check(label)
            if problems:
                raise ValueError("Fix the %d problem(s) the check found first" % len(problems))
            from ..plugins import mode_clips as _MC, mode_themes as _MT
            if not modes and not _has_stock(label) and not JSF.wanted(label) and not JRL.wanted(label) and not seeded and not _has_lights(label) \
                    and not _MC.wanted(CM.title_dir(label, seed=False)) and not _MT.wanted(CM.title_dir(label, seed=False)):   # PAD-2101 feed, PAD-2140 seed, PAD-2135 clips, PAD-2139 light shows, PAD-2529 room lights: each alone goes too
                raise ValueError("Make a mode or a light show first. Or turn on the score feed or the room lights on the Network tab, or add random clips on the Video tab or a theme on the Themes tab and Write the card")
            iso = s["iso"]
            if not iso or not os.path.isfile(iso):
                raise ValueError("Pick the stock install ISO of %s first (under Build): the stick's "
                                 "mode runtime is built against its system" % CM.display_name(label))
            rt = CM.runtime_path(iso)
            if not os.path.isfile(rt):
                rt_argv = self.jjp_runtime_argv(iso, rt)
        self._jjp_settings()["stick"] = path
        self._jjp_stick_lines = []
        self._jjp_stick = {"lines": [], "done": False, "ok": False, "started": time.time(),
                           "msg": ("Building the mode runtime (once for this ISO)..." if rt_argv
                                   else "Writing the stick...")}
        self._jjp_proc = True
        self._jjp_job = "stick"
        self._jjp_publish(stick=self._jjp_stick_state(), build=self._jjp_build_state())
        whole = s["whole"] and action in MS.ACTIONS
        threading.Thread(target=self._jjp_stick_worker, args=(label, path, action, rt, rt_argv, whole, s["iso"]),
                         daemon=True, name="jjp-modes-stick").start()

    def _jjp_stick_worker(self, label, path, action, rt, rt_argv, whole=False, iso=""):
        ok, msg = False, ""
        lines = self._jjp_stick_lines
        try:
            if action == "install":
                self._jjp_access_words(label, lambda t, *_a, **_k: lines.append(t))   # with when each word is said, which takes a while (PAD-2578)
            if rt_argv is not None:
                os.makedirs(os.path.dirname(rt), exist_ok=True)
                with self._jjp_toolbox([iso, CM.modes_root()], [iso], lines, self._jjp_stick_tick):
                    rc = self._jjp_stream(rt_argv, lines, self._jjp_stick_tick)
                if getattr(self, "_jjp_cancelled", False):
                    raise _Stop("Canceled.")
                if rc != 0 or not os.path.isfile(rt):
                    refused = [ln for ln in lines if ln.startswith("refused:")]
                    raise _Stop("The mode runtime could not be built: " + (
                        refused[-1][len("refused:"):].strip() if refused
                        else "exit %d, %s" % (rc, lines[-1] if lines else "no output")))
            self._jjp_proc = True                           # no Linux process to cancel now
            lines.append("writing the stick at %s" % path)
            self.ctx.loop.post(self._jjp_stick_tick)
            if whole:
                ok, out = MS.write_stick(path, label, action, rt)
            else:
                ok, out = CM.write_stick(label, path, action, rt)
            lines.extend(out)
            if ok and whole:
                msg = ("Written: the stick installs the modes, remote access and key borrowing. Give the PC its "
                       "PC setup folder too." if action == "install"
                       else "Written: the stick takes the modes, remote access and key borrowing out.")
            elif ok:
                msg = {"install": "Written: the stick installs %d mode(s)." % len(CM.list_modes(label)),
                       "off": "Written: the stick turns the modes off.",
                       "on": "Written: the stick turns the modes back on.",
                       "remove": "Written: the stick takes the modes out."}[action]
            else:
                refused = [ln for ln in out if ln.startswith("refused:")]
                msg = (refused[-1][len("refused:"):].strip() if refused
                       else (out[-1] if out else "The stick was not written."))
        except _Stop as e:
            msg = str(e)
        except Exception as e:                              # noqa: BLE001
            msg = "The stick could not be written: %s" % e
        self.ctx.loop.post(self._jjp_stick_end, ok, msg)

    def _jjp_stick_tick(self):
        if self._jjp_stick is None:
            return
        self._jjp_stick["lines"] = list(self._jjp_stick_lines[-14:])
        self._jjp_stick["msg"] = self._jjp_stick_lines[-1] if self._jjp_stick_lines else ""
        self._jjp_publish(stick=self._jjp_stick_state())

    def _jjp_stick_end(self, ok, msg):
        self._jjp_proc = None
        self._jjp_job = ""
        self._jjp_cancelled = False
        self._jjp_stick = dict(self._jjp_stick or {})
        self._jjp_stick.update({"lines": list((self._jjp_stick_lines or [])[-14:]), "done": True, "ok": ok,
                                "msg": msg})
        self.log(("JJP modes stick: " + msg), "info" if ok else "error")
        self._jjp_publish(stick=self._jjp_stick_state(), build=self._jjp_build_state())

    @rpc
    def jjp_stick_cancel(self):
        self._jjp_cancel("stick", CM.RUNTIME_PATTERN)

    @rpc
    def jjp_reveal_stick(self):
        from .shellx_common import reveal
        p = self._jjp_stick_state().get("path") or ""
        if p:
            reveal(p)


class _Stop(Exception):
    """A worker's own stop: its message is the whole status line."""
