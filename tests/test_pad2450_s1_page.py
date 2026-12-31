"""PAD-2450: Play options and Service menu for Stern Spike 1, Chicago Gaming and Pedretti Gaming.

The Spike 1 settings page (tools/padvm/s1/s1_page.h) is compiled with the table the build writes and driven through its
buttons.  Needs gcc: Linux CI runs it; on Windows those tests skip (run them in WSL)."""
import os
import re
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.core import machine_page as MP
from pinball_decryptor.plugins import title_store as TS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GOT, GB = "GOT_LE-1_37", "ghostbusters_le-1_17"
needs_gcc = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"),
                               reason="needs gcc on Linux")
ALL = "handicap = 0 1 0 0\ndifficulty = medium\ncoop = on\n"
FULL = {"handicap": "0 1 0 0", "difficulty": "medium", "coop": "on", "idle_pause": "on", "colour_blind": "red_green"}
EVERY = "".join("%s = %s\n" % kv for kv in FULL.items())
MODES = {"a": "name = A\nstart = {sw}\nstart_count = 4\nshots = {sw}\nseconds = 25\ncomplete = 4\nball_save = 10\n",
         "b": "name = B\nstart = {sw}\nshots = {sw}\nseconds = 40\nuse_handicap = no\n"}
OPEN = ["L+", "R+", "t5100", "L-", "R-", "t50"]
NEXT, CHANGE, SAVE = ["L+", "t50", "L-", "t50"], ["R+", "t50", "R-", "t50"], ["L+", "R+", "t50", "L-", "R-", "t50"]


def _mk():
    return TS.store("s1m").mk()


def _src(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8", errors="replace") as f:
        return f.read()


def _folder(tmp_path, title, label=GOT):
    port = _mk().load_port(label)
    d = tmp_path / "modes"
    d.mkdir(exist_ok=True)
    sw = "left_return_lane" if label == GOT else "left_return_lane_l"
    for n, text in MODES.items():
        (d / (n + ".mode")).write_text(text.format(sw=sw), encoding="utf-8")
    (d / "title.cfg").write_text("game = %s\n%s" % (port["game"], title), encoding="utf-8")
    return str(d), port


class Rig:
    def __init__(self, tmp_path, title=ALL, label=GOT):
        d, port = _folder(tmp_path, title, label)
        (tmp_path / "padrules_data.h").write_text(_mk().rules_h(d, port), encoding="utf-8")
        self.exe, self.saved, self.log = str(tmp_path / "harness"), tmp_path / "pad_settings.cfg", ""
        r = subprocess.run(["gcc", "-O1", "-Wall", "-Wno-unused-function", "-Wno-builtin-declaration-mismatch",
                            '-DS1P_FILE="%s"' % self.saved, "-I", str(tmp_path), "-I", os.path.join(ROOT, "tools", "padvm"),
                            "-I", os.path.join(ROOT, "pinball_decryptor", "core", "video_mode", "engine"),
                            "-o", self.exe, os.path.join(ROOT, "tests", "s1_page_harness.c")],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr[-3000:]
        assert "page.h" not in r.stderr, r.stderr[-3000:]            # no warnings from our page

    def __call__(self, *words):
        flat = [w for x in words for w in (x if isinstance(x, list) else [x])]
        r = subprocess.run([self.exe] + flat, capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr
        self.log = r.stderr
        return r.stdout.splitlines()


# ---------------------------------------------------------------- the page on the machine
@needs_gcc
def test_it_opens_after_five_seconds_and_only_between_games(tmp_path):
    rig = Rig(tmp_path)
    assert rig("L+", "R+", "t4900", "show", "t200", "show", "sees") == [
        "closed", "OPEN PLAYER 1 HANDICAP  1/6 = 0", "game sees left open"]
    assert rig("L+", "t6000", "show") == ["closed"]                        # one button alone
    assert rig("L+", "R+", "t3000", "R-", "t50", "R+", "t3000", "show") == ["closed"]     # let go on the way
    assert rig("game", OPEN, "show") == ["closed"]
    assert rig("sees", "L+", "sees") == ["game sees left open", "game sees left closed"]


@needs_gcc
def test_the_rows_are_the_previews_rows(tmp_path):
    rig = Rig(tmp_path, EVERY)
    page = MP.page(TS.checker(), "spike1", FULL)
    want = ["OPEN %s = %s" % (r["heading"], r["values"][r["at"]]) for r in page["rows"]]
    words = [OPEN, "show"]
    for _ in range(len(want) - 1):
        words += [NEXT, "show"]
    assert rig(*words) == want
    assert rig(*words, NEXT, "show")[-1] == want[0]                         # round to the first again
    # every value of every row, in the preview's order
    for i, row in enumerate(page["rows"]):
        got = rig(OPEN, *[NEXT] * i, *[x for _ in row["values"] for x in (CHANGE, "show")])
        vals = [g.split(" = ")[1] for g in got]
        at = row["at"] + 1
        assert vals == row["values"][at:] + row["values"][:at], row["key"]


@needs_gcc
def test_a_change_is_saved_and_survives_a_restart(tmp_path):
    rig = Rig(tmp_path)
    assert rig(OPEN, CHANGE, SAVE, "show", "lv") == ["closed", "lv 0: 25 4 4 10", "lv 1: 40 0 1 0", "coop 1 side 0"]
    assert "hcap1 = 1" in rig.saved.read_text() and "saved" in rig.log
    assert rig(OPEN, "show")[0].endswith("= +1")
    assert not (tmp_path / "pad_settings.cfg.new").exists()
    before = rig.saved.stat().st_mtime_ns
    rig(OPEN, SAVE)                                                         # nothing changed: nothing written
    assert rig.saved.stat().st_mtime_ns == before


@needs_gcc
def test_it_closes_and_saves_by_itself(tmp_path):
    rig = Rig(tmp_path)
    assert rig(OPEN, CHANGE, "t19000", "show", "t1100", "show")[1] == "closed"
    assert "hcap1 = 1" in rig.saved.read_text()
    assert rig(OPEN, CHANGE, "game", "show", "lv")[:2] == ["closed", "lv 0: 30 3 3 12"]    # +2 this game already
    assert "hcap1 = 2" in rig.saved.read_text()


@needs_gcc
@pytest.mark.parametrize("bad", ["", "junk\n=\n\n", "hcap1 = 9\ndifficulty = -1\ncoop = 77\n", "hcap1 = 1x\n",
                                 "hcap1", "x" * 2000, "hcap1 = 99999999999999\n"],
                         ids=["empty", "junk", "range", "tail", "cut", "long", "huge"])
def test_a_damaged_file_leaves_the_starting_values(tmp_path, bad):
    rig = Rig(tmp_path)
    rig.saved.write_text(bad)
    assert rig(OPEN, "show", NEXT, "show") == ["OPEN PLAYER 1 HANDICAP  1/6 = 0", "OPEN PLAYER 2 HANDICAP  2/6 = +1"]


@needs_gcc
def test_the_games_values_are_the_builds_own_sums(tmp_path):
    """Every handicap and difficulty the page can set gives the numbers the build would have written for it."""
    from pinball_decryptor.core import padrules
    PH = padrules._pinheck()
    rig = Rig(tmp_path)
    mode = {"seconds": "25", "complete": "4", "start_count": "4", "ball_save": "10"}
    for h in range(-3, 4):
        for d in range(5):
            rig.saved.write_text("hcap3 = %d\ndifficulty = %d\ncoop = 2\n" % (h, d))
            got = rig("game", "p3", "lv")
            f = PH._mj().level_scale
            want = [f(25, h, d), f(4, h, d, count=True), f(4, h, d, count=True), min(120, f(10, h, d))]
            assert got[0] == "lv 0: %d %d %d %d" % tuple(want), (h, d, mode)
            assert got[1] == "lv 1: 40 0 1 0"                               # use_handicap = no
            assert got[2] == "coop 2 side 1"


@needs_gcc
def test_only_the_ticked_rows_show_and_count(tmp_path):
    rig = Rig(tmp_path, "difficulty = hard\n")
    rig.saved.write_text("hcap1 = 3\ncoop = 2\n")                           # from an earlier build with those rows
    assert rig(OPEN, "show", NEXT, "show", "lv") == ["OPEN MODE DIFFICULTY  1/1 = HARD"] * 2 + [
        "lv 0: 23 4 4 9", "lv 1: 40 0 1 0", "coop 0 side 1"]
    none = Rig(tmp_path, "")
    assert none(OPEN, "show", "lv") == ["closed", "lv 0: as written", "lv 1: as written", "coop 0 side 1"]


@needs_gcc
def test_the_words_fit_the_dots(tmp_path):
    """Each row drawn: the title and the hint clear of each other and inside the 128 x 32 dots."""
    rig, dump = Rig(tmp_path, EVERY), tmp_path / "f.bin"
    page = MP.page(TS.checker(), "spike1", FULL)
    for i, row in enumerate(page["rows"]):
        for n in range(len(row["values"])):
            assert rig(OPEN, *[NEXT] * i, *[CHANGE] * n, "dump=%s" % dump) == ["drew 1"]
            f = dump.read_bytes()
            rows = [f[y * 128:y * 128 + 128] for y in range(32)]
            assert not any(rows[7]) and not any(rows[8]) and not any(rows[23]) and not any(rows[24])
            assert not any(r[0] or r[127] for r in rows), (row["key"], n)   # nothing runs off an edge
            assert any(rows[12]) and any(rows[28])
            assert max(x for r in rows[:7] for x in range(128) if r[x]) == 126      # "1/6" ends at the right edge
    assert rig("dump=%s" % dump) == ["drew 0"]


@needs_gcc
def test_the_pause_and_the_insert_colors_follow_the_page(tmp_path):
    """PAD-2513: both start as title.cfg says, change on the machine and are saved."""
    from pinball_decryptor.core import accessibility as AC
    rig = Rig(tmp_path, "idle_pause = on\ncolour_blind = red_green\n")
    assert rig("access", OPEN, "show", NEXT, "show") == [
        "idle 1 cvd 1 timers 0", "OPEN INACTIVITY PAUSE  1/2 = ON", "OPEN COLOR BLIND  2/2 = RED-GREEN"]
    for rgb in (0xFF0000, 0x00FF00, 0x0000FF, 0xFFAA00, 0x204080, 0xFFFFFF, 0):
        assert rig("t50", "led=%06X" % rgb) == ["led %06X white 77 fade 9 kept 1" % AC.remap(rgb, "red_green")]
    assert rig(OPEN, CHANGE, NEXT, CHANGE, SAVE, "access", "led=FF0000") == [
        "idle 0 cvd 2 timers 0", "led %06X white 77 fade 9 kept 1" % AC.remap(0xFF0000, "blue_yellow")]
    assert "idle_pause = 0" in rig.saved.read_text() and "colour_blind = 2" in rig.saved.read_text()
    assert rig("access", OPEN, NEXT, CHANGE, SAVE, "led=FF0000") == ["idle 0 cvd 2 timers 0",
                                                                    "led FF0000 white 77 fade 9 kept 1"]


@needs_gcc
def test_without_the_options_nothing_is_recolored_or_paused(tmp_path):
    assert Rig(tmp_path, "")("access", "led=FF0000") == ["idle 0 cvd 0 timers 0", "led FF0000 white 77 fade 9 kept 1"]


# ---------------------------------------------------------------- the build
def test_every_spike1_title_gets_its_table(tmp_path):
    from pinball_decryptor.core import padrules
    SM = TS.store("s1m")
    for t in SM.titles():
        port = _mk().load_port(t["label"])
        if port.get("no_page"):                       # Transformers (PAD-2516): no dot display to draw it on
            continue
        ids = port["switch_ids"]
        assert ids["l_flipper_button"] != ids["r_flipper_button"], t["label"]
        got = padrules.page_h([{"_title": {"handicap": "2 0 -1", "difficulty": "hard", "coop": "teams"}},
                            {"use_handicap": "no"}], port)
        assert "{7, {2, 0, -1, 0, 3, 2, 0, 0, 0}, %d, %d, 0x1u, {70, 80, 90, 100, 110, 120, 130}}" % (ids["l_flipper_button"], ids["r_flipper_button"]) in got
    assert "{0, {0, 0, 0, 0, 2, 0, 0, 0, 0}" in padrules.page_h([{"_title": {}}], port)


def test_a_title_without_known_buttons_is_refused():
    from pinball_decryptor.core import padrules
    port = {"title": "X", "switch_ids": {}}
    with pytest.raises(padrules.RulesError, match="flipper buttons"):
        padrules.page_h([{"_title": {"coop": "on"}}], port)
    assert "PR_PAGE" in padrules.page_h([{"_title": {}}], port)                # no rows: no page to open


def test_the_program_is_stale_when_the_page_changes():
    port = _mk().load_port(GOT)
    files = [os.path.basename(p) for p in _mk().runtime_files(port)]
    assert "s1_page.h" in files and "padpage.h" in files


@pytest.mark.parametrize("key", ["cgm", "pgm"])
def test_the_others_play_what_title_cfg_says(key):
    """Chicago Gaming and Pedretti: the numbers ride in the build, a row a player."""
    from pinball_decryptor.core import padrules
    SM = TS.store(key)
    port = SM.load_port(SM.titles()[0]["label"])
    sw = sorted(port["switches"])[0]
    mode = {"name": "A", "start": sw, "shots": sw, "seconds": "20", "_name": "A", "_file": "a.mode"}
    plain = padrules.data_h([dict(mode, _title={})], port)
    asked = padrules.data_h([dict(mode, _title={"handicap": "3 0 0 0", "coop": "teams"})], port)
    assert plain != asked and "26" in asked


# ---------------------------------------------------------------- the app
def _card(tmp_path, key):
    SM = TS.store(key)
    label = {"s1m": GOT, "pgm": "TOTAN"}.get(key) or SM.titles()[0]["label"]
    card = tmp_path / (label + ".iso")
    card.write_bytes(b"x")
    return SM, label, str(card)


@pytest.mark.parametrize("key,mfr,era", [("s1m", "stern", "spike1"), ("cgm", "cgc", None), ("pgm", "pedretti", None)])
def test_the_tabs_edit_title_cfg(tmp_path, monkeypatch, key, mfr, era):
    from pinball_decryptor.core import preview
    from tests.webui_harness import web_app
    monkeypatch.setattr(preview, "enabled", lambda feature: feature == "modes")
    monkeypatch.setenv("PAD_%s_MODES_DIR" % key.upper(), str(tmp_path / "modes"))
    SM, label, card = _card(tmp_path, key)
    with web_app(tmp_path, mfr=mfr, era=era) as w:
        tabs = {t["ns"]: t for t in w.state("shell")["tabs"]}
        assert tabs["titleopts"]["visible"] and tabs["pagemenu"]["visible"]
        assert not tabs["playopts"]["visible"] and not tabs["svcmenu"]["visible"]
        modes = w.window.service("modes")
        w.run(w.window.service("titleopts").publish)
        st = w.state("titleopts")
        assert st["label"] == "" and ("project" in st["none_why"]) == (key != "s1m")
        monkeypatch.setattr(modes, "_%s_card" % key, lambda: card)
        for ns in ("titleopts", "pagemenu"):
            w.run(w.window.service(ns).publish)
            st = w.state(ns)
            assert st["label"] == label and not st["error"]
            assert [o["key"] for o in st["options"]] == [
                "handicap", "difficulty", "coop"] + ["practice"] * (key == "s1m") + ["idle_pause"] + ["colour_blind", "lamp_colours"] * (key != "cgm") + ["quiet_hours"] + [
                "captions"] * (key == "s1m")
            assert st["has_page"]
            assert w.call(ns + ".set_option", "handicap", "2 0 -1")
            assert SM.read_title(label)["handicap"] == "2 0 -1"
            assert not w.call(ns + ".set_option", "handicap", "12") and w.state(ns)["error"]
        page = w.state("pagemenu")["page"]
        assert page["dots"] and not page["more"] and page["hint"] == ["L:NEXT R:CHANGE L+R:SAVE"]
        assert [(r["heading"], r["values"][r["at"]]) for r in page["rows"]][:2] == [
            ("PLAYER 1 HANDICAP  1/4", "+2"), ("PLAYER 2 HANDICAP  2/4", "0")]
        assert w.state("pagemenu")["until_card"] == (key != "pgm")       # Pedretti's update leaves the file alone


@pytest.mark.parametrize("era", ["spike2", "spike3"])
def test_the_newer_stern_games_keep_their_own_tabs(tmp_path, monkeypatch, era):
    from pinball_decryptor.core import preview
    from tests.webui_harness import web_app
    monkeypatch.setattr(preview, "enabled", lambda feature: feature == "modes")
    with web_app(tmp_path, mfr="stern", era=era) as w:
        tabs = {t["ns"]: t for t in w.state("shell")["tabs"]}
        assert not tabs["titleopts"]["visible"] and not tabs["pagemenu"]["visible"]
        assert tabs["playopts"]["visible"]


def test_the_preview_words_are_the_machines():
    page = _src("tools", "padvm", "padpage.h")
    assert 'PG_HINT[] = "%s"' % MP.LOOKS["spike1"]["hint"][0] in page
    for v in re.findall(r'"([A-Z -]+)"', re.search(r"PG_DIFF\[5\] = \{(.*?)\}", page).group(1)):
        assert v.lower().replace(" ", "_") in TS.checker().DIFFICULTY_KEYS
