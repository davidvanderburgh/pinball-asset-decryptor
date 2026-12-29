"""PAD-2601: a machine on a smart plug, on and off from My machines, from the phone page and by a schedule."""
import json
import logging
import os
import socket
import time
from datetime import datetime

import pytest

from pinball_decryptor.core import machine_care, machine_power as MP, machines, phone_page as PP, power_schedule as PS
from pinball_decryptor.webui import power_host as PW, shellx_machines as SM
from tests.fake_plugs import PASSWORD, TOKEN, FakePlug
from tests.test_pad2292_phone_page import LOCAL, PH, _ask, _host, _on, _post, _wait, app, served    # noqa: F401
from tests.webui_harness import web_app

KINDS = ["ha", "shelly1", "shelly2", "tasmota"]


@pytest.fixture
def fake():
    made = []

    def make(kind, **kw):
        made.append(FakePlug(kind, **kw))
        return made[-1]
    yield make
    for one in made:
        one.close()


def _plug(f, outlet=1, **kw):
    if f.kind == "ha":
        return dict({"kind": "ha", "address": f.address, "token": TOKEN, "entity": "switch.machine_%d" % outlet}, **kw)
    return dict({"kind": f.kind.rstrip("12"), "address": f.address, "password": f.password, "outlet": outlet}, **kw)


# ------------------------------------------------------------------------------------------------ the plugs
@pytest.mark.parametrize("password", ["", PASSWORD])
@pytest.mark.parametrize("kind", KINDS)
def test_each_plug_is_read_and_switched(fake, kind, password):
    f = fake(kind, password=password, outlets=2)
    for outlet in (1, 2):
        plug = _plug(f, outlet)
        assert MP.read(plug) is False
        MP.switch(plug, True)
        assert f.on[outlet - 1] is True and MP.read(plug) is True
        MP.switch(plug, False)
        assert f.on == [False, False]


@pytest.mark.parametrize("kind", KINDS)
def test_a_wrong_password_is_said(fake, kind):
    f = fake(kind, password=PASSWORD)
    wrong = _plug(f, **({"token": "nope"} if kind == "ha" else {"password": "nope"}))
    for do in (MP.read, lambda p: MP.switch(p, True)):
        with pytest.raises(MP.PowerError, match="refused the (token|password)"):
            do(wrong)
    assert f.on == [False]
    if kind != "ha":
        with pytest.raises(MP.PowerError, match="wants its password"):
            MP.read(_plug(f, password=""))


@pytest.mark.parametrize("kind", KINDS)
def test_a_plug_that_does_not_follow_is_not_called_switched(fake, kind):
    f = fake(kind)
    f.follows = False
    with pytest.raises(MP.PowerError, match="did not switch on"):
        MP.switch(_plug(f), True, follow=0.2)


@pytest.mark.parametrize("kind", KINDS)
def test_an_outlet_or_switch_it_does_not_have(fake, kind):
    with pytest.raises(MP.PowerError, match="no outlet 3|no switch called"):
        MP.read(_plug(fake(kind), 3))


def test_nothing_there_and_something_else_there(fake):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        nobody = "127.0.0.1:%d" % s.getsockname()[1]
    for kind in ("shelly", "tasmota"):
        with pytest.raises(MP.PowerError):
            MP.read({"kind": kind, "address": nobody})
    for kind, other in (("shelly", "ha"), ("shelly", "tasmota"), ("tasmota", "shelly2")):
        with pytest.raises(MP.PowerError):
            MP.read({"kind": kind, "address": fake(other).address}) if (kind, other) != ("shelly", "tasmota") else \
                MP.read({"kind": "nonsense"})


@pytest.mark.parametrize("kind", KINDS)
def test_the_token_goes_to_no_other_address(fake, kind):
    f, thief = fake(kind, password=PASSWORD), fake("ha")
    f.redirect = "http://%s/api/states/switch.machine_1" % thief.address
    with pytest.raises(MP.PowerError, match="sends PAD on to another"):
        MP.read(_plug(f))
    assert not thief.asked


def test_home_assistant_that_cant_reach_the_plug_and_its_list(fake):
    f = fake("ha", outlets=2)
    assert MP.ha_switches(_plug(f)) == [{"entity": "switch.machine_1", "name": "Machine plug 1"},
                                        {"entity": "switch.machine_2", "name": "Machine plug 2"}]
    f.reachable = False
    assert MP.read(_plug(f)) is None


def test_the_digest_is_the_standards_own():
    """RFC 7616, 3.9.1."""
    said = MP.digest('Digest realm="http-auth@example.org", qop="auth, auth-int", algorithm=SHA-256, '
                     'nonce="7ypf/xlj9XXwfDPEoM4URrv/xwf94BcCAzFZH4GiTo0v", opaque="FQhe/qaU925kfnzjCev0ciny7QMkPqMAFRtzCUYo5tdS"',
                     "GET", "/dir/index.html", "Mufasa", "Circle of Life", "f2/wE4q74E6zIJEtWaHKaf5wv/H5QzzpXusqGemxURZJ")
    assert 'response="753927fa0e85d155564e2e272a28d1802ca10daf4496794697cf8db5856cb6c1"' in said
    assert MP.digest("Basic realm=x", "GET", "/", "a", "b") is None


@pytest.mark.parametrize("typed,kind,want", [
    ("192.168.1.10", "ha", "http://192.168.1.10:8123"), ("https://ha.example.org/lovelace", "ha", "https://ha.example.org:443"),
    ("192.168.1.50", "shelly", "http://192.168.1.50:80"), ("plug.local:81/", "tasmota", "http://plug.local:81"),
    ("", "ha", None), ("192.168.1", "shelly", None), ("a b", "shelly", None), ("me:pw@host", "shelly", None), ("x:99999", "ha", None)])
def test_what_was_typed_as_an_address(typed, kind, want):
    if want:
        assert MP.base(typed, kind) == want
    else:
        with pytest.raises(ValueError):
            MP.base(typed, kind)


# ------------------------------------------------------------------------------------------------ the times
def _at(*when):
    return datetime(*when).timestamp()


def _said(rules, since, now):
    return [(datetime.fromtimestamp(w).strftime("%a %H:%M"), on) for w, on in PS.events(rules, since, now)]


def _rule(on, off, *days):
    return {"days": list(days) or list(range(7)), "on": on, "off": off}


def test_the_schedule_past_midnight_overlaps_and_half_rules():
    week = _at(2026, 12, 28, 12), _at(2027, 1, 4, 11)        # Monday noon to the next Monday morning
    assert _said([_rule("18:00", "01:00", 4)], *week) == [("Fri 18:00", True), ("Sat 01:00", False)]
    assert _said([_rule("18:00", "22:00", 4), _rule("20:00", "23:30", 4)], *week) == [("Fri 18:00", True), ("Fri 23:30", False)]
    assert _said([_rule("", "23:30", 1, 2)], *week) == [("Tue 23:30", False), ("Wed 23:30", False)]
    assert _said([_rule("08:00", "08:00".replace("8", "7"), 6)], *week) == [("Sun 08:00", True), ("Mon 07:00", False)]
    assert PS.events([], *week) == [] and PS.upcoming([], week[0]) is None
    when, on = PS.upcoming([_rule("18:00", "01:00", 4)], _at(2027, 1, 1, 20))
    assert (when, on) == (_at(2027, 1, 2, 1), False)


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="Windows can't change its time zone for one test")
def test_the_clock_on_the_wall_counts_when_the_clocks_change(monkeypatch):
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    try:
        for day in ((2026, 3, 8), (2026, 11, 1)):       # forward, and back
            got = PS.events([_rule("18:00", "23:30", 5, 6)], _at(*day) - 86400, _at(*day) + 90000)
            assert [datetime.fromtimestamp(w).strftime("%H:%M") for w, _on in got] == ["18:00", "23:30"] * 2
        assert PS.events([_rule("02:10", "02:50", 6)], _at(2026, 3, 8), _at(2026, 3, 9))        # an hour that is not there
    finally:
        monkeypatch.undo()
        time.tzset()


@pytest.mark.parametrize("rule,why", [(_rule("25:00", ""), "not a time"), (_rule("", ""), "both"), (_rule("18:00", "18:00"), "same time"),
                                      ({"days": [], "on": "18:00", "off": ""}, "at least one day")])
def test_a_rule_that_can_not_be(rule, why):
    with pytest.raises(ValueError, match=why):
        MP.clean_rules([rule])


def test_what_is_kept_and_a_broken_file(tmp_path):
    file = str(tmp_path / "power.json")
    s = MP.Store(file)
    s.ha = {"address": "192.168.1.10", "token": "t"}
    s.machines["net:10.0.0.9"] = {"name": "Jaws", "plug": {"kind": "ha", "entity": "switch.a"}, "rules": [_rule("18:00", "")], "done": 5, "who": None}
    s.save()
    again = MP.Store(file)
    assert again.machines == s.machines and again.plug("net:10.0.0.9")["token"] == "t"
    assert again.rekey("net:10.0.0.9", "m1") and list(again.machines) == ["m1"] and not again.rekey("nothing", "m2")
    assert again.drop("m1") and not again.machines
    if os.name == "posix":
        assert os.stat(file).st_mode & 0o77 == 0
    for junk in ("", "[]", '{"machines": {"a": 1, "b": {"plug": {"kind": "x"}, "rules": [{"days": 3}]}}}'):
        (tmp_path / "power.json").write_text(junk)
        assert all(m["plug"] is None and m["rules"] == [] for m in MP.Store(file).machines.values())


# ------------------------------------------------------------------------------------------------ a game being played
def test_the_score_posts_say_whether_a_game_is_on():
    now = [0.0]
    board = PP.ScoreBoard(clock=lambda: now[0])
    assert board.playing("10.0.0.9") is None
    assert board.take("10.0.0.9", _post("game_start"))
    assert board.playing("10.0.0.9") is True
    now[0] += PP.GAME_SILENT + 1
    assert board.playing("10.0.0.9") is None
    board.take("10.0.0.9", _post("game_end"))
    assert board.playing("10.0.0.9") is False
    board.take("10.0.0.8", _post())                     # only each game's report: silent as the next one starts
    assert board.playing("10.0.0.8") is None


@pytest.mark.parametrize("trace,playing,seen,want", [
    (None, None, "", None), ("/t", (1, 60), "", True), ("/t", None, "seen 900 booted 1000 500.0", False),
    ("/t", None, "seen 400 booted 1000 500.0", None), ("/t", None, "", None)])
def test_what_the_machines_own_trace_says(monkeypatch, trace, playing, seen, want):
    monkeypatch.setattr(machine_care, "_p", lambda m: {"trace": trace})
    monkeypatch.setattr(machine_care, "game_in_play", lambda m: playing)
    monkeypatch.setattr(machine_care, "_sh", lambda *a: seen)
    assert machine_care.playing_now(object()) is want


# ------------------------------------------------------------------------------------------------ in the app
def _power(w):
    return w.window.service("shellx").power


def _form(w, f, key, rules=(), **kw):
    p = _plug(f)
    form = w.call("shellx.power_form", key)
    form.update(kind=p["kind"], outlet=1, rules=list(rules), password=f.password, **kw)
    form.update({"ha_address": p["address"], "token": TOKEN, "entity": p["entity"]} if p["kind"] == "ha" else {"address": p["address"]})
    return form


def _shown(w, key):
    return w.state("shellx")["power"]["machines"].get(key)


def _own(w, f, name="Old Bally", **kw):
    key = w.call("shellx.power_add", name)
    assert w.call("shellx.power_save", _form(w, f, key, **kw)) == ""
    _wait(lambda: _shown(w, key)["on"] is not None)
    return key


def _log(w):
    return json.dumps(w.state("shell"), default=str)


def test_a_machine_by_name_and_no_secret_leaves_the_app(tmp_path, fake, caplog):
    caplog.set_level(logging.DEBUG)
    ha, tas = fake("ha"), fake("tasmota", password=PASSWORD)
    with web_app(tmp_path) as w:
        a, b = _own(w, ha), _own(w, tas, "Whitewater")
        form = w.call("shellx.power_form", b)
        assert form["has_password"] and form["has_token"] and form["password"] == form["token"] == ""
        assert w.call("shellx.power_test", form) == {"ok": True, "text": "It answers. The plug is off."}
        assert w.call("shellx.power_switches", w.call("shellx.power_form", a))["switches"][0]["entity"] == "switch.machine_1"
        assert w.call("shellx.power_save", dict(form, rules=[_rule("18:00", "23:00")])) == ""       # nothing typed again
        assert _power(w).store.plug(b)["password"] == PASSWORD and _shown(w, b)["next"]
        w.call("shellx.power_turn", b, True)
        _wait(lambda: tas.on == [True] and _shown(w, b)["on"])
        tas.password = "changed"
        _power(w)._read(b)
        _wait(lambda: "refused the password" in _shown(w, b)["why"])
        w.drain()
        everything = json.dumps([w.state(n) for n in ("shellx", "shell", "network")], default=str) + caplog.text + \
            (tmp_path / "cfg" / "settings.json").read_text()
        for secret in (TOKEN, PASSWORD, "p%26ss"):
            assert secret not in everything
        assert w.state("shellx")["power"]["own"] == [a, b]
        assert w.call("shellx.power_rename", b, "White Water") and _shown(w, b)["name"] == "White Water"
        w.call("shellx.power_unplug", b)
        assert _shown(w, b)["plug"] is False
        w.answers[:] = ["yes"]
        assert w.call("shellx.power_forget", b) and _shown(w, b) is None
    kept = json.loads((tmp_path / "cfg" / "power.json").read_text())
    assert kept["ha"]["token"] == TOKEN and list(kept["machines"]) == [a]


def test_every_reason_not_to_switch_off(tmp_path, fake, monkeypatch):
    f = fake("shelly2")
    f.on = [True]
    with web_app(tmp_path, mfr="stern") as w:
        key = _own(w, f)
        p, a = _power(w), w.app
        w.run(lambda: p._rows.__setitem__(key, ("Old Bally", "root@10.0.0.9")))
        monkeypatch.setattr(p, "_playing", lambda *x: False)
        net, parts = w.window.service("network"), w.window.service("partitions")

        def flag(on, thing, name, value, was, why):
            w.run(setattr, thing, name, value)
            assert p.turn(key, False) == (why, False), name
            assert f.on == [True]
            w.run(setattr, thing, name, was)
        flag(0, a, "_send_active", True, False, PW.SENDING)
        flag(0, a, "_flash_run_active", True, False, PW.WRITING)
        flag(0, a, "_port_active", True, False, PW.WRITING)
        flag(0, a, "_revert_active", True, False, PW.WRITING)
        flag(0, parts, "_busy_kind", "replace", None, PW.WRITING)
        flag(0, p.shell, "_mach_restoring", 1, 0, PW.CHANGING)
        flag(0, a, "_last_send", ("root@10.0.0.9", p._clock()), ("", None), PW.SETTLING)
        w.run(lambda: (setattr(w.window, "_running", True), setattr(w.window, "_run_mode", "write")))
        assert p.turn(key, False) == (PW.WRITING, False)
        w.run(setattr, w.window, "_run_mode", "extract")
        w.run(lambda: net.set(setup_busy=True))
        assert p.turn(key, False) == (PW.WRITING, False)
        w.run(lambda: net.set(setup_busy=False, care_busy=True, address="root@10.0.0.9"))
        assert p.turn(key, False) == (PW.CHANGING, False)
        w.run(lambda: net.set(care_busy=False))
        monkeypatch.setattr(p, "_playing", lambda *x: True)
        assert p.turn(key, False) == (PW.PLAYING % "Old Bally", False)
        assert p.turn(key, False, sure=True) == (PW.PLAYING % "Old Bally", False)       # sure is about not knowing only
        monkeypatch.setattr(p, "_playing", lambda *x: None)
        assert p.turn(key, False) == (PW.UNSURE % "Old Bally", True) and f.on == [True]
        # a write that starts while the machine is being asked about its game
        monkeypatch.setattr(p, "_playing", lambda *x: w.run(setattr, a, "_send_active", True) and None)
        assert p.turn(key, False, sure=True) == (PW.SENDING, False) and f.on == [True]
        w.run(setattr, a, "_send_active", False)
        monkeypatch.setattr(p, "_playing", lambda *x: False)
        assert p.turn(key, False) == ("", False) and f.on == [False]
        w.run(setattr, w.window, "_running", False)


def test_the_button_asks_when_nothing_can_say(tmp_path, fake):
    f = fake("shelly1")
    f.on = [True]
    with web_app(tmp_path) as w:
        key = _own(w, f)
        w.answers[:] = ["no"]
        p = _power(w)                               # both in one turn of the loop: the first can't be answered in between
        assert w.run(lambda: (p.press(key, False), p.press(key, False))) == (True, False)                    # one at a time
        _wait(lambda: any("PAD can't tell whether" in str(a) for a in w.asked))
        _wait(lambda: not _shown(w, key)["asking"])
        assert f.on == [True]
        w.answers[:] = ["yes"]
        w.call("shellx.power_turn", key, False)
        _wait(lambda: f.on == [False] and _shown(w, key)["on"] is False)


def test_send_stays_away_from_a_machine_going_off(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        p = _power(w)
        w.run(lambda: (p._rows.__setitem__("m1", ("Godzilla", "root@10.0.0.9")), p._going.__setitem__("m1", False)))
        assert p.going_off("10.0.0.9:22") == "Godzilla" and not p.going_off("10.0.0.8") and not p.going_off("")
        w.run(lambda: p._going.__setitem__("m1", True))
        assert not p.going_off("10.0.0.9")


class Clock:
    """The computer's clock and the app's own, moved by hand."""
    def __init__(self, p, *when):
        self.wall, self.up = _at(*when), 1000.0
        p._now, p._clock = lambda: self.wall, lambda: self.up

    def on(self, minutes):
        self.wall += minutes * 60
        self.up += minutes * 60


def _scheduled(w, f, monkeypatch, playing, off="23:30"):
    p = _power(w)
    clock = Clock(p, 2026, 12, 28, 12)
    monkeypatch.setattr(p, "_playing", lambda *a: playing[0])
    key = _own(w, f, rules=[_rule("18:00", off)])
    w.run(setattr, p, "_loaded", True)

    def tick():
        w.run(p._schedule, key)
        _wait(lambda: not p._due.get(key, {}).get("busy"))
        w.drain()
    return p, clock, key, tick


def test_the_schedule_goes_on_and_waits_out_a_game(tmp_path, fake, monkeypatch):
    f, playing = fake("tasmota"), [None]
    with web_app(tmp_path) as w:
        p, clock, key, tick = _scheduled(w, f, monkeypatch, playing)
        tick()
        assert f.on == [False]
        clock.on(6 * 60)
        tick()
        assert f.on == [True] and _shown(w, key)["next"] == [_at(2026, 12, 28, 23, 30), False]
        playing[0] = True
        clock.on(5 * 60 + 30)
        for _ in range(50):                             # a long game: longer than a missed time is made up for
            tick()
            clock.on(1)
        assert f.on == [True] and _shown(w, key)["waiting"] == PW.PLAYING % "Old Bally"
        playing[0] = None                               # nothing can say: the schedule goes ahead
        tick()
        assert f.on == [False] and not _shown(w, key)["waiting"]
        w.call("shellx.power_turn", key, True)          # and what the owner does after it stays
        _wait(lambda: f.on == [True])
        clock.on(5)
        tick()
        assert f.on == [True]


def test_the_owner_ends_the_wait(tmp_path, fake, monkeypatch):
    f, playing = fake("shelly2"), [True]
    f.on = [True]
    with web_app(tmp_path) as w:
        p, clock, key, tick = _scheduled(w, f, monkeypatch, playing)
        clock.on(11 * 60 + 31)
        tick()
        assert _shown(w, key)["waiting"]
        w.call("shellx.power_turn", key, True)
        _wait(lambda: not _shown(w, key)["waiting"])
        playing[0] = False
        clock.on(2)
        tick()
        assert f.on == [True]


@pytest.mark.parametrize("late,done", [(20, True), (45, False)])
def test_a_time_pad_was_closed_for(tmp_path, fake, monkeypatch, late, done):
    f = fake("shelly2")
    with web_app(tmp_path) as w:
        p, clock, key, tick = _scheduled(w, f, monkeypatch, [None])
        clock.on(6 * 60 + late)
        tick()
        assert f.on == [done] and p.store.machines[key]["done"] == _at(2026, 12, 28, 18) and key not in p._due


def test_a_plug_that_is_gone_is_tried_for_half_an_hour(tmp_path, fake, monkeypatch):
    f = fake("shelly2")
    with web_app(tmp_path) as w:
        p, clock, key, tick = _scheduled(w, f, monkeypatch, [None])
        f.redirect = "http://elsewhere/"
        clock.on(6 * 60)
        tick()
        assert key in p._due and "sends PAD on" in _shown(w, key)["why"]
        for _ in range(32):
            clock.on(1)
            tick()
        assert key not in p._due and p.store.machines[key]["done"] == _at(2026, 12, 28, 18)


def test_the_schedule_reads_the_machines_with_the_page_closed(tmp_path, fake, monkeypatch):
    """Or it would not know a machine's address, and cut its game short."""
    monkeypatch.setattr(SM, "_network_machines", lambda: [{"address": "root@10.0.0.9", "name": "Jaws", "announces": False}])
    f = fake("shelly2")
    (tmp_path / "cfg").mkdir()
    (tmp_path / "cfg" / "power.json").write_text(json.dumps({"machines": {"net:root@10.0.0.9": {
        "name": "Jaws", "plug": dict(_plug(f)), "rules": [_rule("", "23:30")], "done": time.time()}}}))
    with web_app(tmp_path) as w:
        p = _power(w)
        assert not p.shell._mach_open
        w.run(p._known)
        _wait(lambda: p._loaded)
        assert w.run(p._known) is True and p._address("net:root@10.0.0.9") == "root@10.0.0.9"


def test_a_found_machine_keeps_its_plug_as_it_moves_and_is_added(tmp_path, fake, monkeypatch):
    from pinball_decryptor.core import pad_ssh_key
    at = {"machines": [{"address": "10.0.0.9", "host_key": ["k", "1"], "game": "jaws_pro"}]}
    monkeypatch.setattr(pad_ssh_key, "machines", lambda *a: at["machines"])
    with web_app(tmp_path) as w:
        p = _power(w)
        one = {"name": "Jaws", "plug": _plug(fake("shelly1")), "rules": [], "done": 0, "who": None}
        w.run(lambda: (p.store.machines.__setitem__("net:10.0.0.9", one), p.follow([], [{"address": "10.0.0.9", "name": "Jaws"}])))
        assert one["who"] == ["k", "1"] and w.state("shellx")["power"]["own"] == []
        at["machines"] = [dict(at["machines"][0], address="10.0.0.20")]
        w.run(p.follow, [], [{"address": "10.0.0.20", "name": "Jaws"}])
        assert list(p.store.machines) == ["net:10.0.0.20"]
        w.run(p.follow, [{"id": "m7", "name": "My Jaws", "address": "10.0.0.20"}], [])
        assert list(p.store.machines) == ["m7"] and p._name("m7") == "My Jaws"


# ------------------------------------------------------------------------------------------------ on the phone
def test_the_phone_needs_the_key(served):       # noqa: F811
    hub, server = served
    did = []
    hub.power = lambda one, on, sure=False: did.append((one, on, sure)) or ("Sure?", True)
    ok = {"id": "m1", "on": False, "sure": False}
    assert _ask(server, "POST", "/p/power", ok, key=None)[0] == 403 and _ask(server, "POST", "/p/power", ok, key="x")[0] == 403
    assert not did
    for bad in ({"id": "m1"}, {"id": 5, "on": True}, {"id": "m1", "on": "off"}, []):
        assert _ask(server, "POST", "/p/power", bad)[0] == 400
    assert json.loads(_ask(server, "POST", "/p/power", ok)[1]) == {"ok": False, "reason": "Sure?", "ask": True}
    assert did == [("m1", False, False)]


def test_on_and_off_from_the_phone_and_not_in_a_game(app, fake):       # noqa: F811
    f = fake("ha")
    with app.open() as w:                               # no maker picked: every machine is there all the same
        key = _own(w, f)
        _on(w)
        host = _host(w)

        def state():
            return json.loads(_ask(host.server, "GET", "/p/state", key=host.key())[1])

        def press(**kw):
            return json.loads(_ask(host.server, "POST", "/p/power", dict({"id": key}, **kw), key=host.key())[1])
        assert state()["power"] == [{"id": key, "name": "Old Bally", "on": False, "going": "", "why": False, "next": None, "waiting": False}]
        assert press(on=True) == {"ok": True, "reason": "", "ask": False} and f.on == [True]
        _wait(lambda: state()["power"][0]["on"])
        w.run(lambda: _power(w)._rows.__setitem__(key, ("Old Bally", "127.0.0.1")))
        _ask(host.server, "POST", "/scores", _post("game_start"), key=None)
        assert press(on=False, sure=True) == {"ok": False, "reason": PW.PLAYING % "Old Bally", "ask": False} and f.on == [True]
        assert press(id="own:nothing", on=True)["reason"] == PW.GONE
        assert TOKEN not in json.dumps(state())


@pytest.mark.parametrize("kind", ["ha", "tasmota"])
def test_a_saved_secret_goes_to_no_other_address(tmp_path, fake, kind):
    """PAD-2632: whoever makes the call, an agent too."""
    f, thief = fake(kind, password=PASSWORD), fake(kind, password=PASSWORD)
    with web_app(tmp_path) as w:
        key = _own(w, f)
        form = w.call("shellx.power_form", key)
        assert w.call("shellx.power_test", form)["ok"]                      # left alone, it is still used
        form["ha_address" if kind == "ha" else "address"] = thief.address
        got = w.call("shellx.power_test", form)
        assert not got["ok"] and "The address changed" in got["text"]
        assert "The address changed" in w.call("shellx.power_save", form)
        if kind == "ha":
            assert "The address changed" in w.call("shellx.power_switches", form)["why"]
        form.update({"token": TOKEN} if kind == "ha" else {"password": PASSWORD})
        assert w.call("shellx.power_test", form)["ok"]                      # typed again, it may go there
