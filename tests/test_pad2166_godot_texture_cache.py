"""PAD-2166: the Godot game's pictures are encoded once and kept.

A Spike 3 Godot project's emulator set took minutes to prepare again after
any edit (a sound too): every changed picture was re-encoded as a lossless
WebP at the card's slow settings, one after another, a picture changed in
both images/godot and the Godot project twice, and the status line stayed on
the step before.  Now each texture is kept in the project's .write_cache under
the key of what it was made from, the rest encoded on threads, an emulator set
takes the quicker lossless settings, the scripts and scenes GDRE converts are
kept the same way, and the Emulate tab drops an old Start's refusal.
"""

import os

from PIL import Image

from pinball_decryptor.plugins.stern import godot_pck as G
from pinball_decryptor.plugins.stern import godot_textures as T
from pinball_decryptor.plugins.stern import spike3_godot as SG
from pinball_decryptor.plugins.stern import spike3_godot_project as GP
from tests.test_pad2090_godot_project import (
    CTEX, _entry, _fake_gdre, _game, _NodeReader, _pack, _project, _reader)

CARD = "/pokemon_pro/assets/godot/main.pck"


def _rgba_ctex(w, h, mips):
    """A lossless-WebP RGBA ctex of *w* x *h* with *mips* mip levels."""
    import struct
    out = bytearray(G.CTEX_MAGIC)
    out += struct.pack("<5I", 1, w, h, 0, 0xFFFFFFFF) + b"\0" * 12
    out += struct.pack("<IHHII", G.DF_WEBP, w, h, mips, 5)
    out += G._levels(Image.new("RGBA", (w, h)), w, h, mips, G.DF_WEBP)
    return bytes(out)


def _noisy(w, h, seed):
    import random
    rnd = random.Random(seed)
    im = Image.new("RGBA", (w, h))
    im.putdata([(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256),
                 rnd.choice((0, 128, 255))) for _ in range(w * h)])
    return im


# ---- the encoder ------------------------------------------------------------

def test_fast_settings_are_still_lossless():
    orig = _rgba_ctex(64, 32, 3)
    im = _noisy(64, 32, 1)
    for fast in (False, True):
        tex = G.Texture(G.encode_texture(im, orig, fast))
        assert tex.mipmaps == 3 and len(tex.levels) == 4
        assert (G.decode_texture(G.encode_texture(im, orig, fast))
                    .tobytes()) == im.tobytes()
    assert G.decode_texture(G.new_texture(im, fast=True)).tobytes() \
        == im.tobytes()


def _jobs(tmp_path, n, orig):
    jobs = []
    for i in range(n):
        p = tmp_path / ("p%d.png" % i)
        if not p.exists():
            _noisy(16, 16, i).save(p)
        jobs.append(T.Job(str(p), "card|tex%d" % i, orig=lambda: orig,
                          orig_md5=b"\x01" * 16))
    return jobs


def test_an_unchanged_picture_comes_back_from_the_cache(tmp_path, monkeypatch):
    orig = _rgba_ctex(16, 16, 2)
    cache = str(tmp_path / "cache")
    made = []
    real = G.encode_texture
    monkeypatch.setattr(G, "encode_texture",
                        lambda im, o, fast=False: made.append(1) or real(im, o, fast))
    seen = []
    first = _jobs(tmp_path, 5, orig)
    assert T.encode(first, cache_dir=cache, progress=lambda d, t: seen.append((d, t)),
                    workers=3)
    assert len(made) == 5 and not any(j.reused for j in first)
    assert sorted(seen)[-1] == (5, 5)
    again = _jobs(tmp_path, 5, orig)
    assert T.encode(again, cache_dir=cache)
    assert len(made) == 5 and all(j.reused for j in again)
    assert [j.data for j in again] == [j.data for j in first]
    # a changed picture, the emulator's settings, a new encoder: made again
    _noisy(16, 16, 99).save(tmp_path / "p0.png")
    changed = _jobs(tmp_path, 5, orig)
    T.encode(changed, cache_dir=cache)
    assert len(made) == 6 and not changed[0].reused and changed[1].reused
    T.encode(_jobs(tmp_path, 5, orig), fast=True, cache_dir=cache)
    assert len(made) == 11
    monkeypatch.setattr(G, "ENCODE_REV", G.ENCODE_REV + 1)
    T.encode(_jobs(tmp_path, 5, orig), cache_dir=cache)
    assert len(made) == 16
    # one file per texture and setting, whatever was edited in between
    files = [f for _r, _d, fs in os.walk(cache) for f in fs]
    assert len(files) == 10 and not any(f.endswith(".tmp") for f in files)


def test_a_cancel_stops_the_encoding(tmp_path):
    orig = _rgba_ctex(16, 16, 0)
    jobs = _jobs(tmp_path, 4, orig)
    assert T.encode(jobs, cancel=lambda: True) is False
    assert all(j.data is None for j in jobs)


def test_a_bad_picture_raises(tmp_path):
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not a png")
    good = _jobs(tmp_path, 3, _rgba_ctex(16, 16, 0))
    try:
        T.encode(good + [T.Job(str(bad), "card|bad", orig=lambda: b"")], workers=2)
    except Exception as e:                       # Pillow's own error
        assert "bad.png" in str(e) or "identify" in str(e)
    else:
        raise AssertionError("a picture Pillow can't open went through")


# ---- the Write's plan ---------------------------------------------------------

def _both_places(tmp_path, monkeypatch, same=True):
    from pinball_decryptor.core.checksums import generate_checksums, read_checksums
    from pinball_decryptor.plugins.stern import spike3_extract
    data = _pack(_game())
    monkeypatch.setattr(spike3_extract, "_node_at",
                        lambda r, p: {} if p == CARD else None)
    _fake_gdre(monkeypatch, [])
    proj = _project(tmp_path)
    assets = str(tmp_path / "proj")
    SG.extract_packs([(CARD, _reader(data))], assets, want_video=False)
    generate_checksums(assets)
    baseline = read_checksums(assets)
    [(rel, _pk, _en)] = SG.read_manifest(assets, SG.IMAGE_DIR)
    img = os.path.join(assets, "images", *rel.split("/"))
    Image.new("RGBA", (4, 4), (7, 7, 7, 255)).save(img)
    Image.new("RGBA", (4, 4), (7, 7, 7, 255) if same else (9, 9, 9, 255)).save(
        proj / "gfx" / "a.png")
    return data, assets, baseline


def test_the_same_picture_in_both_places_is_encoded_once(tmp_path, monkeypatch):
    data, assets, baseline = _both_places(tmp_path, monkeypatch)
    made = []
    real = G.encode_texture
    monkeypatch.setattr(G, "encode_texture",
                        lambda im, o, fast=False: made.append(fast) or real(im, o, fast))
    logs, steps = [], []
    plan = SG.plan_write(assets, _NodeReader(data), baseline, str(tmp_path / "w"),
                         lambda m, lvl="info": logs.append((lvl, m)),
                         progress=lambda d, t, w: steps.append(w), fast=True)
    assert made == [True]                        # once, at the emulator's settings
    b = open(plan.jobs[0][1], "rb").read()
    assert G.decode_texture(_entry(b, CTEX)).getpixel((0, 0)) == (7, 7, 7, 255)
    assert not any(lvl == "warning" for lvl, _m in logs)
    assert any("1 file(s) are the same in images/godot and in the Godot project"
               in m for _l, m in logs)
    assert steps[0] == "Encoding the Godot game's pictures: 0 of 1"
    assert steps[-1] == "Encoding the Godot game's pictures: 1 of 1"
    # a sound changed, say: the next set reads the picture back
    steps.clear()
    plan = SG.plan_write(assets, _NodeReader(data), baseline, str(tmp_path / "w2"),
                         print, progress=lambda d, t, w: steps.append(w), fast=True)
    assert made == [True]
    assert steps[-1] == "Encoding the Godot game's pictures: 1 of 1 (1 unchanged, reused)"
    assert open(plan.jobs[0][1], "rb").read() == b
    # a card Write makes its own, at the card's settings
    SG.plan_write(assets, _NodeReader(data), baseline, str(tmp_path / "w3"), print)
    assert made == [True, False]


def test_different_pictures_in_both_places_still_warn(tmp_path, monkeypatch):
    data, assets, baseline = _both_places(tmp_path, monkeypatch, same=False)
    logs = []
    SG.plan_write(assets, _NodeReader(data), baseline, str(tmp_path / "w"),
                  lambda m, lvl="info": logs.append((lvl, m)))
    assert any(lvl == "warning" and "was changed both in" in m for lvl, m in logs)


def test_gdre_conversions_are_kept(tmp_path, monkeypatch):
    from pinball_decryptor.core.checksums import read_checksums
    from pinball_decryptor.plugins.stern import spike3_extract
    data = _pack(_game())
    monkeypatch.setattr(spike3_extract, "_node_at",
                        lambda r, p: {} if p == CARD else None)
    calls = []
    _fake_gdre(monkeypatch, calls)
    proj = _project(tmp_path)
    assets = str(tmp_path / "proj")
    baseline = read_checksums(assets)
    (proj / "scripts" / "x.gd").write_text("extends Node\nconst A := 1\n", newline="\n")
    (proj / "project.godot").write_text("y", newline="\n")
    (proj / "fonts" / "f.ttf").write_text("other ttf", newline="\n")
    first = SG.plan_write(assets, _NodeReader(data), baseline, str(tmp_path / "w"), print)
    made = [c[0] for c in calls if c[0] != "check"]
    assert sorted(made) == ["bin", "compile", "font"]
    calls.clear()
    again = SG.plan_write(assets, _NodeReader(data), baseline, str(tmp_path / "w2"), print)
    assert [c[0] for c in calls if c[0] != "check"] == []
    assert open(again.jobs[0][1], "rb").read() == open(first.jobs[0][1], "rb").read()
    (proj / "scripts" / "x.gd").write_text("extends Node\nconst A := 2\n", newline="\n")
    calls.clear()
    third = SG.plan_write(assets, _NodeReader(data), baseline, str(tmp_path / "w3"), print)
    assert [c[0] for c in calls if c[0] != "check"] == ["compile"]
    assert _entry(open(third.jobs[0][1], "rb").read(), "scripts/x.gdc") \
        == b"GDSC:extends Node\nconst A := 2\n"


def test_build_alone_still_hands_back_bytes(tmp_path, monkeypatch):
    _fake_gdre(monkeypatch, [])
    proj = _project(tmp_path)
    Image.new("RGBA", (4, 4), (0, 0, 255, 255)).save(proj / "gfx" / "a.png")
    data = _pack(_game())
    pack = G.parse(_reader(data))
    b = GP.build(pack, _reader(data), str(proj), "4.4.1",
                 [("gfx/a.png", str(proj / "gfx" / "a.png"))], str(tmp_path / "w"),
                 print)
    assert isinstance(b.subs[CTEX], bytes)
    assert G.decode_texture(b.subs[CTEX]).getpixel((0, 0)) == (0, 0, 255, 255)


def test_write_card_reports_and_takes_fast_settings_for_a_set():
    import inspect
    from pinball_decryptor.plugins.stern import spike3_write
    src = inspect.getsource(spike3_write.write_card)
    assert "progress=progress" in src and "fast=_set is not None" in src
    assert "Checking the Godot game's pictures" in src
