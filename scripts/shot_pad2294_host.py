"""The app's server with helpers for scripts/shot_pad2294.py: raise a toast, a piece of work that takes a moment and ends
well or badly, and the Network page's Check connection run without a machine. Nothing here ships in the app."""
import os
import sys
import time

sys.path.insert(0, os.getcwd())
from pinball_decryptor.webui import host, window  # noqa: E402
from pinball_decryptor.webui.rpc import rpc  # noqa: E402
from pinball_decryptor.webui.tabs.network import NetworkTab  # noqa: E402


@rpc
def shot_toast(self, text, level="info", ms=6000):
    return self.toast(text, level, ms)


@rpc
def shot_work(self, good=True, secs=0.4):
    time.sleep(secs)
    return bool(good)


@rpc
def shot_check(self, stage):
    net = next(t for t in self.tabs if getattr(t, "ns", "") == "network")
    if stage == "ready":
        net.set(address="192.0.2.10", machine_game="Godzilla", check="", check_kind="", checking=False)
    else:
        net.set(checking=False, check="Connected: the machine runs Godzilla, and lets this computer in."
                if stage == "ok" else "Could not reach the machine.", check_kind=stage)
    return True


@rpc
def check_connection(self):
    self.set(checking=True, check="Connecting...", check_kind="")
    return True


NetworkTab.check_connection = check_connection
window.WebWindow.shot_check = shot_check
window.WebWindow.shot_toast = shot_toast
window.WebWindow.shot_work = shot_work

if __name__ == "__main__":
    sys.exit(host.main())
