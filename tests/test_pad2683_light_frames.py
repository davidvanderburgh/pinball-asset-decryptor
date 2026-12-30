"""PAD-2683: the game's own light shows as patterns that can be changed one light at a time and used again.

silentcorp_co: "Convert factory shows into editable lighting timelines. Expose individual LED colors and positions. Allow
extraction of specific lighting sequences. Save extracted sequences as reusable custom patterns. Provide individual pixel
control for AI-generated shows." The runtime's own reader of a pattern runs here, compiled, against the page's preview, and
the editor's changes (static/js/tabs/lights_model.js) run under Node."""
import base64
import json
import os
import random
import re
import subprocess

import pytest

from pinball_decryptor.plugins.stern import cab_file as CF
from pinball_decryptor.plugins.stern import cab_patterns as CP
from pinball_decryptor.plugins.stern import cab_rec as CR
from pinball_decryptor.plugins.stern import cab_shows as CS
from pinball_decryptor.plugins.stern import cab_stock as ST
from pinball_decryptor.plugins.stern import cab_words as CW
from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.webui.tabs import lights_patterns as LP
from tests import test_pad2139_maker_lights as M
from tests import test_stern_block_modes as T
from tests.test_pad2625_show_words import _ans
from tests.test_pad2676_show_files import world  # noqa: F401 - a fixture
from tests.test_pad2677_speaker_tiers import FALLOUT, _func
from tests.test_pad646_light_shows import _node_run

JS = os.path.join(M.ROOT, "pinball_decryptor", "webui", "static", "js", "tabs")
LIGHTS = CS.layout_from_port(MP.read_port(FALLOUT))                   # 184: blades 48 + 24 a side, speakers 8 + 12 a side
LI = len(LIGHTS)
SPIKE2 = ([{"name": "EXPRESSION LIGHTING %s %d" % (s, n + (48 if s == "R" else 0)), "lane": 0, "side": -1 if s == "L" else 1, "u": n}
           for s in "LR" for n in range(1, 49)]
          + [{"name": "SPEAKER %d" % n, "lane": 1, "side": -1 if n < 13 else 1, "u": n} for n in range(1, 24)])


def _noise(n, seed=1):
    return random.Random(seed).randbytes(n)


def _js(*names):
    """Files of the page as one script (they import only each other)."""
    out = []
    for n in names:
        src = M._read(os.path.join(JS, n))
        out.append(re.sub(r"^export ", "", re.sub(r"^import .*?;\n", "", src, flags=re.M), flags=re.M))
    return "\n".join(out)


# ---- the game's own show, as frames ---------------------------------------------------------------------------------
@pytest.mark.parametrize("lights, pixels", [(LIGHTS, 184), (SPIKE2, 119), (SPIKE2, 96)], ids=["fallout", "spike2", "no-speakers"])
def test_a_games_show_as_frames_has_the_colors_the_page_plays(tmp_path, lights, pixels):
    speakers = [[p, p + 1, p + 5] if p % 2 else [p] for p in range(40)] if pixels != 96 else []
    frames = 3
    data = _noise(pixels * 3 * frames)
    got = ST.bake(data, pixels, speakers, lights)
    assert len(got) == frames and {len(f) for f in got} == {len(lights) * 3}
    want = _node_run(tmp_path, "\n".join([
        _js("cabfx.js"), "const L = %s, D = Uint8Array.from(%s), meta = %s;" % (json.dumps(lights), json.dumps(list(data)), json.dumps(
            {"pixels": pixels, "speakers": speakers, "rows": {"7": {"period": 25, "frames": frames}}})),
        "const nLeft = L.filter((l) => /^SPEAKER L /.test(l.name)).length, st = compileStep({ fx: 'game', ms: 1000, req: 7 });",
        "for (let f = 0; f < %d; f++) for (const l of L) console.log(gameColour(st, srcOf(l.name, nLeft, %d), f * 25, meta, D).toString(16).padStart(6, '0'));"
        % (frames, pixels)]))
    assert b"".join(got).hex() == "".join(want)
    assert any(any(f) for f in got)


# ---- the file ---------------------------------------------------------------------------------------------------------
def _pat(n=10, li=LI, seed=3):
    return CR.pack(25, li, [_noise(li * 3, seed * 1000 + f) for f in range(n)])


def test_a_part_of_a_pattern_is_its_frames():
    data = _pat()
    part = CR.cut(data, 3, 7)
    assert CR.unpack_head(part) == (25, 4, LI)
    assert part[CR.HEAD:] == data[CR.HEAD + 3 * LI * 3:CR.HEAD + 7 * LI * 3]
    for a, b in ((5, 5), (7, 3), (20, 30)):
        with pytest.raises(CR.RecError):
            CR.cut(data, a, b)


def test_a_name_with_a_folder_in_it_never_reaches_the_disk(tmp_path):
    for bad in ("../x", "a/b", "a\\b", "C:x", "", " x", "CON", "nul.txt", "x" * 49, None, 5):
        assert not CR.valid_name(bad), bad
        with pytest.raises(CR.RecError):
            CR.save(str(tmp_path), bad, "", LIGHTS, _pat(1), CR.PATTERN)
    assert [n for _d, _s, f in os.walk(tmp_path) for n in f] == []


def test_a_new_name_goes_with_both_files_and_a_taken_one_is_refused(tmp_path):
    p = str(tmp_path)
    CR.save(p, "One", "from", LIGHTS, _pat(2), CR.PATTERN)
    CR.save(p, "Two", "", LIGHTS, _pat(3), CR.PATTERN)
    CR.rename(p, "One", "Chorus")
    assert [(r["name"], r["frames"], r["kind"]) for r in CR.listing(p)] == [("Chorus", 2, "pattern"), ("Two", 3, "pattern")]
    for old, new in (("Chorus", "Two"), ("Chorus", "../x"), ("gone", "Three")):
        with pytest.raises(CR.RecError):
            CR.rename(p, old, new)
    assert len(CR.listing(p)) == 2


# ---- over and over -----------------------------------------------------------------------------------------------------
def test_a_repeating_step_is_written_and_kept():
    st = {"fx": "rec", "ms": 10000, "rec": "Hit", "from": 50, "again": True}
    s = CS.norm_show({"name": "x", "slot": 1, "blades": [st, dict(st, again=0)], "speakers": []})
    assert [x["again"] for x in s["blades"]] == [True, False]
    cfg = CS.cfg_text([s], {1: [77]}, only=False, recs={"Hit": {"file": "rec0.bin", "period": 25, "frames": 9, "lights": 2, "map": [0, 1]}})[0]
    assert "blades rec 10000 0 1 50 0" in cfg and "blades rec 10000 0 0 50 0" in cfg


def test_the_runtime_plays_a_pattern_over_and_over_as_the_preview_does(tmp_path):
    li, n, at = 5, 7, list(range(0, 1200, 13))
    data, src_map = _pat(n, li), [4, 0, -1, 2, 9]
    rt = M._read(os.path.join(M.SDK, "pad_mode_runtime.c"))
    (tmp_path / "t.c").write_text("\n".join([
        "#include <stdio.h>", "#define N_CAB 256", re.search(r"^#define CAB_RECS .*$", rt, re.M).group(0),
        "struct cx_step { unsigned fx, ms, a, b, rate, blend; };",
        "static struct { const unsigned char *px; unsigned period, frames, lights; short map[N_CAB]; } cab_rec[CAB_RECS];",
        _func(rt, "cab_rec_colour"),
        "static const unsigned char PX[] = { %s };" % ", ".join(map(str, data[CR.HEAD:])),
        "int main(void) { struct cx_step s = { 0, 1000, 63, 0, 60, 0 }; int again, k, i; static const int M_[] = { %s }, T_[] = { %s };"
        % (", ".join(map(str, src_map)), ", ".join(map(str, at))),
        "cab_rec[63].px = PX; cab_rec[63].period = 25; cab_rec[63].frames = %d; cab_rec[63].lights = %d;" % (n, li),
        "for (k = 0; k < 5; k++) cab_rec[63].map[k] = (short)M_[k];",
        "for (again = 0; again < 2; again++) { s.b = again; for (i = 0; i < %d; i++) for (k = 0; k < 5; k++)" % len(at),
        'printf("%06x\\n", cab_rec_colour(&s, k, T_[i])); } return 0; }', ""]), encoding="utf-8")
    r = subprocess.run([T._cc(), "-std=gnu17", "-w", "-o", str(tmp_path / "t"), str(tmp_path / "t.c")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    want = subprocess.run([str(tmp_path / "t")], capture_output=True, text=True, check=True).stdout.split()
    assert want == _preview(tmp_path, data, src_map, n, li, at)


def _preview(tmp_path, data, src_map, n, li, at):
    return _node_run(tmp_path, "\n".join([
        _js("cabfx.js"), "const px = Uint8Array.from(%s), rec = %s;" % (json.dumps(list(data[CR.HEAD:])), json.dumps(
            {"period": 25, "frames": n, "lights": li, "map": src_map})),
        "for (const again of [false, true]) for (const t of %s) for (let k = 0; k < %d; k++)" % (json.dumps(at), len(src_map)),
        " console.log(recColour(compileStep({ fx: 'rec', ms: 1000, from: 60, again }), k, t, rec, px).toString(16).padStart(6, '0'));"]))


def test_the_preview_goes_dark_at_the_end_or_starts_over(tmp_path):
    data = _pat(4, 2)
    got = _preview(tmp_path, data, [0, 1], 4, 2, [0, 40, 140])          # 60 ms in: frames 2, 4 (past the end), 8
    f = lambda i: [data[CR.HEAD + (i * 2 + k) * 3:][:3].hex() for k in (0, 1)]                      # noqa: E731
    assert got == f(2) + ["000000"] * 4 + f(2) + f(0) + f(0)


# ---- the editor's changes -----------------------------------------------------------------------------------------------
MODEL = r"""
const li = 4, n = 6, px = Uint8Array.from({ length: li * n * 3 }, (_, i) => (i * 7 + 1) & 255);
const m = model(li, 25, px.slice()), was = Buffer.from(px).toString("hex"), hex = () => Buffer.from(m.px).toString("hex");
const say = (k, v) => console.log(k + "=" + v), trail = [hex()];
const did = (ok) => { trail.push(hex()); return ok; };
say("clean", dirty(m));
say("paint", did(paint(m, [1, 3], 2, 4, 0x102030)));
say("lights", [0, 1, 2, 3].map((k) => colourAt(m, 3, k).toString(16)).join(","));
say("others", [0, 1, 4, 5].every((f) => [0, 1, 2, 3].every((k) => colourAt(m, f, k) === colourAt(model(li, 25, px), f, k))));
say("same", paint(m, [1, 3], 2, 4, 0x102030));
say("none", paint(m, [], 0, 5, 1) || paint(m, [0], 6, 9, 1));
const c = copy(m, [1, 3], 2, 4);
say("paste", did(paste(m, c, 5, [])) && colourAt(m, 5, 1) === 0x102030 && m.n === 6);
say("onto", did(paste(m, c, 0, [0, 2])) && colourAt(m, 0, 0) === 0x102030 && colourAt(m, 1, 2) === 0x102030);
say("pastend", paste(m, c, 6, []) || paste(m, { ...c, li: 9 }, 0, []));
const f1 = Buffer.from(m.px.slice(12, 24)).toString("hex");
say("insert", did(insertTime(m, 1, 3)) && m.n === 9 && [1, 2, 3, 4].every((f) => Buffer.from(m.px.slice(f * 12, f * 12 + 12)).toString("hex") === f1));
say("remove", did(removeTime(m, 0, 2)) && m.n === 7);
say("all", removeTime(m, 0, 7));
say("dirty", dirty(m));
saved(m);
say("saved", dirty(m));
let back = true;
for (let i = trail.length - 2; i >= 0; i--) { undo(m); back = back && hex() === trail[i]; }
say("undo", back && hex() === was && m.n === 6 && !undo(m) && dirty(m));
let on = true;
for (let i = 1; i < trail.length; i++) { redo(m); on = on && hex() === trail[i]; }
say("redo", on && !redo(m) && !dirty(m));
undo(m); paint(m, [0], 0, 1, 0xffffff);
say("branch", m.redo.length === 0 && dirty(m));
const big = model(200, 25, new Uint8Array(200 * 3 * 20000));
for (let i = 1; i < 9; i++) paint(big, [...Array(200).keys()], 0, 20000, i);
say("held", big.undo.length < 8 && big.undo.length >= 1 && dirty(big));
while (undo(big));
say("bottom", dirty(big));
say("room", roomFor(big) === Math.floor(((16 << 20) - 20) / 600) - 20000 && insertTime(big, 0, 1e9) && big.px.length <= (16 << 20) - 20);
const rows = linesOf([{ lane: 0, idx: [5, 6, 7] }, { lane: 1, idx: [1, 2] }]);
say("lines", JSON.stringify(rows.map((r) => r.order)));
"""


def test_every_change_does_what_it_says_and_goes_back(tmp_path):
    got = dict(x.split("=", 1) for x in _node_run(tmp_path, _js("cabfx.js", "lights_model.js") + MODEL))
    dark = {k: got.pop(k) for k in ("clean", "same", "none", "pastend", "all", "saved")}
    assert set(dark.values()) == {"false"}, dark
    a, b, c, d = got.pop("lights").split(",")
    assert (b, d) == ("102030", "102030") and "102030" not in (a, c)
    assert got.pop("lines") == "[[7,6,5],[1,2]]"
    assert set(got.values()) == {"true"}, got


def test_a_file_opens_on_this_cabinets_lights_as_the_app_fits_it(tmp_path):
    data, src_map = _pat(3, 6), [5, -1, 0, 2]
    want = b"".join(CP.fit(data, src_map)).hex()
    whole = b"".join(CP.fit(data, list(range(6)))).hex()
    got = _node_run(tmp_path, "\n".join([
        _js("cabfx.js", "lights_model.js"), "const D = Uint8Array.from(%s), out = (map) => Buffer.from(fromFile(D, { frames: 3, lights: 6, map }, map.length)).toString('hex');"
        % json.dumps(list(data)), "console.log(out(%s)); console.log(out([0, 1, 2, 3, 4, 5]));" % json.dumps(src_map)]))
    assert got == [want, whole] and whole == data[CR.HEAD:].hex()


def test_a_step_turned_into_frames_looks_the_same(tmp_path):
    """Every step of a show with a row for each side and tier, as frames, against the show at the same times."""
    st = lambda fx, **kw: dict(dict(fx=fx, ms=600, a="#ff0040", b="#001020", rate=130, blend=200), **kw)    # noqa: E731
    s = CS.norm_show({"name": "x", "slot": 1, "blades": [st("rainbow"), st("sparkle", ms=333)], "speakers": [st("chase_up"), st("pulse")],
                      "speakers_r": [st("fire", ms=1200)], "speakers_b": [st("bounce", ms=1200)], "speakers_rb": [st("strobe", ms=1200)]})
    got = _node_run(tmp_path, "\n".join([
        _js("cabfx.js", "lights_model.js"), "const L = %s, S = %s;" % (json.dumps(LIGHTS), json.dumps([s.get(k) for k in CS.STEP_KEYS])),
        "const lanes = S.map((l) => l && l.map(compileStep)), owns = (l) => { const r = l.side > 0 && lanes[l.lane + 2]; return lanes[4] && l.tier < 0 ? (r ? 5 : 4) : r ? l.lane + 2 : l.lane; };",
        "(async () => { let bad = 0, seen = 0, lit = 0;",
        "for (let j = 0; j < S.length; j++) for (let i = 0, at = 0; S[j] && i < S[j].length; at += S[j][i].ms, i++) {",
        "  const px = await bakeStep(L, S, j, i, null), n = px.length / (L.length * 3);",
        "  if (n !== Math.ceil(S[j][i].ms / 25)) bad++;",
        "  for (let f = 0; f < n; f++) { const c = showColours(L, lanes, false, at + f * 25);",
        "    L.forEach((l, k) => { const p = (f * L.length + k) * 3, v = (px[p] << 16 | px[p + 1] << 8 | px[p + 2]) >>> 0; seen++;",
        "      if (owns(l) === j ? v !== c[k] : v !== 0) bad++; if (v) lit++; }); } }",
        "console.log(bad, seen > 10000, lit > 5000); })();"]))
    assert got == ["0", "true", "true"]


# ---- an AI's own patterns ------------------------------------------------------------------------------------------------
def test_every_strip_has_a_name_and_every_light_one_place():
    rows = CP.strips(LIGHTS)
    assert sorted(i for r in rows for i in r["idx"]) == list(range(LI))
    assert len({r["key"] for r in rows}) == len({r["label"] for r in rows}) == len(rows) == 8
    assert {r["key"]: len(r["idx"]) for r in rows} == {
        "blades_left_inner": 48, "blades_left_outer": 24, "blades_right_inner": 48, "blades_right_outer": 24,
        "speakers_left_top": 8, "speakers_left_bottom": 12, "speakers_right_top": 8, "speakers_right_bottom": 12}
    assert [r["key"] for r in CP.strips(SPIKE2)] == ["blades_left", "blades_right", "speakers_left", "speakers_right"]
    assert CP.strips([]) == []


def test_an_ai_writes_one_light_and_it_is_that_one():
    rows = {r["key"]: r["idx"] for r in CP.strips(LIGHTS)}
    data, probs = CP.from_words("Hit", {"frames": [
        {"ms": 100, "speakers_left_top": {"1-2, 5": "#ff0000", "8": "#0040ff"}, "Blades": "#010203"}, {"ms": 25}]}, LIGHTS)
    assert probs == []
    per, n, li = CR.unpack_head(data)
    assert (per, n, li) == (25, 5, LI)
    px = lambda f, k: data[CR.HEAD + (f * li + k) * 3:][:3].hex()                                  # noqa: E731
    ring = rows["speakers_left_top"]
    assert [px(3, k) for k in ring] == ["ff0000", "ff0000", "000000", "000000", "ff0000", "000000", "000000", "0040ff"]
    assert {px(0, k) for key, idx in rows.items() if key.startswith("blades") for k in idx} == {"010203"}
    assert not any(data[CR.HEAD + 4 * li * 3:])
    # and back in the same words
    again, probs = CP.from_words("Hit", CP.to_words(per, CP.fit(data, list(range(li))), LIGHTS), LIGHTS)
    assert probs == [] and again == data


@pytest.mark.parametrize("raw, said", [
    (None, "has no"), ({"frames": []}, "has no"), ({"frames": [3]}, "is not a frame"), ({"frames": [{}]}, 'needs an "ms"'),
    ({"frames": [{"ms": 50, "wheels": "#ffffff"}]}, "no lights called"), ({"frames": [{"ms": 50, "blades": "reddish"}]}, "not a color"),
    ({"frames": [{"ms": 50, "speakers_left_top": {"9": "#ffffff"}}]}, "lights 1 to 8"),
    ({"frames": [{"ms": 50, "blades": {"0": "#ffffff"}}]}, "lights 1 to 48"), ({"frames": [{"ms": 50, "blades": {"x": "#ffffff"}}]}, "lights 1 to"),
    ({"frames": [{"ms": 10 ** 8}]}, "too long")])
def test_what_is_wrong_with_an_ais_pattern_is_said(raw, said):
    data, probs = CP.from_words("Hit", raw, LIGHTS)
    assert data is None and said in probs[0] and 'Pattern "Hit"' in probs[0]


def test_an_ais_loop_of_faults_is_said_five_times_at_most():
    assert len(CP.from_words("Hit", {"frames": [{"ms": 50, "wheels": "#ffffff"}] * 100}, LIGHTS)[1]) == 5


def test_an_answer_brings_its_own_patterns_to_the_project(world):                                   # noqa: F811
    t = world.tab("A")
    t.set(lights=LIGHTS, rows=CP.strips(LIGHTS))
    world.fill(t, [CS.norm_show({"name": "Song", "slot": 12, "blades": [CS.step("solid", 500)]})])
    ans = _ans(speakers=[{"at": 0, "pattern": "rec", "recording": "Hit", "repeat": True}])
    d = json.loads(ans[ans.index("{"):ans.rindex("}") + 1])
    d["patterns"] = {"Hit": {"frames": [{"ms": 100, "speakers": {"1": "#ff0000"}}, {"ms": 100}]},
                     "Spare": {"frames": [{"ms": 100}]}}
    for _again in range(2):                                             # the same answer twice does not make it twice
        got = t.ai_apply(0, json.dumps(d), "replace")
        assert got["ok"], got
        assert [(r["name"], r["kind"], r["frames"]) for r in CR.listing(t._project)] == [("Hit", "pattern", 8)]
    st = CS.load(t._project)[0]["speakers"][0]
    assert (st["fx"], st["rec"], st["again"]) == ("rec", "Hit", True)
    text = t.ai_brief(0, "")                                            # the AI sees it, light by light, next time
    assert '"Hit"' in text and "#ff0000" in text and "speakers_left_top" in text
    # another pattern by that name keeps its place
    d["patterns"]["Hit"]["frames"][0]["speakers"] = {"2": "#00ff00"}
    assert t.ai_apply(0, json.dumps(d), "replace")["ok"]
    names = [r["name"] for r in CR.listing(t._project)]
    assert len(names) == 2 and CS.load(t._project)[0]["speakers"][0]["rec"] != "Hit"


# ---- the page's calls ------------------------------------------------------------------------------------------------------
@pytest.fixture
def tab(world, tmp_path):                                                                           # noqa: F811
    """A project of a game with a show of its own for song 12: 40 frames of 184 pixels."""
    t = world.tab("P")
    path = str(tmp_path / "own.bin")
    raw = _noise(184 * 3 * 40, 9)
    with open(path, "wb") as f:
        f.write(raw)
    t.set(lights=LIGHTS, rows=CP.strips(LIGHTS), songs=[],
          stock=[{"req": 7, "slot": 12, "period": 25, "frames": 40, "ms": 1000, "files": {"original": path}}],
          stock_meta={"pixels": 184, "speakers": [[144 + i] for i in range(40)], "sets": ["original"], "rows": {"7": {"period": 25, "frames": 40}}})
    t.own = raw
    return t


def _frames(t, name):
    with open(CR.find(t._project, name)["file"], "rb") as f:
        return f.read()[CR.HEAD:]


def test_the_games_show_becomes_a_pattern_and_a_show_that_plays_it(tab):
    want = b"".join(ST.bake(tab.own, 184, tab.get("stock_meta")["speakers"], LIGHTS))
    got = tab.stock_pattern(7, "original", show=True)
    assert got["ok"] and got["show"] == 0 and _frames(tab, got["name"]) == want
    s = CS.load(tab._project)[0]
    assert s["slot"] == 12 and [(s[k][0]["fx"], s[k][0]["rec"], s[k][0]["ms"]) for k in ("blades", "speakers")] == [("rec", got["name"], 1000)] * 2
    part = tab.stock_pattern(7, "remix", 100, 260, "Hit")               # a set it has not: the one it has
    assert part == {"ok": True, "problem": "", "name": "Hit", "show": -1}
    assert _frames(tab, "Hit") == want[4 * LI * 3:11 * LI * 3]
    cut = tab.cut_pattern("Hit", 25, 75, "Bit")
    assert cut["ok"] and _frames(tab, "Bit") == want[5 * LI * 3:7 * LI * 3]
    assert [r["kind"] for r in CR.listing(tab._project)] == ["pattern"] * 3
    for bad in (tab.stock_pattern(8), tab.stock_pattern(7, "original", 500, 500), tab.stock_pattern(7, "original", 5000),
                tab.cut_pattern("gone", 0, 50), tab.cut_pattern("Hit", 50, 50), tab.cut_pattern("../Hit", 0, 50)):
        assert not bad["ok"] and bad["problem"]
    assert len(CR.listing(tab._project)) == 3


def test_saving_changes_the_pattern_in_place_or_makes_another(tab):
    b64 = lambda b: base64.b64encode(b).decode()                                                   # noqa: E731
    assert tab.new_pattern("Mine", 100)["name"] == "Mine" and not any(_frames(tab, "Mine"))
    px = _noise(LI * 3 * 5, 4)
    assert tab.save_pattern("Mine", b64(px), 25, True)["ok"] and _frames(tab, "Mine") == px
    assert tab.save_pattern("Mine", b64(px[:LI * 3]), 25, False, "x")["name"] == "Mine 2" and _frames(tab, "Mine") == px
    for bad in ("", "%%%", b64(px[:-1]), b64(b"abc"), None):
        assert not tab.save_pattern("Mine", bad, 25, True)["ok"]
    assert not tab.save_pattern("gone", b64(px), 25, True)["ok"]
    CR.save(tab._project, "Taped", "a game", LIGHTS, _pat(2))           # a recording is never written over
    assert not tab.save_pattern("Taped", b64(px), 25, True)["ok"] and _frames(tab, "Taped") == _pat(2)[CR.HEAD:]
    assert _frames(tab, "Mine") == px


def test_a_new_name_reaches_the_shows_that_play_it(tab):
    name = tab.stock_pattern(7, show=True)["name"]
    assert tab._played_by(name) == 1
    assert tab.rename_pattern(name, "Verse")["ok"]
    assert CS.load(tab._project)[0]["blades"][0]["rec"] == "Verse" and tab._played_by("Verse") == 1
    tab.new_pattern("Other")
    for new in ("Other", "", "../x"):
        got = tab.rename_pattern("Verse", new)
        assert not got["ok"] and got["problem"]
    assert CS.load(tab._project)[0]["blades"][0]["rec"] == "Verse"


def test_a_pattern_goes_to_another_project_in_a_file(tab, world):                                   # noqa: F811
    tab.stock_pattern(7, "original", 0, 200, "Hit")
    assert tab.save_pattern_file("Hit") == world.box["file"]
    b = world.tab("Q", "other")
    b.set(lights=LIGHTS)
    assert b.load_file() == -1 and world.said == [] and CS.load(b._project) == []
    assert [(r["name"], r["kind"]) for r in CR.listing(b._project)] == [("Hit", "pattern")] and _frames(b, "Hit") == _frames(tab, "Hit")
    assert tab.save_pattern_file("gone") is None
    j = world.tab("J", "jjp title", maker="jjp")
    assert j.load_file() == -1 and world.said == []                         # PAD-2688: another maker's title takes it too
    assert [r["name"] for r in CR.listing(j._project)] == ["Hit"]


def test_only_the_games_own_show_is_refused_on_another_makers_page(world):                         # noqa: F811
    j = world.tab("J", "jjp title", maker="jjp")                            # PAD-2688: the rest works there
    assert j.stock_pattern(7) == {"ok": False, "problem": LP.NO_STOCK, "name": "", "show": -1}


# ---- the limits --------------------------------------------------------------------------------------------------------------
def test_the_card_and_the_app_agree_on_the_limits():
    rt = M._read(os.path.join(M.SDK, "pad_mode_runtime.c"))
    model = M._read(os.path.join(JS, "lights_model.js"))
    assert int(re.search(r"#define CAB_RECS +(\d+)", rt).group(1)) == CS.REC_FILES_MAX == 64
    size = re.search(r"#define CAB_REC_MAX +\((\d+)u << 20\)", rt)
    assert size and int(size.group(1)) == 16 and CR.BYTES_MAX == 16 << 20
    assert "(16 << 20) - HEAD" in model and "HEAD = %d" % CR.HEAD in model
    assert CR.CARD_BYTES_MAX == 64 << 20 and CF.REC_MAX >= CR.BYTES_MAX
    assert LI * 3 * (CS.STEP_MS_MAX // CR.PERIOD) + CR.HEAD <= CR.BYTES_MAX             # the longest step fits one pattern


def test_the_text_for_an_ai_tells_it_the_strips():
    text = "\n".join(CW._pattern_words(LIGHTS))
    assert all('"%s": 1 to %d' % (r["key"], len(r["idx"])) in text for r in CP.strips(LIGHTS))
