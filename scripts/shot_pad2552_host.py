"""The app's server for scripts/shot_pad2552.py: the real server for the machines on this computer only, and a stand-in
for ntfy, so no notice leaves this computer."""
import json
import os
import sys

SPEC = json.loads(os.environ["PAD2552"])
sys.path.insert(0, SPEC["repo"])
from pinball_decryptor.core import machine_scan, phone_firewall  # noqa: E402
from pinball_decryptor.webui import host, phone_host  # noqa: E402

phone_host.PhoneHost.port, phone_host.PhoneHost.bind = 0, "127.0.0.1"
machine_scan.local_addresses = lambda: ["192.168.1.20"]
phone_firewall.check = lambda *a: ("", False)
try:
    from pinball_decryptor.core import phone_alerts
except ImportError:                                         # the app before the ticket
    pass
else:
    phone_alerts.post = lambda *a, **k: None
    # the topic in the pictures is a made-up one
    phone_alerts.new_topic = lambda: "pad-demo-demo-demo-demo"

if __name__ == "__main__":
    sys.exit(host.main(sys.argv[1:]))
