"""The Write tab's "Copy to USB stick" window (PAD-2365).  What goes where, the checks and the copy are
``core/usb_update.py``'s; this picks the stick, shows what it says and passes the buttons on."""

import os
import threading
import time

from ..core import usb_sticks, usb_update
from .tabs.base import rpc

TIP = "Copies the finished update to a USB stick, with the name the machine looks for, and checks the copy."
NOT_BUILT = "Build the update first. Then this copies it to a USB stick."
NO_STICK = "Plug in a USB stick"
PICK = "Pick a stick"


def when(stamp):
    """'today at 14:05' / 'on 2026-12-24 at 14:05'"""
    then, now = time.localtime(stamp), time.localtime()
    at = time.strftime("%H:%M", then)
    if then[:3] == now[:3]:
        return "today at " + at
    return "on %s at %s" % (time.strftime("%Y-%m-%d", then), at)


class UsbMixin:
    """Mixed into the Write tab.  ``usb_cap`` / ``usb_ready`` / ``usb_tip`` draw the button, ``usb_dlg`` the window."""

    _usb = None                 # {"plan", "sticks", "path"} while the window is open
    _usb_cancel = None          # the running copy's Event

    def _sync_usb(self):
        """The button: there for makers whose machines update from a stick, live once there is a build to copy."""
        mfr = self.mfr
        cap = bool(mfr is not None and mfr.capabilities.write and usb_update.offered(mfr))
        ready = False
        if cap:
            try:
                target = self._target_write_path()
                ready = bool(target) and os.path.isfile(target)
            except Exception:                              # noqa: BLE001
                ready = False
        self.set(usb_cap=cap, usb_ready=ready, usb_tip=TIP if ready else NOT_BUILT)

    # the window ------------------------------------------------------------
    @rpc
    def usb_open(self, source=""):
        """Open the window on the last build, or on *source*: a maker's own file My machines downloaded (PAD-2446)."""
        self._sync_usb()
        if self.window._is_running() or self._usb is not None:
            return False
        if source:
            if self.mfr is None or not os.path.isfile(source):
                return False
            # the same file as both: the maker's own, not a build
            plan = self.mfr.usb_update(source, source)
        else:
            if not self.get("usb_ready"):
                return False
            plan = self.mfr.usb_update(self._target_write_path(), self.write_upd_var.get().strip())
        own, source = bool(source), source or self._target_write_path()
        if plan is None:
            return False
        st = os.stat(source)
        self._usb = {"plan": plan, "sticks": [], "path": ""}
        self.set(usb_dlg={
            "file": source, "built": "%s, %s %s" % (
                usb_update.size_words(st.st_size), "downloaded" if own else "built", when(st.st_mtime)),
            "place": plan.place if not plan.why else "", "unpacks": plan.unpack is not None,
            "in_folder": bool(plan.folder), "picked": plan.picked, "steps": list(plan.steps), "sticks": [], "stick": "", "notes": [],
            "can": False, "phase": "pick", "pct": 0, "message": ""})
        self._usb_look()
        return True

    def _usb_say(self, **fields):
        dlg = self.get("usb_dlg")
        if dlg is not None and any(dlg.get(k) != v for k, v in fields.items()):
            self.set(usb_dlg=dict(dlg, **fields))

    def _usb_look(self):
        """The sticks plugged in now, and what the picked one's check says.  One stick alone is picked for you."""
        usb = self._usb
        if usb is None or self._usb_cancel is not None:
            return
        sticks = usb_sticks.list_sticks()
        paths = [s.path for s in sticks]
        if usb["path"] not in paths:
            usb["path"] = paths[0] if len(paths) == 1 else ""
        usb["sticks"] = sticks
        stick = next((s for s in sticks if s.path == usb["path"]), None)
        plan = usb["plan"]
        if stick is not None or plan.why:
            notes = usb_update.check(plan, stick)
        else:
            notes = []
        rows = [{"value": s.path, "label": s.label} for s in sticks]
        if stick is None:
            rows.insert(0, {"value": "", "label": PICK if sticks else NO_STICK})
        self._usb_say(sticks=rows, stick=usb["path"], notes=[{"kind": k, "text": t} for k, t in notes],
                      can=stick is not None and not any(k == "err" for k, _t in notes))

    @rpc(loop=False)
    def usb_refresh(self):
        """The window's two-second look at what is plugged in."""
        if (self.get("usb_dlg") or {}).get("phase") == "pick":
            self._usb_look()
        return True

    @rpc
    def usb_pick(self, path):
        if self._usb is None or self._usb_cancel is not None:
            return False
        self._usb["path"] = str(path or "")
        self._usb_say(phase="pick", message="")
        self._usb_look()
        return True

    @rpc
    def usb_again(self):
        """Back to the stick picker, for another stick or another try."""
        return self.usb_pick(self._usb["path"] if self._usb else "")

    @rpc
    def usb_close(self):
        if self._usb_cancel is not None:        # Cancel stops a copy; closing the window must not
            return False
        self._usb = None
        self.set(usb_dlg=None)
        return True

    # the copy --------------------------------------------------------------
    @rpc
    def usb_copy(self):
        if self._usb is None or self._usb_cancel is not None:
            return False
        self._usb_look()
        dlg = self.get("usb_dlg")
        if not dlg["can"] or dlg["phase"] == "done":
            return False
        plan = self._usb["plan"]
        stick = next(s for s in self._usb["sticks"] if s.path == self._usb["path"])
        self._usb_cancel = cancel = threading.Event()
        self._usb_say(phase="copy", pct=0, message="")
        self.log("Copying %s to %s as %s" % (plan.source, stick.label, plan.place))
        threading.Thread(target=self._usb_work, args=(plan, stick, cancel), daemon=True, name="pad-usb-copy").start()
        return True

    def _usb_work(self, plan, stick, cancel):
        last = [0.0]

        def progress(step, fraction):
            now = time.monotonic()
            if fraction >= 1.0 or now - last[0] > 0.2:
                last[0] = now
                self._usb_say(phase=step, pct=round(100 * fraction, 1))

        try:
            usb_update.copy(plan, stick, progress, cancel.is_set)
            phase, words = "done", "%s is on %s, and the copy is good." % (plan.place, stick.label)
        except usb_update.Canceled:
            phase, words = "pick", "Canceled. Nothing was left on the stick."
        except usb_update.Refused as e:
            phase, words = "failed", str(e)
        except Exception as e:                             # noqa: BLE001
            phase, words = "failed", "The copy stopped: %s" % e
        self.log("USB stick: " + words)
        self._usb_cancel = None
        self._usb_say(phase=phase, message=words, pct=100 if phase == "done" else 0)
        if phase == "pick":
            self._usb_look()

    @rpc(loop=False)
    def usb_cancel(self):
        if self._usb_cancel is None:
            return False
        self._usb_cancel.set()
        return True
