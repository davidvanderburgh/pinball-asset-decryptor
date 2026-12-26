"""The app's server for scripts/shot_pad2473_motion.py: its phone server on this computer only, on a free port."""
import os
import sys

sys.path.insert(0, os.getcwd())
from pinball_decryptor.core import machine_scan, phone_firewall  # noqa: E402
from pinball_decryptor.webui import host, phone_host  # noqa: E402

phone_host.PhoneHost.port, phone_host.PhoneHost.bind = 0, "127.0.0.1"
phone_firewall.check = lambda *a: ("closed", True)
machine_scan.local_addresses = lambda: ["127.0.0.1"]

if __name__ == "__main__":
    sys.exit(host.main())
