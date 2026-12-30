"""PAD-2689: a Spike 1 machine keeps its own log on its card, and the app reads a machine's logs off the card."""
import os
import re
import shutil
import subprocess
import sys
import types
import zipfile

import pytest

from pinball_decryptor.core import card_logs
from pinball_decryptor.core.rawdevice import FlashError

HERE = os.path.dirname(os.path.abspath(__file__))


# ---- the recorder in the game (tools/padvm/s1/s1_rec.h) -----------------------------------------------------------------
@pytest.fixture(scope="module")
def recorder(tmp_path_factory):
    if not sys.platform.startswith("linux") or not shutil.which("gcc"):
        pytest.skip("needs gcc on Linux")
    exe = str(tmp_path_factory.mktemp("rec") / "rec")
    subprocess.run(["gcc", "-O1", "-w", "-pthread", "-o", exe, os.path.join(HERE, "s1_rec_harness.c")], check=True)
    return exe


def _card(tmp_path, *folders):
    for f in folders:
        (tmp_path / f).mkdir()
    return tmp_path


def _rec(exe, folder, case):
    out = subprocess.run([exe, case], cwd=folder, capture_output=True, text=True, timeout=30).stdout
    log = folder / "dump" / "padvm" / "padvm.log"
    return out, log.read_text() if log.exists() else ""


def test_the_rig_keeps_its_log_where_it_was(recorder, tmp_path):
    out, log = _rec(recorder, _card(tmp_path, "padvm", "dump"), "where")
    assert "where 0" in out and "rig: first words" in out and not log


def test_a_card_keeps_it_in_dump_and_in_data_when_there_is_no_dump(recorder, tmp_path):
    out, log = _rec(recorder, _card(tmp_path, "dump", "data"), "where")
    assert "where 1" in out and "first words" in log
    shutil.rmtree(tmp_path / "dump")
    out, log = _rec(recorder, tmp_path, "where")
    assert "where 2" in out and "first words" in (tmp_path / "data" / "padvm" / "padvm.log").read_text()


def test_a_log_grown_big_starts_afresh_and_the_old_one_stays(recorder, tmp_path):
    _card(tmp_path, "dump", "dump/padvm")
    (tmp_path / "dump" / "padvm" / "padvm.log").write_bytes(b"x" * (1024 * 1024 + 1))
    _out, log = _rec(recorder, tmp_path, "where")
    assert log.startswith("[") and (tmp_path / "dump" / "padvm" / "padvm.log.1").stat().st_size > 1024 * 1024


def test_a_marked_step_is_on_the_card_when_it_returns(recorder, tmp_path):
    _out, log = _rec(recorder, _card(tmp_path, "dump"), "now")
    assert log.rstrip().endswith("marked")


def test_a_frozen_picture_is_named_with_every_thread_though_the_locks_are_held(recorder, tmp_path):
    _out, log = _rec(recorder, _card(tmp_path, "dump"), "freeze")
    assert log.count("STUCK: the picture stopped") == 1
    assert len(re.findall(r"\[thread\] \d+ \(rec\)", log)) == 2


def test_kernel_messages_come_once_each_and_the_power_loss_flag_is_told(recorder, tmp_path):
    _out, log = _rec(recorder, _card(tmp_path, "dump"), "events")
    assert [log.count(t) for t in ("booted", "ftdi attached", "ftdi gone", "power-loss flag: UP")] == [1, 1, 1, 1]
    assert "picture dark, power loss" in log and "STUCK" not in log


# ---- which programs carry it ---------------------------------------------------------------------------------------------
def test_the_runtime_is_told_what_the_program_has():
    from pinball_decryptor.plugins.stern import spike1_video_modes as S1V
    on = S1V.data_header("x", "x", b"", b"", 0, [], (1, 0), S1V.NO_WIRING, {"rec": True, "test_menu": 2})
    off = S1V.data_header("x", "x", b"", b"", 0, [], (1, 0), S1V.NO_WIRING, {})
    assert "#define S1_REC 1" in on and "#define S1_TEST_MENU 2" in on
    assert "#define S1_REC 0" in off and "#define S1_TEST_MENU 0" in off


# ---- off the card --------------------------------------------------------------------------------------------------------
class _Img:
    """A card: {partition index: {path: bytes}}."""
    def __init__(self, parts):
        self.parts = parts

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        pass

    def partitions(self):
        return [types.SimpleNamespace(index=i, browsable=True) for i in sorted(self.parts)]

    def preview(self, i, path, cap=None):
        if isinstance(self.parts[i].get(path), str):
            return None                                 # a link: the reader does not follow it
        if path not in self.parts[i]:
            raise FileNotFoundError(path)
        return self.parts[i][path]

    def list_dir(self, i, path="/"):
        base, out = path.rstrip("/") + "/", {}
        for p, data in self.parts[i].items():
            if p.startswith(base):
                name, _s, rest = p[len(base):].partition("/")
                out[name] = types.SimpleNamespace(name=name, path=base + name, is_dir=bool(rest), size=0 if rest else len(data),
                                                  is_symlink=isinstance(data, str), link_target=data)
        if not out:
            raise FileNotFoundError(path)
        return list(out.values())


SPIKE1 = b"/dev/mmcblk0p5 /data ext3 rw 0 2\n/dev/mmcblk0p6 /games ext3 ro 0 0\n/dev/mmcblk0p7       /dump   ext3 rw 0 2\n"


def _save(monkeypatch, tmp_path, parts):
    said = []
    monkeypatch.setattr(card_logs, "PartitionImage", lambda *_a, **_k: _Img(parts))
    path = str(tmp_path / "logs.zip")
    n = card_logs.save("card", path, log=lambda t, *_a: said.append(t))
    with zipfile.ZipFile(path) as z:
        return n, {i: z.read(i) for i in z.namelist()}, " ".join(said)


def test_the_logs_and_nothing_else_go_in_the_zip(monkeypatch, tmp_path):
    n, got, said = _save(monkeypatch, tmp_path, {
        2: {"/etc/fstab": "../spk/packages/spike-1_2_0/etc/fstab", "/spk/packages/spike-1_2_0/etc/fstab": SPIKE1,
            "/etc/shadow": b"no"},
        4: {"/nv/settings": b"no", "/padvm/padvm.log": b"in data"},
        6: {"/padvm/padvm.log": b"in dump", "/padvm/room": b"", "/core": b"c" * (card_logs.FILE_MAX + 1),
            "/log/game.log": b"a" * card_logs.FILE_MAX + b"end"}})
    assert n == 3 and set(got) == {"contents.txt", "dump/padvm/padvm.log", "data/padvm/padvm.log", "dump/log/game.log"}
    assert got["dump/log/game.log"].endswith(b"end") and len(got["dump/log/game.log"]) == card_logs.FILE_MAX
    assert b"/dump/core  (left out: too big)" in got["contents.txt"]
    assert "isn't on this card yet" not in said


def test_a_card_pad_never_ran_on_says_so(monkeypatch, tmp_path):
    n, got, said = _save(monkeypatch, tmp_path, {2: {"/etc/fstab": SPIKE1}, 4: {"/nv/x": b"x"}, 6: {"/lost+found/x": b"x"}})
    assert n == 0 and b"no logs" in got["contents.txt"] and "isn't on this card yet" in said


def test_a_drive_that_is_no_spike_card_is_refused(monkeypatch, tmp_path):
    with pytest.raises(FlashError, match="no /dump partition"):
        _save(monkeypatch, tmp_path, {0: {"/hello": b"x"}})
    assert not os.path.exists(tmp_path / "logs.zip")


# ---- the button ----------------------------------------------------------------------------------------------------------
def test_the_button_saves_a_zip_through_the_card_dialog(tmp_path, monkeypatch):
    from tests.test_webui_extract import _Drive, _fake_drives, _settle, _titles, web_app
    from pinball_decryptor.core import elevated_flash
    dev = "\\\\.\\PHYSICALDRIVE9"
    _fake_drives(monkeypatch, [_Drive("Reader — " + dev, dev)])
    asked = []

    def fake(device, path, **_k):
        asked.append((device, path))
        return 4
    monkeypatch.setattr(elevated_flash, "save_card_logs_with_privileges", fake)
    with web_app(tmp_path, mfr="stern") as w:
        assert w.state("extract")["card_logs"] is True
        w.call("extract.open_read_card", True)
        _settle(w)
        assert w.state("extract")["rc"]["logs"] is True
        path = str(tmp_path / "machine.zip")
        w.call("ui.set", "extract", "rc_image", path)
        w.call("extract.rc_start")
        for _ in range(100):
            if asked:
                break
            _settle(w)
        assert asked == [(dev, path)]
        for _ in range(100):
            if "Machine logs saved" in _titles(w):
                break
            _settle(w)
        assert "Machine logs saved" in _titles(w)


def test_every_stern_card_that_can_be_read_offers_it():
    from pinball_decryptor.plugins.stern import manufacturer as M
    assert M._SPIKE1_CAPS.card_logs and M.SternManufacturer().capabilities.card_logs
    assert M._SPIKE3_CAPS.card_logs                 # PAD-2734
