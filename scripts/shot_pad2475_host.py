"""The app's server for scripts/shot_pad2475_motion.py: a film puts My machines in any state and nothing overwrites it.
Nothing here ships in the app."""
import sys

import shot_pad2471_host  # noqa: F401 - shot_state
from pinball_decryptor.webui import host, window
from pinball_decryptor.webui.rpc import rpc


@rpc
def shot_hold(self):
    """What the app itself would publish about the machines is dropped from here on."""
    tab = next(t for t in self.tabs if getattr(t, "ns", "") == "shellx")
    for name in ("_machines_set", "_survey_set", "_netlook_set"):
        setattr(tab, name, lambda *a, **k: None)
    return True


window.WebWindow.shot_hold = shot_hold

if __name__ == "__main__":
    sys.exit(host.main())
