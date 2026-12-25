"""The app's server for scripts/shot_pad2474_motion.py: a film sets a tab's state and the Spike 1 grid's lamps. Nothing here ships."""
import os
import sys

sys.path.insert(0, os.getcwd())
from pinball_decryptor.webui import host, window  # noqa: E402
from pinball_decryptor.webui.rpc import rpc  # noqa: E402
from pinball_decryptor.webui.tabs import emulate_spike1 as e1  # noqa: E402

LIVE = {}


@rpc
def shot_state(self, ns, values):
    next(t for t in self.tabs if getattr(t, "ns", "") == ns).set(**values)
    return True


@rpc
def shot_live(self, values):
    LIVE.clear()
    LIVE.update(values)
    return True


@rpc
def view_state(self):
    return dict(LIVE)


window.WebWindow.shot_state = shot_state
window.WebWindow.shot_live = shot_live
next(c for c in vars(e1).values() if isinstance(c, type) and "view_state" in vars(c)).view_state = view_state

if __name__ == "__main__":
    sys.exit(host.main())
