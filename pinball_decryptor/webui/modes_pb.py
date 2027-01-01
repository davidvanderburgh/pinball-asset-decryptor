"""The Modes tab on a Pinball Brothers game (PAD-2032): custom modes for Alien, ABBA, Queen and Predator.

The Spooky editor's model (webui/modes_spooky.py) for PB: no project, a title's modes are one folder of
``key = value`` files that PAD's runtime (``tools/padvm/padvm_pbio.so``, rules in ``pbmodes.h``) plays inside the
retail game. ``PbModesMixin``, the ``pb`` key of the ``modes`` state:

* the title is the selected update's (plugins/pb/custom_modes.label_for_card);
* the title's modes, each the JJP form with the keys the PB runtime runs (custom_modes.FORM_GROUPS), every name
  picked from the port report, the checker after every edit;
* Build: a small update of PAD's with the runtime and the modes (in-process on a worker);
* Try it: the stock update in the Emulate PB tab with the modes (run_game.sh's PADVM_DIR).

The page is the JJP page's (static/js/tabs/modes_jjp.js, ``PbModes``) with its calls on ``modes.pb_*``.
"""
import os
import threading
import time

from ..core import mode_groups as MG   # PAD-2264
from ..core import block_watch as BW   # PAD-2392
from ..core import mode_notes as MN
from ..core import name_order as NO   # PAD-2265
from ..core import shot_places as SP
from ..plugins.pb import custom_modes as PM
from . import emulate_pb_core as pbc
from ..plugins import mode_sounds as MSND, title_store
from ..plugins import mode_access as _MA
from .modes_myblocks import MyBlocksMixin   # PAD-2711
from . import modes_maker_views as MV
from .modes_blockwatch import rig_helper
from .modes_code import code   # PAD-2495
from .modes_own import own   # PAD-2494
from .modes_share import share
from .modes_places import places   # PAD-2367
from .tabs.base import rpc

#: app settings key: {"stock": {label: path}, "out": {label: path}, "sounds": {label: folder}}
SETTINGS_KEY = "pb_modes"


class PbModesMixin(places("pb", lambda: PM), share("pb", lambda: PM), own("pb", lambda: PM),
                   code("pb", lambda: PM), MyBlocksMixin):
    _pb_label = ""
    _pb_file = ""
    _pb_build = None
    _pb_running = False

    # ------------------------------------------------------------------ gate
    def _pb_on(self):
        mfr = getattr(self.window, "current_mfr", None)
        return bool(mfr is not None and getattr(mfr.capabilities, "pb_modes", False))

    def _pb_card(self):
        v = getattr(self.window, "extract_input_var", None)
        try:
            return (v.get() if v is not None else "").strip()
        except Exception:                                   # noqa: BLE001
            return ""

    def _pb_hook_card(self):
        v = getattr(self.window, "extract_input_var", None)
        if v is None or v is getattr(self, "_pb_card_hooked", None):
            return
        self._pb_card_hooked = v

        def changed(*_a):
            if self._pb_on() and getattr(self, "_visible", False):
                self._post(self.pb_refresh)
        v.trace_add("write", changed)

    def _pb_settings(self):
        s = getattr(self.app, "_settings", None)
        if not isinstance(s, dict):
            s = self.__dict__.setdefault("_pb_local_settings", {})
            return s.setdefault(SETTINGS_KEY, {})
        d = s.get(SETTINGS_KEY)
        if not isinstance(d, dict):
            d = s[SETTINGS_KEY] = {}
        return d

    def _pb_remember(self, kind, value):
        self._pb_settings().setdefault(kind, {})[self._pb_label] = value

    def _pb_recall(self, kind):
        return (self._pb_settings().get(kind) or {}).get(self._pb_label, "")

    def _pb_need(self):
        if not self._pb_label:
            raise ValueError("select a Pinball Brothers game's update first")
        return self._pb_label

    # ------------------------------------------------------------------ state
    def pb_refresh(self):
        titles = PM.titles()
        self._pb_hook_card()
        card = self._pb_card()
        label = PM.label_for_card(card)
        if label != self._pb_label:
            self._pb_label, self._pb_file, self._pb_build = label, "", None
        port = (PM.load_port(self._pb_label) or {}) if self._pb_label else {}
        st = {"on": True, "ns": "pb", "maker": "Pinball Brothers", "titles": titles, "label": self._pb_label,
              "max": PM.MAX_MODES, "card": card, "card_name": os.path.basename(card),
              "ports_dir": "tools/pb_modes/ports",
              "intro": "Custom modes that run inside a Pinball Brothers game. Its own switches start them, its own "
                       "scoring pays them, and its own sounds, lamps and coils go with them. A panel over the "
                       "game's screen shows the mode. "
                       "The game's own modes wait until yours ends, and can be changed too.",
              "build_head": "a small update with the mode runtime and these modes, installed after the stock one",
              "build_tip": "Writes the small update: it takes a second or two",
              "groups": [{"title": g, "keys": list(ks)} for g, ks in PM.form_groups(port) if ks],
              "title_keys": list(PM.title_form(port)), "fields": self._pb_fields()}
        title_store.quiet_form(st, port)                    # PAD-2488
        title_store.caption_form(st, port)                  # PAD-2489
        if self._pb_label:
            title = next((t for t in titles if t["label"] == self._pb_label), None)
            st["title"] = title
            st["can_run"] = bool(title and title["can_run"])
            modes = NO.by_name(PM.list_modes(self._pb_label), lambda m: m["name"])      # PAD-2265
            if self._pb_file not in [m["file"] for m in modes]:
                self._pb_file = modes[0]["file"] if modes else ""
            st["modes"] = modes
            st["mode_groups"] = MG.load(PM.title_dir(self._pb_label))   # PAD-2264
            st["open"] = self._pb_file
            st["form"] = dict(PM.read_mode(self._pb_label, self._pb_file)) if self._pb_file else {}
            st["kind"] = PM.mode_kind(self._pb_label, self._pb_file) if self._pb_file else "form"
            # PAD-2221: the mode maker's own notes on it, beside it as <name>.notes.md
            st["notes"] = MN.read_notes(MN.notes_path(PM.title_dir(self._pb_label), self._pb_file)) if self._pb_file else ""
            st["blocks"] = self._pb_blocks_state(port) if st["kind"] == "blocks" else None
            st.update(self._pb_code_parts())                          # PAD-2495: its own code
            # PAD-2037: a video mode's row has its own page; New video mode where the title can play one
            from ..plugins.pb import video_modes as PV
            st["video_ok"], st["video_why"] = PV.can_play(self._pb_label)
            st["video_place"] = PV.place(self._pb_label)
            st["video"] = self._pb_video_state() if st["kind"] == "video" else None
            st["title_cfg"] = dict(PM.read_title(self._pb_label))
            st["field_shots"] = SP.placed(port, st["title_cfg"].get("shot_lamp", ""))   # PAD-2593: picked on the playfield
            st["music_modes"] = MSND.names_on_form(self)          # PAD-2492: sound_by_mode
            st["film"] = self._pb_film_state()
            st["folder"] = PM.title_dir(self._pb_label)
            st["names"] = {k: PM.names_for(port, k, st["folder"]) for k in ("switches", "sound", "font", "lamps",
                                                                           "coil_pulse", "coil_hold", "events",
                                                                           "after", "held", "played", "in_place", "sound_or_file",
                                                                           "sound_file",
                                                                           "picture_file", "video_file")}
            st["check"] = self._pb_check_state()
            st["own"] = self._pb_own()                              # PAD-2494: the game's own modes
            st["layout"] = self._pb_layout()
            st["sounds"] = self._pb_sounds_state(port)
            st["build"] = self._pb_build_state()
            st["points_scale"] = 1
            st["points_round"] = 0
            st["game_name"] = port.get("title") or ""
        self.set(pb=st)
        self._watch_show()                                  # PAD-2392: another mode may be open, or this one saved

    def _pb_blocks_state(self, port):
        """PAD-2035: the open blocks mode: its program, what the editor offers on this game, what is wrong with it."""
        folder = PM.title_dir(self._pb_label)
        prog, mine = self._mine_open("pb", self._pb_file, PM.read_blocks(self._pb_label, self._pb_file))   # PAD-2711
        choices = dict(PM.blocks_names(port, folder), mine=mine)
        choices["settings"] = PM.SM.setting_ids(PM.read_mode(self._pb_label, self._pb_file))   # PAD-2367
        choices["playfield_rpc"] = "modes.pb_blocks_playfield"   # PAD-2041
        choices["field_shots"] = SP.placed(port, PM.read_title(self._pb_label).get("shot_lamp", ""))   # PAD-2574
        names = {"switches": choices["shots"], "lamps": choices["lamps"], "sound": choices["sounds"],
                 "coil_pulse": choices["coils"], "files": choices["own_sounds"] + choices["own_clips"]}
        choices["modes"] = [{"slug": m["file"][:-5], "name": m["name"]} for m in NO.by_name(PM.list_modes(self._pb_label), lambda m: m["name"])
                            if m["file"] != self._pb_file]                   # PAD-2240: Start / End another mode
        names["modes"] = [m["slug"] for m in choices["modes"]]
        marks = []
        return {"program": prog, "choices": choices, "cpp": "",
                "problems": PM.mk().pb().problems(prog, names, port, marks=marks),
                "marks": [dict(m, kind="problem") for m in marks if m["paths"]],   # PAD-2223
                "code": self._pb_file[:-5]}

    # ------------------------------------------------------------------ video modes (PAD-2037)
    def _pb_access_words(self, label, log=None):
        """PAD-2138: the spoken scores' words into the title's mode folder when its title.cfg asks for them
        (plugins/mode_access.py), so the build carries them."""
        from ..plugins import mode_access as MA
        try:
            return MA.sync(PM.title_dir(label), log=log or self.log, project=self.project(), title=(PM, label))
        except Exception as e:                              # noqa: BLE001
            self.log("Pinball Brothers modes: the words for spoken scores and captions could not be made (%s)." % e, "warning")
            return 0

    @rpc
    def pb_new_video_mode(self, name="My video mode", kind=None):
        """New video mode: the document in the title's mode folder and the .mode that plays it, opened in the Video
        modes editor."""
        from ..plugins.pb import video_modes as PV
        label = self._pb_need()
        slug, fn = PV.new_video_mode(label, (name or "").strip() or "My video mode", kind or None)
        self._pb_file = fn
        self.pb_refresh()
        self._pb_open_editor(label, slug)
        return fn

    @rpc
    def pb_open_video(self):
        """The open mode's video mode, in the Video modes editor."""
        label = self._pb_need()
        slug = PM.read_mode(label, self._pb_file).get("video_mode", "") if self._pb_file else ""
        if not slug:
            raise ValueError("This mode plays no video mode")
        return self._pb_open_editor(label, slug)

    def _pb_open_editor(self, label, slug):
        vm = self.window.service("vmodes")
        if vm is None:
            return False
        vm.use_pb(label)
        vm.refresh()
        vm.select(slug)
        self.window.select_tab("vmodes")
        return True

    def _pb_video_state(self):
        """The open video mode: its document's title and phases, how it was last built, the cabinet's buttons."""
        import json
        from ..plugins.pb import video_modes as PV
        label = self._pb_label
        slug = PM.read_mode(label, self._pb_file).get("video_mode", "")
        out = {"slug": slug, "title": slug, "phases": 0, "built": None, "place": PV.place(label), "broken": ""}
        try:
            from ..core.video_mode import document as D
            doc = D.load(PV.doc_path(label, slug))
            out.update(title=doc.get("title") or slug, phases=len(doc.get("phases") or []))
        except Exception as e:                              # noqa: BLE001 - said on the page
            out["broken"] = str(e)[:300]
        try:
            with open(os.path.join(PV.doc_dir(label, slug), PV.STAMP_DIR, "build.json"), encoding="utf-8") as f:
                out["built"] = json.load(f)
        except (OSError, ValueError):
            pass
        return out

    def _pb_fields(self):
        out = {}
        keys = [k for _g, ks in PM.FORM_GROUPS for k in ks] + list(PM.TITLE_FORM)
        for k in keys:
            kind = PM.key_kind(k)
            choices = list(kind) if isinstance(kind, tuple) else []
            out[k] = PM.SM.GF.field(k, {"label": PM.LABELS.get(k, k), "kind": "choice" if choices else kind,
                      "choices": choices, "default": PM.DEFAULTS.get(k, "")})
        return out

    def _pb_check_state(self):
        try:
            modes, problems = PM.check(self._pb_label)
        except Exception as e:                              # noqa: BLE001
            return {"ok": False, "problems": [str(e)], "n": 0}
        return {"ok": not problems, "problems": problems, "n": len(modes), "when": time.strftime("%H:%M:%S")}

    def _pb_sounds_state(self, port):
        folder = self._pb_recall("sounds")
        idx = PM.SM.sound_index(folder) if folder else {}
        have = [n for n in port.get("sounds") or () if PM.sound_file(idx, n, port)] if idx else []
        return {"folder": folder or "", "have": have, "total": len(port.get("sounds") or ())}

    def _pb_out_folder(self):
        v = getattr(self.window, "write_output_var", None)
        cands = []
        try:
            cands.append(v.get().strip() if v is not None else "")
        except Exception:                                   # noqa: BLE001
            pass
        cands += [os.path.join(os.path.expanduser("~"), "Documents"), os.path.expanduser("~")]
        for d in cands:
            n = (d or "").replace("\\", "/").lower()
            if d and os.path.isdir(d) and not n.startswith("d:/pinball/images"):
                return d
        return os.path.expanduser("~")

    def _pb_build_state(self):
        card = self._pb_card()
        if PM.label_for_card(card) != self._pb_label:
            card = ""
        stock = self._pb_recall("stock") or card or PM.find_stock(self._pb_label, PM.stock_folders(self._pb_card()))
        out = self._pb_recall("out") or PM.default_out(self._pb_label, stock, self._pb_out_folder())
        b = dict(self._pb_build or {})
        b.update({"iso": stock, "out": out, "running": self._pb_running, "busy": self._pb_running,
                  "install_note": PM.install_note(self._pb_label)})
        return b

    def _pb_publish(self, **parts):
        st = dict(self.get("pb") or {})
        st.update(parts)
        if "title_cfg" in parts:
            st["layout"] = self._pb_layout()
        self.set(pb=st)
        self._watch_show()                                  # PAD-2392: another mode may be open, or this one saved

    # ------------------------------------------------------------------ rpcs
    @rpc
    def pb_open(self, fn):
        self._pb_file = os.path.basename(fn or "")
        self.pb_refresh()

    @rpc
    def pb_new(self, name="New Mode", how="form"):
        """A new mode (PAD-2035: made with blocks or with the form)."""
        self._pb_file = PM.new_mode(self._pb_need(), (name or "New Mode").strip() or "New Mode", how or "form")
        self.pb_refresh()
        return self._pb_file

    def _pb_sheet_source(self):
        """PAD-2041: the Rules sheet of this title's modes (webui/modes_sheet.py); None with no title open."""
        from .modes_sheet import _MakerSheet
        if not self._pb_label:
            return None
        title = next((t for t in PM.titles() if t["label"] == self._pb_label), None) or {}
        return _MakerSheet(PM, self._pb_label, title.get("name") or "")

    @rpc
    def pb_blocks_script(self, program):
        """PAD-2041: the Script page's text for this blocks mode. ``{"text"}``."""
        return MV.script_text(PM._bm(), program)

    @rpc
    def pb_blocks_read_script(self, text):
        """PAD-2041: the program typed script text is: ``{"program"}``, or ``{"error", "line"}``."""
        return MV.read_script(PM._bm(), text)

    @rpc
    def pb_blocks_save(self, fn, program):
        """PAD-2035: the Blocks editor's whole program (after each change), saved. *fn* is the mode it was made for:
        one opened since is left alone. The game's runtime plays it as it is: there is nothing to build."""
        label = self._pb_need()
        if os.path.basename(fn or "") != self._pb_file:
            return
        program = self._mine_saved("pb", self._pb_file, program or {})   # PAD-2711
        PM.save_blocks(label, self._pb_file, program)
        self._blocks_clock("pb", label, PM, self._pb_file, program)          # PAD-2665
        self._change_saved("pb", label, PM.read_mode(label, self._pb_file).get("name") or self._pb_file)
        port = PM.load_port(label) or {}
        self._pb_publish(form=dict(PM.read_mode(label, self._pb_file)), blocks=self._pb_blocks_state(port), check=self._pb_check_state())

    @rpc
    def pb_blocks_playfield(self):
        """PAD-2036: the Playfield and Light shows pages' field: the game's lamps at their places (the port's ``lamp_xy``,
        on the editor's 300 x 600 picture), all of them RGB. PAD-2574: with the shots they mark."""
        label = self._pb_label
        return MV.shot_playfield(PM.load_port(label) if label else None, PM.read_title(label).get("shot_lamp", "") if label else "",
                                 "PAD doesn't know where this game's lights sit, so pick its shots from the list.")

    @rpc
    def pb_notes_save(self, text, fn=""):
        """PAD-2221: the Notes page's text, written as the open mode's notes. *fn* is the mode it was typed
        for: one opened since is left alone. ``{"ok", "error", "notes"}``."""
        if not self._pb_label or not self._pb_file or (fn and os.path.basename(fn) != self._pb_file):
            return {"ok": False, "error": "That mode is not open.", "notes": ""}
        res = MN.save(MN.notes_path(PM.title_dir(self._pb_label), self._pb_file), text)
        self._pb_publish(notes=res["notes"])
        return res

    @rpc
    def pb_group(self, op, args=None):
        """PAD-2264: a change to the list's folders (core.mode_groups.act): ``set``, ``remove`` or ``move``."""
        res = MG.act(PM.title_dir(self._pb_label) if self._pb_label else "", op, args)
        self._pb_publish(mode_groups=res["groups"])
        return res

    @rpc
    def pb_duplicate(self):
        if self._pb_file:
            self._pb_file = PM.duplicate_mode(self._pb_need(), self._pb_file)
        self.pb_refresh()

    @rpc
    def pb_delete(self):
        if not self._pb_file:
            return
        from . import compat
        name = PM.read_mode(self._pb_label, self._pb_file).get("name") or self._pb_file
        if not compat.messagebox.askyesno("Delete mode", "Delete the mode \"%s\"?" % name):
            return
        PM.delete_mode(self._pb_label, self._pb_file)
        self._pb_file = ""
        self.pb_refresh()
        return True

    @rpc
    def pb_set(self, key, value):
        """One field of the open mode (saved at once), or of title.cfg (``title:<key>``)."""
        label = self._pb_need()
        value = "" if value is None else str(value).strip()
        if key.startswith("title:"):
            vals = PM.read_title(label)
            vals[key[6:]] = value
            PM.write_title(label, vals)
        else:
            if not self._pb_file:
                raise ValueError("no mode open")
            if key == "code" or key not in PM.ms().KEYS:       # PAD-2495: the code page sets code
                raise ValueError("unknown key %s" % key)
            vals = PM.read_mode(label, self._pb_file)
            vals[key] = value
            PM.write_mode(label, self._pb_file, vals)
        self._change_saved("pb", label, (PM.read_mode(label, self._pb_file).get("name") if self._pb_file else "")
                           or self._pb_file or "The title")       # PAD-2746
        self._pb_publish(form=dict(PM.read_mode(label, self._pb_file)) if self._pb_file else {},
                         title_cfg=dict(PM.read_title(label)), modes=PM.list_modes(label),
                         check=self._pb_check_state())

    @rpc
    def pb_check(self):
        self._pb_publish(check=self._pb_check_state())
        self._pb_code_build()

    @rpc(loop=False)
    def pb_sound_path(self, name):
        folder = self._pb_recall("sounds")
        return PM.sound_file(PM.SM.sound_index(folder), name) if folder else ""

    @rpc
    def pb_sounds_browse(self):
        d = self.window.ask_folder("pb_modes_sounds", "Pick this game's extract folder (its sounds)")
        if d:
            self.pb_set_sounds(d)

    @rpc
    def pb_set_sounds(self, folder):
        self._pb_need()
        self._pb_remember("sounds", folder or "")
        self._pb_publish(sounds=self._pb_sounds_state(PM.load_port(self._pb_label) or {}))

    @rpc
    def pb_set_iso(self, path):
        self._pb_need()
        self._pb_remember("stock", (path or "").strip())
        self._pb_publish(build=self._pb_build_state())

    @rpc
    def pb_iso_browse(self):
        p = self.window.ask_open("pb_modes_stock", "Pick the game's stock update",
                                 filetypes=[("Pinball Brothers updates", "*.upd")])
        if p:
            self.pb_set_iso(p)

    @rpc
    def pb_set_out(self, path):
        self._pb_need()
        self._pb_remember("out", (path or "").strip())
        self._pb_publish(build=self._pb_build_state())

    @rpc
    def pb_out_browse(self):
        b = self._pb_build_state()
        name = os.path.basename(b.get("out") or "") or PM.IO_OUT_NAME
        p = self.window.ask_save("pb_modes_out", "Where the update with your modes goes", initialfile=name)
        if p:
            self.pb_set_out(p)

    @rpc
    def pb_reveal(self, what="folder"):
        from .shellx_common import reveal
        if what == "out":
            reveal(os.path.dirname(self._pb_build_state().get("out") or ""))
        else:
            reveal(PM.title_dir(self._pb_need()))

    # ------------------------------------------------------------------ build
    @rpc
    def pb_build(self):
        label = self._pb_need()
        if self._pb_running:
            raise ValueError("a build is running")
        b = self._pb_build_state()
        stock, out = b.get("iso") or "", b.get("out") or ""
        if not stock or not os.path.isfile(stock):
            raise ValueError("Pick the stock update of %s first" % PM.display_name(label))
        if not out:
            raise ValueError("Say where the new update goes first")
        if os.path.normcase(os.path.abspath(stock)) == os.path.normcase(os.path.abspath(out)):
            raise ValueError("The new update cannot replace the stock one")
        self._pb_access_words(label, _MA.said_later)
        modes, problems = PM.check(label)
        if problems:
            raise ValueError("Fix the %d problem(s) the check found first" % len(problems))
        self._pb_running = True
        self._pb_build = {"lines": [], "done": False, "ok": False, "msg": "Starting the build...",
                          "started": time.time(), "modes": len(modes), "pct": 0}
        self._pb_publish(build=self._pb_build_state())
        threading.Thread(target=self._pb_build_worker, args=(label, stock, out), daemon=True,
                         name="pb-modes-build").start()

    def _pb_build_worker(self, label, stock, out):
        lines = self._pb_build["lines"]
        ok, msg = False, ""
        try:
            self._pb_access_words(label, lambda t, *_a, **_k: lines.append(t))   # with when each word is said, which takes a while (PAD-2578)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            PM.build(label, stock, out, log=lines.append)
            ok, msg = True, "Built %s (%d KB)." % (os.path.basename(out), os.path.getsize(out) // 1024)
        except Exception as e:                              # noqa: BLE001 - the card says why
            msg = "The build stopped: %s" % e
        self.ctx.loop.post(self._pb_build_end, ok, msg)

    def _pb_build_end(self, ok, msg):
        self._pb_running = False
        b = self._pb_build = dict(self._pb_build or {})
        b.update({"lines": list(b.get("lines") or [])[-14:], "done": True, "ok": ok, "msg": msg,
                  "secs": int(time.time() - b.get("started", time.time()))})
        self.log("Pinball Brothers modes: " + msg, "info" if ok else "error")
        self._pb_publish(build=self._pb_build_state())

    @rpc
    def pb_build_cancel(self):
        pass                                                # a build takes a second or two

    # ------------------------------------------------------------------ Try it
    def _pb_try_base(self):
        env = os.environ.get(PM.TRY_ENV)
        if env:
            return env
        from ..core import config
        return os.path.join(os.path.dirname(config.SETTINGS_FILE), "pb_modes_try")

    @rpc
    def pb_try(self):
        """The stock update in the Emulate PB tab with these modes in it -> True when the start was handed over."""
        label = self._pb_need()
        if self._change_press("pb", label):       # PAD-2746: a change is going into the game that is up
            return True
        stock = self._pb_build_state().get("iso") or ""
        if not stock or not os.path.isfile(stock):
            raise ValueError("Pick the stock update of %s first (under Build)" % PM.display_name(label))
        self._pb_access_words(label)
        _modes, problems = PM.check(label)
        if problems:
            raise ValueError("Fix the %d problem(s) the check found first" % len(problems))
        watch = BW.Watched()                    # PAD-2392: the blocks modes say which block runs
        with self._trial_folder("pb", label, PM) as folder:
            vm = PM.stage_try(label, self._pb_try_base(), watch=watch, **folder)
        from ..plugins.mode_lights import room_into
        room_into("pb", label, vm)                # PAD-2616
        watch.mark(vm, self._bot_fast)
        emu = self.window.service("emulate_pb")
        if emu is None or not hasattr(emu, "launch_file"):
            raise ValueError("the Emulate PB tab is not in this app")
        self.window.select_tab("emulate_pb")
        if not emu.launch_file(stock, vm_dir=vm):
            return False
        self._watch_begin("pb", label, watch, rig_helper(pbc, watch.run, kind=pbc.kind_of(stock)),
                        clocks=self._run_clocks("pb", label, PM))
        self._change_begin("pb", label, vm, self._change_maker(PM, "pb", label))   # PAD-2746
        return True
