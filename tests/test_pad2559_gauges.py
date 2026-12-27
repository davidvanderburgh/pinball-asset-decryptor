"""PAD-2559: Machine health's gauges: where a needle points, which part asks for a look, and what counts as a board's fault."""
import json
import pathlib
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.core import flight_record as fr
from pinball_decryptor.core import machine_check, machine_health as mh

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
from test_machine_health import hello, rec, state  # noqa: E402

JS = ROOT / "pinball_decryptor/webui/static/js"
PAGE = (JS / "tabs/machine_health.js").read_text(encoding="utf-8")
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="needs Node.js")


def run(body):
    src = (JS / "core/gauge.js").read_text(encoding="utf-8")
    r = subprocess.run([NODE, "--input-type=module", "-"], input=src + "\nconsole.log(JSON.stringify((() => {%s})()));" % body,
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@needs_node
def test_the_needle_rests_without_a_value_and_stays_on_the_dial():
    assert run("return [angle(null, 100), angle(0, 100), angle(50, 100), angle(100, 100), angle(250, 100), angle(-3, 100), angle(5, 0)]") \
        == [-120, -120, 0, 120, 120, -120, -120]


@needs_node
def test_a_dial_without_a_fixed_top_takes_the_smallest_step_that_holds_it():
    assert run("const s = [1, 2, 5]; return [scaleFor([], s), scaleFor(null, s), scaleFor([[0, 1], [1, .4]], s), "
               "scaleFor([[0, 1.1], [1, .4]], s), scaleFor([[0, 7.2]], s)]") == [1, 1, 1, 2, 8]


@needs_node
def test_heat_does_not_flicker_at_the_limit():
    assert run("return [isHot(84.9, false, 85), isHot(85, false, 85), isHot(83, true, 85), isHot(81.9, true, 85), isHot(null, true, 85)]") \
        == [False, True, True, False, False]


@needs_node
def test_a_part_asks_until_it_is_looked_at_and_again_after_it_was_well():
    got = run("""
      const w = watcher(), out = [], see = (bad) => { w.see([{ key: "b", bad }]); out.push(w.asks("b")); };
      see(""); see("faults"); see("faults"); w.look("b"); see("faults");      // a new fault asks, a look quiets it
      see("off"); w.look("b"); see("off"); see("faults");                     // it stopped answering; back, with its old faults
      w.see([]); out.push(w.asks("b"));                                       // not in the data: nothing changes
      see("off"); see(""); see("faults");                                     // gone again, well, bad again
      return out;""")
    assert got == [False, True, True, False, True, False, False, False, True, False, True]


@needs_node
def test_a_look_at_a_well_part_is_not_kept():
    assert run("const w = watcher(); w.look('b'); w.see([{ key: 'b', bad: '' }]); w.look('b'); "
               "w.see([{ key: 'b', bad: 'hot' }]); return w.asks('b')") is True


@needs_node
def test_what_is_wrong_with_a_board():
    assert run("return [[true, false, 0], [true, false, 2], [true, true, 0], [false, true, 1]]"
               ".map(([answering, failing, faults]) => boardBad({ answering, failing, faults }))") == ["", "faults", "faults", "off"]


def test_a_retry_is_no_fault():
    s = state()
    s.records(hello() + rec(1500, fr.FAULT, 9, 0x11, 5, 0))
    assert s.snapshot()["boards"] == [{"node": 9, "answering": True, "failing": False, "faults": 0}]


def test_a_board_that_failed_before_the_page_opened_shows_it():
    s = state()
    s.records(hello() + rec(1500, mh.BOARD, 9, 0, 0b111, 4) + rec(1500, mh.BOARD, 10, 0, 0b101, 0))
    nine, ten = s.snapshot()["boards"]
    assert nine == {"node": 9, "answering": True, "failing": True, "faults": 4} and ten["failing"] is False
    s.records(rec(1600, fr.FAULT, 9, 0x80, 1, 0))
    assert s.snapshot()["boards"][0]["answering"] is False
    s.records(rec(1700, fr.FAULT, 9, 0x80, 6, 0))
    assert s.snapshot()["boards"][0] == {"node": 9, "answering": True, "failing": False, "faults": 5}


def test_the_page_uses_the_check_s_heat_limit_and_pulses_both_kinds_of_part():
    assert "const HOT = %d;" % (machine_check.HOT_MC / 1000) in PAGE
    assert "useLook(w, id)" in PAGE and 'useLook(w, "board" + b.node)' in PAGE


def test_the_page_brings_its_own_styles():
    """My machines opens the page without the Network tab, whose stylesheet it uses."""
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "pinball_decryptor/webui/static/js/tabs/machine_health.js").read_text(encoding="utf-8")
    assert 'l.href = "/static/css/tabs/network.css"' in js
