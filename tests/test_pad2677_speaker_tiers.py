"""PAD-2677: the top and the bottom speaker of a Spike 3 cabinet with steps of their own in an expression light show.

silentcorp_co: each side of the backbox has two speakers, a small one over a big one, each with its own ring of lights,
and PAD ran one ring over the pair. The two can now be apart, on their own or together with left and right (PAD-2675),
which gives four rings. The runtime's own reader and tick run here, compiled, against the page's preview."""
import json
import os
import re
import subprocess

import pytest

from pinball_decryptor.plugins import maker_lights as ML
from pinball_decryptor.plugins.stern import cab_rec as CR
from pinball_decryptor.plugins.stern import cab_shows as CS
from pinball_decryptor.plugins.stern import cab_words as CW
from pinball_decryptor.plugins.stern import lampmap as LM
from pinball_decryptor.plugins.stern import mode_project as MP
from tests import test_pad2139_maker_lights as M
from tests import test_stern_block_modes as T
from tests.test_pad2625_show_words import _ans
from tests.test_pad646_light_shows import _node_run

PORTS = os.path.join(M.SDK, "ports", "spike3")
FALLOUT = os.path.join(PORTS, "fallout_le-0.83.port")
LIGHTS = CS.layout_from_port(MP.read_port(FALLOUT))
SPK = [x for x in LIGHTS if x["lane"] == 1]


def st(fx, a="#ff0000", **kw):
    return dict(dict(fx=fx, ms=2000, a=a, b="#000020", rate=700, blend=300), **kw)


UP, DOWN, BLUE, GREEN = st("chase_up"), st("chase_down"), st("chase_down", "#0050ff"), st("sweep_up", "#00ff40")
SHOWS = {
    "plain": dict(speakers=[UP]),
    "sides": dict(speakers=[UP], speakers_r=[DOWN]),
    "tiers": dict(speakers=[UP], speakers_b=[BLUE, GREEN]),
    "four": dict(speakers=[UP], speakers_b=[BLUE], speakers_r=[st("alternate", "#0050ff"), DOWN], speakers_rb=[GREEN],
                 blades_r=[DOWN]),
    "bottom only": dict(speakers=[], speakers_b=[UP]),
}


def show(which, **kw):
    return CS.norm_show(dict(dict(name=which, slot=1, loop=True, blades=[UP]), **SHOWS[which], **kw))


# ---- where the lights are -------------------------------------------------------------------------------------------
def test_a_spike3_speakers_lights_are_on_two_rings_a_side_each_clockwise_from_its_top():
    by = {x["name"]: x for x in SPK}
    assert len(SPK) == 40 and CS.has_tiers(LIGHTS)
    for side, s, cx in (("L", -1, 95), ("R", 1, 205)):
        for tier, cy, r, first in ((-1, 95, 30, 10), (1, 32, 19, 19)):
            ring = sorted((x for x in SPK if x["side"] == s and x["tier"] == tier), key=lambda x: x["u"])
            assert len(ring) == (12 if tier < 0 else 8)
            assert ring[0]["name"] == "SPEAKER %s %d" % (side, first)
            assert abs(ring[0]["x"] - cx) <= 1 and ring[0]["y"] == cy - r             # its top light
            quarter = ring[len(ring) // 4]
            assert abs(quarter["y"] - cy) <= 1 and quarter["x"] == cx + r             # then three o'clock: clockwise
            assert ring[-1]["x"] < cx and max(x["y"] for x in ring) < 140              # the runtime's line for a speaker
        assert by["SPEAKER %s 1" % side]["x"] == cx - 30                              # 1 is at nine o'clock


@pytest.mark.parametrize("port", sorted(p for p in os.listdir(PORTS) if p.endswith(".port")))
def test_every_spike3_port_has_the_rings_the_app_draws(port):
    lamps = MP.read_port(os.path.join(PORTS, port)).get("cablamp") or ()
    for name, _ids, u in lamps:
        if LM.speaker_tier(name):
            assert u == LM.tier_u(name), name
    text = M._read(os.path.join(PORTS, port))
    assert text.count("speaker L top") == text.count("speaker R top") == sum(
        n.startswith("SPEAKER L ") and LM.speaker_tier(n) == "T" for n, _i, _u in lamps)


def test_no_spike2_cabinet_has_two_rings():
    lz = MP.read_port(os.path.join(M.SDK, "ports", "led_zeppelin_le-1.22.port"))
    assert not any(x["tier"] for x in CS.layout_from_port(lz))


# ---- the show and the card's file -----------------------------------------------------------------------------------
def test_each_of_the_four_ways_is_written_and_an_old_show_as_before():
    lines = lambda w: CS.cfg_text([show(w)], {1: [77]}, only=False)[0].splitlines()[2:]           # noqa: E731
    keys = lambda w: [x.split()[0] for x in lines(w)]                                              # noqa: E731
    assert keys("plain") == ["blades", "speakers"]
    assert keys("sides") == ["split", "blades", "speakers", "speakers_r"]
    assert "tiers speakers" in lines("tiers") and "split speakers" not in lines("tiers")
    assert keys("tiers") == ["tiers", "blades", "speakers", "speakers_b", "speakers_b"]
    assert {"split blades", "split speakers", "tiers speakers"} <= set(lines("four"))
    assert keys("four")[-3:] == ["speakers_r", "speakers_b", "speakers_rb"]


def test_the_right_bottom_has_steps_exactly_when_both_halves_are_apart():
    s = CS.norm_show(dict(name="x", slot=1, speakers=[UP], speakers_r=[DOWN], speakers_b=[BLUE]))
    assert [x["fx"] for x in s["speakers_rb"]] == ["chase_down"] and s["speakers_rb"] == s["speakers_r"]
    s = CS.norm_show(dict(name="x", slot=1, speakers=[UP], speakers_rb=[BLUE]))
    assert "speakers_rb" not in s and CS.lanes_of(s) == CS.LANES


def test_a_cabinet_with_one_speaker_a_side_plays_the_tops_steps():
    s = show("four")
    assert CS.join_tiers(s) and CS.lanes_of(s) == ("blades", "speakers", "blades_r", "speakers_r")
    assert not CS.join_tiers(show("sides"))
    out = ML.norm_show(dict(SHOWS["four"], name="x", slot=1, blades=[]), {1: "song"})
    assert "speakers_b" not in out and "speakers_rb" not in out and "speakers_r" in out


# ---- recordings -----------------------------------------------------------------------------------------------------
def test_a_recording_goes_ring_to_ring_even_one_made_before_the_rings_were_told_apart():
    old = [dict(x, u=int((k % 20 + 0.5) * 50)) for k, x in enumerate(SPK)]
    assert CR.source_map(old, SPK) == list(range(40))
    one = [dict(lane=1, side=s, u=u) for s in (-1, 1) for u in range(0, 1000, 80)]            # a Spike 2 cabinet
    got = CR.source_map(old, one)
    assert all(SPK[i]["tier"] == -1 and SPK[i]["side"] == x["side"] for i, x in zip(got, one))


# ---- the runtime against the page -----------------------------------------------------------------------------------
def _func(rt, name):
    m = re.search(r"^static [^\n;]*\b%s\([^;{]*\)\n\{.*?^\}\n" % name, rt, re.M | re.S)
    assert m, name
    return m.group(0)


TIMES = [0, 90, 333, 700, 1111, 1999, 2000, 2345, 3999]


def _c_driver(cfg):
    """The runtime's own reader of a show, its tick and its patterns, with the lights of the port's cablamp lines."""
    rt = M._read(os.path.join(M.SDK, "pad_mode_runtime.c"))
    parse = rt[rt.index('        if (str_starts(s, "show ") && n_cabs < CABS_MAX) {'):]
    parse = parse[:parse.index("\n    }\n")]
    struct = re.search(r"#define CAB_SIDS.*?static int cab_tier\[N_CAB\];", rt, re.S).group(0)
    lamps = ", ".join('{ "%s", %d, %d, %d }' % (x["name"], x["side"], x["lane"], x["u"]) for x in LIGHTS)
    return "\n".join([
        "#include <stdio.h>", "#include <string.h>", "#define N_CAB 256", "#define CABS_MAX 16", "#define CAB_STEPS 128",
        "#define CABS_REQS 16", "#define CAB0 0", "#define PM_CAN_LAMPS 1",
        "static int str_starts(const char *s, const char *p) { return !strncmp(s, p, strlen(p)); }",
        "static int str_eq(const char *a, const char *b) { return !strcmp(a, b); }",
        "static void str_copy(char *d, unsigned n, const char *s, unsigned k)"
        " { if (k >= n) k = n - 1; memcpy(d, s, k); d[k] = 0; }",
        "#include <stdlib.h>",
        "static unsigned long number(const char **s, int *ok) { char *e; unsigned long v; while (**s == ' ') (*s)++;"
        " v = strtoul(*s, &e, 0); *ok = e != *s; *s = e; return v; }",
        rt[rt.index("/* ---- CAB FX BEGIN"):rt.index("/* ---- CAB FX END */")], struct,
        "static unsigned cab_u[N_CAB]; static int n_cab, n_cab_ver, cab_vreq[16], can = 1, cab_owner;",
        "static unsigned cabs_pending; static unsigned long cabs_pending_at;",
        "static struct { int on, show, state; } cab_run = { 1, 0 }; static struct { int now, any; unsigned char done[16]; } cab_state; enum { CAB_ATTRACT = 1, CAB_IN_GAME }; static struct { unsigned request; unsigned long at; }"
        " cab_wait, cab_cur;",
        "static long now; static const char *stopped; static long out[N_CAB];",
        "static int lamps_checked(void) { return 1; } static void cabs_requests(void) {} static void cab_files_tick(void) {}",
        "static void cab_state_tick(void) {} static int cab_state_others(void) { return 0; } static int cab_state_next(void) { return 0; }",
        "static void cabs_start(int s, unsigned r) { (void)s; (void)r; } static long cab_song_ms(void) { return now; }",
        "static void cabs_stop(const char *w) { stopped = w; }",
        "static void lamp_paint_as(int k, unsigned c, int *o, int l) { (void)o; (void)l; out[k] = (long)c; }",
        "static unsigned cab_game_colour(const struct cx_step *s, int k, unsigned t) { (void)s; (void)k; (void)t; return 0; }",
        "static unsigned cab_rec_colour(const struct cx_step *s, int k, unsigned t) { (void)s; (void)k; (void)t; return 0; }",
        _func(rt, "cab_ring_chase"), _func(rt, "cab_colour"), _func(rt, "cab_blend"), _func(rt, "cab_step_at"), _func(rt, "cab_tier_of"),
        _func(rt, "cabs_tick"),
        "static char raw[] = %s;" % json.dumps(cfg),
        "static void read_shows(void) {", "    long i, start = 0, n = (long)strlen(raw); int c = -1;",
        "    for (i = 0; i <= n; i++) {", "        const char *s, *e;",
        "        if (i < n && raw[i] != '\\n') continue;", "        raw[i] = 0; s = raw + start; start = i + 1;",
        parse, "    }", "}",
        "static const struct { const char *name; int side, lane; unsigned u; } LAMPS[] = { %s };" % lamps,
        "int main(void) {", "    static const long T[] = { %s };" % ", ".join(map(str, TIMES)), "    int s, t, k;",
        "    n_cab = sizeof LAMPS / sizeof LAMPS[0];",
        "    for (k = 0; k < n_cab; k++) { cab_side[k] = LAMPS[k].side; cab_lane[k] = LAMPS[k].lane; cab_u[k] = LAMPS[k].u;"
        " cab_tier[k] = cab_tier_of(LAMPS[k].name); }",
        "    read_shows();",
        "    for (s = 0; s < n_cabs; s++) for (t = 0; t < (int)(sizeof T / sizeof T[0]); t++) {",
        "        for (k = 0; k < n_cab; k++) out[k] = -1;", "        cab_run.show = s; now = T[t]; cabs_tick();",
        "        for (k = 0; k < n_cab; k++) if (out[k] < 0) puts(\"game\"); else printf(\"%06lx\\n\", out[k]);", "    }",
        "    return 0;", "}", ""])


def test_the_runtime_paints_each_ring_as_the_preview_does(tmp_path):
    shows = [show(w) for w in SHOWS]
    cfg = CS.cfg_text(shows, {1: [77]}, only=False)[0]
    (tmp_path / "t.c").write_text(_c_driver(cfg), encoding="utf-8")
    r = subprocess.run([T._cc(), "-std=gnu17", "-w", "-o", str(tmp_path / "t"), str(tmp_path / "t.c")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    want = subprocess.run([str(tmp_path / "t")], capture_output=True, text=True, check=True).stdout.split()
    src = M._read(os.path.join(M.ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "cabfx.js"))
    got = _node_run(tmp_path, "\n".join([
        re.sub(r"^export ", "", src, flags=re.M),
        "const L = %s, S = %s, T = %s, out = [];" % (json.dumps(LIGHTS), json.dumps(
            [[s.get(k) for k in CS.STEP_KEYS] for s in shows]), json.dumps(TIMES)),
        "S.map((s) => s.map((l) => l && l.map(compileStep))).forEach((s) => T.forEach((t) =>",
        "  showColours(L, s, true, t).forEach((c) => out.push(c === null ? 'game' : c.toString(16).padStart(6, '0')))));",
        "console.log(out.join('\\n'));"]))
    n = len(shows) * len(TIMES) * len(LIGHTS)
    assert len(want) == len(got) == n
    bad = [(i // (len(TIMES) * len(LIGHTS)), LIGHTS[i % len(LIGHTS)]["name"], w, g)
           for i, (w, g) in enumerate(zip(want, got)) if w != g]
    assert not bad, bad[:10]
    # which rings differ from the plain show's, at 333 ms: the ones with steps of their own
    at = lambda s, k: want[(s * len(TIMES) + 2) * len(LIGHTS) + k]                                 # noqa: E731
    moved = lambda s: {(x["side"], x["tier"]) for k, x in enumerate(LIGHTS)                        # noqa: E731
                       if x["lane"] == 1 and at(s, k) != at(0, k)}
    assert moved(1) == {(1, 1), (1, -1)} and moved(2) == {(-1, -1), (1, -1)}
    assert moved(3) == {(-1, -1), (1, 1), (1, -1)}
    assert all(at(4, k) == "game" for k, x in enumerate(LIGHTS) if x["tier"] == 1)


def test_a_chase_turns_the_way_it_says_on_both_rings(tmp_path):
    """Eight dots on a ring of 8 lights all blink together, and on one of 12 they seem to go backward: there are two."""
    src = M._read(os.path.join(M.ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "cabfx.js"))
    lanes = [[], [st("chase_up", b="#000000", blend=0, ms=60000)], None, None, [st("chase_down", b="#000000", blend=0, ms=60000)], None]
    got = _node_run(tmp_path, "\n".join([
        re.sub(r"^export ", "", src, flags=re.M),
        "const L = %s, S = %s.map((l) => l && l.map(compileStep));" % (json.dumps(SPK), json.dumps(lanes)),
        "for (let t = 0; t < 5600; t += 20) console.log(showColours(L, S, true, t).map((c) => (c ? 1 : 0)).join(''));"]))
    for tier, way in ((1, 1), (-1, -1)):
        ring = sorted((k for k, x in enumerate(SPK) if x["side"] == -1 and x["tier"] == tier), key=lambda k: SPK[k]["u"])
        rows = [[int(r[k]) for k in ring] for r in got]
        n, steps = len(ring), []
        for a, b in zip(rows, rows[1:]):
            on = [k for k in range(n) if b[k] and not a[k]]
            steps += [1 if a[(k - 1) % n] else -1 for k in on]                       # lit next to the dot, on which side
        assert steps and set(steps) == {way}
        assert all(0 < sum(r) <= n / 2 for r in rows)                                # never all together, never dark


# ---- Write with AI --------------------------------------------------------------------------------------------------
STEP = {"at": 0, "pattern": "chase_up", "color": "#ff0000", "pace": 100}
BACK = dict(STEP, pattern="chase_down")
KEYS = ("speakers_left_top", "speakers_left_bottom", "speakers_right_top", "speakers_right_bottom")


def test_the_ai_text_offers_the_four_speakers_only_where_they_are():
    text = CW.brief(show("plain"), LIGHTS)
    assert all('"%s"' % k in text for k in KEYS) and '"speakers_top"' in text and "2 groups" in text
    assert "speakers_top" not in CW.brief(show("plain"), [dict(x, tier=0) for x in LIGHTS])


@pytest.mark.parametrize("which", [w for w in SHOWS if w != "bottom only"])
def test_a_show_goes_to_the_ai_and_comes_back_with_the_same_rings(which):
    s = show(which)
    got, notes = CW.read(CW.show_json(s), s)
    assert CS.lanes_of(got) == CS.lanes_of(s) and not notes
    assert [[x["fx"] for x in got[k]] for k in CS.lanes_of(got)] == [[x["fx"] for x in s[k]] for k in CS.lanes_of(s)]


def test_an_answer_with_four_rows_gives_four_rings_and_one_row_joins_them():
    steps = dict(zip(KEYS, ([STEP], [BACK], [BACK], [STEP])))
    got, _ = CW.read(_ans(**steps, **{k + "_end": 8 for k in KEYS}), show("plain"))
    assert [got[k][0]["fx"] for k in ("speakers", "speakers_b", "speakers_r", "speakers_rb")] == [
        "chase_up", "chase_down", "chase_down", "chase_up"]
    got, _ = CW.read(_ans(speakers=[STEP], speakers_end=8), show("four"))
    assert not {"speakers_b", "speakers_r", "speakers_rb"} & set(got)
    got, notes = CW.read(_ans(speakers_top=[STEP], speakers_top_end=8, speakers_bottom=[BACK], speakers_bottom_end=8),
                         show("plain"), tiers=False)
    assert "speakers_b" not in got and notes
