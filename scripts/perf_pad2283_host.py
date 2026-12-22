"""The app's server with helpers for scripts/perf_pad2283.py. Nothing here ships in the app."""
import os
import sys
import threading
import time

sys.path.insert(0, os.getcwd())
from pinball_decryptor.core import audio  # noqa: E402
from pinball_decryptor.webui import host, window  # noqa: E402
from pinball_decryptor.webui.rpc import rpc  # noqa: E402

PROBE_S = float(os.environ.get("PERF_PROBE_S", "0.02"))
_real = audio.detect_audio_info


def _probe(path, *a, **kw):
    time.sleep(PROBE_S)             # a sound that takes ffprobe a moment, at the same pace in every run
    return _real(path, *a, **kw)


audio.detect_audio_info = _probe


@rpc
def perf_held(self):
    bus = self.ctx.bus
    with bus._lock:
        return {"bytes": sum(len(t) for _s, t in bus._events), "events": len(bus._events), "last": bus.last_seq}


@rpc
def perf_refresh(self, times):
    """The sound list emptied and sent again, *times* times."""
    svc = self.service("audio")
    rows = svc.get("rows")
    for _ in range(times):
        svc.set(rows=[])
        svc.set(rows=rows)
        time.sleep(0.02)
    return len(rows)


@rpc
def perf_progress(self, secs, per_sec=40):
    """What a running job says in the footer, for *secs* seconds."""
    def run():
        end = time.monotonic() + secs
        n = 0
        while time.monotonic() < end:
            n += 1
            self.set_progress(n % 1000, 1000, "Reading sound %d" % n)
            self.set_status("Reading sound %d" % n)
            time.sleep(1.0 / per_sec)
        self.set_status("Last sound read at %.3f" % time.time())
    threading.Thread(target=run, daemon=True).start()
    return True


for f in (perf_held, perf_refresh, perf_progress):
    setattr(window.WebWindow, f.__name__, f)

if __name__ == "__main__":
    sys.exit(host.main())
