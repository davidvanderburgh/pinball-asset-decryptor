"""PAD-2353: a recorded game plays along its timeline, and the emulator's own games open there too."""
import io
import json
import os
import shutil
import subprocess
import sys
import zipfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_game_timeline import START, maser_game, mark, rec, text      # noqa: E402

from pinball_decryptor.core import flight_record as F                  # noqa: E402
from pinball_decryptor.core import game_timeline as T                  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(HERE, "pinball_decryptor", "webui", "static")
RIG = os.path.join(HERE, "tools", "spike2_emu")


def read(*parts):
    with open(os.path.join(HERE, *parts), encoding="utf-8") as f:
        return f.read()


def a_game(start, title="ac_dc_remastered", live=True):
    """A one ball game: 1000 at 2 s and 2500 at 4 s (written as they came when *live*), the ball ending at 6 s."""
    blob = rec(0, F.SESSION, F.FORMAT, 0, F.MAGIC, start - 1)
    program = "/games/%s/game" % title if title else ""
    for i in range(0, len(program), 8):
        blob += text("E", i // 8, program[i:i + 8])
    blob += mark(1000, F.MARK_GAME_START, 1, start) + mark(1100, F.MARK_BALL_START, 1, 1)
    if live:
        blob += rec(3000, F.SCORE, 1, 0, 1000) + rec(5000, F.SCORE, 1, 0, 2500)
    blob += rec(7000, F.SCORE, 1, 0, 2500) + mark(7000, F.MARK_BALL_END, 1, 1) + mark(7100, F.MARK_GAME_OVER, 1)
    return blob


def rigs_zip(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for n, blob in files.items():
            z.writestr(n, blob)
    return out.getvalue()


SWITCHES = "1 1 0 8 SERVICE SELECT\n2 9 0 3 LEFT ORBIT\n"


# ---- the builder ------------------------------------------------------------------------------------------------

def only(blob):
    b = T.Bundle(origin="a test", history={"%d-000.rec" % (START - 1): blob})
    (g,) = T.games(b)
    return T.build(b, g["key"])


def test_the_scores_have_a_lane_of_their_own_and_are_told_as_they_changed():
    tl = only(a_game(START))
    assert tl["scores"] == [[2000, 1, 1000], [4000, 1, 2500]]
    assert [(e[0], e[2], e[3]) for e in tl["events"] if e[1] == "score"] == [
        (2000, "Player 1", "1,000"), (4000, "Player 1", "2,500")]
    assert not [e for e in tl["events"] if e[1] == "mark" and e[2].startswith("Player")]
    assert not [n for n in tl["notes"] if "score" in n]
    page = T.page_state(tl)
    assert page["scores"] == tl["scores"] and "score" in [x["id"] for x in page["lanes"]]
    json.dumps(page)


def test_an_older_recording_says_its_scores_came_at_each_balls_end():
    tl = only(a_game(START, live=False))
    assert tl["scores"] == [[6000, 1, 2500]]
    assert "This game's scores were recorded at the end of each ball only." in tl["notes"]


# ---- the emulator's games ---------------------------------------------------------------------------------------

def test_every_rigs_games_are_one_list_and_each_is_read_with_its_own_rigs_files():
    b = T.from_rigs(rigs_zip({
        "spike2-0/dump/pad_history/%d-001.rec" % (START - 1): maser_game(),
        "spike3-6/dump/pad_history/%d-000.rec" % (START + 499): a_game(START + 500),
        "spike3-6/dump/mode.log": "    8000 [My Mode] hello\n",
        "spike3-6/tables/game/switch_list.txt": SWITCHES}))
    gl = T.games(b)
    assert [(g["key"][:2], g["title"]) for g in gl] == [("0:", "godzilla_le 1.16"), ("1:", "ac_dc_remastered")]
    key = gl[1]["key"]
    names = T.names_of(b, key)
    assert "LEFT ORBIT" in names["switch"].values()
    tl = T.build(b, key, names)
    assert tl["key"] == key and tl["summary"]["scores"] == [2500]
    assert T.page_state(tl)["origin"] == "the emulator on this computer"
    # the other rig's game does not get this rig's log, and the replay gets the one rig's files only
    assert not [e for e in T.build(b, gl[0]["key"])["events"] if "hello" in e[3]]
    with zipfile.ZipFile(io.BytesIO(T.history_zip(T.part_of(b, key)[0]))) as z:
        assert z.namelist() == ["dump/pad_history/%d-000.rec" % (START + 499)]


def test_the_switch_names_of_another_title_are_never_used():
    b = T.from_rigs(rigs_zip({
        "spike3-6/dump/pad_history/%d-000.rec" % (START - 1): a_game(START, "another_game"),
        "spike3-6/dump/pad_history/%d-000.rec" % (START + 499): a_game(START + 500),
        "spike3-6/tables/game/switch_list.txt": SWITCHES}))
    old, new = T.games(b)
    assert "LEFT ORBIT" in T.names_of(b, new["key"])["switch"].values()
    assert "LEFT ORBIT" not in T.names_of(b, old["key"])["switch"].values()


def test_a_rigs_last_tables_are_not_used_for_a_game_with_no_title():
    b = T.from_rigs(rigs_zip({
        "spike3-6/dump/pad_history/%d-000.rec" % (START - 1): a_game(START, ""),
        "spike3-6/tables/game/switch_list.txt": SWITCHES}))
    (g,) = T.games(b)
    assert not T.names_of(b, g["key"])["switch"]


@pytest.mark.parametrize("blob, words", [(b"", "Is the emulator set up"), (rigs_zip({}), "hasn't recorded a game")])
def test_no_emulator_and_no_games_are_said(blob, words):
    with pytest.raises(T.TimelineError, match=words):
        T.from_rigs(blob)


def test_a_key_that_is_not_there_is_said():
    b = T.from_rigs(rigs_zip({"spike2-0/dump/pad_history/%d-001.rec" % (START - 1): maser_game()}))
    for key in ("7:f0.0", "x", "f0.0"):
        with pytest.raises(T.TimelineError):
            T.build(b, key)


@pytest.mark.skipif(sys.platform == "win32", reason="the rig's script runs in the emulator's Linux")
def test_the_rig_script_packs_every_rigs_newest_games(tmp_path):
    home, s3 = tmp_path / "home", tmp_path / "s3"

    def put(path, blob):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(blob)
    for i in range(4):
        put(home / "spike2root/dump/pad_history" / ("%d-000.rec" % (START + i * 100)), a_game(START + i * 100 + 1))
    put(home / "spike2root/dump/pad_history/notes.txt", b"no")
    put(home / "padslots/3/upper/dump/pad_history" / ("%d-000.rec" % (START + 1000)), a_game(START + 1001))
    put(home / "padslots/3/root/dump/pad_history" / ("%d-000.rec" % (START + 1000)), a_game(START + 1001))
    put(s3 / "slot6/connectivity.up/dump/pad_history" / ("%d-000.part" % (START + 2000)), a_game(START + 2001))
    put(s3 / "slot6/tables/game/switch_list.txt", SWITCHES.encode())
    put(s3 / "slot6/tables/game/huge.txt", b"x")
    r = subprocess.run(["bash", os.path.join(RIG, "rec_games.sh"), "2"], stdout=subprocess.PIPE, timeout=60,
                       env=dict(os.environ, PAD_HOME=str(home), PAD_S3_SLOTS=str(s3)))
    with zipfile.ZipFile(io.BytesIO(r.stdout)) as z:
        names = sorted(z.namelist())
    assert names == sorted(["spike2-0/dump/pad_history/%d-000.rec" % (START + 200),
                            "spike2-0/dump/pad_history/%d-000.rec" % (START + 300),
                            "spike2-3/dump/pad_history/%d-000.rec" % (START + 1000),
                            "spike3-6/dump/pad_history/%d-000.part" % (START + 2000),
                            "spike3-6/tables/game/switch_list.txt"])
    assert len(T.games(T.from_rigs(r.stdout))) == 4


def test_both_eras_record_the_score_as_it_changes_and_spike_3_records_by_itself():
    c = read("tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")
    assert "#define REC_SCORES_MS 100u" in c and c.count("rec_scores(") >= 3
    sh = read("tools", "spike3_emu", "s3run.sh")
    assert 'export REC_SRC=' in sh and "PAD_S3_REC=0 leaves it out" in sh


# ---- the player -------------------------------------------------------------------------------------------------

PLAY = r"""
let queue = [], now = 0;
const frame = (f) => { queue.push(f); return queue.length; };
const run = (ms) => { now += ms; const q = queue; queue = []; q.forEach((f) => f(now)); };
const out = {};
const pl = makePlayer({ lo: -1000, hi: 60000, frame, drop: () => { queue = []; } });
const said = [];
pl.watch((t, was, how) => said.push([Math.round(t), Math.round(was), how]));
for (const speed of [1, 8]) {
  pl.setSpeed(speed); pl.play(); run(16);
  const from = now; let n = 0;
  while (pl.playing && n++ < 1e5) run(16);
  out["wall" + speed] = now - from; out["end" + speed] = pl.t;
}
// every step starts where the last one ended, so no event is passed over
const steps = said.filter((s) => s[2] === "play");
out.gaps = steps.filter((s, i) => i && steps[i - 1][0] !== s[1] && s[1] !== -1000).length;
pl.seek(1e9); out.past = pl.t; pl.seek(-1e9); out.before = pl.t;
pl.setSpeed(1); pl.play(); run(16); run(16); const a = pl.t; run(60000); out.stall = pl.t - a;
pl.hold(true); pl.seek(30000); run(16); run(16); out.held = pl.t; pl.hold(false); run(16); run(16); out.letgo = pl.t;
pl.pause(); run(16); out.paused = pl.t;
const p = { summary: { players: 2 }, scores: [[100, 1, 50], [300, 2, 70], [500, 1, 90]], events: [
  [0, "mark", "Ball 1", "ball 1 started"], [10, "switch", "Trough", "opened"], [100, "switch", "Orbit", "closed"],
  [120, "switch", "Orbit", "opened"], [120, "coil", "Kick", "fired (power 255/0)"], [150, "coil", "Kick", "off"],
  [160, "coil", "Idle", "off"], [900, "mark", "Game", "game over"]] };
const ix = indexOf(p);
out.trough = [5, 10, 800].map((t) => closedAt(ix.switches.get("Trough"), t));
out.orbit = [99, 100, 119, 120].map((t) => closedAt(ix.switches.get("Orbit"), t));
out.kick = [119, 120, 369, 370].map((t) => litAt(ix.coils.get("Kick").hits, t, 250));
out.coils = [...ix.coils.keys()];
out.score = [99, 100, 499, 500].map((t) => scoreAt(ix.players.get(1), t));
out.ball = [-1, 0, 900].map((t) => ballAt(ix, t));
out.between = [between(ix, 10, 120), between(ix, 120, 120)];
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_player_keeps_the_games_time_and_says_what_was_on():
    with open(os.path.join(STATIC, "js", "core", "timeplay.js"), encoding="utf-8") as f:
        src = f.read()
    r = subprocess.run(["node", "--input-type=module"], input=src + PLAY, capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout)
    assert abs(o["wall1"] - 61000) <= 16 and abs(o["wall8"] - 61000 / 8) <= 16
    assert o["end1"] == o["end8"] == 60000 and o["gaps"] == 0
    assert (o["past"], o["before"]) == (60000, -1000)
    assert o["stall"] == 250                                    # a window that was hidden goes on from there
    assert o["held"] == 30000 and o["letgo"] == 30016 and o["paused"] == o["letgo"]
    assert o["trough"] == [True, False, False] and o["orbit"] == [False, True, True, False]
    assert o["kick"] == [False, True, True, False] and o["coils"] == ["Kick"]
    assert o["score"] == [0, 50, 50, 90] and o["ball"] == ["", "Ball 1", "Game over"]
    assert o["between"] == [[2, 5], [5, 5]]


# ---- the page ---------------------------------------------------------------------------------------------------

def test_the_page_has_play_a_playhead_to_drag_and_stands_still_when_asked():
    js = read("pinball_decryptor", "webui", "static", "js", "tabs", "game_timeline.js")
    assert 'role="slider"' in js and 'aria-label="Playhead"' in js
    assert "disabled=${still}" in js and "if (still && player) player.pause()" in js
    assert 'how !== "play" || still' in js                      # no flashes either
    for f in ("game_timeline.js", "network.js", "emulate_mreplay.js"):
        assert "network.timeline_open_emulator" in read("pinball_decryptor", "webui", "static", "js", "tabs", f)
