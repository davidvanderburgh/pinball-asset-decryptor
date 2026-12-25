"""Which JJP rig this process works on, and that rig's own files (PAD-2071).

Rig 0 is the rig as it always was. Rigs 1 and up are slots (PAD_SLOT=N): each
has its own jail, switch block, device tables and logs, the same values
padpath.sh exports. A tool run from a shell that sourced padpath.sh reads them
from the environment; one run bare with only PAD_SLOT set works them out here.
"""
import os
import re


def slot():
    digits = re.sub(r"\D", "", os.environ.get("PAD_SLOT", "") or "")
    return int(digits) if digits else 0


def _slot_dir():
    return "/var/tmp/jjp_slot%d" % slot()


def log_dir():
    if os.environ.get("JJP_LOG_DIR"):
        return os.environ["JJP_LOG_DIR"]
    return _slot_dir() if slot() else "/var/tmp"


def shm_name():
    if os.environ.get("JJP_SHM_NAME"):
        return os.environ["JJP_SHM_NAME"]
    return "/jjp_switches_%d" % slot() if slot() else "/jjp_switches"


def devices_json():
    if os.environ.get("JJP_DEVICES_JSON"):
        return os.environ["JJP_DEVICES_JSON"]
    return (_slot_dir() if slot() else "/var/tmp") + "/jjp_devices.json"


def saved_devices_json(title):
    """TITLE's own dump, kept from its last run on any slot (PAD-2518): devices_json() is
    whichever title ran last."""
    return "%s/jjp_devices.%s.json" % (os.environ.get("JJP_SAVED_DUMPS_DIR") or "/var/tmp", title)


def jail():
    if os.environ.get("JJP_JAIL"):
        return os.environ["JJP_JAIL"]
    return _slot_dir() + "/run" if slot() else "/var/tmp/jjp_run"


def pid_file():
    return os.environ.get("JJP_PID_FILE") or log_dir() + "/jjp_game.pid"
