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
    # never a real key server: a test must not rename the owner's keys
    from pinball_decryptor.keyserver import core as keyserver
    svc.named = []
    monkeypatch.setattr(keyserver, "ask_local", lambda *a, **k: None)
    monkeypatch.setattr(keyserver, "read_keys", lambda *a, **k: [])
    monkeypatch.setattr(
        keyserver, "ask_name",
        lambda host, busid, game, **k: svc.named.append((host, busid, game))
        or True)

    def probe(iso, title):
        tried.append(title)
        svc._seen_key_ids = list(svc.key_ids)
        return answers.get(title, "refused"), ""
    svc.key_ids = []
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
        monkeypatch.setattr(jjp, "rig_cmd_root",          # WSL-only; the runner has none
                            lambda *a, env=(), **kw: list(env) + list(a))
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


# ------------------------------------------------- the key's own ID (KEYID)
TAB_DEV = """/*JSON:devices*/

{
"ndx":"1",
"haspid":"1036984687426443786",
"typ":"placeholder",
"loc":"Local"
},
{
"ndx":"2",
"haspid":"1807950113",
"typ":"Sentinel HL Pro",
"loc":"Local"
},
{
"fhaspid":"0",
"cnt":"2"
}
"""


@pytest.mark.parametrize("line,want", [
    ("KEYID: 1807950113", "1807950113"),
    ("  KEYID: 42\r", "42"),
    ("KEYID: ", None),
    ("KEYID: 12ab", None),
    ("JJP: KEYID: 42", None),
])
def test_parse_key_id(line, want):
    assert jjp.parse_key_id(line) == want


def test_remember_and_recall_a_key():
    st = jjp.remember_key(None, "42", "Guns N' Roses", "C:/g.iso", now=5)
    assert st == {"42": {"title": "Guns N' Roses", "iso": "C:/g.iso",
                         "when": 5}}
    st = jjp.remember_key(st, "7", "The Godfather", "", now=6)
    assert jjp.known_key(st, "42") == ("Guns N' Roses", "C:/g.iso")
    assert jjp.known_key(st, "7") == ("The Godfather", "")
    assert jjp.known_key(st, "9") == ("", "")
    assert jjp.known_key(None, "42") == ("", "")
    assert jjp.known_key({"42": "junk"}, "42") == ("", "")
    assert jjp.remember_key(st, "", "x", "") == st


def test_put_first(tmp_path):
    gf, gnr, wonka = _isos(tmp_path, "Godfather-v02.03.iso",
                           "GunsNRoses-v03.03.iso", "Wonka-v03.03.iso")
    todo = jjp.probe_candidates(gf, scan_dirs=True)
    out = jjp.put_first(todo, "Guns N' Roses")
    assert out[0][2] == gnr and len(out) == len(todo)
    # not in the list: its remembered image is added
    out = jjp.put_first(todo[:1], "Guns N' Roses", gnr)
    assert [t[2] for t in out] == [gnr, gf]
    assert jjp.put_first(todo[:1], "Guns N' Roses", "") == todo[:1]


def test_known_key_hint_is_plain():
    hint = jjp.known_key_hint("The Godfather")
    assert hint.startswith("This key opens The Godfather.")
    assert ";" not in hint and "see the" not in hint.lower()


def _key_id_funcs():
    text = (ROOT / "tools" / "jjp_emu" / "padpath.sh").read_text()
    start = text.index("jjp_key_ids() {")
    end = text.index("\n}\n", text.index("jjp_say_key_ids() {")) + 3
    return text[start:end]


def test_rig_reads_the_key_id_and_skips_the_placeholder():
    import shutil
    import subprocess
    if not shutil.which("bash"):
        pytest.skip("no bash")
    # the script on stdin, the daemon's page in a here-document: nothing to
    # quote across to WSL's bash
    script = (_key_id_funcs().replace("\r\n", "\n")
              + "\ncurl() { cat <<'PAGE'\n" + TAB_DEV + "PAGE\n}\n"
              + "sleep() { :; }\njjp_say_key_ids\n")
    try:
        out = subprocess.run(["bash", "-s"], input=script.encode(),
                             stdout=subprocess.PIPE, timeout=60).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        pytest.skip("bash did not run: %s" % exc)
    assert out.decode().split() == ["KEYID:", "1807950113"]


def test_dongle_says_the_key_id_on_both_paths():
    dongle = (ROOT / "tools" / "jjp_emu" / "dongle.sh").read_text()
    assert len([l for l in dongle.splitlines()
                if "jjp_say_key_ids" in l]) == 2
    assert 'nsenter --net="$NS" bash -c "$(declare -f jjp_key_ids ' \
        'jjp_say_key_ids); jjp_say_key_ids"' in dongle


def test_find_tries_the_remembered_game_next_and_learns_the_key(
        rig, tmp_path, monkeypatch):
    gf, gnr, wonka = _isos(tmp_path, "Godfather-v02.03.iso",
                           "GunsNRoses-v03.03.iso", "Wonka-v03.03.iso")
    with web_app(tmp_path, mfr="jjp") as w:
        svc, tried = _ready(w, monkeypatch, {"Guns N' Roses": "accepted"})
        svc.key_ids = ["42"]
        w.app._settings["jjp_key_ids"] = {
            "42": {"title": "Guns N' Roses", "iso": gnr, "when": 1}}
        w.call("ui.set", NS, "iso", gf)
        assert svc.find_key_game()
        assert _done(w, svc)
        # Godfather told the key's ID, so Guns N' Roses came next, not Wonka
        assert tried == ["The Godfather", "Guns N' Roses"]
        assert svc.iso_path() == gnr
        assert "this key opened Guns N' Roses before" in "\n".join(
            e["text"] for e in w.window.log_history())


def test_found_remembers_the_key_by_its_id(rig, tmp_path, monkeypatch):
    gf, gnr = _isos(tmp_path, "Godfather-v02.03.iso", "GunsNRoses-v03.03.iso")
    with web_app(tmp_path, mfr="jjp") as w:
        svc, tried = _ready(w, monkeypatch, {"Guns N' Roses": "accepted"})
        svc.key_ids = ["1807950113"]
        w.call("ui.set", NS, "iso", gf)
        assert svc.find_key_game()
        assert _done(w, svc)
        log = "\n".join(e["text"] for e in w.window.log_history())
        assert "jjp_key_ids" in w.app._settings, log
        saved = w.app._settings["jjp_key_ids"]["1807950113"]
        assert saved["title"] == "Guns N' Roses" and saved["iso"] == gnr
        # a key in this PC with no key server here: nobody is asked
        assert svc.named == []


def test_two_keys_seen_teach_nothing(rig, tmp_path, monkeypatch):
    gf, gnr = _isos(tmp_path, "Godfather-v02.03.iso", "GunsNRoses-v03.03.iso")
    with web_app(tmp_path, mfr="jjp") as w:
        svc, tried = _ready(w, monkeypatch, {"Guns N' Roses": "accepted"})
        svc.key_ids = ["1", "2"]
        w.call("ui.set", NS, "iso", gf)
        assert svc.find_key_game()
        assert _done(w, svc)
        assert "jjp_key_ids" not in w.app._settings


def test_found_names_a_network_key_in_its_key_server(
        rig, tmp_path, monkeypatch):
    from pinball_decryptor.plugins.jjp import remote_key
    gnr, = _isos(tmp_path, "GunsNRoses-v03.03.iso")
    with web_app(tmp_path, mfr="jjp") as w:
        svc, tried = _ready(w, monkeypatch, {"Guns N' Roses": "accepted"})
        monkeypatch.setattr(svc, "_remote", lambda: remote_key.Remote(
            "192.168.4.162", 3240, "4-7"))
        w.call("ui.set", NS, "iso", gnr)
        assert svc.find_key_game()
        assert _done(w, svc)
        assert svc.named == [("192.168.4.162", "4-7", "GunsNRoses")]
        assert "now names this key Guns N' Roses" in "\n".join(
            e["text"] for e in w.window.log_history())


def test_found_names_this_pcs_key_in_its_own_key_server(
        rig, tmp_path, monkeypatch):
    from pinball_decryptor.keyserver import core as keyserver
    gnr, = _isos(tmp_path, "GunsNRoses-v03.03.iso")
    with web_app(tmp_path, mfr="jjp") as w:
        svc, tried = _ready(w, monkeypatch, {"Guns N' Roses": "accepted"})
        asked = []

        def local(what, **more):
            asked.append((what, more))
            return {"pad_keys": 1, "ok": 1}
        monkeypatch.setattr(keyserver, "ask_local", local)
        monkeypatch.setattr(keyserver, "read_keys", lambda: [
            keyserver.Key("USB\\\\A&7", "4-7", True, "172.24.3.246"),
            keyserver.Key("USB\\\\A&8", "4-8", True, "")])
        w.call("ui.set", NS, "iso", gnr)
        assert svc.find_key_game()
        assert _done(w, svc)
        assert asked[-1] == ("name", {"key": "USB\\\\A&7",
                                      "game": "GunsNRoses"})


def test_wrong_key_names_the_game_the_key_opens(rig, tmp_path, monkeypatch):
    gf, = _isos(tmp_path, "Godfather-v02.03.iso")
    with web_app(tmp_path, mfr="jjp") as w:
        svc = w.window.service(NS)
        w.call("ui.set", NS, "iso", gf)
        w.app._settings["jjp_key_ids"] = {
            "42": {"title": "Guns N' Roses", "iso": "", "when": 1}}
        verdict = jjp.key_failure("KEY NOT ACCEPTED: x")
        svc._seen_key_ids = ["42"]
        label, hint = svc._known_key_verdict(verdict)
        assert label == verdict[0]
        assert hint.startswith("This key opens Guns N' Roses.")
        svc._seen_key_ids = ["9"]                       # an unknown key
        assert svc._known_key_verdict(verdict) == verdict
        w.app._settings["jjp_key_ids"]["9"] = {"title": "The Godfather"}
        assert svc._known_key_verdict(verdict) == verdict   # it IS this game


# ------------------------------------------- the key server takes the name
def _server(tmp_path, client):
    from pinball_decryptor.keyserver import core as keyserver
    state = (
        '{"Devices": [{"BusId": "4-7", "ClientIPAddress": %s, '
        '"InstanceId": "USB\\\\\\\\VID_0529&PID_0001\\\\\\\\A&0&7", '
        '"PersistedGuid": "g"}]}' % (('"%s"' % client) if client else "null"))
    d = keyserver.Directory(labels_path=str(tmp_path / "labels.json"),
                            read=lambda: keyserver.parse_state(state),
                            local={"192.168.4.162"})
    d.refresh()
    return d


def test_key_server_takes_the_name_from_the_pc_that_has_the_key(tmp_path):
    d = _server(tmp_path, "192.168.4.50")
    msg = {"pad_keys": 1, "name_key": "4-7", "game": "GunsNRoses"}
    assert d.answer(msg, "192.168.4.50")["ok"] == 1
    assert d.keys[0].game == "GunsNRoses"
    assert "GunsNRoses" in (tmp_path / "labels.json").read_text()
    # "" = the server's one key
    assert d.answer(dict(msg, name_key="", game="Wonka"),
                    "192.168.4.50")["ok"] == 1
    assert d.keys[0].game == "Wonka"


def test_key_server_refuses_a_name_from_anyone_else(tmp_path):
    d = _server(tmp_path, "192.168.4.50")
    msg = {"pad_keys": 1, "name_key": "4-7", "game": "GunsNRoses"}
    assert d.answer(msg, "192.168.4.99") == {"pad_keys": 1, "ok": 0,
                                             "why": "not yours"}
    assert d.answer(dict(msg, name_key="9-9"), "192.168.4.50")["ok"] == 0
    assert d.answer(dict(msg, game=""), "192.168.4.50")["ok"] == 0
    assert d.keys[0].game == ""
    free = _server(tmp_path, "")                        # nobody has it
    assert free.answer(msg, "192.168.4.50")["ok"] == 0


def test_ask_name_gets_none_when_nothing_answers():
    import socket
    from pinball_decryptor.keyserver import core as keyserver
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    try:
        assert keyserver.ask_name("127.0.0.1", "4-7", "GunsNRoses",
                                  port=port, timeout=0.3) is None
    finally:
        s.close()
