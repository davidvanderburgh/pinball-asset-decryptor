"""PAD-1796: the Barrels of Fun runtime's health counts and crash records (tools/padvm/padvm_health.h).

The header reads the FAST lines the runtime already sees; a C harness feeds it lines as the board and the game send
them.  Needs gcc: Linux CI runs it; on Windows it skips (run it in WSL).  The rig proof (Dune, every driver and switch
count equal to the emulated board's own) is in docs/plans/machine_flight_recorder_spike3_pad1796.md."""
import os
import re
import shutil
import subprocess
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HARNESS = os.path.join(REPO, "tests", "padvm_health_harness.c")
needs_gcc = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"),
                               reason="needs gcc on Linux")  # the machines' own preload code: glibc, link.h, ucontext


def _run(tmp_path, *mode):
    exe = str(tmp_path / "harness")
    r = subprocess.run(["gcc", "-O1", "-Wall", "-Wno-unused-function", "-o", exe, HARNESS, "-ldl", "-lpthread"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    r = subprocess.run([exe, str(tmp_path), *mode], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return (tmp_path / "pad_health.log").read_text(), (tmp_path / "pad_crash.log").read_text()


def _counts(health):
    sw = {int(a): (int(b), int(c)) for a, b, c in re.findall(r"\[sw\] (\d+) on (\d+) off (\d+)", health)}
    co = {a: tuple(map(int, (b, c, d))) for a, b, c, d in
          re.findall(r"\[coil\] (\w+) pulses (\d+) holds (\d+) rule fires (\d+)", health)}
    return sw, co


@needs_gcc
def test_pinball_brothers_frames(tmp_path):
    """Pinball Brothers' own I/O board (Alien, ABBA, Queen): binary frames, told from FAST by the game's first write."""
    health, _ = _run(tmp_path, "pb")
    sw, co = _counts(health)
    assert 5 not in sw                         # came before the game's first write: the board kind not known yet
    assert 42 not in sw                        # made in the read-switch reply already, so its change frame is no edge
    assert sw[43] == (1, 0)
    assert sw[37] == (2, 1)                    # a frame split over two reads put together
    assert sw[39] == (1, 1)
    assert "switch edges 6," in health
    assert co["1"] == (1, 0, 0)                # mode 5 a pulse; mode 0 only configures
    assert co["2"] == (0, 2, 0)                # mode 7 and 0x4A both held on; 0x4B fires nothing
    assert co["3"] == (1, 0, 0)                # the long form, split over two writes
    assert co["10"] == (0, 0, 2)               # switch 37's rule, made twice
    assert co["11"] == (0, 0, 1) and co["12"] == (0, 0, 1)
    assert "coil fires 8," in health


@needs_gcc
def test_spooky_warden_messages(tmp_path):
    """Spooky's Warden (Scooby-Doo, Beetlejuice, Texas Chainsaw, Evil Dead), read through the Unity runtime."""
    health, _ = _run(tmp_path, "warden")
    sw, co = _counts(health)
    assert 5 not in sw and 16 not in sw         # before the board was known; made in the get_switch_state reply
    assert sw[17] == (1, 0)
    assert sw[14] == (2, 1)                    # a stepper reply's byte that looks like a message start is no switch
    assert sw[42] == (1, 0)
    assert "switch edges 5," in health
    assert co["3"] == (1, 0, 0)
    assert co["4"] == (0, 2, 0)                # 131 on a coil held already fires nothing; after 130 it does
    assert co["5"] == (0, 2, 0)                # 191's hold timed out, so 131 holds it again
    assert co["14"] == (0, 0, 1)               # switch 14's rule, until 147 cleared it
    assert co["15"] == (0, 0, 1)               # the flipper button's coil
    assert "coil fires 7," in health


@needs_gcc
def test_spooky_pinotaur_messages(tmp_path):
    """Spooky's Pinotaur (Halloween, Ultraman): every message says its own length."""
    health, _ = _run(tmp_path, "pinotaur")
    sw, co = _counts(health)
    assert 16 not in sw
    assert sw[14] == (2, 1)
    assert sw[42] == (1, 0)                    # after a row read back full of bytes like a message start
    assert "switch edges 4," in health
    assert co["3"] == (1, 0, 0)
    assert co["4"] == (0, 2, 0)                # patter on a coil held already fires nothing; after 22 it does
    assert co["14"] == (0, 0, 1) and co["15"] == (0, 0, 1)
    assert "coil fires 5," in health


@needs_gcc
def test_a_fault_mono_handles_is_no_crash(tmp_path):
    """Mono turns a fault in managed code into an exception and returns: that record comes back out."""
    exe = str(tmp_path / "harness")
    r = subprocess.run(["gcc", "-O1", "-Wall", "-Wno-unused-function", "-o", exe, HARNESS, "-ldl", "-lpthread"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    r = subprocess.run([exe, str(tmp_path), "mono"], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    crash = (tmp_path / "pad_crash.log").read_text()
    assert len(re.findall(r"^\[crash\]", crash, re.M)) == 1
    assert "SIGFPE" not in crash
    assert "  sent by another program, pid 4242" in crash
    assert "afterwards: the game's own handler returned" in crash


def test_the_spooky_unity_runtime_counts_the_board():
    """padgate.c counts what really goes to the board (after the video-mode gate) and what comes back."""
    src = open(os.path.join(REPO, "tools", "spooky_emu", "modes", "unity", "padgate.c"), encoding="utf-8").read()
    assert "pad_count_out(fd, tmp, w);" in src                 # the gate's filtered bytes
    assert "pad_count_out(gate_fd, m, w);" in src              # the kick
    assert src.count("pad_count_in(fd, buf") == 2              # read and read_serial
    unity = open(os.path.join(REPO, "tools", "spooky_emu", "modes", "unity", "padunity.c"), encoding="utf-8").read()
    assert '#include "../../../padvm/padvm_health.h"' in unity
    assert "ph_handled_ok = 1; ph_init(dir);" in unity


@needs_gcc
def test_switch_edges_follow_the_board_lines(tmp_path):
    health, _ = _run(tmp_path)
    sw = {int(a): (int(b), int(c)) for a, b, c in re.findall(r"\[sw\] (\d+) on (\d+) off (\d+)", health)}
    assert 0x49 not in sw                      # active in SA: already, so its -L is no edge
    assert sw[0x4A] == (1, 0)                  # closed in SA: but reversed by SL: inactive until its -L
    assert 0 not in sw                         # the BICS board's -L:0 is not switch 0
    assert sw[0x38] == (3, 2)                  # split read put together; a repeated level is no edge
    assert sw[0x3B] == (1, 1)
    assert "switch edges 8," in health


@needs_gcc
def test_driver_pulses_holds_and_rule_fires(tmp_path):
    health, _ = _run(tmp_path)
    co = {a: tuple(map(int, (b, c, d))) for a, b, c, d in
          re.findall(r"\[coil\] (\w+) pulses (\d+) holds (\d+) rule fires (\d+)", health)}
    assert co["3"] == (2, 0, 0)                # TL:03,01 twice
    assert co["1E"] == (0, 2, 0)               # TL:1E,03 on, on again (no count), off, on
    assert co["10"] == (0, 0, 2)               # live rule (trigger 01): fires on 0x38 going active, until TL:10,02
    assert co["20"] == (0, 0, 1)               # pointed at 0x3B by a DL: split over writes, then armed by TL:20,00
    assert "coil fires 7," in health


@needs_gcc
def test_a_crash_record_says_who_sent_it(tmp_path):
    _, crash = _run(tmp_path)
    assert re.search(r"^\[start\] .* pid \d+, start 1$", crash, re.M)
    assert re.search(r"^\[crash\] .*: SIGSEGV, up \d+ s$", crash, re.M)
    assert "  sent by another program, pid 4242" in crash
    assert re.search(r"last switch edges:( \d+ [+-]\d+){8}$", crash, re.M)


def test_the_runtime_counts_before_any_video_mode_check():
    """The health counts run whether or not a video mode is installed: ph_in/ph_out come before the C.ok returns."""
    src = open(os.path.join(REPO, "tools", "padvm", "padvm_fast.c"), encoding="utf-8").read()
    assert '#include "padvm_health.h"' in src
    i = src.index("ph_in(fd, buf, r);")
    assert src.index("if (!C.ok) return r;") > i
    w = src.index("ph_out(fd, buf, n);")
    assert src.index("!C.ok || n == 0) return real_write", w) > w
    assert 'ph_init(getenv("PADVM_DIR"));' in src


def test_the_pinball_brothers_runtime_counts_before_any_video_mode_check():
    src = open(os.path.join(REPO, "tools", "padvm", "padvm_pbio.c"), encoding="utf-8").read()
    assert '#include "padvm_health.h"' in src
    # PAD-2032: the custom modes read the board without a video mode too (pm_io), after the count; PAD-2373: so do the remote buttons (BT.on)
    assert len(re.findall(r"ph_any_in\(fd, buf, r\);[^\n]*\n\s*if \(!C\.ok && !pm_io\(\) && !pm_fast\(\) && !BT\.on\) return r;", src)) == 2   # read, __read_chk
    assert re.search(r"ph_any_in\(fd, s, \(long\)strlen\(s\)\);\n\s*pm_fast_line\(s\);[^\n]*\n\s*if \(C\.ok \? !C\.fast : !pm_fast\(\)\) return r;", src)   # Predator's fgets
    w = src.index("ph_any_out(fd, buf, n);")
    assert src.index("(!C.ok && !gate) || fd < 0", w) > w
    assert 'if (role == 1) ph_init(getenv("PADVM_DIR"));' in src


# ---- Spike 1 (tools/padvm/s1/s1_health.h, inside the grown game program) ----

S1_HARNESS = os.path.join(REPO, "tests", "padvm_s1_health_harness.c")


def _s1(tmp_path, mode=None):
    exe = str(tmp_path / "s1harness")
    r = subprocess.run(["gcc", "-O1", "-Wall", "-Wno-unused-function", "-o", exe, S1_HARNESS, "-lpthread"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    r = subprocess.run([exe, str(tmp_path)] + ([mode] if mode else []), capture_output=True, text=True, timeout=60)
    d = tmp_path / "padvm"
    read = lambda n: (d / n).read_text() if (d / n).exists() else ""       # noqa: E731
    return r, read("pad_health.log"), read("pad_crash.log")


@needs_gcc
def test_spike1_switch_edges_and_coil_fires(tmp_path):
    r, health, _ = _s1(tmp_path)
    assert r.returncode == 0, r.stderr
    assert "health: counting switches and coils, crash records on (2 from before)" in r.stderr
    sw, co = _counts(health)
    assert sw == {8 * 64 + 1: (1, 1), 10 * 64 + 8: (1, 0), 10 * 64 + 63: (1, 0)}   # the first read and before-start: none
    assert co == {"902": (2, 1, 0), "A05": (1, 0, 0)}     # pulse, pulse, hold; the coil alone; odd/reads/replies not
    assert re.search(r"^\[health\] \d{4}-\d\d-\d\d \d\d:\d\d:\d\d game pid \d+, up 60 s, switch edges 4, coil fires 4, "
                     r"starts 0, crashes 2 \(this run 0\), cpu \d+\.\d s, max rss [1-9]\d* kB$", health, re.M)


@needs_gcc
def test_spike1_crash_record_then_the_games_own_handler(tmp_path):
    r, health, crash = _s1(tmp_path, "chain")
    assert r.returncode == 0, r.stderr
    assert "health: our crash handler is back in front of the game's" in r.stderr
    rec = crash.split("[crash]")[3]
    assert "SIGSEGV, up 2 s" in rec and "  sent by another program, pid 4242" in rec
    assert re.search(r"last switch edges: 500 \+513 500 -513 500 \+648 500 \+703\n", rec)
    assert rec.endswith("  afterwards: the game's own handler returned\n")
    assert "crashes 3 (this run 1)" in health                     # the file is written with the record


@needs_gcc
def test_spike1_a_crash_with_no_game_handler_still_ends_the_game(tmp_path):
    r, _, crash = _s1(tmp_path, "raise")
    assert r.returncode == -11                                    # the default SIGSEGV after the record
    assert "  the game stopped itself on purpose (abort or a failed check)" in crash.split("[crash]")[3]


def test_spike1_runtime_counts_where_the_game_reads_and_drives():
    src = open(os.path.join(REPO, "tools", "padvm", "s1", "padvm_s1.c"), encoding="utf-8").read()
    assert '#include "s1_health.h"' in src
    assert ("s1h_inputs(node, nodes[node], b, nodes_seen[node]);\n"
            "        s1r_inputs(node, nodes[node], b, nodes_seen[node]);\n") in src   # PAD-2162: the rules host reads the same edges
    # both before the bytes they compare with are replaced (PAD-2645's initials read them in between too)
    assert src.count("memcpy(nodes[node], b, 8);") == 1
    assert src.index("s1r_inputs(node, nodes[node]") < src.index("ini_keeps(node, nodes[node]") < src.index("memcpy(nodes[node], b, 8);")
    assert src.count("s1h_tick();") == 2                          # both frame hooks: the packer and show_buffers_pdi
    assert "    s1h_tx(tx);\n    return g_transfer(tx, rx);" in src
    from pinball_decryptor.plugins.stern import spike1_video_modes as SV
    wire = {"left": (8, 2), "right": (8, 3), "action": (1, 11), "hold": (8, 4), "hide": [], "ends": []}
    assert "#define S1_TRANSFER 1" in SV.data_header("nh", "NH", b"p", b"s", 0, [], (1, 0), wire, {"transfer": True})
    assert "#define S1_TRANSFER 0" in SV.data_header("nh", "NH", b"p", b"s", 0, [], (1, 0), wire)
    plug = open(os.path.join(REPO, "pinball_decryptor", "plugins", "stern", "spike1_video_modes.py"), encoding="utf-8").read()
    assert 'TRANSFER + "=pad_transfer"' in plug


# ------------------------------------------------------------------------------------- American Pinball (procgame)
def _proc_health(monkeypatch, tmp_path, dp=False):
    """padvm_proc.py's Health on stand-in procgame (or dp) modules, feeding a stand-in padvm_py.so."""
    import sys
    import types
    calls = []

    class Lib(object):
        def __getattr__(self, name):
            return lambda *a: calls.append((name,) + a)

    class GameController(object):
        def __init__(self):
            self.events = []

        def process_event(self, event):
            self.events.append(event)

    class Driver(object):
        default_pulse_time = 30

        def __init__(self, game, number):
            self.game, self.number = game, number

        def pulse(self, milliseconds=None):
            pass

        def future_pulse(self, milliseconds=None, timestamp=0):
            pass

        def patter(self, on_time=10, off_time=10, original_on_time=0, now=True):
            if dp:                                         # dp's patter goes through schedule
                self.schedule(0xFF, 0, now)

        def pulsed_patter(self, on_time=10, off_time=10, run_time=0, now=True):
            pass

        def schedule(self, schedule, cycle_seconds=0, now=True):
            pass

        def enable(self):
            self.schedule(0xFFFFFFFF, 0, True)

        def disable(self):
            pass

    if dp:
        main, drv = types.ModuleType("dp.main"), types.ModuleType("dp.driver")
        main.Main, drv.Driver = GameController, Driver
        top = types.ModuleType("dp")
        top.main, top.driver = main, drv
        mods = (("dp", top), ("dp.main", main), ("dp.driver", drv))
        monkeypatch.delitem(sys.modules, "procgame.game", raising=False)
    else:
        game_mod = types.ModuleType("procgame.game")
        game_mod.GameController = GameController
        items = types.ModuleType("procgame.game.gameitems")
        items.Driver = Driver
        game_mod.gameitems = items
        pg = types.ModuleType("procgame")
        pg.game = game_mod
        mods = (("procgame", pg), ("procgame.game", game_mod), ("procgame.game.gameitems", items))
    for k, v in mods:
        monkeypatch.setitem(sys.modules, k, v)
    monkeypatch.setattr(sys, "excepthook", lambda *a: calls.append(("hook0",)))
    monkeypatch.setenv("PADVM_DIR", str(tmp_path))
    src = open(os.path.join(REPO, "tools", "padvm", "padvm_proc.py"), encoding="utf-8").read()
    assert src.rstrip().endswith("_install()")
    end = src.index('if __name__ == "padvm_health":')     # the module's last lines start it
    g = {"__name__": "padvm_proc_test", "__file__": str(tmp_path / "padvm_proc.py")}
    exec(compile(src[:end], "padvm_proc.py", "exec"), g)
    g["Health"](Lib()).install()
    gc = GameController()
    coils = {"a": Driver(gc, 4), "b": Driver(gc, 33)}
    gc.coils = coils
    if dp:                                                 # dp's drivers reach the game through Main.instance
        GameController.instance = gc
        for d in coils.values():
            del d.game
    return gc, Driver, calls


def test_ap_switch_events_and_coil_fires_count_as_the_board_reads_them(monkeypatch, tmp_path):
    gc, Driver, calls = _proc_health(monkeypatch, tmp_path)
    for kind, sw in ((1, 7), (2, 7), (3, 9), (4, 9), (5, 7), (6, 0)):     # 5 and 6: DMD frame, timer - no switch
        gc.process_event({"type": kind, "value": sw})
    assert len(gc.events) == 6                                           # the game still gets every event
    a, b, lamp = gc.coils["a"], gc.coils["b"], Driver(gc, 80)
    a.pulse(); a.pulse(0); a.future_pulse(milliseconds=20); a.patter()
    b.pulsed_patter(10, 10, 200); b.pulsed_patter(10, 10, 0); b.schedule(0); b.schedule(0xFF, 2); b.enable()
    lamp.pulse(); lamp.enable()                                          # lamps are drivers too: not counted
    got = [c for c in calls if c[0] != "say"]
    assert got == [("padvm_health_switch", 7, 1), ("padvm_health_switch", 7, 0), ("padvm_health_switch", 9, 1),
                   ("padvm_health_switch", 9, 0),
                   ("padvm_health_coil", 4, 0), ("padvm_health_coil", 4, 1), ("padvm_health_coil", 4, 0),
                   ("padvm_health_coil", 4, 1),
                   ("padvm_health_coil", 33, 0), ("padvm_health_coil", 33, 1), ("padvm_health_coil", 33, 0),
                   ("padvm_health_coil", 33, 1)]


def test_ap_an_error_nothing_caught_is_recorded_then_the_game_s_hook_runs(monkeypatch, tmp_path):
    import sys
    gc, Driver, calls = _proc_health(monkeypatch, tmp_path)
    try:
        {}["ball_trough"]
    except KeyError:
        sys.excepthook(*sys.exc_info())
    err = [c for c in calls if c[0] == "padvm_health_error"]
    assert len(err) == 1 and err[0][1].startswith(b"KeyError: 'ball_trough' (test_padvm_health.py line ")
    assert calls[-1] == ("hook0",)


def test_ap_ships_the_health_library_and_counts_before_any_video_mode_check():
    from pinball_decryptor.plugins.ap import video_modes as AV
    assert os.path.basename(AV.HEALTH) == "padvm_py.so" and "(RUNTIME, LIBRARY, HEALTH)" in open(
        AV.__file__.replace(".pyc", ".py"), encoding="utf-8").read()
    src = open(os.path.join(REPO, "tools", "padvm", "padvm_proc.py"), encoding="utf-8").read()
    body = src[src.index("def _install():"):]
    assert body.index("_health()") < body.index("read_cfg()")
    c = open(os.path.join(REPO, "tools", "padvm", "padvm_py.c"), encoding="utf-8").read()
    for name in ("padvm_health_init", "padvm_health_switch", "padvm_health_coil", "padvm_health_error"):
        assert "HOOK void %s(" % name in c
    # the rig's board side (the proof's other instrument) is off unless asked for
    run = open(os.path.join(REPO, "tools", "ap_emu", "py", "aprun.py"), encoding="utf-8").read()
    assert '_WIRE = os.environ.get("AP_WIRE_LOG")' in run and "\nif _WIRE:\n" in run


def test_proc_a_hold_sent_again_while_on_is_one_fire(monkeypatch, tmp_path):
    """Rick and Morty sends the same schedule to a coil already on (the board sees no change): one hold
    until the coil is let go (disable, a schedule of 0, a pulse)."""
    gc, Driver, calls = _proc_health(monkeypatch, tmp_path)
    a = gc.coils["a"]
    a.enable(); a.enable(); a.schedule(0xFF); a.disable(); a.enable(); a.schedule(0); a.patter(); a.pulse(); a.patter()
    assert [c[1:] for c in calls if c[0] == "padvm_health_coil"] == [(4, 1), (4, 1), (4, 1), (4, 0), (4, 1)]


def test_dp_counts_through_its_own_names_and_once_per_call(monkeypatch, tmp_path):
    gc, Driver, calls = _proc_health(monkeypatch, tmp_path, dp=True)
    gc.process_event({"type": 1, "value": 66})
    gc.process_event({"type": 2, "value": 66})
    a = gc.coils["a"]
    a.patter(); a.pulse(); a.schedule(0xFF, 1)
    Driver(gc, 80).pulse()                                               # not one of the game's coils
    got = [c for c in calls if c[0] != "say"]
    assert got == [("padvm_health_switch", 66, 1), ("padvm_health_switch", 66, 0), ("padvm_health_coil", 4, 1),
                   ("padvm_health_coil", 4, 0), ("padvm_health_coil", 4, 0)]



def test_cgc_builds_the_health_header_in_and_counts_before_the_video_mode_loads(tmp_path):
    """Chicago Gaming: the video mode library the Write compiles carries the counts (vm_cgc_runtime.h includes the
    shared header, copied beside it), started from the program check on, before the mode's names or pack are looked
    at; the health files go in the game's own folder. The rig proofs (Medieval Madness, Cactus Canyon: every coil fire
    and switch edge equal to the rig's own) are in the plan."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("t1676", os.path.join(REPO, "tests", "test_pad1676_cgc_video_modes.py"))
    t = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(t)
    t._project(str(tmp_path))
    t.VM.refresh(str(tmp_path))
    gen = os.path.join(str(tmp_path), *t.VM.GEN_DIR.split("/"))
    with open(os.path.join(gen, "include", "padvm_health.h"), "rb") as a, \
            open(os.path.join(REPO, "tools", "padvm", "padvm_health.h"), "rb") as b:
        assert a.read() == b.read()
    with open(os.path.join(gen, "pad_video_modes.c"), encoding="utf-8") as f:
        src = f.read()
    # glibc 2.38+ headers under _GNU_SOURCE turn sscanf into __isoc23_sscanf, which the machine's 2.13 lacks
    assert "_GNU_SOURCE" not in src and "#define kill vm_engine_kill" in src
    with open(os.path.join(gen, "include", "vm_cgc_runtime.h"), encoding="utf-8") as f:
        rt = f.read()
    init = rt[rt.index("static void vmc_init(void)"):]
    assert init.index("VMC_PROGRAM") < init.index("vmc_health(exe)") < init.index("vmc_glue()")
    assert '#include "padvm_health.h"' in rt and "ph_init(dir)" in rt
    # a fault a handler fixed and returned from is no crash (the rig's stand-in for the kernel's alignment fixups)
    assert rt.index("ph_handled_ok = 1;") < rt.index("ph_init(dir)")
    for name in ("emu_getPF_Sw", "emu_getSys_Sw", "wms_sol_get", "z5_sw_get", "z5_sol_get_logical", "z5_flash_get"):
        assert 'vmc_sym("%s")' % name in rt


def test_cgc_rig_logs_the_switch_edges_the_health_counts_use():
    """The rig's events (tools/cgc_emu/cgcshim.c, $CGC_EVENTS) carry a line per switch change the game can read, under
    the health counts' own numbers, so a rig run checks them."""
    with open(os.path.join(REPO, "tools", "cgc_emu", "cgcshim.c"), encoding="utf-8") as f:
        src = f.read()
    assert r'"%lu sw %d %s\n"' in src and "(bank ? 91 : 1) + bit" in src
    assert "set_pf(a, b)" not in src and "set_sys(a, b, c)" not in src     # every write goes through the logging
