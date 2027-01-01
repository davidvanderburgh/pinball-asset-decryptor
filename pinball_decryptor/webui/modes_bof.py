"""The Modes tab on a Barrels of Fun game (PAD-2156): custom modes for Labyrinth, Dune and Winchester.

The Spooky editor's model for BoF: no project, a title's modes are one folder of ``key = value`` files that the
Looney Tunes runtime (``tools/spooky_emu/modes/godot/pad_modes.gd``) plays inside the retail game.
``BofModesMixin``, the ``bof`` key of the ``modes`` state:

* the title is the selected .fun's (plugins/bof/custom_modes.label_for_card);
* the title's modes, each the Spooky form (custom_modes.form_groups) or blocks, every name picked from the port
  report, the checker after every edit;
* Build: the pad folder (runtime + modes) the Multi-boot tab's Custom modes puts on a Labyrinth card;
* Try it: the .fun in the Emulate BoF tab with these modes loaded (run_game.sh's BOF_PAD_OVERLAY).

The page is the Spooky page's (static/js/tabs/modes_jjp.js, ``BofModes``) with its calls on ``modes.bof_*``.
"""
import os
import threading
import time

from ..core import block_watch as BW   # PAD-2392
from ..core import mode_groups as MG   # PAD-2264
from ..core import mode_notes as MN
from ..core import name_order as NO   # PAD-2265
from ..core import shot_places as SP
from ..plugins.bof import custom_modes as BM
from . import emulate_bof_core as bof
from ..plugins import mode_sounds as MSND, title_store
from .modes_myblocks import MyBlocksMixin   # PAD-2711
from . import modes_maker_views as MV
from .modes_blockwatch import rig_helper
from .modes_code import code   # PAD-2495
from .modes_own import own   # PAD-2494
from .modes_share import share
from .modes_places import places   # PAD-2367
from .tabs.base import rpc

#: app settings key: {"stock": {label: path}, "out": {label: path}, "sounds": {label: folder}}
SETTINGS_KEY = "bof_modes"


class BofModesMixin(places("bof", lambda: BM), share("bof", lambda: BM), own("bof", lambda: BM),
                    code("bof", lambda: BM), MyBlocksMixin):
    _bof_label = ""
    _bof_file = ""
    _bof_build = None
    _bof_running = False

    # ------------------------------------------------------------------ gate
    def _bof_on(self):
        mfr = getattr(self.window, "current_mfr", None)
        return bool(mfr is not None and getattr(mfr.capabilities, "bof_modes", False))

    def _bof_card(self):
        v = getattr(self.window, "extract_input_var", None)
        try:
            return (v.get() if v is not None else "").strip()
        except Exception:                                   # noqa: BLE001
            return ""

    def _bof_hook_card(self):
        v = getattr(self.window, "extract_input_var", None)
        if v is None or v is getattr(self, "_bof_card_hooked", None):
            return
        self._bof_card_hooked = v

        def changed(*_a):
            if self._bof_on() and getattr(self, "_visible", False):
                self._post(self.bof_refresh)
        v.trace_add("write", changed)

    def _bof_settings(self):
        s = getattr(self.app, "_settings", None)
        if not isinstance(s, dict):
            s = self.__dict__.setdefault("_bof_local_settings", {})
            return s.setdefault(SETTINGS_KEY, {})
        d = s.get(SETTINGS_KEY)
        if not isinstance(d, dict):
            d = s[SETTINGS_KEY] = {}
        return d

    def _bof_remember(self, kind, value):
        self._bof_settings().setdefault(kind, {})[self._bof_label] = value

    def _bof_recall(self, kind):
        return (self._bof_settings().get(kind) or {}).get(self._bof_label, "")

    def _bof_need(self):
        if not self._bof_label:
            raise ValueError("select a Barrels of Fun game's .fun first")
        return self._bof_label

    # ------------------------------------------------------------------ state
    def bof_refresh(self):
        titles = BM.titles()
        self._bof_hook_card()
        card = self._bof_card()
        label = BM.label_for_card(card)
        if label != self._bof_label:
            self._bof_label, self._bof_file, self._bof_build = label, "", None
        port = (BM.load_port(self._bof_label) or {}) if self._bof_label else {}
        st = {"on": True, "ns": "bof", "maker": "Barrels of Fun", "titles": titles, "label": self._bof_label,
              "max": BM.MAX_MODES, "card": card, "card_name": os.path.basename(card),
              "ports_dir": "tools/bof_emu/modes/ports", "blocks_ok": True,
              "intro": "Custom modes that run inside a Barrels of Fun game. Its own switches start them, its own "
                       "scoring pays them, and its own callouts, lamps and coils go with them. A panel over the "
                       "game's screen shows the mode. " + (
                           "The game's own modes go on as they were." if port.get("game") == "bonjovi" else
                           "The game's own modes wait until yours ends, and can be changed too."),
              "build_head": "the folder with the mode runtime and these modes, for the Multi-boot card",
              "build_tip": "Writes the folder: it takes a second",
              "groups": [{"title": g, "keys": list(ks)} for g, ks in BM.form_groups(port) if ks],
              "title_keys": list(BM.title_form(port)), "fields": self._bof_fields()}
        title_store.quiet_form(st, port)                    # PAD-2488
        title_store.caption_form(st, port)                  # PAD-2489
        if self._bof_label:
            title = next((t for t in titles if t["label"] == self._bof_label), None)
            st["title"] = title
            st["can_run"] = bool(title and title["can_run"])
            modes = NO.by_name(BM.list_modes(self._bof_label), lambda m: m["name"])      # PAD-2265
            if self._bof_file not in [m["file"] for m in modes]:
                self._bof_file = modes[0]["file"] if modes else ""
            st["modes"] = modes
            st["mode_groups"] = MG.load(BM.title_dir(self._bof_label))   # PAD-2264
            st["open"] = self._bof_file
            st["form"] = dict(BM.read_mode(self._bof_label, self._bof_file)) if self._bof_file else {}
            st["kind"] = BM.mode_kind(self._bof_label, self._bof_file) if self._bof_file else "form"
            # PAD-2221: the mode maker's own notes on it, beside it as <name>.notes.md
            st["notes"] = MN.read_notes(MN.notes_path(BM.title_dir(self._bof_label), self._bof_file)) if self._bof_file else ""
            st["blocks"] = self._bof_blocks_state(port) if st["kind"] == "blocks" else None
            st.update(self._bof_code_parts())                          # PAD-2495: its own code
            from ..plugins.spooky import video_modes as SV            # PAD-2358: the same runtime plays them
            st["video_ok"], st["video_why"] = SV.can_play(self._bof_label)
            st["video_place"] = SV.place(self._bof_label)
            st["video"] = self._bof_video_state() if st["kind"] == "video" else None
            st["title_cfg"] = dict(BM.read_title(self._bof_label))
            st["field_shots"] = SP.placed(port, st["title_cfg"].get("shot_lamp", ""))   # PAD-2593: picked on the playfield
            st["music_modes"] = MSND.names_on_form(self)          # PAD-2492: sound_by_mode
            st["film"] = self._bof_film_state()
            st["folder"] = BM.title_dir(self._bof_label)
            st["names"] = {k: BM.names_for(port, k, st["folder"]) for k in ("switches", "sound", "font", "lamps",
                                                                           "coil_pulse", "coil_hold", "events",
                                                                           "after", "held", "played", "in_place", "sound_or_file",
                                                                           "sound_file", "picture_file",
                                                                           "video_file")}
            st["check"] = self._bof_check_state()
            st["own"] = self._bof_own()                              # PAD-2494: the game's own modes
            st["layout"] = self._bof_layout()
            st["sounds"] = self._bof_sounds_state(port)
            st["build"] = self._bof_build_state()
            st["points_scale"] = int(port.get("points_scale") or 1)
            st["points_round"] = int(port.get("points_round") or 0)
            st["game_name"] = port.get("title") or ""
        self.set(bof=st)
        self._watch_show()                                  # PAD-2392: another mode may be open, or this one saved

    def _bof_blocks_state(self, port):
        """The open blocks mode: its program, what the editor offers on this game, what is wrong with it."""
        folder = BM.title_dir(self._bof_label)
        prog, mine = self._mine_open("bof", self._bof_file, BM.read_blocks(self._bof_label, self._bof_file))   # PAD-2711
        choices = dict(BM.blocks_names(port, folder), mine=mine)
        choices["settings"] = BM.SM.setting_ids(BM.read_mode(self._bof_label, self._bof_file))   # PAD-2367
        choices["playfield_rpc"] = "modes.bof_blocks_playfield"   # PAD-2574
        choices["field_shots"] = SP.placed(port, BM.read_title(self._bof_label).get("shot_lamp", ""))
        names = {"switches": choices["shots"], "lamps": choices["lamps"], "sound": choices["sounds"],
                 "coil_pulse": choices["coils"], "files": choices["own_sounds"] + choices["own_clips"]}
        choices["modes"] = [{"slug": m["file"][:-5], "name": m["name"]} for m in NO.by_name(BM.list_modes(self._bof_label), lambda m: m["name"])
                            if m["file"] != self._bof_file]                  # PAD-2240: Start / End another mode
        names["modes"] = [m["slug"] for m in choices["modes"]]
        return {"program": prog, "choices": choices, "cpp": "",
                "problems": BM.ms().spk().problems(prog, names, port), "code": self._bof_file[:-5]}

    # ------------------------------------------------------------------ video modes (PAD-2358)
    @rpc
    def bof_new_video_mode(self, name="My video mode", kind=None):
        """New video mode: the document in the title's mode folder and the .mode that plays it, opened in the Video
        modes editor."""
        from ..plugins.spooky import video_modes as SV
        label = self._bof_need()
        slug, fn = SV.new_video_mode(label, (name or "").strip() or "My video mode", kind or None)
        self._bof_file = fn
        self.bof_refresh()
        self._bof_open_editor(label, slug)
        return fn

    @rpc
    def bof_open_video(self):
        """The open mode's video mode, in the Video modes editor."""
        label = self._bof_need()
        slug = BM.read_mode(label, self._bof_file).get("video_mode", "") if self._bof_file else ""
        if not slug:
            raise ValueError("This mode plays no video mode")
        return self._bof_open_editor(label, slug)

    def _bof_open_editor(self, label, slug):
        vm = self.window.service("vmodes")
        if vm is None:
            return False
        vm.use_bof(label)
        vm.refresh()
        vm.select(slug)
        self.window.select_tab("vmodes")
        return True

    def _bof_video_state(self):
        """The open video mode: its document's title and phases, how it was last built, the cabinet's buttons."""
        from ..plugins.spooky import video_modes as SV
        label = self._bof_label
        return SV.state(label, BM.read_mode(label, self._bof_file).get("video_mode", ""))

    def _bof_fields(self):
        out = {}
        keys = [k for _g, ks in BM.form_groups(None) for k in ks] + list(BM.title_form(None))
        for k in keys:
            kind = BM.key_kind(k)
            choices = list(kind) if isinstance(kind, tuple) else []
            out[k] = BM.SM.GF.field(k, {"label": BM.LABELS.get(k, k), "kind": "choice" if choices else kind,
                      "choices": choices, "default": BM.DEFAULTS.get(k, "")})
        return out

    def _bof_check_state(self):
        try:
            modes, problems = BM.check(self._bof_label)
        except Exception as e:                              # noqa: BLE001
            return {"ok": False, "problems": [str(e)], "n": 0}
        return {"ok": not problems, "problems": problems, "n": len(modes), "when": time.strftime("%H:%M:%S")}

    def _bof_sounds_state(self, port):
        folder = self._bof_recall("sounds")
        idx = BM.SM.sound_index(folder) if folder else {}
        have = [n for n in port.get("sounds") or () if BM.sound_file(idx, n, port)] if idx else []
        return {"folder": folder or "", "have": have, "total": len(port.get("sounds") or ())}

    def _bof_out_folder(self):
        cands = [os.path.join(os.path.expanduser("~"), "Documents"), os.path.expanduser("~")]
        for d in cands:
            if d and os.path.isdir(d):
                return d
        return os.path.expanduser("~")

    def _bof_build_state(self):
        card = self._bof_card()
        if BM.label_for_card(card) != self._bof_label:
            card = ""
        stock = self._bof_recall("stock") or card
        out = self._bof_recall("out") or BM.default_out(self._bof_label, self._bof_out_folder())
        b = dict(self._bof_build or {})
        b.update({"iso": stock, "out": out, "running": self._bof_running, "busy": self._bof_running,
                  "iso_label": "Game update", "out_label": "Modes folder",
                  "iso_hint": "the game's .fun, as Barrels of Fun ships it",
                  "no_build": BM.build_why(self._bof_label),
                  "try_need": "Pick the game's .fun under Build first",
                  "install_note": BM.install_note(self._bof_label)})
        if BM.route(self._bof_label) == "update":           # PAD-2498: Write puts them in the update
            b.update({"iso": card, "out": "", "in_project": True, "head": "Put the modes into the update",
                      "sub": "the Write tab does it when it builds the update", "button": "Go to Write",
                      "tip": "Checks the modes and opens the Write tab", "try_need": "Pick the game's .fun first"})
        return b

    def _bof_publish(self, **parts):
        st = dict(self.get("bof") or {})
        st.update(parts)
        if "title_cfg" in parts:
            st["layout"] = self._bof_layout()
        self.set(bof=st)
        self._watch_show()                                  # PAD-2392: another mode may be open, or this one saved

    # ------------------------------------------------------------------ rpcs
    @rpc
    def bof_open(self, fn):
        self._bof_file = os.path.basename(fn or "")
        self.bof_refresh()

    @rpc
    def bof_new(self, name="New Mode", how="form"):
        self._bof_file = BM.new_mode(self._bof_need(), (name or "New Mode").strip() or "New Mode", how or "form")
        self.bof_refresh()
        return self._bof_file

    def _bof_sheet_source(self):
        """The Rules sheet of this title's modes (webui/modes_sheet.py); None with no title open."""
        from .modes_sheet import _MakerSheet
        if not self._bof_label:
            return None
        title = next((t for t in BM.titles() if t["label"] == self._bof_label), None) or {}
        return _MakerSheet(BM, self._bof_label, title.get("name") or "")

    @rpc
    def bof_blocks_script(self, program):
        return MV.script_text(BM._jb(), program)

    @rpc
    def bof_blocks_read_script(self, text):
        return MV.read_script(BM._jb(), text)

    @rpc
    def bof_blocks_playfield(self):
        """PAD-2574: the Playfield page's field: the shots at their switches (these games place no lights)."""
        label = self._bof_label
        return MV.shot_playfield(BM.load_port(label) if label else None, BM.read_title(label).get("shot_lamp", "") if label else "",
                                 "PAD doesn't know where this game's lights and switches sit, so pick its shots from the list.")

    @rpc
    def bof_blocks_save(self, fn, program):
        """The Blocks editor's whole program (after each change), saved; a mode opened since is left alone."""
        label = self._bof_need()
        if os.path.basename(fn or "") != self._bof_file:
            return
        program = self._mine_saved("bof", self._bof_file, program or {})   # PAD-2711
        BM.save_blocks(label, self._bof_file, program)
        self._blocks_clock("bof", label, BM, self._bof_file, program)          # PAD-2665
        self._change_saved("bof", label, BM.read_mode(label, self._bof_file).get("name") or self._bof_file)
        port = BM.load_port(label) or {}
        self._bof_publish(form=dict(BM.read_mode(label, self._bof_file)), blocks=self._bof_blocks_state(port), check=self._bof_check_state())

    @rpc
    def bof_notes_save(self, text, fn=""):
        """PAD-2221: the Notes page's text, written as the open mode's notes. *fn* is the mode it was typed
        for: one opened since is left alone. ``{"ok", "error", "notes"}``."""
        if not self._bof_label or not self._bof_file or (fn and os.path.basename(fn) != self._bof_file):
            return {"ok": False, "error": "That mode is not open.", "notes": ""}
        res = MN.save(MN.notes_path(BM.title_dir(self._bof_label), self._bof_file), text)
        self._bof_publish(notes=res["notes"])
        return res

    @rpc
    def bof_group(self, op, args=None):
        """PAD-2264: a change to the list's folders (core.mode_groups.act): ``set``, ``remove`` or ``move``."""
        res = MG.act(BM.title_dir(self._bof_label) if self._bof_label else "", op, args)
        self._bof_publish(mode_groups=res["groups"])
        return res

    @rpc
    def bof_duplicate(self):
        if self._bof_file:
            self._bof_file = BM.duplicate_mode(self._bof_need(), self._bof_file)
        self.bof_refresh()

    @rpc
    def bof_delete(self):
        if not self._bof_file:
            return
        from . import compat
        name = BM.read_mode(self._bof_label, self._bof_file).get("name") or self._bof_file
        if not compat.messagebox.askyesno("Delete mode", "Delete the mode \"%s\"?" % name):
            return
        BM.delete_mode(self._bof_label, self._bof_file)
        self._bof_file = ""
        self.bof_refresh()
        return True

    @rpc
    def bof_set(self, key, value):
        """One field of the open mode (saved at once), or of title.cfg (``title:<key>``)."""
        label = self._bof_need()
        value = "" if value is None else str(value).strip()
        if key.startswith("title:"):
            vals = BM.read_title(label)
            vals[key[6:]] = value
            BM.write_title(label, vals)
        else:
            if not self._bof_file:
                raise ValueError("no mode open")
            if key == "code" or key not in BM.ms().KEYS:       # PAD-2495: the code page sets code
                raise ValueError("unknown key %s" % key)
            vals = BM.read_mode(label, self._bof_file)
            vals[key] = value
            BM.write_mode(label, self._bof_file, vals)
        self._change_saved("bof", label, (BM.read_mode(label, self._bof_file).get("name") if self._bof_file else "")
                           or self._bof_file or "The title")       # PAD-2746
        self._bof_publish(form=dict(BM.read_mode(label, self._bof_file)) if self._bof_file else {},
                          title_cfg=dict(BM.read_title(label)), modes=BM.list_modes(label),
                          check=self._bof_check_state())

    @rpc
    def bof_check(self):
        self._bof_publish(check=self._bof_check_state())
        self._bof_code_build()

    @rpc(loop=False)
    def bof_sound_path(self, name):
        folder = self._bof_recall("sounds")
        port = BM.load_port(self._bof_label) or {}
        return BM.sound_file(BM.SM.sound_index(folder), name, port) if folder else ""

    @rpc
    def bof_sounds_browse(self):
        d = self.window.ask_folder("bof_modes_sounds", "Pick this game's extract folder (its sounds)")
        if d:
            self.bof_set_sounds(d)

    @rpc
    def bof_set_sounds(self, folder):
        self._bof_need()
        self._bof_remember("sounds", folder or "")
        self._bof_publish(sounds=self._bof_sounds_state(BM.load_port(self._bof_label) or {}))

    @rpc
    def bof_set_iso(self, path):
        self._bof_need()
        self._bof_remember("stock", (path or "").strip())
        self._bof_publish(build=self._bof_build_state())

    @rpc
    def bof_iso_browse(self):
        p = self.window.ask_open("bof_modes_stock", "Pick the game's .fun",
                                 filetypes=[("Barrels of Fun updates", "*.fun")])
        if p:
            self.bof_set_iso(p)

    @rpc
    def bof_set_out(self, path):
        self._bof_need()
        self._bof_remember("out", (path or "").strip())
        self._bof_publish(build=self._bof_build_state())

    @rpc
    def bof_out_browse(self):
        d = self.window.ask_folder("bof_modes_out", "Where the modes folder goes")
        if d:
            self.bof_set_out(os.path.join(d, self._bof_need()))

    @rpc
    def bof_reveal(self, what="folder"):
        from .shellx_common import reveal
        if what == "out":
            reveal(self._bof_build_state().get("out") or "")
        else:
            reveal(BM.title_dir(self._bof_need()))

    # ------------------------------------------------------------------ build
    @rpc
    def bof_build(self):
        label = self._bof_need()
        if self._bof_running:
            raise ValueError("a build is running")
        b = self._bof_build_state()
        if b.get("no_build"):
            raise ValueError(b["no_build"])
        out = b.get("out") or ""
        if not out and not b.get("in_project"):
            raise ValueError("Say where the modes folder goes first")
        modes, problems = BM.check(label)
        if problems:
            raise ValueError("Fix the %d problem(s) the check found first" % len(problems))
        if b.get("in_project"):
            msg = "The modes are ready. Write the update to get them onto the machine."
            self._bof_build = {"lines": [], "done": True, "ok": True, "msg": msg}
            self.log("Barrels of Fun modes: " + msg, "info")
            self._bof_publish(build=self._bof_build_state())
            self.window.select_tab("write")
            return
        self._bof_running = True
        self._bof_build = {"lines": [], "done": False, "ok": False, "msg": "Writing the folder...",
                           "started": time.time(), "modes": len(modes), "pct": 0}
        self._bof_publish(build=self._bof_build_state())
        threading.Thread(target=self._bof_build_worker, args=(label, out), daemon=True,
                         name="bof-modes-build").start()

    def _bof_access_words(self, label, log):
        """The spoken scores' words of a title that says scores (PAD-2357) -> how many the folder has. With none the
        build goes on: the game then has no Spoken Scores row."""
        from ..plugins import mode_access as MA
        try:
            return MA.sync(BM.title_dir(label), log=log, project=self.project(), title=(BM, label))
        except Exception as e:                              # noqa: BLE001 - the modes still go on the card
            log("The words for spoken scores and captions could not be made (%s)." % e)
            return 0

    def _bof_build_worker(self, label, out):
        lines = self._bof_build["lines"]
        ok, msg = False, ""
        try:
            self._bof_access_words(label, lambda m, *_a, **_k: lines.append(m))
            BM.build(label, out, log=lines.append)
            ok, msg = True, "Wrote %s with %d mode(s)." % (out, self._bof_build.get("modes") or 0)
        except Exception as e:                              # noqa: BLE001 - the card says why
            msg = "The build stopped: %s" % e
        self.ctx.loop.post(self._bof_build_end, ok, msg)

    def _bof_build_end(self, ok, msg):
        self._bof_running = False
        b = self._bof_build = dict(self._bof_build or {})
        b.update({"lines": list(b.get("lines") or [])[-14:], "done": True, "ok": ok, "msg": msg,
                  "secs": int(time.time() - b.get("started", time.time()))})
        self.log("Barrels of Fun modes: " + msg, "info" if ok else "error")
        self._bof_publish(build=self._bof_build_state())

    @rpc
    def bof_build_cancel(self):
        pass                                                # a build takes a second

    # ------------------------------------------------------------------ Try it
    def _bof_try_base(self):
        env = os.environ.get(BM.TRY_ENV)
        if env:
            return env
        from ..core import config
        return os.path.join(os.path.dirname(config.SETTINGS_FILE), "bof_modes_try")

    @rpc
    def bof_try(self):
        """The .fun in the Emulate BoF tab with these modes in it -> True when the start was handed over."""
        label = self._bof_need()
        if self._change_press("bof", label):       # PAD-2746: a change is going into the game that is up
            return True
        fun = self._bof_build_state().get("iso") or ""
        if not fun or not os.path.isfile(fun):
            raise ValueError("Pick the .fun of %s first" % BM.display_name(label))
        _modes, problems = BM.check(label)
        if problems:
            raise ValueError("Fix the %d problem(s) the check found first" % len(problems))
        watch = BW.Watched()                       # PAD-2392: its blocks light up as they run
        self._bof_access_words(label, self.log)
        with self._trial_folder("bof", label, BM) as folder:
            pad = BM.stage_try(label, self._bof_try_base(), watch=watch, **folder)
        from ..plugins.mode_lights import room_into
        room_into("bof", label, pad)                # PAD-2616
        watch.mark(pad, self._bot_fast)
        emu = self.window.service("emulate_bof")
        if emu is None or not hasattr(emu, "launch_fun"):
            raise ValueError("the Emulate BoF tab is not in this app")
        self.window.select_tab("emulate_bof")
        if not emu.launch_fun(fun, pad_dir=pad):
            return False
        self._watch_begin("bof", label, watch, rig_helper(bof, watch.run),
                        clocks=self._run_clocks("bof", label, BM))
        self._change_begin("bof", label, pad, self._change_maker(BM, "bof", label))   # PAD-2746
        return True
