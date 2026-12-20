"""PAD-2219: Find the key's game, for each key, in the Key Server window.

The key server lends ONE key to this PC's JJP emulator by its USB port,
runs the Emulate tab's search (emulate_jjp_core.search_key, PAD-2216) on
the JJP images PAD knows, names the key when a game opens and gives the key
back.  The rig itself is faked here; the real key was proven by hand
(ticket PAD-2219's proof.txt).
"""
import json
import threading
import time

import pytest

from pinball_decryptor.keyserver import core, find, tray
from pinball_decryptor.webui import emulate_jjp_core as jjp

KEY = "USB\\VID_0529&PID_0001\\A&0&7"
OTHER = "USB\\VID_0529&PID_0001\\A&0&9"


def _state(key_client=None, key_shared="g7", other_client="192.168.4.50"):
    return json.dumps({"Devices": [
        {"BusId": "4-7", "ClientIPAddress": key_client, "InstanceId": KEY,
         "PersistedGuid": key_shared},
        {"BusId": "3-9", "ClientIPAddress": other_client,
         "InstanceId": OTHER, "PersistedGuid": "g9"},
    ]})


def _dir(tmp_path, **kw):
    state = _state(**kw)
    d = core.Directory(labels_path=str(tmp_path / "labels.json"),
                       read=lambda: core.parse_state(state),
                       local={"192.168.4.162", "172.24.0.1"})
    d.refresh()
    return d


@pytest.fixture
def images(tmp_path, monkeypatch):
    for n in ("Pirates-v01.01.iso", "Wonka-v03.03.iso",
              "GunsNRoses-v03.03.iso"):
        (tmp_path / n).write_bytes(b"x")
    monkeypatch.setattr(jjp, "rig_available", lambda: True)
    monkeypatch.setattr(jjp, "usbipd_path", lambda: "usbipd")
    monkeypatch.setattr(jjp, "remote_head", lambda: ["wsl"])
    monkeypatch.delenv("PAD_UI_NO_RIG", raising=False)
    return {"path_history": {"jjp": {"extract_input": [
        str(tmp_path / "Pirates-v01.01.iso")]}}}


def _search(d, settings, answers, gate=None):
    ran, tried = [], []

    def run(cmd, timeout=60):
        ran.append(cmd)
        return 0, ""

    def probe(iso, display):
        tried.append(display)
        if gate is not None:
            gate.wait(10)
        return answers.get(display, "refused"), "", []
    s = find.KeySearch(d, run=run, visible=lambda: True,
                       settings=lambda: settings, probe=probe)
    return s, ran, tried


def _end(s):
    for _ in range(500):
        if not s.running():
            return
        time.sleep(0.01)
    raise AssertionError("the search did not end")


# ------------------------------------------------------------ the search
def test_find_names_the_key_and_gives_it_back(tmp_path, images):
    d = _dir(tmp_path)
    wonka = jjp.title_of("Wonka")[1]
    s, ran, tried = _search(d, images, {wonka: "accepted"})
    assert s.press(KEY) == "Handing the key to the emulator…"
    _end(s)
    assert wonka in tried
    assert d.labels[KEY] == core.game_of(wonka)
    assert s.message == "This key opens %s." % wonka
    assert ["usbipd", "attach", "--wsl", "--busid", "4-7"] in ran
    assert ran[-1] == ["usbipd", "detach", "--busid", "4-7"]
    assert not any("--hardware-id" in c for c in ran)     # never "any key"


def test_the_game_the_key_is_named_for_is_tried_first(tmp_path, images):
    d = _dir(tmp_path)
    d.set_game(KEY, "GunsNRoses")
    s, _, tried = _search(d, images, {})
    s.press(KEY)
    _end(s)
    assert tried[0] == jjp.title_of("GunsNRoses")[1]
    assert len(tried) == 3                  # the folder's other images too
    assert "None of your 3 JJP image(s)" in s.message
    assert d.labels[KEY] == "GunsNRoses"    # a miss keeps the name


def test_a_second_press_stops_after_this_image(tmp_path, images):
    d = _dir(tmp_path)
    gate = threading.Event()
    s, ran, tried = _search(d, images, {}, gate=gate)
    s.press(KEY)
    for _ in range(500):
        if tried:
            break
        time.sleep(0.01)
    assert tray.find_label(s, d.keys[1]) == tray.FIND_STOP_LABEL
    assert s.press(KEY) == find.STOPPING
    assert tray.find_label(s, d.keys[1]) == tray.FIND_STOPPING_LABEL
    gate.set()
    _end(s)
    assert len(tried) == 1 and s.message == "Search stopped. Tried %s." \
        % tried[0]
    assert ran[-1][:2] == ["usbipd", "detach"]
    assert KEY not in d.labels
    assert tray.find_label(s, d.keys[1]) == tray.FIND_LABEL


def test_a_key_already_in_this_pcs_emulator_is_not_handed_over(tmp_path,
                                                               images):
    d = _dir(tmp_path, key_client="172.24.3.9")
    s, ran, _ = _search(d, images, {})
    s.press(KEY)
    _end(s)
    assert not any(c[:2] in (["usbipd", "attach"], ["usbipd", "detach"])
                   for c in ran)


def test_attach_refused_says_why_and_tries_nothing(tmp_path, images):
    d = _dir(tmp_path)
    s, ran, tried = _search(d, images, {})
    s._run = lambda cmd, timeout=60: (1, "usbipd: error: Device busy")
    s.press(KEY)
    _end(s)
    assert not tried
    assert s.message.startswith("The key could not be handed to the "
                                "emulator.") and "Device busy" in s.message


@pytest.mark.parametrize("kw,setup,want", [
    ({}, "norig", find.NO_RIG),
    ({}, "off", find.RIG_OFF),
    ({}, "noimages", find.NO_IMAGES),
    ({"key_shared": None}, "", find.NOT_SHARED),
    ({"other_client": "172.24.3.9"}, "", find.OTHER_KEY_IN),
    ({"key_client": "192.168.4.77"}, "", "The key is in use by"),
])
def test_refusals_say_why_and_start_nothing(tmp_path, images, monkeypatch,
                                            kw, setup, want):
    d = _dir(tmp_path, **kw)
    if setup == "norig":
        monkeypatch.setattr(jjp, "rig_available", lambda: False)
    if setup == "off":
        monkeypatch.setenv("PAD_UI_NO_RIG", "1")
    s, ran, tried = _search(d, {} if setup == "noimages" else images, {})
    assert s.press(KEY).startswith(want)
    assert not s.running() and not ran and not tried


def test_one_search_at_a_time(tmp_path, images):
    d = _dir(tmp_path, other_client=None)
    gate = threading.Event()
    s, _, _ = _search(d, images, {}, gate=gate)
    s.press(KEY)
    assert s.press(OTHER) == find.OTHER_SEARCH
    other = [k for k in d.keys if k.instance == OTHER][0]
    assert not tray.can_find(d, s, other)
    gate.set()
    _end(s)
    assert tray.can_find(d, s, other)


# ------------------------------------------------------------ the window
def test_window_row_has_the_button(tmp_path, images):
    d = _dir(tmp_path)
    api = tray.Api(d)
    rows = {r["id"]: r for r in api.state()["keys"]}
    assert rows[KEY]["find"] == tray.FIND_LABEL and rows[KEY]["can_find"]
    assert not rows[OTHER]["can_find"]          # another machine has it
    assert api.state()["tips"]["find"] == tray.FIND_TIP
    page = tray.page()
    assert 'data-find="${esc(k.id)}" title="${esc(s.tips.find)}"' in page
    assert 'title=""' not in page
    assert "find_game(e.target.dataset.find)" in page


def test_window_shows_the_search_and_its_answer(tmp_path, images):
    d = _dir(tmp_path)
    api = tray.Api(d)
    wonka = jjp.title_of("Wonka")[1]
    s, _, _ = _search(d, images, {wonka: "accepted"})
    api._search = s
    api.find_game(KEY)
    _end(s)
    v = api.state()
    assert v["message"] == "This key opens %s." % wonka
    assert [r["game"] for r in v["keys"] if r["id"] == KEY] == [
        core.game_of(wonka)]
    assert api.state()["message"] == v["message"]       # it stays shown


def test_tooltips_are_plain():
    assert tray.FIND_TIP.startswith("Tries this key")
    assert "Press it again to stop." in tray.FIND_TIP
    for tip in (tray.FIND_TIP, tray.GAME_TIP):
        assert "see " not in tip.lower() and ";" not in tip
    assert "PAD's Find" not in tray.GAME_TIP
    assert "Find the key's game names it for you." in tray.GAME_TIP


# ------------------------------------------------------------ the shared core
def _probe(answers, ids=None):
    tried = []

    def probe(iso, display):
        tried.append(display)
        return answers.get(display, "refused"), "", list(
            (ids or {}).get(display, []))
    return probe, tried


def _todo():
    return [("a", "A", "a.iso"), ("b", "B", "b.iso"), ("c", "C", "c.iso")]


def test_search_tries_the_remembered_game_next(monkeypatch):
    monkeypatch.setattr(jjp, "title_of", lambda t: (t.lower(), t))
    probe, tried = _probe({"C": "accepted"}, {"A": ["42"]})
    logs = []
    res = jjp.search_key(_todo(), probe, lambda m, bad=False: None,
                         logs.append, lambda: False,
                         known=lambda kid: ("C", "") if kid == "42"
                         else ("", ""))
    assert tried == ["A", "C"]
    assert res["kind"] == "found" and res["display"] == "C"
    assert "JJP: this key opened C before: trying it next." in logs


def test_search_stops_at_no_key_and_goes_past_a_failed_try():
    said = []
    probe, tried = _probe({"A": "failed", "B": "nokey"})
    res = jjp.search_key(_todo(), probe, lambda m, bad=False: said.append(m),
                         lambda line: None, lambda: False)
    assert tried == ["A", "B"] and res["kind"] == "nokey"
    assert said[-1] == jjp.NO_KEY_SEEN


def test_probe_image_collects_key_ids(monkeypatch):
    monkeypatch.setattr(jjp, "rig_cmd_root",
                        lambda *a, env=(), **kw: list(env) + list(a))
    lines = ["KEYID: 7", "KEYID: 7", "PROBE: accepted Wonka"]

    def run(cmd, timeout, on_line):
        assert "JJP_PROBE=1" in cmd and "watch.sh" in cmd
        for line in lines:
            on_line(line)
        return 0
    assert jjp.probe_image("W.iso", run) == ("accepted", "", ["7"])


def test_attach_by_port_not_by_hardware_id(monkeypatch):
    monkeypatch.setattr(jjp, "usbipd_path", lambda: "u")
    assert jjp.attach_busid_cmd("4-7") == ["u", "attach", "--wsl", "--busid",
                                           "4-7"]
    assert jjp.detach_busid_cmd("4-7") == ["u", "detach", "--busid", "4-7"]
    monkeypatch.setattr(jjp, "usbipd_path", lambda: None)
    assert jjp.attach_busid_cmd("4-7") is None


def test_image_history_reads_both_tabs():
    st = {"path_history": {"jjp": {"jjp_emulate_iso": ["e.iso"],
                                   "extract_input": ["x.iso"]}}}
    assert jjp.image_history(st) == ["e.iso", "x.iso"]
    assert jjp.image_history({}) == []


def test_quitting_mid_search_gives_the_key_back(tmp_path, images):
    d = _dir(tmp_path)
    gate = threading.Event()
    s, ran, tried = _search(d, images, {}, gate=gate)
    s.press(KEY)
    for _ in range(500):
        if tried:
            break
        time.sleep(0.01)
    s.close()
    assert ran[-1] == ["usbipd", "detach", "--busid", "4-7"]
    gate.set()
    _end(s)
    assert sum(c[:2] == ["usbipd", "detach"] for c in ran) == 1   # once
    assert len(tried) == 1
