"""PAD-2488: quiet hours on Jersey Jack, Spooky, Pinball Brothers, Barrels of Fun, American Pinball and Dutch Pinball:
one title.cfg line read the same way by every runtime, the row word for word on each page, the volume table, and the caps
and coil filters of the runtimes that run here.  The machines themselves: scripts/proof_pad2488.sh and _jjp.sh."""
import glob
import json
import os
import shutil
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for d in (("tools", "jjp_emu"), ("tools", "spooky_emu", "modes"), ("tools", "spooky_emu", "modes", "proc"),
          ("tools", "pb_modes"), ("tools", "dp_emu")):
    sys.path.insert(0, os.path.join(ROOT, *d))
import mkjjpmodes as MJ  # noqa: E402
import padmodes_proc as P  # noqa: E402

from pinball_decryptor.core import machine_page, quiet_hours, staged_modes, title_options  # noqa: E402
from pinball_decryptor.plugins import mode_access  # noqa: E402

GOOD = {"on": (1320, 480, None), "yes": (1320, 480, None), "22:00 08:00": (1320, 480, None),
        "9:05 17:30 12": (545, 1050, 12), "  23:59   0:00  0 ": (1439, 0, 0), "12:00 12:00 5": (720, 720, 5),
        "off": None, "no": None, "": None}
BAD = ("22:00", "24:00 08:00", "22:60 08:00", "22:0 08:00", "22:00 08:00 x", "22:00 08:00 101", "22:00 08:00 5 5", "ten")
INSIDE = ((1320, 480, 1320, 1), (1320, 480, 479, 1), (1320, 480, 480, 0), (1320, 480, 0, 1), (1320, 480, 720, 0),
          (540, 600, 540, 1), (540, 600, 600, 0), (540, 600, 539, 0), (720, 720, 720, 0), (720, 720, 0, 0))


def src(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


# ---- the line and the row

def test_the_line():
    for v, want in GOOD.items():
        assert MJ.parse_quiet(v) == (None, want), v
    for v in BAD:
        assert MJ.parse_quiet(v)[0] and MJ.parse_quiet(v)[1] is None, v
    assert (MJ.QUIET_START, MJ.QUIET_END) == ("22:00", "08:00")


def test_the_proc_runtime_reads_it_the_same():
    for v, want in GOOD.items():
        assert P.parse_quiet(v) == want, v
    for s, e, now, want in INSIDE:
        assert P.quiet_inside(now, s, e) == bool(want), (s, e, now)


def test_the_row_is_word_for_word_on_every_machine():
    row, = MJ.quiet_rows({"quiet_hours": "on"})
    assert (row["key"], row["label"], row["values"], row["default"]) == ("quiet", "Quiet Hours", ["Off", "On"], "Off")
    text = row["help"]
    assert text == "Lower volume at night, no knocker or shaker. Off by default." and len(text) <= 63
    assert (P.QH_ROW, P.QH_NAMES, P.QH_HELP) == ("Quiet Hours", ("Off", "On"), text)
    for p in (("tools", "jjp_emu", "jjp_quiet.c"), ("tools", "spooky_emu", "modes", "godot", "pad_modes.gd"),
              ("tools", "spooky_emu", "modes", "unity", "PadQuiet.cs")):
        assert '"%s"' % text in src(*p), p
    assert "quiet | Quiet Hours | Off, On | Off | " in src("tools", "jjp_emu", "jjp_quiet.c")
    assert '"QUIET HOURS  (' in src("tools", "padvm", "pbmodes.h")
    assert MJ.quiet_rows({}) == MJ.quiet_rows({"quiet_hours": "off"}) == MJ.quiet_rows({"quiet_hours": "ten"}) == []


def test_it_comes_after_the_inactivity_row_on_every_page():
    for order in (machine_page._SPOOKY, machine_page.LOOKS["freewpc"]["order"]):
        assert order[order.index("idle") + 1] == "quiet"


def test_no_mode_is_needed():
    import mkdpmulti
    assert "quiet_hours" in mode_access.ALONE_KEYS and mkdpmulti.ALONE_KEYS == mode_access.ALONE_KEYS
    assert b"quiet_hours" in staged_modes._TITLE_KEYS


# ---- which machines

def test_who_has_it():
    def mfr(key, era=""):
        return SimpleNamespace(key=key, _era=era)
    for key in ("jjp", "spooky", "pb", "bof", "ap", "dp"):
        assert quiet_hours.offered(mfr(key)), key
    assert quiet_hours.offered(mfr("stern", "spike2")) and quiet_hours.offered(mfr("stern", "spike3"))
    for m in (mfr("stern", "spike1"), mfr("cgc"), mfr("pedretti"), None):
        assert not quiet_hours.offered(m)


def all_ports():
    from pinball_decryptor.plugins import title_store as TS
    for key in ("jjp", "spooky", "pb", "bof", "ap", "dp"):
        s = TS.store(key)
        for fn in sorted(os.listdir(s.ports_dir())):
            if fn.endswith(".json") and not fn.endswith(".live.json"):
                yield key, fn[:-5], s.load_port(fn[:-5])


def test_every_title_has_a_volume_or_a_reason():
    without = {}
    for _key, label, port in all_ports():
        v = MJ.quiet_volume(port)
        if v is None:
            without[port.get("game") or label] = port.get("engine")
            continue
        top, stock, night = v
        assert 1 <= night <= stock <= top <= MJ.QUIET_VOLUME_TOP, label
    # its own board plays the sounds (pinHeck); no settings page (Alice in Wonderland)
    assert set(without) <= {"dominos", "jetsons", "rob_zombie", "AAIW", "Avatar", "HarryPotter", "Sonic"}, without


def test_the_table_agrees_with_the_pb_ports():
    seen = 0
    for f in glob.glob(os.path.join(ROOT, "tools", "pb_modes", "ports", "*.json")):
        port = json.loads(src(f))
        v = port["volume"]
        assert MJ.QUIET_VOLUME[port["game"]] == (v["max"], v["stock"]), f
        assert int(v["at"], 16) > 0
        seen += 1
    assert seen >= 8


def test_the_app_shows_and_writes_the_two_times_and_the_volume():
    vol = (31, 16, 8)
    q = title_options.quiet(MJ, "", vol)
    assert q == {"start": "22:00", "end": "08:00", "volume": 8, "volume_max": 31}
    assert title_options.quiet(MJ, "21:30 07:00 99", vol)["volume"] == 31
    assert title_options.quiet(MJ, "21:30 07:00 3", vol) == {"start": "21:30", "end": "07:00", "volume": 3, "volume_max": 31}


# ---- P-ROC: the clock, the caps, the coils

@pytest.fixture
def proc(monkeypatch, tmp_path):
    lines = []
    monkeypatch.setattr(P, "log", lines.append)
    monkeypatch.setitem(P.LEVELS, "path", str(tmp_path / "pad_settings.cfg"))
    clock = {"t": (2026, 12, 26, 21, 0)}
    monkeypatch.setattr(P.time, "localtime", lambda *a: time.struct_time(clock["t"] + (0, 0, 0, -1)))
    keep = dict(P.QUIET)
    yield SimpleNamespace(log=lines, at=lambda h, m, y=2026: clock.update(t=(y, 12, 26, h, m)), tmp=tmp_path)
    P.QUIET.clear()
    P.QUIET.update(keep)


def coils():
    class Driver(object):
        def __init__(self, name):
            self.name, self.fired = name, []

        def pulse(self, ms=30):
            self.fired.append(ms)

        def disable(self):
            self.fired.append("off")
    return {n: Driver(n) for n in ("knocker", "shakerMotor", "topPop")}


def dp_game():
    class Sound(object):
        master_volume, sfx = 40, 0.5

        def get_sfx_volume(self):
            return self.sfx * self.master_volume / 100.0
        get_voice_volume = get_music_volume = get_sfx_volume
    c = coils()
    return SimpleNamespace(sound=Sound(), coils=list(c.values()), named=c)


def test_a_night_on_the_big_lebowski(proc):
    (proc.tmp / "pad_settings.cfg").write_text("quiet_hours = on\n")
    g = dp_game()
    P.load_quiet({"quiet_hours": "22:00 08:00 10"})
    assert P.QUIET["row"] == 1 and "the row is On, 22:00 to 08:00, volume 10" in proc.log[-1]
    P.qh_tick(g, 0)
    g.named["knocker"].pulse()
    assert g.named["knocker"].fired == [30] and g.sound.get_music_volume() == .2
    proc.at(22, 0)
    P.qh_tick(g, 1)                                           # not yet: it looks every 3 seconds
    assert not P.QUIET["quiet"]
    P.qh_tick(g, 3)
    assert "quiet hours: on (22:00, volume 40 -> 10, knocker and shakerMotor off)" == proc.log[-1]
    assert abs(g.sound.get_music_volume() - .05) < 1e-9 and g.sound.master_volume == 40
    for c in g.coils:
        c.pulse()
    assert g.named["knocker"].fired == [30, "off"] and g.named["shakerMotor"].fired == ["off"]
    assert g.named["topPop"].fired == [30]
    g.named["knocker"].disable()
    assert g.named["knocker"].fired[-1] == "off"
    proc.at(8, 0)
    P.qh_tick(g, 9)
    assert proc.log[-1] == "quiet hours: off (08:00, volume 40, not fired: knocker 1 shakerMotor 1)"
    g.named["knocker"].pulse()
    assert g.named["knocker"].fired[-1] == 30 and g.sound.get_music_volume() == .2


def test_half_follows_the_machines_own_volume_and_a_dead_clock_is_never_quiet(proc):
    (proc.tmp / "pad_settings.cfg").write_text("quiet_hours = on\n")
    g = dp_game()
    P.load_quiet({"quiet_hours": "on"})
    proc.at(23, 0, y=1970)
    P.qh_tick(g, 0)
    assert not P.QUIET["quiet"]
    proc.at(23, 0)
    P.qh_tick(g, 5)
    assert P.QUIET["back"].cap == 20
    g.sound.master_volume = 60
    P.qh_tick(g, 10)
    assert P.QUIET["back"].cap == 30 and proc.log[-1] == "quiet hours: volume 60 -> 30"


def test_the_row_starts_off_and_off_changes_nothing(proc):
    g = dp_game()
    P.load_quiet({"quiet_hours": "on"})
    proc.at(23, 0)
    P.qh_tick(g, 0)
    assert P.QUIET["row"] == 0 and not P.QUIET["quiet"] and P.QUIET["back"] is None
    P.QUIET["row"] = 1                                       # the operator's press counts at once
    P.qh_tick(g, .1)
    assert P.QUIET["quiet"]


def test_the_sound_cards_controls_are_capped_on_the_way_out():
    sent = []
    mod = SimpleNamespace(call=lambda a, *k: sent.append(a))

    class SC(object):
        volume_levels = [0, .3, .4, .5, .55, .6, .65, .7, .75, .8, .9, 1.0]
        volume = .8

        def set_volume(self, v):
            self.volume = v
            mod.call(["amixer", "-q", "sset", "PCM", "%d%%" % round(v * 100)])
    def pct():
        return round(float(sent[-1][-1][:-1]), 3)
    sc = SC()
    b = P._QuietAmixer(sc, mod)
    assert b.now() == 9
    b.set(4)
    assert pct() == 55 and sc.volume == .8
    sc.set_volume(1.0)                                       # louder at night: kept, not heard
    assert pct() == 55 and sc.volume == 1.0
    sc.set_volume(.3)
    assert pct() == 30
    b.set(None)
    assert pct() == 30


def test_the_pygame_games_ducking_never_loses_the_operators_volume():
    class SoundController(object):
        def __init__(self):
            self.volume_list, self.volume, self.heard = [i / 20.0 for i in range(21)], .5, None

        def __set_volume(self, v):
            self.volume = v
            self.heard = v

        def volume_up(self):
            self.__set_volume(self.volume + .05)
    sc = SoundController()
    b = P._QuietPygame(sc)
    b.set(4)
    assert sc.heard == .2 and b.now() == 10
    v = sc.volume                                            # a callout ducks the music and puts back what it read
    sc._SoundController__set_volume(v)
    assert b.now() == 10
    sc.volume_up()
    assert b.now() == 11 and sc.volume == .2
    b.set(None)
    assert sc.heard == .55


# ---- the C runtimes (gcc: the Linux CI runner, and WSL here)

def run_c(tmp_path, text, *inc):
    if sys.platform == "win32" or not shutil.which("gcc"):
        pytest.skip("needs gcc on Linux")
    c, exe = tmp_path / "t.c", tmp_path / "t"
    c.write_text(text)
    subprocess.run(["gcc", "-Wall", "-Wno-unused-function", "-o", str(exe), str(c), "-lm", "-ldl"]
                   + ["-I" + os.path.join(ROOT, *i) for i in inc], check=True)
    return subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout


def test_jersey_jack_reads_the_line_and_the_clock_the_same(tmp_path):
    s = src("tools", "jjp_emu", "jjp_quiet.c")
    parse = s[s.index("static int qh_time"):s.index("static void qh_cfg")]
    inside = s[s.index("static int qh_inside"):]
    inside = inside[:inside.index("\n") + 1]
    out = run_c(tmp_path, '#include <ctype.h>\n#include <stdio.h>\n#include <stdlib.h>\n#include <strings.h>\n'
                "static int qh_on, qh_start, qh_end; static double qh_vol = -1;\n" + parse + inside + "int main(void) { int ok;\n"
                + "".join('qh_vol = -1; ok = qh_parse("%s"); printf("%%d %%d %%d %%d %%g\\n", ok, qh_on, qh_start, qh_end, qh_vol);\n'
                          % v.strip() for v in GOOD)
                + "".join('printf("%%d\\n", qh_parse("%s"));\n' % v for v in BAD)
                + "".join('qh_start = %d; qh_end = %d; printf("%%d\\n", qh_inside(%d));\n' % i[:3] for i in INSIDE)
                + "return 0; }\n").splitlines()
    for line, (v, want) in zip(out, GOOD.items()):
        ok, on, a, b, vol = line.split()
        assert ok == "1" and int(on) == (want is not None), v
        if want:
            assert (int(a), int(b), float(vol)) == (want[0], want[1], -1 if want[2] is None else want[2]), v
    out = out[len(GOOD):]
    assert out[:len(BAD)] == ["0"] * len(BAD)
    assert [int(x) for x in out[len(BAD):]] == [i[3] for i in INSIDE]


def test_jersey_jack_hooks_only_what_it_can_move(tmp_path):
    """The start of each coil call is moved into a stub: an instruction it does not know leaves the call alone."""
    s = src("tools", "jjp_emu", "jjp_quiet.c")
    f = s[s.index("static int qh_insn"):s.index("static unsigned char *qh_jmp")]
    cases = {"55": 1, "4157": 2, "4889e5": 3, "89f3": 2, "85f6": 2, "4883ec18": 4, "488b4708": 4, "488b05": 0, "e8": 0,
             "0f84": 0, "eb": 0, "488b4424": 0, "8b5c": 0}
    body = "".join('{ unsigned char b[16] = {%s}; printf("%%d\\n", qh_insn(b)); }\n'
                   % ",".join("0x" + h[i:i + 2] for i in range(0, len(h), 2)) for h in cases)
    out = run_c(tmp_path, "#include <stdio.h>\n" + f + "int main(void) {\n" + body + "return 0; }\n").split()
    assert [int(x) for x in out] == list(cases.values())


PB = r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static double T; static double now_s(void) { return T; }
static void say(const char *f, ...) { va_list a; va_start(a, f); vprintf(f, a); va_end(a); puts(""); }
#include "pbquiet.h"
static int chan[64], mus;
static int vol(int c, int v) { int was = chan[c < 0 ? 0 : c]; if (v >= 0) for (int i = 0; i < 64; i++) if (c < 0 || c == i) chan[i] = v; return was; }
static int vmus(int v) { int was = mus; if (v >= 0) mus = v; return was; }
static void exp_(const char *s) { char b[32]; snprintf(b, sizeof b, "%s", s); pq_exp(b, strlen(b)); printf("%s\n", b); }
int main(void) {
    time_t t = time(NULL); struct tm tm; localtime_r(&t, &tm); int m = tm.tm_hour * 60 + tm.tm_min; char cfg[99];
    static uint8_t cur = 15, board[64], table[24 * 8]; uint8_t *b = board;
    board[0x14] = 0x48; memcpy(table + 24 * 6, &b, sizeof b); table[24 * 6 + 16] = 6;
    pq_rvol = vol; pq_rmus = vmus; for (int i = 0; i < 64; i++) chan[i] = 100; mus = 80;
    snprintf(cfg, sizeof cfg, "%d %d -1 %lx 1 0 7 -1 %lx 6", (m + 1439) % 1440, (m + 30) % 1440, (long)&cur, (long)table);
    pq_cfg(cfg); QH.row = 1; pq_arm(0);
    exp_("EA:48"); exp_("MF:06,FFFF"); printf("take %d\n", pq_take(7));
    pq_tick();
    printf("chan %d mus %d\n", chan[3] < 100 && chan[3] > 0, mus < 80 && mus > 0);
    printf("asked %d\n", pq_vol(3, 128)); printf("again %d\n", pq_vol(3, -1)); printf("low %d\n", chan[3] < 128);
    exp_("MF:06,FFFF"); exp_("MF:05,FFFF"); exp_("MF:06,1,2"); exp_("EA:49"); exp_("MF:06,FFFF"); exp_("EA:48");
    printf("take %d %d\n", pq_take(7), pq_take(8));
    T = 1; cur = 20; pq_tick();
    QH.row = 0; T = 2; pq_tick();
    printf("back %d %d %d\n", chan[2], chan[3], mus); exp_("MF:06,FFFF");
    return 0; }
'''


def test_pinball_brothers_night(tmp_path):
    out = run_c(tmp_path, PB, ("tools", "padvm")).splitlines()
    assert out[0].startswith("quiet hours: the row is On") and out[0].endswith("volume half")
    assert out[1:4] == ["EA:48", "MF:06,FFFF", "take 0"]
    assert out[4].startswith("quiet hours: on (") and "volume 15 -> 7.5, knocker and shaker off" in out[4]
    assert out[5:9] == ["chan 1 mus 1", "asked 100", "again 128", "low 1"]
    # only that motor, on that board, and never the three-field wake-up
    assert out[9:15] == ["MB:06,FFFF", "MF:05,FFFF", "MF:06,1,2", "EA:49", "MF:06,FFFF", "EA:48"]
    assert out[15] == "take 1 0"
    rest = "\n".join(out[16:])
    assert "quiet hours: volume 20 -> 10" in rest and "not fired: knocker 1 shaker 1)" in rest
    assert out[-2:] == ["back 100 128 80", "MF:06,FFFF"]                 # each channel gets back what the game asked for


def test_pinball_brothers_line():
    import mkpbmodes as B
    port = {"volume": {"at": "0x105ce0", "unit": 1, "curve": "db", "motors": "0x187ba0", "shaker_motor": 6},
            "coil_ids": {"KNOCKER": 7}}
    assert B.quiet_lines([], {"quiet_hours": "22:00 08:00 5"}, port) == ["quiet_hours 1320 480 5 105ce0 1 0 7 -1 187ba0 6"]
    assert B.quiet_lines([], {}, port) == B.quiet_lines([], {"quiet_hours": "off"}, port) == []


def test_the_ball_save_ear_goes_in_the_games_own_list():
    """Winchester's Events.register_event() takes a GameMode only: calling it with our own object stopped _ready() there,
    and every custom mode and the settings page with it."""
    with open(os.path.join(ROOT, "tools", "spooky_emu", "modes", "godot", "pad_modes.gd"), encoding="utf-8") as f:
        gd = f.read()
    assert "_Ev.register_event(" not in gd
    assert 'ears["evt_ball_save_display"] = [sv_ear] + ears.get("evt_ball_save_display", [])' in gd


def test_labyrinth_has_its_own_volume_scale():
    """Labyrinth keeps its volume as volume_master_j, 0 to 16, and sends it to the amplifier."""
    assert MJ.QUIET_VOLUME["labyrinth"] == (16, 8)


def test_a_changed_quiet_hours_file_rebuilds_the_jjp_runtime():
    with open(os.path.join(ROOT, "pinball_decryptor", "plugins", "jjp", "custom_modes.py"), encoding="utf-8") as f:
        assert '"jjp_quiet.c"' in f.read()
