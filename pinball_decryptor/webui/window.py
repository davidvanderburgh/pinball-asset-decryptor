"""The web window: what the run logic (``app.App``) drives instead of Tk's
``MainWindow``.

It keeps the same method names ``app.py`` calls (``append_log``,
``set_running``, ``set_progress``, ``apply_manufacturer``...) and answers the
Tk variables ``app.py`` reads (``extract_input_var``...) through the tab
services, each of which lists the attributes it provides in ``exports``.

The shell's own state lives in the store namespace ``"shell"``:

  view        "picker" | "mfr"
  mfrs        the picker's manufacturers
  mfr         the current manufacturer (key, display, eras, era, labels)
  tabs        the rail: [{ns, key, label, group, icon, visible}]
  tab         the selected tab's ns
  running     a run is in flight; run_mode is its mode
  footer      {mode, phases, index, pct, busy, status, started}
  prereqs     [{name, state, message, hint}]
  banners, toasts, title, theme, zoom, version, project ...
"""

import collections
import itertools
import logging
import os
import sys
import threading
import time

from .. import __version__
from ..core import session_log
from ..plugins import mode_themes
from . import compat
from .finder import Finder
from .i18n import LANGUAGES as _LANGUAGES, language as _language
from .job_dock import JobDock
from .rpc import RpcError, rpc
from .tabs import load_tab_classes

log = logging.getLogger(__name__)

LOG_KEEP = 5000

#: Emulate / multi-boot ladders, as the Tk window had them.
EMULATE_PHASES = ("Copy card", "Boot", "Node boards", "Ready")
MULTIBOOT_PHASES = ("Media", "Copy", "Inject", "Verify")

#: Which chip row a tab owns (Tk's PHASE_ROW_BY_TAB): None = no run row.
PHASE_ROW_BY_KEY = {
    "Extract": "extract", "Compare": "extract", "Mod Pack": "extract",
    "Write": "write", "Modes": "write", "Video Modes": None, "Attract": "write", "Expression Lights": "write", "Play Options": "write",
    "Service Menu": "write", "Service Menu JJP": None, "Service Menu Page": None,
    "Play Options Title": None, "Start Menu": "write", "Start Menu Title": None,
    "Emulate": "emulate", "Emulate JJP": "emulate",
    "Emulate Spike1": "emulate", "Emulate BoF": "emulate",
    "Emulate DP": "emulate",
    "Emulate AP": "emulate",
    "Emulate Spooky": "emulate",
    "Emulate PB": "emulate",
    "Emulate CGC": "emulate",
    "Emulate SAM": "emulate",
    "Emulate Pedretti": "emulate",
    "Multi-boot": "multiboot",
    "Replace Audio": None, "Replace Video": None,
    "Replace Images": None, "Replace Text": None, "Scenes": None, "Network": None, "Play Statistics": None, "Plugins": None, "Key Server": None,
    "Partition Explorer": None, "Default Settings": None, "Test Card": None,
}

def _ssh_offered(mfr):
    from ..core.ssh_card import offered
    return offered(mfr)


def _play_stats_offered(mfr):
    from ..core.play_stats import offered
    return offered(mfr)


def _plugins_offered(mfr):
    from .tabs.plugins import offered
    return offered(mfr)


def _testcard_available(mfr):
    from .testcard_core import available
    return available(mfr)


def _system_theme():
    """No saved theme: follow the OS, as the Tk window did."""
    try:
        from pinball_decryptor.webui.theme import detect_system_theme
        return detect_system_theme()
    except Exception:                                   # noqa: BLE001
        return "dark"


_EMULATE_KINDS = {"copy": (0, None), "boot": (1, 55), "nodes": (2, 60),
                  "techalerts": (2, 80), "run": (4, 100)}


class WebWindow:
    def __init__(self, ctx, app, manufacturers, callbacks):
        self.ctx = ctx
        self.app = app
        self.cb = dict(callbacks)
        self.manufacturers = list(manufacturers)
        self.current_mfr = None
        self._vars = {}                     # (ns, key) -> Var
        self._running = False
        self._run_ended = 0.0
        self._bar_after_task = None
        self._run_mode = None
        self._borrowed_row = None
        self._start_time = None
        self._timer = None
        self._log = collections.defaultdict(
            lambda: collections.deque(maxlen=LOG_KEEP))
        # id -> entry per manufacturer, so an in-place progress line finds
        # its entry without a walk of the 5,000-line deque (PAD-797).  Kept
        # in step with the deque by _store_line, which is the one place a
        # line enters it (an eviction drops the evicted id).
        self._log_index = collections.defaultdict(dict)
        self._log_ids = itertools.count(1)
        self._log_line_run = 0
        # PAD-2611: what fail_run needs to know of the run that is going
        self._run_first_line = 0
        self._last_pct = None               # the last place the bar stood in the step it is in
        self._fails = itertools.count(1)
        self._keyed = {}                    # (run, key) -> line id
        self._pending_log = collections.deque(maxlen=LOG_KEEP)
        self._toast_ids = itertools.count(1)
        self._last_browse_dirs = {}
        self._path_history = {}
        self._phases = {"extract": (), "write": (),
                        "emulate": EMULATE_PHASES,
                        "multiboot": MULTIBOOT_PHASES}
        self._phase_index = {"extract": -1, "write": -1, "emulate": -1,
                             "multiboot": -1}
        self.ctx.window = self

        self.dock = JobDock(self)                       # jobs whose window is closed (PAD-2765)
        ctx.registry.service(self.dock.ns, self.dock)

        # the tab services, in rail order
        self.tabs = []
        self._by_ns = {}
        self._exports = {}
        for cls in load_tab_classes():
            try:
                svc = cls(self)
            except Exception:                        # noqa: BLE001
                log.exception("tab %s failed to start", cls.__name__)
                continue
            self.tabs.append(svc)
            self._by_ns[svc.ns] = svc
            for name in svc.exports:
                self._exports.setdefault(name, svc)
            ctx.registry.service(svc.ns, svc)
        ctx.registry.service("ui", self)
        self.finder = Finder(self)                       # Find anything, Ctrl+K (PAD-2546)
        ctx.registry.service(self.finder.ns, self.finder)

        self.ctx.store.set(
            "shell", view="picker", version=__version__,
            mfrs=[self._mfr_card(m) for m in self.manufacturers],
            mfr=None, tabs=self._rail(), tab=None, running=False,
            run_mode=None, footer=self._footer_idle("extract"),
            prereqs=[], banners=[], toasts=[], title="",
            theme=self.cb.get("initial_theme") or _system_theme(),
            zoom=1.0, back_enabled=True,
            lang=_language(self.cb.get("initial_language")),
            languages=[list(x) for x in _LANGUAGES])

    # ------------------------------------------------------------------
    # attribute delegation to the tab services
    # ------------------------------------------------------------------
    def __getattr__(self, name):
        exports = self.__dict__.get("_exports")
        if exports is not None:
            svc = exports.get(name)
            if svc is not None:
                return getattr(svc, name)
            # A Tk variable no tab provides yet: a stand-in, RECORDED, so a
            # missing port shows up in tests/test_webui_contract.py instead
            # of crashing the run logic.  Never relied on by a finished tab.
            if name.endswith("_var"):
                missing = self.__dict__.setdefault("missing_exports", {})
                var = missing.get(name)
                if var is None:
                    var = compat.StringVar()
                    missing[name] = var
                    log.warning("window.%s is not provided by any tab", name)
                return var
        raise AttributeError(name)

    def service(self, ns):
        return self._by_ns.get(ns)

    def bind_var(self, ns, key, var):
        self._vars[(ns, key)] = var

    # ------------------------------------------------------------------
    # the page's generic calls
    # ------------------------------------------------------------------
    @rpc
    def set(self, ns, key, value):
        """The page changed a field.  A bound Tk-style var is set (its traces
        fire, as a Tk entry's would); otherwise the tab's ``on_field``."""
        var = self._vars.get((ns, key))
        if var is not None:
            var.set(value)
            return True
        svc = self._by_ns.get(ns)
        if svc is not None:
            svc.on_field(key, value)
            return True
        self.ctx.store.set(ns, **{key: value})
        return True

    #: The window itself tells every service about a tab change (Tk's
    #: _on_tab_changed); services need not wrap select_tab.
    fans_tab_changes = True

    @rpc
    def drop_arm(self, names):
        """Files from the desktop were dropped on something that opens a
        picker (PAD-838): their full paths, from the window's drop handler,
        answer the picker the page's click on it opens next.  False, after
        saying why, when the paths never came (a browser has no window
        handler)."""
        paths = self.ctx.drops.take(names or [])
        if not paths:
            compat.messagebox.showinfo(
                "Drop", "This window could not tell where the dropped file "
                "is. Use Browse… or Choose… to pick it instead.")
            return False
        self.ctx.dialogs.arm_drop(paths)
        return True

    @rpc
    def select_tab(self, ns):
        svc = self._by_ns.get(ns)
        if svc is None:
            raise RpcError("No tab %s" % ns)
        prev_key = self.current_tab_key()
        prev = self._by_ns.get(self.ctx.store.get("shell", "tab"))
        self.ctx.store.set("shell", tab=ns)
        if prev is not None and prev is not svc:
            # PAD-1546: the tab that was on screen hears it was left (a live
            # view on it stops, PAD-1467); this hook was never called before
            try:
                prev.on_hide()
            except Exception:                        # noqa: BLE001
                log.exception("on_hide %s", prev.ns)
        # Tk's _on_tab_changed: no preview keeps playing behind another tab,
        # and a footer an emulator or the multi-boot panel owned goes back
        # to "Ready" when their tab is left.
        self.stop_all_preview_playback()
        if not self._running:
            emu = ("Emulate", "Emulate JJP", "Emulate Spike1",
                   "Emulate BoF", "Emulate DP", "Emulate AP",
                   "Emulate Spooky", "Emulate PB", "Emulate CGC", "Emulate Pedretti", "Emulate SAM")
            if ((prev_key in emu and svc.key not in emu)
                    or (prev_key == "Multi-boot" and svc.key != "Multi-boot")):
                self._set_footer(pct=0, busy=False, index=-1,
                                 status="Ready", failed=None)
        if not self._running and self._borrowed_row is None:
            self._show_row_for_tab()
        for other in self.tabs:
            fn = getattr(type(other), "on_tab_changed", None)
            if fn is not None:
                try:
                    other.on_tab_changed(ns)
                except Exception:                    # noqa: BLE001
                    log.exception("on_tab_changed %s", other.ns)
        try:
            svc.on_show()
        except Exception:                            # noqa: BLE001
            log.exception("on_show %s", ns)
            self.append_log("The %s tab failed to refresh; the details are "
                            "in the session log." % svc.label, "error")
        return True

    @rpc
    def pick_manufacturer(self, key):
        for m in self.manufacturers:
            if m.key == key:
                cb = self.cb.get("on_manufacturer_change")
                if cb is not None:
                    cb(m)
                return True
        raise RpcError("Unknown manufacturer %s" % key)

    @rpc
    def back_to_picker(self):
        if self._running:
            return False
        cb = self.cb.get("on_back")
        if cb is not None:
            cb()
        else:
            self.show_picker()
        return True

    @rpc
    def set_era(self, era_key):
        mfr = self.current_mfr
        if (mfr is None or self._running or not hasattr(mfr, "set_era")
                or getattr(mfr, "current_era", "") == era_key):
            return False
        mfr.set_era(era_key)
        var = self._vars.get(("extract", "input"))
        if var is not None:
            var.set("")
        self.apply_manufacturer(mfr, reset_era=False)
        cb = self.cb.get("on_recheck_prereqs")
        if cb is not None:
            cb()
        return True

    @rpc
    def dismiss_toast(self, tid):
        toasts = [t for t in (self.ctx.store.get("shell", "toasts") or [])
                  if t.get("id") != tid]
        self.ctx.store.set("shell", toasts=toasts)
        return True

    @rpc
    def log_history(self):
        key = self.current_mfr.key if self.current_mfr else ""
        return list(self._log.get(key, ()))

    @rpc
    def cancel(self):
        """The status bar's Cancel: the run logic's one cancel (it cancels
        the running job and every queued follow-up)."""
        fn = self.cb.get("on_extract_cancel") or self.cb.get("on_write_cancel")
        if fn is not None and self._running:
            fn()
            return True
        return False

    @rpc
    def set_theme(self, theme):
        theme = theme if theme in ("dark", "light", "system") else "dark"
        self._current_theme = theme
        self.ctx.store.set("shell", theme=theme)
        fn = self.cb.get("on_theme_change")
        if fn is not None:
            fn(theme)
        return True

    @rpc
    def set_language(self, code):
        """The gear menu's Language (PAD-458): the page translates itself
        (static/js/core/i18n.js); the app keeps the choice in settings."""
        code = _language(code)
        self.ctx.store.set("shell", lang=code)
        fn = self.cb.get("on_language_change")
        if fn is not None:
            fn(code)
        return True

    @rpc
    def open_link(self, url):
        from ..core import desktop
        try:
            desktop.open_url(url)
        except Exception:                            # noqa: BLE001
            self.ctx.bus.publish("open_url", url=url)
        return True

    #: id -> fn(window); the shell's settings and help menus call these.
    #: A settings service adds its own (see tabs/shellmenus.py).
    settings_actions = {}

    @rpc
    def settings_action(self, action_id, *args):
        fn = self.settings_actions.get(action_id)
        if fn is None:
            if action_id == "check_updates" and self.cb.get(
                    "on_check_updates"):
                return self.cb["on_check_updates"]()
            raise RpcError("That menu item is not available yet.")
        return fn(self, *args)

    #: banner id -> fn(window, action_id)
    banner_handlers = {}

    @rpc
    def banner_action(self, banner_id, action_id):
        fn = self.banner_handlers.get(banner_id)
        if fn is not None:
            return fn(self, action_id)
        if action_id == "dismiss":
            self.set_banner(banner_id, None)
        return True

    @rpc
    def call_back(self, name, *args):
        """Run one of the constructor callbacks (the ``on_*`` the run logic
        handed the window) by name: the project and settings menus."""
        fn = self.cb.get(name)
        if fn is None:
            raise RpcError("No action %s" % name)
        return fn(*args)

    # ------------------------------------------------------------------
    # picker / manufacturer
    # ------------------------------------------------------------------
    @staticmethod
    def _mfr_card(m):
        games = []
        for g in getattr(m, "games", ()) or ():
            games.append({"key": g.key, "display": g.display,
                          "supported": bool(getattr(g, "supported", True)),
                          "reason": getattr(g, "unsupported_reason", "")})
        return {"key": m.key, "display": m.display,
                "tagline": getattr(m, "picker_tagline", "") or "",
                "badge": getattr(m, "picker_badge", "") or "",
                "games": games}

    def _rail(self):
        rail = []
        for svc in self.tabs:
            try:
                needs = svc.rail_needs()
            except Exception:                           # noqa: BLE001
                needs = None
            try:                                        # PAD-2139: a page named as the maker names it
                label = svc.rail_label() if hasattr(svc, "rail_label") else svc.label
            except Exception:                           # noqa: BLE001
                label = svc.label
            rail.append({"ns": svc.ns, "key": svc.key, "label": label,
                         "group": svc.group, "icon": svc.icon,
                         "visible": bool(getattr(svc, "_visible", False)),
                         "badge": getattr(svc, "_badge", None),
                         "needs": needs})
        return rail

    def refresh_rail(self):
        self.ctx.store.set("shell", tabs=self._rail())
        self.refresh_spike3_key()

    # -- PAD-1090: the user's own Spike 3 OTP key, which every Spike 3 tab
    # needs (static/js/core/locks.js "spike3key"; webui/spike3_key.py) ------
    def _spike3_card(self):
        for name in ("extract_input_var", "emulate_card_var"):
            try:
                path = (getattr(self, name).get() or "").strip().strip('"')
            except Exception:                           # noqa: BLE001
                path = ""
            if path and os.path.isfile(path):
                return path
        return ""

    def refresh_spike3_key(self):
        """shell.spike3_key: True when the user's OTP key is on file."""
        from . import spike3_key
        try:
            have = bool(spike3_key.find_keyfile(self._spike3_card() or None))
        except Exception:                               # noqa: BLE001
            have = False
        self.ctx.store.set("shell", spike3_key=have)
        return have

    @rpc
    def spike3_paste_key(self, text):
        """The key gate's field: the key pasted as text (64 hex characters,
        or OTP_KEY.TXT's contents), checked against the selected card, kept.
        The key itself never reaches the log."""
        text = (text or "").strip()
        if not text:
            return False
        return self._spike3_take_key(text)

    @rpc
    def spike3_load_key(self):
        """The key gate's "Choose a key file": OTP_KEY.TXT, or the raw
        32-byte key, which cannot be pasted."""
        if not self._spike3_card():
            return self._spike3_take_key(None)
        key = self.ask_open("spike3_otp_key", "Select your OTP key "
                            "(OTP_KEY.TXT or the 32-byte key file)",
                            [("Key files", "*.txt *.bin"), ("All files", "*.*")])
        if isinstance(key, (list, tuple)):
            key = key[0] if key else ""
        if not key:
            return False
        return self._spike3_take_key(key)

    def _spike3_take_key(self, key):
        """Verify *key* (text or a file path) against the selected card and
        keep it (webui/spike3_key.save_key), off the UI thread."""
        card = self._spike3_card()
        if not card:
            self.toast("Select your Spike 3 card first (the Select card tab): "
                       "PAD checks the key against it before keeping it.", "warn")
            return False
        self.ctx.store.set("shell", spike3_key_busy=True, spike3_key_status=
                           "Checking the key against your card…")

        def work():
            from . import spike3_key
            try:
                ok, msg, _path = spike3_key.save_key(key, card)
            except Exception as exc:                    # noqa: BLE001
                ok = False
                err = str(exc)
                if isinstance(key, str) and len(key) > 8 and key[:16] in err:
                    err = type(exc).__name__     # never echo a pasted key
                msg = "Could not use that key: %s" % err

            def done():
                self.ctx.store.set("shell", spike3_key_busy=False,
                                   spike3_key_status=msg)
                self.append_log("[spike3] " + msg, "success" if ok else "warn")
                if ok:
                    self.refresh_spike3_key()
                    self.refresh_rail()
                    ext = self._by_ns.get("extract")
                    if ext is not None and ext.get("spike3_unlock"):
                        ext._spike3_unlocked(msg)
            self.ctx.loop.post(done)

        threading.Thread(target=work, daemon=True, name="spike3-key").start()
        return True

    def set_tab_badge(self, ns, badge):
        svc = self._by_ns.get(ns)
        if svc is None:
            return
        if getattr(svc, "_badge", None) != badge:
            svc._badge = badge
            self.refresh_rail()

    def show_picker(self):
        self.ctx.store.set("shell", view="picker")

    def show_mfr_view(self):
        self.ctx.store.set("shell", view="mfr")

    def tab_visible(self, key):
        for svc in self.tabs:
            if svc.key == key:
                return bool(getattr(svc, "_visible", False))
        return False

    _tab_visible = tab_visible

    def _gate(self, mfr):
        # every tab that runs a game: the Visual Pinball tab follows them
        # parity: not emulate_sam, Visual Pinball plays a SAM game in PinMAME by itself
        # (not emulate_pedretti or emulate_pinball2000: the tab takes no new platforms, PAD-2226)
        VPX_EMULATORS = ("emulate", "emulate_spike1", "emulate_jjp", "emulate_ap",
                         "emulate_bof", "emulate_dp", "emulate_spooky", "emulate_pb",
                         "emulate_cgc")
        caps = mfr.capabilities
        g = lambda name: bool(getattr(caps, name, False))   # noqa: E731
        gates = {
            "Select Card": g("extract") or g("capture"),
            "Extract": g("extract") or g("capture"),
            "Replace Audio": g("replace_audio"),
            "Replace Video": g("replace_video"),
            "Replace Images": g("replace_image"),
            "Replace Text": g("replace_text"),
            # not for a display of shades of one color (Stern SAM's DMD)
            "Scenes": (g("scenes") and not g("dmd_shades")) or g("godot_scenes") or g("ap_screens"),
            "Color Profile": ((g("replace_image") or g("replace_video"))
                              and not g("dmd_shades")),
            # Simon (2026-12-16): Themes shows where Scenes does (scene_variants)
            "Themes": mode_themes.by_page(mfr) or (g("scenes") and mode_themes.offered(mfr)),
            "Retheme Map": g("replace_audio") or g("replace_video") or g("replace_image") or g("replace_text"),
            "Write": g("write"),
            "Mod Pack": g("modpack"),
            "Partition Explorer": g("partition_explorer"),
            "Default Settings": g("settings_editor"),
            # two card images (Stern Spike 2), or two project folders for
            # anyone that extracts (PAD-442)
            "Compare": g("compare") or g("extract"),
            "Emulate": g("emulate"),
            "Emulate JJP": g("emulate_jjp"),
            "Key Server": g("emulate_jjp"),       # PAD-1936: where a JJP key matters
            "Emulate Spike1": g("emulate_spike1"),
            "Emulate AP": g("emulate_ap"),
            "Emulate BoF": g("emulate_bof"),
            "Emulate DP": g("emulate_dp"),
            "Emulate Spooky": g("emulate_spooky"),
            "Emulate PB": g("emulate_pb"),
            "Emulate CGC": g("emulate_cgc"),
            "Emulate SAM": g("emulate_sam"),
            "Emulate Pedretti": g("emulate_pedretti"),
            "Emulate Pinball 2000": g("emulate_pinball2000"),
            "Multi-boot": g("multiboot"),
            # PAD-1279: a test card is made from a Stern Spike 2 card's boot and system
            "Test Card": _testcard_available(mfr),
            "Modes": self.modes_preview_on(mfr),
            # PAD-782: the attract mode editor rides the mode runtime (Stern Spike 2, and Spike 3: PAD-1998)
            "Attract": g("modes") or ((g("jjp_modes") or g("spooky_modes") or g("pb_modes") or g("bof_modes")
                                       or g("ap_modes") or g("dp_modes"))
                                      and self.modes_preview_on(mfr)),     # PAD-2136: their title's mode folder
            # PAD-1658: the video mode maker starts on Stern Spike 2 (the mode runtime's); the others follow:
            # PAD-1674 JJP (the custom modes runtime carries the engine; a title's video modes sit in its mode folder),
            # PAD-1675 Spooky (its runtimes load the engine as a native library)
            # PAD-2119: and every other platform the engine delivers to: Pinball Brothers (pb_modes), Barrels of Fun,
            # Dutch Pinball, American Pinball, Chicago Gaming, Pedretti and Stern Spike 1
            # (video_modes)
            "Video Modes": self.video_modes_on(mfr),
            # PAD-1204: the play options ride it too, and keep Insider Connected
            "Play Options": g("modes"),
            # PR #38 review: the score feed and remote access, both for a machine on the owner's network.
            # PAD-1399: remote access is Spike 3's too, so the tab is shown wherever either one is offered
            # PAD-2101: and the score feed is JJP's and Spooky's too (kept with the title's modes); PAD-2120: and PB's; PAD-2156: and BoF's
            # PAD-2155: and American Pinball's and Dutch Pinball's (their modes are the Spooky P-ROC runtime's)
            # PAD-2575: Spike 1 has the score feed alone, over a USB serial adapter; PAD-2756: SAM too, over its serial plug, and Whitestar, over a spare pin
            # PAD-2736: Pedretti's Arabian Nights, over the machine's own Wi-Fi
            "Network": g("modes") or g("spike1_modes") or g("sam_feed") or g("whitestar_feed") or g("jjp_modes") or g("spooky_modes") or g("pb_modes") or g("bof_modes") or g("ap_modes") or g("dp_modes") or g("ped_feed") or _ssh_offered(mfr),
            "Play Statistics": _play_stats_offered(mfr),       # PAD-2341
            # PAD-1554: add-ons from other people's projects, shown where one could go on this kind of card
            "Plugins": _plugins_offered(mfr),
            # PAD-1382: the service menu with the app's rows in it (Stern Spike 2, the mode runtime's)
            "Service Menu": g("modes"),
            # Simon (2026-12-14): the start menu's countdown and PRACTICE folders, the same runtime's
            "Start Menu": g("modes"),
            # PAD-2019: a JJP game's CUSTOM CODE page, with the JJP Modes tab's modes
            "Service Menu JJP": g("jjp_modes") and self.modes_preview_on(mfr),
            # PAD-2370: the settings page the other makers' mode runtimes draw (JJP's rows are in its own menu, above)
            "Service Menu Page": (g("spooky_modes") or g("pb_modes") or g("bof_modes") or g("ap_modes")
                                  or g("dp_modes") or g("spike1_modes") or g("cgc_modes")
                                  or g("pedretti_modes")) and self.modes_preview_on(mfr),
            # PAD-2370: the play options kept with a title's modes, on every maker that keeps them there
            "Play Options Title": (g("jjp_modes") or g("spooky_modes") or g("pb_modes") or g("bof_modes")
                                   or g("ap_modes") or g("dp_modes") or g("spike1_modes") or g("cgc_modes")
                                   or g("pedretti_modes")) and self.modes_preview_on(mfr),
            # PAD-2372: the practice menu's lines, kept in the same file
            "Start Menu Title": (g("jjp_modes") or g("spooky_modes") or g("pb_modes") or g("bof_modes")
                                 # parity: not spike1_modes, cgc_modes or pedretti_modes: the rules engine
                                 # those games run has no practice menu
                                 or g("ap_modes") or g("dp_modes")) and self.modes_preview_on(mfr),
            # PAD-1040: the expression light shows ride it too, and are no part of the mode maker
            # PAD-2139: and the JJP, Spooky, Pinball Brothers and Barrels of Fun titles', kept with the title's modes
            "Expression Lights": g("modes") or g("jjp_modes") or g("spooky_modes") or g("pb_modes") or g("bof_modes"),
            # PAD-802: Visual Pinball on the Spike 2 emulator (a preview until
            # PAD-1136); PAD-943 (David): on every manufacturer the app emulates.
            # PAD-1998: Spike 3 too, its bridge since PAD-1560 (the tab lists every
            # machine's tables whatever the era)
            "Visual Pinball": any(g(c) for c in VPX_EMULATORS) and self.vpx_preview_on(),
        }
        return gates

    @staticmethod
    def vpx_preview_on():
        """The Visual Pinball tab's switch (core/preview.py "vpx", in
        preview.RELEASED since PAD-1136, so on with no code); Visual Pinball and
        the kit's controller are Windows only."""
        if sys.platform != "win32":
            return False
        from ..core import preview
        return preview.enabled("vpx")

    def modes_preview_on(self, mfr=None):
        """The Modes tab: Stern Spike 2's mode maker (``modes``) or the JJP custom-modes
        editor (``jjp_modes``, PAD-1350) or the Spooky one (``spooky_modes``, PAD-1417), behind
        the same preview switch."""
        mfr = mfr if mfr is not None else self.current_mfr
        if mfr is None or not (getattr(mfr.capabilities, "modes", False)
                               or getattr(mfr.capabilities, "jjp_modes", False)
                               or getattr(mfr.capabilities, "spooky_modes", False)
                               or getattr(mfr.capabilities, "pb_modes", False)
                               or getattr(mfr.capabilities, "bof_modes", False)

                               or getattr(mfr.capabilities, "ap_modes", False)      # PAD-2155
                               or getattr(mfr.capabilities, "dp_modes", False)
                               or getattr(mfr.capabilities, "spike1_modes", False)   # PAD-2162
                               or getattr(mfr.capabilities, "cgc_modes", False)
                               or getattr(mfr.capabilities, "pedretti_modes", False)):   # PAD-2384
            return False
        from ..core import preview
        return preview.enabled("modes")

    _modes_preview_on = modes_preview_on

    #: the capabilities that each put the Video Modes tab on the rail (PAD-2119)
    VIDEO_MODE_FLAGS = ("modes", "jjp_modes", "spooky_modes", "pb_modes", "video_modes")

    def video_modes_on(self, mfr=None):
        """The Video Modes tab: on every platform the video mode engine delivers to, behind the mode maker's
        preview switch (released, so on with no code)."""
        mfr = mfr if mfr is not None else self.current_mfr
        if mfr is None or not any(getattr(mfr.capabilities, f, False) for f in self.VIDEO_MODE_FLAGS):
            return False
        from ..core import preview
        return preview.enabled("modes")

    def _mfr_state(self, mfr):
        eras = []
        for entry in tuple(getattr(mfr, "eras", ()) or ()):
            eras.append({"key": entry[0], "label": entry[1],
                         "flag": entry[2] if len(entry) > 2 else None})
        noun = getattr(mfr, "extract_input_label", None)
        return {"key": mfr.key, "display": mfr.display, "eras": eras,
                "era": getattr(mfr, "current_era", "") or "",
                "input_noun": noun or "",
                "iso_label": getattr(mfr, "extract_iso_label", "") or "",
                "ssd_label": getattr(mfr, "extract_ssd_label", "") or ""}

    def apply_manufacturer(self, mfr, reset_era=True):
        self.current_mfr = mfr
        if reset_era and hasattr(mfr, "set_era"):
            mfr.set_era("")
        self._phases["extract"] = tuple(mfr.extract_phases)
        self._phases["write"] = tuple(mfr.write_phases)
        gates = self._gate(mfr)
        for svc in self.tabs:
            svc._visible = bool(gates.get(svc.key, False))
        self.ctx.store.set("shell", mfr=self._mfr_state(mfr))
        self.reset_prereqs(mfr.prerequisites)
        self.show_mfr_view()
        # flush lines logged while the picker showed
        while self._pending_log:
            entry = self._pending_log.popleft()
            self._store_line(mfr.key, entry)
        for svc in self.tabs:
            try:
                svc.on_manufacturer(mfr)
            except Exception:                        # noqa: BLE001
                log.exception("on_manufacturer %s", svc.ns)
                session_log.append("tab %s on_manufacturer failed" % svc.ns)
        self._follow_project()
        self.refresh_rail()
        self._ensure_visible_selection()
        self.ctx.bus.publish("log_reset", mfr=mfr.key)
        self._show_row_for_tab()

    def _ensure_visible_selection(self):
        cur = self.ctx.store.get("shell", "tab")
        svc = self._by_ns.get(cur) if cur else None
        if svc is not None and getattr(svc, "_visible", False):
            return
        for svc in self.tabs:
            if getattr(svc, "_visible", False):
                self.select_tab(svc.ns)
                return
        self.ctx.store.set("shell", tab=None)

    def current_tab_key(self):
        ns = self.ctx.store.get("shell", "tab")
        svc = self._by_ns.get(ns) if ns else None
        return svc.key if svc is not None else ""

    _current_tab_key = current_tab_key

    # ------------------------------------------------------------------
    # prerequisites
    # ------------------------------------------------------------------
    def reset_prereqs(self, prereqs):
        rows = []
        for p in prereqs or ():
            rows.append({"name": p.name, "state": "checking",
                         "message": "", "hint": "",
                         "reason": getattr(p, "reason", "") or ""})
        self.ctx.store.set("shell", prereqs=rows)

    def set_prereq_result(self, name, ok, message, install_hint=None):
        rows = self.ctx.store.get("shell", "prereqs") or []
        for row in rows:
            if row["name"] == name:
                row["state"] = "ok" if ok else "missing"
                row["message"] = message or ""
                row["hint"] = install_hint or ""
        self.ctx.store.set("shell", prereqs=rows)

    # ------------------------------------------------------------------
    # log
    # ------------------------------------------------------------------
    def _store_line(self, mfr_key, entry):
        lines = self._log[mfr_key]
        index = self._log_index[mfr_key]
        if lines.maxlen is not None and len(lines) >= lines.maxlen:
            # the deque is about to evict its oldest line
            index.pop(lines[0].get("id"), None)
        lines.append(entry)
        index[entry.get("id")] = entry
        self.ctx.bus.publish("log", mfr=mfr_key, line=entry)

    def _clear_log(self, mfr_key):
        """Forget a manufacturer's lines (the deque AND its id index)."""
        self._log.pop(mfr_key, None)
        self._log_index.pop(mfr_key, None)

    def append_log(self, text, level="info"):
        text = session_log.clean_line(str(text))
        session_log.append(text, level)
        entry = {"id": next(self._log_ids), "ts": time.strftime("%H:%M:%S"),
                 "text": text, "level": level or "info"}
        if self.current_mfr is None:
            self._pending_log.append(entry)
            return entry["id"]
        self._store_line(self.current_mfr.key, entry)
        return entry["id"]

    def append_log_link(self, text, url):
        session_log.append("%s (%s)" % (text, url))
        entry = {"id": next(self._log_ids), "ts": time.strftime("%H:%M:%S"),
                 "text": str(text), "level": "link", "url": url}
        if self.current_mfr is None:
            self._pending_log.append(entry)
            return
        self._store_line(self.current_mfr.key, entry)

    def update_log_line(self, key, text, level="info"):
        if self.current_mfr is None:
            return
        mkey = self.current_mfr.key
        lid = self._keyed.get((self._log_line_run, key))
        text = session_log.clean_line(str(text))
        if lid is None:
            lid = next(self._log_ids)
            self._keyed[(self._log_line_run, key)] = lid
            entry = {"id": lid, "ts": time.strftime("%H:%M:%S"),
                     "text": text, "level": level or "info"}
            self._store_line(mkey, entry)
            return
        entry = self._log_index[mkey].get(lid)
        if entry is not None:
            entry["text"] = text
            entry["level"] = level or "info"
        self.ctx.bus.publish("log_update", mfr=mkey, id=lid, text=text,
                             level=level or "info")

    # ------------------------------------------------------------------
    # toasts / banners
    # ------------------------------------------------------------------
    def toast(self, text, level="info", ms=6000):
        toasts = list(self.ctx.store.get("shell", "toasts") or [])
        tid = "t%d" % next(self._toast_ids)
        toasts.append({"id": tid, "text": str(text), "level": level,
                       "ms": ms})
        self.ctx.store.set("shell", toasts=toasts[-4:])
        return tid

    def set_banner(self, bid, banner):
        banners = [b for b in (self.ctx.store.get("shell", "banners") or [])
                   if b.get("id") != bid]
        if banner is not None:
            banner = dict(banner)
            banner["id"] = bid
            banners.append(banner)
        self.ctx.store.set("shell", banners=banners)

    # ------------------------------------------------------------------
    # footer: phases, progress, status, running
    # ------------------------------------------------------------------
    def _footer_idle(self, mode):
        return {"mode": mode, "phases": list(self._phases.get(mode) or ()),
                "index": -1, "pct": None, "busy": False,
                "status": "Ready", "started": None}

    def _footer(self):
        return dict(self.ctx.store.get("shell", "footer") or {})

    def _set_footer(self, **kw):
        f = self._footer()
        f.update(kw)
        self.ctx.store.set("shell", footer=f)

    def _row_for_tab(self):
        return PHASE_ROW_BY_KEY.get(self.current_tab_key(), "extract")

    _phase_row_for_tab = _row_for_tab

    def _show_row_for_tab(self):
        mode = self._row_for_tab()
        self.show_phase_row(mode or "extract")
        if mode is None:
            self._set_footer(phases=[])

    def show_phase_row(self, mode, borrow=False):
        if borrow:
            self._borrowed_row = mode
        self._set_footer(mode=mode,
                         phases=list(self._phases.get(mode) or ()),
                         index=self._phase_index.get(mode, -1))

    def set_phase(self, index, mode="extract"):
        f = self._footer()
        if self._phase_index.get(mode) != index and f.get("step_no") is None:
            self._last_pct = None           # without a plan each step runs its bar from 0 again
        self._phase_index[mode] = index
        if f.get("mode") == mode:
            self._set_footer(index=index)

    def reset_steps(self, mode="extract"):
        self._phase_index[mode] = -1
        f = self._footer()
        if f.get("mode") == mode:
            self._set_footer(index=-1, pct=0 if not self._running else None)

    def _rebuild_phase_steps(self, extract_phases, write_phases):
        self._phases["extract"] = tuple(extract_phases)
        self._phases["write"] = tuple(write_phases)
        f = self._footer()
        if f.get("mode") in ("extract", "write"):
            self._set_footer(phases=list(self._phases[f["mode"]]))

    def set_write_phases(self, phases):
        if not phases:
            return
        self._rebuild_phase_steps(self._phases["extract"], phases)
        self.reset_steps(mode="write")

    def show_chained_phases(self, phases):
        if not phases:
            return
        self._rebuild_phase_steps(phases, self._phases["write"])
        self.reset_steps(mode="extract")

    def set_progress(self, current, total, desc="", mode="extract"):
        if total and total > 0:
            # PLAN-progress-bar.md PR 4: tenths, so the bar's width moves while a long step creeps (the Heisei Extract
            # stood at a whole 57% for 21 s inside one music bank); the footer still shows whole percent
            pct = max(0.0, min(100.0, round(100.0 * current / total, 1)))
            self._last_pct = pct
            self._set_footer(pct=pct, busy=False)
        else:
            pct = None
            self._set_footer(pct=None, busy=True)
        cb = self.cb.get("on_progress")
        if cb and self._running:
            cb(pct)
        if desc:
            self.set_status(desc)

    def set_status(self, text):
        self._set_footer(status=str(text))

    def milestone(self, text):
        """PAD-2301: *text* formed from dots in the status bar until someone is there (core/dmd.js).  For a real milestone
        that has no dialog of its own (a finished Extract); one with a dialog passes ``milestone=`` to it."""
        self.ctx.bus.publish("milestone", text=str(text))

    def set_step(self, no, of, label, pct, mode="extract"):
        """DragonRR (2026-12-07, PLAN-progress-bar.md): the step a run is in (core/progress_plan.py) - "step *no* of
        *of*", its *label* and its own progress *pct* - for the line under the bar.  The bar itself (``pct``) is then
        the whole run."""
        self._set_footer(step_no=int(no), step_of=int(of), step_label=str(label or ""),
                         step_pct=None if pct is None else max(0, min(100, int(pct))))

    def set_card(self, card):
        """PAD-2347: the picture of the card a flash or a card save is filling in (core/card_map.py ``snapshot``), drawn
        beside the bar by static/js/core/cardpicture.js."""
        if self._running:
            self._set_footer(card=card)

    def end_card(self, ok):
        """The run is over: a finished card stays in view, whole, until the next run; one that failed or was canceled
        is taken away.  The machine of a Send (PAD-2612) stays as it was when the Send stopped, to show how far it got."""
        # PAD-2606: how the run ended, for the page (a guided walk waiting on it)
        last = self.ctx.store.get("shell", "last_run") or {}
        self.ctx.store.set("shell", last_run={"n": int(last.get("n") or 0) + 1, "mode": self._run_mode, "ok": bool(ok)})
        card = self._footer().get("card")
        if card:
            stopped = dict(card, phase="stopped") if card.get("kind") == "send" else None
            self._set_footer(card=dict(card, phase="done") if ok else stopped)

    def fail_run(self, summary):
        """PAD-2611: the run that is ending failed with *summary*: keep the step it was in, how far its bar was and the log
        line that says why, for the page to show in red (static/js/shell.js ``failureOf``).  Called before
        ``set_running(False)`` puts the tab's own steps back.  Stays until the next run, or until something else takes
        the footer.  The log always gets a line with the whole *summary*, so the caller needn't add one."""
        mode = self._borrowed_row or self._run_mode or self._footer().get("mode") or "extract"
        self._show_failure(mode, summary, self._last_pct)

    def _show_failure(self, mode, summary, pct):
        phases = list(self._phases.get(mode) or ())
        index = max(0, min(len(phases) - 1, int(self._phase_index.get(mode, -1))))
        line = self._failing_line(str(summary or "").strip() or "Failed")
        self._set_footer(failed={
            "n": next(self._fails), "at": time.time(), "mfr": self.current_mfr.key if self.current_mfr else "",
            "phases": phases, "index": index, "pct": pct, "line": line})

    def _failing_line(self, summary):
        """The id of this run's red log line that says *summary*; one is added when the run never logged it."""
        words = " ".join(session_log.clean_line(summary).split())
        lines = self._log[self.current_mfr.key] if self.current_mfr else self._pending_log
        for entry in reversed(lines):
            if entry["id"] < self._run_first_line:
                break
            if entry.get("level") == "error" and words in " ".join(entry["text"].split()):
                return entry["id"]
        return self.append_log(summary, "error")

    def set_task(self, busy, status=None):
        """A background step that is not a run (Transfer mods' comparisons
        and copy): the footer shows it working, with its own elapsed clock,
        but there is no Cancel and the tabs stay as they are.  A real run
        owns the footer, so this leaves it alone while one is going."""
        if self._running:
            return
        if busy:
            f = self._footer()
            if not f.get("task"):
                # the check of the card that follows an Extract by itself must give the finished run its full bar back
                self._bar_after_task = 100 if f.get("pct") == 100 and time.time() - self._run_ended < 5 else None
            self._set_footer(task=True, busy=True, pct=None, failed=None,
                             started=time.time(),
                             status=str(status or "Working…"))
        else:
            self._set_footer(task=False, busy=False, pct=self._bar_after_task, started=None,
                             status=str(status or "Ready"))
            self._bar_after_task = None

    def set_cancelling(self):
        self.ctx.store.set("shell", cancelling=True)
        self.set_status("Canceling...")

    def set_running(self, running, mode="extract"):
        self._running = bool(running)
        self._run_mode = mode if running else None
        if running:
            self._log_line_run += 1
            self._run_first_line = next(self._log_ids)
            self._last_pct = None
            self._start_time = time.time()
            self.ctx.store.set("shell", running=True, run_mode=mode,
                               cancelling=False, back_enabled=False)
            self._set_footer(status="Starting…", busy=True, pct=None,
                             started=self._start_time, task=False, card=None, failed=None,
                             step_no=None, step_of=None, step_label="", step_pct=None)
        else:
            self._run_ended = time.time()
            self._start_time = None
            self._borrowed_row = None
            self.ctx.store.set("shell", running=False, run_mode=None,
                               cancelling=False, back_enabled=True)
            # run_label: what the run chip says for a run that isn't the mode's own (PAD-1433: a Send is "Sending")
            self._set_footer(busy=False, started=None, task=False, run_label=None,
                             step_no=None, step_of=None, step_label="", step_pct=None)
            self._show_row_for_tab()
        for svc in self.tabs:
            try:
                svc.on_running(self._running, mode)
            except Exception:                        # noqa: BLE001
                log.exception("on_running %s", svc.ns)
        cb = self.cb.get("on_running_change")
        if cb:
            cb(self._running)

    def picks_listed(self):
        """A Replace tab listed a project's files with the picks saved for
        them (PAD-2278: those may be converted ahead of the build)."""
        cb = self.cb.get("on_picks_listed")
        if cb:
            cb()

    def emulator_up(self):
        """Is any Emulate tab's game running, starting or being prepared?"""
        return any(getattr(svc, flag, None)
                   for svc in list(self.tabs)
                   for flag in ("_last_up", "_starting", "_preparing"))

    def on_extract_progress(self, feed, fresh):
        """The running Extract listed or wrote some files (*fresh*, their
        rel paths), or ended (``feed.finished``).  PAD-2280: the tabs that
        can already work on them open, and list them."""
        self._fan("on_extract_progress", feed, fresh)

    def folder_staged(self, folder):
        """Tell the Replace tabs that their picks were just written over
        the files in *folder* by something that is not a build (Emulate's
        Start): a preview drawn before still names the slot's own file, which
        now holds the replacement, under "Original" (PAD-209).  The Replace
        tabs' re-diff after a revert is the same job: it re-reads which slots
        have an ``.orig`` snapshot and redraws the open preview from it.
        Not the Write tab: its own refresh logs itself as "after Revert all
        changes".  Call on the loop thread."""
        for ns in ("images", "video", "audio"):
            svc = self._by_ns.get(ns)
            if svc is None or not hasattr(svc, "refresh_after_revert"):
                continue
            try:
                svc.refresh_after_revert()
            except Exception:                        # noqa: BLE001
                log.exception("%s.refresh_after_revert", ns)

    def _is_running(self):
        return self._running

    is_running = _is_running

    def set_back_enabled(self, enabled):
        self.ctx.store.set("shell", back_enabled=bool(enabled))

    def set_emulate_progress(self, kind, pct=None, text="", tab=None, index=None):
        """*index* (PAD-2348): a start that shows its own steps says which one is
        lit and how far the bar is, instead of the kind's fixed place."""
        if self._running:
            return
        key = self.current_tab_key()
        if key not in ("Emulate", "Emulate JJP", "Emulate Spike1",
                       "Emulate BoF", "Emulate DP", "Emulate AP",
                       "Emulate Spooky", "Emulate PB", "Emulate CGC", "Emulate Pedretti", "Emulate SAM"):
            return
        if tab is not None and key != tab:
            return
        if kind in _EMULATE_KINDS:
            place, value = _EMULATE_KINDS[kind]
            if index is not None:
                value = int(pct or 0)
            elif kind == "copy":
                value = int((pct or 0) * 0.4)
            elif pct is not None:
                # PAD-744: how far through the boot, from status.sh's boot_pct
                value = max(value, min(99, int(pct)))
            index = place if index is None else index
            self._phase_index["emulate"] = index
            self._set_footer(mode="emulate", failed=None,
                             phases=list(self._phases["emulate"]),
                             index=index, pct=value, busy=False)
        else:
            self._phase_index["emulate"] = -1
            self._set_footer(mode="emulate",
                             phases=list(self._phases["emulate"]),
                             index=-1, pct=0, busy=False)
        if text:
            self.set_status(text)
        elif kind == "idle":
            self.set_status("Ready")

    def set_emulate_phases(self, phases):
        self._phases["emulate"] = tuple(phases)
        f = self._footer()
        if f.get("mode") == "emulate":
            self._set_footer(phases=list(phases))

    def multiboot_failed(self, status):
        """PAD-2611: the Multi-boot tab's own run failed.  Its steps go back as they always did, and the one it was in
        shows red like any other run's."""
        f = self._footer()
        at, pct = self._phase_index["multiboot"], f.get("pct") if f.get("mode") == "multiboot" else None
        self.set_multiboot_phase(None, status=status)
        if at < 0:
            pct = None
        self._phase_index["multiboot"] = at
        self._show_failure("multiboot", status, pct)
        self._phase_index["multiboot"] = -1

    def set_multiboot_phase(self, index, total=None, status=None):
        if self._footer().get("failed"):
            self._set_footer(failed=None)
        n = len(self._phases["multiboot"])
        if index is None:
            self._phase_index["multiboot"] = -1
            self._set_footer(mode="multiboot",
                             phases=list(self._phases["multiboot"]),
                             index=-1, pct=0)
        elif index < 0:
            self._phase_index["multiboot"] = n
            self._set_footer(mode="multiboot",
                             phases=list(self._phases["multiboot"]),
                             index=n, pct=100)
        else:
            span = max(1, total or n)
            i = min(int(index), n - 1)
            self._phase_index["multiboot"] = i
            self._set_footer(mode="multiboot",
                             phases=list(self._phases["multiboot"]),
                             index=i, pct=min(100, int(100.0 * index / span)))
        if status:
            self.set_status(status)

    @property
    def _start_time_(self):                      # pragma: no cover - alias
        return self._start_time

    # ------------------------------------------------------------------
    # browse folders / path history (shared by every tab)
    # ------------------------------------------------------------------
    def last_browse_dir(self, key):
        path = self._last_browse_dirs.get(key) or ""
        return path if path and os.path.isdir(path) else ""

    def remember_browse_dir(self, key, path):
        if not path:
            return
        d = path if os.path.isdir(path) else os.path.dirname(path)
        if d and os.path.isdir(d):
            self._last_browse_dirs[key] = d

    def set_path_history(self, history):
        self._path_history = dict(history or {})
        self.ctx.store.set("shell", path_history=self._path_history)

    def path_history(self, field):
        return list(self._path_history.get(field) or [])

    # ------------------------------------------------------------------
    # asking the page (used by tab services)
    # ------------------------------------------------------------------
    def ask_open(self, key, title, filetypes=None, multiple=False,
                 initialdir=None):
        start = initialdir or self.last_browse_dir(key)
        fn = (compat.filedialog.askopenfilenames if multiple
              else compat.filedialog.askopenfilename)
        path = fn(title=title, initialdir=start, filetypes=filetypes or [])
        if path:
            self.remember_browse_dir(
                key, path[0] if isinstance(path, tuple) else path)
        return path

    def ask_folder(self, key, title, initialdir=None):
        path = compat.filedialog.askdirectory(
            title=title, initialdir=initialdir or self.last_browse_dir(key))
        if path:
            self.remember_browse_dir(key, path)
        return path

    def ask_save(self, key, title, initialfile="", filetypes=None,
                 defaultextension="", initialdir=None):
        path = compat.filedialog.asksaveasfilename(
            title=title, initialdir=initialdir or self.last_browse_dir(key),
            initialfile=initialfile, filetypes=filetypes or [],
            defaultextension=defaultextension)
        if path:
            self.remember_browse_dir(key, path)
        return path

    # ------------------------------------------------------------------
    # cross-tab calls the run logic makes: fanned out to every tab that
    # answers them (a tab defines the same-named method on its service)
    # ------------------------------------------------------------------
    def _follow_project(self):
        """Simon (2026-12-05, a project opened while the Service menu tab was shown kept the map of the project before):
        the tabs' ``on_project`` hook was never called - nothing sent it. The project folder (the Write tab's, else the
        Extract tab's, as the Modes tab follows it) is followed here and every tab told once per change."""
        exports = self.__dict__.get("_exports") or {}
        var = None
        for name in ("write_assets_var", "extract_output_var"):
            svc = exports.get(name)
            if svc is not None:
                var = getattr(svc, name, None)
                if var is not None:
                    break
        if var is None or var is self.__dict__.get("_project_followed"):
            return
        self._project_followed = var
        self._project_told = ((var.get() or "") if hasattr(var, "get") else "").strip()

        def changed(*_a):
            self.ctx.loop.post(self._project_changed)
        var.trace_add("write", changed)

    def _project_changed(self):
        var = self.__dict__.get("_project_followed")
        folder = ((var.get() or "") if var is not None else "").strip()
        if folder == self.__dict__.get("_project_told"):
            return
        self._project_told = folder
        self._fan("on_project", folder)

    def _fan(self, name, *args, **kw):
        results = []
        for svc in self.tabs:
            fn = getattr(type(svc), name, None)
            if fn is None:
                continue
            try:
                results.append(getattr(svc, name)(*args, **kw))
            except Exception:                        # noqa: BLE001
                log.exception("%s.%s", svc.ns, name)
        return results

    def invalidate_asset_scans(self, rescan_visible=True):
        self._fan("invalidate_asset_scans", rescan_visible)
        self.finder.project_changed()

    def reread_project(self, folder):
        """The open project's settings changed on the disk (Compare projects merged into it): every tab that reads them
        when a project opens reads them again."""
        self._fan("on_project", folder)
        self._fan("reread_project", folder)
        self.finder.project_changed()

    def reload_assets_tabs(self):
        self._fan("reload_assets_tabs")
        self.finder.project_changed()

    def stop_all_preview_playback(self):
        self._fan("stop_all_preview_playback")

    def audio_scanned(self, folder):
        """PAD-1068: the Audio tab's scan of *folder* is in (tabs that list its sounds read them again)."""
        self._fan("on_audio_scanned", folder)

    def audio_compared(self, folder):
        """PAD-2693: the Audio tab has found which of *folder*'s sounds were changed on disk."""
        self._fan("on_audio_compared", folder)

    def emulate_shutdown(self):
        self._fan("emulate_shutdown")

    def refresh_after_revert(self):
        self._fan("refresh_after_revert")
        self.finder.project_changed()

    def clear_replace_assignments(self, assets_dir):
        self._fan("clear_replace_assignments", assets_dir)

    def forget_reset(self, assets_dir, kinds):
        """PAD-569 Reset…: every tab forgets what it holds of the kinds reset."""
        self._fan("forget_reset", assets_dir, kinds)

    def begin_revert_view(self):
        self._fan("begin_revert_view")

    def acknowledge_macos_fda(self):
        # Extract and Write both show the Full Disk Access panel
        self._fan("acknowledge_macos_fda")

    def replacement_folder_mismatches(self, assets_dir):
        out = []
        for part in self._fan("replacement_folder_mismatches", assets_dir):
            out.extend(part or [])
        return out

    # Tk notebook stand-in: app.py selects the Extract tab with
    # ``window._notebook.select(window._tab_extract)``.
    _tab_extract = "extract"

    class _Notebook:
        def __init__(self, win):
            self._win = win

        def select(self, ns=None):
            if ns is None:
                return self._win.ctx.store.get("shell", "tab")
            self._win.select_tab(ns)
            return None

    @property
    def _notebook(self):
        return WebWindow._Notebook(self)

    def ask_with_details(self, title, message, rows, details_label,
                         details_columns=("File", "Why")):
        """A Yes/No question with a table of details the user can open."""
        answer = self.ctx.dialogs.ask({
            "kind": "details", "icon": "question", "title": title or "",
            "message": str(message or ""),
            "rows": [list(map(str, r)) for r in (rows or [])],
            "details_label": details_label or "Details",
            "columns": list(details_columns or ()),
            "buttons": [{"id": "yes", "label": "Yes", "style": "primary"},
                        {"id": "no", "label": "No"}],
        })
        return answer == "yes"

    def ask_pick(self, title, message, options, value=None, ok="Load"):
        """One choice from a list (PAD-2256: the theme a file goes into). *options* ``[{"value", "label", "note"}]``;
        the note under the list is the one of the option picked; *ok* is the button's name. Returns the value, or None (Cancel)."""
        answer = self.ctx.dialogs.ask({
            "kind": "pick", "title": title or "", "message": str(message or ""), "options": options,
            "value": value, "ok": ok})
        values = {str(o["value"]): o["value"] for o in options}
        return values.get(str(answer))

    def ask_conflicts(self, title, message, items, backup_label=None, buttons=None):
        """PAD-402: a load that changes the user's own edits. *items* ``[{"id", "what",
        "mine", "theirs"}]``, one row each to tick. Returns None (Cancel), else ``(choice,
        {ids the file's replaces}, back up first)``: choice "replace" (all), "skip" (none),
        "pick" (the ticked ones) or another of *buttons*' ids. PAD-1602: with a backup line,
        how many backups the project keeps is beside it, and a count picked there is saved."""
        from ..core import project_backups
        settings = getattr(self.app, "_settings", None)
        keep = project_backups.keep_of(settings)
        answer = self.ctx.dialogs.ask({
            "kind": "conflicts", "title": title or "", "message": str(message or ""),
            "items": [{k: str(it.get(k) or "") for k in ("id", "what", "mine", "theirs")}
                      for it in items],
            "backup_label": backup_label or "", "backup": True,
            **({"keep": keep, "keep_choices": sorted(set(project_backups.KEEP_CHOICES) | {keep})}
               if backup_label else {}),
            **({"buttons": buttons} if buttons else {})})
        if not isinstance(answer, dict) or not answer.get("choice") \
                or answer["choice"] == "cancel":
            return None
        if backup_label and answer.get("keep") is not None and isinstance(settings, dict):
            picked = project_backups.keep_of({project_backups.KEEP_KEY: answer.get("keep")})
            if picked != keep:
                settings[project_backups.KEEP_KEY] = picked
                try:
                    self.app._save_settings()
                except Exception:                       # noqa: BLE001
                    log.exception("save settings (backup keep)")
        ids = {str(it["id"]) for it in items}
        if answer["choice"] == "replace":
            take = ids
        elif answer["choice"] == "pick":
            take = {str(i) for i in answer.get("take") or ()} & ids
        else:
            take = set()
        return answer["choice"], take, bool(answer.get("backup"))

    def _initialdir_for(self, *values):
        for v in values:
            v = (v or "").strip() if isinstance(v, str) else ""
            if not v:
                continue
            if os.path.isdir(v):
                return v
            d = os.path.dirname(v)
            if d and os.path.isdir(d):
                return d
        return ""

    # ------------------------------------------------------------------
    # closing
    # ------------------------------------------------------------------
    def close(self):
        for svc in self.tabs:
            try:
                svc.on_close()
            except Exception:                        # noqa: BLE001
                log.exception("on_close %s", svc.ns)
