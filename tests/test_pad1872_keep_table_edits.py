"""PAD-1872: Patch again keeps what a player changed in a (PAD) table by hand.

Mike St P reworked his TMNT, Jaws, Deadpool and John Wick (PAD) tables
(wireform ramps, GI lights, models taken out, script tweaks); Patch again
re-patched the original download and threw that work away. vpxmerge merges
the player's table with a fresh patch, object by object and line by line."""
import json
import os
import struct
import sys

import pytest

VPX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "tools", "spike2_emu", "vpx")
sys.path.insert(0, VPX)

vpxmerge = pytest.importorskip("vpxmerge")
vpxfile = pytest.importorskip("vpxfile")


def _rec(tag, payload):
    return struct.pack("<I", 4 + len(payload)) + tag.encode() + payload


def _item(name, kind=7, x=1.0, colour=0, extra=b"", points=()):
    """A GameItem stream: type, NAME, VCEN, COLR, drag points, ENDB."""
    body = _rec("VCEN", struct.pack("<ff", x, 2.0)) + _rec("NAME", vpxfile.wide(name)) \
        + _rec("COLR", struct.pack("<i", colour)) + extra
    for px, py in points:
        body += _rec("DPNT", b"") + _rec("VCEN", struct.pack("<ff", px, py)) + _rec("ENDB", b"")
    return struct.pack("<i", kind) + body + _rec("ENDB", b"")


# ------------------------------------------------------------- script ----

BASE = "Sub A\r\n  x = 1\r\nEnd Sub\r\nSub B\r\n  y = 2\r\nEnd Sub\r\nSub C\r\n  z = 3\r\nEnd Sub\r\n"


def test_script_keeps_both_sides_changes():
    theirs = BASE.replace("x = 1", "x = 10")                     # the player's tweak
    ours = BASE.replace("z = 3", "z = 3 : PadFix")               # the patch's new fix
    text, clashes = vpxmerge.merge_text(BASE, theirs, ours)
    assert "x = 10" in text and "PadFix" in text and clashes == []
    assert text.count("\r\n") == BASE.count("\r\n")


def test_script_clash_takes_pads_lines():
    theirs = BASE.replace("y = 2", "y = 20")
    ours = BASE.replace("y = 2", "y = 2 : PadFix")
    text, clashes = vpxmerge.merge_text(BASE, theirs, ours)
    assert "PadFix" in text and "y = 20" not in text and clashes == [5]


def test_script_same_change_on_both_sides_is_no_clash():
    both = BASE.replace("y = 2", "y = 3")
    assert vpxmerge.merge_text(BASE, both, both) == (both, [])


def test_script_insertions_at_one_place():
    theirs = BASE.replace("Sub C\r\n", "' mine\r\nSub C\r\n")
    ours = BASE + "Sub D\r\nEnd Sub\r\n"
    text, clashes = vpxmerge.merge_text(BASE, theirs, ours)
    assert "' mine" in text and text.endswith("Sub D\r\nEnd Sub\r\n") and clashes == []


# ------------------------------------------------------------- objects ---

def test_object_the_patch_leaves_alone_is_the_players():
    o = _item("gi1")
    e = _item("gi1", colour=5)
    assert vpxmerge.merge_item(o, e, o) == (e, "theirs", [])


def test_object_the_player_left_alone_is_the_patchs():
    o, n = _item("gi1"), _item("gi1", colour=9)
    assert vpxmerge.merge_item(o, o, n) == (n, "ours", [])


def test_object_both_changed_takes_the_patchs_fields_only():
    o = _item("gi1", x=1.0, colour=0)
    n = _item("gi1", x=1.0, colour=9)                 # the patch recolours it
    e = _item("gi1", x=50.0, colour=0)                # the player moved it
    got, how, kept = vpxmerge.merge_item(o, e, n)
    assert how == "fields" and kept == []
    assert got == _item("gi1", x=50.0, colour=9)


def test_a_field_both_changed_keeps_the_players_value():
    """Mike's JAWS GI: PAD rounds the outline, he moved and reshaped it after."""
    o = _item("gi4", colour=0, points=[(0, 0), (1, 1)])
    n = _item("gi4", colour=0, points=[(5, 5), (6, 6)])
    e = _item("gi4", colour=3, points=[(9, 9), (8, 8)])
    got, how, kept = vpxmerge.merge_item(o, e, n)
    assert how == "fields" and got == e and {k[0] for k in kept} == {"DPNT"}


def test_object_given_new_records_by_the_patch_is_the_patchs():
    o = _item("t1", kind=6)
    n = _item("t1", kind=6, extra=_rec("TMON", struct.pack("<i", 1)))
    e = _item("t1", kind=6, x=7.0)
    assert vpxmerge.merge_item(o, e, n) == (n, "replaced", [])


# ------------------------------------------------------------- tables ----

def _table(path, items, script, sounds=(), images=()):
    pythoncom = pytest.importorskip("pythoncom")
    from win32com import storagecon as sc
    pytest.importorskip("Crypto.Hash.MD2")
    code = script.encode("utf-8")
    gd = _rec("NAME", vpxfile.wide("Table1")) \
        + struct.pack("<I", 4) + b"CODE" + struct.pack("<I", len(code)) + code \
        + _rec("SEDT", struct.pack("<i", len(items))) + _rec("ENDB", b"")
    mode = sc.STGM_CREATE | sc.STGM_READWRITE | sc.STGM_SHARE_EXCLUSIVE
    root = pythoncom.StgCreateDocfile(str(path), mode, 0)
    stg = root.CreateStorage("GameStg", mode, 0, 0)
    streams = [("Version", struct.pack("<i", 1080)), ("GameData", gd), ("MAC", bytes(16))] \
        + [("GameItem%d" % i, d) for i, d in enumerate(items)] \
        + [("Sound%d" % i, d) for i, d in enumerate(sounds)] \
        + [("Image%d" % i, d) for i, d in enumerate(images)]
    for name, data in streams:
        stm = stg.CreateStream(name, mode, 0, 0)
        stm.Write(data)
        stm.Commit(0)
    stg.Commit(0)
    root.Commit(0)
    del stm, stg, root
    t = vpxfile.VpxTable(str(path))
    mac = t.digest()
    t.ole.close()
    vpxfile.write_patched(str(path), str(path) + ".s", streams={"MAC": mac})
    os.replace(str(path) + ".s", str(path))


def _snd(name, data):
    s = lambda b: struct.pack("<i", len(b)) + b            # noqa: E731
    return s(name.encode()) + s(b"C:/" + name.encode() + b".wav") + s(name.lower().encode()) \
        + s(data) + bytes([0]) + struct.pack("<4i", -37, 0, 0, -37)


def _names(path):
    t = vpxfile.VpxTable(str(path))
    try:
        return [t.item_info(d)[1] for d in t.items], t
    finally:
        t.ole.close()


@pytest.fixture
def three(tmp_path):
    """The download, the player's edited (PAD) table and a fresh patch."""
    if sys.platform != "win32":
        pytest.skip("writes through Windows structured storage")
    o, e, n = (tmp_path / "orig.vpx", tmp_path / "t (PAD).vpx", tmp_path / "fresh.vpx")
    script_o = BASE
    script_old_patch = BASE.replace("End Sub\r\nSub B", "  PadOld\r\nEnd Sub\r\nSub B")
    script_n = script_old_patch.replace("z = 3", "z = 3 : PadNew")
    script_e = script_old_patch.replace("y = 2", "y = 22")
    snd_o, snd_quiet = _snd("music", b"loud" * 10), _snd("music", b"\0" * 40)
    _table(o, [_item("Ramp1"), _item("GI1"), _item("Spinner1"), _item("Sw1", kind=6)], script_o,
           sounds=[_snd("fx", b"x" * 8), snd_o], images=[b"img0"])
    # the player: GI1 recoloured, Spinner1 taken out, a light of their own, an image swapped
    _table(e, [_item("Ramp1"), _item("GI1", colour=7), _item("Sw1", kind=6),
               _item("PadBulb"), _item("GI_Rear1")], script_e,
           sounds=[_snd("fx", b"x" * 8), snd_o], images=[b"mine"])
    # the patch now: Sw1 gets a new colour, its own bulb, a new bulb, music quietened
    _table(n, [_item("Ramp1"), _item("GI1"), _item("Spinner1"), _item("Sw1", kind=6, colour=4),
               _item("PadBulb", x=3.0), _item("PadNewBulb")], script_n,
           sounds=[_snd("fx", b"x" * 8), snd_quiet], images=[b"img0"])
    return o, e, n, script_old_patch, snd_quiet


def test_merged_table_keeps_the_players_work_and_pads_fixes(three, tmp_path):
    o, e, n, base, snd_quiet = three
    p = vpxmerge.plan(str(o), str(e), str(n), base_script=base)
    out = tmp_path / "out.vpx"
    t = vpxmerge.write(str(e), str(out), p)
    try:
        assert t.verify()
        names = [t.item_info(d)[1] for d in t.items]
        script = t.script()
        assert names == ["Ramp1", "GI1", "Sw1", "PadBulb", "GI_Rear1", "PadNewBulb"]
        assert t.items[1] == _item("GI1", colour=7)               # the player's colour
        assert t.items[2] == _item("Sw1", kind=6, colour=4)       # the patch's fix
        assert t.items[3] == _item("PadBulb", x=3.0)              # PAD's own, renewed
        assert "y = 22" in script and "PadNew" in script and "PadOld" in script
        assert t.ole.openstream("GameStg/Sound1").read() == snd_quiet
        assert t.ole.openstream("GameStg/Image0").read() == b"mine"
        assert struct.unpack("<i", t.gamedata_field("SEDT"))[0] == 6
    finally:
        t.ole.close()
    said = "\n".join(vpxmerge.report(p))
    assert "1 object(s) added: gi_rear1" in said and "taken out: spinner1" in said
    assert "1 change(s) to the script" in said and "images" in said


def test_a_removed_object_the_new_script_needs_comes_back(three, tmp_path):
    o, e, n, base, _ = three
    # the fresh patch's script now drives Spinner1, which the old one never named
    t = vpxfile.VpxTable(str(n))
    script = t.script() + "Sub X : Spinner1.Enabled = 1 : End Sub\r\n"
    t.ole.close()
    n2 = tmp_path / "fresh2.vpx"
    vpxfile.write_patched(str(n), str(n2), script=script)
    p = vpxmerge.plan(str(o), str(e), str(n2), base_script=base)
    assert "spinner1" in p["back"]
    assert "Spinner1" in [vpxfile.VpxTable.item_info(d)[1] for d in p["items"]]


def test_an_untouched_table_merges_to_nothing(three, tmp_path):
    o, e, n, base, _ = three
    p = vpxmerge.plan(str(o), str(n), str(n), base_script=vpxfile.VpxTable(str(n)).script())
    assert p["edits"] == []


def test_patch_again_backs_up_and_merges(three, tmp_path, monkeypatch):
    padvpx = pytest.importorskip("padvpx")
    o, e, n, base, _ = three
    tables = tmp_path / "tables"
    work = tmp_path / "work"
    tables.mkdir()
    work.mkdir()
    out = tables / "t (PAD).vpx"
    os.replace(str(e), str(out))
    (tables / "t (PAD).script.vbs").write_bytes(base.encode("utf-8"))
    fresh = work / "t (PAD).vpx"
    os.replace(str(n), str(fresh))
    (work / "t (PAD).script.vbs").write_text("fresh script", encoding="utf-8")
    padvpx.keep_edits(str(o), str(out), str(fresh), str(work))
    backup = tables / padvpx.BACKUPS / "t (PAD).vpx"
    assert backup.is_file()
    names, _ = _names(out)
    assert "GI_Rear1" in names and "PadNewBulb" in names
    # the script beside it is the patch's own: the next merge's base
    assert (tables / "t (PAD).script.vbs").read_text(encoding="utf-8") == "fresh script"


def test_patch_again_on_an_untouched_table_just_replaces_it(three, tmp_path):
    padvpx = pytest.importorskip("padvpx")
    o, e, n, base, _ = three
    tables, work = tmp_path / "tables", tmp_path / "work"
    tables.mkdir()
    work.mkdir()
    out, fresh = tables / "t (PAD).vpx", work / "t (PAD).vpx"
    import shutil
    shutil.copyfile(str(n), str(out))
    os.replace(str(n), str(fresh))
    padvpx.keep_edits(str(o), str(out), str(fresh), str(work))
    assert not (tables / padvpx.BACKUPS).exists()
    assert not fresh.exists() and out.is_file()


def test_same_download_reads_the_patch_record(three, tmp_path):
    padvpx = pytest.importorskip("padvpx")
    o, e, n, _, _ = three
    rec = str(e)[:-4] + ".patch.json"
    with open(rec, "w", encoding="utf-8") as f:
        json.dump({"source": str(o)}, f)
    assert padvpx.same_download(str(e), str(o))
    with open(rec, "w", encoding="utf-8") as f:
        json.dump({"source": str(tmp_path / "newer version.vpx")}, f)
    assert not padvpx.same_download(str(e), str(o))
    # no record (patched before PAD-939): most of the download's objects say so
    assert padvpx.same_download(str(n), str(o))
    other = tmp_path / "other.vpx"
    _table(other, [_item("Wall%d" % i) for i in range(4)], BASE)
    assert not padvpx.same_download(str(other), str(o))


# ----------------------------------- PAD-1868: an older patch's own work ----
# Mike's TMNT: Patch again kept the LE glider (PadGlider, objects an older
# patch added that the new one no longer does) and, on an old copy put back,
# the turtle sign as that older patch had it, all as if they were his edits.

@pytest.fixture
def older(tmp_path):
    if sys.platform != "win32":
        pytest.skip("writes through Windows structured storage")
    o, e, n = (tmp_path / "orig.vpx", tmp_path / "t (PAD).vpx", tmp_path / "fresh.vpx")
    old_script = BASE + "' PAD: the glider steers\r\nSub PadGliderLeft(e) : End Sub\r\n"
    new_script = BASE + "' PAD: each turtle's square lights\r\n"
    _table(o, [_item("Ramp1"), _item("Flash7")], BASE)
    # an older patch: the glider, a turtle bulb, Flash7 recoloured; the player's own light
    _table(e, [_item("Ramp1"), _item("Flash7", colour=5), _item("PadGlider"),
               _item("PadGliderTimer", kind=3), _item("PadTurtleLeo"), _item("MyGI")], old_script)
    # the patch now: no glider, no turtle bulb, Flash7 recoloured its new way
    _table(n, [_item("Ramp1"), _item("Flash7", colour=9)], new_script)
    return o, e, n, old_script, new_script


def _keys(p):
    return [vpxfile.VpxTable.item_info(d)[1] for d in p["items"]]


def test_an_older_patchs_pad_objects_go_without_a_record(older):
    o, e, n, old_script, _ = older
    p = vpxmerge.plan(str(o), str(e), str(n), base_script=old_script)
    assert _keys(p) == ["Ramp1", "Flash7", "MyGI"]
    assert sorted(p["dropped"]) == ["padglider", "padglidertimer", "padturtleleo"]
    said = "\n".join(vpxmerge.report(p))
    assert "took out padglider, padglidertimer, padturtleleo: an older PAD patch added them" in said
    assert "1 object(s) added: mygi" in said


def test_the_patch_record_says_which_objects_were_pads(older):
    o, e, n, old_script, _ = older
    t = vpxfile.VpxTable(str(e))
    made = {k: vpxmerge.fingerprint(d) for k, (_, d) in vpxmerge._named(t.items).items()
            if k != "mygi" and k != "padturtleleo"}
    t.ole.close()
    p = vpxmerge.plan(str(o), str(e), str(n), base_script=old_script, base_items=made)
    # listed: dropped; a Pad-named object the record lacks is the player's
    assert _keys(p) == ["Ramp1", "Flash7", "PadTurtleLeo", "MyGI"]
    # Flash7 as the last patch wrote it: the new patch's, not kept as an edit
    assert p["items"][1] == _item("Flash7", colour=9)
    assert p["ours_kept"] == []


def test_an_old_copys_script_takes_pads_new_one_whole(older, tmp_path):
    o, e, n, _, new_script = older
    # the script beside the table is a newer patch's than the table's own
    p = vpxmerge.plan(str(o), str(e), str(n), base_script=new_script)
    assert p["script"] == vpxfile.VpxTable(str(n)).script()
    assert "came from an older PAD patch" in p["no_base"]
    # and without the stale-script check the old glider lines would have won
    t = vpxfile.VpxTable(str(e))
    assert "PadGliderLeft" in t.script()
    t.ole.close()
    assert "PadGliderLeft" not in p["script"]


def test_patch_again_reads_the_record_the_last_patch_wrote(older, tmp_path):
    padvpx = pytest.importorskip("padvpx")
    o, e, n, old_script, _ = older
    tables, work = tmp_path / "tables", tmp_path / "work"
    tables.mkdir()
    work.mkdir()
    out, fresh = tables / "t (PAD).vpx", work / "t (PAD).vpx"
    os.replace(str(e), str(out))
    (tables / "t (PAD).script.vbs").write_bytes(old_script.encode("utf-8"))
    made = vpxmerge.fingerprints(str(out))
    del made["mygi"]
    padvpx.remember_patch(str(out), str(o), "TMNT", made)
    assert json.load(open(padvpx.patch_record_path(str(out)), encoding="utf-8"))["items"] == made
    os.replace(str(n), str(fresh))
    padvpx.keep_edits(str(o), str(out), str(fresh), str(work))
    names, t = _names(out)
    assert names == ["Ramp1", "Flash7", "MyGI"]
    t = vpxfile.VpxTable(str(out))
    assert t.items[1] == _item("Flash7", colour=9)
    t.ole.close()
