"""PAD-1675: video modes on Spooky games - libpadvm (core/video_mode/engine/vm_host.c: the engine and its software
drawing backend as one native library), the build (plugins/spooky/video_modes.py), the checker and stager
(tools/spooky_emu/modes/mkspkmodes.py), the cabinet's buttons per title, the Unity runtime's sources, and the Spooky
Modes page's New video mode.

The play itself is proven in the emulator on Scooby-Doo 2025.12.01.09 (scripts/pad1675_runs.py, C:/tmp/PAD-1675/rig,
docs/plans/video_mode_maker.md "PAD-1675")."""
import ctypes
import os
import re
import subprocess
import sys
import tempfile
import time

import pytest

from pinball_decryptor.core.video_mode import compiler as C
from pinball_decryptor.core.video_mode import kinds as K
from pinball_decryptor.core.video_mode.engine import build as EB
from pinball_decryptor.plugins.spooky import custom_modes as SM
from pinball_decryptor.plugins.spooky import video_modes as SV

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UNITY = os.path.join(REPO, "tools", "spooky_emu", "modes", "unity")
SCOOBY = "scooby_doo-2025.12.01.09"
UNITY_TITLES = {SCOOBY: ("left_flipper_button", "right_flipper_button", "action_button", "ACTION"),
                "beetlejuice-2026.09.15.11": ("left_flipper_button", "right_flipper_button", "action_button", "ACTION"),
                "evil_dead-2026.07.15": ("leftFlipper", "rightFlipper", "actionButton", "ACTION"),
                "texas_chainsaw-1.00": ("leftFlipper", "rightFlipper", "actionButton", "ACTION"),
                "halloween_78-1.18.1": ("leftFlipper", "rightFlipper", "startButton", "START"),
                "ultraman-1.18": ("leftFlipper", "rightFlipper", "startButton", "START")}


@pytest.fixture
def modes_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_SPOOKY_MODES_DIR", str(tmp_path / "spooky_modes"))
    return tmp_path / "spooky_modes"


# ------------------------------------------------------------------------------------ libpadvm
def test_the_prebuilt_library_is_built_from_these_sources():
    sha = os.path.join(os.path.dirname(EB.HOST_LINUX), "libpadvm.so.sha")
    assert os.path.isfile(EB.HOST_LINUX), "python pinball_decryptor/core/video_mode/engine/build.py host"
    with open(sha) as f:
        assert f.read().strip() == EB.host_hash(), "libpadvm.so is older than its C: build.py host"
    with open(EB.HOST_LINUX, "rb") as f:
        head = f.read(20)
    assert head[:4] == b"\x7fELF" and head[4] == 2 and head[18] == 0x3E      # 64-bit, x86-64


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    if not EB.native_cc():
        pytest.skip("no C compiler")
    out = str(tmp_path_factory.mktemp("padvm") / ("padvm.dll" if os.name == "nt" else "libpadvm.so"))
    EB.build_host(out, "native")
    L = ctypes.CDLL(out)
    L.pvm_frame.restype = ctypes.POINTER(ctypes.c_uint8)
    L.pvm_take.restype = ctypes.POINTER(ctypes.c_uint8)
    L.pvm_hash.restype = ctypes.c_uint64
    return L


def _pack(kind="chase"):
    doc, _art = K.new_doc(kind, "t-" + kind, "Test " + kind)
    comp = C.compile_doc(doc)
    assert comp.ok, comp.problems
    return comp.pack


def _vmrun(pack, args):
    sys.path.insert(0, os.path.join(REPO, "scripts"))
    import pad1660_runs as R60
    p = os.path.join(tempfile.mkdtemp(prefix="pad1675_t_"), "t.vmpack")
    with open(p, "wb") as f:
        f.write(pack)
    return R60.vmrun(p, args), p


def test_the_library_plays_a_recording_to_the_native_runners_hash(lib):
    pack = _pack("chase")
    rec_path = os.path.join(tempfile.mkdtemp(prefix="pad1675_rec_"), "rec")
    (end, _ev), _ = _vmrun(pack, ["--bot", "--record", rec_path])
    with open(rec_path, "rb") as f:
        rec = f.read()
    assert lib.pvm_load(pack, len(pack)) == 0
    lib.pvm_start(1, 0)
    n = 0
    while lib.pvm_step(rec[n] if n < len(rec) else 0):
        n += 1
    assert "%016x" % lib.pvm_hash() == end["hash"]
    assert lib.pvm_step_no() == int(end["steps"]) and lib.pvm_score() == int(end["score"])


def test_a_broken_pack_is_refused(lib):
    pack = bytearray(_pack())
    assert lib.pvm_load(bytes(pack[:40]), 40) != 0
    pack[0] ^= 0xFF
    assert lib.pvm_load(bytes(pack), len(pack)) != 0


def _frame(lib, w, h, flags=0):
    p = lib.pvm_frame(w, h, flags)
    return bytes(ctypes.cast(p, ctypes.POINTER(ctypes.c_uint8 * (w * h * 4))).contents)


def test_the_stage_is_fitted_at_one_scale_centred_and_the_bars_keep_the_clear(lib):
    pack = _pack("chase")
    assert lib.pvm_load(pack, len(pack)) == 0
    white = bytes([255]) * (64 * 64 * 4)
    for n in list(range(24)) + [1000, 1001, 1002]:          # a white stand-in for every sheet: the quads show
        assert lib.pvm_atlas_mem(n, white, 64, 64, 0) == 0
    lib.pvm_start(1, 0)
    for _ in range(200):
        lib.pvm_step(0)
    assert lib.pvm_cover() == 1 and lib.pvm_entries() > 0
    # a 4:3 frame: 1360 x 1020 holds the stage at 1.0 with 126 rows of bars above and below
    fb = _frame(lib, 1360, 1020)
    row = lambda y: fb[y * 1360 * 4:(y + 1) * 1360 * 4]                             # noqa: E731
    colours = lambda r: set(r[i:i + 4] for i in range(0, len(r), 4))              # noqa: E731
    bar = colours(row(10)) | colours(row(1010))
    assert len(bar) == 1 and next(iter(bar))[3] == 255                              # the bars: the clear
    assert any(len(colours(row(y))) > 1 for y in range(126, 894, 16))               # the stage: drawn on
    # the same list at 1360 x 768 is the stage itself; at 680 x 384 half of it
    a = _frame(lib, 1360, 768)
    b = _frame(lib, 680, 384)
    assert len(a) == 1360 * 768 * 4 and len(b) == 680 * 384 * 4
    # drawn twice it is the same picture (no state between frames)
    assert _frame(lib, 1360, 768) == a
    lib.pvm_free()


def test_atlases_are_kept_by_the_engines_number_fonts_from_1000(lib):
    px = bytes([255, 0, 0, 255]) * 4
    assert lib.pvm_atlas_mem(1000, px, 2, 2, 0) == 0
    assert lib.pvm_atlas_mem(3, px, 2, 2, 1) == 0
    assert lib.pvm_atlas_mem(-1, px, 2, 2, 0) != 0
    assert lib.pvm_atlas_file(5, b"/no/such/file", 2, 2, 0) != 0
    lib.pvm_free()


def test_submit_and_take_hand_over_one_frame_each(lib):
    pack = _pack("chase")
    assert lib.pvm_load(pack, len(pack)) == 0
    lib.pvm_start(1, 0)
    for _ in range(60):
        lib.pvm_step(0)
    assert lib.pvm_submit(320, 180, 0) == 1
    step = ctypes.c_uint32()
    got = None
    end = time.monotonic() + 10                  # a busy CI runner draws the frame late
    while not got and time.monotonic() < end:
        got = lib.pvm_take(ctypes.byref(step))
        if not got:
            time.sleep(0.001)
    assert got and step.value == lib.pvm_list_step()
    assert not lib.pvm_take(ctypes.byref(step))                     # once
    lib.pvm_free()


# ------------------------------------------------------------------------------------ the titles
def test_every_unity_title_names_its_cabinets_three_buttons():
    for label, want in UNITY_TITLES.items():
        assert SV.buttons(label) == want, label
        assert SV.button_words(label) == ({} if want[3] == "ACTION" else C.START_BUTTON_WORDS), label


def test_which_titles_play_a_video_mode_and_why_the_others_do_not():
    mk = SM.mk()
    assert mk.spk().VIDEO_RUNTIMES == {"unity": ("scooby_doo", "beetlejuice", "evil_dead", "texas_chainsaw", "halloween_78",
                                           "ultraman"), "proc": ("proc",), "godot": ("godot",),
                               "freewpc": ("freewpc",)}                     # PAD-2037: Pinball Brothers
    for label in UNITY_TITLES:
        assert SV.can_play(label) == (True, ""), label
    assert SV.can_play(SCOOBY) == (True, "")
    for label in ("jetsons-V004", "dominos-V006", "rob_zombie-V026"):
        ok, why = SV.can_play(label)
        assert not ok and "dot-matrix display run by a chip of its own" in why
    ok, why = SV.can_play("alice_cooper-1.1.0.5")
    assert not ok and "separate player" in why
    assert SV.can_play("rick_and_morty-2022.09.02") == (True, "")
    assert SV.buttons("rick_and_morty-2022.09.02") == ("flipperLwL", "flipperLwR", "startButton", "START")
    assert SV.holder_switches("rick_and_morty-2022.09.02")[0] == "scoop"
    assert SV.clip_format("rick_and_morty-2022.09.02")[0] == "mp4" and SV.clip_format(SCOOBY)[0] == "webm"
    for label in ("legends_of_tera-2025.10.08", "legends_of_tera-2025.03.01"):
        assert SV.can_play(label) == (True, ""), label
    assert SV.clip_format("legends_of_tera-2025.10.08")[0] == "ogv"


def test_scooby_doos_ball_holders_are_its_vuks():
    assert SV.holder_switches(SCOOBY)[:2] == ["left_vuk", "right_vuk"]
    # where the ball rests, not a sensor beside it (Texas Chainsaw's VUK_good says a ball made it up)
    assert SV.holder_switches("texas_chainsaw-1.00")[0] == "back_right_VUK"
    assert SV.holder_switches("legends_of_tera-2025.10.08")[0] == "vuk"


# ------------------------------------------------------------------------------------ the build
def test_new_video_mode_on_scooby_doo_and_its_build(modes_dir):
    slug, fn = SV.new_video_mode(SCOOBY, "Haunted Dash", "chase")
    assert slug == "haunted_dash" and fn.endswith("_haunted_dash.mode")
    m = SM.read_mode(SCOOBY, fn)
    assert m["video_mode"] == slug and m["start"] == "left_vuk" and m["panel"] == "none"
    assert [x["kind"] for x in SM.list_modes(SCOOBY) if x["file"] == fn] == ["video"]
    # the check builds it, and then has nothing to say
    _modes, problems = SM.check(SCOOBY)
    assert not [p for p in problems if fn in p], problems
    td = SM.title_dir(SCOOBY)
    with open(os.path.join(td, slug + ".vmcfg"), encoding="utf-8") as f:
        cfg = f.read()
    assert "buttons left_flipper_button right_flipper_button action_button" in cfg
    pics = re.findall(r"^pic (\d+) (\S+) (\d+) (\d+)", cfg, re.M)
    assert pics and any(int(a) >= 1000 for a, *_ in pics)          # a font's sheet too
    for _a, name, w, h in pics:
        assert os.path.getsize(os.path.join(td, name)) == int(w) * int(h) * 4
    assert SV.build(SCOOBY, slug) is False                        # nothing changed: nothing written
    # staged for Try it: the library beside the runtime, every file the .vmcfg names in modes/
    pad = SM.stage_try(SCOOBY, str(modes_dir.parent / "try"))
    assert os.path.isfile(os.path.join(pad, "libpadvm.so")) and os.path.isfile(os.path.join(pad, "padunity.so"))
    for n in SM.mk().video_files(td, slug):
        assert os.path.isfile(os.path.join(pad, "modes", n)), n


def test_the_premultiplied_sheet_is_what_the_library_draws_from():
    from PIL import Image
    im = Image.new("RGBA", (2, 1))
    im.putpixel((0, 0), (200, 100, 50, 128))
    im.putpixel((1, 0), (10, 20, 30, 255))
    assert SV.premultiplied(im) == bytes([100, 50, 25, 128, 10, 20, 30, 255])


def test_an_unbuilt_video_mode_is_named_and_a_title_without_them_is_refused(modes_dir):
    td = SM.title_dir(SCOOBY)
    with open(os.path.join(td, "7_ghost.mode"), "w", encoding="utf-8") as f:
        f.write("name = Ghost\nstart = left_vuk\nvideo_mode = ghost\n")
    _m, problems = SM.mk().check_modes(td, SM.load_port(SCOOBY))
    assert any("video_mode ghost is not built" in p for p in problems)
    with pytest.raises(ValueError, match="No video modes on this game"):
        SV.new_video_mode("jetsons-V004", "Nope")
    port = SM.load_port("alice_cooper-1.1.0.5")
    why = SM.mk()._not_here("video_mode", port, "x")
    assert why and "separate player" in why


# ------------------------------------------------------------------------------------ the runtime's sources
def test_the_unity_runtime_carries_the_play_and_the_gate():
    with open(os.path.join(UNITY, "build.sh")) as f:
        assert "PadVideo.cs" in f.read()
    with open(os.path.join(UNITY, "padunity.c")) as f:
        assert '#include "padgate.c"' in f.read()
    with open(os.path.join(UNITY, "padgate.c")) as f:
        gate = f.read()
    for sym in ("pad_gate(", "pad_gate_kick(", "pad_gate_coils(", "pad_gate_holder(", "write_serial(", "ssize_t write("):
        assert sym in gate, sym
    with open(os.path.join(UNITY, "PadVideo.cs")) as f:
        pv = f.read()
    for fn in ("pvm_load", "pvm_step", "pvm_submit", "pvm_take", "pvm_atlas_file", "pad_gate"):
        assert '"%s"' % fn in pv, fn
    with open(os.path.join(EB.HERE, "vm_host.c")) as f:
        host = f.read()
    for fn in re.findall(r'"(pvm_[a-z_]+)"', pv):
        assert "PVM_API" in host and re.search(r"\b%s\(" % fn, host), fn
    for g in ("glue_scooby.cs", "glue_bj.cs", "glue_pc.cs", "glue_ed.cs"):
        with open(os.path.join(UNITY, g)) as f:
            src = f.read()
        for m in ("FlippersOff()", "FlippersOn()", "FlippersKeepOff()", "SwitchHeld(int n)", "SearchPause(bool on)"):
            assert m in src, (g, m)
        assert "not on this framework yet" not in src, g


def test_every_title_has_its_runtime_built_with_the_play():
    for d in ("scooby_doo", "beetlejuice", "evil_dead", "halloween_78", "ultraman", "texas_chainsaw"):
        with open(os.path.join(UNITY, "prebuilt", d, "PadModes.dll"), "rb") as f:
            data = f.read()
        assert b"PadVideo" in data and "pvm_submit".encode("utf-16-le") in data, d     # a literal: UTF-16
    with open(os.path.join(UNITY, "prebuilt", "padunity.so"), "rb") as f:
        assert b"pad_gate_kick" in f.read()


# ------------------------------------------------------------------------------------ the Spooky Modes page
def test_the_spooky_page_offers_new_video_mode_and_opens_the_editor_on_the_title(tmp_path, monkeypatch):
    from tests import test_webui_modes_spooky as T
    from tests.webui_harness import web_app
    from pinball_decryptor.core import preview
    from pinball_decryptor.webui import theme
    monkeypatch.setattr(preview, "enabled", lambda feature: feature == "modes")
    monkeypatch.setattr(theme, "detect_system_theme", lambda: "light")
    monkeypatch.setenv("PAD_SPOOKY_MODES_DIR", str(tmp_path / "spooky_modes"))
    monkeypatch.setenv("PAD_SPOOKY_TRY_DIR", str(tmp_path / "try"))
    with web_app(tmp_path) as w:
        T._spooky(w)
        s = T._open(w, T._stock(tmp_path))
        assert s["video_ok"] and s["video_why"] == "" and s["video_place"]["button"] == "ACTION"
        assert s["video_place"]["maker"] == "Spooky" and s["video_place"]["holders"][0] == "left_vuk"
        w.call("modes.spk_new_video_mode", "Ghost Dash")
        w.drain()
        s = T._spk(w)
        assert s["kind"] == "video" and s["form"]["video_mode"] == "ghost_dash"
        assert [m["kind"] for m in s["modes"] if m["file"] == s["open"]] == ["video"]
        w.drain()
        v = w.state("vmodes")
        assert v.get("place"), {k: v.get(k) for k in ("why", "slug", "machine", "available")}
        assert v["place"]["kind"] == "spooky" and v["place"]["label"] == T.LABEL and v["machine"] == "spooky"
        assert v["slug"] == "ghost_dash"
        spooky = next(m for m in w.window.manufacturers if m.key == "spooky")
        assert w.window._gate(spooky)["Video Modes"]          # the Video modes tab shows on a Spooky game


# ------------------------------------------------------------------------------------ the P-ROC runtime
PROC = os.path.join(REPO, "tools", "spooky_emu", "modes", "proc")


def _pv():
    import importlib.util
    spec = importlib.util.spec_from_file_location("pad_padvideo_proc", os.path.join(PROC, "padvideo_proc.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_rick_and_mortys_try_it_folder_carries_the_play(modes_dir):
    label = "rick_and_morty-2022.09.02"
    slug, _fn = SV.new_video_mode(label, "Portal Chase", "chase")
    pad = SM.stage_try(label, str(modes_dir.parent / "try"))
    for n in ("__init__.py", "padmodes_proc.py", "padvideo_proc.py", "libpadvm.so"):
        assert os.path.isfile(os.path.join(pad, n)), n
    td = SM.title_dir(label)
    v = _pv().read_files(td, slug)
    assert v["err"] is None and v["buttons"] == ["flipperLwL", "flipperLwR", "startButton"]
    assert v["pics"] and all(os.path.getsize(os.path.join(td, f)) == w * h * 4 for _a, f, w, h, _n in v["pics"])
    assert _pv().read_files(td, "nope")["err"].startswith("no nope.vmcfg")


def test_the_proc_coil_gate_holds_back_the_games_coils_and_kicks_the_one_it_asked_for_most():
    PV = _pv()
    fired = []

    class Driver(object):
        def __init__(self, name):
            self.name = name

        def pulse(self, ms=None):
            fired.append((self.name, "pulse"))

        def schedule(self, *a):
            fired.append((self.name, "schedule"))

        def disable(self):
            fired.append((self.name, "disable"))

    class Game(object):
        coils = [Driver("scoopEject"), Driver("slingL"), Driver("speakerLightsRed")]
    g = Game()
    logs = []
    gate = PV.Gate(g, logs.append, "scoop")
    gate.open()
    g.coils[0].pulse(30)
    for _ in range(3):
        g.coils[1].schedule(0xff, 1)
    g.coils[2].schedule(0xff, 1)             # a light: never held back (Rick and Morty's speaker lights)
    g.coils[1].disable()                     # turning a coil off still goes
    assert fired == [("speakerLightsRed", "schedule"), ("slingL", "disable")]
    assert gate.most() == [("slingL", 3), ("scoopEject", 1)]
    assert gate.holder_coil() == "scoopEject"          # named after the holder, not the most asked
    gate.close()
    assert gate.kick("scoopEject") and fired[-1] == ("scoopEject", "pulse")
    g.coils[1].pulse()                       # closed: the game's own calls go again, the class as it was
    assert fired[-1] == ("slingL", "pulse") and "pulse" in Driver.__dict__ and not getattr(Driver.pulse, "_pad_gated", False)


def test_looney_tunes_try_it_folder_carries_the_godot_play(modes_dir):
    label = "legends_of_tera-2025.10.08"
    slug, _fn = SV.new_video_mode(label, "Carrot Chase", "chase")
    pad = SM.stage_try(label, str(modes_dir.parent / "try"))
    for n in ("pad_modes.gd", "pad_video.gd", "padvm_gd.so", "padvm.gdextension"):
        assert os.path.isfile(os.path.join(pad, n)), n
    assert not os.path.isfile(os.path.join(pad, "libpadvm.so"))       # the extension carries the engine itself
    with open(os.path.join(pad, "padvm.gdextension")) as f:
        g = f.read()
    assert 'entry_symbol = "padvm_gd_init"' in g and 'linux.x86_64 = "padvm_gd.so"' in g
    with open(os.path.join(pad, "padvm_gd.so"), "rb") as f:
        data = f.read()
    assert data[:4] == b"ELF" and b"padvm_gd_init" in data and b"classdb_register_extension_class" in data
