"""The Modes tab on a Spooky game (PAD-1417): custom modes for Spooky's Unity titles and Looney
Tunes (Godot, PAD-1419).

The JJP editor's model (webui/modes_jjp.py) for Spooky: no project, a title's modes are one
folder of ``key = value`` files that PAD's runtime reads inside the retail game
(tools/spooky_emu/modes: ``padunity.so`` + ``PadModes.dll``; Looney Tunes ``pad_modes.gd``).  ``SpookyModesMixin``, the ``spk``
key of the ``modes`` state:

* the title is the selected card's (its update file: the game by its name, the version from
  it), a card no port report knows says so;
* the title's modes, each the JJP form with the keys the Spooky runtime runs
  (plugins/spooky/custom_modes.FORM_GROUPS), every name picked from the port report;
* the checker (the build's own, ``mkspkmodes.check_modes``) after every edit;
* Build: the stock update in, the same update with the runtime and the modes out (its launch
  line preloads the runtime; Looney Tunes: an override.cfg loads it), in-process on a worker -
  no Linux needed;
* Try it: the runtime and the modes staged as the update's ``pad/`` folder, and the Emulate
  tab started on the stock update with them (run_game.sh SPK_PAD_OVERLAY).

The page is the JJP page's (static/js/tabs/modes_jjp.js) with its calls on ``modes.spk_*``.
"""
import os
import sys
import threading
import time

from ..core import block_watch as BW   # PAD-2392
from ..core import mode_groups as MG   # PAD-2264
from ..core import mode_notes as MN
from ..core import name_order as NO   # PAD-2265
from ..core import shot_places as SP
from ..plugins.spooky import custom_modes as SM
from ..plugins import mode_sounds as MSND, title_store
from ..plugins import mode_access as _MA
from .modes_myblocks import MyBlocksMixin   # PAD-2711
from . import modes_maker_views as MV
from .modes_places import places   # PAD-2367
from .modes_code import code   # PAD-2495
from .modes_own import own   # PAD-2494
from .modes_share import share
from .tabs.base import rpc

#: app settings key: {"stock": {label: path}, "out": {label: path}, "sounds": {label: folder}}
SETTINGS_KEY = "spooky_modes"

#: PAD-2392: Try it watches the blocks run (modes_proc.py turns it off for the makers it copies this for whose modes have no blocks)
WATCHES = True


class SpookyModesMixin(places("spk", lambda: SM), share("spk", lambda: SM), own("spk", lambda: SM),
                       code("spk", lambda: SM), MyBlocksMixin):
    _spk_label = ""
    _spk_file = ""
    _spk_build = None
    _spk_running = False
    _spk_cancel = False

    # ------------------------------------------------------------------ gate
    def _spk_on(self):
        mfr = getattr(self.window, "current_mfr", None)
        return bool(mfr is not None and getattr(mfr.capabilities, "spooky_modes", False))

    def _spk_card(self):
        v = getattr(self.window, "extract_input_var", None)
        try:
            return (v.get() if v is not None else "").strip()
        except Exception:                                   # noqa: BLE001
            return ""

    def _spk_hook_card(self):
        v = getattr(self.window, "extract_input_var", None)
        if v is None or v is getattr(self, "_spk_card_hooked", None):
            return
        self._spk_card_hooked = v

        def changed(*_a):
            if self._spk_on() and getattr(self, "_visible", False):
                self._post(self.spk_refresh)
        v.trace_add("write", changed)

    def _spk_settings(self):
        s = getattr(self.app, "_settings", None)
        if not isinstance(s, dict):
            s = self.__dict__.setdefault("_spk_local_settings", {})
            return s.setdefault(SETTINGS_KEY, {})
        d = s.get(SETTINGS_KEY)
        if not isinstance(d, dict):
            d = s[SETTINGS_KEY] = {}
        return d

    def _spk_remember(self, kind, value):
        self._spk_settings().setdefault(kind, {})[self._spk_label] = value

    def _spk_recall(self, kind):
        return (self._spk_settings().get(kind) or {}).get(self._spk_label, "")

    def _spk_need(self):
        if not self._spk_label:
            raise ValueError("select a Spooky game's update first")
        return self._spk_label

    # ------------------------------------------------------------------ state
    def spk_refresh(self):
        titles = SM.titles()
        self._spk_hook_card()
        card = self._spk_card()
        label = SM.label_for_card(card)
        if label != self._spk_label:
            self._spk_label, self._spk_file, self._spk_build = label, "", None
        port = (SM.load_port(self._spk_label) or {}) if self._spk_label else {}
        # a title's screen may not show every Screen key (Alice Cooper: no fonts, no box colour)
        st = {"on": True, "ns": "spk", "maker": "Spooky", "titles": titles, "label": self._spk_label,
              "max": SM.MAX_MODES, "card": card, "card_name": os.path.basename(card),
              "card_why": "" if self._spk_label else SM.no_modes_why(card),
              # a group with nothing left on this title is not drawn (Jetsons, PAD-1422)
              "groups": [{"title": g, "keys": list(ks)} for g, ks in SM.form_groups(port) if ks],
              "title_keys": list(SM.title_form(port)), "fields": self._spk_fields()}
        title_store.quiet_form(st, port)                    # PAD-2488
        title_store.caption_form(st, port)                  # PAD-2489
        if self._spk_label:
            title = next((t for t in titles if t["label"] == self._spk_label), None)
            st["title"] = title
            st["can_run"] = bool(title and title["can_run"])
            if st["can_run"]:
                modes = NO.by_name(SM.list_modes(self._spk_label), lambda m: m["name"])      # PAD-2265
                if self._spk_file not in [m["file"] for m in modes]:
                    self._spk_file = modes[0]["file"] if modes else ""
                st["modes"] = modes
                st["mode_groups"] = MG.load(SM.title_dir(self._spk_label))   # PAD-2264
                st["open"] = self._spk_file
                st["form"] = dict(SM.read_mode(self._spk_label, self._spk_file)) if self._spk_file else {}
                # PAD-1675: a video mode's row has its own page; New video mode only where the runtime plays one
                st["kind"] = SM.mode_kind(self._spk_label, self._spk_file) if self._spk_file else "form"
                # PAD-2221: the mode maker's own notes on it, beside it as <name>.notes.md
                st["notes"] = MN.read_notes(MN.notes_path(SM.title_dir(self._spk_label), self._spk_file)) if self._spk_file else ""
                # PAD-2039: New mode offers blocks where the title's runtime plays them
                st["blocks_ok"] = SM.plays_blocks(self._spk_label)
                st["blocks"] = self._spk_blocks_state(port) if st["kind"] == "blocks" else None
                st.update(self._spk_code_parts())                          # PAD-2495: its own code
                from ..plugins.spooky import video_modes as SV
                st["video_ok"], st["video_why"] = SV.can_play(self._spk_label)
                st["video_place"] = SV.place(self._spk_label)
                st["video"] = self._spk_video_state() if st["kind"] == "video" else None
                st["title_cfg"] = dict(SM.read_title(self._spk_label))
                st["field_shots"] = SP.placed(port, st["title_cfg"].get("shot_lamp", ""))   # PAD-2593: picked on the playfield
                st["music_modes"] = MSND.names_on_form(self)          # PAD-2492: sound_by_mode
                st["film"] = self._spk_film_state()
                st["folder"] = SM.title_dir(self._spk_label)
                st["names"] = {k: SM.names_for(port, k, st["folder"]) for k in ("switches", "sound", "font", "lamps", "coil_pulse",
                                                                       "coil_hold", "events", "after", "held", "played", "sound_or_file",
                                                                       "sound_file", "picture_file")}
                st["names"]["video_file"] = SM.videos_to_pick(port, st["folder"])
                st["check"] = self._spk_check_state()
                st["own"] = self._spk_own()                              # PAD-2494: the game's own modes
                st["layout"] = self._spk_layout()
                st["sounds"] = self._spk_sounds_state(port)
                st["build"] = self._spk_build_state()
                st["points_scale"] = port.get("points_scale") or 1
                st["points_round"] = port.get("points_round") or 0
                st["game_name"] = port.get("title") or ""
        self.set(spk=st)
        self._watch_show()                                  # PAD-2392: another mode may be open, or this one saved

    def _spk_blocks_state(self, port):
        """PAD-2039: the open blocks mode: its program, what the editor offers on this game, what is wrong with it."""
        folder = SM.title_dir(self._spk_label)
        prog, mine = self._mine_open("spk", self._spk_file, SM.read_blocks(self._spk_label, self._spk_file))   # PAD-2711
        choices = dict(SM.blocks_names(port, folder), mine=mine)
        choices["settings"] = SM.setting_ids(SM.read_mode(self._spk_label, self._spk_file))   # PAD-2367
        choices["playfield_rpc"] = "modes.spk_blocks_playfield"   # PAD-2041
        choices["field_shots"] = SP.placed(port, SM.read_title(self._spk_label).get("shot_lamp", ""))   # PAD-2574
        choices["modes"] = [{"slug": m["file"][:-5], "name": m["name"]} for m in NO.by_name(SM.list_modes(self._spk_label), lambda m: m["name"])
                            if m["file"] != self._spk_file]                  # PAD-2240: Start / End another mode
        marks = []
        return {"program": prog, "choices": choices, "cpp": "",
                "problems": SM.mk().spk().problems(prog, SM.mk().blocks_names(port, folder), port, marks=marks),
                "marks": [dict(m, kind="problem") for m in marks if m["paths"]],   # PAD-2223
                "notes": SM.mk().spk().notes(prog, port),          # PAD-2133: pinHeck keeps saved ones till power-off
                "code": self._spk_file[:-5]}

    # ------------------------------------------------------------------ video modes (PAD-1675)
    def _spk_access_words(self, label, log=None):
        """PAD-2138: the spoken scores' words into the title's mode folder when its title.cfg asks for them
        (plugins/mode_access.py), so the build carries them."""
        from ..plugins import mode_access as MA
        try:
            return MA.sync(SM.title_dir(label), log=log or self.log, project=self.project(), title=(SM, label))
        except Exception as e:                              # noqa: BLE001
            self.log("Spooky modes: the words for spoken scores and captions could not be made (%s)." % e, "warning")
            return 0

    @rpc
    def spk_new_video_mode(self, name="My video mode", kind=None):
        """New video mode: the document in the title's mode folder and the .mode that plays it, opened in the Video
        modes editor."""
        from ..plugins.spooky import video_modes as SV
        label = self._spk_need()
        slug, fn = SV.new_video_mode(label, (name or "").strip() or "My video mode", kind or None)
        self._spk_file = fn
        self.spk_refresh()
        self._spk_open_editor(label, slug)
        return fn

    @rpc
    def spk_open_video(self):
        """The open mode's video mode, in the Video modes editor."""
        label = self._spk_need()
        slug = SM.read_mode(label, self._spk_file).get("video_mode", "") if self._spk_file else ""
        if not slug:
            raise ValueError("This mode plays no video mode")
        return self._spk_open_editor(label, slug)

    def _spk_open_editor(self, label, slug):
        vm = self.window.service("vmodes")
        if vm is None:
            return False
        vm.use_spooky(label)
        vm.refresh()
        vm.select(slug)
        self.window.select_tab("vmodes")
        return True

    def _spk_video_state(self):
        """The open video mode: its document's title and phases, how it was last built, the cabinet's buttons."""
        from ..plugins.spooky import video_modes as SV
        label = self._spk_label
        return SV.state(label, SM.read_mode(label, self._spk_file).get("video_mode", ""))

    def _spk_fields(self):
        out = {}
        port = SM.load_port(self._spk_label) if self._spk_label else None
        pinheck = bool(port) and SM.mk().engine(port) == "pinheck"      # parity: its lamps are one color and it has no known shot lamps
        for k in list(SM.mk().KEYS) + [t for t in SM.mk().TITLE_KEYS if t != "game"]:
            kind = SM.key_kind(k)
            choices = list(kind) if isinstance(kind, tuple) else []
            out[k] = SM.GF.field(k, {"label": SM.LABELS.get(k, k), "kind": "choice" if choices else kind,
                      "choices": choices, "default": SM.DEFAULTS.get(k, "")}, pinheck=pinheck)
        return out

    def _spk_check_state(self):
        try:
            modes, problems = SM.check(self._spk_label)
        except Exception as e:                              # noqa: BLE001
            return {"ok": False, "problems": [str(e)], "n": 0}
        return {"ok": not problems, "problems": problems, "n": len(modes),
                "when": time.strftime("%H:%M:%S")}

    def _spk_sounds_state(self, port):
        folder = self._spk_recall("sounds") or self._spk_guess_sounds()
        idx = SM.sound_index(folder) if folder else {}
        have = [n for n in port.get("sounds") or () if SM.sound_file(idx, n, port)] if idx else []
        return {"folder": folder or "", "have": have, "total": len(port.get("sounds") or ())}

    def _spk_guess_sounds(self):
        """The project (Extract output) when it is this game's extract: its .spooky_meta names
        the game."""
        try:
            folder = self.project()
        except Exception:                                   # noqa: BLE001
            folder = ""
        if not folder or not os.path.isfile(os.path.join(folder, ".spooky_meta")):
            return ""
        try:
            import json
            with open(os.path.join(folder, ".spooky_meta"), encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError):
            return ""
        port = SM.load_port(self._spk_label) or {}
        return folder if meta.get("game") == port.get("title") else ""

    def _spk_stock_folders(self):
        card = self._spk_card()
        out = [os.path.dirname(card)] if card else []
        return out + ([SM.LIBRARY] if sys.platform == "win32" else [])

    def _spk_out_folder(self, stock):
        cands = []
        v = getattr(self.window, "write_output_var", None)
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

    def _spk_build_state(self):
        card = self._spk_card()
        if SM.label_for_card(card) != self._spk_label or "PAD modes" in card:
            card = ""
        stock = self._spk_recall("stock") or card or SM.find_stock(self._spk_label, self._spk_stock_folders())
        out = self._spk_recall("out") or (SM.default_out(stock, self._spk_out_folder(stock)) if stock else "")
        b = dict(self._spk_build or {})
        b.update({"iso": stock, "out": out, "running": self._spk_running, "busy": self._spk_running,
                  "install_note": SM.install_note(self._spk_label)})
        return b

    def _spk_publish(self, **parts):
        st = dict(self.get("spk") or {})
        st.update(parts)
        if "title_cfg" in parts:
            st["layout"] = self._spk_layout()
        self.set(spk=st)
        self._watch_show()                                  # PAD-2392: another mode may be open, or this one saved

    # ------------------------------------------------------------------ rpcs
    @rpc
    def spk_open(self, fn):
        self._spk_file = os.path.basename(fn or "")
        self.spk_refresh()

    @rpc
    def spk_new(self, name="New Mode", how="form"):
        """A new mode (PAD-2039: made with blocks or with the form)."""
        self._spk_file = SM.new_mode(self._spk_need(), (name or "New Mode").strip() or "New Mode", how or "form")
        self.spk_refresh()
        return self._spk_file

    def _spk_sheet_source(self):
        """PAD-2041: the Rules sheet of this title's modes (webui/modes_sheet.py); None with no title open."""
        from .modes_sheet import _MakerSheet
        if not self._spk_label:
            return None
        title = next((t for t in SM.titles() if t["label"] == self._spk_label), None) or {}
        return _MakerSheet(SM, self._spk_label, title.get("name") or "")

    @rpc
    def spk_blocks_script(self, program):
        """PAD-2041: the Script page's text for this blocks mode. ``{"text"}``."""
        return MV.script_text(SM.mk().spk().jb(), program)

    @rpc
    def spk_blocks_read_script(self, text):
        """PAD-2041: the program typed script text is: ``{"program"}``, or ``{"error", "line"}``."""
        return MV.read_script(SM.mk().spk().jb(), text)

    @rpc
    def spk_blocks_playfield(self):
        """PAD-2041: the Playfield page's field. PAD-2574: the shots at their lights or switches,
        where PAD has their places (core/shot_places.py says which games have none, and why)."""
        label = getattr(self, "_spk_label", "")
        return MV.shot_playfield(SM.load_port(label) if label else None, SM.read_title(label).get("shot_lamp", "") if label else "",
                                 "PAD doesn't know where this game's lights and switches sit, so pick its shots from the list.")

    @rpc
    def spk_blocks_save(self, fn, program):
        """PAD-2039: the Blocks editor's whole program (after each change), saved. *fn* is the mode it was made for:
        one opened since is left alone. Build writes it for the game's runtime."""
        label = self._spk_need()
        if os.path.basename(fn or "") != self._spk_file:
            return
        program = self._mine_saved("spk", self._spk_file, program or {})   # PAD-2711
        SM.save_blocks(label, self._spk_file, program)
        self._blocks_clock("spk", label, SM, self._spk_file, program)          # PAD-2665
        self._change_saved("spk", label, SM.read_mode(label, self._spk_file).get("name") or self._spk_file)
        port = SM.load_port(label) or {}
        self._spk_publish(form=dict(SM.read_mode(label, self._spk_file)), blocks=self._spk_blocks_state(port), check=self._spk_check_state())

    @rpc
    def spk_notes_save(self, text, fn=""):
        """PAD-2221: the Notes page's text, written as the open mode's notes. *fn* is the mode it was typed
        for: one opened since is left alone. ``{"ok", "error", "notes"}``."""
        if not self._spk_label or not self._spk_file or (fn and os.path.basename(fn) != self._spk_file):
            return {"ok": False, "error": "That mode is not open.", "notes": ""}
        res = MN.save(MN.notes_path(SM.title_dir(self._spk_label), self._spk_file), text)
        self._spk_publish(notes=res["notes"])
        return res

    @rpc
    def spk_group(self, op, args=None):
        """PAD-2264: a change to the list's folders (core.mode_groups.act): ``set``, ``remove`` or ``move``."""
        res = MG.act(SM.title_dir(self._spk_label) if self._spk_label else "", op, args)
        self._spk_publish(mode_groups=res["groups"])
        return res

    @rpc
    def spk_duplicate(self):
        if self._spk_file:
            self._spk_file = SM.duplicate_mode(self._spk_need(), self._spk_file)
        self.spk_refresh()

    @rpc
    def spk_delete(self):
        if not self._spk_file:
            return
        from . import compat
        name = (SM.read_mode(self._spk_label, self._spk_file).get("name") or self._spk_file)
        if not compat.messagebox.askyesno("Delete mode", "Delete the mode \"%s\"?" % name):
            return
        SM.delete_mode(self._spk_label, self._spk_file)
        self._spk_file = ""
        self.spk_refresh()
        return True

    @rpc
    def spk_set(self, key, value):
        """One field of the open mode (saved at once), or of title.cfg (``title:<key>``)."""
        label = self._spk_need()
        value = "" if value is None else str(value).strip()
        if key.startswith("title:"):
            vals = SM.read_title(label)
            vals[key[6:]] = value
            SM.write_title(label, vals)
        else:
            if not self._spk_file:
                raise ValueError("no mode open")
            if key == "code" or key not in SM.mk().KEYS:       # PAD-2495: the code page sets code
                raise ValueError("unknown key %s" % key)
            vals = SM.read_mode(label, self._spk_file)
            if value and SM.key_kind(key) == "video_file":
                value = SM.own_file(label, key, value)             # PAD-2492
            vals[key] = value
            SM.write_mode(label, self._spk_file, vals)
        self._change_saved("spk", label, (SM.read_mode(label, self._spk_file).get("name") if self._spk_file else "")
                           or self._spk_file or "The title")       # PAD-2746
        self._spk_publish(form=dict(SM.read_mode(label, self._spk_file)) if self._spk_file else {},
                          title_cfg=dict(SM.read_title(label)), modes=SM.list_modes(label),
                          check=self._spk_check_state())

    @rpc
    def spk_check(self):
        self._spk_publish(check=self._spk_check_state())
        self._spk_code_build()

    @rpc(loop=False)
    def spk_sound_path(self, name):
        folder = self._spk_recall("sounds") or self._spk_guess_sounds()
        port = SM.load_port(self._spk_label) or {}
        return SM.sound_file(SM.sound_index(folder), name, port) if folder else ""

    @rpc
    def spk_sounds_browse(self):
        d = self.window.ask_folder("spooky_modes_sounds", "Pick this game's extract folder (its sounds)")
        if d:
            self.spk_set_sounds(d)

    @rpc
    def spk_set_sounds(self, folder):
        self._spk_need()
        self._spk_remember("sounds", folder or "")
        self._spk_publish(sounds=self._spk_sounds_state(SM.load_port(self._spk_label) or {}))

    @rpc
    def spk_set_iso(self, path):
        self._spk_need()
        self._spk_remember("stock", (path or "").strip())
        self._spk_publish(build=self._spk_build_state())

    @rpc
    def spk_iso_browse(self):
        p = self.window.ask_open("spooky_modes_stock", "Pick the game's stock update",
                                 filetypes=[("Spooky updates", "*.*")])
        if p:
            self.spk_set_iso(p)

    @rpc
    def spk_set_out(self, path):
        self._spk_need()
        self._spk_remember("out", (path or "").strip())
        self._spk_publish(build=self._spk_build_state())

    @rpc
    def spk_out_browse(self):
        b = self._spk_build_state()
        name = os.path.basename(b.get("out") or b.get("iso") or "update")
        p = self.window.ask_save("spooky_modes_out", "Where the update with your modes goes (keep its name: "
                                 "the machine reads an update by its name)", initialfile=name)
        if p:
            self.spk_set_out(p)

    @rpc
    def spk_reveal(self, what="folder"):
        from .shellx_common import reveal
        if what == "out":
            reveal(os.path.dirname(self._spk_build_state().get("out") or ""))
        else:
            reveal(SM.title_dir(self._spk_need()))

    # ------------------------------------------------------------------ build
    @rpc
    def spk_build(self):
        label = self._spk_need()
        if self._spk_running:
            raise ValueError("a build is running")
        b = self._spk_build_state()
        stock, out = b.get("iso") or "", b.get("out") or ""
        if not stock or not os.path.isfile(stock):
            raise ValueError("Pick the stock update of %s first" % SM.display_name(label))
        if not out:
            raise ValueError("Say where the new update goes first")
        if os.path.normcase(os.path.abspath(stock)) == os.path.normcase(os.path.abspath(out)):
            raise ValueError("The new update cannot replace the stock one")
        self._spk_access_words(label, _MA.said_later)
        modes, problems = SM.check(label)
        if problems:
            raise ValueError("Fix the %d problem(s) the check found first" % len(problems))
        self._spk_running, self._spk_cancel = True, False
        self._spk_build = {"lines": [], "done": False, "ok": False, "msg": "Starting the build...",
                           "started": time.time(), "modes": len(modes), "pct": 0}
        self._spk_publish(build=self._spk_build_state())
        threading.Thread(target=self._spk_build_worker, args=(label, stock, out), daemon=True,
                         name="spooky-modes-build").start()

    def _spk_build_worker(self, label, stock, out):
        lines = self._spk_build["lines"]
        last = [0.0]

        def log(line):
            lines.append(line)
            self.ctx.loop.post(self._spk_build_tick)

        def progress(done, total):
            self._spk_build["pct"] = int(done * 100 / max(1, total))
            if time.time() - last[0] > 0.5:
                last[0] = time.time()
                self.ctx.loop.post(self._spk_build_tick)

        ok, msg = False, ""
        try:
            self._spk_access_words(label, lambda t, *_a, **_k: log(t))   # with when each word is said, which takes a while (PAD-2578)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            SM.mk().build(stock, SM.title_dir(label), out, SM.load_port(label), log=log, progress=progress,
                          cancelled=lambda: self._spk_cancel)
            if os.path.isdir(out):                          # PAD-2155: Dutch Pinball's modes folder
                ok, msg = True, "Made the folder %s. Add it to the card on the Multi-boot tab." % os.path.basename(out)
            else:
                ok, msg = True, "Built %s (%.1f GB)." % (os.path.basename(out), os.path.getsize(out) / 1e9)
        except Exception as e:                              # noqa: BLE001 - the card says why
            msg = "Build canceled." if self._spk_cancel else "The build stopped: %s" % e
        self.ctx.loop.post(self._spk_build_end, ok, msg)

    def _spk_build_tick(self):
        if self._spk_build is None:
            return
        b = self._spk_build
        b["msg"] = (b["lines"][-1] if b["lines"] else "Copying the update...") + (
            "" if b.get("done") else " %d%%" % b.get("pct", 0))
        self._spk_publish(build=self._spk_build_state())

    def _spk_build_end(self, ok, msg):
        self._spk_running = False
        b = self._spk_build = dict(self._spk_build or {})
        b.update({"lines": list(b.get("lines") or [])[-14:], "done": True, "ok": ok, "msg": msg,
                  "secs": int(time.time() - b.get("started", time.time()))})
        self.log("Spooky modes: " + msg, "info" if ok else "error")
        self._spk_publish(build=self._spk_build_state())

    @rpc
    def spk_build_cancel(self):
        if self._spk_running:
            self._spk_cancel = True

    # ------------------------------------------------------------------ Try it
    def _spk_try_base(self):
        env = os.environ.get("PAD_SPOOKY_TRY_DIR")
        if env:
            return env
        from ..core import config
        return os.path.join(os.path.dirname(config.SETTINGS_FILE), "spooky_modes_try")

    @rpc
    def spk_try(self):
        """The stock update in the Emulate tab with these modes in it (the runtime and the mode
        folder as the update's pad/, no new update) -> True when the start was handed over."""
        label = self._spk_need()
        if self._change_press("spk", label):       # PAD-2746: a change is going into the game that is up
            return True
        stock = self._spk_build_state().get("iso") or ""
        if not stock or not os.path.isfile(stock):
            raise ValueError("Pick the stock update of %s first (under Build)" % SM.display_name(label))
        self._spk_access_words(label)
        _modes, problems = SM.check(label)
        if problems:
            raise ValueError("Fix the %d problem(s) the check found first" % len(problems))
        watch = BW.Watched() if WATCHES else None      # PAD-2392: its blocks light up as they run
        with self._trial_folder("spk", label, SM) as folder:
            pad = SM.stage_try(label, self._spk_try_base(), stock, watch=watch, **folder)
        from ..plugins.mode_lights import room_into
        room_into(self.mfr.key, label, pad)                # PAD-2616
        if watch is not None and not SM.is_pinheck(label):
            watch.mark(pad, self._bot_fast)
        emu = self.window.service("emulate_spooky")
        if emu is None or not hasattr(emu, "launch_file"):
            raise ValueError("the Emulate tab is not in this app")
        self.window.select_tab("emulate_spooky")
        if not emu.launch_file(stock, pad_overlay=pad):
            return False
        if watch is None:
            return True
        from . import emulate_spooky_core as spk
        from .modes_blockwatch import SocketHelper, rig_helper
        if SM.is_pinheck(label):
            cmd = lambda: SocketHelper(pad + ".watch.port", watch.run)     # its game runs in the emulator's own window
        else:
            proc = SM.mk().engine(SM.load_port(label) or {}) == "proc"
            cmd = rig_helper(spk, watch.run, "proc/blkwatch.sh" if proc else "blkwatch.sh")
        self._watch_begin("spk", label, watch, cmd,
                        clocks=self._run_clocks("spk", label, SM))
        # PAD-2746: a changed mode goes into the running game
        if SM.is_pinheck(label):                        # parity: dispatch, its modes are inside the game's program
            make, build = self._change_prg(SM, label, stock)
            self._change_begin("spk", label, make(None, BW.Watched()), make, build)
        else:
            self._change_begin("spk", label, pad, self._change_maker(SM, self.mfr.key, label, stock))
        return True
