"""PAD-2465: smart lights in the room follow the game: the settings, the looks, the page, and the machine's own code
(room_lights.h) driving a stand-in WLED light through whole games."""
import copy
import json
import os
import shutil
import subprocess
import sys
import time

import pytest
import yaml

from pinball_decryptor.core import room_lights as RL
from pinball_decryptor.plugins.stern import room_lights as SRL
from tests.webui_harness import web_app
from tests.wled_stand_in import Wled

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")


@pytest.fixture
def strip():
    s = Wled().start()
    yield s
    s.stop()


def _rec(*lights, **looks):
    rec = RL.default()
    rec["on"], rec["lights"] = True, list(lights)
    for k, v in looks.items():
        rec["looks"][k].update(v)
    return rec


def _wled(address="192.168.1.50"):
    return RL.new_light("wled", address, "Shelf")


def _ha(address="192.168.1.10"):
    return RL.new_light("ha", address, "", "light.game_room, light.shelf")


# ---- the settings ----
def test_nothing_goes_on_a_card_until_a_light_is_on_the_list():
    assert RL.cfg_lines(RL.default()) == []
    rec = _rec(_wled())
    assert RL.cfg_lines(rec)
    rec["on"] = False
    assert RL.cfg_lines(rec) == []


@pytest.mark.parametrize("junk", [None, 5, [], {"lights": 3, "looks": "x"}, {"lights": [None, {"kind": "hue"}], "looks": {"playing": {
    "look": "strobe", "level": "nan", "color": "red"}}}])
def test_a_damaged_record_reads_as_the_defaults(junk):
    assert RL.clean(junk) == RL.default()


@pytest.mark.parametrize("text", ["", "a b", "300.1.1.1", "https://192.168.1.50", "192.168.1.50:99999", "192.168.1.50\nfeed x"])
def test_an_address_the_machine_could_not_use_is_refused(text):
    with pytest.raises(ValueError):
        RL.split_address(text)


def test_an_address_is_taken_the_ways_people_type_it():
    assert _wled("http://192.168.1.50/")["address"] == _wled(" 192.168.1.50 ")["address"]
    assert _ha("192.168.1.10")["address"] == "192.168.1.10:8123"


# ---- the looks ----
@pytest.mark.parametrize("light", [_wled(), _ha()])
def test_every_look_is_json_a_light_takes(light):
    state = {"on": True, "bri": 90, "seg": [{"id": 0, "on": True, "bri": 200, "col": [[1, 2, 3]], "fx": 9},
                                                                      {"id": 3, "on": False, "bri": 9, "col": [[4, 5, 6]], "fx": 0}]}
    for key, _name, looks, _d in RL.MOMENTS:
        for look in looks:
            rec = _rec(light, **{key: {"look": look}})
            for moment, ms, body in RL.lines(light, RL.clean(rec)["looks"]):
                assert "\n" not in body and ms >= 0
                d = json.loads(RL.fill(body, state) if light["kind"] == "wled" else body)
                if light["kind"] == "wled" and moment not in ("normal",):
                    assert [s["id"] for s in d["seg"]] == [0, 3]


def test_a_flash_is_one_bright_moment_not_a_strobe():
    flash = [ms for m, ms, _b in RL.wled_lines(RL.default()["looks"]) if m == "jackpot"]
    assert flash == [RL.FLASH_MS] and RL.FLASH_MS >= 500


def test_a_game_without_a_moment_leaves_its_line_out():
    rec = _rec(_wled())
    assert " jackpot " in "\n".join(RL.cfg_lines(rec))
    assert " jackpot " not in "\n".join(RL.cfg_lines(rec, {"playing", "multiball", "tilt"}))


def test_the_automation_is_yaml_home_assistant_takes():
    light = _ha()
    d = yaml.safe_load(RL.ha_automation(light, 'Guns "N" Roses: {{ x }}'))
    assert d["triggers"][0]["trigger"] == "webhook" and d["triggers"][0]["webhook_id"] == light["hook"]
    assert d["triggers"][0]["local_only"] is True
    assert "light.game_room" in str(d) and "{{ x }}" not in d["alias"]
    assert "color_temp_kelvin=2700" in str(d)       # a light that was off has no color to go back to after a flash
    assert len(light["hook"]) >= 20 and _ha()["hook"] != light["hook"]      # a guess would drive somebody's lights


# ---- from the computer ----
def test_try_puts_the_light_back(strip):
    light = RL.new_light("wled", strip.address)
    assert "30 LEDs" in RL.check(light)
    for moment in ("playing", "multiball", "jackpot", "tilt"):
        n = len(strip.changes)
        RL.try_look(light, RL.default()["looks"], moment, sleep=lambda s: None)
        assert len(strip.changes) > n and strip.as_first() and not strip.bad


def test_what_is_not_a_light_is_said():
    other = Wled(brand="Something").start()
    try:
        with pytest.raises(RL.LightError, match="not a WLED"):
            RL.check(RL.new_light("wled", other.address))
        with pytest.raises(RL.LightError, match="not Home Assistant"):
            RL.check(RL.new_light("ha", other.address, "", "light.a"))
    finally:
        other.stop()


# ---- the project ----
def test_the_settings_stay_in_the_project_and_out_of_a_shared_one(tmp_path):
    from pinball_decryptor.core import project_bundle as PB
    rec = SRL.save(str(tmp_path), _rec(_wled(), _ha()))
    assert SRL.load(str(tmp_path)) == rec and SRL.wanted(str(tmp_path)) == rec
    assert RL.STAGED_KEY in PB.SIDECAR_DROP
    SRL.save(str(tmp_path), RL.default())
    assert SRL.wanted(str(tmp_path)) is None


def test_how_a_game_tells_a_jackpot():
    shout = b"\0".join(b"%s JACKPOT!" % w for w in (b"SHARK", b"BOAT", b"CHUM", b"BARREL"))
    assert SRL.jackpots(shout) == ([], "!")
    assert SRL.jackpots(b"\0DRAGON JACKPOT\0") == ([], "plain")
    assert SRL.jackpots(b"\0nothing here at all\0") == ([], "")
    assert SRL.card_lines(None, shout) == ["jackpot text !"]


def test_only_a_game_that_tells_offers_a_jackpot():
    class P:
        game_dir = "sword_of_rage_le"
    assert not SRL.knows_jackpots(P)
    P.game_dir = "godzilla_le"
    assert SRL.knows_jackpots(P)


# ---- the page ----
def _until(w, ok, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        w.drain()
        if ok(w.state("network")):
            return w.state("network")["lights"]
        time.sleep(0.05)
    raise AssertionError(w.state("network")["lights"])


def test_the_page(tmp_path, strip):
    from tests.test_webui_modes import _card_project, _project
    proj = _card_project(tmp_path / "le", "godzilla_le-1_16_0.raw")
    with web_app(tmp_path, mfr="stern") as w:
        _project(w, proj)
        w.call("network.open_sub", "lights")
        st = w.state("network")["lights"]
        assert not st["missing"] and st["lights"] == [] and not st["on"]
        assert w.call("network.lights_add", "wled", "my strip") is False
        assert w.state("network")["lights"]["note_kind"] == "err"
        assert w.call("network.lights_add", "wled", strip.address) is True
        st = _until(w, lambda n: n["lights"]["lights"] and not n["lights_busy"])
        assert st["on"] and st["lights"][0]["note_kind"] == "ok"            # the first light switches it on
        assert next(x for x in w.state("network")["subs"] if x["key"] == "lights")["on"] is True
        w.call("network.lights_add", "wled", strip.address)
        assert "already" in _until(w, lambda n: not n["lights_busy"] and n["lights"]["note"])["note"]
        w.call("network.lights_look", "jackpot", {"look": "color", "level": 55, "nonsense": 1})
        assert SRL.load(str(proj))["looks"]["jackpot"] == {"look": "color", "level": 55, "color": "#ffffff"}
        assert w.call("network.lights_add", "ha", strip.address, "", "") is False
        w.call("network.lights_add", "ha", "127.0.0.1:1", "", "light.a")    # nothing there: kept, and said
        st = _until(w, lambda n: len(n["lights"]["lights"]) == 2 and not n["lights_busy"])
        assert st["lights"][1]["note_kind"] == "err"
        assert "webhook_id" in w.call("network.lights_automation", 1) and w.call("network.lights_automation", 0) == ""
        w.call("network.lights_remove", 1)
        w.call("network.lights_remove", 0)
        assert w.state("network")["lights"]["lights"] == []


def test_a_spike_3_project_says_why(tmp_path):
    with web_app(tmp_path, mfr="stern", era="spike3") as w:
        w.call("network.open_sub", "lights")
        assert w.state("network")["sub"] in ("", "lights")
        lights = w.state("network")["lights"]
        assert lights is None or lights["missing"]


# ---- the machine's own code ----
HARNESS = r'''
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>
#define FEED_HOST_MAX 96
#define FEED_PATH_MAX 160
static unsigned long pm_ms(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000ul + t.tv_nsec / 1000000; }
@LIFTED@
#define RL_FMT snprintf
#define RL_SAY(...) (printf(__VA_ARGS__), printf("\n"))
#define RL_ERRNO() errno
#include "room_lights.h"
static unsigned long worst;
static void run(unsigned ms)
{
    unsigned long end = pm_ms() + ms;
    while (pm_ms() < end) {
        unsigned long t = pm_ms();
        rl_tick();
        t = pm_ms() - t;
        if (t > worst) worst = t;
        usleep(1000);
    }
}
int main(int argc, char **argv)
{
    static char raw[65536];
    char *p, *q;
    int i;
    FILE *f = fopen(argv[1], "rb");
    setbuf(stdout, 0);
    if (argc > 2 && !strcmp(argv[2], "words")) {
        while (fgets(raw, sizeof raw, f)) {
            raw[strcspn(raw, "\n")] = 0;
            for (p = raw; *p; p++) if (*p == '|') *p = 10;
            printf("%d%d\n", rl_jackpot_words(raw, 1) != 0, rl_jackpot_words(raw, 0) != 0);
        }
        return 0;
    }
    raw[fread(raw, 1, sizeof raw - 1, f)] = 0;
    for (p = raw; *p; p = q) {
        const char *bad = 0;
        q = strchr(p, '\n') + 1;
        if (!strncmp(p, "light ", 6) || !strncmp(p, "look ", 5)) bad = rl_line(p);
        else rl_room_line(p);
        if (bad) printf("LEFT OUT %s\n", bad);
    }
    for (i = 2; i < argc; i++) {
        const char *a = argv[i];
        printf("AT %s\n", a);
        if (!strcmp(a, "game")) rl_game(pm_ms());
        else if (!strcmp(a, "over")) rl_over(pm_ms());
        else if (!strcmp(a, "mb1")) rl_multiball(1, pm_ms());
        else if (!strcmp(a, "mb0")) rl_multiball(0, pm_ms());
        else if (!strcmp(a, "jackpot")) rl_shot(RL_JP, pm_ms());
        else if (!strcmp(a, "tilt")) rl_shot(RL_TILT, pm_ms());
        else run((unsigned)atoi(a));
    }
    printf("WORST %lu\n", worst);
    return 0;
}
'''


def _lift(src, name):
    """A static function of the runtime, whole."""
    import re
    at = re.search(r"^static [a-z0-9_ ]+\**%s\([^;{]*\)\s*\{" % name, src, re.M).start()
    depth, i = 0, src.index("{", at)
    while True:
        depth += {"{": 1, "}": -1}.get(src[i], 0)
        i += 1
        if not depth:
            return src[at:i]


@pytest.fixture(scope="module")
def machine(tmp_path_factory):
    cc = shutil.which("gcc")
    if not cc or not sys.platform.startswith("linux"):
        pytest.skip("needs gcc on Linux: the header has the machine's own Linux socket numbers")
    d = tmp_path_factory.mktemp("rl")
    with open(os.path.join(SDK, "pad_mode_runtime.c"), encoding="utf-8") as f:
        src = f.read()
    lifted = "\n".join(_lift(src, n) for n in ("str_starts", "hexval", "number", "feed_ipv4", "feed_parse_url", "feed_status"))
    (d / "h.c").write_text(HARNESS.replace("@LIFTED@", lifted), encoding="utf-8")
    subprocess.run([cc, "-Wall", "-Wno-unused-function", "-fsanitize=address,undefined", "-fno-sanitize-recover", "-I", SDK,
                    "-o", str(d / "h"), str(d / "h.c")], check=True)

    def run(rec, *steps):
        (d / "cfg").write_text("\n".join(RL.cfg_lines(rec)) + "\n", encoding="utf-8")
        r = subprocess.run([str(d / "h"), str(d / "cfg")] + [str(s) for s in steps], capture_output=True, text=True, timeout=60)
        assert r.returncode == 0 and "LEFT OUT" not in r.stdout, r.stdout + r.stderr
        assert int(r.stdout.rsplit("WORST ", 1)[1]) < 100, r.stdout     # it never waits for a light (a second would be a wait)
        return r.stdout
    run.exe, run.dir = str(d / "h"), d
    return run


def test_a_whole_game(machine, strip):
    out = machine(_rec(RL.new_light("wled", strip.address)), "game", 400, "jackpot", 1100, "mb1", 400, "mb0", 300, "tilt", 300,
                  "over", 1500)
    looks = [(b.get("bri"), b["seg"][0].get("fx"), b["seg"][0]["col"][0]) for _t, b, _s in strip.changes if "seg" in b]
    first = strip.first["seg"][0]
    assert not strip.bad, strip.bad
    assert looks[0][0] == 64 and looks[0][2] == first["col"][0], out        # dim: its own colors
    assert looks[1] == (255, 0, [255, 255, 255])                            # the jackpot
    assert looks[2] == looks[0]                                             # and back
    assert (looks[3][1], looks[3][2]) == (2, [32, 80, 255])                 # multiball breathes
    assert any(k[2] == [255, 0, 0] for k in looks[4:])                      # the tilt
    assert strip.as_first() and strip.state["on"] == strip.first["on"]


def test_the_drawn_room_is_told_each_moment(machine):
    """PAD-2616: the emulators' word alone, no light on the list: the log says each moment."""
    steps = [str(s) for s in ("game", 50, "jackpot", 50, "mb1", 50, "mb0", 50, "tilt", 50, "over", 50)]
    (machine.dir / "room").write_text("room\n")
    (machine.dir / "none").write_text("off\n")
    said = [[x[6:] for x in subprocess.run([machine.exe, str(machine.dir / f)] + steps, capture_output=True, text=True, timeout=60,
                                           check=True).stdout.splitlines() if x.startswith("room: ")] for f in ("room", "none")]
    assert [x for x in said[0] if x != "ready"] == ["playing", "jackpot", "multiball on", "multiball off", "tilt", "over"]
    assert said[1] == []


def test_a_light_that_was_off_goes_off_again(machine):
    base = Wled()
    state = copy.deepcopy(base.state)
    base.server.server_close()
    state["on"] = False
    s = Wled(state=state).start()
    try:
        machine(_rec(RL.new_light("wled", s.address)), "game", 300, "over", 400)
        assert s.changes[0][1]["on"] is True and s.state["on"] is False and s.as_first()
    finally:
        s.stop()


def test_a_light_that_is_away_never_holds_the_game_or_the_others(machine, strip):
    dead = [RL.new_light("wled", a) for a in ("127.0.0.1:1", "10.255.255.1")]
    machine(_rec(dead[0], RL.new_light("wled", strip.address), dead[1]), "game", 300, "jackpot", 1000, "over", 500)
    assert strip.as_first() and len(strip.changes) >= 4


def test_a_light_that_comes_on_mid_game_joins_in(machine):
    import threading
    first = Wled()
    port = int(first.address.rsplit(":", 1)[1])
    first.server.server_close()
    late = []
    threading.Timer(1.0, lambda: late.append(Wled(port=port).start())).start()
    machine(_rec(RL.new_light("wled", "127.0.0.1:%d" % port)), "game", 7000, "over", 1500)
    try:
        assert late[0].changes[0][1]["bri"] == 64 and late[0].as_first()
    finally:
        late[0].stop()


def test_the_words_of_a_jackpot(machine):
    lines = [("SHARK JACKPOT!", "11"), ("SUPER JACKPOT!\n1,000,000", "10"), ("SHOOT RAMP FOR JACKPOT!", "00"),
             ("JACKPOT!\nMJOLNIR ATTACK IS LIT", "10"), ("MJOLNIR ATTACK JACKPOT!", "11"),
             ("13 MORE FOR +1X DESTRUCTION JACKPOT", "00"), ("JACKPOT VALUE: 475,000", "00"), ("SHOOT RAMP\nFOR JACKPOT!", "00"),
             ("JACKPOT IS LIT", "00"), ("JACKPOT + 300,000 = 1,050,000", "00"), ("DRAGON JACKPOT", "01"),
             ("JACKPOT CHAMPION", "00"), ("PRESS START", "00"), ("JACKPOT VALUE", "00"), ("Mechagodzilla Jackpot!", "11")]
    (machine.dir / "w").write_text("\n".join(t.replace("\n", "|") for t, _ in lines) + "\n", encoding="utf-8")
    r = subprocess.run([machine.exe, str(machine.dir / "w"), "words"], capture_output=True, text=True, timeout=20)
    got = dict(zip((t for t, _ in lines), r.stdout.split()))
    assert got == dict(lines)
