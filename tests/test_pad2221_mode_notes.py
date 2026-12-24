"""PAD-2221: a mode's own notes, a free-form page beside every user mode.

A Stern mode (form, blocks or C) keeps them in ``notes.md`` in its folder, a JJP, Spooky, Pinball
Brothers, BoF or P-ROC mode in ``<name>.notes.md`` beside its ``.mode`` file, and a video mode in
``notes.md`` in its folder. They go wherever the mode goes in the app (duplicate, copy, save to a
file, the card's modes bundle), never into a build, and a notes edit never rebuilds a mode."""
import json
import os
import pathlib
import shutil
import subprocess
import zipfile

import pytest

from pinball_decryptor.core import mode_notes as MN
from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.plugins.stern import mode_write as MW
from tests.webui_harness import web_app

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = ROOT / "pinball_decryptor" / "webui" / "static" / "js" / "tabs"
WORDS = "Starts after 3 left ramps.\nTo do: a light show."
CARD = "godzilla_pro-1_15_0_spike2.Release.8G.sdcard.raw"


def _card_project(path):
    os.makedirs(path, exist_ok=True)
    with open(os.path.join(path, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": os.path.join(path, CARD), "input_name": CARD}, f)
    return path


# ---------------------------------------------------------------- the shared layer
def test_notes_round_trip_blank_removes_and_lines_are_plain(tmp_path):
    p = MN.notes_path(str(tmp_path))
    assert p == os.path.join(str(tmp_path), "notes.md")
    assert MN.read_notes(p) == ""                                   # none yet: no file, no error
    assert MN.save(p, "one\r\ntwo\rthree") == {"ok": True, "error": "", "notes": "one\ntwo\nthree"}
    assert open(p, "rb").read() == b"one\ntwo\nthree"
    assert MN.read_notes(p) == "one\ntwo\nthree"
    assert not os.path.exists(p + ".saving")
    MN.save(p, "   \n ")                                            # blank: the file goes
    assert not os.path.exists(p) and MN.read_notes(p) == ""
    MN.save(p, "x" * (MN.MAX_CHARS + 50))
    assert len(MN.read_notes(p)) == MN.MAX_CHARS


def test_side_by_side_notes_are_named_after_the_mode_file(tmp_path):
    assert MN.notes_path(str(tmp_path), "3_spin_frenzy.mode") == os.path.join(str(tmp_path), "3_spin_frenzy.notes.md")
    assert MN.is_notes_file("notes.md") and MN.is_notes_file("3_spin.notes.md") and MN.is_notes_file("notes.md.saving")
    assert not MN.is_notes_file("notes.txt") and not MN.is_notes_file("3_spin.mode") and not MN.is_notes_file("readme.md")


def test_a_save_that_cannot_write_says_so(tmp_path):
    (tmp_path / "a_file").write_text("x")
    res = MN.save(os.path.join(str(tmp_path), "a_file", "notes.md"), "words")      # its folder is a file
    assert res["ok"] is False and res["error"].startswith("The notes could not be saved:")


# ---------------------------------------------------------------- Stern
def test_a_notes_edit_changes_no_build_fingerprint_or_object_key(tmp_path):
    project = str(tmp_path)
    slug, _ = MP.new_mode(project, "Rush")
    code = os.path.join(project, "modes", "blitz")
    os.makedirs(code)
    src = os.path.join(code, "blitz.c")
    open(src, "w").write("int x;\n")
    fp = MW.modes_fingerprint(project)
    files = MW._mode_folder_files(code)
    MN.save(MN.notes_path(MP.mode_folder(project, slug)), WORDS)
    MN.save(MN.notes_path(code), WORDS)
    assert MW.modes_fingerprint(project) == fp
    assert MW._mode_folder_files(code) == files == [src]


def test_stern_duplicate_copy_and_save_to_a_file_carry_the_notes(tmp_path):
    project = _card_project(str(tmp_path / "a"))
    slug, _ = MP.new_mode(project, "Rush")
    MN.save(MN.notes_path(MP.mode_folder(project, slug)), WORDS)
    copy, _ = MP.duplicate_mode(project, slug)
    assert MN.read_notes(MN.notes_path(MP.mode_folder(project, copy))) == WORDS
    other = _card_project(str(tmp_path / "b"))
    MP.copy_modes(project, other, slugs=[slug])
    assert MN.read_notes(MN.notes_path(MP.mode_folder(other, slug))) == WORDS
    z = str(tmp_path / "modes.zip")
    MP.export_modes(project, z, slugs=[slug])
    assert any(n.endswith(slug + "/notes.md") for n in zipfile.ZipFile(z).namelist())
    third = _card_project(str(tmp_path / "c"))
    MP.import_modes(z, third)
    assert MN.read_notes(MN.notes_path(MP.mode_folder(third, slug))) == WORDS
    # the card's own bundle (what Load modes from a card image reads) carries them too
    bundle = str(tmp_path / "bundle.zip")
    if MW.card_bundle(project, bundle):
        assert any(n.endswith("/notes.md") for n in zipfile.ZipFile(bundle).namelist())


def test_stern_code_mode_duplicate_carries_the_notes(tmp_path):
    from pinball_decryptor.plugins.stern import mode_tryit as MT
    project = str(tmp_path)
    MT.new_code_mode(project, "Blitz")
    MN.save(MN.notes_path(MP.mode_folder(project, "blitz")), WORDS)
    new_slug, _ = MT.duplicate_code_mode(project, "blitz")
    assert MN.read_notes(MN.notes_path(MP.mode_folder(project, new_slug))) == WORDS


# ---------------------------------------------------------------- side by side makers
def _maker(name):
    import importlib
    if name in ("s1m", "cgm", "pgm"):               # PAD-2162: Spike 1 and Chicago Gaming copy Spooky's module
        from pinball_decryptor.plugins import padrules_modes
        return padrules_modes.maker(name)
    return importlib.import_module("pinball_decryptor.plugins.%s.custom_modes" % name)


@pytest.mark.parametrize("maker", ["jjp", "spooky", "pb", "bof", "s1m", "cgm", "pgm"])
def test_duplicate_copies_and_delete_removes_a_side_by_side_modes_notes(tmp_path, monkeypatch, maker):
    M = _maker(maker)
    folder = tmp_path / "title"
    folder.mkdir()
    monkeypatch.setattr(M, "title_dir", lambda label, seed=True: str(folder))
    (folder / "1_rush.mode").write_text("name = Rush\n", encoding="utf-8")
    MN.save(MN.notes_path(str(folder), "1_rush.mode"), WORDS)
    new = M.duplicate_mode("Title", "1_rush.mode")
    new = os.path.basename(new if isinstance(new, str) else new[0])
    assert new != "1_rush.mode"
    assert MN.read_notes(MN.notes_path(str(folder), new)) == WORDS
    M.delete_mode("Title", "1_rush.mode")
    assert not (folder / "1_rush.notes.md").exists()
    assert (folder / new).exists() and MN.read_notes(MN.notes_path(str(folder), new)) == WORDS


def test_no_stick_or_iso_carries_a_side_by_side_modes_notes(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("mkjjpmodes_2221", ROOT / "tools" / "jjp_emu" / "mkjjpmodes.py")
    mk = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mk)
    (tmp_path / "1_rush.mode").write_text("name = Rush\n", encoding="utf-8")
    (tmp_path / "1_rush.notes.md").write_text(WORDS, encoding="utf-8")
    names = [os.path.basename(p if isinstance(p, str) else p[0]) for p in mk.folder_files(str(tmp_path))]
    assert "1_rush.mode" in names and "1_rush.notes.md" not in names


# ---------------------------------------------------------------- the tabs' RPCs
def test_every_side_by_side_tab_has_a_notes_save_and_pb_duplicate_is_reachable():
    from pinball_decryptor.webui import modes_bof, modes_jjp, modes_pb, modes_spooky, modes_proc
    mixins = [modes_jjp.JjpModesMixin, modes_spooky.SpookyModesMixin, modes_pb.PbModesMixin,
              modes_bof.BofModesMixin, modes_proc.ApModesMixin, modes_proc.DpModesMixin,
              modes_proc.S1ModesMixin, modes_proc.CgModesMixin, modes_proc.PgModesMixin]
    assert len(mixins) == 9
    for mx, ns in zip(mixins, ["jjp", "spk", "pb", "bof", "apm", "dpm", "s1m", "cgm", "pgm"]):
        assert getattr(getattr(mx, ns + "_notes_save"), "__pad_rpc__", False), ns
    # PAD-2036 had parted pb_duplicate from its @rpc: the Duplicate button reached nothing
    assert getattr(modes_pb.PbModesMixin.pb_duplicate, "__pad_rpc__", False)


@pytest.fixture
def preview_on(monkeypatch):
    from pinball_decryptor.core import preview
    monkeypatch.setattr(preview, "enabled", lambda feature: feature == "modes")


def test_jjp_modes_tab_shows_and_saves_the_open_modes_notes(tmp_path, preview_on, monkeypatch):
    from pinball_decryptor.plugins.jjp import custom_modes as CM
    from tests.test_webui_modes_jjp import select_card
    from tests.test_pad1384_jjp_code_modes import _fake_code
    _fake_code(tmp_path, monkeypatch)
    with web_app(tmp_path, mfr="jjp") as w:
        w.call("ui.select_tab", "modes")
        select_card(w, "Wonka-v03.03")
        fn = w.call("modes.jjp_new", "Note Rush", "form")
        assert w.state("modes")["jjp"]["notes"] == ""
        res = w.call("modes.jjp_notes_save", WORDS, fn)
        assert res["ok"] and w.state("modes")["jjp"]["notes"] == WORDS
        path = MN.notes_path(CM.title_dir("Wonka-v03.03"), fn)
        assert open(path, encoding="utf-8").read() == WORDS
        assert w.call("modes.jjp_notes_save", "other", "9_other.mode")["ok"] is False   # not open: left alone
        assert open(path, encoding="utf-8").read() == WORDS


def test_stern_modes_tab_saves_the_open_modes_notes(tmp_path, preview_on):
    from tests.test_app_run_logic_modes import _project
    project = tmp_path / "proj"
    project.mkdir()
    slug, _ = MP.new_mode(str(project), "Rush")
    with web_app(tmp_path, mfr="stern") as w:
        _project(w, project)
        w.call("modes.select", slug)
        w.drain()
        assert (w.state("modes").get("notes") or {}).get("slug") == slug
        res = w.call("modes.notes_save", WORDS, slug)
        assert res["ok"] and w.state("modes")["notes"] == {"slug": slug, "text": WORDS}
        assert MN.read_notes(MN.notes_path(MP.mode_folder(str(project), slug))) == WORDS
        assert w.call("modes.notes_save", "other", "not_open")["ok"] is False


# ---------------------------------------------------------------- the pages
def test_every_modes_tab_strip_ends_with_notes():
    stern = (JS / "modes.js").read_text(encoding="utf-8")
    assert '["scoring", "Scoring"], ["notes", "Notes"]]' in stern                  # a form mode
    assert '["notes", "Notes", NOTES_TIP, SternNotes]]' in stern                    # a blocks mode
    assert '["notes", "Notes", NOTES_TIP]].map' in stern                            # a C mode
    assert 'page !== "mode" && page !== "notes"' in stern                           # not hidden on a mini-wizard
    jjp = (JS / "modes_jjp.js").read_text(encoding="utf-8")
    assert "form: [SETTINGS, NOTES]" in jjp and "SETTINGS, NOTES]," in jjp and "NOTES];" in jjp
    assert 'call(R("notes_save")' in jjp
    assert 'call("vmodes.notes_save"' in (JS / "vmodes.js").read_text(encoding="utf-8")


# ---------------------------------------------------------------- the Tab key in the box
@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_tab_indents_in_the_box_and_esc_tab_leaves_it(tmp_path):
    (tmp_path / "tabkey.mjs").write_text((JS.parent / "core" / "tabkey.js").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "run.mjs").write_text(r'''
import { tabKey } from "./tabkey.mjs";
const box = (value, a, b) => ({ value, selectionStart: a, selectionEnd: b, inputs: 0, focus() {},
  setSelectionRange(x, y) { this.selectionStart = x; this.selectionEnd = y; },
  setRangeText(t, x, y) { this.value = this.value.slice(0, x) + t + this.value.slice(y);
    this.selectionStart = this.selectionEnd = x + t.length; },
  dispatchEvent() { this.inputs += 1; } });
const press = (el, key, o = {}, unit) => { let kept = false;
  tabKey({ key, currentTarget: el, preventDefault() { kept = true; }, ...o }, unit); return kept; };
const run = (v, a, b, o, unit) => { const el = box(v, a, b); const kept = press(el, "Tab", o, unit);
  return [el.value, el.selectionStart, el.selectionEnd, kept, el.inputs]; };
const S = { shiftKey: true };
const esc = box("ab", 1, 1); press(esc, "Escape"); const left = press(esc, "Tab"); const again = press(esc, "Tab");
const back = box("ab", 1, 1); press(back, "Escape"); press(back, "Shift", S); const backed = press(back, "Tab", S);
const typed = box("ab", 1, 1); press(typed, "Escape"); press(typed, "x"); const stays = press(typed, "Tab");
console.log(JSON.stringify({ caret: run("ab", 1, 1), lines: run("a\n\nb\nc", 0, 5), out: run("\ta\n    b", 0, 8, S),
  outCaret: run("x\n\tab", 4, 4, S), nothing: run("ab", 1, 1, S), code: run("a\nb", 0, 3, {}, "    "),
  blankTop: run("\n\ta", 0, 3, S), ctrl: run("ab", 1, 1, { ctrlKey: true }), left, again, backed, stays }));
''', encoding="utf-8")
    got = json.loads(subprocess.run(["node", str(tmp_path / "run.mjs")], capture_output=True, text=True, check=True).stdout)
    assert got["caret"] == ["a\tb", 2, 2, True, 1]
    assert got["lines"] == ["\ta\n\n\tb\nc", 0, 7, True, 1]              # c, only reached, and the blank line stay
    assert got["out"] == ["a\nb", 0, 3, True, 1]
    assert got["outCaret"] == ["x\nab", 3, 3, True, 1]
    assert got["nothing"] == ["ab", 1, 1, True, 0]                        # nothing to take off: the focus stays
    assert got["code"] == ["    a\n    b", 0, 11, True, 1]                # the code box: the lines are kept
    assert got["blankTop"] == ["\na", 0, 2, True, 1]
    assert got["ctrl"] == ["ab", 1, 1, False, 0]
    assert (got["left"], got["again"], got["backed"], got["stays"]) == (False, True, False, True)


def test_the_notes_and_code_boxes_use_the_tab_key():
    assert "onKeyDown=${(e) => tabKey(e)}" in (JS / "modes_notes.js").read_text(encoding="utf-8")
    assert "if (tabKey(e, TAB)) return;" in (JS / "modes_script.js").read_text(encoding="utf-8")


def test_tabs_are_kept_in_the_file(tmp_path):
    path = str(tmp_path / "notes.md")
    MN.save(path, "Shots\n\tLeft ramp\t5M")
    assert MN.read_notes(path) == "Shots\n\tLeft ramp\t5M"
