"""tools/spooky_emu/mkspkmulti.py, the Spooky Pinball multi-boot builder (PAD-980).

Synthetic updates of a flat title (Scooby-Doo: the archive's root is uptest/), a nested one
(Evil Dead: uptest/ + assets/), a plain-tar one (Looney Tunes) and a signed one (Beetlejuice):
the plan, the update's shape the machine's own install needs (the launcher as main.x86_64,
pad/ beside it, b0 whole, each build's differences and deletions), the conf and spk.conf,
inspect, verify, inject, and what is refused.  The machine-side proof (the update installed
as the machine does, the launcher run, the menu, the chosen build in attract) is
tools/spooky_emu/machine_sim.sh.
"""
import io
import json
import os
import sys
import tarfile

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "tools", "spooky_emu"))
sys.path.insert(0, REPO)
import mkspkmulti as mk  # noqa: E402

LAUNCHER = os.path.join(REPO, "tools", "spike2_emu", "codeselect", "padselect_spk.sh")


@pytest.fixture(autouse=True)
def _own_index_cache(tmp_path, monkeypatch):
    """the member lists in this test's own folder: INDEX_CACHE is fixed when the tool is imported,
    before the suite moves TEMP, so they once landed in the real %TEMP% (PAD-1598)"""
    monkeypatch.setattr(mk, "INDEX_CACHE", str(tmp_path / "pad_spkmulti"))


def _tar(path, files, mode="w:gz"):
    with tarfile.open(path, mode) as tf:
        for rel, data in files.items():
            ti = tarfile.TarInfo(rel)
            ti.size = len(data)
            ti.mode = 0o755 if rel.endswith("main.x86_64") else 0o644
            tf.addfile(ti, io.BytesIO(data))
    return str(path)


def _members(path, work):
    u = mk.SpkUpdate(path)
    with open(u.tar_path(str(work)), "rb") as raw, mk.tar_stream(raw) as tf:
        out = {}
        for ti in tf:
            out[ti.name] = (ti, tf.extractfile(ti).read() if ti.isfile() else None)
        return out


@pytest.fixture
def sel(tmp_path):
    d = tmp_path / "sel"
    d.mkdir()
    (d / "spkselect").write_bytes(b"\x7fELF menu")
    (d / "spksw").write_bytes(b"\x7fELF buttons")
    (d / "padselect.sh").write_bytes(open(LAUNCHER, "rb").read())
    (d / "font.ttf").write_bytes(b"font")
    return str(d)


@pytest.fixture
def scooby(tmp_path):
    (tmp_path / "stock").mkdir()
    (tmp_path / "mod").mkdir()
    stock = _tar(tmp_path / "stock" / "v2025.12.01.09.scooby", {
        "main.x86_64": b"\x7fELF unity", "main_Data/a.assets": b"A" * 200, "main_Data/v.ogg": b"V" * 50,
        "_profile": b"profile", "lightshows/x.lightshow": b"L", "old.txt": b"only stock"})
    mod = _tar(tmp_path / "mod" / "v2025.12.01.09.scooby", {
        "main.x86_64": b"\x7fELF unity", "main_Data/a.assets": b"A" * 200, "main_Data/v.ogg": b"MINE" * 20,
        "_profile": b"profile", "lightshows/x.lightshow": b"L", "new.txt": b"only mine"})
    return stock, mod


def _build(stock, extras, out, sel, *args):
    argv = ["build", "--primary", stock]
    for e in extras:
        argv += ["--extra", e]
    rc = mk.main(argv + ["--out", out, "--selector-dir", sel, "--timeout", "12",
                         "--titles", "SCOOBY;MINE"] + list(args))
    assert rc == 0
    return os.path.join(out, os.path.basename(stock)) if os.path.isdir(out) else out


def test_flat_title_layout(tmp_path, scooby, sel):
    stock, mod = scooby
    out = tmp_path / "multi"
    out.mkdir()
    path = _build(stock, [mod], str(out), sel)
    assert os.path.basename(path) == "v2025.12.01.09.scooby"
    m = _members(path, tmp_path)
    # the machine's install wants main.x86_64 at the root: the launcher
    ti, data = m["main.x86_64"]
    assert data.startswith(b"#!") and b"multi-boot launcher" in data and ti.mode & 0o111
    # b0 whole, laid out as on the machine (uptest/...)
    assert m["pad/b0/uptest/main_Data/v.ogg"][1] == b"V" * 50
    assert m["pad/b0/uptest/old.txt"][1] == b"only stock"
    assert m["pad/b0/uptest/main.x86_64"][0].mode & 0o111
    # build 1: only what differs, and what it lacks
    d1 = {n for n in m if n.startswith("pad/d1/") and m[n][0].isfile()}
    assert d1 == {"pad/d1/uptest/main_Data/v.ogg", "pad/d1/uptest/new.txt"}
    assert m["pad/d1.removed"][1] == b"uptest/old.txt\n"
    assert b"b1 d1" in m["pad/builds.txt"][1]
    spk = m["pad/spk.conf"][1].decode()
    assert "board=warden" in spk and "L=86" in spk and "R=80" in spk and "S=87" in spk
    assert "root=" not in spk
    conf = m["pad/images.conf"][1].decode()
    assert "image=b0|SCOOBY|" in conf and "image=b1|MINE|" in conf and "timeout=12" in conf
    assert "back_hold" not in conf               # PAD-1309: no flag, no line
    for f in ("spkselect", "spksw", "font.ttf"):
        assert "pad/" + f in m
    assert mk.main(["verify", "--zip", path]) == 0
    rep = mk.inspect_update(path)
    assert rep["game"] == "Scooby-Doo" and rep["hook"] and [i["device"] for i in rep["images"]] == ["b0", "b1"]


def test_nested_title_roots(tmp_path, sel):
    for d in ("a", "b"):
        (tmp_path / d).mkdir()
    files = {"uptest/main.x86_64": b"\x7fELF", "uptest/main_Data/x": b"X", "assets/video/a.webm": b"W" * 10,
             "version.txt": b"2026.07.15"}
    stock = _tar(tmp_path / "a" / "2026.07.15.ed", files)
    mod = _tar(tmp_path / "b" / "2026.07.15.ed", dict(files, **{"assets/video/a.webm": b"MY VIDEO"}))
    out = tmp_path / "multi"
    out.mkdir()
    path = _build(stock, [mod], str(out), sel)
    m = _members(path, tmp_path)
    # the install wants uptest/main.x86_64; everything of ours sits in uptest/pad
    assert b"multi-boot launcher" in m["uptest/main.x86_64"][1]
    assert m["uptest/pad/b0/assets/video/a.webm"][1] == b"W" * 10
    assert m["uptest/pad/d1/assets/video/a.webm"][1] == b"MY VIDEO"
    assert not [n for n in m if n.startswith("assets")], "no assets/ of ours: the install would wipe the stock ones"
    spk = m["uptest/pad/spk.conf"][1].decode()
    assert "root=assets /game/code/assets" in spk and "config" not in spk
    assert mk.main(["verify", "--zip", path]) == 0


def test_looney_plain_tar_and_pinotaur_table():
    assert mk.TITLES["halloween_78"]["board"] == "pinotaur" and mk.TITLES["halloween_78"]["sw"] == (81, 80, 87)
    assert dict(mk.TITLES["texas_chainsaw"]["roots"]) == {"assets": "/game/code/assets",
                                                          "config": "/game/code/config"}


def test_looney_stays_plain_tar(tmp_path, sel):
    for d in ("a", "b"):
        (tmp_path / d).mkdir()
    stock = _tar(tmp_path / "a" / "2025.10.08.looney", {"main.x86_64": b"\x7fELF godot" * 10,
                                                        "version.txt": b"2025_10_08"}, mode="w")
    mod = _tar(tmp_path / "b" / "2025.10.08.looney", {"main.x86_64": b"\x7fELF mine" * 10,
                                                      "version.txt": b"2025_10_08"}, mode="w")
    out = tmp_path / "multi"
    out.mkdir()
    path = _build(stock, [mod], str(out), sel)
    with open(path, "rb") as f:
        assert f.read(2) != b"\x1f\x8b", "a .looney is a plain tar"
    m = _members(path, tmp_path)
    assert set(n for n in m if n.startswith("pad/d1/") and m[n][0].isfile()) == {"pad/d1/uptest/main.x86_64"}
    assert mk.main(["verify", "--zip", path]) == 0


def test_beetlejuice_signed_round_trip(tmp_path, sel):
    for d in ("a", "b"):
        (tmp_path / d).mkdir()
    from pinball_decryptor.plugins.spooky import gpg
    raw = []
    for d, v in (("a", b"stock"), ("b", b"mine")):
        t = _tar(tmp_path / d / "x.tar.gz", {"main.x86_64": b"\x7fELF", "main_Data/v": v})
        p = str(tmp_path / d / "v2026.09.15.11.beetlejuice")
        gpg.sign_beetlejuice(t, p)
        raw.append(p)
    out = tmp_path / "multi"
    out.mkdir()
    path = _build(raw[0], [raw[1]], str(out), sel, "--cache-dir", str(tmp_path / "cache"))
    m = _members(path, tmp_path)
    assert m["pad/d1/uptest/main_Data/v"][1] == b"mine" and b"multi-boot launcher" in m["main.x86_64"][1]


def test_inject_rewrites_the_menu_keeps_the_builds(tmp_path, scooby, sel):
    stock, mod = scooby
    out = tmp_path / "multi"
    out.mkdir()
    path = _build(stock, [mod], str(out), sel, "--back-hold", "4")
    assert "back_hold=4" in _members(path, tmp_path / "built")["pad/images.conf"][1].decode().splitlines()
    assert mk.main(["inject", "--zip", path, "--titles", "NEW;NAMES", "--timeout", "5"]) == 0
    m = _members(path, tmp_path)
    conf = m["pad/images.conf"][1].decode()
    assert "image=b0|NEW|" in conf and "timeout=5" in conf
    # PAD-1309: an inject without --back-hold keeps the card's own, and inspect reads it back
    assert "back_hold=4" in conf.splitlines() and mk.inspect_update(path)["back_hold"] == 4
    assert m["pad/d1/uptest/main_Data/v.ogg"][1] == b"MINE" * 20
    assert m["pad/b0/uptest/old.txt"][1] == b"only stock"
    assert len([n for n in m if n == "pad/images.conf"]) == 1
    assert mk.main(["verify", "--zip", path]) == 0


def test_plan(tmp_path, scooby, capsys):
    stock, mod = scooby
    assert mk.main(["plan", "--primary", stock, "--extra", mod]) == 0
    text = capsys.readouterr().out
    assert "image-size 1 b1" in text and "upd-size" in text and "fits USB 8G stick size" in text
    assert "1 changed" not in text and "2 changed, 1 removed" in text


def test_refusals(tmp_path, scooby, sel):
    stock, mod = scooby
    (tmp_path / "e").mkdir()
    ed = _tar(tmp_path / "e" / "2026.07.15.ed", {"uptest/main.x86_64": b"x"})
    assert mk.main(["build", "--primary", stock, "--extra", ed, "--out", str(tmp_path), "--selector-dir", sel]) == 2
    assert mk.main(["build", "--primary", stock, "--out", str(tmp_path), "--selector-dir", sel]) == 2
    (tmp_path / "n").mkdir()
    noprog = _tar(tmp_path / "n" / "v1.scooby", {"main_Data/x": b"x"})
    assert mk.main(["build", "--primary", stock, "--extra", noprog, "--out", str(tmp_path),
                    "--selector-dir", sel]) == 2
    # the output keeps the primary's name, and never over the primary itself
    assert mk.main(["build", "--primary", stock, "--extra", mod, "--out", str(tmp_path / "other.scooby"),
                    "--selector-dir", sel]) == 2
    assert mk.main(["build", "--primary", stock, "--extra", mod, "--out", stock, "--selector-dir", sel]) == 2
    # a multi-boot is not an image
    out = tmp_path / "multi"
    out.mkdir()
    path = _build(stock, [mod], str(out), sel)
    assert mk.main(["build", "--primary", stock, "--extra", path, "--out", str(tmp_path / "multi2"),
                    "--selector-dir", sel]) == 2
    json.dumps(mk.inspect_update(path))


def test_a_second_plan_reads_the_kept_member_lists(tmp_path, scooby, monkeypatch):
    stock, mod = scooby
    monkeypatch.setattr(mk, "INDEX_CACHE", str(tmp_path / "idx"))
    assert mk.main(["plan", "--primary", stock, "--extra", mod]) == 0
    assert len(os.listdir(tmp_path / "idx")) == 2
    opened = []
    real = tarfile.open
    monkeypatch.setattr(tarfile, "open", lambda *a, **k: opened.append(a) or real(*a, **k))
    assert mk.main(["plan", "--primary", stock, "--extra", mod]) == 0
    assert opened == [], "the plan read an update again instead of its kept list"


@pytest.fixture
def h78um(tmp_path):
    """synthetic Ultraman (the stock) and Halloween updates, GPG-packed as the machines take them"""
    from pinball_decryptor.plugins.spooky import games, gpg
    out = {}
    for key, name, fmt in (("um", "code_UM.pkg", "um_pkg"), ("h78", "code_H78.pkg", "h78_pkg")):
        (tmp_path / key).mkdir()
        t = _tar(tmp_path / key / "x.tar.gz", {
            "uptest/main.x86_64": b"\x7fELF " + key.encode(), "uptest/main_Data/a": key.encode() * 10,
            "uptest/main_Data/same": b"S", "assets/v.webm": key.encode(),
            "config/default_highscores.config": key.encode() + b" defaults"})
        p = str(tmp_path / key / name)
        gpg.encrypt_gpg_symmetric(t, p, games.GPG_PASSPHRASES[fmt])
        out[key] = p
    return out


def test_halloween_and_ultraman_share_one_machine(tmp_path, h78um, sel, capsys):
    """PAD-997: Ultraman is Halloween's code base on the same board and wiring, so the two
    mix; the launcher is told each build's game, and which /game files each keeps its own."""
    um, h78 = h78um["um"], h78um["h78"]
    assert mk.main(["plan", "--primary", um, "--extra", h78, "--cache-dir", str(tmp_path / "cache")]) == 0
    assert "== games: Ultraman + Halloween on one machine" in capsys.readouterr().out
    out = tmp_path / "multi"
    out.mkdir()
    rc = mk.main(["build", "--primary", um, "--extra", h78, "--out", str(out), "--selector-dir", sel,
                  "--cache-dir", str(tmp_path / "cache")])
    assert rc == 0
    path = str(out / "code_UM.pkg")
    m = _members(path, tmp_path)
    assert m["uptest/pad/d1/uptest/main_Data/a"][1] == b"h78" * 10
    assert "uptest/pad/d1/uptest/main_Data/same" not in m, "an identical file travels once"
    spk = m["uptest/pad/spk.conf"][1].decode()
    for line in ("board=pinotaur", "title=b0 ultraman", "title=b1 halloween_78", "own=*.config *.json",
                 "seed=highscores.config config/default_highscores.config"):
        assert line in spk.splitlines(), line
    conf = m["uptest/pad/images.conf"][1].decode()
    assert "image=b0|ULTRAMAN|" in conf and "image=b1|HALLOWEEN|" in conf, "each card names its own game"
    man = json.loads(m["uptest/pad/build.json"][1])
    assert [i["game"] for i in man["images"]] == ["Ultraman", "Halloween"]
    assert mk.main(["verify", "--zip", path]) == 0
    # a new menu keeps the launcher told which game each build is
    assert mk.main(["inject", "--zip", path, "--titles", "UM;H78"]) == 0
    m = _members(path, tmp_path)
    assert "title=b1 halloween_78" in m["uptest/pad/spk.conf"][1].decode()
    assert "image=b1|H78|" in m["uptest/pad/images.conf"][1].decode()


def test_one_game_writes_no_game_lines(tmp_path, scooby, sel):
    stock, mod = scooby
    out = tmp_path / "multi"
    out.mkdir()
    m = _members(_build(stock, [mod], str(out), sel), tmp_path)
    assert "title=" not in m["pad/spk.conf"][1].decode() and "own=" not in m["pad/spk.conf"][1].decode()
    assert mk.keys_of_conf("title=b0 a\ntitle=b1 b\n") == ["a", "b"] and mk.keys_of_conf("title=b1 b\n") == []


def test_other_games_still_refused(tmp_path, h78um, scooby, sel):
    stock, _mod = scooby
    assert mk.main(["plan", "--primary", h78um["um"], "--extra", stock]) == 2
    assert mk.TITLES["scooby_doo"]["family"] == "scooby_doo"


def test_a_recopied_update_is_not_read_again(tmp_path, scooby, monkeypatch):
    """PAD-1598: a re-copied update (same bytes, new modified time) finds its kept member list"""
    import shutil
    stock, mod = scooby
    assert mk.main(["plan", "--primary", stock, "--extra", mod]) == 0
    idx = tmp_path / "pad_spkmulti"
    before = sorted(os.listdir(idx))
    assert len(before) == 2
    (tmp_path / "again").mkdir()
    again = shutil.copy(stock, str(tmp_path / "again" / os.path.basename(stock)))
    t = os.path.getmtime(stock) + 86400
    os.utime(again, (t, t))
    opened = []
    real = tarfile.open
    monkeypatch.setattr(tarfile, "open", lambda *a, **k: opened.append(a) or real(*a, **k))
    assert mk.main(["plan", "--primary", again, "--extra", mod]) == 0
    assert opened == [] and sorted(os.listdir(idx)) == before


def test_tidy_cache(tmp_path):
    """PAD-1598: unused 30 days, half-written by a run that died, the old modified-time names -
    gone; what is in use, or someone else's (Stern's card lists share the folder), stays"""
    import time
    now = time.time()
    d = tmp_path / "c"
    d.mkdir()

    def f(name, age_days=0, size=10):
        p = d / name
        p.write_bytes(b"x" * size)
        t = now - age_days * 86400
        os.utime(str(p), (t, t))
        return str(p)

    fresh = f("code_UM.pkg.9015.0123456789ab.tar.gz", 29)
    mod = f("code_UM.pkg.9035.ba9876543210.tar.gz", 1)      # the mod, named alike: kept too
    idx = f("code_UM.pkg.9015.0123456789ab.index.json", 2)
    stale = f("code_UM.pkg.8000.aaaaaaaaaaaa.zip", 31)
    held = f("rm.pkg.680.bbbbbbbbbbbb.zip", 45)
    mk._IN_USE.add(held)
    old_layer = f("code_UM.pkg.9015.1763900000.tar.gz", 0, 100)
    old_index = f("code_UM.pkg.a1b2c3d4e5.9015.1763900000.index.json", 0)
    dead_part = f("code_UM.pkg.9015.0123456789ab.tar.gz.tmp4242", 2)
    live_part = f("code_UM.pkg.9015.0123456789ab.zip.tmp4243", 0)
    old_part = f("x.pkg.1.2.index.json.part", 3)
    stern = [f("100-200-abcdef.json", 90), f("delta-aa-bb.json", 90), f("edits-cc.sha256", 90)]
    (d / "cards").mkdir()
    try:
        freed = mk.tidy_cache(str(d), now=now)
    finally:
        mk._IN_USE.discard(held)
    left = set(str(p) for p in d.iterdir())
    assert left == {fresh, mod, idx, held, live_part, str(d / "cards")} | set(stern)
    assert freed == 10 + 100 + 10 + 10 + 10
    for gone in (stale, old_layer, old_index, dead_part, old_part):
        assert gone not in left


# -- PAD-2483: a look at the file (inspect) stops where the menu ends ---------------------------------------------

def test_a_look_stops_at_the_first_build(tmp_path, scooby, sel, monkeypatch):
    stock, mod = scooby
    out = tmp_path / "multi"
    out.mkdir()
    path = _build(stock, [mod], str(out), sel)
    monkeypatch.setattr(mk, "_menu_of", lambda *a: pytest.fail("read to the end"))
    rep = mk.inspect_update(path, count=False)
    assert [i["title"] for i in rep["images"]] == ["SCOOBY", "MINE"] and rep["builds"] is None
    with pytest.raises(mk.Refused, match="not a multi-boot"):
        mk.inspect_update(stock, count=False)


def test_a_look_never_reads_a_big_game_program(tmp_path):
    big = _tar(tmp_path / "2025.10.08.looney", {"main.x86_64": b"\x7fELF" + b"\0" * (2 << 20)}, mode="w")
    with pytest.raises(mk.Refused, match="not a multi-boot"):
        mk.inspect_update(big, count=False)


def test_the_update_is_moved_to_another_drive(tmp_path, scooby, sel, monkeypatch):
    """the work folder and the picked folder on two drives: a rename fails there (EXDEV)"""
    stock, mod = scooby
    out = tmp_path / "multi"
    out.mkdir()
    real = os.rename

    def across(a, b, **k):
        if str(b).startswith(str(out)) and not str(a).startswith(str(out)):
            raise OSError(18, "Invalid cross-device link")
        return real(a, b, **k)
    monkeypatch.setattr(os, "rename", across)
    monkeypatch.setattr(os, "replace", across)
    assert mk.main(["verify", "--zip", _build(stock, [mod], str(out), sel)]) == 0


# ------------------------------------------------------------------------------- the games back out (PAD-2699)
def _extract(path, out, *args):
    return mk.main(["extract", "--zip", str(path), "--out-dir", str(out)] + list(args))


def _same(a, b):
    """Two updates with the same names, kinds, rights and contents, read the way the builder reads them"""
    ia, ib = (mk.SpkUpdate(str(p)).index(os.path.dirname(str(p))) for p in (a, b))
    assert dict(ia) == dict(ib)
    return True


def test_the_games_come_back_out(tmp_path, scooby, sel, capsys):
    (tmp_path / "multi").mkdir()
    path = _build(scooby[0], [scooby[1]], str(tmp_path / "multi"), sel)
    assert [i["recoverable"] for i in mk.inspect_update(path, count=False)["images"]] == [True, True]
    before = open(path, "rb").read()
    capsys.readouterr()
    assert _extract(path, tmp_path / "back") == 0
    said = capsys.readouterr().out
    # both had one name, which the machine goes by: a folder each
    names = [tmp_path / "back" / ("Game %d" % n) / "v2025.12.01.09.scooby" for n in (1, 2)]
    assert "[extract] image 0: %s" % names[0] in said and "[extract] done: 2 image(s)" in said
    assert _same(scooby[0], names[0]) and _same(scooby[1], names[1])
    m = _members(str(names[1]), tmp_path)
    assert "old.txt" not in m and not [n for n in m if n.startswith("pad") or n.startswith("uptest")]
    assert open(path, "rb").read() == before
    # one game alone keeps its plain place, and a file that is there is never written over
    assert _extract(path, tmp_path / "one", "--image", "1") == 0
    assert _extract(path, tmp_path / "one", "--image", "1") == 0
    assert (tmp_path / "one" / "v2025.12.01.09.scooby").is_file()
    assert (tmp_path / "one" / "Game 2" / "v2025.12.01.09.scooby").is_file()


def test_folders_and_links_come_back_as_they_were(tmp_path, sel):
    """Folders of the game's own, one replaced by a link, one gone, and hard links, in a nested plain and signed title"""
    def make(where, name, mine):
        (tmp_path / where).mkdir(exist_ok=True)
        p = tmp_path / where / name
        with tarfile.open(p, "w:gz") as tf:
            def add(n, data=None, kind=None, link="", mode=0o664):
                ti = tarfile.TarInfo(n)
                ti.mode, ti.mtime, ti.linkname = mode, 1700000000, link
                if kind:
                    ti.type = kind
                    return tf.addfile(ti)
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))
            add("assets", kind=tarfile.DIRTYPE, mode=0o777)
            add("assets/a.webm", b"a" * 3000)
            add("assets/b.webm", kind=tarfile.LNKTYPE, link="assets/a.webm")
            if not mine:
                add("assets/gone", kind=tarfile.DIRTYPE, mode=0o755)
                add("assets/gone/x", b"x")
                add("assets/kind", b"a file here")
            else:
                add("assets/kind", kind=tarfile.SYMTYPE, link="a.webm")
                add("assets/new", kind=tarfile.DIRTYPE, mode=0o755)
                add("assets/new/y", b"y")
            add("uptest/main.x86_64", b"\x7fELF" + (b"mine" if mine else b""), mode=0o755)
        return str(p)
    stock, mod = make("a", "2026.07.15.ed", False), make("b", "2026.08.01.ed", True)
    (tmp_path / "multi").mkdir()
    path = _build(stock, [mod], str(tmp_path / "multi"), sel)
    assert _extract(path, tmp_path / "back") == 0
    assert _same(stock, tmp_path / "back" / "2026.07.15.ed") and _same(mod, tmp_path / "back" / "2026.08.01.ed")


def test_a_plain_tar_comes_back_and_a_damaged_one_does_not(tmp_path, sel, capsys):
    made = []
    for d, v in (("a", b"godot"), ("b", b"mine!")):
        (tmp_path / d).mkdir()
        made.append(_tar(tmp_path / d / ("2025.10.0%s.looney" % (1 if d == "a" else 2)),
                         {"main.x86_64": b"\x7fELF " + v * 100, "version.txt": v}, mode="w"))
    (tmp_path / "multi").mkdir()
    path = _build(made[0], made[1:], str(tmp_path / "multi"), sel)
    assert _extract(path, tmp_path / "back") == 0
    for p in made:
        assert _same(p, tmp_path / "back" / os.path.basename(p))
        assert open(tmp_path / "back" / os.path.basename(p), "rb").read(2) != b"\x1f\x8b"
    # a plain tar has no checksum of its own: the build's record is what tells
    raw = open(path, "rb").read()
    open(path, "wb").write(raw.replace(b"godotgodot", b"godotgodoT", 1))
    capsys.readouterr()
    assert _extract(path, tmp_path / "bad") == 2
    assert "isn't what it was" in capsys.readouterr().out
    assert not [f for _d, _s, fs in os.walk(tmp_path / "bad") for f in fs]


def test_each_game_comes_back_in_its_own_titles_packing(tmp_path, h78um, sel):
    stock, other = h78um["um"], h78um["h78"]
    (tmp_path / "multi").mkdir()
    path = _build(stock, [other], str(tmp_path / "multi"), sel)
    assert _extract(path, tmp_path / "back") == 0
    for p in (stock, other):
        back = tmp_path / "back" / os.path.basename(p)
        assert mk.SpkUpdate(str(back)).key == mk.SpkUpdate(p).key and _same(p, back)


def test_an_ordinary_update_has_no_games_to_recover(tmp_path, scooby, capsys):
    assert _extract(scooby[0], tmp_path / "back") == 2
    assert "not a multi-boot" in capsys.readouterr().out
    assert not (tmp_path / "back").exists()
