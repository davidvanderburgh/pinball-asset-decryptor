"""The app's server for scripts/shot_pad2720_motion.py: questions answer themselves, and what a real Find voices run
published is kept with its times, so a film can show it again at its own speed.  Nothing here ships in the app."""
import os
import sys
import time

sys.path.insert(0, os.environ.get("PAD_SHOT_REPO") or os.getcwd())
from pinball_decryptor.webui import compat, host, window  # noqa: E402
from pinball_decryptor.webui.rpc import rpc  # noqa: E402
from pinball_decryptor.webui.voices import VoicesMixin  # noqa: E402

compat.messagebox.askyesno = lambda *a, **k: True
for _kind in ("showinfo", "showwarning", "showerror"):          # nobody is there to close it: say it and go on
    if not os.environ.get("PAD_SHOT_DIALOGS"):
        setattr(compat.messagebox, _kind, lambda *a, **k: print("the app says:", *a, file=sys.stderr, flush=True))
compat.simpledialog.askstring = lambda *a, **k: os.environ.get("PAD_SHOT_NAME", "Radio reporter")
TAPE = []
held = [False]
_show, _index = VoicesMixin._vg_show, VoicesMixin._vg_index


def _tab(self):
    return next(t for t in self.tabs if getattr(t, "ns", "") == "audio")


def _vg_show(self):
    if held[0]:
        return
    _show(self)
    TAPE.append((time.monotonic(), self.get("voices")))


VoicesMixin._vg_show = _vg_show


@rpc
def shot_tape(self):
    """``[[seconds, voices], ...]`` since the last look."""
    out = [[t - TAPE[0][0], v] for t, v in TAPE]
    TAPE.clear()
    return out


@rpc
def shot_put(self, hold, values):
    """Show *values* on the Audio tab; while *hold* is on, the app itself doesn't change its voices."""
    held[0] = bool(hold)
    _tab(self).set(**values)
    return True


for fn in (shot_tape, shot_put):
    setattr(window.WebWindow, fn.__name__, fn)

if __name__ == "__main__":
    sys.exit(host.main())
