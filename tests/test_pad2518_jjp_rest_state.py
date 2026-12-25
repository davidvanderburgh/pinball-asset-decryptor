"""PAD-2518: a JJP title boots at rest on its OWN switch map.

The rig slot has one switch dump, holding whichever title ran last.  Godfather seeded from Guns
N' Roses' map started with fourteen beams reading "ball there", and the first shot over each was
missed.  These pin whose map the seed uses, the correction once the game is up, and jjpdrive's
`make` step.  The dumps are made up.
"""
import json
import os
import runpy
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "tools", "jjp_emu")

pytestmark = pytest.mark.skipif(not os.path.isdir(RIG), reason="rig not present")

if RIG not in sys.path:
    sys.path.insert(0, RIG)

pytest.importorskip("tkinter")
import jjpslot  # noqa: E402
import jjpsw  # noqa: E402
import seed_rest  # noqa: E402


def sw(symbol, fb, bit, inverted=False):
    return {"symbol": symbol, "name": symbol, "frame_byte": fb, "frame_bit": bit, "inverted": inverted}


DOOR = sw("dswitch_coin_door_open", 2, 0x01)


def dump(title, switches):
    return {"elf": "/var/tmp/jjp_run/jjpe/gen1/%s/game" % title, "switches": switches, "coils": []}


#: The title being booted: an inverted trough and two beams, and a plain target.
MINE = dump("Godfather", [DOOR] + [sw("switch_trough_%d" % n, 9, 1 << (n - 1), True) for n in (1, 2, 3)]
            + [sw("switch_l_ramp_made", 17, 0x20, True), sw("switch_scoop", 12, 0x04, True),
               sw("switch_uturn_left_lo", 14, 0x01)])
#: The last one's: the same trough, no beam at 17/0x20 or 12/0x04, and a beam where MINE has a plain target.
OTHER = dump("GunsNRoses", [DOOR] + [sw("switch_trough_%d" % n, 9, 1 << (n - 1), True) for n in (1, 2, 3)]
             + [sw("switch_spinner", 14, 0x01, True)])


class Block(seed_rest._Frame):
    """The shared block, with every state it was ever in: the game reads it all the time."""

    def __init__(self):
        super().__init__(frozenset())
        self.idle()
        self.seen = []

    def __setattr__(self, k, v):
        if k == "map":
            v = _Watched(v, self)
        super().__setattr__(k, v)


class _Watched(bytearray):
    def __new__(cls, data, owner):
        return super().__new__(cls, data)

    def __init__(self, data, owner):
        super().__init__(data)
        self.owner = owner

    def __setitem__(self, i, v):
        super().__setitem__(i, v)
        if hasattr(self.owner, "seen"):
            o = jjpsw.OFF_IN_FRAME
            self.owner.seen.append(bytes(self[o:o + jjpsw.FRAME_LEN]))


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setenv("JJP_SAVED_DUMPS_DIR", str(tmp_path))
    monkeypatch.setenv("JJP_DEVICES_JSON", str(tmp_path / "jjp_devices.json"))
    monkeypatch.setenv("JJP_JAIL", str(tmp_path / "run"))
    block = Block()
    monkeypatch.setattr(jjpsw, "SwitchShm", lambda *a: block)

    def put(devices, name="jjp_devices.json"):
        (tmp_path / name).write_text(json.dumps(devices), encoding="utf-8")
    block.put = put
    return block


def reads(block, devices=MINE):
    """What the running title reads: the switches that are active, by its own map."""
    switches, block.inverted = seed_rest.read_switches(devices)
    return seed_rest.active_names(block, switches)


def trough(block, devices=MINE):
    switches, block.inverted = seed_rest.read_switches(devices)
    return [block.get_switch(*k) for k, s in switches.items() if "trough" in s["symbol"]]


def test_another_titles_dump_is_passed_over_for_the_saved_one(rig, capsys):
    rig.put(OTHER)
    rig.put(MINE, "jjp_devices.Godfather.json")
    assert seed_rest.main(["--title", "Godfather"]) == 0
    assert reads(rig) == [] and trough(rig) == [True] * 3
    out = capsys.readouterr().out
    assert "Godfather's saved switch map" in out and "5 inverted optos" in out


def test_the_slots_own_dump_is_used_when_it_is_this_titles(rig, capsys):
    rig.put(MINE)
    rig.put(OTHER, "jjp_devices.Godfather.json")         # a wrong saved file is never even read
    seed_rest.main(["--title", "Godfather"])
    assert reads(rig) == [] and "another title's" not in capsys.readouterr().out


def test_with_none_saved_it_seeds_anyway_says_so_and_settle_puts_it_right(rig, capsys):
    rig.put(OTHER)
    seed_rest.main(["--title", "Godfather"])
    assert "another title's switch map" in capsys.readouterr().out
    assert reads(rig) == ["switch_l_ramp_made", "switch_scoop", "switch_uturn_left_lo"]     # the bug
    assert trough(rig) == [True] * 3

    rig.put(MINE)                                        # the game is up and its map was read
    rig.seen.clear()
    assert seed_rest.main(["--title", "Godfather", "--settle"]) == 0
    assert "3 switch(es) were wrongly held" in capsys.readouterr().out
    assert reads(rig) == []
    # the running game never saw the trough or the coin door move
    assert rig.seen
    door = rig.seen[0][2]
    assert all(f[9] == rig.seen[0][9] and f[2] == door for f in rig.seen)
    assert trough(rig) == [True] * 3

    rig.seen.clear()
    seed_rest.main(["--title", "Godfather", "--settle"])
    assert not rig.seen and "nothing to correct" in capsys.readouterr().out


def test_settle_leaves_the_frame_alone_without_this_titles_map(rig):
    rig.put(OTHER)
    seed_rest.main(["--title", "Godfather"])
    rig.seen.clear()
    assert seed_rest.main(["--title", "Godfather", "--settle"]) == 1
    rig.put(dump("Godfather", [DOOR, sw("switch_scoop", 12, 0x04, True)]))        # half read: no trough
    assert seed_rest.main(["--title", "Godfather", "--settle"]) == 1
    assert not rig.seen


def test_a_map_that_changes_later_clears_only_what_changed(rig, tmp_path, capsys):
    """Guns N' Roses LE: an inverted beam in the first read is a plain unused switch in the next."""
    early = dump("Godfather", [dict(s, inverted=True) if s["symbol"] == "switch_uturn_left_lo" else s
                               for s in MINE["switches"]])
    rig.put(early)
    seed_rest.main(["--title", "Godfather"])
    assert reads(rig) == ["switch_uturn_left_lo"]
    rig.set_switch(9, 1, False)                          # a ball has left the trough
    rig.set_switch(12, 0x04, True)                       # and rests in the scoop
    rig.put(early, "was.json")
    rig.put(MINE)
    assert seed_rest.main(["--settle", "--was", str(tmp_path / "was.json")]) == 0
    assert "cleared switch_uturn_left_lo" in capsys.readouterr().out
    assert reads(rig) == ["switch_scoop"] and trough(rig) == [False, True, True]
    seed_rest.main(["--settle", "--was", str(tmp_path / "was.json")])
    assert "nothing to clear" in capsys.readouterr().out


def test_an_open_page_takes_the_new_polarity(rig, tmp_path):
    import threading
    from types import SimpleNamespace
    jjppf = pytest.importorskip("jjppf")
    rig.put(OTHER)
    _sw, rig.inverted = seed_rest.read_switches(OTHER)
    path = tmp_path / "jjp_devices.json"
    page = SimpleNamespace(devices_path=str(path), shm=rig, lock=threading.RLock(),
                           refresh_channels=lambda devices: 0)
    assert jjppf.App.watch_devices(page) is False        # the first look only remembers the file
    rig.put(MINE)
    os.utime(path, (1, 1))
    jjppf.App.watch_devices(page)
    assert rig.inverted == seed_rest.read_switches(MINE)[1]


def test_no_dump_at_all_leaves_the_idle_frame(rig):
    assert seed_rest.main(["--title", "Godfather"]) == 0
    assert not rig.seen


def test_the_boot_passes_the_title_settles_a_hidden_run_and_keeps_a_copy_per_title():
    with open(os.path.join(RIG, "watch.sh"), encoding="utf-8") as f:
        watch = f.read()
    seed, settle = watch.split("--dump-only; then")
    assert 'seed_rest.py" "${JJP_DEVICES_JSON:-/var/tmp/jjp_devices.json}" --title "$(jjp_title)"' in seed
    assert "--settle" not in seed and '--title "$(jjp_title)" --settle' in settle
    with open(os.path.join(RIG, "jjpsw_launch.sh"), encoding="utf-8") as f:
        launch = f.read()
    assert 'mv -f "$tmp" "$DUMP"\n        save_title_dump "$title"' in launch
    late = launch[launch.index("rewire_lamps() {"):launch.index("rewire_lamps_later() {")]
    assert 'save_title_dump "$(jjp_title)"' in late and '--settle --was "$DUMP.was"' in late
    assert jjpslot.saved_devices_json("X").endswith("/jjp_devices.X.json")
    assert '/jjp_devices.$1.json"' in launch


@pytest.mark.skipif(os.name == "nt", reason="runs the rig's own shell function")
def test_the_saved_copy_is_only_ever_this_titles(tmp_path):
    with open(os.path.join(RIG, "jjpsw_launch.sh"), encoding="utf-8") as f:
        src = f.read()

    def func(name):
        body = src[src.index("\n" + name + "() {"):]
        return body[:body.index("\n}\n") + 3]
    (tmp_path / "d.json").write_text(json.dumps(MINE), encoding="utf-8")
    sh = func("dump_is_this_title") + func("save_title_dump") + "save_title_dump GunsNRoses; save_title_dump Godfather\n"
    subprocess.run(["bash", "-c", sh], check=True,
                   env=dict(os.environ, DUMP=str(tmp_path / "d.json"), JJP_SAVED_DUMPS_DIR=str(tmp_path)))
    assert sorted(p.name for p in tmp_path.iterdir()) == ["d.json", "jjp_devices.Godfather.json"]


# ------------------------------------------------------------------------------- jjpdrive.py
class Table:
    path, changed = "routes.json", False

    class r:
        routes = {"left_ramp": {}}

    def __init__(self, log, logs):
        self.log, self.logs, self.shots = log, logs, 0

    def shoot(self, name):
        if name != "left_ramp":
            raise KeyError("no route %s" % name)
        self.shots += 1
        line = self.logs.get(self.shots)
        if line:
            with open(self.log, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        return 1

    def poll(self):
        pass

    def busy(self, bid=None):
        return False

    def holding(self):
        return False

    def plan(self):
        return {}


@pytest.fixture
def drive(rig, tmp_path, monkeypatch, capsys):
    """Run jjpdrive.py's steps on a fake clock; answers (exit code, its output, the table)."""
    import time
    log = tmp_path / "jjpmodes.log"
    log.write_text("RAMP hit\n", encoding="utf-8")       # from before the step: never counts
    monkeypatch.setenv("JJP_MODS_LOGFILE", str(log))
    monkeypatch.setenv("PAD_BALL_PLAN", str(tmp_path / "plan.json"))
    monkeypatch.setattr(jjpsw, "rig_use", lambda what: True)
    now = [100.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    monkeypatch.setattr(time, "sleep", lambda s: now.__setitem__(0, now[0] + max(s, 0.001)))

    def go(steps, logs=None, routes=True):
        import ballpath
        table = Table(log, logs or {}) if routes else None
        monkeypatch.setattr(ballpath, "jjp_table", lambda *a, **k: table)
        (tmp_path / "steps.txt").write_text(steps, encoding="utf-8")
        monkeypatch.setattr(sys, "argv", ["jjpdrive.py", str(tmp_path / "steps.txt")])
        with pytest.raises(SystemExit) as e:
            runpy.run_path(os.path.join(RIG, "jjpdrive.py"), run_name="__main__")
        return e.value.code, capsys.readouterr().out, table
    sys.path.insert(0, os.path.join(ROOT, "tools", "spike2_emu"))
    return go


def test_the_driver_clears_the_beams_and_says_which(rig, drive):
    rig.put(OTHER)
    seed_rest.main(["--title", "Godfather"])
    rig.put(MINE)
    rc, out, _t = drive("note hello\n")
    assert rc == 0 and reads(rig) == [] and trough(rig) == [True] * 3
    assert "rest: cleared switch_l_ramp_made, switch_scoop, switch_uturn_left_lo" in out


def test_the_driver_stops_on_another_titles_map(rig, drive, tmp_path):
    rig.put(OTHER)
    game = tmp_path / "run" / "jjpe" / "gen1" / "Godfather"
    game.mkdir(parents=True)
    (game / "game").write_text("")
    rc, _out, _t = drive("note hello\n")
    assert "is not Godfather's" in rc


def test_make_passes_on_the_try_that_counts(rig, drive):
    rig.put(MINE)
    rc, out, t = drive("make left_ramp RAMP hit\nnote next\n", {3: "RAMP hit"})
    assert rc == 0 and t.shots == 3 and "ok, try 3" in out and "== next" in out


def test_make_gives_up_after_five_and_ignores_older_lines(rig, drive):
    rig.put(MINE)
    rc, out, t = drive("make left_ramp RAMP hit\nnote next\n")
    assert rc == 1 and t.shots == 5 and "MISSED" in out and "== next" not in out


@pytest.mark.parametrize("step, routes, says", [
    ("make left_ramp RAMP hit", False, "no route file"),
    ("make left_ramp", True, "needs a route and a pattern"),
    ("make no_such RAMP hit", True, "no route no_such"),
])
def test_make_says_why_it_cannot(rig, drive, step, routes, says):
    rig.put(MINE)
    rc, out, _t = drive(step + "\n", routes=routes)
    assert rc == 1 and says in out
