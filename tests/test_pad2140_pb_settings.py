"""PAD-2140: Pinball Brothers factory defaults (plugins/pb/settings.py)."""

import os
import struct

import pytest

from pinball_decryptor.core import default_settings as DS
from pinball_decryptor.core.registry import get_manufacturer
from pinball_decryptor.plugins.pb import settings as S
from pinball_decryptor.plugins.pb.pipeline import WritePipeline

CODE_VA, RO_VA, DATA_VA = 0x401000, 0x440000, 0x4a0000
CODE_FO, RO_FO, DATA_FO = 0x1000, 0x2000, 0x4000


def _elf():
    """A tiny pinprog: a code segment with ON/OFF, YES/NO and number
    printers, rodata captions + value blocks, a standard and a pricing
    table, the default high scores, and a read-only decoy table."""
    raw = bytearray(0x6000)
    raw[:4] = b"\x7fELF"
    raw[4] = 2
    struct.pack_into("<Q", raw, 0x20, 0x40)
    struct.pack_into("<H", raw, 0x38, 3)
    segs = [(CODE_FO, CODE_VA, 0x1000, 0x1000, 5),
            (RO_FO, RO_VA, 0x2000, 0x2000, 4),
            (DATA_FO, DATA_VA, 0x2000, 0x3000, 6)]
    for i, (off, va, fs, ms, fl) in enumerate(segs):
        struct.pack_into("<IIQQQQQQ", raw, 0x40 + i * 56,
                         1, fl, off, va, va, fs, ms, 0x1000)
    ro = [0]

    def rostr(b):
        o = RO_FO + 0x800 + ro[0]
        raw[o:o + len(b) + 1] = b + b"\0"
        ro[0] += len(b) + 8
        return RO_VA + o - RO_FO
    on, off_, yes, no = (rostr(b"ON"), rostr(b"OFF"), rostr(b"YES"),
                         rostr(b"NO"))
    # printers: a mov imm32 of each word's address
    renders = {}
    for k, (a, b) in enumerate((("onoff", (on, off_)), ("yesno", (yes, no)),
                                ("num", (0, 0)))):
        o = CODE_FO + 0x100 * k
        raw[o] = 0xbf
        struct.pack_into("<I", raw, o + 1, b[0])
        raw[o + 5] = 0xbe
        struct.pack_into("<I", raw, o + 6, b[1])
        renders[a] = CODE_VA + 0x100 * k
    vals = [0]

    def valblock(lo, hi, step, render):
        o = RO_FO + 0x1000 + vals[0]
        raw[o:o + 3] = bytes((lo, hi, step))
        struct.pack_into("<Q", raw, o + 8, renders[render])
        vals[0] += 16
        return RO_VA + o - RO_FO
    nv = [DATA_VA + 0x1800]

    def table(fo, rows, nv_va=None):
        for name, dflt, lo, hi, step, rnd in rows:
            v = valblock(lo, hi, step, rnd)
            n = nv_va if nv_va is not None else nv[0]
            nv[0] += 1
            struct.pack_into("<QQB7xQ", raw, fo, rostr(name), v, dflt, n)
            fo += 32
    table(DATA_FO, [(b"BALLS/GAME", 3, 1, 10, 1, "num"),
                    (b"MAX PLAYERS", 4, 1, 4, 1, "num"),
                    (b"LANGUAGE", 0, 0, 5, 1, "num"),
                    (b"NOT USED", 0, 0, 1, 1, "onoff"),
                    (b"SHAKER", 1, 0, 1, 1, "onoff")])
    table(DATA_FO + 0x200, [(b"FREE PLAY", 1, 0, 1, 1, "yesno"),
                            (b"PRICING TYPE", 0, 0, 9, 1, "num"),
                            (b"MAXIMUM CREDITS", 10, 1, 99, 1, "num")])
    # decoy: live value pointer in read-only data, so not a table
    table(DATA_FO + 0x400, [(b"BOGUS ONE", 1, 0, 1, 1, "num"),
                            (b"BOGUS TWO", 1, 0, 1, 1, "num"),
                            (b"BOGUS THREE", 1, 0, 1, 1, "num")],
          nv_va=RO_VA + 0x10)
    o = DATA_FO + 0x700
    raw[o:o + 16] = b"F MB MR TJ DP B\0"
    raw[o + 16:o + 41] = b"".join(bytes.fromhex("%010d" % (n * 10 ** 7))
                                  for n in (10, 9, 8, 7, 6))
    return bytes(raw)


def _rows(raw):
    return {r["name"]: r for r, _o in S.adjustments(raw)}


def test_rows_from_shape():
    rows = _rows(_elf())
    assert list(rows) == ["Standard/BALLS/GAME", "Standard/MAX PLAYERS",
                          "Standard/SHAKER", "Pricing/FREE PLAY",
                          "Pricing/MAXIMUM CREDITS"]
    bg = rows["Standard/BALLS/GAME"]
    assert (bg["kind"], bg["default"], bg["min"], bg["max"]) == \
        ("number", 3, 1, 10)
    assert rows["Pricing/FREE PLAY"]["labels"] == {0: "No", 1: "Yes"}
    assert rows["Standard/SHAKER"]["labels"] == {0: "Off", 1: "On"}


def test_locale_rows_left_out():
    names = {n.split("/", 1)[1] for n in _rows(_elf())}
    assert not names & S.LOCALE_ROWS


def test_high_score_slots(tmp_path):
    p = tmp_path / "pinprog"
    p.write_bytes(_elf())
    d = S.read(str(p))
    assert [s["label"] for s in d.slots] == ["HSTD/%d" % i
                                             for i in range(1, 6)]
    assert d.slots[0]["display"] == "Grand Champion"
    assert d.slots[0]["initials"] == "F M"
    assert d.slots[0]["score_text"] == "100,000,000"
    assert d.slots[4]["initials_max"] == 3


def test_patch_writes_default_and_initials():
    raw = _elf()
    new, n_set, n_hs = S.patch(
        raw, {"Pricing/FREE PLAY": 0, "Standard/BALLS/GAME": 50,
              "Standard/MAX PLAYERS": 4},
        {"HSTD/1": {"initials": "pa!d"}, "HSTD/2": {"initials": "x"}})
    assert len(new) == len(raw)
    assert (n_set, n_hs) == (2, 2)
    rows = _rows(new)
    assert rows["Pricing/FREE PLAY"]["default"] == 0
    assert rows["Standard/BALLS/GAME"]["default"] == 10     # clamped
    assert [i for i, _s in S.high_scores(new)[1][:2]] == ["PAD", "X  "]


def _project(tmp_path, raw):
    prog = tmp_path / "proj" / "game" / "queen" / "pinprog"
    prog.parent.mkdir(parents=True)
    prog.write_bytes(raw)
    return str(tmp_path / "proj")


def test_bake_project_folder(tmp_path):
    proj = _project(tmp_path, _elf())
    logs = []
    n, files = S.bake(proj, {"Pricing/FREE PLAY": 0}, {},
                      lambda m, *_: logs.append(m))
    assert n == 1 and list(files) == ["game/queen/pinprog"]
    assert _rows(files["game/queen/pinprog"])["Pricing/FREE PLAY"][
        "default"] == 0
    assert S.bake(proj, {"Pricing/FREE PLAY": 1}, {}) == (0, {})


def test_bake_starts_from_text_patched_copy(tmp_path):
    proj = _project(tmp_path, _elf())
    text = bytearray(_elf())
    text[-1] = 0x55                       # stands in for a Text-tab edit
    alt = tmp_path / "textcopy"
    alt.write_bytes(bytes(text))
    _n, files = S.bake(proj, {"Pricing/FREE PLAY": 0}, {},
                       programs={"game/queen/pinprog": str(alt)})
    assert files["game/queen/pinprog"][-1] == 0x55


def test_iso_is_refused_plainly(tmp_path):
    p = tmp_path / "x.iso"
    p.write_bytes(b"")
    with pytest.raises(ValueError, match="Extract it first"):
        S.read(str(p))


def test_pipeline_hook_adds_baked_program(tmp_path):
    proj = _project(tmp_path, _elf())
    wp = WritePipeline("x.upd", proj, str(tmp_path / "out.upd"),
                       lambda *a, **k: None, lambda *a: None,
                       lambda *a: None, lambda *a: None)
    assert wp._with_text({}) == {}
    wp.default_settings = {"settings": {"Pricing/FREE PLAY": 0},
                           "high_scores": {"HSTD/1": {"initials": "ABC"}}}
    try:
        out = wp._with_text({})
        with open(out["game/queen/pinprog"], "rb") as f:
            new = f.read()
        assert _rows(new)["Pricing/FREE PLAY"]["default"] == 0
        assert S.high_scores(new)[1][0][0] == "ABC"
        # the project keeps the stock program
        with open(os.path.join(proj, "game", "queen", "pinprog"), "rb") as f:
            assert f.read() == _elf()
    finally:
        import shutil
        shutil.rmtree(getattr(wp, "_text_tmp", None) or "",
                      ignore_errors=True)


def test_registered():
    assert get_manufacturer("pb").capabilities.settings_editor
    assert DS.MODULES["pb"] == "..plugins.pb.settings"


REAL = {"queen": "C:/tmp/PAD-2140/pb/q/game/queen/pinprog",
        "alien": "C:/tmp/PAD-2140/pb/a/game/alien/pinprog"}


@pytest.mark.parametrize("title", sorted(REAL))
def test_real_program(title):
    if not os.path.isfile(REAL[title]):
        pytest.skip("no %s pinprog on this machine" % title)
    d = S.read(REAL[title])
    rows = {r["name"]: r for r in d.rows}
    fp, bg = rows["Pricing/FREE PLAY"], rows["Standard/BALLS/GAME"]
    assert (fp["default"], fp["labels"]) == (1, {0: "No", 1: "Yes"})
    assert (bg["default"], bg["min"], bg["max"]) == (3, 1, 10)
    assert len(d.slots) == 5
