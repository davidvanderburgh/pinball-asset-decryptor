"""PAD-2777: named sets of a machine's own settings, put on it from My machines or the phone page between games.
Every settings file here is made up."""
import json
import struct
import zlib

import pytest

from pinball_decryptor.core import house_rules as H, machine_backups, machine_care
from pinball_decryptor.plugins.stern import house_rules as R, saved_settings, settings_store as T
from pinball_decryptor.plugins.stern.machine_settings import caption_key
from pinball_decryptor.plugins.stern.score_store import SCORE_ID, SPIKE3_ID, StoreError, blocks, crc_of, seal
from pinball_decryptor.webui import power_host as PW, rules_host as RH
from tests.test_pad2292_phone_page import LOCAL, _ask, _host, _on, _post, _wait, app, served    # noqa: F401
from tests.test_pad2715_high_scores import Machine as ScoreMachine
from tests.webui_harness import web_app

#: caption: (value, smallest, largest)
MENU = {"BALLS PER GAME": (3, 1, 10), "EXTRA BALL LIMIT": (5, 0, 10), "BALL SAVE TIME": (8, 0, 15), "TILT WARNINGS": (2, 0, 3),
        "MASTER VOLUME SETTING": (20, 0, 64), "FREE PLAY": (1, 0, 1), "COMPETITION MODE": (0, 0, 1), "REPLAY SCORE": (-1, -1, 9)}
KINDS = [(0xEDFEA13D, SCORE_ID), (0x593F102B, SPIKE3_ID)]
SETS = H.starters({"volume": 20})
FAMILY, PARTY, TOURNAMENT = SETS


def files(menu=MENU, kind=KINDS[0]):
    """A live settings file and its copy, as Spike 2 (or 3) lays them out."""
    def block(ident, data):
        return b"NMEM" + struct.pack("<II", 4 + len(data), ident) + data
    items, recs = struct.pack("<II", 8, len(menu) + 1) + bytes(8), b""
    for i, (caption, (value, low, high)) in enumerate(menu.items(), 1):
        v = struct.pack("<i", value)
        items += v + bytes([~sum(v) & 0xFF]) + b"\xaa\xbb\xcc"
        recs += caption_key(caption) + struct.pack("<iiiIi", 0, low, high, i, value) + struct.pack("<I", ~sum(v) & 0xFF)
    body = block(7, b"audits..") + block(kind[1], b"the high scores") + block(kind[0], items) + block(9, b"more")
    live = b"NFI2" + bytes(40) + b"NSEC" + struct.pack("<IIIi", 12 + len(body), 1, zlib.crc32(body), 0) + body
    head = bytearray(208)
    head[:4] = b"MAP0"
    struct.pack_into("<HH", head, 0x3C, 0, len(menu))
    return live, bytes(head) + recs


class Machine(ScoreMachine):
    """The high score tests' folder of files, with settings in them."""

    def __init__(self, *data, pin="", kind="stern"):
        super().__init__()
        self._care_kind, self.pin, self.closed = kind, pin, 0
        for store, content in zip(("LKRAM", "NVM"), data or files()):
            for n in [n for n in self.files if n.startswith(store + "/") and not n.endswith("crc32")]:
                self.files[n], self.files[n + ".crc32"] = content, crc_of(content)

    def raw(self, _command):
        return self.tar()

    def sh(self, script, timeout=60, check=True):
        if "playtimes.cfg" in script:
            return 0, self.pin
        return super().sh(script, timeout, check)

    def close(self):
        self.closed += 1

    def live(self):
        return self.files[max(n for n in self.files if n.startswith("LKRAM/") and not n.endswith("crc32"))]


@pytest.fixture
def machine(monkeypatch):
    m = Machine()
    m.playing, m.taken = [False], []
    monkeypatch.setattr(machine_care, "game_on", lambda _m: "godzilla_le")
    monkeypatch.setattr(machine_care, "playing_now", lambda _m: m.playing.pop(0) if len(m.playing) > 1 else m.playing[0])
    monkeypatch.setattr(machine_backups, "take", lambda *a, **k: m.taken.append(k["why"]))
    return m


# ------------------------------------------------------------------------------------------------ the files
@pytest.mark.parametrize("kind", KINDS)
def test_only_the_setting_changes_in_the_file(kind):
    live, copy = files(kind=kind)
    s = T.Settings(live, copy)
    assert s.file() == live
    assert [s.get(c) for c in MENU] == [v for v, _l, _h in MENU.values()]
    assert s.put("BALLS PER GAME", 5) == 5
    new = s.file()
    a, b = ({i: d[x:y] for i, x, y in blocks(d)} for d in (live, new))
    assert [i for i in a if a[i] != b[i]] == [kind[0]] and len(new) == len(live)
    assert sum(x != y for x, y in zip(a[kind[0]], b[kind[0]])) == 2             # the value and its check
    assert T.Settings(new, copy).get("BALLS PER GAME") == 5 and T.Settings(new, copy).scores() == s.scores() != b""


def test_a_value_stays_within_the_machines_own_menu():
    s = T.Settings(*files())
    assert s.put("BALL SAVE TIME", 60) == 15 and s.put("BALLS PER GAME", 0) == 1
    assert s.limits("REPLAY SCORE") == (-1, 9) and s.get("REPLAY SCORE") == -1
    assert s.put("NOT ON THIS GAME", 1) is None and s.limits("NOT ON THIS GAME") is None


def test_a_damaged_or_strange_file_is_refused():
    live, copy = files()
    at = next(x for i, x, _y in blocks(live) if i == KINDS[0][0]) + 8 + 8       # the first setting's value
    wrong = bytearray(live)
    wrong[at] ^= 1
    for bad in (live[:-1], live[:-1] + b"?", b"NFI2"):
        with pytest.raises(StoreError):
            T.Settings(bad, copy)
    with pytest.raises(StoreError):
        T.Settings(seal(wrong), copy).get("BALLS PER GAME")
    with pytest.raises(StoreError):
        T.Settings(live, b"nothing")
    with pytest.raises(StoreError):
        T.Settings(*files(kind=(5, SCORE_ID)))


# ------------------------------------------------------------------------------------------------ the switch
def test_a_set_goes_on_and_the_scores_stay(machine):
    before = H.current(machine)
    assert before["values"]["balls"] == 3 and before["limits"]["ball_save"] == [0, 15]
    scores = T.Settings(machine.live(), files()[1]).scores()
    got = H.switch(machine, FAMILY["values"], "Godzilla")
    assert got["status"] == "done" and got["lacks"] == [] and got["now"] == H.current(machine)
    assert {k: got["now"]["values"][k] for k in FAMILY["values"]} == FAMILY["values"]
    assert got["now"]["values"]["free_play"] == 1                               # not in the set: as it was
    assert T.Settings(machine.live(), files()[1]).scores() == scores
    assert machine.order == [("LKRAM", "00000005", "00000006")]                 # the game writes the other one itself
    assert (machine.held, machine.starts) == (0, 1) and machine.taken == ["rules"]
    assert H.switch(machine, FAMILY["values"], "Godzilla")["status"] == "same" and machine.starts == 1


def test_not_while_a_game_is_played(machine):
    files_before = dict(machine.files)
    for playing in ([True], [False, True]):                                     # the second: it began during the backup
        machine.playing = playing
        with pytest.raises(machine_care.CareError, match="A game is being played on Godzilla"):
            H.switch(machine, FAMILY["values"], "Godzilla", sure=True, over=True)
    assert machine.files == files_before and machine.starts == 0


def test_it_asks_when_nobody_can_tell(machine):
    machine.playing = [None]
    assert H.switch(machine, FAMILY["values"])["status"] == "ask" and machine.starts == 0 and not machine.taken
    assert H.switch(machine, FAMILY["values"], over=True)["status"] == "done"
    assert H.switch(machine, TOURNAMENT["values"], sure=True)["status"] == "done"


def test_a_write_that_goes_wrong_leaves_the_old_settings(machine):
    before = H.current(machine)
    machine.garble = True
    with pytest.raises(machine_care.CareError, match="They are as they were"):
        H.switch(machine, FAMILY["values"])
    machine.garble = False
    assert H.current(machine) == before and (machine.held, machine.starts) == (0, 1)


def test_scores_that_would_change_stop_it(machine, monkeypatch):
    said = iter([b"one", b"two"])
    monkeypatch.setattr(R.Rules, "scores", lambda self: next(said))
    before = dict(machine.files)
    with pytest.raises(machine_care.CareError, match="high scores would have changed"):
        H.switch(machine, FAMILY["values"])
    assert machine.files == before and (machine.held, machine.starts) == (0, 1)


def test_a_setting_this_game_lacks_is_named(machine, monkeypatch):
    small = Machine(*files({k: v for k, v in MENU.items() if k != "COMPETITION MODE"}))
    got = H.switch(small, TOURNAMENT["values"])
    assert got["status"] == "done" and got["lacks"] == ["Competition mode"]
    assert H.which_on(got["now"], SETS) == "tournament"
    with pytest.raises(machine_care.CareError, match="none of the settings"):
        H.switch(small, {"competition": 1})


def test_a_machine_of_no_known_maker_is_refused(monkeypatch):
    assert H.offered("stern") and H.offered("jjp") and not H.offered("gottlieb") and not H.offered(None)
    monkeypatch.setattr(machine_care, "kind", lambda machine: "gottlieb")
    with pytest.raises(machine_care.CareError, match="can't be switched from here"):
        H.current(Machine())


def test_a_machine_with_no_settings_yet():
    m = Machine()
    m.files = {}
    with pytest.raises(machine_care.CareError, match="Play a game on it"):
        R.Rules(m, "godzilla_le")
    with pytest.raises(machine_care.CareError, match="which game"):
        saved_settings.Saved(m, "../etc", "none")


# ------------------------------------------------------------------------------------------------ the sets
def _now(values, **limits):
    """What a machine says whose settings go in ones from a smallest to a largest."""
    fits = {k: [max(limits.get(k, (0, 64))[0], min(limits.get(k, (0, 64))[1], v)) for v in range(low, high + 1)]
            for k, (_label, low, high, _words) in H.SETTINGS.items()}
    return {"values": dict(values), "fits": fits}


def test_which_set_is_on():
    assert H.which_on(_now(FAMILY["values"]), SETS) == "family"
    assert H.which_on(_now(dict(FAMILY["values"], balls=4)), SETS) == ""
    now = _now(dict(FAMILY["values"], ball_save=12), ball_save=(0, 12))
    assert H.which_on(now, SETS) == "family"                                    # as far as this game's menu goes
    small = {"id": "small", "name": "Five balls", "values": {"balls": 5}}
    assert H.which_on(now, SETS + [small]) == "family" and H.which_on(now, SETS + [small], "small") == "small"
    assert H.which_on(_now({}), SETS) == ""


def test_what_is_kept_whatever_the_settings_file_holds():
    assert H.clean(SETS) == SETS
    for junk in (None, 5, "x", [None, 5, {}, {"name": "x"}, {"name": "x", "values": {"balls": "5"}}, {"name": 5, "values": {"balls": 5}}]):
        assert H.clean(junk) == []
    got = H.clean([dict(FAMILY, name=" The  " + "x" * 40, values={"balls": 99, "nothing": 1})] * 2)
    assert got[0]["values"] == {"balls": 10} and len(got[0]["name"]) == H.LONGEST_NAME and got[0]["id"] != got[1]["id"]
    assert len(H.clean([dict(FAMILY, id=str(i)) for i in range(20)])) == H.MOST_SETS


def test_what_cant_be_saved():
    assert H.wrong(SETS) == ""
    assert "at least one" in H.wrong([]) and "a name" in H.wrong([dict(FAMILY, name=" ")])
    assert "same name" in H.wrong([FAMILY, dict(PARTY, name="family")])
    assert "changes nothing" in H.wrong([dict(FAMILY, values={})])


def test_the_pin_is_the_one_on_the_machines_card():
    m = Machine(pin="pin 42\n")
    assert R.pin(m) == "0042"
    assert H.check_pin(m, "0042") == "" and H.check_pin(m, " 0042 ") == ""
    for bad in ("42", "", None, "é", "00420"):
        assert H.check_pin(m, bad) == H.WRONG_PIN
    assert H.check_pin(Machine(), "0042", "Jaws") == H.NO_PIN % "Jaws"


def test_what_a_spike_3_is_asked_needs_no_stat():
    """Its system has none (AC/DC 0.87's card): PAD could never tell there that a game was over."""
    from pinball_decryptor.core import machine_care
    from pinball_decryptor.plugins.stern import machine_scores
    asked = machine_care.GAME_SEEN % "/dump/trace"
    assert "stat " not in asked + machine_scores.WHERE
    assert "date -r /dump/trace +%s " in asked and "$(date +%s)" in asked


# ------------------------------------------------------------------------------------------------ in the app
def _rules(w):
    return w.window.service("shellx").rules


@pytest.fixture
def house(app, machine, monkeypatch):       # noqa: F811
    """The app with one machine and the three sets saved."""
    monkeypatch.setattr(RH.RulesHost, "_connect", lambda self, address: machine)
    with app.open(mfr="stern") as w:
        r = _rules(w)
        w.run(lambda: (r._rows.__setitem__("m1", ("Godzilla", "root@127.0.0.1")), r._publish()))
        assert r.for_phones() == {"sets": [], "pin": False, "machines": []}     # nothing until the owner saved sets
        assert r.turn("m1", "family") == (RH.GONE, False, "")
        assert w.call("shellx.rules_save", SETS, False) == ""
        yield w, r, machine


def test_a_switch_from_the_app_is_shown_and_kept(house):
    w, r, machine = house
    form = w.call("shellx.rules_form", "m1")
    assert form["now"]["values"]["balls"] == 3 and form["sets"] == SETS and form["saved"]
    _wait(lambda: r.for_phones()["machines"])
    assert r.for_phones()["machines"] == [{"id": "m1", "name": "Godzilla", "on": "", "going": ""}]
    why, ask, said = r.turn("m1", "family")
    assert (why, ask) == ("", False) and said == "Godzilla plays by Family now. Its game is starting again."
    _wait(lambda: r.for_phones()["machines"][0]["on"] == "family")
    assert w.state("shellx")["rules"]["machines"]["m1"]["on"] == "family" and machine.closed == 2
    assert w.run(lambda: w.window.service("shellx")._mach_settings()["house_rules"]["last"]) == {"m1": "family"}
    assert r.turn("m1", "family")[2] == "Godzilla already plays by Family."


def test_one_writer_at_a_time(house, monkeypatch):
    w, r, machine = house
    w.run(lambda: r._going.__setitem__("m1", "family"))
    assert r.switching("127.0.0.1:22") == "Godzilla" and r.switching("10.0.0.8") == "" and r.switching("") == ""
    assert r.turn("m1", "party") == (RH.BUSY, False, "")
    shown = []
    monkeypatch.setattr("pinball_decryptor.app.messagebox.showwarning", lambda *a, **k: shown.append(a[1]))
    assert w.run(w.app._machine_going_off, "127.0.0.1") is True and "other rules" in shown[0]   # Send stays away
    power = w.window.service("shellx").power
    w.run(lambda: power._rows.__setitem__("m1", ("Godzilla", "root@127.0.0.1")))
    assert w.run(power._writing, "m1") == PW.CHANGING                           # and so does the smart plug
    w.run(lambda: r._going.clear())
    w.run(setattr, w.app, "_send_active", True)
    assert r.turn("m1", "party") == (RH.WRITING, False, "")
    w.run(setattr, w.app, "_send_active", False)
    w.run(lambda: power._going.__setitem__("m1", False))
    assert r.turn("m1", "party") == (RH.GOING_OFF % "Godzilla", False, "")
    w.run(lambda: power._going.clear())
    assert machine.starts == 0 and r.turn("m1", "party")[0] == ""


def test_a_machine_that_does_not_answer(house, monkeypatch):
    _w, r, _machine = house

    def gone(self, address):
        raise OSError("no route")
    monkeypatch.setattr(RH.RulesHost, "_connect", gone)
    assert r.turn("m1", "family") == (RH.UNREACHED % "Godzilla", False, "")
    _wait(lambda: not r.switching("127.0.0.1"))


def test_one_missed_read_is_tried_again_soon(house):
    """A game that saves its settings just then is no reason to take the machine off the phones for minutes."""
    w, r, _machine = house
    w.call("shellx.rules_form", "m1")
    _wait(lambda: r.for_phones()["machines"])
    w.run(lambda: r._next.__setitem__("m1", r._clock() + 999))
    w.run(r._learn, "m1", None)
    assert r.for_phones()["machines"] and w.run(lambda: r._next["m1"] - r._clock()) <= RH.AGAIN
    w.run(r._learn, "m1", None)
    assert not r.for_phones()["machines"] and w.run(lambda: r._next["m1"] - r._clock()) > RH.READ_EVERY


def test_the_pin_from_a_phone_and_five_tries(house, caplog):
    w, r, machine = house
    machine.pin = "pin 2468\n"
    assert w.call("shellx.rules_save", SETS, True) == ""
    clock = [100.0]
    r._clock = lambda: clock[0]
    for _ in range(RH.TRIES):
        assert r.turn("m1", "family", pin="1111", who="phone") == (H.WRONG_PIN, False, "")
    assert r.turn("m1", "family", pin="2468", who="phone")[0] == RH.TOO_MANY and machine.starts == 0
    clock[0] += RH.WAIT + 1
    assert r.turn("m1", "family", pin="2468", who="phone")[0] == ""
    assert r.turn("m1", "party")[0] == ""                                       # the app itself is the owner's
    machine.pin = ""
    assert r.turn("m1", "family", pin="2468", who="phone")[0] == H.NO_PIN % "Godzilla"
    everything = json.dumps([w.state("shellx"), r.for_phones(), w.state("shell")], default=str) + caplog.text
    assert "2468" not in everything and "1111" not in everything


def test_the_phone_needs_the_key(served):       # noqa: F811
    hub, server = served
    did = []
    hub.rules = lambda one, ident, sure=False, pin=None: did.append((one, ident, sure, pin)) or ("", False, "Done.")
    ok = {"id": "m1", "set": "family", "pin": "246812345"}
    for key in (None, "x" * 22):
        assert _ask(server, "POST", "/p/rules", ok, key=key)[0] == 403
    for bad in ({"id": "m1"}, {"id": 5, "set": "family"}, {"id": "m1", "set": "family", "pin": 2468}, []):
        assert _ask(server, "POST", "/p/rules", bad)[0] == 400
    assert not did
    assert json.loads(_ask(server, "POST", "/p/rules", ok)[1]) == {"ok": True, "reason": "", "ask": False, "said": "Done."}
    assert did == [("m1", "family", False, "24681234")]


def test_from_the_phone_and_not_in_a_game(house):
    w, r, machine = house
    _on(w)
    host = _host(w)

    def tap(**kw):
        return json.loads(_ask(host.server, "POST", "/p/rules", dict({"id": "m1", "set": "family"}, **kw), key=host.key())[1])
    machine.playing = [None]
    _ask(host.server, "POST", "/scores", _post("game_start"), key=None)         # the machine says so itself
    assert tap(sure=True) == {"ok": False, "reason": H.PLAYING % "Godzilla", "ask": False, "said": ""} and machine.starts == 0
    _ask(host.server, "POST", "/scores", _post("game_end"), key=None)
    assert tap()["said"].startswith("Godzilla plays by Family now")              # its last game is over: nothing to ask
    _wait(lambda: json.loads(_ask(host.server, "GET", "/p/state", key=host.key())[1])["rules"]["machines"][0]["on"] == "family")
    assert tap(id="nothing")["reason"] == RH.GONE


def test_the_window_opens_with_sets_to_begin_with(tmp_path, monkeypatch):
    def gone(self, address):
        raise OSError("off")
    monkeypatch.setattr(RH.RulesHost, "_connect", gone)
    with web_app(tmp_path, mfr="stern") as w:
        r = _rules(w)
        w.run(lambda: r._rows.__setitem__("m1", ("Godzilla", "10.0.0.9")))
        form = w.call("shellx.rules_form", "m1")
        assert [s["name"] for s in form["sets"]] == ["Family", "Party", "Tournament"] and not form["saved"]
        assert form["why"] == RH.UNREACHED % "Godzilla" and "volume" not in form["sets"][0]["values"]
        assert w.call("shellx.rules_save", [], False) == "Keep at least one set."
        assert w.call("shellx.rules_form", "nothing") is None
