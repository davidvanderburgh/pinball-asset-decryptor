"""The app's server for scripts/shot_pad2559_motion.py: Machine health shows what the film puts there; no machine is asked.
Nothing here ships in the app."""
import sys

import shot_pad2475_host  # noqa: F401 - shot_state, shot_hold
from pinball_decryptor.webui import host
from pinball_decryptor.webui.tabs.network import NetworkTab

NetworkTab._health_start = lambda self, target, runs: None

if __name__ == "__main__":
    sys.exit(host.main())
