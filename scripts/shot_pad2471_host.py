"""The app's server for scripts/shot_pad2471_motion.py: lets a film put a tab in any state. Nothing here ships in the app."""
import os
import sys

sys.path.insert(0, os.getcwd())
from pinball_decryptor.webui import host, window  # noqa: E402
from pinball_decryptor.webui.rpc import rpc  # noqa: E402


@rpc
def shot_state(self, ns, values):
    next(t for t in self.tabs if getattr(t, "ns", "") == ns).set(**values)
    return True


window.WebWindow.shot_state = shot_state

if __name__ == "__main__":
    sys.exit(host.main())
