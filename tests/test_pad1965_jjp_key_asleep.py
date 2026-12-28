"""PAD-1965: with WSL asleep, the JJP Emulate tab still says where the key is.

The status poll never wakes WSL (PAD-1457), and the network key used to be
asked about only through WSL, so the key card said "Looking for the key..."
for good while the Key Server window on the same PC listed the key as free.
Now, with WSL asleep:

* a network key is asked about from Windows, with the key server's own list
  (UDP, the Key Server window's question), and the card says what it said;
* a key server that does not answer that question but is on gets an honest
  "is on, Start checks the key", one that is off "not answering";
* a key in this PC is looked for with usbipd (Windows) and is not handed to
  WSL until Start, which would wake it;
* nothing in any of this runs a WSL command.
"""
import pytest

from pinball_decryptor.core import wsl_up
from pinball_decryptor.keyserver import core as ks
from pinball_decryptor.plugins.jjp import remote_key as rk
from pinball_decryptor.webui import emulate_jjp_core as jjp
from pinball_decryptor.webui.tabs import emulate_jjp as ej

from tests.webui_harness import web_app

NS = "emulate_jjp"


@pytest.fixture(autouse=True)
def _on_windows(monkeypatch):
    """These are about the tab on Windows, on every test machine (PAD-2592: elsewhere it says why not)."""
    monkeypatch.setattr("pinball_decryptor.webui.emulate_jjp_core.platform_ok", lambda: True)


def _reply(*keys):
    return {"pad_keys": 1, "name": "chuwiwuwi", "port": 3240,
            "keys": [dict(zip(("busid", "game", "state", "user"), k))
                     for k in keys]}


GODFATHER_FREE = _reply(("1-1", "godfather", "free", ""))


# ---------------------------------------------------- the list -> a key state
@pytest.mark.parametrize("reply, busid, port_open, want", [
    (GODFATHER_FREE, "1-1", False, ("offered", "The Godfather", "")),
    (GODFATHER_FREE, "", False, ("offered", "The Godfather", "")),
    (_reply(("1-1", "godfather", "yours", "")), "1-1", False,
     ("offered", "The Godfather", "")),
    (_reply(("1-1", "godfather", "used", "The PC called X")), "1-1", False,
     ("inuse", "The Godfather", "The PC called X")),
    (_reply(("1-1", "", "unshared", "")), "1-1", False,
     ("notexported", "", "")),
    (GODFATHER_FREE, "2-4", False, ("notexported", "", "")),
    (_reply(), "1-1", False, ("nokey", "", "")),
    (_reply(("1-1", "", "free", ""), ("1-2", "", "free", "")), "", False,
     ("several", "", "")),
    (None, "1-1", True, ("nodirectory", "", "")),
    (None, "1-1", False, ("unreachable", "", "")),
])
def test_the_key_servers_list_says_the_keys_state(reply, busid, port_open,
                                                  want):
    kind, game, user = jjp.directory_kind(reply, busid, port_open)
    assert (kind, game.replace("the ", "The "), user) == want
    assert kind in jjp.REMOTE_STATES


def test_the_key_card_says_what_the_server_said_with_wsl_asleep():
    asleep = wsl_up.asleep_info()
    where = "bus 1-1 on 100.72.6.77"
    tone, text = jjp.key_badge(dict(asleep, key_remote="offered",
                                    key_remote_where=where,
                                    key_remote_game="The Godfather"))
    assert tone == "ok"
    assert text == ("Key ready: bus 1-1 on 100.72.6.77 is free. It is the "
                    "key for The Godfather. Start borrows it.")
    tone, text = jjp.key_badge(dict(asleep, key_remote="inuse",
                                    key_remote_where=where,
                                    key_remote_user="The PC called X"))
    assert tone == "bad" and text.startswith("Key in use: The PC called X")
    tone, text = jjp.key_badge(dict(asleep, key_remote="nodirectory",
                                    key_remote_where=where))
    assert tone == "wait" and "Start checks the key" in text
    # a key in this PC, seen by usbipd on Windows
    assert jjp.key_badge(dict(asleep, key_on_pc="1"))[0] == "ok"
    assert jjp.key_badge(dict(asleep, key_on_pc="0"))[0] == "bad"
    # nothing could be asked: said, not "Looking..."
    tone, text = jjp.key_badge(asleep)
    assert "Looking" not in text and "Start checks the key" in text
    # the first poll not yet answered is still "Looking..."
    assert jjp.key_badge({}) == ("", "Looking for the key…")


def test_every_new_state_has_a_plain_headline():
    for kind in ("inuse", "nodirectory"):
        label, hint = jjp.remote_state(kind, "bus 1-1 on keybox")
        assert label and "bus 1-1 on keybox" in hint and ";" not in hint


# ------------------------------------------------------------ the tab's poll
def _bare_tab(remote):
    t = ej.EmulateJJPTab.__new__(ej.EmulateJJPTab)
    t._info_key, t._probe_at, t._probe_asleep = {}, 0.0, None
    t._remote = lambda: remote
    t._last_up = False
    return t


def _no_wsl(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("WSL was asked")
    monkeypatch.setattr(jjp, "remote_run", boom)
    monkeypatch.setattr(rk, "probe", boom)


def test_the_poll_asks_the_key_server_from_windows_when_wsl_sleeps(
        monkeypatch):
    _no_wsl(monkeypatch)
    asked = []
    monkeypatch.setattr(ks, "ask_list",
                        lambda host, **k: asked.append(host) or GODFATHER_FREE)
    monkeypatch.setattr(ks, "usbip_answers", lambda *a, **k: True)
    t = _bare_tab(rk.Remote("100.72.6.77", rk.DEFAULT_PORT, "1-1"))

    def asleep(cmd, timeout=25):
        raise wsl_up.Asleep()
    t._run_status = asleep
    info = t._read_status()
    assert asked == ["100.72.6.77"]
    assert info[wsl_up.ASLEEP_KEY] == "1"
    assert info["key_remote"] == "offered"
    assert "Godfather" in info["key_remote_game"]
    assert jjp.key_badge(info)[0] == "ok"
    # the headline still says WSL is asleep
    assert jjp.state_text(info) == wsl_up.ASLEEP_STATE
    # asked again only every REMOTE_EVERY seconds
    t._read_status()
    assert len(asked) == 1


def test_an_old_or_usbipd_only_server_gets_an_honest_state(monkeypatch):
    _no_wsl(monkeypatch)
    monkeypatch.setattr(ks, "ask_list", lambda host, **k: None)
    ports = []
    monkeypatch.setattr(ks, "usbip_answers",
                        lambda host, timeout=1.0, port=None:
                        ports.append(port) or True)
    t = _bare_tab(rk.Remote("keybox", 3300, "1-1"))
    assert t._ask_remote(t._remote(), asleep=True)[0] == "nodirectory"
    assert ports == [3300]              # the port the key setting names
    monkeypatch.setattr(ks, "usbip_answers", lambda *a, **k: False)
    assert t._ask_remote(t._remote(), asleep=True)[0] == "unreachable"


def test_waking_wsl_asks_through_wsl_again(monkeypatch):
    monkeypatch.setattr(ks, "ask_list", lambda host, **k: GODFATHER_FREE)
    probes = []
    monkeypatch.setattr(rk, "probe",
                        lambda run, remote: probes.append(1) or "attached")
    t = _bare_tab(rk.Remote("100.72.6.77", rk.DEFAULT_PORT, "1-1"))
    t._info_key = {"key_remote": "offered"}
    t._probe_asleep, t._probe_at = True, 1e18      # fresh, but asked asleep
    t._run_status = lambda cmd, timeout=25: {"wsl": "1", "dongle_present": "1"}
    info = t._read_status()
    assert probes == [1] and info["key_remote"] == "attached"


def test_test_button_does_not_wake_wsl_either(monkeypatch):
    _no_wsl(monkeypatch)
    monkeypatch.setattr(jjp, "remote_run_would_boot", lambda: True)
    monkeypatch.setattr(ks, "ask_list", lambda host, **k: _reply(
        ("1-1", "godfather", "used", "The PC called X")))
    t = _bare_tab(rk.Remote("100.72.6.77", rk.DEFAULT_PORT, "1-1"))
    kind, game = t._ask_remote(t._remote())
    assert kind == "inuse" and t._info_key["key_remote_user"] == \
        "The PC called X"


def test_a_key_in_this_pc_is_not_handed_over_while_wsl_sleeps(monkeypatch,
                                                              tmp_path):
    monkeypatch.setattr(jjp, "rig_available", lambda: True)
    with web_app(tmp_path, mfr="jjp") as w:
        svc = w.window.services[NS] if hasattr(w.window, "services") else \
            w.window.service(NS)
        attached = []
        monkeypatch.setattr(svc, "_auto_attach", lambda: attached.append(1))
        w.run(svc._apply, dict(wsl_up.asleep_info(), key_on_pc="1"))
        s = w.state(NS)
        assert attached == [] and s["note"] == ""
        assert s["key_tone"] == "ok" and "Start hands it" in s["key_text"]
        cells = {c["key"]: c["value"] for c in s["cells"]}
        # not asked, so not "no"
        assert cells["dongle_present"] == "—"
        # awake, the same key is still handed over at once
        w.run(svc._apply, {"wsl": "1", "game_procs": "0",
                           "dongle_present": "0", "key_on_pc": "1"})
        assert attached == [1]
