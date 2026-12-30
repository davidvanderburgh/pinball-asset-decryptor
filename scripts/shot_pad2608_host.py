"""The app's server for scripts/shot_pad2608.py: the real one, with its page for other screens on a free port of this
computer only."""
import os
import sys

sys.path.insert(0, os.environ["PAD2608_REPO"])
from pinball_decryptor.core import machine_scan, phone_firewall  # noqa: E402
from pinball_decryptor.webui import host, live_host, phone_host  # noqa: E402

phone_host.PhoneHost.port, phone_host.PhoneHost.bind = 0, "127.0.0.1"
machine_scan.local_addresses = lambda: ["192.168.1.20"]
phone_firewall.check = lambda *a: ("", False)
live_host.DOES["clear"] = lambda self: self.records.clear()             # the app asks first; nobody is there to answer
live_host.compat.messagebox.askyesno = lambda *a, **k: True               # PAD-2718 takes trophies back
if os.environ.get("PAD_SHOT_PICK"):              # PAD-2669: the file this one names is what the picker answers
    def _picked(**_opts):
        with open(os.environ["PAD_SHOT_PICK"], encoding="utf-8") as f:
            return f.read()
    live_host.compat.filedialog.askopenfilename = _picked

if __name__ == "__main__":
    sys.exit(host.main())
