"""PAD-2605: "Test this card", from the made-up card up to the Flash dialog.  Nothing here touches a real card."""
import json
import os
import threading

import pytest

from pinball_decryptor.core import card_test as ct
from pinball_decryptor.core import elevated_flash as ef
from pinball_decryptor.core import rawdevice as rd
from pinball_decryptor.core import registry
from tests.test_flash_keep_data import _open
from tests.test_webui_write import recorder, wait_for
from tests.webui_harness import web_app

MB = 1 << 20
SEC = 512
SOLID = 4 * MB


class Card:
    """A card in a reader: a store of sectors, and how it misbehaves."""

    def __init__(self, claimed=64 * MB, real=None, past="wrap", cache=0, bad=(), garble=(), rate=None,
                 write_error=None, read_error=None):
        self.claimed, self.real = claimed, real or claimed
        self.past, self.cache, self.bad, self.garble, self.rate = past, cache, bad, garble, rate
        self.write_error, self.read_error = write_error, read_error
        self.store, self.recent = {}, []
        self.now, self.writes, self.gone, self.on_write = 0.0, 0, False, None

    def clock(self):
        return self.now

    def _hit(self, spots, pos):
        return any(a <= pos < a + SEC for a in spots)

    def write(self, pos, data):
        if self.gone:
            raise OSError(5, "no such device")
        self.writes += 1
        if self.on_write:
            self.on_write(self)
        if self.rate:
            self.now += len(data) / self.rate
        for i in range(0, len(data), SEC):
            at, buf = pos + i, bytes(data[i:i + SEC])
            if self.write_error and self.write_error(at):
                raise OSError(5, "input/output error")
            if self.cache:
                self.recent.append((at, buf))
                self.recent = self.recent[-self.cache // SEC:]
            if at >= self.real:
                if self.past == "error":
                    raise OSError(5, "input/output error")
                if self.past != "wrap":
                    continue
                at %= self.real
            self.store[at] = bytes([buf[0] ^ 1]) + buf[1:] if self._hit(self.garble, at) else buf

    def read(self, pos, n):
        if self.gone:
            raise OSError(5, "no such device")
        if self.rate:
            self.now += n / self.rate
        out, recent = [], dict(self.recent)
        for at in range(pos, pos + n, SEC):
            if self.read_error and self.read_error(at):
                raise OSError(5, "input/output error")
            if at in recent:
                out.append(recent[at])
                continue
            if at >= self.real:
                if self.past == "junk":
                    out.append(b"\xff" * SEC)
                    continue
                if self.past == "wrap":
                    at %= self.real
            out.append(bytes(SEC) if self._hit(self.bad, at) else self.store.get(at, bytes(SEC)))
        return b"".join(out)


class _Io:
    def __init__(self, card, writable):
        self.card, self.writable, self.pos = card, writable, 0

    def seek(self, pos):
        self.pos = pos

    def read(self, n):
        assert self.pos % SEC == n % SEC == 0
        n = min(n, self.card.claimed - self.pos)
        data = self.card.read(self.pos, n)
        self.pos += n
        return data

    def write(self, data):
        assert self.writable and self.pos + len(data) <= self.card.claimed
        self.card.write(self.pos, bytes(data))
        self.pos += len(data)
        return len(data)

    def size(self):
        return self.card.claimed

    def fsync(self):
        pass

    def fileno(self):
        return -1

    def close(self):
        pass


@pytest.fixture
def run(monkeypatch):
    def _run(card, **k):
        monkeypatch.setattr(rd, "_open_backend", lambda path, writable: _Io(card, writable))
        monkeypatch.setattr(rd, "system_disk_refusal", lambda path: "")
        return ct.test_card("made-up card", solid=SOLID, clock=card.clock, **k)
    return _run


def test_a_good_card_passes_with_its_size_and_speed(run):
    card, log, ticks = Card(rate=62e6), [], []
    res = run(card, log=lambda t, lv="info": log.append((t, lv)), progress=lambda *a: ticks.append(a))
    assert (res["verdict"], res["claimed"], res["real"], res["blank"]) == ("good", 64 * MB, None, True)
    assert res["write_mb_s"] == pytest.approx(62, rel=0.02)
    assert log[-1] == ("This card is good. It holds 67.1 MB, as it says, and writes at 62 MB/s.", "success")
    assert ticks[-1][0] == ticks[-1][1] and [t[0] for t in ticks] == sorted(t[0] for t in ticks)


def test_a_card_from_a_real_brand_reads_as_printed():
    res = {"verdict": "good", "claimed": 31914983424, "real": None, "write_mb_s": 61.7}
    assert ct.result_text(res) == "This card is good. It holds 31.9 GB, as it says, and writes at 62 MB/s."
    fake = {"verdict": "fake", "claimed": 128043712512, "real": 7861174272}
    assert ct.result_text(fake, "SD card") == ("Don't use this SD card. It says it holds 128 GB but really holds "
                                               "about 7.9 GB.")


@pytest.mark.parametrize("real", [16 * MB, 32 * MB, 16 * MB + 7 * 4096, 21 * MB + SEC * 3, 2 * MB, 5 * MB + SEC,
                                  63 * MB + 9 * SEC])
def test_a_card_that_wraps_is_caught_whatever_its_real_size(run, real):
    res = run(Card(real=real))
    assert (res["verdict"], res["real"], res["claimed"]) == ("fake", real, 64 * MB)


def test_marks_alone_would_have_missed_an_odd_size(run):
    """Why the solid run is there, and last: with an odd size, marks do not land on each other."""
    size, real = 64 * MB, 21 * MB + SEC * 3
    marks, _step, _solid = ct._plan(size, SOLID)
    assert len({m % real for m in marks}) == len(marks)


@pytest.mark.parametrize("past", ["zeros", "junk", "error"])
def test_a_card_that_loses_what_is_past_its_end(run, past):
    res = run(Card(real=20 * MB + 5 * SEC, past=past))
    assert res["verdict"] == "fake" and abs(res["real"] - 20 * MB) <= 1 * MB


def test_a_small_memory_in_the_card_does_not_hide_it(run):
    for past in ("wrap", "zeros"):
        res = run(Card(real=20 * MB, past=past, cache=2 * MB))
        assert res["verdict"] == "fake"


@pytest.mark.parametrize("flaw", [
    dict(bad=[10 * MB]), dict(garble=[10 * MB]), dict(bad=[3 * MB + 8192]), dict(garble=[SEC]),
    dict(read_error=lambda at: at == 2 * MB), dict(read_error=lambda at: at == 30 * MB),
    dict(write_error=lambda at: at == 30 * MB), dict(write_error=lambda at: at == 2 * MB + 4096 * 40),
    dict(bad=[64 * MB - 4096])])
def test_a_faulty_spot_is_a_bad_card_not_a_false_size(run, flaw):
    res = run(Card(**flaw))
    assert (res["verdict"], res["real"]) == ("bad", None)
    assert ct.result_text(res) == "Don't use this card. It did not keep what was written to it."


def test_a_slow_card_holds_but_says_so(run):
    res = run(Card(rate=6.2e6))
    assert res["verdict"] == "slow"
    assert "it is slow: it writes at 6.2 MB/s" in ct.result_text(res)


def test_a_crawling_card_is_not_held_for_the_whole_run(run, monkeypatch):
    monkeypatch.setattr("tests.test_pad2605_card_test.SOLID", 24 * MB)
    card, ticks = Card(rate=100e3), []
    res = run(card, progress=lambda *a: ticks.append(a))
    assert res["verdict"] == "slow"
    assert card.now < 1.5 * 24 * MB / 100e3 and ticks[-1][0] == ticks[-1][1]


def test_a_locked_card_says_so_and_is_left_alone(run):
    card = Card(write_error=lambda at: True)
    with pytest.raises(rd.FlashError, match="lock switch"):
        run(card)
    assert card.writes == 1 and not card.store


@pytest.mark.parametrize("after", [40, 65])          # among the marks, and in the solid run
def test_a_card_pulled_out_is_not_called_bad(run, after):
    def _pull(card):
        card.gone = card.gone or card.writes > after
    card = Card()
    card.on_write = _pull
    with pytest.raises(rd.FlashError, match="stopped answering"):
        run(card)


def test_stopping_leaves_it_blank(run):
    card = Card()
    card.store = {0: b"old" + bytes(SEC - 3), 64 * MB - SEC: b"old" + bytes(SEC - 3)}
    with pytest.raises(rd.FlashCancelled, match="is gone"):
        run(card, cancel=lambda: card.writes > 40)
    assert not any(any(v) for at, v in card.store.items() if at < MB or at >= 63 * MB)


def test_stopped_before_the_first_write_touches_nothing(run):
    card = Card()
    with pytest.raises(rd.FlashCancelled, match="before anything was written"):
        run(card, cancel=lambda: True)
    assert not card.writes


def test_afterwards_it_reads_as_blank(run):
    card = Card()
    assert run(card)["blank"] is True
    assert not any(card.read(0, MB)) and not any(card.read(63 * MB, MB))


def test_the_computers_own_disk_is_refused_before_any_write(monkeypatch):
    card = Card()
    monkeypatch.setattr(rd, "_open_backend", lambda path, writable: _Io(card, writable))
    monkeypatch.setattr(rd, "system_disk_refusal", lambda path: "That is this computer's own disk.")
    for test in (ct.test_card, ef.test_card_with_privileges):
        with pytest.raises(rd.FlashError, match="own disk"):
            test("made-up card")
    assert not card.writes


def test_the_next_flash_writes_all_of_it_again(tmp_path, monkeypatch):
    """The app remembers what it last wrote to a card and skips it; the test takes that away."""
    monkeypatch.setattr(rd, "_card_record_path", lambda: str(tmp_path / "records.json"))
    monkeypatch.setattr(rd, "_is_card", lambda p: True)
    image, card = tmp_path / "image.raw", tmp_path / "card.raw"
    image.write_bytes(os.urandom(6 * MB))
    card.write_bytes(bytes(8 * MB))
    rd.flash_image_to_device(str(image), str(card), eject=False)
    with rd.RawDeviceFile(str(card)) as dev:
        assert rd.CardRecord.for_card(dev) is not None
    assert ct.test_card(str(card), solid=SOLID)["verdict"] in ("good", "slow")
    assert rd._load_card_records() == []
    rd.flash_image_to_device(str(image), str(card), eject=False)
    assert card.read_bytes()[:6 * MB] == image.read_bytes()


# ---- the elevated helper ---------------------------------------------------

def _job(tmp_path, device):
    ipc = tmp_path / "ipc"
    ipc.mkdir()
    (ipc / "job.json").write_text(json.dumps({"mode": "test", "device": device}), encoding="utf-8")
    return ipc


class _Child:
    """The elevated child, run in a thread."""
    declined, exit_code, stderr = False, 0, ""

    def __init__(self, ipc, dies=False):
        self._t = threading.Thread(target=lambda: None if dies else ef.run_helper_main(["--flash-helper", ipc]))
        self._t.start()

    def poll(self):
        return None if self._t.is_alive() else 0


def _elevated(monkeypatch, spawn):
    monkeypatch.setattr(ef, "is_admin", lambda: False)
    monkeypatch.setattr(ef, "is_device_path", lambda p: True)
    monkeypatch.setattr(ef, "_spawn_elevated_helper", spawn)


def test_through_the_elevated_helper(tmp_path, monkeypatch):
    card = tmp_path / "card.raw"
    card.write_bytes(bytes(8 * MB))
    _elevated(monkeypatch, _Child)
    log, ticks = [], []
    res = ef.test_card_with_privileges(str(card), log=lambda t, lv="info": log.append(t),
                                       progress=lambda *a: ticks.append(a))
    assert res["verdict"] in ("good", "slow") and res["claimed"] == 8 * MB and res["blank"] is True
    assert "administrator access" in log[0] and ct.result_text(res) == log[-1] and ticks


def test_the_helper_passes_on_a_stop_and_a_fault(tmp_path, monkeypatch):
    card = tmp_path / "card.raw"
    card.write_bytes(bytes(8 * MB))
    _elevated(monkeypatch, _Child)
    monkeypatch.setattr(ct, "test_card", lambda *a, **k: (_ for _ in ()).throw(rd.FlashCancelled("The test was stopped.")))
    with pytest.raises(rd.FlashCancelled, match="stopped"):
        ef.test_card_with_privileges(str(card))
    monkeypatch.setattr(ct, "test_card", lambda *a, **k: 1 / 0)
    with pytest.raises(rd.FlashError, match="card test hit an unexpected error"):
        ef.test_card_with_privileges(str(card))


def test_a_declined_prompt_or_a_dead_helper(monkeypatch):
    class No(_Child):
        declined = True

    _elevated(monkeypatch, lambda ipc: No(ipc, dies=True))
    with pytest.raises(rd.FlashError, match="declined, so the card was not tested. Nothing was changed"):
        ef.test_card_with_privileges("card")
    _elevated(monkeypatch, lambda ipc: _Child(ipc, dies=True))
    with pytest.raises(rd.FlashError, match="ended without a result"):
        ef.test_card_with_privileges("card")
    _elevated(monkeypatch, lambda ipc: None)
    with pytest.raises(rd.FlashError, match="test the card again"):
        ef.test_card_with_privileges("card")


# ---- the dialog ------------------------------------------------------------

GOOD = {"verdict": "good", "claimed": 32 * 10 ** 9, "real": None, "write_mb_s": 62.0, "read_mb_s": 90.0, "blank": True}


@pytest.fixture
def dialog(tmp_path, monkeypatch):
    """The open Flash dialog with one card, the questions it asks, and a test that waits to be let go."""
    from pinball_decryptor.webui import compat
    asked, tested, go = [], [], threading.Event()
    box = {"answer": True, "result": GOOD}

    def _ask(title, text, **k):
        asked.append((title, text))
        return box["answer"]

    def _test(device, *, log=None, progress=None, cancel=None):
        tested.append(device)
        progress(30, 100, "Writing - 62 MB/s")
        while not go.wait(0.02):
            if cancel():
                raise rd.FlashCancelled("The test was stopped. What was on the card is gone.")
        if isinstance(box["result"], Exception):
            raise box["result"]
        return box["result"]

    monkeypatch.setattr(ef, "test_card_with_privileges", _test)
    with web_app(tmp_path, mfr="stern") as w:
        flashes = recorder(w, "on_flash_image")
        _open(w, tmp_path, monkeypatch, changed=False)
        image = tmp_path / "backup.raw"
        image.write_bytes(b"\0" * 2048)
        for k, v in (("build", False), ("image_path", str(image)), ("menu", False), ("drive", 0)):
            w.call("write.flash_set", k, v)
        monkeypatch.setattr(compat.messagebox, "askyesno", _ask)
        yield w, box, asked, tested, go, flashes
        go.set()


def _dlg(w):
    return w.state("write")["flash_dlg"]


def _finish(w, go):
    go.set()
    assert wait_for(w, lambda: not _dlg(w)["test"]["running"])
    return _dlg(w)["test"]


def test_it_says_first_that_it_wipes_the_card(dialog):
    w, box, asked, tested, go, _f = dialog
    box["answer"] = False
    assert w.call("write.flash_test") is False
    title, text = asked[0]
    assert title == "Erase the SD card and test it?"
    assert text.startswith("Testing erases everything on this SD card. There is no undo.")
    assert "SDXC Card Reader" in text and "On it now:" in text
    assert not tested and not _dlg(w)["test"]["running"]


def test_nothing_else_writes_while_it_runs_and_the_result_stays(dialog):
    w, box, asked, tested, go, flashes = dialog
    assert w.call("write.flash_test") is True
    assert wait_for(w, lambda: _dlg(w)["test"]["pct"] == 30)
    d = _dlg(w)
    assert not d["start_enabled"] and not d["drives_enabled"] and not d["test"]["enabled"]
    assert d["test"]["step"] == "Writing - 62 MB/s" and w.window._running
    w.call("write.flash_set", "drive", -1)
    w.call("write.flash_refresh_drives")
    assert _dlg(w)["drive"] == 0 and w.call("write.flash_start") is False and not flashes
    t = _finish(w, go)
    assert t["text"] == "This SD card is good. It holds 32.0 GB, as it says, and writes at 62 MB/s."
    assert (t["kind"], t["blank"]) == ("ok", "The SD card is now blank.")
    assert tested == [r"\\.\PhysicalDrive9"] and not w.window._running
    asked.clear()
    assert w.call("write.flash_start") is True and flashes
    assert any("nothing: you just tested it" in m and "DOES NOT LOOK" not in m for _t, m in asked)


def test_a_card_that_failed_is_called_out_when_it_is_flashed_anyway(dialog):
    w, box, asked, tested, go, _f = dialog
    box["result"] = dict(GOOD, verdict="fake", real=79 * 10 ** 8)
    w.call("write.flash_test")
    t = _finish(w, go)
    assert t["kind"] == "err" and t["text"].startswith("Don't use this SD card.")
    asked.clear()
    w.call("write.flash_start")
    assert any("NOT TO TRUST IT" in m for _t, m in asked)


def test_an_image_must_fit_the_real_size_of_a_fake(dialog, monkeypatch):
    w, box, asked, tested, go, flashes = dialog
    from pinball_decryptor.webui import compat, write_dialogs
    monkeypatch.setattr(write_dialogs.FlashDialog, "_image_bytes", lambda self, path: 15 * 10 ** 9)
    errors = []
    monkeypatch.setattr(compat.messagebox, "showerror", lambda title, text, **k: errors.append((title, text)))
    box["result"] = dict(GOOD, verdict="fake", real=79 * 10 ** 8)
    w.call("write.flash_test")
    _finish(w, go)
    assert w.call("write.flash_start") is False and not flashes
    assert errors[0][0] == "Image too big" and "7.90 GB" in errors[0][1]


def test_the_result_goes_when_the_drive_does(dialog):
    w, box, asked, tested, go, _f = dialog
    w.call("write.flash_test")
    assert _finish(w, go)["text"]
    w.call("write.flash_set", "drive", 0)
    assert _dlg(w)["test"]["text"]
    w.call("write.flash_set", "drive", -1)
    assert not _dlg(w)["test"]["text"] and not _dlg(w)["test"]["enabled"]


def test_stop_and_a_test_that_could_not_run(dialog):
    w, box, asked, tested, go, _f = dialog
    w.call("write.flash_test")
    w.call("write.flash_test_stop")
    assert wait_for(w, lambda: not _dlg(w)["test"]["running"])
    t = _dlg(w)["test"]
    assert t["text"] == "The test was stopped. What was on the card is gone." and t["kind"] == "warn"
    box["result"] = rd.FlashError("Administrator access was declined, so the card was not tested.")
    w.call("write.flash_test")
    assert "declined" in _finish(w, go)["text"] and _dlg(w)["test"]["kind"] == "err"


def test_closing_the_dialog_stops_it(dialog):
    w, box, asked, tested, go, _f = dialog
    w.call("write.flash_test")
    assert wait_for(w, lambda: w.window._running)
    w.call("write.flash_close")
    assert wait_for(w, lambda: not w.window._running)
    assert _dlg(w) is None


def test_not_offered_for_a_write_that_keeps_what_is_on_the_card(dialog):
    w, box, asked, tested, go, _f = dialog
    assert _dlg(w)["test"]["enabled"]
    w.call("write.flash_set", "write", False)
    assert not _dlg(w)["test"]["enabled"] and w.call("write.flash_test") is False
    w.call("write.flash_set", "write", True)
    w.call("write.flash_set", "keep_data", True)
    box["answer"] = False
    w.call("write.flash_test")
    assert "settings, audits and high scores on it are erased too" in asked[-1][1]


def test_every_maker_with_flash_has_it():
    from pinball_decryptor.webui import write_dialogs as wd

    class Host:
        def post(self, fn, *a):
            pass
    seen = []
    for mfr in registry.all_manufacturers():
        if not getattr(mfr.capabilities, "flash_image", False):
            continue
        d = wd.FlashDialog(Host(), mfr, lambda *a, **k: None)
        t = d.state()["test"]
        assert t["label"] in ("Test this card", "Test this USB stick") and "Erases everything" in t["tip"]
        assert " or " not in d._test_noun()
        seen.append(mfr.key)
    assert {"stern", "cgc", "jjp", "spooky"} <= set(seen)
