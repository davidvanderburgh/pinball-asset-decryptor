"""PAD-1960: the security key's status is always current, and the key server
shows the keys other PCs share.

* A key server answers a "list" request with every key, its game and who
  has it; asking leaves no trace of the asker.
* Tailscale addresses (100.64.0.0/10) count as the local network: the
  directory answers them and the firewall rule lets them in.
* ``core.Others`` asks the key servers on other PCs (added by hand, the one
  the Emulate tab borrows from, any found on the LAN) and words each row.
* On the Emulate tab, Test and a change of the key setting repaint the
  headline and the key picture at once, and the poll asks the key server
  even while WSL sees a key (which may be another title's, in this PC).
"""
from pinball_decryptor.keyserver import core, tray
from pinball_decryptor.webui import emulate_jjp_core as jjp

from tests.test_jjp_keyserver import GNR, _directory


# ------------------------------------------------------ the key server's list
def test_a_key_server_lists_its_keys_with_game_and_user(tmp_path):
    d = _directory(tmp_path)
    d.set_game(GNR, "GunsNRoses")
    reply = d.answer({"pad_keys": 1, "list": 1}, "100.72.6.9")
    assert reply["port"] == core.USBIP_PORT and reply["name"]
    keys = {k["busid"]: k for k in reply["keys"]}
    assert keys["3-9"]["game"] == "GunsNRoses"
    assert keys["3-9"]["state"] == "used" and "192.168.4.50" in \
        keys["3-9"]["user"]
    assert keys["3-10"]["state"] == "unshared"
    # the PC that has the key is told it is its own
    mine = d.answer({"pad_keys": 1, "list": 1}, "192.168.4.50")
    assert {k["busid"]: k["state"] for k in mine["keys"]}["3-9"] == "yours"
    # asking for the list is not a machine saying hello
    assert d.hellos == {} and d.asked == {}


def test_tailscale_peers_are_answered_and_let_through_the_firewall():
    assert core.local_peer("100.72.6.77")
    assert not core.local_peer("8.8.8.8")
    script = core.share_script("usbipd.exe", ["3-9"])
    assert "remoteip=localsubnet,100.64.0.0/10" in script
    # the rule from before Tailscale counts as not open, so Share shows
    old = "Rule Name: PAD key server\nRemoteIP: LocalSubnet\n"
    assert not core.firewall_open(run=lambda a: (0, old))
    assert core.firewall_open(
        run=lambda a: (0, old.replace("LocalSubnet", "LocalSubnet,"
                                      "100.64.0.0/10")))


# ------------------------------------------------------------- other PCs
def _others(tmp_path, answers, found=None, configured=""):
    return core.Others(path=str(tmp_path / "others.json"),
                       ask=lambda h: answers.get(h),
                       find=lambda: dict(found or {}),
                       configured=lambda: configured,
                       local={"192.168.4.162"},
                       probe=lambda h: False)     # PAD-1961: no network


def test_other_pcs_keys_are_shown_with_game_and_state(tmp_path):
    chuwi = {"pad_keys": 1, "name": "chuwiwuwi", "keys": [
        {"busid": "1-1", "game": "Godfather", "state": "free", "user": ""},
        {"busid": "1-2", "game": "", "state": "used",
         "user": "A PC or machine at 100.70.0.4"}]}
    lan = {"pad_keys": 1, "name": "garage", "keys": []}
    o = _others(tmp_path, {"100.72.6.77": chuwi, "10.0.0.9": None,
                           "oldpad": {"pad_keys": 1, "state": "none"}},
                found={"192.168.4.20": lan, "192.168.4.162": lan},
                configured="100.72.6.77")
    assert o.add("10.0.0.9:3240") == "10.0.0.9"       # the port is dropped
    o.add("oldpad")
    o.check()
    rows = {r["host"]: r for r in o.rows()}
    # this PC's own answer to the broadcast is not "another PC"
    assert set(rows) == {"100.72.6.77", "10.0.0.9", "oldpad",
                         "192.168.4.20"}
    c = rows["100.72.6.77"]
    assert c["title"] == "chuwiwuwi (100.72.6.77)" and c["emulate"]
    assert not c["saved"]
    assert [(k["game"], k["status"], k["free"]) for k in c["keys"]] == [
        ("The Godfather", "Free", True),
        (core.OTHER_NO_GAME, "In use by: A PC or machine at 100.70.0.4",
         False)]
    assert rows["10.0.0.9"]["note"] == core.OTHER_SILENT
    assert rows["oldpad"]["note"] == core.OTHER_OLD
    assert rows["192.168.4.20"]["note"] == core.OTHER_NO_KEYS
    o.forget("10.0.0.9")
    assert "10.0.0.9" not in [r["host"] for r in o.rows()]


def test_a_typo_is_refused_in_words(tmp_path):
    o = _others(tmp_path, {})
    try:
        o.add("not a host!")
    except ValueError as exc:
        assert "computer name" in str(exc)
    else:
        raise AssertionError("accepted")
    assert o.saved() == []


def test_the_window_shows_other_pcs(tmp_path):
    o = _others(tmp_path, {"100.72.6.77": {"pad_keys": 1, "name": "c",
                                           "keys": []}})
    api = tray.Api(_directory(tmp_path), others=o)
    api.add_other("100.72.6.77")
    o.check()
    v = api.state()
    assert [r["host"] for r in v["others"]] == ["100.72.6.77"]
    assert v["others_intro"] and v["tips"]["add"]
    api.forget_other("100.72.6.77")
    assert api.state()["others"] == []
    assert "Keys on other PCs" in tray.page()


def test_key_on_picks_the_bus_id_or_the_one_key():
    reply = {"keys": [{"busid": "1-1", "game": "Godfather"}]}
    assert core.key_on(reply)["game"] == "Godfather"
    assert core.key_on(reply, "1-1")["game"] == "Godfather"
    assert core.key_on(reply, "1-4") is None
    assert core.key_on({"keys": [{"busid": "1"}, {"busid": "2"}]}) is None
    assert core.key_on(None) is None


# ------------------------------------------------------------- the badge
def test_badge_names_the_network_key_even_with_a_key_in_wsl():
    where = "the key on 100.72.6.77"
    tone, text = jjp.key_badge({"dongle_present": "1",
                                "key_remote": "offered",
                                "key_remote_where": where,
                                "key_remote_game": "The Godfather"})
    assert tone == "ok" and where in text and "The Godfather" in text
    tone, text = jjp.key_badge({"dongle_present": "1",
                                "key_remote": "unreachable",
                                "key_remote_where": where})
    assert tone == "bad" and "not answering" in text
    assert jjp.key_badge({"dongle_present": "1"})[0] == "ok"


def test_the_local_key_goes_back_before_a_network_attach(monkeypatch):
    monkeypatch.setattr(jjp, "usbipd_path", lambda: "usbipd.exe")
    assert jjp.detach_dongle_cmd() == ["usbipd.exe", "detach",
                                       "--hardware-id", jjp.HASP_VID_PID]
    assert core.host_is_this_pc("localhost")


def test_each_network_of_ours_is_asked_by_its_own_broadcast():
    assert core.broadcasts({"192.168.4.162", "127.0.0.1", "100.72.6.9",
                            "172.24.0.1"}) == ["172.24.0.255",
                                                "192.168.4.255"]


def test_the_list_travels_over_udp(tmp_path):
    # a real directory on a spare port, asked the way another PC asks it
    import threading
    d = _directory(tmp_path)
    d.set_game(GNR, "GunsNRoses")
    port = 0
    import socket
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    assert d.open(port=port, host="127.0.0.1")
    stop = threading.Event()
    t = threading.Thread(target=lambda: [d.serve_once()
                                         for _ in iter(stop.is_set, True)],
                         daemon=True)
    t.start()
    try:
        reply = core.ask_list("127.0.0.1", port=port, timeout=3)
    finally:
        stop.set()
        t.join(3)
        d.close()
    assert {k["busid"]: k["game"] for k in reply["keys"]}["3-9"] == \
        "GunsNRoses"
