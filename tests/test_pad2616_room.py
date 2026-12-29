"""PAD-2616: the drawn room on the Network tab's Room lights page: what the emulated run says, who writes the word that makes
it, how the page follows it, and the light it shows."""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time

import pytest

from pinball_decryptor.core import room_lights as RL
from tests.webui_harness import web_app

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(REPO, "tools", "spike2_emu")
JS = os.path.join(REPO, "pinball_decryptor", "webui", "static", "js", "tabs")
linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the emulators' own side is Linux")


def _read(*path):
    with open(os.path.join(REPO, *path), encoding="utf-8") as f:
        return f.read()


# ---- the light -------------------------------------------------------------------------------------------------------
LIGHT = """
import { RoomLight, shown, rgbOf } from "./room_light.mjs";
const looks = %s;
const say = (o) => console.log(JSON.stringify(o));
const G = { playing: false, multiball: false, shot: "", shots: 0, shotAge: 1e9 };
const run = (still, steps) => { const l = new RoomLight({ still }); return steps.map(([s, t]) => l.at(looks, { ...G, ...s }, t)); };
%s
"""


def _js(tmp_path, body, looks=None):
    node = shutil.which("node")
    if not node:
        pytest.skip("node")
    shutil.copy(os.path.join(JS, "room_light.js"), tmp_path / "room_light.mjs")
    (tmp_path / "t.mjs").write_text(LIGHT % (json.dumps(looks or RL.default()["looks"]), body), encoding="utf-8")
    r = subprocess.run([node, str(tmp_path / "t.mjs")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return [json.loads(x) for x in r.stdout.splitlines()]


def test_the_room_shows_what_a_real_light_would(tmp_path):
    P, M, J = "{playing:true}", "{playing:true,multiball:true}", "{playing:true,shot:'jackpot',shots:1,shotAge:0}"
    out = _js(tmp_path, "say(run(false, [[{},0],[%s,100],[%s,1200],[%s,3000],[%s,3010],[%s,3600],[%s,3800],[%s,5000],[%s,6600],"
              "[{},7000],[{},9000]]));" % (P, P, J, J.replace("shotAge:0", "shotAge:10"), J, J.replace("shotAge:0", "shotAge:800"),
                                           M.replace("}", ",shots:1}"), M.replace("}", ",shots:1}")))[0]
    keys = [x["key"] for x in out]
    assert keys == ["over", "playing", "playing", "jackpot", "jackpot", "jackpot", "playing", "multiball", "multiball", "over", "over"]
    assert out[0]["level"] == RL.NORMAL["level"] if hasattr(RL, "NORMAL") else out[0]["level"] == 60
    assert out[2]["level"] == 25 and out[2]["rgb"] == out[0]["rgb"]             # a dimmed light keeps its own color
    assert out[3]["level"] == 100 and out[3]["rgb"] == [1, 1, 1]                # a flash does not fade in
    assert out[8]["level"] < 30 and abs(out[8]["rgb"][2] - 1) < 0.01            # a pulse goes down to a quarter
    assert out[9]["level"] != 60 and out[10]["level"] == 60 and not out[10]["moving"]


def test_jackpots_never_strobe(tmp_path):
    """Thirty a second for four seconds: the light is steady while they last, and one that is told late is not shown."""
    out = _js(tmp_path, """
      const l = new RoomLight(), seen = [];
      for (let t = 0; t < 4000; t += 33) seen.push(l.at(looks, { playing: true, shot: "jackpot", shots: 1 + t / 33, shotAge: 0 }, t).key);
      let starts = 0; seen.forEach((k, i) => { if (k === "jackpot" && seen[i - 1] !== k) starts++; });
      say(starts);
      say(new RoomLight().at(looks, { playing: true, shot: "tilt", shots: 1, shotAge: 5000 }, 9000).key);
      const both = new RoomLight(), mixed = [];
      for (let t = 0; t < 4000; t += 33) mixed.push(both.at(looks, { playing: true, shot: (t / 33) % 2 ? "jackpot" : "tilt", shots: 1 + t / 33, shotAge: 0 }, t).key);
      say(mixed.filter((k, i) => i && k !== mixed[i - 1]).length);""")
    assert out[0] <= 6 and out[1] == "playing" and out[2] <= 8, out


def test_a_moment_picked_on_the_page(tmp_path):
    looks = RL.default()["looks"]
    looks["multiball"] = dict(looks["multiball"], look="nothing")
    out = _js(tmp_path, """
      const l = new RoomLight(), at = (t) => l.at(looks, shown("jackpot", t), t).key;
      say([at(0), at(1600), at(2600)]);
      say(new RoomLight().at(looks, shown("multiball", 0), 0).key);
      const h = new RoomLight(); h.at(looks, { hold: "tilt" }, 0);
      say(h.at({ ...looks, tilt: { ...looks.tilt, level: 90 } }, { hold: "tilt" }, 3000).level);
      say(new RoomLight({ still: true }).at(looks, { hold: "tilt" }, 5));""", looks)
    assert out[0] == ["playing", "jackpot", "playing"]
    assert out[1] == "playing"                              # a moment that does nothing leaves what was there
    assert out[2] == 90                                     # the slider: at once
    assert out[3]["level"] == 40 and not out[3]["moving"]   # reduced motion: no fade


# ---- what the app hears ----------------------------------------------------------------------------------------------
def test_what_the_game_said_adds_up():
    r = RL.RoomRun()
    for line in ("run", "old ready", "old playing", "old jackpot", "now multiball on"):
        r.hear(line)
    assert r.state() == {"known": "run", "ready": True, "playing": True, "multiball": True, "shot": "", "shots": 0}
    assert r.hear("now jackpot") and r.hear("now jackpot") and r.state()["shots"] == 2
    assert r.hear("now over") and not (r.playing or r.multiball) and r.ready
    assert not r.hear("nonsense") and not r.hear("") and r.hear("none") and not r.ready


# ---- the emulators' own side -----------------------------------------------------------------------------------------
@linux
def test_only_a_run_is_told_and_its_log_is_followed(tmp_path):
    env = dict(os.environ, PAD_ROOM_DIR=str(tmp_path / "marks"))
    rig, stage, log = tmp_path / "rig", tmp_path / "stage", tmp_path / "game.log"
    stage.mkdir()
    kept = tmp_path / "kept.cfg"
    kept.write_text("feed http://127.0.0.1/s")              # no last newline, and a link into a cache
    os.link(kept, stage / "scorefeed.cfg")
    log.write_text("room: playing\n")                       # the run before's

    def sh(line):
        subprocess.run(["bash", "-c", '. "%s/rig_room.sh"; %s' % (RIG, line)], env=env, check=True, timeout=30)

    p = subprocess.Popen([sys.executable, os.path.join(RIG, "room_follow.py"), str(rig)], env=env, stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, text=True)
    got = []
    threading.Thread(target=lambda: got.extend(iter(p.stdout.readline, "")), daemon=True).start()

    def until(*lines):
        end = time.time() + 15
        while [x.strip() for x in got] != list(lines):
            assert time.time() < end, (got, lines)
            time.sleep(0.02)

    until("none")
    sh('room_stage "%s" "%s" "%s"' % (rig, stage, log))
    assert kept.read_text() == "feed http://127.0.0.1/s"
    assert (stage / "scorefeed.cfg").read_text().split() == ["feed", "http://127.0.0.1/s", "room"]
    until("none", "run")
    with open(log, "a") as f:
        f.write("12.3 [mode] room: ready\nroom: jack")
    until("none", "run", "now ready")
    with open(log, "a") as f:
        f.write("pot\nroom: jackpots are fun\nroom: over\n")
    until("none", "run", "now ready", "now jackpot", "now over")
    sh('room_clear "%s"' % rig)
    until("none", "run", "now ready", "now jackpot", "now over", "none")
    p.stdin.close()                                         # the app closed the page
    assert p.wait(timeout=10) == 0


def test_a_card_is_never_told():
    """The word is the emulators' own: nothing in the app writes it into a scorefeed.cfg."""
    assert "room" not in RL.cfg_lines(dict(RL.default(), on=True, lights=[RL.new_light("wled", "192.168.1.50", "")]))
    bad = []
    for path in glob.glob(os.path.join(REPO, "pinball_decryptor", "**", "*.py"), recursive=True):
        with open(path, encoding="utf-8") as f:
            if re.search(r"""["'](\\n)?room\\n["']""", f.read()):
                bad.append(path)
    assert not bad
    for path in glob.glob(os.path.join(REPO, "tools", "**", "*.sh"), recursive=True):
        with open(path, encoding="utf-8", errors="replace") as f:
            assert "echo room" not in f.read() or path.endswith("rig_room.sh"), path


def test_every_emulator_has_its_side():
    for rig in ("spike2_emu", "spike3_emu", "cgc_emu", "cgcpf_emu", "jjp_emu", "bof_emu", "pb_emu", "pbio_emu", "ap_emu", "dp_emu",
                "spooky_emu", "spooky_emu/proc"):
        assert "room_follow.py" in _read("tools", *rig.split("/"), "roomwatch.sh"), rig
        run = _read("tools", *rig.split("/"), "s3run.sh" if rig == "spike3_emu" else "run_game.sh")
        assert re.search(r"^\s*(\[.*&& )?room_clear|room_clear ", run, re.M) and "room_stage " in run, rig


# ---- the staged copy -------------------------------------------------------------------------------------------------
def test_the_staged_copy_says_how_a_jackpot_is_known(tmp_path):
    from pinball_decryptor.plugins.mode_feed import ModeFolderFeed, _JS

    class Feed(ModeFolderFeed):
        def __init__(self, sounds):
            self.sounds = sounds

        def _cm(self):
            return self

        def load_port(self, label):
            return {"sounds": self.sounds}

    sounds = ["se_jackpot_shout", "se_other"]
    assert _JS.lines(_JS.pick(sounds))
    cfg = tmp_path / "scorefeed.cfg"
    Feed(sounds).room_into("x", str(tmp_path))
    first = cfg.read_text()
    assert first.startswith("jackpot sound") and "light" not in first
    Feed(sounds).room_into("x", str(tmp_path))
    assert cfg.read_text() == first                         # once
    cfg.write_text("off")
    Feed(sounds).room_into("x", str(tmp_path))
    assert cfg.read_text() == "off\n" + first
    cfg.unlink()
    Feed([]).room_into("x", str(tmp_path))
    assert not cfg.exists()                                 # a game with none to tell


# ---- the page --------------------------------------------------------------------------------------------------------
class _Follower:
    """The emulator's roomwatch.sh."""

    def __init__(self, cmd, **_kw):
        self.cmd, self.shut, self.lines, self.more = cmd, False, [], threading.Condition()
        self.stdout, self.stdin = iter(self._next, None), self

    def say(self, *lines):
        with self.more:
            self.lines += [x + "\n" for x in lines]
            self.more.notify_all()

    def _next(self):
        with self.more:
            self.more.wait_for(lambda: self.lines or self.shut, 20)
            return self.lines.pop(0) if self.lines else None

    def close(self):
        with self.more:
            self.shut = True
            self.more.notify_all()

    def wait(self, timeout=None):
        return 0


def _until(w, ok):
    end = time.time() + 15
    while time.time() < end:
        w.drain()
        if ok(w.state("network")["room"]):
            return w.state("network")["room"]
        time.sleep(0.02)
    raise AssertionError(w.state("network")["room"])


def test_the_page_follows_a_run(tmp_path, monkeypatch):
    from tests.test_webui_modes import _card_project, _project
    made = []

    def popen(cmd, **kw):
        made.append(_Follower(cmd, **kw))
        return made[-1]

    with web_app(tmp_path, mfr="stern") as w:
        _project(w, _card_project(tmp_path / "le", "godzilla_le-1_16_0.raw"))
        net, emu, modes = (w.window.service(k) for k in ("network", "emulate", "modes"))
        monkeypatch.setattr(net, "_room_popen", popen, raising=False)
        monkeypatch.setattr(net, "_room_cmd", lambda _emu: ["roomwatch"])
        w.call("ui.select_tab", "network")
        w.call("network.open_sub", "lights")
        assert _until(w, lambda r: r)["up"] is False and not made
        asked = []
        monkeypatch.setattr(modes, "on_try", lambda **kw: asked.append(kw) or True)
        assert w.call("network.room_start") is True and asked == [{"room": True}]
        assert w.state("network")["sub"] == "lights" and "starting" in w.state("network")["room"]["note"]
        emu._last_up = True
        w.run(net._room_look)
        _until(w, lambda r: made and r["up"])
        made[0].say("run", "now ready", "now playing", "now jackpot", "now multiball on")
        st = _until(w, lambda r: r["multiball"])
        assert st["ready"] and st["playing"] and st["shot"] == "jackpot" and st["shots"] == 1 and st["note"] == ""
        assert w.call("network.room_start") is False        # one is up already
        w.call("network.open_sub", "")                      # another page: nobody listens
        end = time.time() + 10
        while not made[0].shut and time.time() < end:
            time.sleep(0.02)
        assert made[0].shut
        emu._last_up = False
        w.call("network.open_sub", "lights")
        assert _until(w, lambda r: not r["up"])["playing"] is False and len(made) == 1


def test_a_start_that_fails_is_said(tmp_path, monkeypatch):
    from tests.test_webui_modes import _card_project, _project
    with web_app(tmp_path, mfr="stern") as w:
        _project(w, _card_project(tmp_path / "le", "godzilla_le-1_16_0.raw"))
        w.call("ui.select_tab", "network")
        w.call("network.open_sub", "lights")
        monkeypatch.setattr(w.window.service("modes"), "on_try", lambda **_kw: False)
        w.window.service("modes").set(tryit_line="the card is not there")
        assert w.call("network.room_start") is False
        assert w.state("network")["room"]["note"] == "The card is not there."


def test_a_start_reads_the_project_the_modes_tab_never_showed(tmp_path, monkeypatch):
    """The Modes tab reads a project when it comes forward: with the room opened first it had read none, and refused."""
    from tests.test_webui_modes import _card_project
    folder = str(_card_project(tmp_path / "le", "godzilla_le-1_16_0.raw"))
    settings = {"last_manufacturer": "stern", "manufacturers": {"stern": {"extract_output": folder, "write_assets": folder}}}
    with web_app(tmp_path, mfr="stern", settings=settings) as w:
        modes, net = w.window.service("modes"), w.window.service("network")
        modes._platform = "win32"                           # on a Mac Try it says no before it gets as far as this
        w.call("ui.select_tab", "network")
        w.call("network.open_sub", "lights")
        tried = []
        monkeypatch.setattr(modes, "_try_fn", lambda prepare: tried.append(1) or (True, ""))
        monkeypatch.setattr(modes, "_probing", {"a card"})
        assert w.call("network.room_start") is True and not tried
        assert "Reading which game" in w.state("network")["room"]["note"]
        modes._probing.clear()
        w.run(net._room_look)
        assert tried == [1] and "starting" in w.state("network")["room"]["note"]


def test_spike_3_finds_the_room_script_from_its_inner_shell():
    """s3run.sh hands its second half to a new bash as text: that one knows no folder of its own, only what is exported."""
    text = open(os.path.join(REPO, "tools", "spike3_emu", "s3run.sh"), encoding="utf-8").read()
    inner = text.split("<<'INNER' &", 1)[1].split("\nINNER\n", 1)[0]
    assert '. "$ROOM_SRC"' in inner and "$S/" not in inner and "BASH_SOURCE" not in inner
    assert 'export ROOM_SRC="$S/../spike2_emu/rig_room.sh"' in text.split("<<'INNER' &", 1)[0]
