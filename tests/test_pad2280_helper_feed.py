"""PAD-2280: an Extract straight from the card reader runs in the elevated
helper; what its feed learns reaches the app's, and a Play goes back."""
import os
import threading
import time

import pytest

from pinball_decryptor.core import elevated_flash as ef
from pinball_decryptor.core import elevated_pipeline as ep
from pinball_decryptor.core.extract_feed import (MARKER, ExtractFeed,
                                                 active_feed)
from tests.test_pad2232_direct_ssd_helper import _Calls, _PlainRun

FAKE = r'''
import os, time
class Pipe:
    def __init__(self, out, ok, log, phase, progress, done):
        self.out, self.ok, self.done = out, ok, done
    def set_feed(self, feed):
        self.feed = feed
    def cancel(self):
        pass
    def run(self):
        f = self.feed
        f.begin()
        f.expect("audio", [("a/%d.wav" % i, 1.5, 9) for i in range(4)])
        os.makedirs(os.path.join(self.out, "a"), exist_ok=True)
        end = time.time() + 20
        todo = {"a/%d.wav" % i: i for i in range(4)}
        first = None
        while first is None and time.time() < end:
            first = f.next_wanted(todo)
            time.sleep(0.02)
        for rel in [first] + [r for r in todo if r != first]:
            if rel == "a/3.wav":
                f.failed(rel)
                continue
            with open(os.path.join(self.out, rel), "w") as out:
                out.write(rel)
            f.landed(rel, final=True)
            f.settle()
        if self.ok:
            from pinball_decryptor.core.checksums import generate_checksums
            generate_checksums(self.out)
        self.done(self.ok, "end")
class FakeMaker:
    key = "fake"
    def make_direct_ssd_extract_pipeline(self, *a, **kw):
        return Pipe(*a, **kw)
'''
BOOT = r'''
import sys
sys.path.insert(0, sys.argv[1])
from pinball_decryptor.core import registry
registry.load_plugins = lambda: None
registry.get_manufacturer = lambda key: FakeMaker()
from pinball_decryptor.core.elevated_flash import run_helper_main
sys.exit(run_helper_main(["--flash-helper", sys.argv[2]]))
'''


@pytest.mark.parametrize("ok", [True, False])
def test_the_helpers_files_show_in_the_app_and_play_goes_back(
        tmp_path, monkeypatch, ok):
    boot = tmp_path / "boot.py"
    boot.write_text(FAKE + BOOT, encoding="utf-8")
    monkeypatch.setattr(ef, "_spawn_elevated_helper",
                        lambda ipc: _PlainRun(boot, ipc))
    monkeypatch.setattr(ep, "needs_elevated_job", lambda: True)
    ns = {}
    exec(FAKE, ns)
    out = str(tmp_path / "out")
    landed, calls = [], _Calls()
    feed = ExtractFeed(out, listener=lambda f, fresh: None)
    land = feed._land

    def note(row, *a):
        landed.append(row.rel)
        land(row, *a)
    feed._land = note

    def fin(good, summary=""):
        feed.finish(good)
        calls.fin(good, summary)
    pipe = ep.make_pipeline(ns["FakeMaker"](),
                            "make_direct_ssd_extract_pipeline", (out, ok), {},
                            calls.log, calls.phase, calls.prog, fin)
    pipe.set_feed(feed)
    t = threading.Thread(target=pipe.run)
    t.start()
    end = time.time() + 20
    while not feed.rows("audio") and time.time() < end:
        time.sleep(0.02)
    assert feed.open_kinds() == ["audio"], (calls.logs, calls.done)
    assert active_feed(out) is feed
    assert len(feed.rows("audio")) == 4
    assert feed.want("a/2.wav")
    t.join(30)
    assert calls.done == [(ok, "end")], calls.logs
    assert landed == ["a/2.wav", "a/0.wav", "a/1.wav"]
    row = feed.row("a/2.wav")
    st = os.stat(os.path.join(out, "a", "2.wav"))
    assert row.stat == (st.st_size, st.st_mtime_ns) and row.final
    assert feed.row("a/3.wav").failed
    assert active_feed(out) is None
    # the helper looked after the folder: marked only when the run failed
    assert os.path.isfile(os.path.join(out, MARKER)) is (not ok)
