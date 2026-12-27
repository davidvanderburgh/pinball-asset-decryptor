"""PAD-2550: a theme with dates is worn on those days, every year, and the usual look comes back after.

The sum of it is core/theme_dates.py; the machine does the same one in pad_mode_runtime.c when the game starts, held to
it here day by day. The rest: the dates stay with their theme when it is moved, saved, packed, merged or compared."""
import datetime
import os
import re
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.core import staged_changes, theme_dates as TD
from pinball_decryptor.core import project_compare as PC, project_merge as PM
from pinball_decryptor.plugins.stern import scene_variants as SV, theme_file as TF
from tests.test_merge_projects import MOVE, _theme, make                                             # noqa: F401
from tests.test_pad2256_theme_look_bar import _set_folder
from tests.webui_harness import web_app

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DECEMBER = {"from": "12-01", "to": "12-31"}
BIRTHDAY = {"from": "12-14", "to": "12-14"}
NEW_YEAR = {"from": "12-20", "to": "01-05"}
LEAP_DAY = {"from": "02-29", "to": "02-29"}
SLOTS = {"fopen64": 0x7090A4, "eglSwapBuffers": 0x709564}
CARD = "/godzilla_le/assets/lcd/auto_loaded/cac32730af42b9d26d26c4bb6e667b07da53113e/scene.radium"


def _days(*years):
    for y in years:
        d = datetime.date(y, 1, 1)
        while d.year == y:
            yield d
            d += datetime.timedelta(1)


def _project(tmp_path, name="p", themes=("Christmas", "Birthday")):
    p = str(tmp_path / name)
    os.makedirs(p)
    staged_changes.save(p, {})
    SV.set_themes_on(p, True)
    for t in themes:
        SV.add_set(p, t)
    return p


# ---- the sum -----------------------------------------------------------------------------------------------------
def test_clean_takes_days_of_the_year_only():
    assert TD.clean({"from": "3-4", "to": "02-29"}) == {"from": "03-04", "to": "02-29"}
    for bad in (None, {}, "12-01", {"from": "12-01"}, {"from": "13-01", "to": "12-01"}, {"from": "04-31", "to": "05-01"},
                {"from": "00-01", "to": "01-01"}, {"from": "x", "to": "y"}):
        assert TD.clean(bad) is None


def test_in_words():
    assert TD.text(DECEMBER) == "1 December to 31 December"
    assert TD.text(BIRTHDAY) == "14 December"


def test_the_shorter_dates_win_and_the_usual_look_comes_back():
    by = {2: DECEMBER, 3: BIRTHDAY}
    d = datetime.date
    assert [TD.showing(by, x) for x in (d(2027, 11, 30), d(2027, 12, 1), d(2027, 12, 13), d(2027, 12, 14),
                                        d(2027, 12, 15), d(2027, 12, 31), d(2028, 1, 1))] == [0, 2, 2, 3, 2, 2, 0]


def test_dates_over_new_year_and_the_leap_day():
    d = datetime.date
    assert TD.began(NEW_YEAR, d(2028, 1, 5)) == d(2027, 12, 20)
    assert TD.began(NEW_YEAR, d(2027, 12, 20)) == d(2027, 12, 20)
    assert TD.began(NEW_YEAR, d(2028, 1, 6)) is None
    assert TD.began(LEAP_DAY, d(2028, 2, 29)) and not TD.began(LEAP_DAY, d(2028, 2, 28))
    assert TD.began(LEAP_DAY, d(2027, 2, 28)) and not TD.began(LEAP_DAY, d(2027, 3, 1))


def test_clashes_name_the_theme_worn_instead():
    assert TD.clashes({2: DECEMBER, 3: BIRTHDAY}) == {2: [3]}
    assert not TD.clashes({2: DECEMBER, 3: {"from": "10-31", "to": "10-31"}})


# ---- the machine's half ------------------------------------------------------------------------------------------
def _runtime():
    with open(os.path.join(REPO, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"), encoding="utf-8") as f:
        return f.read()


def _function(src, name):
    m = re.search(r"^static [^\n]*\b%s\([^\n]*\)\n\{.*?^\}\n" % name, src, re.S | re.M)
    assert m, name
    return m.group(0)


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("gcc"), reason="needs gcc")
def test_the_machine_picks_the_same_theme_every_day(tmp_path):
    cases = [DECEMBER, BIRTHDAY, NEW_YEAR, LEAP_DAY, {"from": "02-29", "to": "03-02"}, {"from": "02-10", "to": "02-29"},
             {"from": "03-01", "to": "02-28"}, {"from": "01-01", "to": "12-31"}, {"from": "03-01", "to": "02-29"}]
    src = _runtime()
    days = list(_days(2027, 2028, 2100))
    c = ["#include <stdio.h>", _function(src, "scnv_in_year"), _function(src, "scnv_run_began"),
         "static unsigned c[][2] = {%s};" % ",".join("{%d,%d}" % (TD.day(x["from"]), TD.day(x["to"])) for x in cases),
         "static unsigned d[] = {%s};" % ",".join(x.strftime("%Y%m%d") for x in days),
         "int main(void) { unsigned i, k; for (i = 0; i < sizeof d / sizeof *d; i++) for (k = 0; k < sizeof c / sizeof *c; k++)"
         ' printf("%u\\n", scnv_run_began(d[i] / 10000, d[i] % 10000, c[k][0], c[k][1])); return 0; }']
    (tmp_path / "t.c").write_text("\n".join(c), encoding="utf-8")
    exe = str(tmp_path / "t")
    subprocess.run(["gcc", "-Wall", "-Werror", "-o", exe, str(tmp_path / "t.c")], check=True)
    got = [int(x) for x in subprocess.run([exe], check=True, capture_output=True, text=True).stdout.split()]
    want = [int(b.strftime("%Y%m%d")) if b else 0 for d in days for b in (TD.began(x, d) for x in cases)]
    assert got == want


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("gcc"), reason="needs gcc")
def test_the_machine_reads_back_the_pick_it_kept(tmp_path):
    """The dates an operator picked over are written beside the pick and hold at the next start."""
    src = _runtime()
    c = ["#include <stdio.h>", "#include <stdint.h>", "#include <fcntl.h>", "#include <unistd.h>",
         "#define SCNV_SETS 16", "#define pm_snprintf snprintf", "#define say(...) printf(__VA_ARGS__)",
         'static const char SCNV_STATE[] = "%s";' % (tmp_path / "state").as_posix(),
         "static unsigned scnv_sets = 4, scnv_tran, scnv_ran, scnv_skip[SCNV_SETS + 1], scnv_skipm[SCNV_SETS + 1];",
         "static long pm_read_file(const char *f, char *b, unsigned long n) { int fd = open(f, O_RDONLY);"
         " long r = fd < 0 ? -1 : read(fd, b, n); if (fd >= 0) close(fd); return r; }",
         _function(src, "hexval"), _function(src, "number"), _function(src, "scnv_state_read"),
         _function(src, "scnv_state_write"),
         "int main(void) { unsigned t, s; scnv_tran = 4; scnv_skip[2] = 20281201; scnv_skip[3] = 20281231;"
         " scnv_skipm[2] = 20271201; scnv_state_write(3); scnv_skip[2] = scnv_skip[3] = scnv_skipm[2] = 0;"
         ' s = scnv_state_read(&t); printf("%u %u %u %u %u", s, t, scnv_skip[2], scnv_skip[3], scnv_skipm[2]); return 0; }']
    (tmp_path / "t.c").write_text("\n".join(c), encoding="utf-8")
    exe = str(tmp_path / "t")
    subprocess.run(["gcc", "-o", exe, str(tmp_path / "t.c")], check=True)
    assert subprocess.run([exe], check=True, capture_output=True, text=True).stdout == "3 4 20281201 20281231 20271201"


def test_both_builds_ask_the_calendar_as_they_start():
    src = _runtime()
    assert len(re.findall(r"^\s+scnv_calendar\(\);", src, re.M)) == 2


def test_the_card_names_the_dates_shortest_first():
    text = SV.cfg_text(SLOTS, 0x800000, 3, [(CARD, 2, SV.file_name(CARD, 2))], force=2,
                       dates={2: DECEMBER, 3: BIRTHDAY})
    lines = [ln for ln in text.splitlines() if not ln.startswith("#")]
    assert [ln for ln in lines if ln.startswith("dates")] == ["dates\t3\t1214\t1214", "dates\t2\t1201\t1231"]
    assert lines[-1] == "force\t2"
    assert "dates\t" not in SV.cfg_text(SLOTS, 0x800000, 3, [(CARD, 2, SV.file_name(CARD, 2))])


# ---- they stay with their theme ----------------------------------------------------------------------------------
def test_dates_follow_their_theme(tmp_path):
    p = _project(tmp_path)
    SV.set_dates(p, 2, DECEMBER)
    SV.set_dates(p, 3, BIRTHDAY)
    SV.move_set(p, 3, 2)
    assert SV.set_names(p)[1:] == ["Birthday", "Christmas"]
    assert (SV.dates_of(p, 2), SV.dates_of(p, 3)) == (BIRTHDAY, DECEMBER)
    SV.remove_set(p, 2)
    assert SV.dates_of(p, 2) == DECEMBER and not SV.dates_of(p, 3)
    SV.set_dates(p, 2, None)
    assert not SV.dates_of(p, 2)


def test_theme_1_and_bad_days_are_refused(tmp_path):
    p = _project(tmp_path)
    for n, dates in ((1, DECEMBER), (9, DECEMBER), (2, {"from": "02-30", "to": "03-01"})):
        with pytest.raises(SV.SceneVariantError):
            SV.set_dates(p, n, dates)


def test_a_saved_theme_carries_its_dates(tmp_path):
    src = _project(tmp_path)
    SV.set_dates(src, 2, DECEMBER)
    SV.set_video_on(src, 2, True)
    out = str(tmp_path / "x.padtheme")
    assert TF.save(src, 2, out)["dates"] == DECEMBER
    dst = _project(tmp_path, "d", ())
    TF.load(dst, out)
    assert SV.dates_of(dst, len(SV.set_names(dst))) == DECEMBER
    # onto a theme with other dates: asked first, kept when not picked
    dst2 = _project(tmp_path, "e")
    SV.set_dates(dst2, 2, BIRTHDAY)
    assert [c for c in TF.check(dst2, out, 2)["conflicts"] if c["id"] == "dates"][0]["theirs"] == TD.text(DECEMBER)
    TF.load(dst2, out, into=2, answers={"dates": "skip"})
    assert SV.dates_of(dst2, 2) == BIRTHDAY
    TF.load(dst2, out, into=2, answers={"dates": "replace"})
    assert SV.dates_of(dst2, 2) == DECEMBER


def test_a_merge_brings_the_dates_and_compare_shows_them(make):                                    # noqa: F811
    a, b = make("a"), make("b")
    n = _theme(b, "Mono", ops=[MOVE])
    SV.set_dates(b, n, DECEMBER)
    cmp = PC.Comparison(a, b, kinds=("themes",))
    assert "dates" in {r["kind"] for r in cmp.themes["rows"]}
    out = PM.merge(cmp, [r["id"] for r in cmp.themes["rows"]])
    assert SV.dates_of(a, 2) == DECEMBER and out["cmp"].themes["rows"] == []


def test_a_saved_scene_and_a_mod_pack_carry_them(tmp_path):
    from pinball_decryptor.core import modpack
    from pinball_decryptor.plugins.stern import scene_share
    from tests.test_scene_save_themes import _load, _project as fresh, _themed, _trees
    src = _themed(tmp_path)
    SV.set_dates(src, 2, DECEMBER)
    path = str(tmp_path / "all.zip")
    scene_share.export_all(src, path, None, _trees(), counts={})
    dest = fresh(tmp_path, "fresh")
    _load(dest, path)
    assert SV.dates_of(dest, 2) == DECEMBER and not SV.dates_of(dest, 3)
    assert modpack.pack_themes(src)[0]["dates"] == {"2": DECEMBER}


def test_the_tab_shows_sets_and_clears_them(tmp_path):
    p = _project(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        _set_folder(w, p)
        svc = w.window.service("themes")
        rows = lambda: (w.run(svc.publish), svc.get("themes"))[1]                                    # noqa: E731
        assert w.run(lambda: svc.set_dates(2, "12-01", "12-31"))["ok"]
        assert w.run(lambda: svc.set_dates(3, "12-14", "12-14"))["ok"]
        got = rows()
        assert [t["dates"] for t in got] == [None, DECEMBER, BIRTHDAY]
        assert [t["dates_over"] for t in got] == [[], ["Birthday"], []]
        assert not w.run(lambda: svc.set_dates(2, "02-30", "03-01")).get("ok")
        w.run(lambda: svc.set_dates(2, "", ""))
        assert rows()[1]["dates"] is None
