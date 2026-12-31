"""PAD-2716: a machine's service log: what was done, how long each job lasts, and what is due."""
import datetime
import json
import os
import threading
import time

import pytest

from pinball_decryptor.core import machine_audits as MA, machine_backups as B, pad_ssh_key, phone_alerts, service_log as SL
from pinball_decryptor.plugins.ap import machine_audits as AP
from pinball_decryptor.plugins.bof import machine_audits as BOF
from pinball_decryptor.plugins.dp import machine_audits as DP
from pinball_decryptor.plugins.jjp import machine_audits as JJP
from pinball_decryptor.plugins.pb import machine_audits as PB
from pinball_decryptor.plugins.spooky import machine_audits as SPOOKY
from pinball_decryptor.webui import shellx_machines as SM
from tests.test_machine_backups import _tar
from tests.test_pad2292_phone_page import _wait
from tests.test_pad2603_machine_audits import _figures, _keyed
from tests.test_pad2628_machine_audits import _ap, _dp, _godot, _jjp, _pb
from tests.webui_harness import web_app

MID = "id-test"
D = datetime.date
T0 = time.mktime((2026, 10, 1, 12, 0, 0, 0, 0, -1))
DAY0 = D(2026, 10, 1)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(B.config, "SETTINGS_FILE", str(tmp_path / "settings.json"))
    monkeypatch.setattr(pad_ssh_key, "KEY_DIR", str(tmp_path / "keys"))
    return tmp_path


def _on(days):
    return DAY0 + datetime.timedelta(days=days)


def _play(plays, days, title="godzilla_pro", back=False, mid=MID):
    MA.add(mid, title, _keyed(_figures(plays)), T0 + days * MA.DAY, back)


def _got(day=None):
    end = None if day is None else time.mktime((day + datetime.timedelta(days=1)).timetuple())
    return MA.plays("stern", MID, end)


def _clean(days, key="m1"):
    return SL.state(SL.read(key, _got(), _on(days)), "clean", _on(days))


# ---------------------------------------------------------------- the ticket's own case
def test_a_clean_every_500_plays_is_due_when_the_reports_count_passes_it(home):
    _play(1000, 0)
    SL.set_every("m1", "clean", 500, "", today=_on(0), got=_got())
    assert _clean(0)["says"] == ["500 plays left"]
    _play(1499, 7)
    assert not _clean(7)["due"] and _clean(7)["says"] == ["1 play left"]
    _play(1500, 8)
    assert _clean(8)["due"] and _clean(8)["says"] == ["500 plays since 2026-10-01"]
    SL.done("m1", "clean", got=_got(), today=_on(8))
    assert not _clean(8)["due"] and _clean(8)["says"] == ["500 plays left"]
    _play(2010, 20)
    assert _clean(20)["due"]
    SL.done("m1", "clean", note=" Novus \n 1 ", got=_got(), today=_on(20))
    jobs, log = SL.page(SL.load("m1"), _on(20))
    assert [(e["day"], e["name"], e["plays"], e["note"]) for e in log] == [
        ("2026-10-21", "Cleaned", "2,010 plays", "Novus 1"), ("2026-10-09", "Cleaned", "1,500 plays", "")]
    assert jobs[0]["last"] == "2026-10-21" and not jobs[1]["on"]


# ---------------------------------------------------------------- the count
def test_a_reset_or_a_backup_put_back_neither_hides_nor_makes_a_job_due(home):
    _play(1000, 0)
    SL.set_every("m1", "clean", 500, None, today=_on(0), got=_got())
    _play(1300, 5)
    _clean(5)
    _play(100, 6)                                       # audits reset on the machine: 100 since
    assert _clean(6)["says"] == ["100 plays left"]
    _play(1300, 7, back=True)                           # an old backup restored: nobody played that
    assert _clean(7)["says"] == ["100 plays left"]
    _play(1400, 8)
    assert _clean(8)["due"]


def test_every_game_of_a_multi_boot_counts(home):
    _play(100, 0)
    _play(50, 0, "jaws_pro")
    SL.set_every("m1", "clean", 100, 0, today=_on(0), got=_got())
    assert _got()["raw"] == 150
    _play(160, 3)
    _play(80, 4, "jaws_pro")
    assert _clean(4)["says"] == ["10 plays left"]


def test_a_day_in_the_past_counts_from_that_day(home):
    for n in range(11):
        _play(1000 + 50 * n, n)
    SL.set_every("m1", "clean", 500, 0, today=_on(10), got=_got())
    SL.done("m1", "clean", "2026-10-05", got=_got(_on(4)), today=_on(10))
    assert SL.load("m1")["log"][0]["total"] == 1200 and _clean(10)["says"] == ["200 plays left"]
    SL.done("m1", "clean", "2026-09-01", got=_got(D(2026, 9, 1)), today=_on(10))     # before the first reading
    assert SL.load("m1")["log"][1]["total"] == 1000 and _clean(10)["says"] == ["200 plays left"]    # not the last one


def test_typed_plays(home):
    SL.set_every("m1", "clean", 500, 0, today=_on(0))
    assert _clean(0)["says"] == ["Counts from the first number of plays PAD gets"]
    SL.typed("m1", "8,200", _on(0))
    assert _clean(0)["says"] == ["500 plays left"]
    SL.typed("m1", 8700, _on(30))
    assert _clean(30)["due"]
    SL.done("m1", "clean", plays="8710", today=_on(31))
    assert _clean(31)["says"] == ["500 plays left"]
    SL.typed("m1", 40, _on(60))                         # reset on the machine
    assert _clean(60)["says"] == ["460 plays left"]
    SL.done("m1", "wax", "2026-11-20", plays="10", today=_on(60))
    assert SL.load("m1")["log"][-1]["total"] == 8720


def test_a_typing_mistake_put_right_the_same_day(home):
    SL.typed("m1", 1000, _on(0))
    SL.set_every("m1", "clean", 500, 0, today=_on(0))
    SL.typed("m1", 12000, _on(5))
    assert _clean(5)["due"]
    SL.typed("m1", 1200, _on(5))
    assert _clean(5)["says"] == ["300 plays left"]
    SL.typed("m2", 12000, _on(5))                       # the very first number
    SL.set_every("m2", "clean", 500, 0, today=_on(5))
    SL.typed("m2", 1200, _on(5))
    assert SL.load("m2")["count"]["total"] == 1200
    assert SL.state(SL.load("m2"), "clean", _on(5))["says"] == ["500 plays left"]


def test_from_typed_to_read_and_back(home, monkeypatch):
    SL.typed("m1", 1000, _on(0))
    SL.set_every("m1", "clean", 500, 0, today=_on(0))
    monkeypatch.setattr(SL.time, "time", lambda: T0 + 5 * MA.DAY)
    SL.typed("m1", 1100, _on(5))
    _play(1050, 3)                                      # read before that was typed
    assert _clean(5)["says"] == ["400 plays left"]
    _play(1200, 6)
    assert _clean(6)["says"] == ["300 plays left"]
    monkeypatch.setattr(SL.time, "time", lambda: T0 + 9 * MA.DAY)
    SL.typed("m1", 1250, _on(9))
    assert _clean(9)["says"] == ["250 plays left"]


@pytest.mark.parametrize("mfr", MA.MAKERS)
def test_every_makers_plays_are_counted(home, tmp_path, mfr):
    def saves(n):
        return {"stern": lambda: None,
                "jjp": lambda: (JJP, _jjp({"gamesplayed": n, "ballsplayed": 3 * n})),
                "pb": lambda: (PB, _pb("queen", {"TOTAL PLAYS": n, "balls": 3 * n})),
                "bof": lambda: (BOF, {"app_userdata/GDHarvest/user_audits.cfg": _godot(games_started=n)}),
                "spooky": lambda: (SPOOKY, {"home/pin/.local/share/godot/app_userdata/GDToons/user_audits.cfg": _godot(games_started=n)}),
                "ap": lambda: (AP, _ap(n, 10.5, 3 * n, "1.00")),
                "dp": lambda: (DP, _dp(tmp_path, [(100, 3, 60, 1, 1)] * n))}[mfr]()
    for i, n in enumerate((4, 9)):
        if mfr == "stern":
            _play(n, i)
            continue
        reader, files = saves(n)
        raw, game = _tar(files), "houdini" if mfr == "ap" else ""
        if hasattr(reader, "tar_tables"):
            MA._learned(reader.tar_tables(raw, game))
        for title, figures in reader.read_tar(raw, game).items():
            MA.add(MID, title, figures, T0 + i * MA.DAY)
    got = MA.plays(mfr, MID, T0 + 60)
    assert (got["raw"], got["odo"], got["then"], got["until"]) == (9, 9, 4, T0 + MA.DAY)


def _unity(**counts):
    return {"game/_game_audits.json": json.dumps({k: {"value": v} for k, v in counts.items()}).encode()}


@pytest.mark.parametrize("files", [
    lambda n: _unity(games_played=n, coins_inserted=2),
    lambda n: {"game/code/config/beetlejuice_audits.json": json.dumps({"TOTAL GAMES PLAYED": n, "EARNINGS": 250}).encode()},
    lambda n: {"game/code/config/settings.json": json.dumps({"games_played": [n - 1, 1, 0, 0, 0]}).encode()},
    lambda n: {"game/RickAndMorty/config/game_user_data.yaml": b"Audits:\n  Balls Played: 12\n  Games Played: %d\n" % n},
    lambda n: {"game/code/config/game_user_data.yaml": b"Audits:\n  Balls Played: 12\n  Games Played: %d\n" % n},
], ids=["unity", "beetlejuice", "scooby", "rick", "alice"])
def test_every_spooky_save_has_its_plays(home, files):
    for i, n in enumerate((4, 9)):
        raw = _tar(files(n))
        MA._learned(SPOOKY.tar_tables(raw, ""))
        (title, figures), = SPOOKY.read_tar(raw, "").items()
        MA.add(MID, title, figures, T0 + i * MA.DAY)
    got = MA.plays("spooky", MID, T0 + 60)
    assert (got["raw"], got["odo"], got["then"]) == (9, 9, 4)


def test_a_looney_tunes_counts_the_games_started():
    table = [["games_started", "STARTED", "count"], ["games_finished", "FINISHED", "count"]]
    assert SPOOKY.report({"games_started": 5, "games_finished": 4}, table)["plays"] == 5
    assert SPOOKY.report({"games_finished": 1}, table)["plays"] == 0        # the end of a game counted before


def test_no_readings_and_a_maker_pad_cant_read(home):
    assert MA.plays("stern", MID) is None and MA.plays("cgc", MID) is None


# ---------------------------------------------------------------- months, and both
@pytest.mark.parametrize("day,months,want", [(D(2026, 1, 31), 1, D(2026, 2, 28)), (D(2026, 12, 31), 2, D(2027, 2, 28)),
                                             (D(2024, 2, 29), 12, D(2025, 2, 28)), (D(2026, 12, 5), 1, D(2027, 1, 5))])
def test_calendar_months(day, months, want):
    assert SL.add_months(day, months) == want


def test_whichever_comes_first(home):
    SL.typed("m1", 100, _on(0))
    SL.set_every("m1", "wax", 1000, 2, today=_on(0))

    def wax(day):
        return SL.state(SL.load("m1"), "wax", day)
    assert wax(D(2026, 11, 30))["says"] == ["1,000 plays left", "Due on 2026-12-01"]
    assert wax(D(2026, 12, 1)) == {"on": True, "due": True, "plays": 1000, "months": 2, "says": ["Due today"]}
    assert wax(D(2026, 12, 2))["says"] == ["Was due on 2026-12-01"]
    SL.typed("m1", 1200, _on(10))
    assert wax(_on(10))["says"] == ["1,100 plays since 2026-10-01"]


def test_what_cant_be_logged_is_said(home):
    for args in (("clean", "2026-10-02"), ("clean", "soon"), ("repair",), ("polish",), ("clean", None, "", "many")):
        with pytest.raises(ValueError):
            SL.done("m1", *args, today=_on(0))
    for plays, months in (("x", ""), (10 ** 9, ""), ("", 500), (-5, "")):
        with pytest.raises(ValueError):
            SL.set_every("m1", "clean", plays, months)
    with pytest.raises(ValueError):
        SL.typed("m1", " ")
    assert not SL.has("m1") and SL.keys() == []


def test_a_line_taken_out_makes_the_job_due_again_and_no_reminder(home):
    SL.typed("m1", 0, _on(0))
    SL.set_every("m1", "clean", 10, 0, today=_on(0))
    SL.typed("m1", 20, _on(1))
    line = SL.done("m1", "clean", today=_on(1))
    assert SL.due(SL.load("m1"), _on(1)) == []
    assert SL.remove("m1", line) and not SL.remove("m1", line)
    assert SL.due(SL.load("m1"), _on(1)) == ["clean"]
    SL.set_every("m1", "clean", "", "")
    assert SL.due(SL.load("m1"), _on(1)) == [] and not SL.has("m1")


# ---------------------------------------------------------------- the file
def test_a_damaged_file_is_set_aside_and_one_that_cant_be_read_is_left(home, monkeypatch):
    SL.done("m1", "clean", today=_on(0))
    path = SL._file("m1")
    with open(path, "w") as f:
        f.write('{"log": [')
    SL.done("m1", "wax", today=_on(1))
    assert [e["job"] for e in SL.load("m1")["log"]] == ["wax"]
    assert [open(os.path.join(SL.root(), n)).read() for n in os.listdir(SL.root()) if ".damaged-" in n] == ['{"log": [']
    with open(path, "w") as f:
        json.dump({"key": "m1", "jobs": {"clean": 5, "wax": {"plays": True, "from": {"day": "2026-10-01"}}},
                   "log": [3, {"job": "clean", "day": "never"}, {"job": "clean", "day": "2026-10-01", "total": "x"}],
                   "count": {"total": 4}}, f)
    data = SL.load("m1")
    assert data["count"] is None and len(data["log"]) == 1 and data["jobs"]["wax"]["plays"] == 0

    def locked(*a, **k):
        raise PermissionError("in use")
    before = open(path).read()
    monkeypatch.setattr("builtins.open", locked)
    with pytest.raises(SL.Unreadable):
        SL.done("m1", "clean", today=_on(1))
    assert SL.has("m1")
    monkeypatch.undo()
    with open(path) as f:
        assert f.read() == before


def test_the_log_goes_where_the_machine_goes(home):
    who = ["ssh-rsa", "AAAA"]
    SL.done("net:10.0.0.9", "clean", today=_on(0))
    SL.follow({}, {"10.0.0.9": who})
    SL.follow({}, {"10.0.0.20": who, "10.0.0.9": ["ssh-rsa", "BBBB"]})
    assert SL.keys() == ["net:10.0.0.9"]                # another machine answers there: its log is not moved to it
    SL.load("net:10.0.0.9")


def test_a_moved_machine_and_its_new_row(home):
    who = ["ssh-rsa", "AAAA"]
    SL.typed("net:10.0.0.9", 100, _on(0))
    SL.done("net:10.0.0.9", "clean", today=_on(0))
    SL.follow({}, {"10.0.0.9": who})
    SL.follow({}, {"10.0.0.20": who})
    assert SL.keys() == ["net:10.0.0.20"]
    SL.typed("m7", 5000, _on(1))
    SL.set_every("m7", "clean", 50, 0, today=_on(1))
    SL.typed("net:10.0.0.20", 130, _on(1))
    SL.follow({"10.0.0.20": "m7"}, {"10.0.0.20": who})
    assert SL.keys() == ["m7"]
    data = SL.load("m7")
    assert data["count"]["total"] - data["log"][0]["total"] == 30      # 30 plays since the clean, on the row's scale
    assert SL.state(data, "clean", _on(1))["says"] == ["20 plays left"]
    assert SL.drop("m7") and not SL.drop("m7") and SL.keys() == []


# ---------------------------------------------------------------- the phone
def test_the_words_of_the_alert():
    got = phone_alerts.service_notice("Arcade Godzilla", ["Clean the playfield", "Change the balls"])
    assert got["title"] == "Arcade Godzilla is due for service" and got["text"] == "Clean the playfield. Change the balls."


# ---------------------------------------------------------------- in the app
def _open(w, key):
    assert w.call("shellx.machines_service", key)
    _wait(lambda: w.state("shellx")["service"]["jobs"])
    return w.state("shellx")["service"]


def _do(w, what, *args, until):
    assert w.call("shellx.machines_service_" + what, *args)
    _wait(lambda: until(w.state("shellx")["service"]))
    return w.state("shellx")["service"]


def test_a_machine_with_no_network_in_the_app(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(SM.compat.messagebox, "askyesno", lambda title, text, **k: asked.append(text) or True)
    with web_app(tmp_path) as w:
        shell = w.window.service("shellx")
        alerts = w.window.service("network").phone.alerts
        told = []
        monkeypatch.setattr(alerts, "_tell", told.append)
        key = w.call("shellx.power_add", "Twilight Zone")
        _wait(lambda: shell._mach_loaded)
        s = _open(w, key)
        assert not s["auto"] and not s["can_read"] and s["plays"] == "" and s["name"] == "Twilight Zone"
        _do(w, "plays", "8200", until=lambda s: s["plays"] == "8,200")
        _do(w, "every", "clean", "500", "", until=lambda s: s["jobs"][0]["on"])
        _do(w, "plays", "8750", until=lambda s: s["jobs"][0]["due"])
        _wait(lambda: w.state("shellx")["service_due"] == {key: {"chip": "Clean due", "jobs": ["Clean the playfield"]}})
        assert told == []                               # phone alerts are off
        alerts.kept.update(on=True, topic="pad-aaaa-bbbb-cccc-dddd", service=False)
        w.run(shell._service_look)
        _wait(lambda: not shell._srv_looking)
        assert told == []                               # and then only this kind
        alerts.kept["service"] = True
        for _ in range(2):
            w.run(shell._service_look)
            _wait(lambda: not shell._srv_looking)
        assert [n["title"] for n in told] == ["Twilight Zone is due for service"]       # once
        s = _do(w, "done", "clean", None, "by hand", "8760", until=lambda s: s["log"])
        assert not s["jobs"][0]["due"] and s["log"][0]["plays"] == "8,760 plays"
        _wait(lambda: w.state("shellx")["service_due"] == {})
        _do(w, "plays", "9300", until=lambda s: s["jobs"][0]["due"])
        _wait(lambda: len(told) == 2)                   # the next time it is due is news again
        assert "Type the plays" in _do(w, "every", "wax", "lots", "", until=lambda s: s["note"])["note"]
        _do(w, "undo", s["log"][0]["id"], until=lambda s: not s["log"])
        assert "Cleaned" in asked[-1]
        w.call("shellx.machines_service_close")
        assert w.call("shellx.power_forget", key)
        assert asked[-1].endswith("Its smart plug and schedule are forgotten too. Its service log is deleted too.")
        assert not SL.has(key)


def test_what_a_change_has_to_say_is_not_lost_to_the_look_behind_it(tmp_path, monkeypatch):
    with web_app(tmp_path) as w:
        shell = w.window.service("shellx")
        key = w.call("shellx.power_add", "Twilight Zone")
        _wait(lambda: shell._mach_loaded)
        _open(w, key)
        _wait(lambda: not shell._srv_looking)
        go, real, refused = threading.Event(), SL.set_every, []

        def slow(k, job, *a, **kw):
            if job == "wax":
                go.wait(20)
            try:
                return real(k, job, *a, **kw)
            except ValueError as e:
                refused.append(e)
                raise
        monkeypatch.setattr(SL, "set_every", slow)
        assert w.call("shellx.machines_service_every", "wax", "lots", "")
        w.run(shell._service_looked, {})                # the look that was under way ends now
        go.set()
        _wait(lambda: "Type the plays" in w.state("shellx")["service"]["note"])
        go.clear()
        assert w.call("shellx.machines_service_every", "wax", "lots", "")
        assert w.call("shellx.machines_service_every", "clean", "500", "")      # and the owner's own next change
        _wait(lambda: w.state("shellx")["service"]["jobs"][0]["on"])
        go.set()
        _wait(lambda: "Type the plays" in w.state("shellx")["service"]["note"])
        assert w.state("shellx")["service"]["jobs"][0]["on"] and len(refused) == 2


def test_which_machine_of_the_network_a_row_is(home, monkeypatch):
    two = [{"address": "10.0.0.9", "host_key": ["k", "1"], "game": "godzilla_pro"},
           {"address": "10.0.0.10", "host_key": ["k", "2"], "game": "godzilla_pro"}]
    monkeypatch.setattr(pad_ssh_key, "machines", lambda *a: two)
    from pinball_decryptor.webui.shellx_service import TWO, ServiceMixin
    row = {"name": "G", "address": "", "game": "godzilla_pro", "mfr": "stern", "report": True}
    assert ServiceMixin._service_net(row) == (None, TWO)                                # never guessed
    assert ServiceMixin._service_net(dict(row, address="10.0.0.10"))[0]["address"] == "10.0.0.10"
    assert ServiceMixin._service_net(dict(row, report=False, address="10.0.0.10")) == (None, "")
    del two[0]
    net = ServiceMixin._service_net(row)[0]
    assert net["address"] == "10.0.0.10"
    _play(70, 0, mid=net["id"])
    assert ServiceMixin._service_count(row, net)["raw"] == 70 == ServiceMixin._service_count(dict(row, mfr=""), net)["raw"]
