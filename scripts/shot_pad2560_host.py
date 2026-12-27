"""The app's server for scripts/shot_pad2560_motion.py: reading a logs zip takes a moment (as a machine's games do), and the
made-up game's switches have names.  Nothing here ships in the app."""
import sys
import time

import shot_pad2471_host  # noqa: F401 - shot_state
from pinball_decryptor.core import machine_check, machine_health
from pinball_decryptor.webui import host
from tests.test_machine_check import NAMES

_read = machine_check.evidence_from_zip


def slow_read(path, names_for=None):
    time.sleep(1.5)
    return _read(path, names_for)


machine_check.evidence_from_zip = slow_read
machine_health.names_for_title = lambda title, runs=None: NAMES
machine_health.rig_runs = lambda: []

if __name__ == "__main__":
    sys.exit(host.main())
