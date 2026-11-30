"""PAD-1732: the Text tab for Pinball Brothers games.

Their on-screen lines are C strings inside the x86-64 game programs
(``vidprog`` / ``pinprog``); plugins/pb/text.py finds the ones the code
points at and edits them in place.  These tests build a tiny program that
references its strings the three ways the real builds do (RIP-relative
``lea``, absolute ``mov``/``push`` imm32, an end pointer for a string with
its length baked in) and run it through scan, plan, Extract and Write.
"""

import os
import struct
import tarfile

import pytest

from tests import synthetic
from tests._runner import run_pipeline_sync

from pinball_decryptor.core import text_manifest
from pinball_decryptor.plugins.pb import text as pbtext

BASE = 0x400000
TEXT_OFF, RO_OFF, SHSTR_OFF, SH_OFF = 0x100, 0x200, 0x300, 0x400

STRINGS = [b"SLAM TILT", b"REPLAY AT", b"Score %d", b"TESTING",
           b"fonts/Title.ttf", b"NOBODY POINTS HERE"]


def make_program():
    """A minimal x86-64 ELF: .text referencing strings in .rodata."""
    ro = bytearray(b"\0")
    at = {}
    for s in STRINGS:
        at[s] = BASE + RO_OFF + len(ro)
        ro += s + b"\0"
    code = bytearray()

    def lea(target):                 # lea rsi, [rip + disp32]
        code.extend(b"\x48\x8d\x35")
        disp = target - (BASE + TEXT_OFF + len(code) + 4)
        code.extend(struct.pack("<i", disp))

    def mov(target):                 # mov esi, imm32
        code.extend(b"\xbe" + struct.pack("<I", target))

    def push(target):                # push imm32
        code.extend(b"\x68" + struct.pack("<I", target))

    mov(at[b"SLAM TILT"])
    mov(at[b"SLAM TILT"] + 5)        # "TILT": folded into SLAM TILT's tail
    lea(at[b"REPLAY AT"])
    push(at[b"Score %d"])
    lea(at[b"TESTING"] + 7)          # std::string(end - 7, end)
    mov(at[b"fonts/Title.ttf"])
    code.extend(b"\xc3")
    shstr = b"\0.text\0.rodata\0.shstrtab\0"
    raw = bytearray(SH_OFF + 4 * 64)
    raw[0:16] = b"\x7fELF\x02\x01\x01" + b"\0" * 9
    struct.pack_into("<HHIQQQIHHHHHH", raw, 16, 2, 62, 1, BASE + TEXT_OFF,
                     0, SH_OFF, 0, 64, 56, 0, 64, 4, 3)
    raw[TEXT_OFF:TEXT_OFF + len(code)] = code
    raw[RO_OFF:RO_OFF + len(ro)] = ro
    raw[SHSTR_OFF:SHSTR_OFF + len(shstr)] = shstr

    def sh(i, name, typ, addr, off, size):
        struct.pack_into("<IIQQQQIIQQ", raw, SH_OFF + i * 64, name, typ, 0,
                         addr, off, size, 0, 0, 1, 0)

    sh(1, shstr.index(b".text"), 1, BASE + TEXT_OFF, TEXT_OFF, len(code))
    sh(2, shstr.index(b".rodata"), 1, BASE + RO_OFF, RO_OFF, len(ro))
    sh(3, shstr.index(b".shstrtab"), 3, 0, SHSTR_OFF, len(shstr))
    return bytes(raw)


def _quiet(*_a, **_k):
    pass


def test_scan_finds_the_lines_the_code_points_at():
    rows = {r["original"]: r for r in pbtext.scan(make_program())}
    assert set(rows) == {"SLAM TILT", "TILT", "REPLAY AT", "Score %d",
                         "TESTING"}
    # a font file is never a line; a string nothing points at isn't offered
    assert rows["REPLAY AT"]["budget"] == 9 and rows["REPLAY AT"]["fixed"]
    assert pbtext.scan(b"not a program") == []


def test_plan_edits_in_place():
    raw = make_program()
    new, n, skipped = pbtext.plan(raw, {"REPLAY AT": "FREE"}, _quiet)
    assert n == 1 and not skipped and len(new) == len(raw)
    # a shorter line ends with a NUL: the font draws exactly the new words
    # (the old tail behind it stays, for anything still pointing into it)
    assert b"\0FREE\0Y AT\0Score %d\0" in new


def test_plan_pads_a_fixed_length_line_with_spaces():
    new, n, _ = pbtext.plan(make_program(), {"TESTING": "TEST"}, _quiet)
    assert n == 1 and b"\0TEST   \0" in new


def test_plan_keeps_a_folded_tail_readable():
    raw = make_program()
    new, _, _ = pbtext.plan(raw, {"SLAM TILT": "BIG TILT"}, _quiet)
    assert b"\0BIG  TILT\0" in new          # TILT still at its own address
    new, n, _ = pbtext.plan(raw, {"TILT": "OOPS"}, _quiet)
    assert n == 1 and b"\0SLAM OOPS\0" in new


@pytest.mark.parametrize("edit", [{"SLAM TILT": "MUCH TOO LONG"},
                                  {"Score %d": "Score %s"}])
def test_plan_refuses_what_cannot_be_written(edit):
    raw = make_program()
    msgs = []
    new, n, skipped = pbtext.plan(raw, edit, lambda m, *a: msgs.append(m))
    assert n == 0 and set(skipped) == set(edit) and new == raw
    assert msgs


def _project(tmp_path):
    pb_upd = synthetic.make_pb_upd(tmp_path / "pbq0210G.upd", game_key="queen",
                                   extra_files={"vidprog": make_program()})
    out = tmp_path / "Queen"
    out.mkdir()
    from pinball_decryptor.plugins.pb.pipeline import ExtractPipeline
    r = run_pipeline_sync(ExtractPipeline(str(pb_upd), str(out),
                                          _quiet, _quiet, _quiet, _quiet))
    assert r.success, r.summary
    return pb_upd, out


def _edit(project, edits):
    rows = text_manifest.load(str(project))
    for r in rows:
        r["replacement"] = edits.get(r["original"], r["replacement"])
    text_manifest.save(str(project), rows)


def test_extract_writes_the_manifest_and_write_patches_the_program(
        manufacturers_by_key, tmp_path):
    pb = manufacturers_by_key["pb"]
    upd, project = _project(tmp_path)
    rows = text_manifest.load(str(project))
    assert {r["path"] for r in rows} == {"/game/queen/vidprog"}
    assert "REPLAY AT" in {r["original"] for r in rows}
    _edit(project, {"REPLAY AT": "FREE GAME"})

    out = tmp_path / "out.upd"
    r = run_pipeline_sync(pb.make_write_pipeline(
        str(upd), str(project), str(out), _quiet, _quiet, _quiet, _quiet))
    assert r.success, r.summary
    with tarfile.open(out, "r:gz") as tar:
        names = tar.getnames()
        prog = tar.extractfile(
            [n for n in names if n.endswith("queen/vidprog")][0]).read()
    assert b"\0FREE GAME\0" in prog and b"REPLAY AT" not in prog
    assert not [n for n in names if "text/" in n or n.endswith(".tsv")]
    # the project keeps its original program: the next edit starts from it
    assert b"REPLAY AT" in (project / "game" / "queen" / "vidprog").read_bytes()


def test_text_edits_alone_make_an_iso_delta_update(manufacturers_by_key,
                                                   tmp_path):
    pb = manufacturers_by_key["pb"]
    _upd, project = _project(tmp_path)
    _edit(project, {"SLAM TILT": "BIG TILT"})
    iso = tmp_path / "clonezilla-live-queen20d.iso"     # never opened
    r = run_pipeline_sync(pb.make_write_pipeline(
        str(iso), str(project), str(tmp_path / "build" / "q.upd"),
        _quiet, _quiet, _quiet, _quiet))
    assert r.success, r.summary
    built = [f for f in os.listdir(tmp_path / "build") if f.endswith(".upd")]
    with tarfile.open(tmp_path / "build" / built[0], "r:gz") as tar:
        files = [m.name for m in tar.getmembers() if m.isfile()]
        prog = tar.extractfile("./game/queen/vidprog")
        assert files == ["./game/queen/vidprog"]
        assert tar.getmember("./game/queen/vidprog").mode == 0o755
        assert b"\0BIG  TILT\0" in prog.read()


def test_a_project_from_before_gets_its_manifest(manufacturers_by_key,
                                                 tmp_path):
    pb = manufacturers_by_key["pb"]
    assert pb.capabilities.replace_text and not pb.text_can_grow
    assert pb.text_rows_linked and not manufacturers_by_key["stern"].text_rows_linked
    _upd, project = _project(tmp_path)
    os.remove(text_manifest.manifest_path(str(project)))
    assert pb.ensure_text_manifest(str(project)) is True
    assert text_manifest.load(str(project))
    # other makers: nothing to build
    assert manufacturers_by_key["stern"].ensure_text_manifest(
        str(project)) is False


def test_a_line_both_programs_hold_is_edited_in_both(manufacturers_by_key,
                                                     tmp_path):
    """PAD-1734: pinprog names a service-menu item and vidprog finds its icon
    by its own copy of the words; an edit of one copy alone (a project edited
    before the Text tab linked them) still lands in both."""
    pb = manufacturers_by_key["pb"]
    prog = make_program()
    upd = synthetic.make_pb_upd(tmp_path / "pbq0210G.upd", game_key="queen",
                                extra_files={"vidprog": prog, "pinprog": prog})
    project = tmp_path / "Queen"
    project.mkdir()
    from pinball_decryptor.plugins.pb.pipeline import ExtractPipeline
    r = run_pipeline_sync(ExtractPipeline(str(upd), str(project),
                                          _quiet, _quiet, _quiet, _quiet))
    assert r.success, r.summary
    rows = text_manifest.load(str(project))
    assert {r["path"] for r in rows if r["original"] == "TESTING"} == {
        "/game/queen/pinprog", "/game/queen/vidprog"}
    for row in rows:
        if row["original"] == "TESTING" and row["path"].endswith("pinprog"):
            row["replacement"] = "PROBING"
    text_manifest.save(str(project), rows)

    out = tmp_path / "out.upd"
    r = run_pipeline_sync(pb.make_write_pipeline(
        str(upd), str(project), str(out), _quiet, _quiet, _quiet, _quiet))
    assert r.success, r.summary
    with tarfile.open(out, "r:gz") as tar:
        names = tar.getnames()
        for name in ("pinprog", "vidprog"):
            data = tar.extractfile(
                [n for n in names if n.endswith("queen/" + name)][0]).read()
            assert b"\0PROBING\0" in data and b"TESTING" not in data, name
    assert any('"TESTING" changed in game/queen/vidprog too' in m
               for _lvl, m in r.log_lines)
