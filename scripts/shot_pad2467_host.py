"""The app's server for scripts/shot_pad2467.py: the real phone page on this computer only, on a port of its own."""
import json
import os
import sys

SPEC = json.loads(os.environ["PAD2467"])
sys.path.insert(0, SPEC["repo"])
from pinball_decryptor.core import machine_scan, phone_firewall  # noqa: E402
from pinball_decryptor.webui import host, phone_host  # noqa: E402

phone_host.PhoneHost.port, phone_host.PhoneHost.bind = 0, "127.0.0.1"
machine_scan.local_addresses = lambda: ["192.168.1.20"]
phone_firewall.check = lambda *a: ("", False)

if __name__ == "__main__":
    sys.exit(host.main(sys.argv[1:]))
