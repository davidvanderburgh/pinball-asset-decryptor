"""PAD-1704: a done ticket's scratch is found under every name it takes
(scripts/ticket_scratch.py), and only a done ticket's, with no rig slot held
and nothing working in it, is ever removed."""
import importlib.util
import os

import pytest

_P = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                  "scripts", "ticket_scratch.py")
_spec = importlib.util.spec_from_file_location("ticket_scratch", _P)
ts = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ts)


@pytest.mark.parametrize("name, tid", [
    # the names the 2026-11-29 audit found that nothing removed
    ("pad1072", 1072), ("pad680", 680), ("pad-1657", 1657),
    ("pad1585bofsim", 1585), ("pad1660rig-xk2a", 1660), ("pad1677_card", 1677),
    # and the forms pad-triage's sweep already knew
    ("PAD-1686", 1686), ("PAD-1686_before", 1686), ("PAD-1652.removed", 1652),
    ("pad1244-hjhuyel5", 1244), ("pad_1234", 1234), ("PAD_1234_x", 1234),
])
def test_every_form_of_a_ticket_name_is_read(name, tid):
    assert ts.ticket_of(name) == tid
    assert ts.kind_of(name) == "ticket"


@pytest.mark.parametrize("name", [
    "pad_spooky", "pad_ap", "pad_bofmulti_cache", "pad_spkproc_decomp",
    "pad_dp", "pad_pbio", "pad_aaiw_x1", "pad_vmrun",
    # a random mkdtemp suffix after pad_ is not a ticket
    "pad_12abcdef", "pad-9x", "pad_3", "padding", "pad",
])
def test_names_without_a_ticket_number_are_not_read_as_one(name):
    assert ts.ticket_of(name) is None


def test_shared_caches_and_rule_breakers_are_told_apart():
    assert ts.kind_of("pad_spooky") == "shared"
    assert ts.kind_of("pad_bofmulti_cache") == "shared"
    assert ts.kind_of("pad_pb") == "shared"
    assert ts.kind_of("pad_dp_x") == "shared"        # an emulator's variant
    assert ts.kind_of("dpsim2") == "unnumbered"
    assert ts.kind_of("pad_proofs") == "unnumbered"


def _e(where, path, held=False, size=10):
    return (where, path, size, held, path.replace("\\", "/").rsplit("/", 1)[-1])


def test_only_a_done_ticket_free_of_rigs_and_processes_goes():
    entries = [_e("Ubuntu", "/var/tmp/pad1585bofsim"),           # CLOSED
               _e(r"C:\tmp", r"C:\tmp\pad1072"),                  # RELEASED
               _e("PAD-Runtime", "/var/tmp/pad1677_card"),        # WORKING
               _e("PAD-Runtime", "/var/tmp/pad1700_x"),           # CLOSED, rig held
               _e("Ubuntu", "/tmp/pad1690", held=True),           # CLOSED, in use
               _e("Ubuntu", "/var/tmp/pad99999"),                 # unknown
               _e("Ubuntu", "/var/tmp/pad_spooky"),
               _e(r"C:\tmp", r"C:\tmp\pad_proofs")]
    st = {1585: "CLOSED", 1072: "RELEASED", 1677: "WORKING", 1700: "CLOSED",
          1690: "CLOSED", 99999: None}
    rows = {r["path"]: r for r in ts.plan(entries, st, held={1700})}
    assert [p for p, r in rows.items() if r["go"]] == [
        "/var/tmp/pad1585bofsim", r"C:\tmp\pad1072"]
    assert rows["/var/tmp/pad1677_card"]["why"] == "PAD-1677 is WORKING"
    assert "rig slot" in rows["/var/tmp/pad1700_x"]["why"]
    assert "process" in rows["/tmp/pad1690"]["why"]
    assert "does not know" in rows["/var/tmp/pad99999"]["why"]
    assert rows["/var/tmp/pad_spooky"]["kind"] == "shared"
    assert rows[r"C:\tmp\pad_proofs"]["why"] == "no ticket number in the name"
    # --ticket narrows it to one
    rows = ts.plan(entries, st, held=set(), only=1072)
    assert [r["path"] for r in rows if r["go"]] == [r"C:\tmp\pad1072"]


def test_the_windows_places_are_on_c_only(monkeypatch):
    monkeypatch.setenv("TEMP", r"D:\Temp")
    assert ts.windows_roots() == [r"C:\tmp"]
    row = dict(where=r"D:\x", path=r"D:\x\pad1072", go=True)
    assert ts.remove(row) is False


def test_old_proof_installs_go_unless_their_slot_is_busy():
    entries = [("PAD-Runtime", "/var/tmp/pad_spooky/nv1/bj/game/pad", 5, False,
                "pad", "proof"),
               ("PAD-Runtime", "/var/tmp/pad_spooky/nv2/ed/game/pad", 5, True,
                "pad", "proof")]
    rows = {r["path"]: r for r in ts.plan(entries, {}, held=set())}
    assert rows["/var/tmp/pad_spooky/nv1/bj/game/pad"]["go"]
    assert not rows["/var/tmp/pad_spooky/nv2/ed/game/pad"]["go"]
    # --ticket asks for one ticket's scratch only
    assert not any(r["go"] for r in ts.plan(entries, {}, held=set(), only=1))


def test_removing_a_ticket_folder_leaves_pad_triages_marker(tmp_path,
                                                            monkeypatch):
    # windows-only paths are refused off C:, so fake the drive check
    d = tmp_path / "PAD-1686"
    (d / "x").mkdir(parents=True)
    monkeypatch.setattr(ts.os.path, "splitdrive", lambda q: ("C:", q))
    row = dict(where="C:\\tmp", path=str(d), size=2 * 10 ** 9, go=True,
               ticket=1686, name="PAD-1686")
    assert ts.remove(row) is True
    assert not d.exists()
    mk = tmp_path / "PAD-1686.removed"
    assert "PAD-1686" in mk.read_text(encoding="utf-8")


def test_the_markers_themselves_are_never_listed(tmp_path, monkeypatch):
    (tmp_path / "PAD-1652.removed").write_text("x")
    (tmp_path / "pad1072").mkdir()
    monkeypatch.setattr(ts, "windows_roots", lambda: [str(tmp_path)])
    names = [e[4] for e in ts.scan_windows()]
    assert "PAD-1652.removed" not in names
