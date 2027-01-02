"""PAD-2845 (DoomWalrus666, practice mode on Godzilla): a practice mode starts with the score the ball had, the modes a
model's own program never starts are not offered, and a waiting player's "LOG IN" line stays inside its frame."""
import glob
import json
import os
import re
import shutil
import subprocess

import pytest

from pinball_decryptor.plugins.stern import engine, game_mode_start as GMS, scene_eval as E, scene_tree as T
from pinball_decryptor.plugins.stern import service_menu as SM, waiting_name as W
from tests.test_pad2004_mode_select import PORTS, _lift, _port, _rt, needs_cc
from tests.test_stern_scene_tree import scene

CARD = "/godzilla_pro/assets/lcd/auto_loaded/abc/scene.radium"


def _labels(name):
    text = _port(name)
    return [m["label"] for m in GMS.modes(text)], [m["label"] for m in GMS.practice_modes(text)]


# --- the modes a model cannot play ----------------------------------------------------------------------------------
@pytest.mark.parametrize("name, gone", [
    ("godzilla_pro-1.15.port", ["Super Train"]), ("godzilla_pro-1.16.port", ["Super Train"]),
    ("godzilla_pro-1.17.port", ["Super Train"]), ("venom_pro-1.07.port", ["Million Plus Pops"]),
    ("godzilla_le-1.16.port", []), ("godzilla_le-1.17.port", []), ("venom_le-1.07.port", [])])
def test_practice_leaves_out_what_the_model_never_starts(name, gone):
    every, offered = _labels(name)
    assert [m for m in every if m not in offered] == gone
    assert not gone or gone[0] in every                    # the Emulate tab's Start a mode still has it


def test_every_mark_names_a_mode_of_its_port():
    for path in glob.glob(os.path.join(PORTS, "*.port")):
        with open(path, encoding="utf-8") as f:
            text = f.read()
        marks = re.findall(r"^value +practice_out_\w+ +1", text, re.M)
        every, offered = _labels(os.path.basename(path))
        assert len(every) - len(offered) >= len(marks), path


def test_the_card_gets_the_shorter_list_and_the_log_says_so(tmp_path):
    def cfg(port):
        said = []
        job = engine._ModeSelectMenu(lambda *a, **k: said.append(a[0]))
        job.setting = type("S", (), {"live": 0x00a1b2c4, "default": 2, "where": "a row of its own"})()
        job.done()
        path = engine._mode_select_cfg(job, str(tmp_path), os.path.join(PORTS, port), only=True)
        with open(path, encoding="utf-8") as f:
            return f.read(), said
    text, said = cfg("godzilla_pro-1.17.port")
    assert "Super Train" not in text and "Monster Zero" in text
    assert [s for s in said if "Super Train left out" in s]
    text, said = cfg("godzilla_le-1.17.port")
    assert "Super Train" in text and not [s for s in said if "left out" in s]


# --- the start award ------------------------------------------------------------------------------------------------
@needs_cc
def test_the_start_award_is_left_out(tmp_path):
    src = _rt()
    parts = [re.search(r"static struct \{[^}]*\} pfree;", src).group(0)]
    i = src.index("static uint64_t pfree_award_wrap(unsigned award")
    parts.append("typedef uint64_t (*pfree_award_fn)(unsigned, unsigned, uint64_t, unsigned);\n"
                 "static pfree_award_fn pfree_award_orig;\nstatic uint64_t pfree_award_wrap(unsigned award, unsigned zero,"
                 " uint64_t value, unsigned src)\n" + src[src.index("{", i):src.index("\n}\n", i) + 2])
    parts += [_lift(src, "static %s(" % n) for n in ("uint64_t pfree_take", "void pfree_say", "void pfree_begin",
                                                     "void pfree_end", "void pfree_tick")]
    code = """
#include <stdio.h>
#include <stdint.h>
static uint64_t score[5]; static int lane = 1, up = 1; static unsigned stock_ball_ends;
static struct { const char *name; } msel_mode[1] = {{"Monster Zero"}};
static struct { int mode; } prc;
#define say(...) ((void)0)
static int msel_lane(void) { return lane; }
static int pm_in_game(void) { return 1; }
static unsigned pm_player(void) { return up; }
static uint64_t pm_score(unsigned p) { return score[p]; }
static uint64_t pm_score_sub(unsigned p, uint64_t v) { score[p] -= v; return v; }
""" + "\n".join(parts) + """
static uint64_t game(unsigned a, unsigned z, uint64_t v, unsigned s) { (void)a; (void)z; (void)s; score[up] += v; return v; }
#define S (unsigned long long)score
int main(void)
{
    pfree_award_orig = game;
    score[1] = 1234;
    pfree_begin(); pfree_award_wrap(1, 0, 25000000, 0); pfree_end(1); printf("%llu ", S[1]);  /* the start's award */
    score[1] += 500; pfree_tick(); printf("%llu ", S[1]);          /* paid another way while the ball waits */
    pfree_award_wrap(1, 0, 70, 0); printf("%llu ", S[1]);
    lane = 0; pfree_tick();
    pfree_award_wrap(1, 0, 70, 0); score[1] += 30; pfree_tick(); printf("%llu ", S[1]);     /* the ball in play pays */
    lane = 1; up = 2; score[2] = 9;
    pfree_begin(); score[2] += 25000000; pfree_end(1); printf("%llu ", S[2]);               /* no award function */
    up = 1; pfree_tick(); pfree_award_wrap(1, 0, 1, 0); printf("%llu %llu", S[1], S[2]);    /* the next player's turn */
    return 0;
}
"""
    (tmp_path / "t.c").write_text(code)
    subprocess.run([shutil.which("gcc") or shutil.which("cc"), "-o", str(tmp_path / "t"), str(tmp_path / "t.c")], check=True)
    out = subprocess.run([str(tmp_path / "t")], capture_output=True, text=True, check=True).stdout
    assert out.split() == ["1234", "1234", "1234", "1334", "9", "1335", "9"]


def test_only_practice_leaves_it_out():
    src = _rt()
    tick = _lift(src, "static void on_startm_tick(")
    assert "if (startm.practice) pfree_begin();" in tick and "if (startm.practice) pfree_end(ok);" in tick
    assert "startm.practice = 1;" in _lift(src, "static void prc_start_ball(")
    assert "practice = 0" in _lift(src, "static void startm_queue(")      # a mode asked for any other way keeps its award


# --- the waiting player's name line ---------------------------------------------------------------------------------
@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(W, "NODE", "Title")                 # the fixture scene's line of text, node 53
    (tmp_path / "images" / "scene_textures").mkdir(parents=True)
    (tmp_path / "images" / "scene_textures" / "scene_tree.json").write_text(
        json.dumps({CARD: E.manifest(T.parse(scene())), "/other/scene.radium": {}}), encoding="utf-8")
    SM.save(str(tmp_path), {"on": [SM.MSEL_KEY], "values": {}})
    return str(tmp_path)


def _title(data):
    found = []

    def walk(kids):
        for n in kids:
            for c in n.components:
                if c.obj.kind == "Text" and n.name == "Title":
                    found.append((tuple(c.obj.body["rect"]), tuple(c.obj.body["flags"]), c.obj.body["tail"][0]))
                elif isinstance(c.obj.body, dict):
                    walk(c.obj.body.get("kids") or ())
    walk(T.parse(data).root["kids"])
    return found[0]


def _write(project, data, ops=()):
    return engine._apply_tree_ops(data, CARD, list(ops), {}, project, lambda *a, **k: None)


def test_the_line_shrinks_to_fit_and_once_only(project):
    data = scene()
    (left, top, right, bottom), _f, fit = _title(data)
    assert not fit and engine._waiting_name_cards(project) == {CARD}
    new, n = _write(project, data)
    assert n == 2 and len(new) == len(data)                 # in place: a direct write to an SD card has it too
    assert _title(new) == ((left + W.INSET, top, right - W.INSET, bottom), (_f[0], 0), 1)
    # a project read off the built card: the line shrinks already, so nothing is narrowed again
    with open(os.path.join(project, "images", "scene_textures", "scene_tree.json"), "w", encoding="utf-8") as f:
        json.dump({CARD: E.manifest(T.parse(new))}, f)
    assert engine._waiting_name_cards(project) == set() and _write(project, new) == (new, 0)


def test_the_projects_own_box_stays(project):
    mine = [{"op": "text_rect", "node": 53, "rect": [1.0, 2.0, 90.0, 20.0]}]
    new, n = _write(project, scene(), mine)
    assert n == 1 and _title(new)[0] == (1.0, 2.0, 90.0, 20.0) and not _title(new)[2]


def test_a_card_without_practice_keeps_the_games_scene(project):
    SM.save(project, {"on": [], "values": {}})
    data = scene()
    assert engine._waiting_name_cards(project) == set() and _write(project, data) == (data, 0)
