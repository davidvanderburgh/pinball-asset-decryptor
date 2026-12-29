"""The app's server for scripts/shot_pad2655.py: the real phone page on this computer only, made-up games and photos."""
import json
import os
import sys

SPEC = json.loads(os.environ["PAD2655"])
sys.path.insert(0, SPEC["repo"])
from pinball_decryptor.core import champion_photos, machine_history, machine_scan, phone_firewall  # noqa: E402
from pinball_decryptor.webui import host, phone_host  # noqa: E402

phone_host.PhoneHost.port, phone_host.PhoneHost.bind = 0, "127.0.0.1"
phone_host.photos_path = lambda: SPEC["photos"]
machine_history.root = lambda: SPEC["history"]
machine_scan.local_addresses = lambda: ["192.168.1.20"]
phone_firewall.check = lambda *a: ("", False)

if __name__ == "__main__":
    if not os.path.isdir(SPEC["photos"]):
        store = champion_photos.Store(SPEC["photos"])
        for path, initials, name, score in SPEC["faces"]:
            with open(path, "rb") as f:
                store.add(f.read(), "Godzilla LE", initials, score, name)
    sys.exit(host.main(sys.argv[1:]))
