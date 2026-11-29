"""PAD-1673: sharper art for Spike 3's 1920x1080 glass.

A picture may name a sharper sheet (``sharp``, document format 7): the same layout drawn 1 to 4 times larger. Only the
Spike 3 card's picture set carries it, each such picture marked with its texel scale (the set file's spare word, 16.16),
and the runtime samples the same boxes the engine and the app use from the larger texels; Spike 2's set stays plain.
"""
import os
import pathlib
import sys

import pytest
from PIL import Image

from pinball_decryptor.core.video_mode import art as A
from pinball_decryptor.core.video_mode import budgets as B
from pinball_decryptor.core.video_mode import document as D
from pinball_decryptor.core.video_mode import pack as P
from pinball_decryptor.plugins.stern import gfx_set as G
from pinball_decryptor.plugins.stern import video_mode_build as VMB

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
SLUG = "night_harbour"


def _project(tmp_path):
    import vm_demo_art
    md = tmp_path / "proj" / "modes" / SLUG
    md.mkdir(parents=True)
    vm_demo_art.make_mode(str(md))
    return tmp_path / "proj", md


def _with_sharp(md, pid, k=2):
    doc = D.load(str(md / "video_mode.json"))
    p = next(x for x in doc["assets"]["pictures"] if x["id"] == pid)
    plain = Image.open(A.picture_path(str(md), p))
    big = plain.resize((plain.width * k, plain.height * k), Image.NEAREST)
    src = md.parent / ("big_%s.png" % pid)
    big.save(src)
    got = A.set_sharp(str(md), doc, pid, str(src))
    (md / "video_mode.json").write_text(D.dumps(doc), encoding="utf-8")
    return doc, got, plain.size


def test_sharp_scale_takes_the_same_layout_larger_and_refuses_the_rest():
    assert A.sharp_scale((100, 50), (150, 75)) == 1.5
    assert A.sharp_scale((101, 51), (142, 72)) == pytest.approx(142 / 101)   # within a pixel
    for bad, why in (((100, 50), "no larger"), ((500, 250), "up to 4"), ((200, 120), "same shape"),
                     ((2100 * 2, 2100), "a side")):
        plain = (100, 50) if why != "a side" else (2100, 1050)
        with pytest.raises(A.ArtError) as e:
            A.sharp_scale(plain, bad)
        assert why in str(e.value), (bad, str(e.value))


def test_a_set_carries_a_pictures_texel_scale():
    pics = [("plain", Image.new("RGBA", (8, 4), (1, 2, 3, 255))), ("sharp", Image.new("RGBA", (12, 6), (4, 5, 6, 255)))]
    data = G.pack(pics, scales={"sharp": 1.5})
    got = {p["name"]: p for p in G.read(data)["pictures"]}
    assert got["plain"]["scale"] == 1.0 and got["sharp"]["scale"] == 1.5
    with pytest.raises(ValueError):
        G.pack(pics, scales={"sharp": 5})
    with pytest.raises(ValueError):                                   # Spike 2's side limit unless the set says
        G.pack([("big", Image.new("RGBA", (3000, 4)))])
    assert G.read(G.pack([("big", Image.new("RGBA", (3000, 4)))], max_side=4096))["pictures"][0]["w"] == 3000


def test_the_build_gives_spike3_the_sharper_set_and_spike2_the_plain_one(tmp_path):
    proj, md = _project(tmp_path)
    doc, k, plain = _with_sharp(md, "boat")
    assert k == 2 and doc["assets"]["pictures"][[p["id"] for p in doc["assets"]["pictures"]].index("boat")]["sharp"]
    assert D.load(str(md / "video_mode.json"))["format"] == D.FORMAT == 7
    VMB.refresh(str(proj))
    gen = md / VMB.GEN_DIR
    plain_set = G.read((gen / (SLUG + ".padgfx")).read_bytes())["pictures"]
    sharp_set = G.read((gen / (SLUG + VMB.SHARP_SUFFIX)).read_bytes())["pictures"]
    comp, _ = VMB.compile_for_machine(str(md), doc)
    i = comp.names["pictures"].index("boat")
    a = {p["name"]: p for p in plain_set}["a%d" % i]
    b = {p["name"]: p for p in sharp_set}["a%d" % i]
    assert (a["w"], a["h"], a["scale"]) == (plain[0], plain[1], 1.0)
    assert (b["w"], b["h"], b["scale"]) == (plain[0] * 2, plain[1] * 2, 2.0)
    others = [p for p in sharp_set if p["name"] != "a%d" % i]
    assert all(p["scale"] == 1.0 for p in others) and len(sharp_set) == len(plain_set)
    assert VMB.set_files(str(proj), SLUG) == [(SLUG + ".padgfx", str(gen / (SLUG + ".padgfx")))]
    assert VMB.set_files(str(proj), SLUG, "a64") == [(SLUG + ".padgfx", str(gen / (SLUG + VMB.SHARP_SUFFIX)))]
    # the engine's pack is the same with or without it: what plays does not change
    doc2 = D.load(str(md / "video_mode.json"))
    A.set_sharp(str(md), doc2, "boat", None)
    assert VMB.compile_for_machine(str(md), doc2)[0].pack == comp.pack
    assert "sharp" not in str(doc2["assets"]["pictures"])
    assert (md / "art" / "boat.sharp.png").exists()                     # kept for an undo


def test_spike3s_cost_counts_the_sharper_art(tmp_path):
    proj, md = _project(tmp_path)
    doc, _k, _ = _with_sharp(md, "boat")
    s2 = P.pack(str(md), doc, "spike2", fonts=False).report
    s3 = P.pack(str(md), doc, "spike3", fonts=False).report
    boat2 = next(s for s in s2["sprites"] if s["id"] == "boat")
    boat3 = next(s for s in s3["sprites"] if s["id"] == "boat")
    assert boat3["memory"] > 3 * boat2["memory"]                        # twice each way, less the trim's share
    assert B.stage_scale("spike3") > 1


# ---- the runtime samples the same boxes from the larger texels ----------------------------------------------------
def test_the_runtime_draws_a_sharper_picture_on_the_same_boxes(tmp_path):
    from tests import test_pad1655_gfx as T
    from tests import test_spike2_mode_roster as R
    pics = T._pictures()
    sheet = dict(pics)["sheet"]
    good = tmp_path / "plain.padgfx"
    G.write(str(good), pics, [T._font()])
    sharp = tmp_path / "sharp.padgfx"
    G.write(str(sharp), [(n, sheet.resize((sheet.width * 2, sheet.height * 2), Image.NEAREST) if n == "sheet" else im)
                         for n, im in pics], [T._font()], scales={"sheet": 2.0})
    bad = tmp_path / "bad.padgfx"
    bad.write_bytes(b"PADGFX1\0" + b"\0" * 16)

    def run(path):
        out = R._host_run(tmp_path, T.HARNESS.replace("@SECTION@", T._section()), flags=("-I" + str(T.SDK), "-no-pie"),
                          args=(str(path), str(bad)))
        return out.splitlines()
    a, b = run(good), run(sharp)
    va = [l for l in a if l.startswith(("v ", "batch ", "list "))]
    vb = [l for l in b if l.startswith(("v ", "batch ", "list "))]
    assert va and va == vb                                              # every vertex and its texture place the same
    ups = [l for l in b if l.startswith("upload ")]
    assert any("512x256" in l for l in ups) and not any("512x256" in l for l in a if l.startswith("upload "))
