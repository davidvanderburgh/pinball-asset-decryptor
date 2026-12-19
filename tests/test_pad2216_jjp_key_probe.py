"""PAD-2216: Find the key's game - which JJP image does the plugged-in key
open?  A JJP key says nothing about its title over USB, so the tab starts
each image's game in the rig's key-check mode (watch.sh JJP_PROBE=1) and
reads its one PROBE: line.  No test here reaches a rig.
"""

import os
import pathlib
import time

import pytest

from pinball_decryptor.webui import emulate_jjp_core as jjp
from tests.webui_harness import web_app

NS = "emulate_jjp"
ROOT = pathlib.Path(__file__).resolve().parents[1]


def _wait(pred, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.02)
    return pred()


def _isos(folder, *names):
    out = []
    for i, n in enumerate(names):
        p = folder / n
        p.write_bytes(b"x")
        os.utime(p, (1000 + i, 1000 + i))     # later name = newer file
        out.append(str(p))
    return out


# ------------------------------------------------------------ core helpers
@pytest.mark.parametrize("line,want", [
    ("PROBE: accepted GunsNRoses", ("accepted", "GunsNRoses", "")),
    ("PROBE: refused Wonka", ("refused", "Wonka", "")),
    ("PROBE: nokey", ("nokey", "", "")),
    ("PROBE: failed Hobbit the game did not stay up",
     ("failed", "Hobbit", "the game did not stay up")),
    ("[rig] PROBE: accepted X", None),
    ("watch.sh: step game", None),
])
def test_parse_probe(line, want):
    assert jjp.parse_probe(line) == want


@pytest.mark.parametrize("text,key", [
    ("GunsNRoses-v03.03.iso", "guns_n_roses"),
    (r"D:\Pinball\images\JJP\Wonka-v03.03.iso", "wonka"),
    ("Guns N' Roses", "guns_n_roses"),
    ("The Godfather", "the_godfather"),
    ("Godfather", "the_godfather"),
    ("mystery.iso", None),
    ("", None),
])
def test_title_of(text, key):
    assert jjp.title_of(text)[0] == key


def test_candidates_picked_first_then_history_then_folder(tmp_path):
    a = tmp_path / "a"
    b = tmp_path / "b"
    a.mkdir()
    b.mkdir()
    gf, wonka_old, hobbit = _isos(a, "Godfather-v02.03.iso",
                                  "Wonka-v03.02.iso", "Hobbit-v04.02.iso")
    wonka_new, = _isos(b, "Wonka-v03.03.iso")
    (a / "notes.txt").write_text("x")
    _isos(a, "mystery.iso")                   # says no game: not picked
    got = jjp.probe_candidates(gf, [wonka_new, gf, str(a / "gone.iso")])
    assert [g[0] for g in got] == ["the_godfather", "wonka", "the_hobbit"]
    # the image the user picked for a game wins over the folder's other one
    assert got[1][2] == wonka_new
    assert wonka_old not in [g[2] for g in got]
    assert got[2][2] == hobbit


def test_candidates_guesses_go_first_and_unnamed_picked_image_kept(tmp_path):
    gf, gnr, mine = _isos(tmp_path, "Godfather-v02.03.iso",
                          "GunsNRoses-v03.03.iso", "my_build.iso")
    got = jjp.probe_candidates(mine, [gf], guesses=["guns_n_roses", None])
    assert [g[0] for g in got] == ["guns_n_roses", None, "the_godfather"]
    assert got[1][1] == "my_build.iso"
    assert jjp.probe_candidates("", []) == []


def test_key_badge_names_the_found_game():
    info = {"dongle_present": "1", "key_title": "Guns N' Roses"}
    assert jjp.key_badge(info) == ("ok", "Key found. It opens Guns N' Roses.")
    assert jjp.key_badge({"dongle_present": "1"})[1] == \
        "Key found. The game can read it."


# --------------------------------------------------------------- the tab
@pytest.fixture
def rig(monkeypatch):
    monkeypatch.setattr(jjp, "rig_available", lambda: True)


def _ready(w, monkeypatch, answers, attach=True):
    """The tab with the rig 'on' and _probe_image answering from *answers*
    (title display -> kind)."""
    svc = w.window.service(NS)
    tried = []
    monkeypatch.setattr(svc, "_refuse_off", lambda: False)
    monkeypatch.setattr(svc, "_poll_now", lambda: None)
    monkeypatch.setattr(svc, "_release_remote", lambda: None)
    monkeypatch.setattr(svc, "_attach_dongle", lambda **kw: attach)

    def probe(iso, title):
        tried.append(title)
        return answers.get(title, "refused"), ""
    monkeypatch.setattr(svc, "_probe_image", probe)
    return svc, tried


def _done(w, svc):
    return _wait(lambda: (w.drain() or True) and not svc._finding
                 and not w.state(NS)["find_busy"])


def test_find_picks_the_image_the_key_opens_and_remembers_it(
        rig, tmp_path, monkeypatch):
    gf, gnr, wonka = _isos(tmp_path, "Godfather-v02.03.iso",
                           "GunsNRoses-v03.03.iso", "Wonka-v03.03.iso")
    with web_app(tmp_path, mfr="jjp") as w:
        svc, tried = _ready(w, monkeypatch, {"Guns N' Roses": "accepted"})
        w.call("ui.set", NS, "iso", gf)
        s = w.state(NS)
        assert s["find_label"] == "Find the key's game"
        assert s["find_tip"].startswith("Tries the key on each JJP game")
        assert svc.find_key_game()
        assert _done(w, svc)
        # the picked image first, then the folder, newest first
        assert tried == ["The Godfather", "Willy Wonka & the Chocolate Factory",
                         "Guns N' Roses"]
        assert svc.iso_path() == gnr
        s = w.state(NS)
        assert "This key opens Guns N' Roses" in s["key_msg"]
        assert not s["key_bad"]
        saved = w.app._settings["jjp_key_title"]
        assert saved["title"] == "Guns N' Roses" and saved["iso"] == gnr
        assert saved["where"] == "local"
        w.run(svc._apply, {"wsl": "1", "game_procs": "0",
                           "dongle_present": "1", "image_mounted": "0"})
        assert w.state(NS)["key_text"] == "Key found. It opens Guns N' Roses."
        assert "JJP: the key opens Guns N' Roses" in "\n".join(
            e["text"] for e in w.window.log_history())
        # the next search tries the remembered game first
        tried.clear()
        w.call("ui.set", NS, "iso", gf)
        assert svc.find_key_game()
        assert _done(w, svc)
        assert tried == ["Guns N' Roses"]
        # the key comes out: the badge forgets the game
        w.run(svc._apply, {"wsl": "1", "game_procs": "0",
                           "dongle_present": "0"})
        assert "opens" not in w.state(NS)["key_text"]


def test_find_says_when_no_image_opens_the_key(rig, tmp_path, monkeypatch):
    gf, wonka = _isos(tmp_path, "Godfather-v02.03.iso", "Wonka-v03.03.iso")
    with web_app(tmp_path, mfr="jjp") as w:
        svc, tried = _ready(w, monkeypatch, {})
        w.call("ui.set", NS, "iso", gf)
        assert svc.find_key_game()
        assert _done(w, svc)
        assert len(tried) == 2
        s = w.state(NS)
        assert s["key_bad"]
        assert s["key_msg"].startswith("None of your 2 JJP image(s) opens")
        assert svc.iso_path() == gf               # left as it was
        assert "jjp_key_title" not in w.app._settings


def test_find_stops_at_no_key(rig, tmp_path, monkeypatch):
    gf, wonka = _isos(tmp_path, "Godfather-v02.03.iso", "Wonka-v03.03.iso")
    with web_app(tmp_path, mfr="jjp") as w:
        svc, tried = _ready(w, monkeypatch, {"The Godfather": "nokey"})
        w.call("ui.set", NS, "iso", gf)
        assert svc.find_key_game()
        assert _done(w, svc)
        assert tried == ["The Godfather"]
        assert svc._wrong_key
        assert w.state(NS)["key_msg"].startswith("No security key")


def test_find_needs_an_image_and_no_game_up(rig, tmp_path, monkeypatch):
    with web_app(tmp_path, mfr="jjp") as w:
        svc, tried = _ready(w, monkeypatch, {})
        assert not svc.find_key_game()
        assert w.state(NS)["key_msg"].startswith("Pick a JJP game image")
        gf, = _isos(tmp_path, "Godfather-v02.03.iso")
        w.call("ui.set", NS, "iso", gf)
        svc._last_up = True
        assert not svc.find_key_game()
        assert w.state(NS)["key_msg"].startswith("Stop the game first")
        assert tried == []


def test_a_second_press_stops_after_this_image(rig, tmp_path, monkeypatch):
    gf, wonka, gnr = _isos(tmp_path, "Godfather-v02.03.iso",
                           "Wonka-v03.03.iso", "GunsNRoses-v03.03.iso")
    with web_app(tmp_path, mfr="jjp") as w:
        svc, tried = _ready(w, monkeypatch, {})
        import threading
        gate = threading.Event()

        def slow(iso, title):
            tried.append(title)
            gate.wait(5)
            return "refused", ""
        monkeypatch.setattr(svc, "_probe_image", slow)
        w.call("ui.set", NS, "iso", gf)
        assert svc.find_key_game()
        assert _wait(lambda: tried == ["The Godfather"])
        assert w.state(NS)["find_label"] == "Stop searching"
        assert not svc.find_key_game()            # the stop press
        gate.set()
        assert _done(w, svc)
        assert tried == ["The Godfather"]
        assert w.state(NS)["key_msg"].startswith("Search stopped.")
        assert w.state(NS)["find_label"] == "Find the key's game"


def test_probe_image_reads_the_rig_line_and_its_exit(rig, tmp_path,
                                                     monkeypatch):
    with web_app(tmp_path, mfr="jjp") as w:
        svc = w.window.service(NS)
        seen = {}

        def run(cmd, timeout, on_line):
            seen["cmd"] = cmd
            for line in seen["lines"]:
                on_line(line)
            return seen["rc"]
        monkeypatch.setattr(svc, "_run_streaming", run)
        seen.update(lines=["== step game", "PROBE: refused Wonka"], rc=7)
        assert svc._probe_image("W.iso", "Wonka") == ("refused", "")
        assert "JJP_PROBE=1" in " ".join(seen["cmd"])
        assert "watch.sh" in " ".join(seen["cmd"])
        seen.update(lines=[], rc=75)
        assert svc._probe_image("W.iso", "Wonka")[0] == "failed"
        seen.update(lines=[], rc=5)
        assert svc._probe_image("W.iso", "Wonka") == ("nokey", "")


# ------------------------------------------------------------ the rig side
def test_rig_scripts_have_the_key_check_mode():
    watch = (ROOT / "tools/jjp_emu/watch.sh").read_text(encoding="utf-8")
    run = (ROOT / "tools/jjp_emu/run_game.sh").read_text(encoding="utf-8")
    assert "\r" not in watch and "\r" not in run
    # hidden, silent, the multi-boot menu skipped, a fresh jail, no healing
    assert "export JJP_PROBE=1 PAD_HIDDEN=1 PAD_AUDIO=0 JJP_SELECT=0" in watch
    assert 'bash "$HERE/unjail.sh"' in watch
    assert 'step "stop (key check done)"' in watch
    for kind in ("accepted", "refused", "nokey", "failed"):
        assert 'probe_say "%s' % kind in run
