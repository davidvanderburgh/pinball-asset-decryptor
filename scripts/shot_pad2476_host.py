"""The app's server for scripts/shot_pad2476.py: the real Port + build and Transfer mods on stand-in files. Questions are
answered Yes, nothing is converted or built, and a transfer waits before it copies until the film says go."""
import json
import os
import sys
import time

SPEC = json.load(open(sys.argv[1], encoding="utf-8"))
sys.path.insert(0, SPEC["repo"])
from pinball_decryptor import app as A  # noqa: E402
from pinball_decryptor.core import mod_transfer, registry  # noqa: E402
from pinball_decryptor.webui import host, window  # noqa: E402
from pinball_decryptor.webui.rpc import rpc  # noqa: E402

registry.load_plugins()
real_apply = mod_transfer.apply_transfer


def apply_transfer(*a, **k):
    end = time.time() + 120
    while os.path.exists(SPEC["hold"]) and time.time() < end:
        time.sleep(0.05)
    return real_apply(*a, **k)


class Build:
    """Stands in for the maker's build: the film is about what comes before it."""

    def __init__(self, out, done):
        self.out, self.done = out, done

    def run(self):
        with open(self.out, "wb") as f:
            f.write(b"built")
        self.done(True, "built")

    def cancel(self):
        pass


mod_transfer.apply_transfer = apply_transfer
A.messagebox.askyesno = lambda *a, **k: True
A.messagebox.showinfo = lambda *a, **k: None
for kind in ("audio", "video", "image"):
    setattr(A.App, "_stage_pending_" + kind, lambda self, *a, **k: (0, 0, []))
type(registry.get_manufacturer("jjp")).make_write_pipeline = \
    lambda self, raw, ws, out, log, phase, prog, done, **k: Build(out, done)


@rpc
def shot_fill(self, name, value):
    getattr(self, name).set(value)
    return True


window.WebWindow.shot_fill = shot_fill

if __name__ == "__main__":
    sys.exit(host.main(sys.argv[2:]))
