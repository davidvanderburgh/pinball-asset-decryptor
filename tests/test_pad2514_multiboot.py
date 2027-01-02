"""Multi-boot on Stern Spike 1 and the Chicago Gaming remakes (PAD-2514): one card, several versions of one game, a menu
of words on the machine's dots.  The tab's commands, the drawing the page shows, the two builders' own rules and the
settings chip's hand-over.  The cards themselves are proven on the rigs (tools/*/MULTIBOOT.md)."""
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import types

import pytest

from pinball_decryptor.webui import dot_menu, multiboot_core as mt, multiboot_docker
from pinball_decryptor.webui.multiboot_backend import CGC, S1, backend_for
from pinball_decryptor.webui.multiboot_core import ImageRow, MultibootForm, wsl
from tests.webui_harness import web_app

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in ("tools/spike2_emu", "tools/spike1_emu", "tools/cgc_emu", "tools/padvm/s1"):
    sys.path.insert(0, os.path.join(REPO, _p))
import cardmulti     # noqa: E402
import mkcgcmulti    # noqa: E402
import mks1modes     # noqa: E402
import mks1multi     # noqa: E402

needs_gcc = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"),
                               reason="needs gcc on Linux")
CASES = {"s1": (S1, "tools/spike1_emu/mks1multi.py", "C:/c/GOT_LE-1_37.iso", "C:/c/GOT_LE-1_37-mine.iso"),
         "cgc": (CGC, "tools/cgc_emu/mkcgcmulti.py", "C:/c/MedievalMadness300Installer.img", "C:/c/mine.img")}


@pytest.fixture(params=sorted(CASES))
def case(request):
    be, tool, first, other = CASES[request.param]
    form = MultibootForm(images=[ImageRow(path=first, title="ONE", subtitle="a"),
                                 ImageRow(path=other, title="TWO", subtitle="")],
                         out="C:/c/both.img", platform=request.param, timeout=12, default=1, heading="CHOOSE")
    return types.SimpleNamespace(key=request.param, be=be, tool=tool, form=form)


# -------------------------------------------------------------------- the tab
def test_both_makers_have_the_tab(manufacturers_by_key):
    assert manufacturers_by_key["cgc"].capabilities.multiboot is True
    from pinball_decryptor.plugins.stern import manufacturer as stern
    assert stern._SPIKE1_CAPS.multiboot is True


def test_the_build_sends_words_and_sounds_and_no_pictures(case):
    assert backend_for(case.key) is case.be and case.be.words_only
    args = mt.build_args(case.form)
    assert args[:2] == [case.tool, "build"]
    value = {a: args[i + 1] for i, a in enumerate(args[:-1]) if a.startswith("--")}
    assert value["--titles"] == "ONE;TWO" and value["--timeout"] == "12" and value["--default"] == "1"
    assert value["--heading"] == "CHOOSE" and value["--subtitles"] == "a;" and value["--out"] == wsl("C:/c/both.img")
    assert value["--volume"] == str(case.form.volume)
    assert not {"--selector-dir", "--theme", "--sound-move"} & set(value)
    loud = mt.replace(case.form, media_dir="C:/c/media", volume=70)         # PAD-2794: the menu's sounds
    for args in (mt.plan_args(loud), mt.build_args(loud), mt.inject_args(loud, "C:/c/both.img"),
                 mt.update_args(loud, "C:/c/both.img")):
        assert args[args.index("--media-dir") + 1] == wsl("C:/c/media")
        assert args[1] == "plan" or args[args.index("--volume") + 1] == "70"
    steps = mt.build_commands(loud, cwd="/repo", prepare=True)
    assert [label for label, _argv in steps] == ["prepare", "plan", "build", "verify"]
    made = mt.prepare_args(loud, "C:/c/media")
    assert made[:2] == [case.tool, "media"] and "--sound-move" in made and "--sound-confirm" in made


def test_the_tool_takes_every_flag_the_tab_sends(case):
    """The tab's own command lines through the tool's own parser: an unknown flag ends in argparse's usage lines, a
    card that is not there in the tool's own words"""
    for args in (mt.plan_args(case.form), mt.build_args(case.form), mt.inject_args(case.form, "C:/c/both.img")):
        r = subprocess.run([sys.executable, os.path.join(REPO, args[0])] + args[1:], capture_output=True, text=True)
        assert r.returncode and "usage:" not in r.stderr and "error" in r.stdout + r.stderr, r.stderr
        assert "--theme" not in args and "--selector-dir" not in args


@pytest.mark.parametrize("key,name,want", [
    ("s1", "GOT_LE-1_37.iso", ("GOT LE", "Version 1.37")),
    ("cgc", "MedievalMadness300Installer.img", ("MEDIEVAL MADNESS", "Version 3.00")),
])
def test_a_row_starts_with_the_games_name_and_version(key, name, want):
    assert backend_for(key).suggest_title("C:\\some folder\\" + name) == want


def test_a_mac_build_carries_the_two_builders():
    assert {"spike1_emu", "cgc_emu", "padvm"} <= set(multiboot_docker._RIGS)
    here = REPO.replace("\\", "/") + "/"
    code = ("import os, sys; sys.path[:0] = [%r]; import %s\n"
            "print('\\n'.join(os.path.abspath(m.__file__) for m in list(sys.modules.values()) if getattr(m, '__file__', None)))")
    for folder, name in (("spike1_emu", "mks1multi"), ("cgc_emu", "mkcgcmulti")):
        out = subprocess.run([sys.executable, "-c", code % (os.path.join(REPO, "tools", folder), name)],
                             capture_output=True, text=True, check=True).stdout.replace("\\", "/")
        used = {ln[len(here):] for ln in out.splitlines() if ln.startswith(here + "pinball_decryptor/")}
        used = {u for u in used if not u.endswith("__init__.py")}
        assert used and used <= set(multiboot_docker._package_modules(REPO))


# ---------------------------------------------------------------- the drawing
def test_the_page_draws_a_whole_screen_of_dots():
    rows = dot_menu.draw("MEDIEVAL MADNESS", "Version 3.00", "", 12, 2)
    assert len(rows) == 32 and all(re.fullmatch(r"[0-9a-f]{128}", r) for r in rows)
    assert rows != dot_menu.draw("MEDIEVAL MADNESS", "Version 3.00", "CHOOSE", 12, 2)


HARNESS = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
%s
int main(int argc, char **argv)
{
    static char text[4096]; static uint8_t sh[%s]; static pb_t m;
    int n = (int)fread(text, 1, sizeof text, stdin), i;
    (void)argc; (void)argv;
    pb_load(&m, text, n); pb_open(&m, "", 1000); pb_draw(&m, sh, 1000);
    for (i = 0; i < 128 * 32; i++) printf("%%x%%s", sh[i], i %% 128 == 127 ? "\n" : "");
    return 0;
}
"""


@needs_gcc
@pytest.mark.parametrize("title,sub,heading,secs,n", [
    ("MEDIEVAL MADNESS", "Version 3.00", "", 15, 2), ("GOT LE", "Version 1.37", "SELECT GAME CODE", 9, 3),
    ("A very long title that cannot fit at any size", "and a long line under it too, longer", "PICK", 60, 7),
    ("ONE", "", "", 0, 2)])
def test_the_page_draws_what_the_machine_draws(tmp_path, title, sub, heading, secs, n):
    engine = os.path.join(REPO, "pinball_decryptor", "core", "video_mode", "engine")
    src = tmp_path / "h.c"
    head = open(os.path.join(REPO, "tools", "cgc_emu", "boot", "pad_boot_cgc.c"), encoding="utf-8").read()
    includes = "\n".join(ln for ln in head.splitlines() if re.match(r'#include "(vm_|pb_)', ln))
    src.write_text(HARNESS % (includes, "128 * 32"), encoding="utf-8")
    exe = str(tmp_path / "h")
    r = subprocess.run(["gcc", "-w", "-I", engine, "-o", exe, str(src)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    conf = "".join("image=%s|%s|%s\n" % ("stock" if i == 0 else "v%d" % i, title, sub) for i in range(n))
    conf += "timeout=%d\n" % secs + ("heading=%s\n" % heading if heading else "")
    got = subprocess.run([exe], input=conf, capture_output=True, text=True, check=True).stdout.split()
    assert got == dot_menu.draw(title, sub, heading, secs, n)


# ------------------------------------------------------------------- Spike 1
def test_there_is_a_menu_for_every_spike1_title():
    from pinball_decryptor.plugins.stern import spike1_boot
    titles = {game for game, _version, _title in spike1_boot.titles().values()}
    assert len(titles) == 7
    for title in titles:
        with open(spike1_boot.blob(title), "rb") as f:
            assert f.read(4) == b"\x7fELF"



def test_the_builder_refuses_a_game_it_has_no_menu_for():
    pkg = types.SimpleNamespace(base="x.iso", files={"game": types.SimpleNamespace(ref=1)},
                                reader=types.SimpleNamespace(read_file_bytes=lambda ref: b"another program"))
    with pytest.raises(cardmulti.Refused, match="none of these cards has one PAD knows"):
        mks1multi.S1Multi().stock([pkg])


def test_modes_build_on_the_cards_own_program():
    """Custom modes were refused on every real Spike 1 card: the ports named only the emulator's changed copy"""
    card, rig = b"the card's own", b"the emulator's copy"
    port = {"card_sha256": hashlib.sha256(card).hexdigest(), "program_sha256": hashlib.sha256(rig).hexdigest(),
            "title": "T", "version": "1"}
    mks1modes._same_program(card, port)
    mks1modes._same_program(rig, port)
    with pytest.raises(mks1modes.Refused):
        mks1modes._same_program(b"grown already", port)


def test_every_spike1_port_names_the_cards_program():
    folder = os.path.join(REPO, "tools", "padvm", "s1", "ports")
    ports = [json.load(open(os.path.join(folder, n), encoding="utf-8")) for n in sorted(os.listdir(folder))
             if n.endswith(".json")]
    assert len(ports) >= 7
    for p in ports:
        assert re.fullmatch("[0-9a-f]{64}", p["card_sha256"]) and p["card_sha256"] != p.get("program_sha256")


# ------------------------------------------------------------ Chicago Gaming
def test_the_menu_goes_in_front_of_the_game_and_nothing_else_moves():
    text = "#!/bin/sh\nmount -a\n/home/debian/emumm/service.sh\nexit 0\n"
    new = mkcgcmulti.hooked(text, "emumm")
    assert new.splitlines()[0:2] == text.splitlines()[0:2] and new.splitlines()[-1] == "exit 0"
    line = new.splitlines()[2]
    assert "pad_boot/start.sh" in line and "else /home/debian/emumm/service.sh; fi" in line
    assert mkcgcmulti.hooked(new, "emumm") is None              # never twice
    assert mkcgcmulti.hooked("#!/bin/sh\nother\n", "emumm") is None


@pytest.fixture
def payload(monkeypatch):
    M = mkcgcmulti.MIB
    pay = types.SimpleNamespace(size=2240 * M, start=100 * M, bytes=1735 * M, reader="game", free=35 * M)
    pay.most = lambda: 2900 * M
    monkeypatch.setattr(mkcgcmulti, "free_bytes", lambda r: pay.free)
    return pay


def test_a_need_that_fits_changes_no_size(payload):
    assert mkcgcmulti.CgcMulti.new_size(payload, 10 * mkcgcmulti.MIB) == (payload.size, payload.bytes)


@pytest.mark.parametrize("need", [12, 100, 300, 600])
def test_the_partition_grows_past_what_ext4_holds_back(payload, need):
    """Attack from Mars failed with "No space left on device": ext4 keeps 16 MB that not even root can fill"""
    M = mkcgcmulti.MIB
    whole, size = mkcgcmulti.CgcMulti.new_size(payload, need * M)
    assert payload.free + size - payload.bytes >= need * M + 24 * M
    assert whole == max(payload.size, payload.start + size) <= payload.most() and size % M == 0


def test_the_longer_card_file_is_written_not_reserved(tmp_path):
    img = tmp_path / "emmc.img"
    img.write_bytes(b"x" * 1000)
    size = 9 * mkcgcmulti.MIB + 512
    mkcgcmulti.CgcMulti.lengthen(str(img), size)
    assert img.read_bytes() == b"x" * 1000 + bytes(size - 1000)
    mkcgcmulti.CgcMulti.lengthen(str(img), 100)       # never shorter
    assert img.stat().st_size == size


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="cards are built on Linux")
def test_no_part_of_the_card_file_is_left_a_hole(tmp_path):
    """A card with five big versions built, then failed its own check with "part of the game partition has no place on
    the card": mounting the longer partition had punched a hole in the file"""
    M = mkcgcmulti.MIB
    img = tmp_path / "emmc.img"
    with open(img, "wb") as f:
        f.write(b"a" * M)
        f.seek(3 * M)
        f.write(b"b" * M)
        f.truncate(6 * M)
    want = img.read_bytes()
    if os.stat(img).st_blocks * 512 >= 6 * M:
        pytest.skip("this disk keeps no holes")
    mkcgcmulti.CgcMulti.fill(str(img))
    assert img.read_bytes() == want == b"a" * M + bytes(2 * M) + b"b" * M + bytes(2 * M)
    assert os.stat(img).st_blocks * 512 >= 6 * M


def test_the_partition_table_gets_the_new_length(tmp_path):
    mbr = bytearray(512)
    struct.pack_into("<BBBBBBBBII", mbr, 446, 0, 0, 0, 0, 0x0C, 0, 0, 0, 2048, 4096)
    struct.pack_into("<BBBBBBBBII", mbr, 462, 0, 0, 0, 0, 0x83, 0, 0, 0, 8192, 1000)
    img = tmp_path / "emmc.img"
    img.write_bytes(bytes(mbr) + b"rest")
    pay = types.SimpleNamespace(mbr=bytes(mbr), start=8192 * 512)
    mkcgcmulti.CgcMulti.grow_entry(str(img), pay, 5000 * 512)
    new = img.read_bytes()
    assert struct.unpack_from("<I", new, 474)[0] == 5000
    assert new[:474] == bytes(mbr[:474]) and new[478:] == bytes(mbr[478:]) + b"rest"


@needs_gcc
def test_a_power_cut_never_loses_a_versions_settings(tmp_path):
    """The settings chip's hand-over, with the power cut before every write"""
    src = os.path.join(REPO, "tools", "cgc_emu", "boot", "test_fram.c")
    exe = str(tmp_path / "t")
    r = subprocess.run(["gcc", "-O1", "-w", "-o", exe, src], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    work = tmp_path / "nv"
    work.mkdir()
    r = subprocess.run([exe, str(work)], capture_output=True, text=True, timeout=100)
    assert r.returncode == 0 and r.stdout.split()[-1] == "ok", r.stdout + r.stderr


def test_a_form_waits_for_its_platform(tmp_path):
    """Opening a Spike 1 project lost its versions: the project's form was put back while the tab was still on Spike 2,
    then the card was recognized, the tab switched to Spike 1 and cleared it (and the next save kept the empty list)"""
    with web_app(tmp_path, mfr="stern") as w:
        panel = w.window._multiboot_panel
        doc = {"v": 1, "platform": "s1", "card": "", "images": [{"path": "a.iso", "title": "ONE"},
                                                               {"path": "b.iso", "title": "TWO"}],
               "menu": {"timeout": 9, "heading": "PICK"}}

        def titles():
            return [r["title"] for r in w.run(panel.state)["images"]]
        w.run(panel.restore_state, doc)
        assert not panel._rows and titles() == ["ONE", "TWO"]        # not shown on Spike 2, and not lost by a save
        w.run(panel.set_platform, "s1")
        assert [r.title for r in panel._rows] == ["ONE", "TWO"] and w.run(panel.state)["menu"]["timeout"] == 9
        w.run(panel.set_platform, "stern")
        assert titles() == []                                        # a switch by hand still starts clean
        w.run(panel.restore_state, doc)
        w.run(panel.new_card)
        assert titles() == []
        w.run(panel.restore_state, {"v": 1, "images": doc["images"]})        # saved before forms named theirs
        assert [r.title for r in panel._rows] == ["ONE", "TWO"]
