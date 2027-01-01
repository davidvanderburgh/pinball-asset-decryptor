"""PAD-2757: Balance draws its search - what the dial and the sliders show, and the numbers that roll on Accept."""
import json
import os
import shutil
import subprocess

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
TABS = os.path.join(HERE, "..", "pinball_decryptor", "webui", "static", "js", "tabs")

_RUN = r'''
import { place, rateOf, share, slidersOf, turnNow, valueText } from "./tabs/modes_balance_draw.js";
import { numbersChanged } from "./tabs/modes_balance_roll.js";
const row = (key, was, now, unit = "") => ({ key, label: key, was, now, unit });
const one = { rows: [row("seconds", 40, 80, "s")], rate: [30, 40] };
const two = { rows: [row("seconds", 40, 55, "s"), row("hits", 12, 9)], rate: [18, 40] };
const base = { target: 50, near: 10, before: [2, 40], tries: [], rows: [], stage: "search" };
const a = { seconds: 40, scripts: [{ do: [{ op: "if", cond: { b: { k: "num", v: 12 } } }, { op: "score", points: 5 }] }] };
const b = JSON.parse(JSON.stringify(a));
b.seconds = 55; b.scripts[0].do[0].cond.b.v = 9;
console.log(JSON.stringify({
  nothing: rateOf({ target: 50, before: null, stage: "first" }),
  first: rateOf({ ...base, before: null, stage: "first", finished: 1, counted: 4 }),
  before: rateOf(base),
  waits: rateOf({ ...base, tries: [one], stage: "play", finished: 0, counted: 0 }),
  plays: rateOf({ ...base, tries: [one], stage: "play", finished: 3, counted: 6 }),
  offer: rateOf({ ...base, tries: [one, two], kind: "offer", rate: [18, 40], finished: 30, counted: 40 }),
  turns: [0, 20, 40].map((n) => turnNow({ ...base, before: [n, 40] })),
  none: slidersOf(base),
  second: slidersOf({ ...base, stage: "play", tries: [one], rows: two.rows }),
  over: slidersOf({ ...base, tries: [one, two], rows: two.rows }),
  back: slidersOf({ ...base, tries: [two], rows: one.rows }),
  places: [place(40, 40), place(160, 40), place(10, 40), place(80, 40), place(400, 40), place(160, 40, [400]), place(5, 0)],
  words: [valueText({ unit: "s" }, 5), valueText({ unit: "%" }, 80), valueText({ unit: "" }, 9)],
  share: [share(null), share([0, 0]), share([1, 4])],
  changed: numbersChanged(a, b), same: numbersChanged(a, a),
}));
'''


@pytest.fixture(scope="module")
def got(tmp_path_factory):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not here")
    tmp = tmp_path_factory.mktemp("balance")
    for d in ("tabs", "core"):
        (tmp / d).mkdir()
    for name in ("modes_balance_draw.js", "modes_balance_roll.js"):
        shutil.copy(os.path.join(TABS, name), str(tmp / "tabs" / name))
    (tmp / "core" / "ui.js").write_text("".join("export const %s = () => null;\n" % n for n in (
        "html", "useState", "useEffect", "useLayoutEffect", "useRef", "cx")), encoding="utf-8")
    (tmp / "core" / "motion.js").write_text('export const EASE_OUT = "", dur = () => 0, still = () => true;\n', encoding="utf-8")
    (tmp / "tabs" / "modes_blocks.js").write_text("export const drawnAt = () => null;\n", encoding="utf-8")
    (tmp / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    (tmp / "run.js").write_text(_RUN, encoding="utf-8")
    r = subprocess.run([node, "run.js"], cwd=str(tmp), capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)


def test_the_needle_follows_the_plays_and_waits_where_it_was(got):
    assert got["nothing"] == {"rate": None, "live": False}
    assert got["first"] == {"rate": [1, 4], "live": True}
    assert got["before"] == {"rate": [2, 40], "live": False}
    assert got["waits"] == {"rate": [30, 40], "live": False}         # the last try's, until the first play of this one is over
    assert got["plays"] == {"rate": [3, 6], "live": True}
    assert got["offer"] == {"rate": [18, 40], "live": True}          # the offer's own, not the last run's
    assert got["turns"] == [-90, 0, 90] and got["share"] == [0, 0, 0.25]


def test_what_missed_stays_as_a_mark(got):
    assert got["none"] == []
    secs, hits = got["second"]
    assert (secs["now"], secs["marks"]) == (55, [80]) and (hits["now"], hits["marks"]) == (9, [])
    secs, hits = got["over"]
    assert (secs["now"], secs["marks"]) == (55, [80]) and (hits["now"], hits["marks"]) == (9, [])   # the knob covers its own
    secs, hits = got["back"]                                         # a number this try leaves alone goes back to its old value
    assert (secs["now"], secs["marks"]) == (80, [55]) and (hits["now"], hits["marks"]) == (12, [9])


def test_a_slider_has_the_old_value_in_the_middle(got):
    mid, right, left, twice, far, shared, zero = got["places"]
    assert (mid, round(right), round(left), round(twice), round(far), zero) == (50, 100, 0, 75, 100, 50)
    assert 75 < shared < 100                                         # a try further out makes the slider reach further
    assert got["words"] == ["5 s", "80%", "9"]


def test_the_numbers_that_roll_are_those_that_changed(got):
    assert got["same"] == []
    assert got["changed"] == [{"path": ["seconds"], "was": 40, "now": 55},
                              {"path": ["scripts", "0", "do", "0", "cond", "b", "v"], "was": 12, "now": 9}]
