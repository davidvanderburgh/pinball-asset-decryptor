"""PAD-2679: the bot's games on the playfield where the emulator rolls no ball: Spike 3, JJP, Spooky, BoF and the others."""
import base64
import copy
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
from types import SimpleNamespace as N

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import test_pad2554_mode_bot as T  # noqa: E402

from pinball_decryptor.core import mode_bot as MB  # noqa: E402
from pinball_decryptor.core import mode_bot_run as MR  # noqa: E402
from pinball_decryptor.core import shot_places as SP  # noqa: E402
from pinball_decryptor.core import shot_ways as SW  # noqa: E402
from pinball_decryptor.webui import modes_bot as WB  # noqa: E402
from pinball_decryptor.webui.modes_balance import BalanceMixin  # noqa: E402
from pinball_decryptor.webui import modes_bot_pages as BP  # noqa: E402

JS = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "core", "shotpath.js")
MAKERS = ("jjp", "spooky", "bof", "pb", "ap", "dp")
ART = "data:image/png;base64,AAAA"


def games():
    """One port a game that has places, and its field."""
    seen = {}
    for m in MAKERS:
        for port in SP.ports(m):
            f = SP.field(port)
            if f["placed"] and f["aim"]:
                seen.setdefault((m, port["game"]), f)
    return seen


GAMES = games()


def shots_of(f):
    return sorted({s for i in f["inserts"] for s in i["shots"]} | set(f["ways"]))


def test_every_maker_the_ticket_names_has_a_game_to_draw():
    assert {m for m, _g in GAMES} == set(MAKERS)
    assert {"Wonka", "GunsNRoses", "Godfather", "halloween_78", "ultraman", "dune", "winchester"} <= {g for _m, g in GAMES}


@pytest.mark.parametrize("key", sorted(GAMES), ids=lambda k: k[1])
def test_the_lines_stay_on_the_playfield_and_end_at_the_shot(key):
    f = GAMES[key]
    lines = {s: SW.way(f, s) for s in shots_of(f)}
    assert sum(map(bool, lines.values())) >= 9
    for s, line in lines.items():
        for x, y in line:
            assert 0 <= x <= f["w"] and 0 <= y <= f["h"], (s, x, y)
        if line and s not in f["ways"]:
            assert any(s in i["shots"] and abs(i["x"] - line[-1][0]) < 0.11 and abs(i["y"] - line[-1][1]) < 0.11 for i in f["inserts"])
        short = SW.miss(f, s)
        assert bool(short) == bool(line)
        if line:
            assert short[0] == line[0] and short[-1] != line[-1]
    out = SW.lost(f)
    assert out[-1][1] == f["h"] and out[0][1] < out[-1][1]


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
def test_a_line_is_the_one_the_playfield_page_draws(tmp_path):
    asked = [dict(pf={"inserts": f["inserts"], "aim": f["aim"]}, shot=s) for f in GAMES.values() for s in shots_of(f)]
    (tmp_path / "asked.json").write_text(json.dumps(asked), encoding="utf-8")
    shutil.copy(JS, tmp_path / "shotpath.mjs")
    (tmp_path / "run.mjs").write_text(
        "import { aimFor, pathTo } from './shotpath.mjs'; import fs from 'fs';\n"
        "const out = JSON.parse(fs.readFileSync('asked.json', 'utf8')).map(({pf, shot}) => {\n"
        "  const a = aimFor(pf, { kind: 'shot', name: shot }); return a.to ? pathTo(a.from, a.to) : ''; });\n"
        "console.log(JSON.stringify(out));", encoding="utf-8")
    got = json.loads(subprocess.run(["node", "run.mjs"], cwd=tmp_path, capture_output=True, text=True, check=True).stdout)
    for one, d in zip(asked, got):
        line = SW.way(dict(one["pf"], ways={}), one["shot"])
        assert bool(line) == bool(d), one["shot"]
        if d:
            n = [float(v) for v in re.findall(r"-?[\d.]+", d)]
            assert line[0] == pytest.approx(n[:2], abs=0.11) and line[-1] == pytest.approx(n[4:], abs=0.11)
            half = [(n[i] + 2 * n[2 + i] + n[4 + i]) / 4 for i in (0, 1)]
            assert line[SW.STEPS // 2] == pytest.approx(half, abs=0.2)


def test_the_real_routes_start_at_a_flipper_and_end_at_their_switch():
    for g in ("Wonka", "Godfather"):
        data = SP.places(g)
        assert len(data["ways"]) >= 10
        tips = [b["up"] for b in data["flippers"].values()]
        for name, line in data["ways"].items():
            assert any(abs(line[0][0] - t[0]) < 0.2 and abs(line[0][1] - t[1]) < 0.2 for t in tips), name
            assert line[-1] == pytest.approx(data["switches"][name], abs=0.2), name


def field():
    return copy.deepcopy(GAMES[("bof", "dune")])


def test_steps_get_their_lines_on_a_copy():
    f, own = field(), [[1, 2], [3, 4]]
    a, b = [s for s in shots_of(f) if SW.way(f, s)][:2]

    def step(aim, how, made=None, path=()):
        return {"aim": aim, "how": how, "made": made, "counted": False, "path": list(path)}
    game = {"n": 1, "steps": [step(a, "hit", a), step(a, "stray", b), step(a, "soft"), step(a, "drain"), step("Start", "press"),
                              step(a, "hit", a, own), step("nowhere", "hit", "nowhere")]}
    was = copy.deepcopy(game)
    got = [s["path"] for s in SW.steps(f, game)["steps"]]
    assert got == [SW.way(f, a), SW.way(f, b), SW.miss(f, a), SW.lost(f), [], own, []]
    assert game == was and SW.steps(f, None) is None


def pic(f, k=1.25, dx=7, dy=-9, off=0.0):
    names = sorted(f["switches"])[:12]
    at = {n: [f["switches"][n][0] * k + dx + (off if i % 2 else -off), f["switches"][n][1] * k * 1.1 + dy] for i, n in enumerate(names)}
    return {"size": [round(f["w"] * k), round(f["h"] * k * 1.1)], "at": at, "art": ART}


def test_the_field_is_laid_on_the_rigs_own_picture():
    f = field()
    p = pic(f)
    got = SW.on_picture(f, p)
    assert (got["w"], got["h"], got["art"]) == (*p["size"], ART)
    for n, at in p["at"].items():
        assert got["switches"][n] == pytest.approx(at, abs=0.2)
    s = next(s for s in shots_of(f) if SW.way(f, s))
    x, y = SW.way(f, s)[-1]
    assert SW.way(got, s)[-1] == pytest.approx([x * 1.25 + 7, y * 1.375 - 9], abs=0.3)
    assert f == field()


def test_a_picture_that_does_not_line_up_is_not_used():
    f = field()
    assert SW.on_picture(f, pic(f, off=40)) is None
    few = pic(f)
    few["at"] = dict(list(few["at"].items())[:3])
    assert SW.on_picture(f, few) is None
    assert SW.on_picture(f, {"size": [1, 1], "at": {}}) is None and SW.on_picture(f, None) is None


def test_the_can_line_may_carry_a_picture_and_nothing_else():
    at = {"size": [300, 600], "at": {"a": [1, 2]}}
    assert MR.field_of({"field": at}) == at                               # Spike 2's, as before
    assert MR.field_of({"field": dict(at, art=ART)}) == dict(at, art=ART)
    for bad in ("", 3, "http://x/y.png", "data:text/html;base64,AAAA", 'data:image/png;base64,AA"><b', ART + "A" * SW.ART_MAX):
        assert MR.field_of({"field": dict(at, art=bad)}) is None


# ---------------------------------------------------------------- the page
class Page:
    """The bot's page of a maker, with a mode about ``shots``."""

    def __init__(self, f, art=None):
        self.f, self.art = f, art

    def open(self):
        return "m", {}, "p"

    def offered(self):
        return True

    def aimed(self, _job):
        if isinstance(self.f, Exception):
            raise self.f
        return self.f

    def picture(self, _job):
        return self.art


def shown(monkeypatch, page, helper=None, played=None):
    bot = type("Tab", (BalanceMixin, WB.BotMixin), {})()       # as the Modes tab has them
    kept = {}
    bot.set, bot.get, bot.window = lambda **kw: kept.update(kw), kept.get, N(current_mfr=None)
    monkeypatch.setattr(WB, "page_of", lambda _t: page)
    shots = [s for s in shots_of(field()) if SW.way(field(), s)][:2]
    program = {"scripts": [{"hat": {"kind": "shot", "shot": shots[0], "when": "running"}, "do": [{"op": "end_mode", "won": True}]}]}
    job = {"slug": "m", "name": "M", "state": "done", "text": "", "n": 1, "plays": 1, "skill": "average", "report": None,
           "watch": False, "note": "", "program": program, "shots": shots, "field": helper, "art": None, "page": page,
           "profile": None, "fleet": None, "run": None, "balance": None, "rep": N(game=lambda _n: copy.deepcopy(played))}
    job["aimed"] = bot._bot_aimed(job)
    bot._bot, bot._bot_kept = job, {("p", "m"): job}
    bot._bot_show()
    return bot, kept["bot"], shots


def game_of(shot):
    return {"n": 1, "steps": [{"aim": shot, "how": "hit", "made": shot, "counted": True, "path": []}]}


def test_a_maker_without_a_picture_gets_the_outline(monkeypatch):
    s = [s for s in shots_of(field()) if SW.way(field(), s)][0]
    bot, now, _shots = shown(monkeypatch, Page(field()), played=game_of(s))
    assert now["drawn"] is True
    got = bot.bot_field()
    assert got["art"] == "" and got["aimed"] is True and (got["w"], got["h"]) == (310, 670) and got["marks"] and s in got["at"]
    path = bot.bot_game(1)["steps"][0]["path"]
    assert path == SW.way(field(), s) and got["at"][s] == path[-1]


def test_the_helpers_picture_is_used_and_no_marks_over_it(monkeypatch):
    s = [s for s in shots_of(field()) if SW.way(field(), s)][0]
    p = pic(field())
    bot, now, _shots = shown(monkeypatch, Page(field()), helper=p, played=game_of(s))
    got = bot.bot_field()
    assert now["drawn"] and got["art"] == ART and [got["w"], got["h"]] == p["size"] and got["marks"] == [] and got["aimed"]
    assert bot.bot_game(1)["steps"][0]["path"][-1] == got["at"][s]


def test_the_apps_picture_is_used_when_it_has_the_shape(monkeypatch):
    f = field()
    bot, _now, _s = shown(monkeypatch, Page(f, {"art": ART, "w": f["w"] * 2, "h": f["h"] * 2}))
    assert bot.bot_field()["art"] == ART
    bot, _now, _s = shown(monkeypatch, Page(f, {"art": ART, "w": 600, "h": 600}))
    assert bot.bot_field()["art"] == ""


def test_no_places_keeps_the_words(monkeypatch):
    empty = dict(field(), inserts=[], ways={})
    for f in (None, empty, ValueError("no port")):
        played = game_of("x")
        bot, now, _s = shown(monkeypatch, Page(f), played=played)
        assert now["drawn"] is False and bot.bot_field() is None and bot.bot_game(1) == played


def test_spike_2_draws_what_its_helper_says(monkeypatch):
    """The paths of the ball itself: nothing is filled in, also not for a shot that came without one."""
    helper = {"size": [310, 670], "at": {"a": [5, 6]}}
    played = game_of(shots_of(field())[0])
    bot, now, _s = shown(monkeypatch, Page(field(), {"art": ART, "w": 310, "h": 670}), helper=helper, played=played)
    assert now["drawn"] is True and bot.bot_game(1) == played
    assert bot.bot_field() == {"art": ART, "w": 310, "h": 670, "at": {"a": [5, 6]}}


LABELS = {"jjp": "Wonka-v03.03", "spk": "halloween_78-1.18.1", "bof": "dune-2026.11.10"}


@pytest.mark.parametrize("page", sorted(BP.MAKERS))
def test_each_makers_page_places_its_shots(page):
    mods = {"jjp": "jjp", "spk": "spooky", "pb": "pb", "bof": "bof", "apm": "ap", "dpm": "dp"}
    port = next(p for p in SP.ports(mods[page]) if SP.field(p)["aim"])
    maker = BP.MakerPage(N(get=lambda _k: {}), page)
    mod = BP.modes_of(page)
    label = LABELS.get(page) or next(n[:-5] for n in sorted(os.listdir(port_dir(mods[page]))) if n.endswith(".json") and
                                     (mod.load_port(n[:-5]) or {}).get("game") == port["game"])
    got = maker.aimed({"profile": label})
    assert got and got["aim"]["flippers"] and got["placed"]
    assert maker.aimed({"profile": None}) is None


def port_dir(m):
    return next(os.path.join(ROOT, "tools", *p) for p in SP._PORTS[m])


def test_spike_3_has_its_flippers_and_spike_2_is_left_to_its_helper():
    marks = {"inserts": [], "aim": {"flippers": {"left": [1, 1], "right": [2, 2]}, "low": 9, "from": {}}}
    page = BP.SternPage(N(_playfield_marks=lambda _p: marks))
    got = page.aimed({"profile": N(arch="a64", game_dir="pokemon_le")})
    assert [got["w"], got["h"]] == SP.places("pokemon_le")["size"] and got["aim"] == marks["aim"]
    assert page.aimed({"profile": N(arch="arm", game_dir="godzilla")}) is None and page.aimed({"profile": None}) is None


# ---------------------------------------------------------------- the rigs' helper
sys.path[:0] = [os.path.join(ROOT, "tools"), os.path.join(ROOT, "tools", "replay")]
import modebot_core as C  # noqa: E402


class FakeRig(C.Rig):
    def __init__(self, field):
        self.f = field

    def now(self):
        return 0.0

    def balls(self):
        return 0, False

    def field(self, can):
        return self.f(can)


def said(field):
    out = []
    C.Bot(FakeRig(field), say=out.append).command('can {"A": [3]}')
    return out[0]


def test_can_answers_whatever_the_picture_does():
    def broken(_can):
        raise OSError("no such file")
    assert said(broken) == said(lambda _c: None) == {"can": {"A": "3"}}
    assert said(lambda c: {"at": c}) == {"can": {"A": "3"}, "field": {"at": {"A": [3]}}}


def test_the_rigs_picture_is_small_and_its_places_are_on_it(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    path = tmp_path / "pf.png"
    Image.effect_noise((900, 2000), 90).convert("RGBA").save(path)
    got = C.picture(str(path), {"a": (450, 1000)})
    assert got["size"] == [360, 800] and got["at"]["a"] == [180.0, 400.0]
    assert MR.field_of({"field": got}) == got
    raw = base64.b64decode(got["art"].split(",")[1])
    assert len(raw) <= C.ART_BYTES and Image.open(io.BytesIO(raw)).size == (360, 800)
    boxed = C.picture(str(path), {"a": (18, -4), "b": (425, 791)}, [18, -4, 407, 795])      # Halloween's
    assert boxed["at"] == {"a": [0.0, 0.0], "b": [360.0, 800.0]}
    assert C.picture(None, {"a": (1, 1)}) is None and C.picture(str(path), {}) is None
    assert C.picture(str(tmp_path / "none.png"), {"a": (1, 1)}) is None


def test_the_picture_of_a_spike_3_run_fits_the_apps_places(tmp_path, monkeypatch):
    Image = pytest.importorskip("PIL.Image")
    sys.path.append(os.path.join(ROOT, "tools", "spike3_emu"))
    spec = importlib.util.spec_from_file_location("s3_modebot", os.path.join(ROOT, "tools", "spike3_emu", "modebot.py"))
    S = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(S)
    tables = tmp_path / "tables" / "pokemon_le"
    tables.mkdir(parents=True)
    (tmp_path / "tables" / "game").mkdir()
    Image.new("RGBA", (451, 998)).save(tables / "playfield.png")
    (tables / "device_xy.txt").write_text(
        "# playfield image: playfield (451x998)\n"
        "switch    LEFT RAMP MADE 1 OPTO                 63   160   30   30    8     9  -      playfield\n"
        "switch    SPINNER OPTO                         384   442   30   30    8     7  J1     playfield\n"
        "switch    TILT                                  10    20   30   30    8     7  -      cabinet_front\n"
        "led       LEFT RAMP                             10    20   30   30    8     7  -      playfield\n")
    assert S.places(str(tables)) == {"LEFT RAMP MADE 1 OPTO": (78, 175), "SPINNER OPTO": (399, 457)}
    rig = S.Rig.__new__(S.Rig)
    rig.dir = str(tmp_path / "game")
    assert rig.field({"Tilt": ["TILT"]}) is None                          # no picture in this run
    rig.dir = str(tmp_path)
    got = rig.field({"Left ramp made 1 opto": ["LEFT RAMP MADE 1 OPTO"], "Tilt": ["TILT"]})
    assert list(got["at"]) == ["Left ramp made 1 opto"] and got["size"] == [362, 800]
    f = {"w": 451, "h": 998, "aim": {"flippers": {"left": [100, 900]}, "low": 950, "from": {}},
         "inserts": [{"x": 139, "y": 464, "shots": ["a"]}]}
    laid = SW.on_picture(f, got)
    assert (laid["inserts"][0]["x"], laid["inserts"][0]["y"]) == pytest.approx((111.6, 371.9), abs=0.2) and laid["art"]
    assert SW.on_picture(dict(f, w=600), got) is None


def test_the_picture_of_a_barrels_of_fun_run(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    import boardbot as B
    rig, build = tmp_path / "rig", tmp_path / "build"
    (build / "game").mkdir(parents=True)
    rig.mkdir()
    (rig / "title").write_text("dune\n")
    (rig / "binary").write_text("%s\n" % (build / "game" / "dune.x86_64").as_posix())
    assert B.bof_art(str(rig))[0] is None
    Image.new("RGB", (307, 650)).save(build / "pfart.webp")
    path, at, box = B.bof_art(str(rig))
    assert os.path.samefile(path, build / "pfart.webp") and box is None and len(at) > 40
    f = field()
    prof = json.load(open(os.path.join(ROOT, "tools", "bof_emu", "profiles", "dune.json"), encoding="utf-8"))
    can = {s["const"].lower(): [s["n"]] for s in prof["switches"] if s.get("const")}
    can = {n: can[n.lower()] for n in f["switches"] if n.lower() in can}
    one = B.Rig.__new__(B.Rig)
    one.art, one.sent = (lambda: (path, at, box)), False
    got = one.field(can)
    assert one.field(can) is None                                         # once is enough
    laid = SW.on_picture(f, got)
    assert laid and [laid["w"], laid["h"]] == [307, 650]
    assert all(laid["switches"][n] == pytest.approx(p, abs=1.5) for n, p in got["at"].items() if n in laid["switches"])
