"""PAD-2835: an expression light show for attract mode, or for the whole of a game, and the game's own attract lights
brought in with one press.

silentcorp_co (Spike 3) could not see or change the lights of attract mode, which no song starts. The runtime's own
reader and trigger run here, compiled, against a made-up machine that goes from attract to a game and back."""
import json
import os
import re
import subprocess
import types

import pytest

from pinball_decryptor.plugins import maker_lights as ML
from pinball_decryptor.plugins.stern import cab_rec as CR
from pinball_decryptor.plugins.stern import cab_shows as CS
from pinball_decryptor.plugins.stern import cab_words as CW
from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.webui.tabs import emulate as EM
from pinball_decryptor.webui.tabs import lights as LT
from tests import test_pad2139_maker_lights as M
from tests import test_stern_block_modes as T
from tests.test_pad1516_copy_shows import projects  # noqa: F401 - the fixture
from tests.test_pad2677_speaker_tiers import _func


def _solid(ms, a="#ff0000"):
    return {"fx": "solid", "ms": ms, "a": a, "b": "#000000", "rate": 0, "blend": 0}


def _show(name, when="", loop=True, ms=500, **kw):
    return CS.norm_show(dict({"name": name, "when": when, "loop": loop, "blades": [_solid(ms)]}, **kw))


# ---- the format ------------------------------------------------------------------------------------------------------
def test_a_show_plays_in_attract_mode_instead_of_with_a_song():
    s = _show("Idle", "attract", slot=12)
    assert s["when"] == "attract" and s["slot"] is None
    assert "when" not in _show("Song", "", slot=12) and "when" not in _show("Odd", "tilt")
    assert not any("plays with" in p for p in CS.problems(s))
    assert CS.problems(_show("None"))[0] == "It plays with no song: pick what it plays with."


def test_the_card_gets_a_when_line_and_nothing_is_skipped():
    text, skipped = CS.cfg_text([_show("Idle", "attract"), _show("Play", "game", loop=False)], {}, only=True)
    lines = text.splitlines()
    assert not skipped
    i = lines.index("show 0 1 Idle")
    assert lines[i + 1] == "when attract"
    assert lines[lines.index("show 0 0 Play") + 1] == "when game"


def test_it_goes_to_another_game_and_keeps_when_it_plays():
    made = CS.copy_shows([_show("Idle", "attract")], False, set(), 4)[0]
    assert made[0]["when"] == "attract"


def test_the_log_says_what_the_shows_play_with():
    got = CS.played_words([_show("a", "attract"), _show("b", "game"), _show("c", slot=1), _show("d", slot=2)])
    assert "attract" in got and "game" in got and "2 with" in got


def test_another_makers_show_has_no_when():
    """Their players start a show with its song only."""
    assert "when" not in ML.norm_show(dict(_show("Idle", "attract")), {})


def test_the_ai_is_told_when_it_plays():
    text = CW.brief(_show("Idle", "attract"), [{"name": "L", "lane": 0, "side": 0, "u": 0}])
    assert "in attract mode, while nobody is playing," in text and "# When it plays" in text and "# The song" not in text


# ---- the runtime -----------------------------------------------------------------------------------------------------
def _c_driver(cfg, script):
    """The runtime's reader, trigger and tick. *script*: (ms, mask, in a game, what a mode or a song does) in time order."""
    rt = M._read(os.path.join(M.SDK, "pad_mode_runtime.c"))
    parse = rt[rt.index('        if (str_starts(s, "show ") && n_cabs < CABS_MAX) {'):]
    parse = parse[:parse.index("\n    }\n")]
    struct = re.search(r"#define CAB_SIDS.*?static int cab_tier\[N_CAB\];", rt, re.S).group(0)
    state = rt[rt.index("#define CAB_ATTRACT  1"):]
    state = state[:state.index("cab_state;\n") + len("cab_state;\n")]
    return "\n".join([
        "#include <stdio.h>", "#include <string.h>", "#include <stdlib.h>", "#define N_CAB 256", "#define CABS_MAX 16",
        "#define CAB_STEPS 128", "#define CABS_REQS 16", "#define CAB0 0", "#define PM_CAN_LAMPS 1",
        "static int str_starts(const char *s, const char *p) { return !strncmp(s, p, strlen(p)); }",
        "static int str_eq(const char *a, const char *b) { return !strcmp(a, b); }",
        "static void str_copy(char *d, unsigned n, const char *s, unsigned k)"
        " { if (k >= n) k = n - 1; memcpy(d, s, k); d[k] = 0; }",
        "static unsigned long number(const char **s, int *ok) { char *e; unsigned long v; while (**s == ' ') (*s)++;"
        " v = strtoul(*s, &e, 0); *ok = e != *s; while (*e == ' ') e++; *s = e; return v; }",
        rt[rt.index("/* ---- CAB FX BEGIN"):rt.index("/* ---- CAB FX END */")], struct, state,
        "static unsigned cab_u[N_CAB]; static int n_cab = 1, n_cab_ver, cab_vreq[16], can = 1, cab_owner;",
        "static unsigned cabs_pending; static unsigned long cabs_pending_at, now;",
        "static unsigned short mask; static int playing, painted; static char port_mask = 1;",
        "static struct { int on, show, said, seen, locked, state; unsigned request, first, last; unsigned long t0, last_t; } cab_run;",
        "static struct { unsigned request; unsigned long at; } cab_wait, cab_cur;",
        "static int lamps_checked(void) { return 1; } static void cabs_requests(void) {} static void cab_files_tick(void) {}",
        "static void *data(const char *n) { return port_mask && !strcmp(n, \"mode_mask\") ? &mask : 0; }",
        "static unsigned long pm_port_value(const char *n, unsigned long d) { return d; }",
        "static int pm_in_game(void) { return playing; } static unsigned long pm_ms(void) { return now; }",
        "static long cab_song_ms(void) { return (long)(now - cab_run.t0); }",
        "static void cabs_release(void) {}",
        "#define say(...) ((void)0)",
        "static void lamp_paint_as(int k, unsigned c, int *o, int l) { painted = 1; }",
        "static unsigned cab_game_colour(const struct cx_step *s, int k, unsigned t) { return 0; }",
        "static unsigned cab_rec_colour(const struct cx_step *s, int k, unsigned t) { return 0; }",
        _func(rt, "cab_ring_chase"), _func(rt, "cab_colour"), _func(rt, "cab_blend"), _func(rt, "cab_step_at"),
        _func(rt, "cabs_stop"), _func(rt, "cabs_start_at"), _func(rt, "cabs_start"), _func(rt, "cab_state_read"),
        _func(rt, "cab_state_others"), _func(rt, "cab_state_next"), _func(rt, "cab_state_tick"), _func(rt, "cabs_tick"),
        rt[rt.index("int pm_cab_show_stop(void)"):].split("\n}\n")[0] + "\n}\n",
        "static char raw[] = %s;" % json.dumps(cfg),
        "static void read_shows(void) {", "    long i, start = 0, n = (long)strlen(raw); int c = -1;",
        "    for (i = 0; i <= n; i++) {", "        const char *s, *e;",
        "        if (i < n && raw[i] != '\\n') continue;", "        raw[i] = 0; s = raw + start; start = i + 1;",
        parse, "    }", "}",
        "static const struct { unsigned long at; unsigned mask; int playing, act; } S[] = { %s };"
        % ", ".join("{ %d, %d, %d, %d }" % x for x in script),
        "int main(void) {", "    unsigned k = 0, n = sizeof S / sizeof S[0]; const char *was = \"\";",
        "    read_shows(); cab_side[0] = 0; cab_lane[0] = 0;",
        "    for (now = 0; now < 20000; now += 10) {",
        "        while (k < n && S[k].at <= now) { mask = S[k].mask; playing = S[k].playing;",
        "            if (S[k].act == 1) cabs_start(0, 5); if (S[k].act == 2) cabs_stop(\"its sound stopped\");",
        "            if (S[k].act == 3) printf(\"stop:%d\\n\", pm_cab_show_stop()); k++; }",
        "        painted = 0; cabs_tick();",
        "        { const char *is = cab_run.on ? cabs[cab_run.show].name : \"-\";",
        "          if (cab_run.on && !painted) is = \"dark\";",
        "          if (strcmp(is, was)) printf(\"%lu:%s\\n\", now, is); was = is; }",
        "    }", "    return 0;", "}", ""])


ATTRACT, GAME, MATCH, MENU = 0x10, 0x04, 0x98, 0x100


def _play(tmp_path, shows, script):
    cc = T._cc()
    cfg = CS.cfg_text(shows, {1: [77]}, only=False)[0]
    (tmp_path / "t.c").write_text(_c_driver(cfg, script), encoding="utf-8")
    r = subprocess.run([cc, "-std=gnu17", "-w", "-o", str(tmp_path / "t"), str(tmp_path / "t.c")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return subprocess.run([str(tmp_path / "t")], capture_output=True, text=True, check=True, timeout=30).stdout.split()


def test_the_attract_show_goes_when_a_game_starts_and_comes_back(tmp_path):
    got = _play(tmp_path, [_show("Idle", "attract")],
                [(0, 0, 0, 0), (2000, ATTRACT, 0, 0), (6000, GAME, 1, 0), (10000, MATCH, 0, 0), (12000, ATTRACT, 0, 0)])
    assert got == ["0:-", "3000:Idle", "6000:-", "13000:Idle"]


def test_a_song_show_takes_over_a_games_show_and_gives_it_back(tmp_path):
    got = _play(tmp_path, [_show("Song", slot=1, ms=60000), _show("Play", "game")],
                [(0, GAME, 1, 0), (4000, GAME, 1, 1), (5000, GAME, 1, 3), (8000, GAME, 1, 2), (8500, GAME, 1, 3)])
    # a mode's "stop my show" ends a song's or a mode's, never the game's background one
    assert got[:4] == ["0:-", "1000:Play", "4000:Song", "stop:1"]
    assert got[4] == "5000:Play" and got[-1] == "stop:0"


def test_the_operator_menu_gets_the_lights_to_itself(tmp_path):
    """Its light tests would be hidden under a show. In a game too: Service Select opens it over one."""
    got = _play(tmp_path, [_show("Idle", "attract"), _show("Play", "game")],
                [(0, ATTRACT, 0, 0), (3000, ATTRACT | MENU, 0, 0), (5000, ATTRACT, 0, 0), (8000, GAME, 1, 0),
                 (11000, GAME | MENU, 1, 0), (14000, GAME, 1, 0)])
    assert got == ["0:-", "1000:Idle", "3000:-", "6000:Idle", "8000:-", "9000:Play", "11000:-", "15000:Play"]


def test_attract_shows_take_turns_with_no_dark_tick_between(tmp_path):
    got = _play(tmp_path, [_show("A", "attract", ms=4000), _show("B", "attract", ms=3000)], [(0, ATTRACT, 0, 0)])
    assert got == ["0:-", "1000:A", "5000:B", "8000:A", "12000:B", "15000:A", "19000:B"]


def test_a_show_that_does_not_repeat_plays_once_each_time_attract_begins(tmp_path):
    got = _play(tmp_path, [_show("Once", "attract", loop=False, ms=2000)],
                [(0, ATTRACT, 0, 0), (8000, GAME, 1, 0), (9000, ATTRACT, 0, 0)])
    assert got == ["0:-", "1000:Once", "3000:-", "10000:Once", "12000:-"]


def test_the_prebuilt_runtimes_read_the_when_line():
    for f in ("mode.so", "mode64.so"):
        with open(os.path.join(M.SDK, "prebuilt", f), "rb") as fh:
            assert b"in attract mode" in fh.read()


# ---- the page --------------------------------------------------------------------------------------------------------
class _Emu:
    """The Emulate tab as the recording sees it: up after *boot* looks, and gone after *dies* of them."""

    def __init__(self, refuse="", dies=0, error=""):
        self.refuse, self.dies, self.error = refuse, dies, error
        self.looks, self.stopped, self.started, self._s3_slot = 0, 0, None, 7

    def launch_stock(self, path, spike3):
        self.started = (path, spike3)
        return self.refuse

    def run_state(self):
        self.looks += 1
        up = self.looks > 2 and not (self.dies and self.looks >= self.dies)
        return up, not up and not self.dies, self.error if self.looks > 2 else ""

    def stop(self):
        self.stopped += 1


@pytest.fixture
def page(projects, tmp_path, monkeypatch):  # noqa: F811
    t, card = projects.tab, tmp_path / "card.raw"
    card.write_bytes(b"x")
    monkeypatch.setattr(MP, "project_card", lambda f: types.SimpleNamespace(image=str(card)))
    monkeypatch.setattr(MP, "card_arch", lambda c: "a64")
    monkeypatch.setattr(t, "_maker", lambda: "")
    monkeypatch.setattr("time.sleep", lambda s: None)
    monkeypatch.setattr(t, "ATTRACT_LIT", 0)
    places = [{"name": "L%d" % u, "lane": 1, "side": 0, "u": u} for u in (0, 500)]
    t.set(lights=places, recording=False)
    monkeypatch.setattr(t, "_rec_source", lambda f: ("Fallout LE 0.83", places, [], True))
    looks = []

    def sample(src, seconds, s3=None):
        looks.append((seconds, s3))
        if len(looks) < 3:
            raise CR.RecError("the lights never changed")
        return CR.pack(25, 2, [bytes([9 * (i % 9 + 1)] * 6) for i in range(8)])

    monkeypatch.setattr(t, "_sample", sample)

    class Now:
        def __init__(self, target, **kw):
            self.start = target

    monkeypatch.setattr(LT.threading, "Thread", Now)

    def run(emu):
        monkeypatch.setattr(projects.win, "service", lambda ns: emu, raising=False)
        return t.attract_lights(60)
    return types.SimpleNamespace(tab=t, run=run, looks=looks, folder=projects.im, card=str(card))


def test_one_press_records_the_stock_attract_and_makes_a_show_of_it(page):
    emu = _Emu()
    assert page.run(emu) is True
    assert emu.started == (page.card, True) and emu.stopped == 1
    assert page.looks[-1] == (60, 7)                                    # the whole minute, off that run's rig slot
    s = CS.load(page.folder)[-1]
    assert s["when"] == "attract" and s["loop"] and s["speakers"][0]["rec"] == "Fallout LE 0.83 attract"
    assert page.tab.get("rec_made") == {"n": 1, "i": len(CS.load(page.folder)) - 1}
    assert not page.tab.get("recording") and "attract mode" in page.tab.get("rec_note")


@pytest.mark.parametrize("emu, said", [
    (_Emu(refuse="the emulator is already running: stop it first"), "already running"),
    (_Emu(error="no graphics"), "no graphics"),
    (_Emu(dies=4), "stopped before"),
])
def test_a_run_that_fails_says_why_and_makes_nothing(page, emu, said, monkeypatch):
    monkeypatch.setattr(page.tab, "ATTRACT_LIT", 10 ** 6)
    page.run(emu)
    assert said in page.tab.get("rec_note") and not CS.load(page.folder)
    assert not page.tab.get("recording") and emu.stopped == (0 if emu.refuse else 1)


def test_the_stock_run_takes_none_of_the_projects_changes():
    """A show already on attract would be what is recorded."""
    seen = []
    e = EM.EmulateTab.__new__(EM.EmulateTab)
    e.__dict__.update(_last_up=False, _starting=False, _stopping=False, _proc=None, last_refusal="")
    e.__dict__["launch_spike3_card"] = lambda p: seen.append((p, e._overrides_wanted()))
    assert e.launch_stock("c.raw", True) == "" and seen == [("c.raw", None)] and not e._stock_run
    e._last_up = True
    assert "already running" in e.launch_stock("c.raw", True) and len(seen) == 1


def test_a_new_show_takes_the_picked_shows_state(page):
    i = page.tab.new_show("blank", "attract")
    assert CS.load(page.folder)[i]["when"] == "attract"
