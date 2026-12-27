"""PAD-2561: a picture being made shows its steps, from what the painting
program hands over anyway.  The program is swapped for a stand-in."""

import os
import sys
import time

import pytest
from PIL import Image

from pinball_decryptor.core import picture_maker as maker
from tests.test_pad2463_picture_maker import (CARD, SEAL, WIDE, _mk, _open,
                                              _tab, _until)
from tests.webui_harness import web_app

COMMAND = maker._command

#: Writes its step pictures the way the real one does: into the folder it runs
#: in, after it has said the step is done, a piece at a time.
PROGRAM = """
import io, os, sys, time
from PIL import Image
a = dict(zip(sys.argv[1::2], sys.argv[2::2]))
how, n = a["--llm"], int(a["--steps"])
w, h = int(a["-W"]), int(a["-H"])
print("[I] sampling started: method=euler, steps=%d" % n, flush=True)
for i in range(n):
    print("  |==> | %d/%d - 1.0s/it" % (i + 1, n), end="\\r", flush=True)
    if "--preview" in a and how != "none":
        b = io.BytesIO()
        Image.new("RGB", (w // 8, h // 8), (20 * i + 20, 0, 0)).save(b, "png")
        b = b.getvalue()
        if how == "broken":
            b = b"no picture" + b[-8:]
        with open(a["--preview-path"] % i, "wb") as f:
            f.write(b[:-20])
            f.flush()
            time.sleep(0.15)
            if how != "half":
                f.write(b[-20:])
    if how == "slow" and i == 1:
        time.sleep(60)
    if how == "refuse" and i == 1:
        time.sleep(0.5)
        print("[E] no such model --- main.cpp:3")
        sys.exit(1)
    time.sleep(0.15)
print("\\n[I] sample completed in 1 s", flush=True)
im = Image.new("RGB", (w, h), "red")
im.paste((0, 0, 255), (w // 2, 0, w, h))
im.save(a["-o"])
"""


@pytest.fixture(autouse=True)
def files(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_PAYLOAD_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(maker, "_guess", lambda: False)
    script = tmp_path / "program.py"
    script.write_text(PROGRAM, encoding="utf-8")
    real = maker._command

    def command(files, *a):
        cmd = real(files, *a)
        return [sys.executable, str(script)] + [c for c in cmd[1:]
                                               if c not in ("-v", "--preview-noisy")]
    monkeypatch.setattr(maker, "_command", command)
    return lambda how="ok", card=None: maker.Files("p", how, "m", "d", card)


def _make(files, out, size=(80, 40), **kw):
    out.mkdir()
    seen = []

    def _step(n, k, path, cut):
        with Image.open(path) as im:
            im.load()
            alpha = Image.open(cut).getpixel((2, 2)) if cut else None
            seen.append(("step", n, k, im.size, im.getpixel((9, 9)), alpha))
    maker.make("abc", size, str(out), files, 5, on_step=_step,
               on_picture=lambda n, *_a: seen.append(("picture", n)), **kw)
    return seen


@pytest.mark.parametrize("card", [CARD, None])
def test_the_steps_ask_nothing_more_of_the_card(card):
    """Only "proj" is free: "vae" and "tae" run a model for every step."""
    f = maker.Files("sd", "w", "p", "d", card)
    real = COMMAND(f, "x", (512, 256), 7, "o.png", True)
    assert real[real.index("--preview") + 1] == "proj"
    assert ("--preview-noisy" in real) == bool(card) and "--taesd" not in real
    assert not os.path.isabs(real[real.index("--preview-path") + 1])
    assert "--preview" not in COMMAND(f, "x", (512, 256), 7, "o.png")


def test_each_picture_forms_step_by_step(tmp_path, files):
    orig = tmp_path / "orig.png"
    Image.new("RGBA", (80, 40), (1, 2, 3, 0)).save(orig)
    seen = _make(files(), tmp_path / "out", outline=str(orig))
    for n in range(2):
        mine = [s for s in seen if s[1] == n]
        assert mine[-1] == ("picture", n)           # no step comes after it
        steps = [s[2] for s in mine[:-1]]
        assert steps == sorted(set(steps)) and len(steps) >= 3
        for _what, _n, k, size, colour, alpha in mine[:-1]:
            assert size == (80, 40) and colour == (20 * k + 20, 0, 0)
            assert alpha[3] == 0
    assert [s[1] for s in seen] == sorted(s[1] for s in seen)
    assert not [f for f in os.listdir(tmp_path / "out") if "steps" in f]


def test_a_big_slot_gets_small_steps(tmp_path, files):
    seen = _make(files(), tmp_path / "out", size=(1360, 768), count=1)
    assert {s[3] for s in seen if s[0] == "step"} == {(640, 361)}


@pytest.mark.parametrize("how", ["none", "half", "broken"])
def test_the_pictures_come_without_their_steps(tmp_path, files, how):
    assert _make(files(how), tmp_path / "out") == [("picture", 0), ("picture", 1)]


def test_no_folder_for_the_steps(tmp_path, files, monkeypatch):
    real = os.makedirs

    def makedirs(path, *a, **k):
        if str(path).endswith("-steps"):
            raise OSError("no")
        return real(path, *a, **k)
    monkeypatch.setattr(maker.os, "makedirs", makedirs)
    assert _make(files(), tmp_path / "out") == [("picture", 0), ("picture", 1)]


def test_stop_is_at_once_while_a_picture_forms(tmp_path, files):
    (tmp_path / "out").mkdir()
    seen, stopped = [], []

    def cancel():
        if len(seen) >= 2 and not stopped:
            stopped.append(time.monotonic())
        return bool(stopped)
    with pytest.raises(maker.Cancelled):
        maker.make("abc", (80, 40), str(tmp_path / "out"), files("slow"), 5,
                   on_step=lambda *a: seen.append(a), cancel=cancel)
    assert time.monotonic() - stopped[0] < 5 and len(seen) == 2


def test_the_window_shows_the_one_being_painted(tmp_path, files, monkeypatch):
    how = {"how": "ok"}
    monkeypatch.setattr(maker, "problem", lambda: "")
    monkeypatch.setattr(maker, "download_size", lambda: 0)
    monkeypatch.setattr(maker, "ensure", lambda *_a: files(how["how"]))
    proj = _open(tmp_path)
    with web_app(tmp_path, mfr="jjp") as w:
        svc = _tab(w, proj)
        w.call("images.mp_open", SEAL)
        assert _mk(svc)["forming"] is None
        w.call("images.mp_start", "abc")
        assert _until(w, svc, lambda d: d["forming"])
        d = _mk(svc)
        assert d["pics"] == [] and os.path.isfile(d["forming"]["path"])
        assert os.path.isfile(d["forming"]["cut"])
        w.call("images.mp_close")                   # it is there on coming back
        assert w.call("images.mp_open", SEAL) and _mk(svc)["forming"]
        assert _until(w, svc, lambda d: len(d["pics"]) == 1)
        assert _until(w, svc, lambda d: d["state"] == "ask")
        assert _mk(svc)["forming"] is None and len(_mk(svc)["pics"]) == 2
        # a stop and an error leave no half-made picture behind
        how["how"] = "slow"
        w.call("images.mp_start", "abc")
        assert _until(w, svc, lambda d: d["forming"])
        w.call("images.mp_cancel")
        assert _until(w, svc, lambda d: d["state"] == "ask")
        assert _mk(svc)["forming"] is None and len(_mk(svc)["pics"]) == 2
        how["how"] = "refuse"
        w.call("images.mp_start", "abc")
        assert _until(w, svc, lambda d: d["forming"])
        assert _until(w, svc, lambda d: d["state"] == "error")
        assert _mk(svc)["forming"] is None
        # another slot, solid: no cut-out steps
        how["how"] = "ok"
        w.call("images.mp_open", WIDE)
        assert _mk(svc)["forming"] is None
        w.call("images.mp_start", "abc")
        assert _until(w, svc, lambda d: d["forming"])
        assert _mk(svc)["forming"]["cut"] == ""
        assert _until(w, svc, lambda d: d["state"] == "ask")
