"""PAD-2277: a build's modes step works out again only what changed.

What is kept is kept by its exact content, so these check two things each time: the same inputs are not
worked on again, and any changed input is.
"""
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import types
from pathlib import Path

import numpy as np
import pytest

from pinball_decryptor.core import pad_temp
from pinball_decryptor.plugins.stern import clip_variants as CV
from pinball_decryptor.plugins.stern import dds
from pinball_decryptor.plugins.stern import kept_staging as KS
from pinball_decryptor.plugins.stern import mode_write as MW
from pinball_decryptor.plugins.stern import video_bank as VB
from tests.test_stern_video_bank import synthetic

EDITS = [("add", "Mode_b", 5000), ("add", "Aardvark", 77), ("size", "Mode_b", 6001), ("add", "zz", 9), ("size", "Delta", 123)]
#: what the code before the batch (v1.953.3's add_clip and set_clip_size, one after the other) made of them
OLD_SHA256 = "b0506a4f1a018b4a8ee2da83d6e70acc057a6705bfefb13c9e6a51726d1729bc"


# ---- the video bank ----------------------------------------------------------------------
def test_many_edits_of_the_bank_give_what_one_at_a_time_gave():
    data = one = synthetic()
    edit = VB.BankEdit(data)
    for what, name, size in EDITS:
        if what == "add":
            edit.add(name, size)
            one = VB.add_clip(one, name, size)[0]
        else:
            edit.set_size(name, size)
            one = VB.set_clip_size(one, name, size)[0]
    new = edit.done()
    assert new == one
    assert hashlib.sha256(new).hexdigest() == OLD_SHA256


def test_the_bank_is_read_twice_however_many_clips_go_in(monkeypatch):
    calls, real = [], VB.parse_scene
    monkeypatch.setattr(VB, "parse_scene", lambda d: calls.append(1) or real(d))
    edit = VB.BankEdit(synthetic())
    for i in range(50):
        edit.add("Clip%02d" % i, 100 + i)
    assert len(real(edit.done()).library.entries) == 53
    assert len(calls) == 2


def test_a_batch_refuses_what_one_edit_refuses_and_no_edits_change_nothing():
    data = synthetic()
    edit = VB.BankEdit(data)
    assert edit.done() is data
    edit.add("New", 5)
    for bad in (lambda: edit.add("New", 5), lambda: edit.add("Alpha", 5), lambda: edit.add("a b", 5),
                lambda: edit.add("Zero", 0), lambda: edit.set_size("Nobody", 5)):
        with pytest.raises(VB.VideoBankError):
            bad()
    assert "New" in edit and "Zero" not in edit
    assert len(VB.parse_scene(edit.done()).library.entries) == 4


# ---- pictures ----------------------------------------------------------------------------
@pytest.fixture
def pictures(tmp_path, monkeypatch):
    monkeypatch.delenv("PAD_STERN_AUDIO_CACHE", raising=False)
    monkeypatch.setattr(dds, "kept_dir", lambda: str(tmp_path / "bc3"))
    calls, real = [], dds.encode_bc3
    monkeypatch.setattr(KS, "code_reached", lambda module, roots: "code 1")
    monkeypatch.setattr(dds, "encode_bc3", lambda rgba: calls.append(1) or real(rgba))
    rgba = np.random.default_rng(1).integers(0, 256, (70, 90, 4), dtype=np.uint8)
    return types.SimpleNamespace(calls=calls, rgba=rgba, want=real(rgba), dir=tmp_path / "bc3")


def test_a_picture_is_encoded_once(pictures):
    p = pictures
    assert dds.kept_bc3(p.rgba) == p.want and dds.kept_bc3(p.rgba.copy()) == p.want
    assert len(p.calls) == 1


def test_changed_pixels_a_changed_shape_or_changed_code_encode_again(pictures, monkeypatch):
    p = pictures
    dds.kept_bc3(p.rgba)
    other = p.rgba.copy()
    other[3, 4, 1] ^= 1
    dds.kept_bc3(other)
    dds.kept_bc3(p.rgba.reshape(90, 70, 4))
    assert len(p.calls) == 3
    monkeypatch.setattr(KS, "code_reached", lambda module, roots: "code 2")
    assert dds.kept_bc3(p.rgba) == p.want and len(p.calls) == 4


@pytest.mark.parametrize("damage", [lambda b: b[:-5], lambda b: b"\0" * 8 + b[8:], lambda b: b""])
def test_a_damaged_kept_picture_is_encoded_again(pictures, damage):
    p = pictures
    dds.kept_bc3(p.rgba)
    kept, = p.dir.iterdir()
    kept.write_bytes(damage(kept.read_bytes()))
    assert dds.kept_bc3(p.rgba) == p.want and len(p.calls) == 2
    assert dds.kept_bc3(p.rgba) == p.want and len(p.calls) == 2


def test_no_picture_is_kept_when_keeping_is_off_or_the_folder_cannot_be_made(pictures, monkeypatch):
    p = pictures
    p.dir.write_text("a file where the folder goes")
    assert dds.kept_bc3(p.rgba) == p.want and dds.kept_bc3(p.rgba) == p.want
    assert len(p.calls) == 2
    p.dir.unlink()
    monkeypatch.setenv("PAD_STERN_AUDIO_CACHE", "0")
    assert dds.kept_bc3(p.rgba) == p.want and not p.dir.exists()


def test_the_pictures_used_longest_ago_go_first(tmp_path, monkeypatch):
    monkeypatch.setattr(dds, "KEPT_MAX_BYTES", 250)
    for i in range(4):
        f = tmp_path / ("%d.bc3" % i)
        f.write_bytes(b"x" * 100)
        os.utime(f, (1000 + i, 1000 + i))
    (tmp_path / "old.part").write_bytes(b"y")
    os.utime(tmp_path / "old.part", (1, 1))
    dds._prune_kept(str(tmp_path))
    assert sorted(os.listdir(tmp_path)) == ["2.bc3", "3.bc3"]


def test_the_apps_clean_up_knows_the_kept_pictures():
    assert pad_temp.lookup(os.path.basename(dds.kept_dir())).kept


# ---- what is read from the game program --------------------------------------------------
@pytest.fixture
def answers(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import engine as E
    monkeypatch.delenv("PAD_STERN_AUDIO_CACHE", raising=False)
    monkeypatch.setattr(E, "_params_cache_dir", lambda: str(tmp_path))
    asked = []

    def ask(elf, *also, what="ids", roots=("encode_bc3",), gives=("x", 1)):
        return KS.program_answer(what, elf, dds, roots, lambda: asked.append(1) or gives, *also)
    return types.SimpleNamespace(ask=ask, asked=asked)


def test_a_program_is_read_once_for_each_answer(answers):
    a, elf = answers, b"\x7fELF one"
    assert a.ask(elf) == a.ask(elf) == ("x", 1) and len(a.asked) == 1
    a.ask(b"\x7fELF two")
    a.ask(elf, "a setting")
    a.ask(elf, what="other")
    a.ask(elf, roots=("decode_bc3",) if hasattr(dds, "decode_bc3") else ("_prune_kept",))
    assert len(a.asked) == 5


def test_nothing_found_is_an_answer_but_a_stand_in_for_a_program_keeps_none(answers):
    a = answers
    assert a.ask(b"\x7fELF", gives=None) is None and a.ask(b"\x7fELF", gives=None) is None
    assert len(a.asked) == 1
    a.ask(b"")
    a.ask(b"")
    assert len(a.asked) == 3


def test_an_error_reading_the_program_is_raised_every_time(answers):
    def broken():
        answers.asked.append(1)
        raise ValueError("no such table")
    for _ in range(2):
        with pytest.raises(ValueError):
            KS.program_answer("ids", b"\x7fELF", dds, ("encode_bc3",), broken)
    assert len(answers.asked) == 2


def test_the_code_digest_follows_what_the_functions_call(monkeypatch):
    from pinball_decryptor.plugins.stern import coop_play as CP
    KS._REACHED.clear()
    was = KS.code_reached(CP, ("cfg_text",)), KS.code_reached(CP, ("window_clip",))
    assert was[0] != was[1]
    real = CP.insider_lines
    monkeypatch.setattr(CP, "insider_lines", lambda *a, **k: real(*a, **k))
    KS._REACHED.clear()
    now = KS.code_reached(CP, ("cfg_text",)), KS.code_reached(CP, ("window_clip",))
    KS._REACHED.clear()
    assert now[0] != was[0] and now[1] == was[1]


# ---- clips -------------------------------------------------------------------------------
def test_the_random_clips_note_is_written_only_when_it_changed(tmp_path):
    cache = CV._Cache(str(tmp_path))
    cache.changed = True
    cache.save()
    before = os.stat(cache.path).st_mtime_ns
    os.utime(cache.path, (5, 5))
    again = CV._Cache(str(tmp_path))
    again.drop("nobody")
    again.save()
    assert os.stat(cache.path).st_mtime == 5 and before != 5
    again.entries["k"] = {}
    again.drop("k")
    again.save()
    assert os.stat(cache.path).st_mtime != 5
    assert json.load(open(cache.path, encoding="utf-8"))["v"] == 1


def test_several_coop_clips_go_into_the_bank_in_one_go(tmp_path, monkeypatch):
    data = VB.add_clip(synthetic(), "PAD_c3", 999)[0]              # an earlier build's, on the card already
    calls, real = [], VB.parse_scene
    monkeypatch.setattr(VB, "parse_scene", lambda d: calls.append(1) or real(d))
    clips = []
    for i in range(6):
        f = tmp_path / ("c%d.mp4" % i)
        f.write_bytes(b"v" * (10 + i))
        clips.append(("PAD_c%d" % i, str(f)))
    result = types.SimpleNamespace(new=[], replaced=[])
    new = MW._coop_clips_put(result, data, clips, "scene.assets/", "the picks")
    got = {c.name: c for c in real(new).library.entries}
    assert [got["PAD_c%d" % i].size for i in range(6)] == [10, 11, 12, 13, 14, 15]
    assert result.replaced == [("scene.assets/" + got["PAD_c3"].path, clips[3][1])]
    assert result.new == [("scene.assets/" + got[n].path, f) for n, f in clips if n != "PAD_c3"]
    assert len(calls) == 2
    with pytest.raises(MW.ModeWriteError, match="the picks: bad name could not be added to the video bank"):
        MW._coop_clips_put(result, data, [("bad name", clips[0][1])], "scene.assets/", "the picks")


# --- the compiled code modes: one edited file compiles that file only ------------------------
SDK = Path(__file__).resolve().parents[1] / "tools" / "spike2_emu" / "modes" / "sdk"
needs_gcc = pytest.mark.skipif(
    sys.platform == "win32" or not shutil.which("arm-linux-gnueabihf-gcc"),
    reason="build_mode.sh runs under bash with arm-linux-gnueabihf-gcc (WSL or Linux)")
MODE = '#include "pad_mode.h"\n#include "own.h"\nint %s_n(int a) { return a * OWN; }\n'


@pytest.fixture
def modes(tmp_path):
    out = []
    for n in ("one", "two", "three"):
        d = tmp_path / "modes" / n
        d.mkdir(parents=True)
        (d / "own.h").write_text("#define OWN 3\n")
        (d / (n + ".c")).write_text(MODE % n)
        out.append(d / (n + ".c"))
    return out


def _build(out, sources, *extra):
    r = subprocess.run(["bash", str(SDK / "build_mode.sh"), *map(str, extra), "-o", str(out),
                        *map(str, sources)], capture_output=True, text=True, timeout=300)
    made = [ln for ln in r.stdout.splitlines() if ln.startswith("compiled ")]
    return r, made[0] if made else ""


@needs_gcc
def test_an_edited_code_mode_compiles_that_mode_only(modes, tmp_path):
    keep = tmp_path / "kept"
    r, made = _build(tmp_path / "a.so", modes, "-k", keep)
    assert r.returncode == 0 and made == "compiled 4 of 4 files", r.stderr      # the runtime too
    first = (tmp_path / "a.so").read_bytes()
    assert _build(tmp_path / "b.so", modes, "-k", keep)[1] == "compiled 0 of 4 files"
    assert (tmp_path / "b.so").read_bytes() == first
    # the C file, or a header it reads: the object is what a build with nothing kept makes
    for edited in (modes[1], modes[2].parent / "own.h"):
        edited.write_text(edited.read_text().replace("3", "5").replace("a *", "7 + a *"))
        assert _build(tmp_path / "c.so", modes, "-k", keep)[1] == "compiled 1 of 4 files"
        assert _build(tmp_path / "d.so", modes)[1] == "compiled 4 of 4 files"
        assert (tmp_path / "c.so").read_bytes() == (tmp_path / "d.so").read_bytes() != first
    # a folder that cannot be made keeps nothing and still builds
    (tmp_path / "file").write_text("")
    assert _build(tmp_path / "e.so", modes, "-k", tmp_path / "file" / "x")[1] == "compiled 4 of 4 files"
    assert (tmp_path / "e.so").read_bytes() == (tmp_path / "d.so").read_bytes()


@needs_gcc
def test_the_object_is_the_one_a_single_gcc_command_makes(modes, tmp_path):
    assert _build(tmp_path / "a.so", modes)[0].returncode == 0
    subprocess.run(["arm-linux-gnueabihf-gcc", "-std=gnu17", "-marm", "-mfloat-abi=hard", "-fno-stack-protector",
                    "-fPIC", "-fvisibility=hidden", "-shared", "-O2", "-nostdlib", "-funwind-tables", "-w",
                    "-I" + str(SDK), "-Wl,-soname,mode.so", "-o", str(tmp_path / "b.so"),
                    str(SDK / "pad_mode_runtime.c"), *map(str, modes), "-lgcc"], check=True, timeout=300)
    assert (tmp_path / "a.so").read_bytes() == (tmp_path / "b.so").read_bytes()


@needs_gcc
def test_a_kept_object_is_still_checked_and_a_broken_mode_still_refused(modes, tmp_path):
    keep = tmp_path / "kept"
    modes[0].write_text(modes[0].read_text() + "void *malloc(unsigned int);\nvoid *one_m(void) { return malloc(4); }\n")
    for _ in range(2):                                  # compiled, then taken from the folder
        r, _made = _build(tmp_path / "a.so", modes, "-k", keep)
        assert r.returncode == 1 and "may not call these" in r.stderr and "malloc" in r.stderr
        assert not (tmp_path / "a.so").exists()
    modes[0].write_text("int one( {\n")
    modes[1].write_text("int two( {\n")
    for _ in range(2):
        r, _made = _build(tmp_path / "a.so", modes, "-k", keep)
        assert r.returncode == 1 and "one.c:1" in r.stderr and "two.c:1" in r.stderr


@needs_gcc
def test_a_mode_that_pulls_a_file_in_from_assembler_is_never_kept(modes, tmp_path):
    data = tmp_path / "data.bin"
    data.write_bytes(b"AAAA")
    modes[0].write_text('__asm__(".section .rodata\\n.incbin \\"%s\\"\\n.previous");\nint one_n(void) { return 1; }\n'
                        % data)
    keep = tmp_path / "kept"
    _build(tmp_path / "a.so", modes, "-k", keep)
    data.write_bytes(b"BBBB")
    assert _build(tmp_path / "b.so", modes, "-k", keep)[1] == "compiled 1 of 4 files"
    assert b"BBBB" in (tmp_path / "b.so").read_bytes()


def test_the_builds_compile_is_handed_the_kept_objects_unless_keeping_is_off(tmp_path, monkeypatch):
    from pinball_decryptor.core import executor
    ran = []

    class Ex:
        def to_exec_path(self, p):
            return p.replace("\\", "/")

        def run(self, cmd, timeout=None):
            ran.append(cmd)
            out = shlex.split(cmd)
            Path(out[out.index("-o") + 1]).write_bytes(b"\x7fELF")
            return ""
    monkeypatch.setattr(executor, "create_executor", Ex)
    monkeypatch.setattr(MW, "code_cache_dir", lambda: str(tmp_path / "objs"))
    monkeypatch.delenv(MW.CODE_CACHE_ENV, raising=False)
    src = tmp_path / "modes" / "m" / "m.c"
    src.parent.mkdir(parents=True)
    src.write_text("/* m */\n")
    MW.compile_code_object([str(src)], str(tmp_path / "a.so"))
    assert shlex.split(ran[-1])[4:6] == ["-k", str(tmp_path / "objs" / "files").replace("\\", "/")]
    MW.compile_code_object([str(src)], str(tmp_path / "a.so"), executor=Ex())
    assert " -k " not in ran[-1]
    monkeypatch.setenv(MW.CODE_CACHE_ENV, "0")
    MW.compile_code_object([str(src)], str(tmp_path / "a.so"))
    assert len(ran) == 3 and " -k " not in ran[-1]
