"""Settings ▸ "Manage disk space…" on the page (Windows only), and the gear's
leftover-staging badge.

A port of the Tk ``DiskManagerDialog`` and
``MainWindow._start_disk_badge_check``: the same ``core.host_temp`` /
``core.wsl_disk`` calls and the same emulator card-cache helpers
(``emu_cache.scan_emu_cache`` / ``drop_emu_cache``), the same questions and
wording.  The window is the page dialog ``disk_space``; its state is
``shellx.disk``.

Captures and tests (``PAD_UI_NO_RIG``) never run wsl.exe or the rig: the WSL
half reads "not available" and the emulator cache "nothing cached".
"""

import logging
import os
import sys
import threading

from ..core import disk_warning, space_keeper
from . import compat
from .rpc import rpc
from .shellx_common import fmt_binary as _fmt

log = logging.getLogger(__name__)

LOC_WSL, LOC_HOST, LOC_EMU, LOC_RIG = "wsl", "host", "emu", "rig"
#: PAD-2526: the emulator's sharper copies of the games' videos
LOC_HDV = "hdv"
#: PAD-1753: on the WSL disks tab, everything inside the app's Linux
#: (core/wsl_inside): working files the app makes again, and saved data it
#: does not (settings, high scores, saves)
LOC_IN, LOC_KEEP = "in", "keep"
#: Rows in this order, top to bottom.
LOCS = (LOC_WSL, LOC_RIG, LOC_HOST, LOC_EMU, LOC_HDV)
LOC_LABEL = {
    LOC_WSL: "WSL staging",
    LOC_RIG: "Emulators' files in WSL",
    LOC_HOST: "Windows temp (%TEMP%)",
    LOC_EMU: "Spike 2 emulator card cache",
    LOC_HDV: "Sharper videos for the emulator",
}

#: PAD-1753: what each group of the list is, and what deleting from it costs:
#: a line under the group's name, instead of one paragraph above the list
LOC_HINT = {
    LOC_WSL: "Left by crashed or canceled runs, or by one still going. "
             "Safe to delete.",
    LOC_RIG: "Unpacked games and the emulators' own Python. They are meant "
             "to be there: deleting one makes its next Start or build "
             "slower.",
    LOC_HOST: "Left by crashed or canceled runs, or by one still going. "
              "Safe to delete.",
    LOC_EMU: "Whole cards kept so a game boots fast. They are meant to be "
             "there: deleting one makes its next boot slower.",
    LOC_HDV: "The copies Make sharper videos made on the Emulate tab. "
             "Making them again takes hours, so Clean all leaves them.",
}
#: the three meters at the top of the window
BAR_LABEL = {
    LOC_WSL: "The app's Linux (WSL)",
    LOC_HOST: "Windows drive",
    LOC_EMU: "Spike 2 card disk",
}

INTRO = ("Where the app's space went, and a way to free more now. The app "
         "keeps all of this in check by itself.")
TREE_NOTE = ("Tick what to remove. Saved settings and high scores are never "
             "listed, and a game that is running is left alone.")
#: PAD-1600: how long the PC must be left alone before the open app gives
#: space back (core/disk_giveback.QUIET_IDLE_S; kept here so the window's
#: sentence needs no import of the give-back at load), and how often it looks
_GIVEBACK_IDLE_S = 10 * 60
GIVEBACK_POLL_MS = 5 * 60 * 1000
#: PAD-613: what the automatic clean-up (core/space_keeper.py) does - the
#: numbers are its own, so the sentence cannot drift from the code.
#: PAD-1753: one point a line (the window lists them); AUTO_NOTE is the same
#: words as one paragraph.
AUTO_POINTS = (
    "Leftovers from crashed or canceled runs go once nothing has used them "
    "for a day.",
    "A game the app keeps unpacked, and a cached Spike 2 card, go "
    "after %d days unused. The least recently used go first whenever the "
    "unpacked games take more than %d GB together, or the app's Linux has "
    "under %d GB of room left."
    % (space_keeper.UNUSED_SECS // 86400,
       space_keeper.CACHE_CAP_BYTES // 1024 ** 3,
       space_keeper.FLOOR_BYTES // 1024 ** 3),
    "Nothing in use is touched, nor settings, high scores or save states.",
    "The space freed inside the app's Linux disks goes back to Windows by "
    "itself once a disk holds %d GB or %d%% of its size more than it uses, "
    "whichever is larger: looked at daily, and straight after a clean-up "
    "that frees more than that."
    % (space_keeper.GIVEBACK_SLACK_BYTES // 1024 ** 3,
       round(space_keeper.GIVEBACK_SLACK_SHARE * 100)),
    "It happens when you close the app, or while it stays open "
    "once the PC has been left alone for %d minutes, and only when nothing "
    "is running in Linux." % (_GIVEBACK_IDLE_S // 60),
)
AUTO_NOTE = " ".join(AUTO_POINTS)
RESIZE_NOTE = ("Set how large the WSL disk may grow. Raise it when an "
               "extract needs more room (the biggest titles can need 20+ "
               "GiB); the disk only takes real space as it fills.")
#: PAD-819: users with a small C: asked whether WSL can use another drive.
MOVE_NOTE = ("Move the app's virtual disks off a full drive to a roomier "
             "one. WSL is shut down while they move, and the app finds them "
             "there from then on.")
RECLAIM_NOTE = ("Deleting WSL staging frees space inside WSL but doesn't "
                "return it to Windows. Compact the virtual disk to hand it "
                "back.")
#: PAD-1753: the line beside the Reclaim button once the disks are listed in
#: the table above it (the long form stays in reclaim_note)
RECLAIM_SHORT = ("Compacts the disks so the room they no longer use goes "
                 "back to Windows. WSL is shut down for a few minutes. The "
                 "app also does this by itself, when you close it or leave "
                 "the PC alone.")
NO_ADMIN = "None of these need Administrator."
WARN_NOTE = ("PAD shows a warning each time its disk space passes another "
             "step. Steps are 1 to 999 GiB.")


def disk_warn_detail(lvl, step):
    return ("That is over %d GiB. Manage disk space shows where it went and "
            "frees what PAD can make again. If you dismiss this, the next "
            "warning comes at %d GiB. You can turn the warning off in "
            "Manage disk space." % (lvl, lvl + step))
#: PAD-1753: David, of a Linux disk with 94 GiB in use of which the window
#: listed 70: "I don't want any hidden files taking up space."
INSIDE_HEAD = "What is inside the app's Linux"
INSIDE_NOTE = ("Everything on the disk, adding up to what is in use. Tick "
               "what to remove.")
SHRINK_TIP = ("Removes everything the app can make again, then gives the "
              "freed room back to Windows. Settings, high scores and saves "
              "stay.")


def _probes_allowed():
    """wsl.exe and the rig are never touched by captures or tests."""
    return not (os.environ.get("PAD_UI_NO_RIG")
                or os.environ.get("PAD_UI_NO_PREREQS"))


def _emu_helpers():
    """emu_cache's card-cache scan/drop, or None (no emulator, no rig)."""
    try:
        from .emu_cache import drop_emu_cache, scan_emu_cache
        return scan_emu_cache, drop_emu_cache
    except Exception:                                   # noqa: BLE001
        return None


def _mb():
    return compat.messagebox


def _sharper_videos():
    """The emulator's sharper videos (PAD-2526) as one item, or none."""
    from ..core import hd_videos
    try:
        size, n = hd_videos.usage()
    except Exception:                                   # noqa: BLE001
        log.exception("measuring the sharper videos")
        return []
    return [{"path": hd_videos.store(), "size": size,
             "manufacturer": "Stern Spike 2",
             "detail": "%d video%s, every card" % (n, "" if n == 1 else "s")}
            ] if n else []


def _low_drives():
    """Drives holding the app's disks that are running out (PAD-1708)."""
    if sys.platform != "win32":
        return []
    try:
        from ..core import disk_giveback
        return disk_giveback.low_drives()
    except Exception:                                   # noqa: BLE001
        return []


def _low_sentence(drive, free, mark="⚠ "):
    return (mark + "%s has only %s free. The app's virtual disks are there, and "
            "its Linux stops working if the drive fills up." % (drive,
                                                                _fmt(free)))


_DISK_LABELS = {"data": "Emulator work disk", "cards": "Spike 2 card store",
                "cache": "Spike 2 card cache"}


def _cap(s):
    """A label as a line of its own ("the app's Linux" -> "The app's ...")."""
    return s[:1].upper() + s[1:]


def _disk_label(r):
    if r.get("kind") == "distro":
        return "The app's Linux (%s)" % r["name"]
    return _DISK_LABELS.get(r.get("kind"), r["name"])


class DiskMixin:
    """Mixed into the ``shellx`` service."""

    def _disk_init(self):
        self._disk = None               # the open window's working state
        self._disk_scan_id = 0
        self.disk_badge_suffix = ""
        self._low_warned = set()        # drives warned about this session
        self.set(disk=None)

    # ------------------------------------------------------------------
    # the automatic clean-up (PAD-613): shortly after start, then every
    # CHECK_EVERY_SECS; space_keeper decides whether anything is due
    # ------------------------------------------------------------------
    def _keeper_tick(self):
        try:
            self.ctx.loop.after(space_keeper.CHECK_EVERY_SECS * 1000,
                                self._keeper_tick)
        except Exception:                               # noqa: BLE001
            pass
        self.start_disk_badge_check()

    def _keeper_run(self, force=False, wsl=None):
        """Worker thread: one automatic clean-up; True when it removed
        anything."""
        if space_keeper.disabled():
            return False
        helpers = None
        try:
            from .emu_cache import keeper_cards
            helpers = keeper_cards()
        except Exception:                               # noqa: BLE001
            pass
        try:
            rec = space_keeper.tidy(force=force, cards=helpers, wsl=wsl)
        except Exception:                               # noqa: BLE001
            log.exception("automatic disk clean-up")
            return False
        if self._disk is not None:
            text = space_keeper.summary()
            self.ctx.loop.post(lambda: self._disk_view(auto_summary=text))
        return bool(rec and rec.get("count"))

    # ------------------------------------------------------------------
    # PAD-1600: the give-back while the app stays open.  Every few minutes
    # a worker asks core/disk_giveback whether one is due (files only) and,
    # when the PC has been left alone and nothing of the app's runs, does it
    # - silent, no Administrator, the close-time helper's own checks.
    # ------------------------------------------------------------------
    def _giveback_tick(self):
        try:
            self.ctx.loop.after(GIVEBACK_POLL_MS, self._giveback_tick)
        except Exception:                               # noqa: BLE001
            pass
        if (sys.platform != "win32" or not _probes_allowed()
                or os.environ.get("PYTEST_CURRENT_TEST")):
            return
        t = getattr(self, "_giveback_thread", None)
        if t is not None and t.is_alive():
            return
        self._giveback_thread = threading.Thread(
            target=self._giveback_run, name="pad-shellx-giveback", daemon=True)
        self._giveback_thread.start()

    def _giveback_run(self):
        try:
            from ..core import disk_giveback
            rec = disk_giveback.run_when_quiet(app_busy=self._app_busy)
        except Exception:                               # noqa: BLE001
            log.exception("disk give-back while open")
            return None
        if rec and rec.get("freed") and self._disk is not None:
            text = space_keeper.summary()
            self.ctx.loop.post(lambda: self._disk_view(auto_summary=text))
        return rec

    def _app_busy(self):
        """What of the app's own is at work, for the give-back ([] = none).
        Its emulators run through wsl.exe, which the give-back waits on
        itself; this names what may only reach WSL later."""
        why = []
        try:
            if self.window._is_running():
                why.append("an extract, build or card write is running")
        except Exception as e:                          # noqa: BLE001
            why.append("the app's jobs could not be checked (%s)" % e)
        d = self._disk
        if d is not None and d.get("busy"):
            why.append("Manage disk space is at work")
        return why

    @rpc
    def disk_tidy_now(self):
        """The window's "Clean up now": the automatic clean-up, run at once
        whatever its schedule says - the same rules, nothing more."""
        d = self._disk
        if d is None or d["busy"]:
            return False
        self._disk_busy(True, "Cleaning up…")
        wsl = bool(d["wsl_ok"])

        def _worker():
            self._keeper_run(force=True, wsl=wsl)
            self.ctx.loop.post(self._disk_after_tidy)

        threading.Thread(target=_worker, name="pad-shellx-disktidy",
                         daemon=True).start()
        return True

    @rpc
    def disk_set_auto(self, on):
        """The "Clean up automatically" box (on by default): off stops the
        scheduled runs on this PC; Clean up now still works."""
        space_keeper.set_auto(bool(on))
        self._disk_view(auto_on=space_keeper.auto_enabled(),
                        auto_summary=space_keeper.summary())
        return space_keeper.auto_enabled()

    def _disk_after_tidy(self):
        if self._disk is None:
            return
        self._disk["busy"] = False
        self.disk_refresh()

    # ------------------------------------------------------------------
    # the gear's amber badge (MainWindow._start_disk_badge_check)
    # ------------------------------------------------------------------
    def start_disk_badge_check(self):
        if sys.platform != "win32" or not _probes_allowed():
            return

        def _worker():
            self._keeper_run()
            count, total, temp = 0, 0, 0
            try:
                from ..core import host_temp
                for e in host_temp.scan():
                    count += 1
                    total += e["size"]
                    temp += e["size"]
            except Exception:                           # noqa: BLE001
                pass
            try:
                from ..core import wsl_disk
                if wsl_disk.is_running():
                    for e in wsl_disk.scan_staging():
                        count += 1
                        total += e["size"]
            except Exception:                           # noqa: BLE001
                pass
            used = disk_warning.used_bytes(temp)
            self.ctx.loop.post(self.apply_disk_badge, count, total,
                               _low_drives(), used)

        threading.Thread(target=_worker, name="pad-shellx-diskbadge",
                         daemon=True).start()

    def apply_disk_badge(self, count, total, low=None, used=None):
        self.disk_badge_suffix = ("⚠ %s" % _fmt(total)) if count > 0 else ""
        if low:
            # PAD-1708: a drive running out under the app's disks comes
            # first, said once a session per drive
            drive, free = low[0]
            self.disk_badge_suffix = "⚠ %s %s free" % (drive, _fmt(free))
            for drive, free in low:
                if drive not in self._low_warned:
                    self._low_warned.add(drive)
                    try:
                        self.toast(_low_sentence(drive, free, mark="") +
                                   " Settings "
                                   "> Manage disk space shows what the app "
                                   "can give back.", "warning")
                    except Exception:                   # noqa: BLE001
                        pass
        self.set(disk_badge=self.disk_badge_suffix)
        self.publish_settings_items()
        if used is not None:
            self.disk_warn_check(used)

    # ------------------------------------------------------------------
    # DragonRR (2026-12-05): "when PAD is using 50Gb or more then it should
    # pop up a warning which the user can dismiss or take them to manage
    # disk space ... If the user dismisses the warning, warn them again in
    # 50gb steps."  core/disk_warning keeps the choice and the levels.
    # ------------------------------------------------------------------
    def disk_warn_check(self, used):
        """After a badge check: ask when a new step is passed.  The question
        waits on a worker thread so the app runs on underneath it."""
        self._disk_used = used
        disk_warning.settle(used)
        lvl = disk_warning.due(used)
        if not lvl or getattr(self, "_warn_open", False):
            return False
        self._warn_open = True
        threading.Thread(target=self._disk_warn_ask, args=(used, lvl),
                         name="pad-shellx-diskwarn", daemon=True).start()
        return True

    def _disk_warn_ask(self, used, lvl):
        try:
            answer = self.ctx.dialogs.message(
                "warning", "PAD is using a lot of disk space",
                "PAD is using %s of this PC's disk space." % disk_warning.gb_text(used),
                [{"id": "manage", "label": "Manage disk space…",
                  "style": "primary"},
                 {"id": "dismiss", "label": "Dismiss"}],
                default="manage",
                detail=disk_warn_detail(lvl, disk_warning.step_gb()))
        except Exception:                               # noqa: BLE001
            # the app closing under the question: ask again next time
            log.exception("disk space warning")
            answer = "unanswered"
        finally:
            self._warn_open = False
        # any answer (closing the box too) counts as seen: the next warning
        # waits for the next step
        if answer != "unanswered":
            disk_warning.dismiss(lvl)
        if answer == "manage":
            self.ctx.loop.post(lambda: self._open_dialog("disk_space"))
        return answer

    @rpc
    def disk_warn_set(self, on=None, step=None):
        """The warning's switch and step box (Manage disk space, and the
        switch in Settings).  Returns the view's warn fields; a step that is
        not 1-999 is refused (the box shows the saved step again)."""
        if on is not None:
            disk_warning.set_enabled(bool(on))
        if step is not None:
            disk_warning.set_step(step)
        self._disk_view(**self._warn_fields())
        self.publish_settings_items()
        return self._warn_fields()

    def _warn_fields(self):
        return {"warn_on": disk_warning.enabled(),
                "warn_step": disk_warning.step_gb(),
                "warn_note": WARN_NOTE}

    # ------------------------------------------------------------------
    # the window
    # ------------------------------------------------------------------
    def _disk_state(self):
        d = self._disk
        if d is None:
            return None
        return dict(d["view"])

    def _disk_view(self, **kw):
        if self._disk is None:
            return
        self._disk["view"].update(kw)
        self.set(disk=dict(self._disk["view"]))

    @rpc
    def disk_open(self):
        """The window opened: its first scan."""
        self._disk = {
            "busy": False, "entries": [], "size_by": {}, "live": set(),
            "inside": [],
            "wsl_ok": False,
            "wsl_msg": "", "usage": {LOC_WSL: None, LOC_HOST: None,
                                     LOC_EMU: None},
            "vhdx": None, "place": [],
            "view": {"intro": INTRO, "tree_note": TREE_NOTE,
                     "auto_note": AUTO_NOTE,
                     "auto_points": list(AUTO_POINTS),
                     "reclaim_short": RECLAIM_SHORT, "no_admin": NO_ADMIN,
                     "disks": [], "low": [],
                     "inside": [], "inside_head": INSIDE_HEAD,
                     "inside_note": INSIDE_NOTE, "inside_sum": "",
                     "shrink_tip": SHRINK_TIP, "can_shrink": False,
                     "auto_summary": space_keeper.summary(),
                     "can_tidy": False,
                     "auto_on": space_keeper.auto_enabled(),
                     **self._warn_fields(),
                     "resize_note": RESIZE_NOTE, "reclaim_note": RECLAIM_NOTE,
                     "move_note": MOVE_NOTE, "move_where": "",
                     "bars": [
                         {"key": LOC_WSL, "text": "Checking WSL…",
                          "label": BAR_LABEL[LOC_WSL],
                          "amount": "Checking…", "pct": None},
                         {"key": LOC_HOST,
                          "text": "Checking Windows temp drive…",
                          "label": BAR_LABEL[LOC_HOST],
                          "amount": "Checking…", "pct": None},
                         {"key": LOC_EMU,
                          "text": "Checking the Spike 2 emulator cache…",
                          "label": BAR_LABEL[LOC_EMU],
                          "amount": "Checking…", "pct": None}],
                     "rows": [], "status": "", "busy": False,
                     "can_clean_all": False, "can_reclaim": False,
                     "can_resize": False, "can_move": False,
                     # PAD-1507: the "Card images" section (shellx_cards)
                     "cards": self._cards_initial()}}
        self.set(disk=self._disk_state())
        self.disk_refresh()
        # PAD-1599: what the app left in the PC's previous Linux
        self._old_start_check(_probes_allowed())
        return self._disk_state()

    def _disk_busy(self, busy, status=None):
        d = self._disk
        if d is None:
            return
        d["busy"] = busy
        kw = {"busy": busy}
        if status is not None:
            kw["status"] = status
        reclaim_ok = bool(not busy and d["wsl_ok"] and d["vhdx"]
                          and d["vhdx"].get("path"))
        kw["can_reclaim"] = reclaim_ok
        kw["can_resize"] = bool(not busy and d["wsl_ok"])
        kw["can_move"] = bool(not busy and d["wsl_ok"] and d["place"])
        kw["can_clean_all"] = bool(not busy and any(
            e["location"] != LOC_HDV for e in d["entries"]))
        kw["can_shrink"] = bool(reclaim_ok and d.get("inside"))
        kw["can_tidy"] = bool(not busy and not space_keeper.disabled())
        self._disk_view(**kw)

    @rpc
    def disk_refresh(self):
        d = self._disk
        if d is None or d["busy"]:
            return False
        self._disk_scan_id += 1
        my_id = self._disk_scan_id
        bars = [dict(b) for b in d["view"]["bars"]]
        bars[0]["text"] = "Checking WSL…"
        bars[0]["amount"] = "Checking…"
        bars[0]["free"] = bars[0]["full"] = ""
        self._disk_view(bars=bars)
        self._disk_busy(True, "Scanning…")
        allowed = _probes_allowed()

        def _worker():
            from ..core import host_temp, wsl_disk
            data = {}
            try:
                data["host_usage"] = host_temp.usage()
                data["host_entries"] = host_temp.scan()
            except Exception as e:                      # noqa: BLE001
                data["host_usage"] = None
                data["host_entries"] = []
                data["host_err"] = str(e)
            if allowed:
                ok, msg = wsl_disk.available()
            else:
                ok, msg = False, "not checked in this session."
            data["wsl_ok"], data["wsl_msg"] = ok, msg
            if ok:
                try:
                    data["wsl_usage"] = wsl_disk.usage()
                    data["wsl_entries"] = wsl_disk.scan_staging()
                    data["vhdx"] = wsl_disk.vhdx_info()
                    data["disks"] = wsl_disk.disks_info()
                    from ..core import wsl_place
                    data["place"] = wsl_place.items()
                except Exception as e:                  # noqa: BLE001
                    data["wsl_ok"] = False
                    data["wsl_msg"] = str(e)
            if data["wsl_ok"]:
                try:
                    data["rig_entries"] = wsl_disk.scan_rigs()
                except Exception:                       # noqa: BLE001
                    log.exception("scanning the emulators' WSL folders")
                    data["rig_entries"] = []
                try:
                    from ..core import wsl_inside
                    data["inside"] = wsl_inside.scan()
                except Exception:                       # noqa: BLE001
                    log.exception("measuring the app's Linux")
                    data["inside"] = None
            data["hdv_entries"] = _sharper_videos()
            data["low"] = _low_drives()
            helpers = _emu_helpers() if allowed else None
            if helpers:
                data["emu_entries"], data["emu_usage"] = helpers[0]()
            else:
                data["emu_entries"], data["emu_usage"] = [], None
            self.ctx.loop.post(self._disk_apply_scan, my_id, data)

        threading.Thread(target=_worker, name="pad-shellx-diskscan",
                         daemon=True).start()
        return True

    @staticmethod
    def _bar(key, label, text, u=None, amount=""):
        """One meter: ``text`` is the whole sentence; ``label`` / ``amount``
        / ``free`` / ``full`` are its parts, as the window's tiles draw
        them."""
        bar = {"key": key, "label": label, "text": text, "pct": None,
               "amount": amount, "used": "", "total": "", "free": "", "full": "",
               "extra": "", "good": False}
        if u:
            bar["pct"] = u["pct"]
            bar["amount"] = "%s of %s" % (_fmt(u["used"]), _fmt(u["total"]))
            # PAD-1756: the tile draws these as numbers with "of" between;
            # "{} of {}" is too short a template for the catalogs
            bar["used"], bar["total"] = _fmt(u["used"]), _fmt(u["total"])
            bar["free"] = "%s free" % _fmt(u["free"])
            bar["full"] = "%d%% full" % u["pct"]
        return bar

    def _bar_texts(self):
        d = self._disk
        u = d["usage"]
        bars = []
        w = u[LOC_WSL]
        if d["wsl_ok"] and w:
            bars.append(self._bar(
                LOC_WSL, BAR_LABEL[LOC_WSL],
                "WSL disk: %s used of %s  (%s free, %d%%)"
                % (_fmt(w["used"]), _fmt(w["total"]),
                   _fmt(w["free"]), w["pct"]), w))
        else:
            bars.append(self._bar(
                LOC_WSL, BAR_LABEL[LOC_WSL],
                "WSL: not available — %s" % d["wsl_msg"],
                amount="Not available — %s" % d["wsl_msg"]))
        h = u[LOC_HOST]
        if h:
            bars.append(self._bar(
                LOC_HOST, "Windows drive (%s)" % h["drive"],
                "Windows drive (%s): %s used of %s  "
                "(%s free, %d%%)"
                % (h["drive"], _fmt(h["used"]), _fmt(h["total"]),
                   _fmt(h["free"]), h["pct"]), h))
        else:
            bars.append(self._bar(LOC_HOST, BAR_LABEL[LOC_HOST],
                                  "Windows drive: unknown",
                                  amount="Unknown"))
        e = u[LOC_EMU]
        if e:
            bars.append(self._bar(
                LOC_EMU, BAR_LABEL[LOC_EMU],
                "Spike 2 emulator disk: %s used of %s  "
                "(%s free, %d%%)"
                % (_fmt(e["used"]), _fmt(e["total"]),
                   _fmt(e["free"]), e["pct"]), e))
        else:
            bars.append(self._bar(LOC_EMU, BAR_LABEL[LOC_EMU],
                                  "Spike 2 emulator cache: nothing cached",
                                  amount="Nothing cached"))
        # PAD-1753: each tile is the tab of its place, and says what can be
        # had back there (David: "I want to free space back to Windows but
        # I don't easily understand the relationships")
        v = d.get("vhdx") or {}
        if d["wsl_ok"] and v.get("size"):
            back = v.get("reclaimable") or 0
            if back >= 64 * 2 ** 20:
                bars[0]["extra"] = "%s can go back to Windows" % _fmt(back)
                bars[0]["good"] = True
            else:
                bars[0]["extra"] = "%s on Windows" % _fmt(v["size"])
        if h:
            # the whole drive, not a space of the app's: "1564 GiB of 1846
            # GiB" under "Windows temp drive" read as a 2 TB temp area
            # (David).  What matters there is what is free.
            bars[1]["amount"] = "%s free of %s" % (_fmt(h["free"]),
                                                  _fmt(h["total"]))
        for bar, loc, text in ((bars[1], LOC_HOST,
                                "%s of app leftovers"),
                               (bars[2], LOC_EMU, "%s of cached cards")):
            size = sum(e["size"] for e in d.get("entries") or ()
                       if e["location"] == loc)
            if size:
                bar["extra"] = text % _fmt(size)
            elif loc == LOC_HOST and bar["pct"] is not None:
                bar["extra"] = "Nothing to clean"
        # PAD-2526: sharper videos sit on the Windows drive as well, and the
        # tab must not say "Nothing to clean" over them
        hdv = sum(x["size"] for x in d.get("entries") or ()
                  if x["location"] == LOC_HDV)
        if hdv and bars[1]["pct"] is not None:
            more = "%s of sharper videos" % _fmt(hdv)
            had = bars[1].get("extra") or ""
            bars[1]["extra"] = (more if had in ("", "Nothing to clean")
                                else "%s, %s" % (had, more))
        # PAD-2082: the card store keeps itself under a size cap
        e = u[LOC_EMU]
        if e and e.get("cap"):
            bars[2]["extra"] = "%s used of its %s cap" % (
                _fmt(e.get("cap_used") or 0), _fmt(e["cap"]))
            # PAD-2326: they are on the Windows disk, and under this cap
            if e.get("cap_sounds"):
                bars[2]["extra"] += (", %s of it sounds kept for faster extracts"
                                     % _fmt(e["cap_sounds"]))
        return bars

    def _disk_table(self):
        """PAD-1753: the app's virtual disks as a table (which, where, how
        large, how much of it is used, what Reclaim would give back) and
        the file each one is, from the two scans that know."""
        d = self._disk
        # only where Reclaim itself speaks of them (_reclaim_body)
        if not d["wsl_ok"] or not (d["vhdx"] or {}).get("path"):
            return []
        from ..core import wsl_place
        place = {i.get("key"): i for i in d.get("place") or []}
        out = []
        for r in d.get("disks") or []:
            kind = r.get("kind")
            at = place.get("cardcache" if kind == "cache" else kind) or {}
            drive = r.get("drive") or (
                wsl_place.drive_of(at["path"]) if at.get("path") else "")
            out.append({
                "label": _disk_label(r), "drive": drive or "?",
                "size": _fmt(r["size"]),
                "used": _fmt(r["used"]) if r.get("used") is not None else "",
                "back": _fmt(r["back"]) if r.get("back") else "",
                "path": at.get("path", "")})
        return out

    def _low_notes(self):
        """A warning apiece for a drive of the app's disks that is nearly
        full (PAD-1708), for the top of the window."""
        return [_low_sentence(drive, free, mark="")
                for drive, free in self._disk.get("low") or []]

    def _disk_rows(self):
        """The tree, flattened: location → manufacturer → item, with the
        leaf metas each node covers (the page selects nodes)."""
        d = self._disk
        rows = []
        d["size_by"] = {(e["location"], e["path"]): e["size"]
                        for e in d["entries"]}
        for loc in LOCS:
            loc_items = [e for e in d["entries"] if e["location"] == loc]
            if not loc_items:
                continue
            loc_id = "L:" + loc
            rows.append({
                "id": loc_id, "level": 0, "parent": "",
                "name": LOC_LABEL[loc], "hint": LOC_HINT[loc],
                "count": "%d item%s" % (
                    len(loc_items), "" if len(loc_items) == 1 else "s"),
                "text": "%s  —  %d item%s" % (
                    LOC_LABEL[loc], len(loc_items),
                    "" if len(loc_items) == 1 else "s"),
                "size": _fmt(sum(e["size"] for e in loc_items)),
                "leaves": [[loc, e["path"]] for e in loc_items]})
            groups = {}
            for e in loc_items:
                groups.setdefault(e["manufacturer"], []).append(e)
            for mfr, items in sorted(
                    groups.items(),
                    key=lambda kv: sum(e["size"] for e in kv[1]),
                    reverse=True):
                mid = "M:%s:%s" % (loc, mfr)
                rows.append({
                    "id": mid, "level": 1, "parent": loc_id,
                    "name": mfr, "count": "%d" % len(items),
                    "text": "%s  (%d)" % (mfr, len(items)),
                    "size": _fmt(sum(e["size"] for e in items)),
                    "leaves": [[loc, e["path"]] for e in items]})
                for e in sorted(items, key=lambda x: x["size"],
                                reverse=True):
                    rows.append({
                        "id": "I:%s:%s" % (loc, e["path"]), "level": 2,
                        "parent": mid, "name": e["detail"],
                        "live": bool(e.get("live")), "bytes": e["size"],
                        "held": bool(e.get("held")),
                        "text": e["detail"] + (
                            "  —  in use: stop its game first"
                            if e.get("live") and not e.get("held") else ""),
                        "size": _fmt(e["size"]),
                        "leaves": [[loc, e["path"]]]})
        return rows

    def _inside_items(self):
        for c in self._disk.get("inside") or []:
            for g in c["groups"]:
                for i in g["items"]:
                    yield c, g, i

    def _inside_rows(self):
        """PAD-1753: everything inside the app's Linux as the same kind of
        tree as the Clean up tab's: what it is → whose → item.  A row the
        app can remove carries its meta; saved data is ticked item by item
        (its groups carry none); what the Linux needs is shown, untickable.
        """
        d = self._disk
        rows = []
        for c in d.get("inside") or []:
            saved, kept = c["key"] == "keep", c["key"] == "system"
            n = sum(len(g["items"]) for g in c["groups"])
            cid = "C:" + c["key"]

            def metas(items):
                return [] if saved else [[i["loc"], i["path"]]
                                         for i in items if i["loc"]]
            rows.append({
                "id": cid, "level": 0, "parent": "", "name": c["name"],
                "hint": c["hint"], "kept": kept, "shut": kept,
                "count": "%d item%s" % (n, "" if n == 1 else "s"),
                "size": _fmt(c["size"]),
                "leaves": metas([i for g in c["groups"]
                                 for i in g["items"]])})
            for g in c["groups"]:
                gid = "G:%s:%s" % (c["key"], g["name"])
                rows.append({
                    "id": gid, "level": 1, "parent": cid, "name": g["name"],
                    "count": "%d" % len(g["items"]), "kept": kept,
                    # saved data opens item by item, on purpose
                    "shut": saved and len(g["items"]) > 2,
                    "size": _fmt(g["size"]), "leaves": metas(g["items"])})
                for i in g["items"]:
                    loc = i["loc"]
                    if loc:
                        d["size_by"][(loc, i["path"])] = i["size"]
                    rows.append({
                        "id": "I:%s:%s" % (loc or "x", i["path"]),
                        "level": 2, "parent": gid, "name": i["name"],
                        "live": bool(i["live"]), "bytes": i["size"],
                        "kept": not loc, "saved": loc == LOC_KEEP,
                        "why": i.get("why", ""), "size": _fmt(i["size"]),
                        "leaves": [[loc, i["path"]]] if loc else []})
        return rows

    def _inside_sum(self):
        """One line under the list: what can go, and the smallest the disk
        can be (what the Linux needs, and the saved data)."""
        can = floor = 0
        for c, _g, i in self._inside_items():
            if i["loc"] and i["loc"] != LOC_KEEP and not i["live"]:
                can += i["size"]
            else:
                floor += i["size"]
        if not can and not floor:
            return ""
        return ("%s can be removed. Smallest it can be: about %s."
                % (_fmt(can), _fmt(floor)))

    def _disk_lists(self):
        """Both trees and the line under the second (rows first: it starts
        the sizes the confirm reads)."""
        return {"rows": self._disk_rows(), "inside": self._inside_rows(),
                "inside_sum": self._inside_sum()}

    def _inside_drop(self, deleted):
        """Take the *deleted* (location, path) items out of the inside list
        without a new scan."""
        d = self._disk
        out = []
        for c in d.get("inside") or []:
            for g in c["groups"]:
                g["items"] = [i for i in g["items"]
                              if (i["loc"], i["path"]) not in deleted]
                g["size"] = sum(i["size"] for i in g["items"])
            c["groups"] = [g for g in c["groups"] if g["items"]]
            c["size"] = sum(g["size"] for g in c["groups"])
            if c["groups"]:
                out.append(c)
        d["inside"] = out

    def _reclaim_text(self):
        d = self._disk
        low = "".join(_low_sentence(drive, free) + "\n"
                      for drive, free in d.get("low") or [])
        return low + self._reclaim_body()

    def _reclaim_body(self):
        d = self._disk
        if not d["wsl_ok"]:
            return ("WSL isn't available, so there's no virtual disk to "
                    "reclaim. (Cleaning the Windows temp folder "
                    "still applies.)")
        v = d["vhdx"] or {}
        if not v.get("path"):
            return ("Couldn't locate the WSL virtual disk, so reclaiming "
                    "isn't available — cleaning up staging "
                    "still works.")
        rows = d.get("disks") or []
        if rows:
            # PAD-1708: every disk of the app's, not only its Linux
            lines = []
            for r in rows:
                line = "%s: %s on %s" % (_disk_label(r), _fmt(r["size"]),
                                         r["drive"] or "Windows")
                if r.get("used") is not None:
                    line += ", %s in use" % _fmt(r["used"])
                    if r.get("back"):
                        line += ", about %s could come back" % _fmt(r["back"])
                lines.append(line)
            return ("The app's virtual disks on Windows:\n%s\nReclaim "
                    "compacts them all; it shuts WSL down and takes a few "
                    "minutes (longer the first time for a disk an older version "
                    "made), no Administrator needed. The app also "
                    "does it by itself, when you close it or leave the PC "
                    "alone (see Clean up automatically, at the top)."
                    % "\n".join(lines))
        extra = ""
        if v.get("reclaimable"):
            extra = "  About %s could be returned to Windows." % _fmt(
                v["reclaimable"])
        return ("The WSL virtual disk occupies %s on your Windows drive.%s\n"
                "Compacting shuts WSL down and takes a few minutes; no "
                "Administrator needed. The app also does it by itself, when "
                "you close it or leave the PC alone (see Clean up "
                "automatically, at the top)."
                % (_fmt(v.get("size")), extra))

    def _disk_apply_scan(self, my_id, data):
        d = self._disk
        if d is None or my_id != self._disk_scan_id:
            return
        d["wsl_ok"] = data.get("wsl_ok", False)
        d["wsl_msg"] = data.get("wsl_msg", "")
        d["usage"] = {LOC_WSL: data.get("wsl_usage"),
                      LOC_HOST: data.get("host_usage"),
                      LOC_EMU: data.get("emu_usage")}
        entries = []
        for e in data.get("wsl_entries", []) or []:
            # a game kept unpacked (PAD-2328) is meant to be there, like the
            # emulators' other games: not among the crashed runs' leftovers
            entries.append(dict(e, location=LOC_RIG if e.get("kind") == "game"
                                else LOC_WSL))
        for e in data.get("rig_entries", []) or []:
            entries.append(dict(e, location=LOC_RIG))
        for e in data.get("host_entries", []) or []:
            entries.append(dict(e, location=LOC_HOST))
        for e in data.get("emu_entries", []) or []:
            entries.append(dict(e, location=LOC_EMU))
        for e in data.get("hdv_entries", []) or []:
            entries.append(dict(e, location=LOC_HDV))
        d["entries"] = entries
        d["live"] = {(e["location"], e["path"]) for e in entries
                     if e.get("live")}
        d["vhdx"] = data.get("vhdx")
        d["disks"] = data.get("disks") or []
        d["low"] = data.get("low") or []
        d["place"] = data.get("place") or []
        d["inside"] = []
        if d["wsl_ok"] and data.get("inside"):
            try:
                from ..core import wsl_inside
                d["inside"] = wsl_inside.build(data["inside"], known=entries)
            except Exception:                           # noqa: BLE001
                log.exception("sorting what is inside the app's Linux")
        staging = [e for e in entries if e["location"] in (LOC_WSL, LOC_HOST)]
        rigs = [e for e in entries if e["location"] == LOC_RIG]
        cached = [e for e in entries if e["location"] == LOC_EMU]
        parts = []
        if staging:
            parts.append("%d staging item%s using %s" % (
                len(staging), "" if len(staging) == 1 else "s",
                _fmt(sum(e["size"] for e in staging))))
        if rigs:
            parts.append("%d emulator item%s using %s" % (
                len(rigs), "" if len(rigs) == 1 else "s",
                _fmt(sum(e["size"] for e in rigs))))
        if cached:
            parts.append("%d cached card%s using %s" % (
                len(cached), "" if len(cached) == 1 else "s",
                _fmt(sum(e["size"] for e in cached))))
        for e in entries:
            if e["location"] == LOC_HDV:
                parts.append("sharper videos using %s" % _fmt(e["size"]))
        if len(parts) > 1:
            parts = [", ".join(parts[:-1]), parts[-1]]
        status = ("Found " + " and ".join(parts) + ".") if parts else \
            "No leftover staging and no cached cards."
        self._disk_view(bars=self._bar_texts(),
                        reclaim_note=self._reclaim_text(),
                        move_where=self._move_where(),
                        disks=self._disk_table(), low=self._low_notes(),
                        **self._disk_lists())
        self._disk_busy(False, status)

    # ------------------------------------------------------------------
    # clean
    # ------------------------------------------------------------------
    @rpc
    def disk_clean(self, metas, label="selected"):
        """Clean selected / Clean all.  *metas*: [[location, path], ...];
        None = every entry."""
        d = self._disk
        if d is None or d["busy"]:
            return False
        if metas is None:
            metas = [[e["location"], e["path"]] for e in d["entries"]
                     if e["location"] != LOC_HDV]
            label = "all"
        seen, uniq = set(), []
        for loc, path in metas or []:
            if (loc, path) not in seen:
                seen.add((loc, path))
                uniq.append((loc, path))
        # the WSL disks tab's own items: only what its last scan offered
        live = set(d["live"])
        offered = set()
        for _c, _g, i in self._inside_items():
            if i["loc"]:
                offered.add((i["loc"], i["path"]))
                if i["live"]:
                    live.add((i["loc"], i["path"]))
        uniq = [m for m in uniq if m[0] not in (LOC_IN, LOC_KEEP)
                or m in offered]
        # an emulator whose game is running keeps its files
        busy = [m for m in uniq if m in live]
        uniq = [m for m in uniq if m not in live]
        if not uniq:
            if busy:
                _mb().showinfo(
                    "In use",
                    "Those files belong to an emulator whose game is "
                    "running. Stop the game on its Emulate tab first.")
            return False
        wsl_paths = [p for loc, p in uniq if loc == LOC_WSL]
        rig_paths = [p for loc, p in uniq if loc == LOC_RIG]
        host_paths = [p for loc, p in uniq if loc == LOC_HOST]
        emu_labels = [p for loc, p in uniq if loc == LOC_EMU]
        hdv_paths = [p for loc, p in uniq if loc == LOC_HDV]
        in_paths = [p for loc, p in uniq if loc == LOC_IN]
        keep_paths = [p for loc, p in uniq if loc == LOC_KEEP]
        staging_n = len(wsl_paths) + len(host_paths)
        staging_sz = sum(d["size_by"].get((loc, p), 0)
                         for loc, p in uniq if loc in (LOC_WSL, LOC_HOST))
        rig_sz = sum(d["size_by"].get((LOC_RIG, p), 0) for p in rig_paths)
        emu_sizes = {lb: d["size_by"].get((LOC_EMU, lb), 0)
                     for lb in emu_labels}
        emu_sz = sum(emu_sizes.values())
        lines = []
        if staging_n:
            lines.append("%d staging item%s (%s) — leftover intermediate "
                         "files only." % (staging_n,
                                          "" if staging_n == 1 else "s",
                                          _fmt(staging_sz)))
        if rig_paths:
            lines.append("%d emulator item%s in WSL (%s) — an unpacked game "
                         "is unpacked again on its next Start or build, an "
                         "emulator's Python is installed again when next needed."
                         % (len(rig_paths),
                            "" if len(rig_paths) == 1 else "s",
                            _fmt(rig_sz)))
        if in_paths:
            lines.append("Working files: %d (%s) — the app makes them again "
                         "when it needs them."
                         % (len(in_paths),
                            _fmt(sum(d["size_by"].get((LOC_IN, p), 0)
                                     for p in in_paths))))
        if keep_paths:
            lines.append("Saved data: %d (%s) — settings, high scores or "
                         "saves. These are NOT made again."
                         % (len(keep_paths),
                            _fmt(sum(d["size_by"].get((LOC_KEEP, p), 0)
                                     for p in keep_paths))))
        if busy:
            lines.append("Left alone: %d item%s of an emulator whose game is "
                         "running." % (len(busy),
                                       "" if len(busy) == 1 else "s"))
        if emu_labels:
            lines.append("%d cached emulator card%s (%s) — each one re-copies "
                         "the next time that card boots."
                         % (len(emu_labels),
                            "" if len(emu_labels) == 1 else "s",
                            _fmt(emu_sz)))
        if hdv_paths:
            lines.append("Sharper videos for the emulator (%s) — making them "
                         "again takes hours."
                         % _fmt(sum(d["size_by"].get((LOC_HDV, p), 0)
                                    for p in hdv_paths)))
        if not _mb().askyesno(
                "Delete staging",
                "Delete:\n\n  • " + "\n  • ".join(lines)
                + ("\n\nThe saved items you ticked are deleted for good. "
                   "Your extracted assets and built images are not touched."
                   if keep_paths else
                   "\n\nYour extracted assets, built images, saved settings "
                   "and high scores are not touched.")):
            return False
        deleted = set(uniq)
        self._disk_busy(True, "Deleting %s…" % label)
        helpers = _emu_helpers()

        def _worker():
            from ..core import host_temp, wsl_disk
            wsl_freed = host_freed = emu_freed = 0
            err = None
            try:
                if wsl_paths or rig_paths:
                    wsl_freed = wsl_disk.delete(wsl_paths + rig_paths)
                if in_paths or keep_paths:
                    from ..core import wsl_inside
                    wsl_freed += wsl_inside.delete(in_paths + keep_paths)
                if host_paths:
                    host_freed = host_temp.delete(host_paths)
                if emu_labels and helpers:
                    emu_freed = helpers[1](emu_labels, emu_sizes)
                if hdv_paths:
                    from ..core import hd_videos
                    if hd_videos.making():
                        raise RuntimeError(
                            "The sharper videos are being made right now. "
                            "Stop that on the Emulate tab first.")
                    host_freed += hd_videos.clear()
            except Exception as e:                      # noqa: BLE001
                err = str(e)
            self.ctx.loop.post(self._disk_after_clean, wsl_freed, host_freed,
                               emu_freed, deleted, err)

        threading.Thread(target=_worker, name="pad-shellx-diskclean",
                         daemon=True).start()
        return True

    @staticmethod
    def _adjust_usage(usage, freed):
        if not usage or not freed:
            return
        usage["used"] = max(0, usage["used"] - freed)
        usage["free"] = usage["free"] + freed
        usage["pct"] = (int(round(usage["used"] * 100 / usage["total"]))
                        if usage["total"] else 0)

    def _disk_after_clean(self, wsl_freed, host_freed, emu_freed, deleted,
                          err):
        d = self._disk
        if d is None:
            return
        if err:
            self._disk_busy(False, "")
            _mb().showerror("Delete failed", err)
            return
        d["entries"] = [e for e in d["entries"]
                        if (e["location"], e["path"]) not in deleted]
        self._inside_drop(deleted)
        self._adjust_usage(d["usage"][LOC_WSL], wsl_freed)
        self._adjust_usage(d["usage"][LOC_HOST], host_freed)
        self._adjust_usage(d["usage"][LOC_EMU], emu_freed)
        # PAD-739: space freed inside WSL stays inside the WSL disk file on
        # Windows until that file is compacted - a user who deleted 120 GB of
        # cached cards saw "Freed" and no change on his drive.  Cards cached
        # on the distro's own disk count towards what Reclaim gives back.
        from .emu_cache import on_distro_disk
        inside = wsl_freed + (emu_freed if on_distro_disk(
            d["usage"][LOC_EMU]) else 0)
        if d["vhdx"] and d["vhdx"].get("reclaimable") is not None:
            d["vhdx"]["reclaimable"] += inside
        self._disk_view(bars=self._bar_texts(),
                        reclaim_note=self._reclaim_text(),
                        **self._disk_lists())
        total = wsl_freed + host_freed + emu_freed
        # PAD-1600: a clean that freed more than the slack makes the
        # give-back due now (cards on their own disk count: it is one of the
        # disks given back), not at its next daily look
        try:
            space_keeper.owe_giveback(wsl_freed + emu_freed)
        except Exception:                               # noqa: BLE001
            pass
        if inside and inside >= total:
            msg = ("Freed %s inside WSL: it goes back to Windows by itself "
                   "once nothing is running, or now with Reclaim space to "
                   "Windows, under The app's Linux." % _fmt(total))
        elif inside:
            msg = ("Freed %s (%s inside WSL: that goes back to Windows by "
                   "itself once nothing is running, or now with Reclaim "
                   "space to Windows, under The app's Linux)." % (_fmt(total), _fmt(inside)))
        else:
            msg = "Freed %s." % _fmt(total)
        self._disk_busy(False, msg)

    # ------------------------------------------------------------------
    # reclaim (compact the .vhdx)
    # ------------------------------------------------------------------
    @rpc
    def disk_reclaim(self):
        d = self._disk
        if d is None or d["busy"]:
            return False
        if not _mb().askyesno(
                "Reclaim space to Windows",
                "This will shut down WSL and compact its virtual disk so freed "
                "space is returned to Windows.\n\n• Any other WSL work will be "
                "stopped, and the app holds WSL off until it is done.\n• It "
                "can take a few minutes.\n• Close Docker Desktop and any "
                "Linux terminal windows first: they start WSL again and keep "
                "its disk in use.\n\nMake sure no extract or build is "
                "running, then continue?"):
            return False
        self._disk_busy(True, "Reclaiming…")

        def _worker():
            from ..core import wsl_disk
            try:
                reclaimed = wsl_disk.reclaim(progress=self._disk_progress)
                self.ctx.loop.post(self._disk_after_reclaim, reclaimed, None)
            except Exception as e:                      # noqa: BLE001
                self.ctx.loop.post(self._disk_after_reclaim, 0, str(e))

        threading.Thread(target=_worker, name="pad-shellx-reclaim",
                         daemon=True).start()
        return True

    @rpc
    def disk_shrink(self):
        """PAD-1753, "reduce the PAD-Runtime back to its lowest size": remove
        everything in the app's Linux that the app can make again, then
        compact the disks.  Saved data and anything in use stay."""
        d = self._disk
        if d is None or d["busy"]:
            return False
        go, live_n, keep_sz, sys_sz = [], 0, 0, 0
        for c, _g, i in self._inside_items():
            if not i["loc"]:
                sys_sz += i["size"]
            elif i["loc"] == LOC_KEEP:
                keep_sz += i["size"]
            elif i["live"]:
                live_n += 1
            else:
                go.append(i)
        if not go:
            return self.disk_reclaim()
        lines = [
            "Deletes unpacked games, leftovers and working files: %d (%s). "
            "The app makes them again when it needs them, so a game's next "
            "Start is slower."
            % (len(go), _fmt(sum(i["size"] for i in go))),
            "Keeps your settings, high scores and saves (%s) and what the "
            "Linux itself needs (%s)." % (_fmt(keep_sz), _fmt(sys_sz))]
        if live_n:
            lines.append("Left alone, in use by a running game or job: %d."
                         % live_n)
        lines.append("Then shuts WSL down and compacts its disks, which "
                     "takes a few minutes. Close Docker Desktop and any "
                     "Linux terminal windows first.")
        if not _mb().askyesno(
                "Shrink to smallest",
                "Shrink the app's Linux to its smallest?\n\n  • "
                + "\n  • ".join(lines)
                + "\n\nMake sure no extract or build is running, then "
                  "continue?"):
            return False
        old = [i["path"] for i in go if i["loc"] in (LOC_WSL, LOC_RIG)]
        new = [i["path"] for i in go if i["loc"] == LOC_IN]
        self._disk_busy(True, "Deleting…")

        def _worker():
            from ..core import wsl_disk, wsl_inside
            freed = reclaimed = 0
            err = None
            try:
                if old:
                    freed += wsl_disk.delete(old)
                if new:
                    freed += wsl_inside.delete(new)
                self._disk_progress("Reclaiming…")
                reclaimed = wsl_disk.reclaim(progress=self._disk_progress)
            except Exception as e:                      # noqa: BLE001
                err = str(e)
            self.ctx.loop.post(self._disk_after_shrink, freed, reclaimed, err)

        threading.Thread(target=_worker, name="pad-shellx-shrink",
                         daemon=True).start()
        return True

    def _disk_after_shrink(self, freed, reclaimed, err):
        if self._disk is None:
            return
        if err:
            _mb().showerror("Shrink failed", err)
        else:
            _mb().showinfo(
                "Shrunk",
                "Removed %s from the app's Linux and returned %s to Windows."
                % (_fmt(freed), _fmt(reclaimed)))
        if self._disk is not None:
            self._disk["busy"] = False
            self.disk_refresh()

    def _disk_progress(self, msg):
        self.ctx.loop.post(lambda: self._disk_view(status=str(msg)))

    def _disk_after_reclaim(self, reclaimed, err):
        if self._disk is None:
            return
        if err:
            self._disk_busy(False, "")
            _mb().showerror("Reclaim failed", err)
            return
        _mb().showinfo(
            "Reclaimed",
            "Returned %s to Windows by compacting the WSL virtual disk."
            % _fmt(reclaimed))
        if self._disk is not None:
            self._disk["busy"] = False
            self.disk_refresh()

    # ------------------------------------------------------------------
    # resize (wsl --manage --resize)
    # ------------------------------------------------------------------
    @rpc
    def disk_resize_prepare(self):
        """Resize WSL disk…: the checks before the size prompt, and the
        prompt's numbers (or None when it cannot go ahead)."""
        from ..core import wsl_disk
        d = self._disk
        if d is None or d["busy"]:
            return None
        if not d["wsl_ok"]:
            _mb().showinfo("WSL not available",
                           "There's no WSL distro to resize.")
            return None
        ok, msg = wsl_disk.resize_supported()
        if not ok:
            _mb().showwarning("Resize not available", msg)
            return None
        u = d["usage"][LOC_WSL] or {}
        host_free = None
        try:
            host_free = wsl_disk.host_free_bytes()
        except Exception:                               # noqa: BLE001
            pass
        gib = 1024 ** 3
        total, used, free = u.get("total"), u.get("used"), u.get("free")
        cur_gib = int(round((total or 0) / gib)) or 1
        min_gib = max(1, int((used or 0) // gib) + 2)
        max_gib = None
        if total is not None and host_free is not None:
            max_gib = max(min_gib, int((total + host_free) // gib))
        info = "Current: %s max, %s used, %s free." % (
            _fmt(total), _fmt(used), _fmt(free))
        if host_free is not None:
            info += "\nWindows drive backing WSL has %s free." % _fmt(
                host_free)
        return {"cur": cur_gib, "min": min_gib, "max": max_gib,
                "info": info, "used": _fmt(used),
                "bounds": "Allowed: %d – %s GB." % (
                    min_gib, max_gib if max_gib is not None else "?")}

    @rpc
    def disk_resize(self, gib):
        d = self._disk
        if d is None or d["busy"]:
            return False
        new_bytes = int(gib) * 1024 ** 3
        if not _mb().askyesno(
                "Resize WSL disk",
                "Resize the WSL virtual disk to %s?\n\n• WSL will be shut down "
                "— close any running extract or build first.\n• It can take a "
                "few minutes.\n\nContinue?" % _fmt(new_bytes)):
            return False
        self._disk_busy(True, "Resizing…")

        def _worker():
            from ..core import wsl_disk
            try:
                usage = wsl_disk.resize_disk(new_bytes,
                                             progress=self._disk_progress)
                self.ctx.loop.post(self._disk_after_resize, usage, None)
            except Exception as e:                      # noqa: BLE001
                self.ctx.loop.post(self._disk_after_resize, None, str(e))

        threading.Thread(target=_worker, name="pad-shellx-resize",
                         daemon=True).start()
        return True

    def _disk_after_resize(self, usage, err):
        d = self._disk
        if d is None:
            return
        if err:
            self._disk_busy(False, "")
            _mb().showerror("Resize failed", err)
            return
        if usage:
            d["usage"][LOC_WSL] = usage
            self._disk_view(bars=self._bar_texts())
        _mb().showinfo("Resized", "WSL disk is now %s (%s free)." % (
            _fmt((usage or {}).get("total")),
            _fmt((usage or {}).get("free"))))
        if self._disk is not None:
            self._disk["busy"] = False
            self.disk_refresh()

    # ------------------------------------------------------------------
    # move to another drive (PAD-819)
    # ------------------------------------------------------------------
    def _move_where(self, paths=True):
        """Where each disk is now, a line apiece (and its file under it)."""
        from ..core import wsl_place
        d = self._disk
        if not d["wsl_ok"]:
            return ""
        return "\n".join(
            "%s  %s  (%s)%s" % (
                wsl_place.drive_of(i["path"]) or "?",
                i["label"][0].upper() + i["label"][1:], _fmt(i["size"]),
                "\n      " + i["path"] if paths else "")
            for i in d["place"])

    @rpc
    def disk_move_prepare(self):
        """Move to another drive…: the checks before the drive prompt, and
        the drives it offers (or None when it cannot go ahead)."""
        from ..core import wsl_place
        d = self._disk
        if d is None or d["busy"]:
            return None
        if not d["wsl_ok"] or not d["place"]:
            _mb().showinfo("WSL not available",
                           "There's no WSL disk to move.")
            return None
        ok, msg = wsl_place.move_supported()
        if not ok:
            _mb().showwarning("Move not available", msg)
            return None
        opts = []
        for dv in wsl_place.drives():
            _moving, _root, problem = wsl_place.plan(
                dv["letter"], d["place"], [dv])
            name = dv["letter"] + (" " + dv["label"] if dv["label"] else "")
            opts.append({
                "letter": dv["letter"],
                "text": "%s  —  %s free of %s" % (
                    name, _fmt(dv["free"]), _fmt(dv["total"])),
                "ok": not problem, "why": problem})
        if not any(o["ok"] for o in opts):
            _mb().showinfo(
                "No other drive",
                "There's no other drive WSL's disks (%s) can move to:\n\n%s"
                % (_fmt(sum(i["size"] for i in d["place"])),
                   "\n".join(o["why"] for o in opts)))
            return None
        pick = next((o["letter"] for o in opts if o["ok"]), None)
        # PAD-1756: the same lines as parts, so the page shows each disk's
        # name as words it translates (the drive and size stay as they are)
        rows = [{"drive": wsl_place.drive_of(i["path"]) or "?",
                 "label": _cap(i["label"]), "size": _fmt(i["size"])}
                for i in d["place"]]
        return {"drives": opts, "pick": pick, "rows": rows,
                "where": self._move_where(paths=False)}

    @rpc
    def disk_move(self, letter):
        from ..core import wsl_place
        d = self._disk
        if d is None or d["busy"]:
            return False
        moving, dest_root, problem = wsl_place.plan(letter, d["place"])
        if problem:
            _mb().showwarning("Can't move there", problem)
            return False
        size = sum(i["size"] for i in moving)
        # the card store stays off a hard disk (PAD-966): say so, and why
        kept = wsl_place.stays(letter, d["place"])
        stay = "".join(
            "\n• %s stays on %s: %s." % (
                i["label"], wsl_place.drive_of(i["path"]),
                wsl_place.SLOW_WHY % letter) for i in kept)
        # PAD-1756: a disk a line (its name, then where it goes), so the
        # page translates each name; names inside a sentence it cannot
        if not _mb().askyesno(
                "Move to another drive",
                "Move to %s (%s)?\n\n%s\n\n• WSL will be shut down, and "
                "the app holds it off until the move is done: close any "
                "running extract, build or emulator first.\n• Copying %s "
                "can take a while.\n• Close Docker Desktop and any Linux "
                "terminal windows first: they start WSL again and keep its "
                "disk in use.%s\n\nContinue?" % (
                    letter, _fmt(size), "\n".join(
                        "%s\n    %s  →  %s" % (
                            _cap(i["label"]), i["path"],
                            wsl_place.target_of(i, dest_root))
                        for i in moving), _fmt(size), stay)):
            return False
        self._disk_busy(True, "Moving…")
        place = list(d["place"])

        def _worker():
            try:
                done = wsl_place.move(letter, progress=self._disk_progress,
                                      all_items=place)
                self.ctx.loop.post(self._disk_after_move, letter, done, None)
            except Exception as e:                      # noqa: BLE001
                log.exception("moving WSL's disks to %s", letter)
                self.ctx.loop.post(self._disk_after_move, letter, [], str(e))

        threading.Thread(target=_worker, name="pad-shellx-move",
                         daemon=True).start()
        return True

    def _disk_after_move(self, letter, done, err):
        if self._disk is None:
            return
        if err:
            self._disk_busy(False, "")
            _mb().showerror("Move failed", err)
        else:
            _mb().showinfo(
                "Moved",
                "Moved to %s:\n\n%s\n\nThe app uses them there from now on."
                % (letter, "\n".join("%s\n    %s" % (_cap(lbl), path)
                                     for lbl, path in done)))
        if self._disk is not None:
            self._disk["busy"] = False
            self.disk_refresh()

    # ------------------------------------------------------------------
    @rpc
    def disk_close(self):
        """Close (or Esc): asks first while an operation runs; re-checks the
        gear badge afterwards.  Returns True when the window may close."""
        d = self._disk
        if d is not None and d["busy"]:
            if not _mb().askyesno(
                    "Operation in progress",
                    "A disk operation is still running. Close anyway?"):
                return False
        self._disk = None
        self._disk_scan_id += 1
        self.set(disk=None)
        self.start_disk_badge_check()
        return True
