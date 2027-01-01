"""PAD-1677: video modes on the makers with no mode runtime of their own (docs/plans/video_mode_other_makers.md).

The runtime itself (tools/padvm/padvm_fast.so) is proved in the emulator (scripts/proof_pad1677_rig.py); here: what the
app writes for it, its budgets against the plan, and the checked-in object against its sources.
"""
import hashlib
import json
import os
import re
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))

from pinball_decryptor.core.video_mode import budgets as B  # noqa: E402
from pinball_decryptor.plugins.bof import video_modes as BV  # noqa: E402

PLAN = os.path.join(REPO, "docs", "plans", "video_mode_other_makers.md")


def _table():
    text = open(PLAN, encoding="utf-8").read()
    sec = text[text.index("## Budgets"):]
    return [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in sec.splitlines() if ln.startswith("|")]


def test_budgets_match_the_plan():
    rows = _table()
    head = rows[0]

    def row(start):
        return next(r for r in rows if r[0].startswith(start))

    def mb(cell):
        return int(re.match(r"(\d+) MB", cell).group(1)) * B.MB

    assert B.OTHER_PLAN_COLUMN
    for key, col in B.OTHER_PLAN_COLUMN.items():
        i = head.index(col)
        m = B.machine(key)
        assert mb(row("Pictures in memory")[i]) == m["memory"], key
        assert row("Largest atlas")[i] == "%d x %d" % (m["atlas"], m["atlas"]), key
        assert mb(row("Card space")[i]) == m["card"], key
        assert row("Texel format")[i] == "RGBA8, %d bytes" % m["texel_bytes"], key
        assert int(row("Things alive at once")[i]) == m["things"], key
        assert int(row("Quads drawn a frame")[i]) == m["quads"], key
        calls = row("Draw calls a frame")[i]
        assert (0 if calls == "n/a" else int(calls)) == m["draw_calls"], key
        assert row("Atlases on the card")[i].split()[0] == {"raw": "raw", "zlib": "compressed"}[m["card_atlas"]], key


def test_every_machine_is_offered_in_the_editor():
    """The editor's machine list is budgets.ORDER: every machine with budgets, in the plan's or this ticket's table."""
    assert set(B.ORDER) == set(B.MACHINES)
    assert set(B.PLAN_COLUMN) | set(B.OTHER_PLAN_COLUMN) == set(B.MACHINES)
    assert B.MACHINES["bof"]["label"] == "Barrels of Fun"


def test_verdict_table_names_all_five_makers():
    text = open(PLAN, encoding="utf-8").read()
    sec = text[text.index("## Verdicts"):text.index("## Barrels of Fun")]
    for maker in ("Barrels of Fun", "Pinball Brothers", "Dutch Pinball", "American Pinball", "Spike 1"):
        assert maker in sec, maker


@pytest.mark.parametrize("title,want", [
    ("labyrinth", {"hide": "23", "hold": "39", "ends": "13 5", "block": "16", "screen": "0 0 1280 720 1280 1110"}),
    ("dune", {"hide": "9 20", "hold": "79", "ends": "13 5", "block": "38", "screen": "0 0 1280 720 1280 1110"}),
    ("winchester", {"hide": "9 22 20", "hold": "63", "ends": "13 5", "block": "8", "screen": "0 0 1366 768 3286 768"}),
])
def test_bof_title_lines(title, want):
    lines = dict(ln.split(" ", 1) for ln in BV.cfg_lines(title))
    for k, v in want.items():
        assert lines[k] == v, (title, k)
    assert lines["start"] == str(BV.START_MS)


def test_bof_buttons_are_each_titles_own():
    assert BV.buttons("labyrinth") == (15, 22, 20, "LAUNCH")      # no ACTION button: the launch button is Action
    assert BV.buttons("dune") == (8, 22, 10, "ACTION")
    assert BV.buttons("winchester") == (8, 21, 10, "ACTION")
    assert set(BV.titles()) >= {"labyrinth", "dune", "winchester"}


def test_machine_files_are_the_players_compile(tmp_path):
    """The pack is the one the app's player compiles (same fonts, seed 1), the sheets premultiplied at their size."""
    import vm_demo_art
    from PIL import Image
    from pinball_decryptor.core.video_mode import document as D
    from pinball_decryptor.core.video_mode import host_files as H
    from pinball_decryptor.plugins.stern import video_mode_build as VMB
    md = tmp_path / "night_harbour"
    md.mkdir()
    vm_demo_art.make_mode(str(md))
    doc = D.load(str(md / "video_mode.json"))
    out = tmp_path / "vm"
    r = BV.build(str(md), doc, str(out), "night_harbour", "labyrinth")
    comp, _ = VMB.compile_for_machine(str(md), doc)
    assert (out / "night_harbour.vmpack").read_bytes() == comp.pack
    cfg = (out / "night_harbour.vmcfg").read_text(encoding="utf-8").splitlines()
    assert "buttons 15 22 20" in cfg and "format 1" in cfg and "seed 1" in cfg
    pics = [ln.split() for ln in cfg if ln.startswith("pic ")]
    assert pics and len(pics) == r["pictures"]
    for _, n, fn, w, h, *rest in pics:
        assert (out / fn).stat().st_size == int(w) * int(h) * 4, fn
    # premultiplied: no colour above its alpha
    _, n, fn, w, h, *rest = pics[0]
    px = Image.frombytes("RGBA", (int(w), int(h)), (out / fn).read_bytes())
    assert all(max(p[:3]) <= p[3] for p in list(px.getdata())[::97])
    # a second build replaces the files, it never leaves stale ones
    (out / "night_harbour.a99.rgba").write_bytes(b"x")
    BV.build(str(md), doc, str(out), "night_harbour", "labyrinth")
    assert not (out / "night_harbour.a99.rgba").exists()
    assert H.names("night_harbour", str(out)) == sorted(r["files"])


def test_premultiply_maths():
    from PIL import Image
    from pinball_decryptor.core.video_mode import host_files as H
    im = Image.new("RGBA", (2, 1))
    im.putdata([(255, 128, 0, 128), (10, 20, 30, 255)])
    assert H.premultiplied(im) == bytes([128, 64, 0, 128, 10, 20, 30, 255])


@pytest.mark.parametrize("name,hooks", [
    ("fast", (b"glXSwapBuffers", b"eglSwapBuffers", b"dlsym", b"__read_chk", b"openat")),
    ("pbio", (b"SDL_RenderPresent", b"read", b"write", b"open64")),
    ("py", (b"select", b"PyRun_SimpleString", b"PyGILState_Ensure", b"padvm_health_coil", b"padvm_health_error")),
])
def test_checked_in_runtime_is_built_from_its_sources(name, hooks):
    """tools/padvm/build.py stamps the sources' hash beside each object: a source changed without a rebuild fails."""
    import importlib.util
    d = os.path.join(REPO, "tools", "padvm")
    spec = importlib.util.spec_from_file_location("padvm_build", os.path.join(d, "build.py"))
    bld = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bld)
    with open(os.path.join(d, "padvm_%s.so.sha" % name), encoding="utf-8") as f:
        assert f.read().strip() == bld.source_hash(name), "rebuild: python tools/padvm/build.py %s" % name
    so = open(os.path.join(d, "padvm_%s.so" % name), "rb").read()
    assert so[:4] == b"\x7fELF"
    for h in hooks:
        assert h in so, h
    # never a glibc newer than the machine's (2.33 Barrels of Fun, 2.30 Pinball Brothers)
    # (the versions it needs, from .gnu.version_r: a version named in a string, as dlvsym's, is not one)
    elffile = pytest.importorskip("elftools.elf.elffile")
    with open(os.path.join(d, "padvm_%s.so" % name), "rb") as f:
        vr = elffile.ELFFile(f).get_section_by_name(".gnu.version_r")
        needs = [a.name for _v, auxs in vr.iter_versions() for a in auxs]
    newest = max(int(v.split(".")[1]) for v in needs if v.startswith("GLIBC_2."))
    assert newest <= int(bld.RUNTIMES[name][1].split(".")[1]), needs


@pytest.mark.parametrize("title,want", [
    ("alien", {"buttons": (77, 78, 76, "LAUNCH"), "hide": "79 80", "hold": "36", "ends": "88 73", "start": "1000"}),
    ("abba", {"buttons": (16, 18, 3, "LAUNCH"), "hide": "17", "hold": "37", "ends": "15 10", "start": "1000"}),
    ("queen", {"buttons": (77, 78, 75, "START"), "hide": "79 80", "hold": "59", "ends": "88 73", "start": "0"}),
])
def test_pb_title_lines(title, want):
    from pinball_decryptor.plugins.pb import video_modes as PV
    assert PV.buttons(title) == want.pop("buttons")
    lines = dict(ln.split(" ", 1) for ln in PV.cfg_lines(title))
    for k, v in want.items():
        assert lines[k] == v, (title, k)


def test_pb_rig_preloads_both_programs():
    sh = open(os.path.join(REPO, "tools", "pbio_emu", "run_game.sh"), encoding="utf-8").read()
    assert "${VM_PIN}exec ./pinprog" in sh
    assert "LD_PRELOAD=$PLAYLOG_PRE$CLOCK_PRE${VM_VID}/usr/lib/pbioshim.so" in sh


def test_rig_preloads_the_runtime_in_front():
    """run_game.sh puts the runtime first (it wraps dlsym, so it must see the game's GL lookups first)."""
    sh = open(os.path.join(REPO, "tools", "bof_emu", "run_game.sh"), encoding="utf-8").read()
    assert 'LD_PRELOAD="$PACK_PRE$CLOCK_PRE$VM_PRE$MENU_PRE$BOF_RIG/bofhwshim.so"' in sh
    assert "PADVM_DIR=$BOF_RIG/vm" in sh


def test_dp_lines_are_the_games_own_names():
    from pinball_decryptor.plugins.dp import video_modes as DV
    assert DV.buttons() == ("flipperLwL", "flipperLwR", "launchButton", "LAUNCH")
    lines = dict(ln.split(" ", 1) for ln in DV.cfg_lines())
    assert lines == {"hide": "flipperUpR", "hold": "shooterLane", "ends": "tilt slamTilt", "block": "autoFire",
                     "start": "1000"}


def test_dp_folder_carries_the_runtime_and_the_engine(tmp_path):
    import vm_demo_art
    from pinball_decryptor.core.video_mode import document as D
    from pinball_decryptor.plugins.dp import video_modes as DV
    md = tmp_path / "night_harbour"
    md.mkdir()
    vm_demo_art.make_mode(str(md))
    out = tmp_path / "vm"
    r = DV.build(str(md), D.load(str(md / "video_mode.json")), str(out), "night_harbour")
    assert {"padvm_proc.py", "libpadvm.so", "night_harbour.vmpack", "night_harbour.vmcfg"} <= set(r["files"])
    cfg = (out / "night_harbour.vmcfg").read_text(encoding="utf-8").splitlines()
    assert "buttons flipperLwL flipperLwR launchButton" in cfg
    assert (out / "libpadvm.so").read_bytes()[:4] == b"\x7fELF"


def test_python_runtime_compiles():
    """padvm_proc.py runs in the game's own Python 2.7 (and must stay plain enough for 3 as well)."""
    src = open(os.path.join(REPO, "tools", "padvm", "padvm_proc.py"), encoding="utf-8").read()
    compile(src, "padvm_proc.py", "exec")
    assert not re.search(r"(?<![\w])[fF][\"']", src) and "nonlocal" not in src      # no f-strings: Python 2.7


def test_dp_rig_runs_the_door_in_front():
    sh = open(os.path.join(REPO, "tools", "dp_emu", "run_game.sh"), encoding="utf-8").read()
    assert 'LD_PRELOAD="$CLOCK_PRE$VM_PRE$DP_SHIM"' in sh and "PADVM_DIR=$DP_RIG/vm" in sh


def test_ap_lines_resolve_in_the_game():
    """One AP folder fits every title: each field names the games' alternatives, the runtime picks the one it has."""
    from pinball_decryptor.plugins.ap import video_modes as AV
    left, right, action, _ = AV.buttons()
    assert left.split("|")[0] == "flipperLwL" and right.split("|")[0] == "flipperLwR"
    assert action.split("|")[-1] == "startButton"                  # Houdini: a manual plunger, no Action button
    lines = dict(ln.split(" ", 1) for ln in AV.cfg_lines())
    assert lines["hold"].startswith("shooter|") and lines["block"].startswith("autoFire|")
    assert lines["ends"].split()[0] == "tilt" and lines["start"] == "1000"


def test_python_runtime_speaks_both_frameworks():
    src = open(os.path.join(REPO, "tools", "padvm", "padvm_proc.py"), encoding="utf-8").read()
    assert "def _install_procgame" in src and "sdl2_DisplayManager" in src     # American Pinball
    assert "dp.main" in src and "pygame.display.flip" in src                  # Dutch Pinball


# ---- Spike 1: the runtime grown into the static game program --------------------------------------------------------
def test_spike1_every_curated_title_wires():
    from pinball_decryptor.plugins.stern import spike1_video_modes as S1
    titles = S1.titles()
    assert "GOT_LE" in titles and len(titles) >= 7
    for t in titles:
        w = S1.wiring(t)
        assert w["left"] != w["right"] and w["action"] and w["hold"] and w["ends"], t
    assert S1.wiring("GOT_LE") == {"left": (8, 2), "right": (8, 3), "action": (1, 11), "hold": (9, 1),
                                   "hide": [(8, 6), (8, 7)], "ends": [(1, 14), (1, 21)]}


def test_spike1_data_header():
    from pinball_decryptor.plugins.stern import spike1_video_modes as S1
    h = S1.data_header("nh", 'Night "H"', b"\x01\x02", b"VMDS", 300, [(0, 428), (2, 400)], (2, 500),
                       S1.wiring("GOT_LE"))
    for want in ('#define S1_SLUG "nh"', "#define S1_TITLE \"Night 'H'\"", "#define S1_BAND_TOP 300",
                 "#define S1_BANDS {{0,428},{2,400}}", "#define S1_PAY_SCALE 2", "#define S1_PAY_FLOOR 500",
                 "#define S1_LEFT {8,2}", "#define S1_HOLD {9,1}", "#define S1_HIDE {{8,6},{8,7}}",
                 "#define S1_PACK {1,2}", "#define S1_SET {86,77,68,83}"):
        assert want in h, want


def _elf32(text_va, text, syms, extra_load=None):
    """A small ARM ELF32 executable: one R+X PT_LOAD of `text`, an optional R PT_LOAD, a PT_GNU_STACK, a symtab."""
    import struct as st
    phnum = 3
    ehdr_sz, ph_sz = 52, 32
    text_off = 0x1000
    blob = bytearray(text_off) + bytearray(text)
    ro_off = len(blob)
    ro = extra_load[1] if extra_load else b""
    blob += ro
    strtab = b"\0" + b"".join(n.encode() + b"\0" for n in syms)
    symtab = bytearray(16)
    k = 1
    for n, v in syms.items():
        symtab += st.pack("<IIIBBH", k, v, 0, 0x12, 0, 1)
        k += len(n) + 1
    str_off = len(blob); blob += strtab
    sym_off = len(blob); blob += symtab
    sh_off = len(blob)
    sh = bytearray(40)                                                     # the null section
    sh += st.pack("<10I", 0, 1, 6, text_va, text_off, len(text), 0, 0, 4, 0)               # .text
    sh += st.pack("<10I", 0, 2, 0, 0, sym_off, len(symtab), 3, 1, 4, 16)                   # .symtab, link .strtab
    sh += st.pack("<10I", 0, 3, 0, 0, str_off, len(strtab), 0, 0, 1, 0)                    # .strtab
    blob += sh
    hdr = bytearray(b"\x7fELF\x01\x01\x01" + bytes(9))
    hdr += st.pack("<HHIIIIIHHHHHH", 2, 40, 1, text_va, ehdr_sz, sh_off, 0x5000000, ehdr_sz, ph_sz, phnum, 40, 4, 0)
    ph = st.pack("<8I", 1, text_off, text_va, text_va, len(text), len(text), 5, 0x1000)
    ph += st.pack("<8I", 1, ro_off, extra_load[0], extra_load[0], len(ro), len(ro), 4, 0x1000) if extra_load else \
        st.pack("<8I", 4, 0, 0, 0, 0, 0, 4, 4)                                             # a PT_NOTE stand-in
    ph += st.pack("<8I", 0x6474E551, 0, 0, 0, 0, 0, 6, 16)
    blob[:len(hdr)] = hdr
    blob[ehdr_sz:ehdr_sz + len(ph)] = ph
    return bytes(blob)


def test_s1grow_retargets_calls_and_pointers(tmp_path):
    """A BL and a pointer word to the game's function both reach ours; the blob is a new RWX PT_LOAD."""
    import struct as st
    sys.path.insert(0, os.path.join(REPO, "tools", "padvm"))
    import s1grow
    base, target = 0x8000, 0x8040

    def bl(pc, to):
        return 0xEB000000 | (((to - (pc + 8)) >> 2) & 0xFFFFFF)
    text = bytearray(0x80)
    st.pack_into("<I", text, 0x10, bl(base + 0x10, target))                 # BL their_fn
    st.pack_into("<I", text, 0x20, 0xEA000000 | (((target - (base + 0x28)) >> 2) & 0xFFFFFF))  # B their_fn
    st.pack_into("<I", text, 0x40, 0xE12FFF1E)                               # their_fn: BX LR
    rodata = st.pack("<II", target, 0x1234)                                  # a device table: its pointer
    game = tmp_path / "game"
    game.write_bytes(_elf32(base, bytes(text), {"their_fn": target}, (0x20000, rodata)))
    blob_va = 0x500000
    btext = st.pack("<I", 0xE12FFF1E)
    blob = tmp_path / "blob.elf"
    blob.write_bytes(_elf32(blob_va, btext, {"our_fn": blob_va}))
    out = tmp_path / "grown"
    r = s1grow.grow(str(game), str(blob), ["their_fn=our_fn"], str(out))
    assert r["calls"] == {"their_fn": 3} and r["base"] == blob_va
    g = out.read_bytes()
    loads = [h for h in s1grow.phdrs(g) if h[1] == s1grow.PT_LOAD]
    assert any(h[3] == blob_va and h[6] == 7 for h in loads)                 # RWX at the blob's address
    assert not [h for h in s1grow.phdrs(g) if h[1] == s1grow.PT_GNU_STACK]
    w = st.unpack_from("<I", g, 0x1000 + 0x10)[0]
    imm = w & 0xFFFFFF
    assert (w >> 24) == 0xEB and base + 0x10 + 8 + (imm << 2) == blob_va     # the BL now calls ours
    assert st.unpack_from("<I", g, 0x1000 + 0x80)[0] == blob_va             # the table's pointer too


def test_spike1_runtime_hooks_by_their_cxx_names():
    src = open(os.path.join(REPO, "tools", "padvm", "s1", "padvm_s1.c"), encoding="utf-8").read()
    from pinball_decryptor.plugins.stern import spike1_video_modes as S1
    for hook in S1.HOOKS:
        theirs, ours = hook.split("=")
        assert theirs in src and ("void %s(" % ours) in src, hook


def test_bof_update_carries_a_video_mode():
    """mkbofmulti --video-mode: the profile hook preloads padvm_fast.so first, into the game only, writes Godot's GL
    override while a mode is installed, and every update that goes ahead takes our override away."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("mkbofmulti_t", os.path.join(REPO, "tools", "bof_emu", "mkbofmulti.py"))
    mk = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mk)
    hook = "\n".join(mk.HOOK_BLOCK)
    assert "PADVM_ONLY=GDCraze" in hook and 'LD_PRELOAD="%s/padvm_fast.so' % mk.PADSELECT_DIR in hook
    assert 'gl_compatibility' in hook and "PAD video mode (PAD-1677)" in hook
    assert any("PAD video mode (PAD-1677)" in l and "rm -f" in l for l in mk.GUARD_BLOCK)
    assert "padvm_fast.so" in dict(mk.SELECTOR_FILES) and not dict(mk.SELECTOR_FILES)["padvm_fast.so"][1]
    src = open(os.path.join(REPO, "tools", "bof_emu", "mkbofmulti.py"), encoding="utf-8").read()
    assert "holds no .vmcfg" in src and "--video-mode" in src


def test_dp_update_carries_a_video_mode():
    """mkdpmulti --video-mode puts the mode in pad/vm and keeps it on a menu rewrite; the launcher preloads the door."""
    src = open(os.path.join(REPO, "tools", "dp_emu", "mkdpmulti.py"), encoding="utf-8").read()
    assert '("padvm_py.so", (0o755, False))' in src and 'pad + "vm/"' in src
    inject = src[src.index("def inject_zip("):src.index("def _build_json(")]
    assert '_keep_modes(zout, path, v, ["vm/"]' in inject     # PAD-2524: the update and the menu rewrite share it
    assert "holds no .vmcfg" in src
    sh = open(os.path.join(REPO, "tools", "spike2_emu", "codeselect", "padselect_dp.sh"), encoding="utf-8").read()
    i = sh.index('[ -f "$P/padvm_py.so" ] && [ -d "$P/vm" ]')
    assert 'LD_PRELOAD="$P/padvm_py.so' in sh[i:i + 300] and sh.index("exec ./start", i) > i


def test_pb_update_carries_a_video_mode(tmp_path):
    """plugins/pb/video_modes.write_update: a pb*.upd the machine's S12zupdate.sh unpacks over / - its pinball.conf
    keeps the title's gamedir and preloads the runtime only for the pinprog the mode was built for."""
    import tarfile
    from pinball_decryptor.plugins.pb import video_modes as PV
    vm = tmp_path / "vm"
    vm.mkdir()
    (vm / "nh.vmcfg").write_text("title NH\n")
    (vm / "nh.vmpack").write_bytes(b"pack")
    (vm / "nh.replay").write_text("x")
    (vm / "padvm.log").write_text("x")
    prog = tmp_path / "pinprog"
    prog.write_bytes(b"p" * 1234)
    rt = tmp_path / "rt.so"
    rt.write_bytes(b"so")
    out = tmp_path / "pbpad_nh.upd"
    PV.write_update(str(vm), "queen", str(prog), str(out), runtime=str(rt))
    with tarfile.open(out, "r:gz") as tf:
        names = tf.getnames()
        conf = tf.extractfile("etc/pinball.conf").read().decode()
        md5 = tf.extractfile("game/queen/pad/pinprog.md5").read()
        assert tf.getmember("game/queen/pad/padvm_pbio.so").mode == 0o755
        assert all(m.uid == 0 for m in tf.getmembers())
    assert sorted(names) == sorted(["etc/pinball.conf", "game/queen/pad", "game/queen/pad/padvm_pbio.so",
                                    "game/queen/pad/pinprog.md5", "game/queen/pad/vm", "game/queen/pad/vm/nh.vmcfg",
                                    "game/queen/pad/vm/nh.vmpack"])
    assert md5.strip() == hashlib.md5(b"p" * 1234).hexdigest().encode() and conf.splitlines()[:2] == [PV.CONF_MARK, "gamedir=/game/queen"]
    assert "LD_PRELOAD=$gamedir/pad/padvm_pbio.so" in conf and "md5sum < $gamedir/pinprog" in conf
    with pytest.raises(ValueError):
        PV.write_update(str(vm), "queen", str(prog), str(tmp_path / "nh.upd"), runtime=str(rt))
    (vm / "nh.vmcfg").unlink()
    with pytest.raises(ValueError):
        PV.write_update(str(vm), "queen", str(prog), str(out), runtime=str(rt))


def test_ap_package_carries_a_video_mode(tmp_path):
    """plugins/ap/video_modes.write_pkg: the title's own package back with pad/vm beside its launcher and the loader
    at the launcher's top (after a docstring and from __future__), encrypted the same way; a second write replaces."""
    import zipfile
    from pinball_decryptor.plugins.ap import video_modes as AV
    from pinball_decryptor.plugins.ap.crypto import decrypt_aes_pkg, encrypt_aes_pkg
    src = '"""Legends launcher."""\nfrom __future__ import print_function\nimport os\n\nif __name__ == "__main__":\n    run()\n'
    z = tmp_path / "in.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("launcher.py", src)
        zf.writestr("assets/a.png", b"png")
        zf.writestr("pad/vm/old.vmcfg", "old")
    pkg = tmp_path / "lov-gamecode_1.pkg"
    encrypt_aes_pkg(str(z), str(pkg))
    vm = tmp_path / "vm"
    vm.mkdir()
    for n, d in (("nh.vmcfg", "t"), ("nh.vmpack", "p"), ("padvm_proc.py", "x = 1\n"), ("nh.replay", "r")):
        (vm / n).write_text(d)
    out = tmp_path / "out.pkg"
    assert AV.write_pkg(str(vm), str(pkg), str(out)) == "launcher.py"
    plain = tmp_path / "out.zip"
    decrypt_aes_pkg(str(out), str(plain))
    with zipfile.ZipFile(plain) as zf:
        names = set(zf.namelist())
        text = zf.read("launcher.py").decode()
    assert names == {"launcher.py", "assets/a.png", "pad/vm/nh.vmcfg", "pad/vm/nh.vmpack", "pad/vm/padvm_proc.py"}
    lines = text.splitlines()
    assert lines[:3] == ['"""Legends launcher."""', "from __future__ import print_function", AV.MARK]
    compile(text, "launcher.py", "exec")
    assert AV.add_loader(text) == text and text.count(AV.MARK) == 1
    (vm / "padvm_proc.py").unlink()
    with pytest.raises(ValueError):
        AV.write_pkg(str(vm), str(pkg), str(out))


def _demo_mode(tmp_path):
    import vm_demo_art
    from pinball_decryptor.core.video_mode import document as D
    md = tmp_path / "night_harbour"
    md.mkdir()
    vm_demo_art.make_mode(str(md))
    return str(md), D.load(str(md / "video_mode.json"))


def test_make_the_machines_files_for_each_maker(tmp_path):
    """core/video_mode/deliver.make: from the game's own file, the machine's files under build/<machine>/."""
    import io
    import tarfile
    import zipfile
    from pinball_decryptor.core.video_mode import deliver as DL
    from pinball_decryptor.plugins.ap.crypto import encrypt_aes_pkg
    md, doc = _demo_mode(tmp_path)
    # Pinball Brothers: the update carries the game program; ours gates on its size
    upd = tmp_path / "pbap412.upd"
    with tarfile.open(upd, "w:gz") as tf:
        for name, data in (("game/alien/pinprog", b"p" * 777), ("game/alien/vidprog", b"v")):
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
    r = DL.make("pb", md, doc, "night_harbour", str(upd))
    assert r["path"].endswith("pbpad_night_harbour.upd") and "USB stick" in r["msg"]
    with tarfile.open(r["path"], "r:gz") as tf:
        assert tf.extractfile("game/alien/pad/pinprog.md5").read().strip() == \
            hashlib.md5(b"p" * 777).hexdigest().encode()
        assert "game/alien/pad/vm/night_harbour.vmcfg" in tf.getnames()
    # American Pinball: the package back with the mode in it
    z = tmp_path / "h.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("houdini.py", "import os\nif __name__ == '__main__':\n    main()\n")
    pkg = tmp_path / "houdini-gamecode_21.10.25.pkg"
    encrypt_aes_pkg(str(z), str(pkg))
    r = DL.make("ap", md, doc, "night_harbour", str(pkg))
    assert os.path.basename(r["path"]) == "houdini-gamecode_21.10.25pad.pkg" and os.path.isfile(r["path"])
    # Barrels of Fun and The Big Lebowski: the folder the Multi-boot tab's Video mode takes
    for machine, name in (("bof", "lab.fun"), ("dp", "TBL-v1.15.zip")):
        src = tmp_path / name
        src.write_bytes(b"x")
        r = DL.make(machine, md, doc, "night_harbour", str(src))
        assert os.path.isfile(os.path.join(r["path"], "night_harbour.vmcfg")) and "Multi-boot" in r["msg"]
    assert os.path.basename(DL.make("bof", md, doc, "night_harbour", str(tmp_path / "lab.fun"))["path"]) == \
        "vm_labyrinth"
    # what it cannot say is said
    for machine, name in (("pb", "pbpp_predator_game_1_0.upd"), ("ap", "houdini.zip"), ("dp", "x.zip"),
                          ("bof", "mystery.fun"), ("spike2", "x.img")):
        src = tmp_path / name
        src.write_bytes(b"x")
        with pytest.raises(DL.Refused):
            DL.make(machine, md, doc, "night_harbour", str(src))
    bare = tmp_path / "pbq0210G.upd"
    with tarfile.open(bare, "w:gz") as tf:
        ti = tarfile.TarInfo("etc/x")
        ti.size = 0
        tf.addfile(ti, io.BytesIO(b""))
    with pytest.raises(DL.Refused, match="no game program"):
        DL.make("pb", md, doc, "night_harbour", str(bare))


def test_multiboot_update_carries_the_chosen_video_mode(tmp_path):
    """The Multi-boot tab's Video mode row: --video-mode on a Barrels of Fun / Big Lebowski build, a bad folder or
    another maker refused on the form."""
    from pinball_decryptor.webui import multiboot_core as mt
    from pinball_decryptor.webui.multiboot_backend import BOF, DP, STERN
    from pinball_decryptor.webui.multiboot_core import ImageRow, MultibootForm, wsl
    assert BOF.video_mode and DP.video_mode and not STERN.video_mode
    vm = tmp_path / "vm_labyrinth"
    vm.mkdir()
    (vm / "nh.vmcfg").write_text("t")
    rows = [ImageRow(path="D:/b/lab.fun", title="LABYRINTH", subtitle="Stock"),
            ImageRow(path="D:/c/lab.fun", title="MOD", subtitle="Mod")]
    form = MultibootForm(images=rows, out="D:/m/lab.fun", platform="bof", timeout=10, default=0, volume=50,
                         heading="SELECT GAME CODE", video_mode=str(vm))
    args = mt._bof_build_args(form)
    assert args[args.index("--video-mode") + 1] == wsl(str(vm))
    form.video_mode = ""
    assert "--video-mode" not in mt._bof_build_args(form)
    form.video_mode = str(tmp_path)
    assert any("holds no video mode" in e for e in mt.validate_form(form, sources=False))
    form.video_mode, form.platform = str(vm), "stern"
    assert any("rides only" in e for e in mt.validate_form(form, sources=False))


def _elf(sections):
    """A minimal ELF64 (little-endian) holding [(name, addr, bytes or size)] sections, for score_sigs.find."""
    import struct as st
    names = b"\0.shstrtab\0" + b"".join(n.encode() + b"\0" for n, _a, _d in sections)
    blob = bytearray(64)
    table = []
    for n, a, d in [(".shstrtab", 0, names)] + list(sections):
        data = d if isinstance(d, (bytes, bytearray)) else b""
        size = len(d) if isinstance(d, (bytes, bytearray)) else d
        table.append((names.index(b"\0" + n.encode() + b"\0") + 1, a, len(blob), size))
        blob += data
    shoff = len(blob)
    blob += bytes(64)                                                          # the null section
    for name_off, a, off, size in table:
        blob += st.pack("<IIQQQQIIQQ", name_off, 1, 0, a, off, size, 0, 0, 1, 0)
    blob[0:4] = bytes([0x7F]) + b"ELF"
    blob[4] = 2
    st.pack_into("<Q", blob, 0x28, shoff)
    st.pack_into("<HHH", blob, 0x3A, 64, len(table) + 1, 1)
    return bytes(blob)


def test_stripped_pinball_brothers_program_still_pays():
    """plugins/pb/score_sigs: the committed signatures find the score call, in_game, player_up and scores in a
    program with no symbols (the later compiler's inlined call; FreeWPC's own sections, the same size); the door's
    scoreat line names that program only (its size and FNV-1a hash)."""
    import struct as st
    from pinball_decryptor.plugins.pb import score_sigs as SS
    sigs = json.load(open(SS.SIGS, encoding="utf-8"))
    assert set(sigs["names"]) == set(SS.NAMES) and sigs["bps"] == 5
    assert any(s.get("pat") == SS.INLINED for s in sigs["names"]["score_long_unmultiplied"])
    others = {s.get("fn") for n in ("in_game", "scores") for s in sigs["names"][n]}
    up = next(s for s in sigs["names"]["player_up"] if s.get("at") and s["fn"] not in others)   # it alone
    secs = {s["section"]: s for n in ("in_game", "scores") for s in sigs["names"][n] if "section" in s}
    taddr = 0x401000
    code = bytearray(b"\xcc" * 64)
    fn_at = taddr + len(code)
    code += bytes(0 if t == "??" else int(t, 16) for t in SS.INLINED.split()) + b"\xcc" * 32
    up_at = len(code)
    code += bytes(0 if t == "??" else int(t, 16) for t in up["pat"].split()) + b"\xcc" * 32
    io, isz, off, kind = up["at"]
    want_up = 0x4c4ed7
    v = want_up - (taddr + up_at + io + isz) if kind == "rip" else want_up
    st.pack_into("<i" if kind == "rip" else "<I", code, up_at + io + off, v)
    sections = [(".text", taddr, bytes(code))]
    places = {}
    for k, (name, s) in enumerate(sorted(secs.items())):
        a = 0x4c2a00 + k * 0x1000
        sections.append((name, a, s["size"]))
        places[name] = a
    blob = _elf(sections)
    got = SS.find(blob)
    want = {"score_long_unmultiplied": fn_at, "player_up": want_up, "bps": 5}
    for n in ("in_game", "scores"):
        s = next(x for x in sigs["names"][n] if "section" in x)
        want[n] = places[s["section"]] + s["off"]
    assert got == want
    line = SS.cfg_line(blob).split()
    assert line[0] == "scoreat" and int(line[1]) == fn_at and int(line[6]) == len(blob)
    assert int(line[7], 16) == SS.fnv64(blob) and SS.fnv64(b"") == 0xcbf29ce484222325
    assert SS.find(b"not a program") is None and SS.cfg_line(b"not a program") == ""
    # a section of another size (another layout): no score, rather than a wrong one
    bad = _elf([(".text", taddr, bytes(code))] + [(n, places[n], secs[n]["size"] + 8) for n in sorted(secs)])
    assert SS.find(bad) is None


def test_predator_plays_on_its_fast_board():
    """Pinball Brothers' Predator (a FAST Neuron, tools/pb_emu): the PB runtime's FAST path (`proto fast`), its own
    buttons, the auto-launcher held off (`block`), the shooter lane; the I/O-board titles alone get the conf update."""
    from pinball_decryptor.plugins.pb import video_modes as PV
    assert "predator" in PV.titles() and "predator" not in PV.io_titles() and PV.io_titles() == ["abba", "alien", "queen"]
    assert PV.buttons("predator") == (8, 16, 18, "LAUNCH")
    lines = PV.cfg_lines("predator")
    assert lines == ["hide 9 17", "hold 31", "ends 11 0", "start 1000", "proto fast", "block 16"]
    assert "proto fast" not in PV.cfg_lines("alien")
    src = open(os.path.join(REPO, "tools", "padvm", "padvm_pbio.c"), encoding="utf-8").read()
    assert '#include "pbio_fast.h"' in src and "HOOK char *fgets(" in src and "HOOK int pth_nap(" in src
    assert "if (C.fast) pay_owed = pts;" in src                # paid from inside a game task, not the board's thread
    play = open(os.path.join(REPO, "tools", "padvm", "padvm_play.h"), encoding="utf-8").read()
    assert 'strcmp(line, "proto fast")' in play


def test_predator_update_puts_its_programs_behind_wrappers(tmp_path):
    """Make the machine's files on Predator: the next delta after the update brought, its own programs moved into
    opt/game/pad/ with the runtime and the mode, and in their place scripts that start them with it preloaded."""
    import io
    import tarfile
    from pinball_decryptor.core.video_mode import deliver as DL
    from pinball_decryptor.plugins.pb import video_modes as PV
    md, doc = _demo_mode(tmp_path)
    src = tmp_path / "pbpp_predator_game_1_0_1.upd"
    with tarfile.open(src, "w:gz") as tf:
        for name, data in (("opt/game/pinprog", b"P" * 50), ("opt/game/vidprog", b"V" * 40)):
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
    r = DL.make("pb", md, doc, "night_harbour", str(src))
    assert os.path.basename(r["path"]) == "pbpp_predator_game_1_0_1_1.upd" and "Predator" in r["msg"]
    with tarfile.open(r["path"], "r:gz") as tf:
        names = set(tf.getnames())
        assert tf.extractfile("opt/game/pinprog.pad").read() == b"P" * 50
        assert tf.extractfile("opt/game/vidprog.pad").read() == b"V" * 40
        wrap = tf.extractfile("opt/game/pinprog").read().decode()
        assert tf.getmember("opt/game/pinprog").mode == 0o775
        cfg = tf.extractfile("opt/game/pad/vm/night_harbour.vmcfg").read().decode()
    assert {"opt/game/pad/padvm_pbio.so", "opt/game/vidprog"} <= names
    assert wrap.startswith("#!/bin/sh") and 'exec env LD_PRELOAD="$d/pad/padvm_pbio.so' in wrap and '"$d/pinprog.pad"' in wrap
    assert "proto fast" in cfg and "block 16" in cfg
    assert PV.fast_update_name("pbpp_predator_game_1_0.upd") == "pbpp_predator_game_1_0_1.upd"
    bare = tmp_path / "pbpp_predator_game_1_0_2.upd"
    with tarfile.open(bare, "w:gz") as tf:
        ti = tarfile.TarInfo("opt/game/audio/x.ogg")
        ti.size = 0
        tf.addfile(ti, io.BytesIO(b""))
    with pytest.raises(DL.Refused, match="no opt/game/pinprog"):
        DL.make("pb", md, doc, "night_harbour", str(bare))


def test_spike1_frameworks_old_and_big(tmp_path):
    """Spike 1's other titles: the older frameworks (Whoa Nellie, can crusher, Primus) take a 32-bit score and have no
    auto-plunger event handler - the data header says so and the runtime compiles to match; a program that ends past
    0x500000 (Ghostbusters LE) gets the blob on the next megabyte above it."""
    import struct as st
    from pinball_decryptor.plugins.stern import spike1_video_modes as SV
    sys.path.insert(0, os.path.join(REPO, "tools", "padvm"))
    import s1grow
    wire = {"left": (8, 2), "right": (8, 3), "action": (1, 11), "hold": (8, 4), "hide": [], "ends": []}
    h = SV.data_header("nh", "NH", b"p", b"s", 0, [], (1, 0), wire, {"score32": True, "no_plunger": True})
    assert "#define S1_SCORE32 1" in h and "#define S1_NO_PLUNGER 1" in h
    h0 = SV.data_header("nh", "NH", b"p", b"s", 0, [], (1, 0), wire)
    assert "#define S1_SCORE32 0" in h0 and "#define S1_NO_PLUNGER 0" in h0
    src = open(os.path.join(REPO, "tools", "padvm", "s1", "padvm_s1.c"), encoding="utf-8").read()
    assert "_Z29sys_score_add_player_up_scorem" in src and "#if !S1_NO_PLUNGER" in src
    for end, want in ((0x4FF000, 0x500000), (0x56AFD0, 0x600000), (0x600000, 0x600000)):
        elf = bytearray(52 + 32)
        elf[0:4] = bytes([0x7F]) + b"ELF"
        st.pack_into("<I", elf, 28, 52)                                   # e_phoff
        st.pack_into("<HH", elf, 42, 32, 1)                               # e_phentsize, e_phnum
        st.pack_into("<8I", elf, 52, 1, 0, 0x8000, 0x8000, 0, end - 0x8000, 5, 0x1000)
        p = tmp_path / ("g%x" % end)
        p.write_bytes(bytes(elf))
        assert s1grow.base_for(str(p)) == want


def test_spike1_wwe_packs_its_own_planes():
    """WWE LE has no 4-plane packer (inlined into show_buffers_pdi): the runtime hooks show_buffers_pdi and packs the
    mode's shades into g_display_packed itself, in the layout the DMD capture decodes (s1dmd.py)."""
    from pinball_decryptor.plugins.stern import spike1_video_modes as SV
    wire = {"left": (8, 2), "right": (8, 3), "action": (1, 11), "hold": (8, 4), "hide": [], "ends": []}
    h = SV.data_header("nh", "NH", b"p", b"s", 0, [], (1, 0), wire, {"pdi_pack": True})
    assert "#define S1_PDI_PACK 1" in h and "#define S1_PDI_PACK 0" in SV.data_header("nh", "NH", b"p", b"s", 0, [], (1, 0), wire)
    src = open(os.path.join(REPO, "tools", "padvm", "s1", "padvm_s1.c"), encoding="utf-8").read()
    assert "void pad_show_pdi(unsigned a, unsigned b)" in src and "_ZL16g_display_packed" in src
    assert "dst[p * 512 + (i >> 3)] |= (uint8_t)(0x80 >> (i & 7))" in src            # MSB first, plane p at p*512
    dmd = open(os.path.join(REPO, "tools", "spike1_emu", "s1dmd.py"), encoding="utf-8").read()
    assert "plane p at byte offset" in dmd and "MSB first" in dmd
    plug = open(os.path.join(REPO, "pinball_decryptor", "plugins", "stern", "spike1_video_modes.py"), encoding="utf-8").read()
    assert 'SHOW_PDI + "=pad_show_pdi"' in plug


def test_apiav_titles_draw_in_apiav(tmp_path, monkeypatch):
    """American Pinball's apiav titles (Barry-O's BBQ, Hot Wheels, Galactic Tank Force): the game's Python keeps the
    rules and shares the play in padvm_pbio.c's layout (buttons in slots 0 1 2); the package wraps apiav so the
    runtime is preloaded into it, the real program kept as apiav.pad."""
    import struct as st
    import zipfile
    from pinball_decryptor.plugins.ap import video_modes as AV
    from pinball_decryptor.plugins.ap.crypto import decrypt_aes_pkg, encrypt_aes_pkg
    assert "draw native" in AV.cfg_lines("bbq") and "draw native" not in AV.cfg_lines("houdini")
    # the shared play, as the C struct lays it out
    sys.path.insert(0, os.path.join(REPO, "tools", "padvm"))
    monkeypatch.setenv("PADVM_DIR", str(tmp_path))
    import importlib
    import padvm_proc
    importlib.reload(padvm_proc)
    sh = padvm_proc.SharedNative()
    assert sh.PB_SIZE == 856
    sh.update(start=3, l=1, a=1, pl=7, pa=2, why="asked for")
    raw = open(tmp_path / "padvm.shared", "rb").read()
    assert st.unpack_from("<I", raw, 0)[0] == 0x50564d31 and st.unpack_from("<I", raw, 4)[0] == 3
    assert raw[24:27] == bytes([1, 0, 1]) and st.unpack_from("<III", raw, 152) == (7, 0, 2)
    assert raw[664:673] == b"asked for" and sh.field("why") == "asked for" and sh.field("pl") == 7
    src = open(os.path.join(REPO, "tools", "padvm", "padvm_pbio.c"), encoding="utf-8").read()
    assert 'strcmp(base, "apiav.pad")' in src
    play = open(os.path.join(REPO, "tools", "padvm", "padvm_play.h"), encoding="utf-8").read()
    assert "C.sw_left = 0; C.sw_right = 1; C.sw_action = 2;" in play
    # the package
    z = tmp_path / "in.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("launcher.py", "import os\n")
        zf.writestr("apiav", b"\x7fELF-the-program")
        zf.writestr("bbq/assets/defs/screens.json", "{}")
    pkg = tmp_path / "bbq-gamecode_24.07.04.pkg"
    encrypt_aes_pkg(str(z), str(pkg))
    vm = tmp_path / "vm"
    vm.mkdir()
    for n, d in (("nh.vmcfg", "t"), ("nh.vmpack", "p"), ("padvm_proc.py", "x = 1\n")):
        (vm / n).write_text(d)
    out = tmp_path / "out.pkg"
    assert AV.write_pkg(str(vm), str(pkg), str(out)) == "launcher.py"
    plain = tmp_path / "out.zip"
    decrypt_aes_pkg(str(out), str(plain))
    with zipfile.ZipFile(plain) as zf:
        assert zf.read("apiav.pad") == b"\x7fELF-the-program"
        wrap = zf.read("apiav").decode()
        assert zf.getinfo("apiav").external_attr >> 16 & 0o111 and zf.getinfo("apiav.pad").external_attr >> 16 & 0o111
        assert "pad/padvm_pbio.so" in zf.namelist() and "pad/vm/nh.vmcfg" in zf.namelist()
    assert wrap.startswith("#!/bin/sh") and '"$d/apiav.pad"' in wrap and 'PADVM_DIR="$p/vm"' in wrap and 'p="$d/pad"' in wrap
    assert "|| d=/game" in wrap


def test_apiav_title_launcher_is_its_own():
    """An apiav title's machine starts <title>/launcher.py (the top-level one is old): the loader goes there."""
    from pinball_decryptor.plugins.ap import video_modes as AV
    names = ["launcher.py", "apiav", "bbq/launcher.py", "bbq/assets/defs/screens.json", "bbq/x.py"]
    assert AV.find_launcher(names) == "bbq/launcher.py"
    assert AV.find_launcher(["launcher.py", "houdini.py"]) == "houdini.py"
    assert AV.find_launcher(["launcher.py", "x/launcher.py"]) == "launcher.py"


def test_tank_both_launchers_load_the_mode(tmp_path):
    """Galactic Tank Force has a real launcher at the top and in its title folder: the package puts the loader in
    both, each pointing at the one pad/vm beside the title's launcher."""
    import zipfile
    from pinball_decryptor.plugins.ap import video_modes as AV
    from pinball_decryptor.plugins.ap.crypto import decrypt_aes_pkg, encrypt_aes_pkg
    z = tmp_path / "in.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("launcher.py", "import os\n")
        zf.writestr("tank/launcher.py", "import os\n")
        zf.writestr("tank/assets/defs/screens.json", "{}")
        zf.writestr("apiav", b"\x7fELF")
    pkg = tmp_path / "tank-gamecode_1.pkg"
    encrypt_aes_pkg(str(z), str(pkg))
    vm = tmp_path / "vm"
    vm.mkdir()
    for n, d in (("nh.vmcfg", "t"), ("nh.vmpack", "p"), ("padvm_proc.py", "x = 1\n")):
        (vm / n).write_text(d)
    out = tmp_path / "out.pkg"
    assert AV.write_pkg(str(vm), str(pkg), str(out)) == "tank/launcher.py"
    plain = tmp_path / "out.zip"
    decrypt_aes_pkg(str(out), str(plain))
    with zipfile.ZipFile(plain) as zf:
        top, own = zf.read("launcher.py").decode(), zf.read("tank/launcher.py").decode()
        assert "tank/pad/vm/nh.vmcfg" in zf.namelist()
    assert '"tank", "pad"' in top and AV.MARK in top     # PAD-2155: the loader points at pad/ (pad/vm and the modes)
    assert '__PAD_REL__' not in own and '"pad"' in own and '"tank", "pad"' not in own
