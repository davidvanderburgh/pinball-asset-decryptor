"""PAD-1721: a multi-boot build refused by the same-version gate asks 'Build anyway?' in the
app, and a first-release package whose game ELF record reads 0.01 keeps its package version.

papabong paired King Kong LE 1.01.0 with a mod built on 1.00.0.  The tool read the mod as
'0.01.0' (Stern's placeholder record on Kong 1.00, as on D&D 1.00) and refused the card; the
Multi-boot tab printed the refusal and offered no way on, though the tool has an override.
"""

import os
import sys

import pytest

from pinball_decryptor.webui import multiboot_core as mt
from pinball_decryptor.webui.multiboot_core import ImageRow, MultibootForm

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "tools", "spike2_emu"))
import mkmulticard as mk  # noqa: E402

A, B = "/x/king_kong_le-1_01_0.raw", "/x/kong_1933.raw"


def _ident(major, minor):
    return {"version": "%d.%02d" % (major, minor), "raw": (major << 8) | minor}


# ------------------------------------------------------------------ the tool's reading

def test_a_first_release_placeholder_record_keeps_the_package_version():
    """King Kong LE 1.00.0's game ELF says 0.01: the package name stands, with a note."""
    ver, src, notes = mk.pick_version("1.00.0", None, _ident(0, 1))
    assert (ver, src) == ("1.00.0", "spk index")
    assert any("0.01" in n and "older than the package name 1.00.0" in n for n in notes), notes
    # the header agreeing with the name changes nothing
    assert mk.pick_version("1.00.0", "1.00.0", _ident(0, 1))[:2] == ("1.00.0", "spk index")


def test_a_newer_record_still_wins_pad697():
    """The PAD-697 case is untouched: a card updated on the machine reads as what it runs."""
    assert mk.pick_version("1.08.0", None, _ident(1, 16))[:2] == ("1.16.0", "game ELF")


def test_papabongs_pair_is_refused_as_1_01_against_1_00():
    """The refusal names the version the mod is really built on, and the override."""
    recs = []
    for i, (sidx, elf) in enumerate((("1.01.0", _ident(1, 1)), ("1.00.0", _ident(0, 1)))):
        v, src, notes = mk.pick_version(sidx, None, elf)
        recs.append({"index": i, "device": "/dev/mmcblk0p%d" % (2 + 5 * i), "title": "king_kong_le",
                     "version": v, "version_source": src, "node_fw": [], "node_fw_version": None,
                     "node_fw_digest": None, "notes": notes})
    with pytest.raises(mk.Refused) as e:
        mk.check_versions(recs)
    assert "(1.01.0, 1.00.0)" in str(e.value) and "0.01" not in str(e.value).split("\n")[0]
    assert mt.version_refusal(str(e.value))
    assert mk.check_versions(recs, allow=True)["version_mismatch"]


# ------------------------------------------------------------------ the tab's question

def _panel(monkeypatch, tmp_path, form, answer):
    monkeypatch.setattr(mt, "validate_form", lambda f, **k: [])
    monkeypatch.setattr(mt, "rebuild_blockers", lambda f: [])
    asked = []

    def ask(title, message, **k):
        asked.append((title, message))
        return answer
    monkeypatch.setattr(mt.messagebox, "askyesno", ask)
    panel = mt.MultibootPanel.__new__(mt.MultibootPanel)
    panel._loaded_card = None
    panel.form = lambda: form
    panel.media_dir = lambda: str(tmp_path / "media")
    panel._update_edit_status = lambda: None
    panel._plan_step = None
    panel.run_cancelled = lambda: False
    said = []
    panel._ok = panel._error = panel._write = said.append
    runs = []

    def run(cmds, on_step=None, on_done=None):
        runs.append(([label for label, _ in cmds], list(mt.build_args(form)), on_done))
        return True
    panel._run_commands = run
    return panel, runs, said, asked


REFUSAL = ("[card] error: the images do not all run the same GAME CODE VERSION (1.01.0, 1.00.0): "
           "image 0 = 1.01.0, image 1 = 1.00.0.\n\n...\n\nIf you know all of that and want this "
           "card anyway, pass --allow-version-mismatch.\nbuild: exit 2\n")


@pytest.mark.parametrize("platform", ["stern", "jjp"])
def test_a_refused_build_asks_and_a_yes_builds_it_anyway(monkeypatch, tmp_path, platform):
    form = MultibootForm(images=[ImageRow(path=A, art="none"), ImageRow(path=B, art="none")],
                         sound_move="none", sound_confirm="none",
                         out=str(tmp_path / "multi.raw"), platform=platform)
    panel, runs, said, asked = _panel(monkeypatch, tmp_path, form, True)
    panel._build_card()
    assert "--allow-version-mismatch" not in runs[0][1]          # the gate gets its say first
    (tmp_path / "multi.raw").write_bytes(b"")                     # whatever the refused run left
    runs[0][2](2, "build", {"build": REFUSAL})
    assert len(asked) == 1 and asked[0][0] == "Build anyway?"
    assert "GAME CODE VERSION (1.01.0, 1.00.0)" in asked[0][1]
    assert "node boards" in asked[0][1]
    assert len(runs) == 2 and "--allow-version-mismatch" in runs[1][1]
    assert "--force" in runs[1][1]                               # no second overwrite question
    runs[1][2](0, None, {})
    assert any(s.startswith("Card built and verified") for s in said), said


def test_a_no_leaves_the_refusal_standing(monkeypatch, tmp_path):
    form = MultibootForm(images=[ImageRow(path=A, art="none"), ImageRow(path=B, art="none")],
                         sound_move="none", sound_confirm="none", out=str(tmp_path / "multi.raw"))
    panel, runs, said, asked = _panel(monkeypatch, tmp_path, form, False)
    panel._build_card()
    runs[0][2](2, "build", {"build": REFUSAL})
    assert len(asked) == 1 and len(runs) == 1
    assert any("GAME CODE VERSION" in s for s in said), said


def test_other_failures_and_an_overridden_run_never_ask(monkeypatch, tmp_path):
    form = MultibootForm(images=[ImageRow(path=A, art="none"), ImageRow(path=B, art="none")],
                         sound_move="none", sound_confirm="none", out=str(tmp_path / "multi.raw"))
    panel, runs, said, asked = _panel(monkeypatch, tmp_path, form, True)
    panel._build_card()
    runs[0][2](2, "build", {"build": "[card] error: the card does not fit\n"})
    assert asked == [] and len(runs) == 1
    # the build that already carries the override does not loop on a second refusal
    panel._build_card(allow_mismatch=True)
    runs[1][2](2, "build", {"build": REFUSAL})
    assert asked == [] and len(runs) == 2


def test_the_override_is_never_on_by_default():
    form = MultibootForm(images=[ImageRow(path=A), ImageRow(path=B)], out="/x/o.raw")
    assert "--allow-version-mismatch" not in mt.build_args(form)
    form.platform = "jjp"
    assert "--allow-version-mismatch" not in mt.build_args(form)
