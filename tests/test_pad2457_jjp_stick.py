"""PAD-2457: a stick this app prepared before gets only the files that changed.

The stick is a folder here (the pipeline's own test mode); what is checked is
which files are written and that the stick ends up holding the ISO's files,
whatever happened to it in between."""

import json
import os

import pytest

from pinball_decryptor.core.pipeline_base import PipelineError
from pinball_decryptor.plugins.jjp import usbstick


def _iso(root, **changed):
    files = {"syslinux/isolinux.bin": b"boot" * 50, "live/vmlinuz": b"k" * 900,
             "home/partimag/a/sda3.aa": b"A" * 5000,
             "home/partimag/b/sda3.aa": b"B" * 7000}
    files.update({k.replace("__", "/"): v for k, v in changed.items()})
    for rel, data in files.items():
        if data is None:
            continue
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return root


class _Run:
    def __init__(self, iso, stick, **kw):
        self.log, self.result, self.cards = [], None, []
        self.pipe = usbstick.UsbStickPreparePipeline(
            str(iso), str(stick), lambda m, _l="": self.log.append(m),
            lambda *_a: None, lambda *_a: None,
            lambda ok, msg="": setattr(self, "result", ok), **kw)
        self.pipe._card_cb = self.cards.append
        self.pipe._run()

    def said(self, text):
        return any(text in m for m in self.log)


def _tree(root):
    return {p.relative_to(root).as_posix(): p.read_bytes()
            for p in root.rglob("*") if p.is_file()
            and p.name != usbstick.MANIFEST}


@pytest.fixture
def written(monkeypatch):
    """The files opened for writing on the stick, by name."""
    import builtins
    out = []
    real = builtins.open

    def spy(path, mode="r", *a, **k):
        if mode == "wb":
            out.append(str(path).replace(os.sep, "/"))
        return real(path, mode, *a, **k)
    monkeypatch.setattr(usbstick, "open", spy, raising=False)
    return out


def _names(written, stick):
    base = str(stick).replace(os.sep, "/") + "/"
    return sorted(p[len(base):] for p in written)


def test_only_the_changed_file_is_copied(tmp_path, written):
    stick = tmp_path / "stick"
    stick.mkdir()
    _Run(_iso(tmp_path / "one"), stick)
    assert len(written) == 4
    written.clear()
    two = _iso(tmp_path / "two", placeholder=b"")
    (two / "placeholder").unlink()
    (two / "home/partimag/b/sda3.aa").write_bytes(b"C" * 7000)  # same size
    run = _Run(two, stick)
    assert _names(written, stick) == ["home/partimag/b/sda3.aa"]
    assert _tree(stick) == _tree(two)
    assert run.said("Copying 1 of 4 files")
    assert set(run.cards[-1]["cells"]) <= {"T", "W"}
    assert "T" in run.cards[-1]["cells"]


def test_a_file_the_new_iso_lost_goes_and_a_strangers_stays(tmp_path):
    stick = tmp_path / "stick"
    stick.mkdir()
    _Run(_iso(tmp_path / "one"), stick)
    (stick / "ldlinux.sys").write_bytes(b"boot code")
    two = _iso(tmp_path / "two")
    (two / "home/partimag/a/sda3.aa").unlink()
    _Run(two, stick)
    assert _tree(stick) == {**_tree(two), "ldlinux.sys": b"boot code"}


def test_a_file_touched_since_is_copied_again(tmp_path, written):
    stick = tmp_path / "stick"
    stick.mkdir()
    _Run(_iso(tmp_path / "one"), stick)
    hit = stick / "live/vmlinuz"
    hit.write_bytes(b"z" * 900)
    os.utime(hit, (1000, 1000))
    (stick / "home/partimag/a/sda3.aa").unlink()
    written.clear()
    _Run(tmp_path / "one", stick)
    assert _names(written, stick) == ["home/partimag/a/sda3.aa",
                                      "live/vmlinuz"]
    assert _tree(stick) == _tree(tmp_path / "one")


@pytest.mark.parametrize("why", ["same iso", "tick", "no list", "bad list",
                                 "list leads away"])
def test_the_whole_stick_is_written(tmp_path, written, why):
    stick = tmp_path / "stick"
    stick.mkdir()
    one = _iso(tmp_path / "one")
    _Run(one, stick)
    if why != "same iso":
        (one / "live/vmlinuz").write_bytes(b"new")
    said = stick / usbstick.MANIFEST
    if why == "no list":
        said.unlink()
    elif why == "bad list":
        said.write_text("{")
    elif why == "list leads away":
        data = json.loads(said.read_text())
        data["files"]["../outside"] = [1, 1, "00"]
        said.write_text(json.dumps(data))
        (tmp_path / "outside").write_bytes(b"mine")
    written.clear()
    _Run(one, stick, write_all=why == "tick")
    assert len(written) == 4
    assert _tree(stick) == _tree(one)
    if why == "list leads away":
        assert (tmp_path / "outside").read_bytes() == b"mine"


def test_a_stopped_update_leaves_no_list(tmp_path, monkeypatch):
    stick = tmp_path / "stick"
    stick.mkdir()
    one = _iso(tmp_path / "one")
    _Run(one, stick)
    (one / "live/vmlinuz").write_bytes(b"new kernel")

    def boom(self, *_a, **_k):
        raise PipelineError("Copy", "stopped")
    with monkeypatch.context() as m:
        m.setattr(usbstick.UsbStickPreparePipeline, "_clear_changed",
                  lambda self, *a, _r=usbstick.UsbStickPreparePipeline
                  ._clear_changed: (_r(self, *a), boom(self)))
        with pytest.raises(PipelineError):
            _Run(one, stick)
    assert not (stick / usbstick.MANIFEST).exists()
    _Run(one, stick)
    assert _tree(stick) == _tree(one)


def test_no_room_for_the_change_formats_the_stick(tmp_path, monkeypatch,
                                                  written):
    stick = tmp_path / "stick"
    stick.mkdir()
    one = _iso(tmp_path / "one")
    _Run(one, stick)
    (one / "live/vmlinuz").write_bytes(b"n" * 4000)
    sizes = iter([1000])
    real = usbstick.shutil.disk_usage

    class _Tight:
        free = 1000

    monkeypatch.setattr(
        usbstick.shutil, "disk_usage",
        lambda p: _Tight if next(sizes, None) else real(p))
    written.clear()
    _Run(one, stick)
    assert len(written) == 4 and _tree(stick) == _tree(one)
