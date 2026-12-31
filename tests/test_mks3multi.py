"""tools/spike3_emu/mks3multi.py, the Spike 3 multi-boot card builder (PAD-1263), the
parts that need no root and no card: the games partition's new layout (laid out on a plain
folder here; the builder does it on the card's mounted games partition), the menu's
images.conf, the default titles, the refusals, and dmcrypt's read-only mapping the builder
reads source cards through.  The whole build is proven on real cards in the emulator
(tools/spike3_emu/MULTIBOOT.md); the hook's cases are
tools/spike2_emu/codeselect/test/padselect_s3_test.sh.
"""
import importlib.util
import os
import struct
from types import SimpleNamespace

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load():
    spec = importlib.util.spec_from_file_location(
        "mks3multi_u", os.path.join(ROOT, "tools", "spike3_emu", "mks3multi.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mk = _load()


def _can_symlink(tmp_path):
    try:
        os.symlink("x", str(tmp_path / ".probe"))
        os.unlink(str(tmp_path / ".probe"))
        return True
    except (OSError, NotImplementedError):
        return False


def _stock_tree(d, title="pokemon_le"):
    """A Spike 3 card's /games as Stern ships it."""
    (d / title / "spike3" / "bin").mkdir(parents=True)
    (d / title / "data").mkdir()
    (d / title / "game").write_bytes(b"\x7fELF game")
    (d / title / "conagent").write_bytes(b"\x7fELF conagent")
    (d / "spk").mkdir()
    (d / "spk" / "index.sidx").write_bytes(b"sidx")
    (d / "lost+found").mkdir()
    for name in ("game", "conagent", "data", "spike3"):
        os.symlink("%s/%s" % (title, name), str(d / name))


def _selector(d):
    d.mkdir()
    (d / "s3select").write_bytes(b"\x7fELF menu")
    (d / "padselect.sh").write_bytes(b"#!/bin/sh\n")
    (d / "font.ttf").write_bytes(b"ttf")
    return str(d)


def test_the_games_partition_is_laid_out_for_the_menu(tmp_path):
    if not _can_symlink(tmp_path):
        pytest.skip("symlinks need privileges on this Windows")
    games = tmp_path / "games"
    games.mkdir()
    _stock_tree(games)
    sel = _selector(tmp_path / "sel")
    conf = mk.render_conf(["img0", "img1"], ["A", "B"], ["a", "b"], 0, 15, [], None, None, 50,
                          footer="NEXT: choose   SELECT: boot")
    mk._lay_out(str(games), conf, sel, None, None, {"tool": mk.TOOL})
    mk._link_top(str(games))
    pad = games / "pad"
    # image 0's tree moved WHOLE under pad/img0, its own links still pointing inside it
    assert os.readlink(str(pad / "img0" / "game")) == "pokemon_le/game"
    assert (pad / "img0" / "pokemon_le" / "game").read_bytes() == b"\x7fELF game"
    assert (pad / "img0" / "spk" / "index.sidx").exists()
    # lost+found stays where the filesystem keeps it
    assert (games / "lost+found").is_dir() and not (pad / "img0" / "lost+found").exists()
    # the top level: the hook, and links into img0 for what runs before the menu
    for name, target in mk.TOP_LINKS.items():
        assert os.readlink(str(games / name)) == target, name
    assert os.readlink(str(games / "game")) == "pad/padselect.sh"
    assert sorted(p.name for p in games.iterdir()) == sorted(
        ["lost+found", "pad"] + list(mk.TOP_LINKS))
    # the menu beside the trees
    for name in ("s3select", "padselect.sh", "font.ttf", "images.conf", "build.json"):
        assert (pad / name).is_file(), name
    if os.name == "posix":
        assert os.access(str(pad / "padselect.sh"), os.X_OK) and os.access(str(pad / "s3select"), os.X_OK)
    # and a resolved img0 game is image 0's program
    assert (games / "pad" / "img0" / "game").resolve().read_bytes() == b"\x7fELF game"


def test_a_card_already_multi_boot_is_refused(tmp_path):
    games = tmp_path / "games"
    (games / "pad").mkdir(parents=True)
    with pytest.raises(mk.Refused, match="already has a /games/pad"):
        mk._lay_out(str(games), "", _selector(tmp_path / "sel"), None, None, {})


def test_a_tree_without_a_game_is_refused(tmp_path):
    games = tmp_path / "games"
    (games / "something").mkdir(parents=True)
    with pytest.raises(mk.Refused, match="no `game` link"):
        mk._lay_out(str(games), "", _selector(tmp_path / "sel"), None, None, {})


def test_images_conf_names_the_trees_and_the_coin_door():
    conf = mk.render_conf(["img0", "img1"], ["FALLOUT LE 0.81.0", "FALLOUT LE 0.82.0"],
                          ["Stock", "Newer code"], 1, 20, [], None, None, 50, footer="NEXT: choose   SELECT: boot")
    lines = conf.splitlines()
    assert "image=img0|FALLOUT LE 0.81.0|Stock" in lines
    assert "image=img1|FALLOUT LE 0.82.0|Newer code" in lines
    assert "default=1" in lines and "timeout=20" in lines
    assert any(ln.startswith("footer=") and "NEXT" in ln and "SELECT" in ln for ln in lines)
    # the menu's font is the one the Spike 3 build bakes in (/games/pad/font.ttf), so no font= line
    assert not any(ln.startswith("font=") for ln in lines)
    parsed = mk.parse_conf(conf)
    assert [p for p, _t, _s in parsed["images"]] == ["img0", "img1"]


def test_media_lines_point_at_the_cards_pad_folder():
    conf = mk.render_conf(["img0", "img1"], ["A", "B"], ["", ""], 0, 15,
                          [("art0.png", "", "", ""), ("", "", "", "")], None, None, 50)
    assert "media=/games/pad/media" in conf.splitlines()


def test_conf_from_the_tabs_flags_and_the_default_titles():
    cards = [SimpleNamespace(label=lambda: "FALLOUT LE 0.81.0", path="/x/fallout_le-0_81_0_spike3.Release.raw"),
             SimpleNamespace(label=lambda: "FALLOUT LE 0.82.0", path="/x/fallout_le-0_82_0_spike3.Release.raw")]
    a = SimpleNamespace(conf=None, titles=None, subtitles=None, volume=None, footer=None, footer_own=False,
                        default=0, timeout=None, theme=None, color=None, heading=None, text_size=None,
                        counter=None, countdown_word=None)
    conf = mk.conf_from_args(a, cards, None).splitlines()
    assert "image=img0|FALLOUT LE 0.81.0|Stock" in conf
    assert "image=img1|FALLOUT LE 0.82.0|fallout_le-0_82_0_spike3" in conf
    assert "timeout=15" in conf
    a.titles, a.subtitles, a.timeout = "One;Two", "x;y", 0
    conf = mk.conf_from_args(a, cards, None).splitlines()
    assert "image=img1|Two|y" in conf and "timeout=0" in conf
    # PAD-1309: no back_hold= line without the flag; --back-hold N writes one
    assert not any(ln.startswith("back_hold") for ln in conf)
    a.back_hold = 4
    text = mk.conf_from_args(a, cards, None)
    assert "back_hold=4" in text.splitlines() and mk.parse_conf(text)["back_hold"] == 4
    a.back_hold = -1
    with pytest.raises(mk.Refused, match="back_hold"):
        mk.conf_from_args(a, cards, None)


def test_a_card_is_read_from_its_ext4_superblock(monkeypatch, tmp_path):
    """plan's sizes: blocks and free blocks from the games volume's superblock."""
    sb = bytearray(1024)
    struct.pack_into("<I", sb, 0x04, 1000)       # blocks
    struct.pack_into("<I", sb, 0x0C, 400)        # free
    struct.pack_into("<I", sb, 0x18, 2)          # 4096-byte blocks
    struct.pack_into("<H", sb, 0x38, 0xEF53)

    class Vol:
        part_offset, segment_offset = 1 << 20, 16 << 20
        part = {"sectors": 100000}
        master_key = b"k" * 64

        def seek(self, n):
            pass

        def read(self, n):
            return bytes(sb)

        def close(self):
            pass
    img = tmp_path / "fallout_le-0_82_0_spike3.Release.64G.sdcard-secure.raw"
    img.write_bytes(b"\0" * 4096)
    card_mod = SimpleNamespace(open_games=lambda path, key_source=None: Vol(),
                               image_id=lambda p: os.path.basename(p).split(".", 1)[0])
    monkeypatch.setattr(mk, "_card_mod", lambda: card_mod)
    monkeypatch.setattr(mk, "_key_source", lambda kf, p: None)
    c = mk.Card(str(img))
    assert c.block == 4096 and c.fs_bytes == 1000 * 4096 and c.used == 600 * 4096
    assert (c.title, c.version) == ("fallout_le", "0.82.0")
    assert c.label() == "FALLOUT LE 0.82.0"


def test_two_of_the_same_card_and_one_card_are_refused():
    with pytest.raises(mk.Refused, match="at least two"):
        mk._inputs(SimpleNamespace(primary="/a.raw", extra=[], keyfile=None))
    with pytest.raises(mk.Refused, match="twice"):
        mk._inputs(SimpleNamespace(primary="/a.raw", extra=["/a.raw"], keyfile=None))


def test_dmcrypt_maps_a_source_card_read_only(monkeypatch):
    from pinball_decryptor.core import dmcrypt
    calls = []

    def fake_call(nr, buf):
        calls.append((nr, struct.unpack(dmcrypt._DM_FMT, buf[:dmcrypt._DM_SIZE])[7]))
        return buf[:dmcrypt._DM_SIZE]
    monkeypatch.setattr(dmcrypt, "_call", fake_call)
    monkeypatch.setattr(dmcrypt.os, "makedirs", lambda *a, **k: None)
    monkeypatch.setattr(dmcrypt.os, "mknod", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(dmcrypt.os, "makedev", lambda a, b: 0, raising=False)
    monkeypatch.setattr(dmcrypt.os, "unlink", lambda *a, **k: None)
    swapped = []
    monkeypatch.setattr(dmcrypt.os, "replace", lambda a, b: swapped.append((a, b)))
    for ro in (True, False):
        calls.clear()
        dmcrypt.open_crypt("t", "/dev/loop9", 32768, 1000, b"\0" * 64, readonly=ro)
        load = [f for nr, f in calls if nr == dmcrypt._TABLE_LOAD]
        assert load and bool(load[0] & dmcrypt._READONLY_FLAG) is ro
        # PAD-2408: the node is swapped in over whatever udev made, never removed first
        made, node = swapped.pop()
        assert os.path.basename(node) == "t" and made.startswith(node) and made != node


# PAD-1507: a card written onto a Windows drive is made sparse first


def test_windows_sparse_file_only_for_windows_drives(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(mk.subprocess, "run",
                        lambda a, **k: calls.append(a) or SimpleNamespace(returncode=0))
    assert mk._windows_sparse_file("/var/tmp/pad_s3multi/x.raw", 10) is False
    assert calls == []


def test_windows_sparse_file_asks_fsutil(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(mk.subprocess, "run",
                        lambda a, **k: calls.append(a) or SimpleNamespace(returncode=0))
    out = tmp_path / "card.multi.raw"
    monkeypatch.setattr(mk.os.path, "abspath", lambda p: "/mnt/d/Pinball/out/card.multi.raw")
    real_open = open
    monkeypatch.setattr("builtins.open", lambda p, m="r", *a, **k: real_open(out, m, *a, **k))
    assert mk._windows_sparse_file("/mnt/d/Pinball/out/card.multi.raw", 4096) is True
    assert calls[0][-2:] == ["setflag", r"D:\Pinball\out\card.multi.raw"]
    assert calls[1][-3:] == [r"D:\Pinball\out\card.multi.raw", "0", "4096"]
    assert out.stat().st_size == 4096


def test_windows_sparse_file_refused_falls_back(monkeypatch, tmp_path):
    monkeypatch.setattr(mk.subprocess, "run",
                        lambda a, **k: SimpleNamespace(returncode=1))
    out = tmp_path / "c.raw"
    monkeypatch.setattr(mk.os.path, "abspath", lambda p: "/mnt/c/x/c.raw")
    real_open = open
    monkeypatch.setattr("builtins.open", lambda p, m="r", *a, **k: real_open(out, m, *a, **k))
    assert mk._windows_sparse_file("/mnt/c/x/c.raw", 4096) is False


def test_high_score_tables_in_images_conf():
    """PAD-2088: --hiscores writes one hiscores=N|group line per image that keeps a table
    (the padselect.sh hook hands each table on); '' everywhere is a card that splits nothing,
    None leaves a card's lines as they are, and a bad name or one too many is refused."""
    base = "timeout=15\nimage=img0|A|x\nimage=img1|B|y\nhiscores=1|old\n"
    assert mk.with_hiscores(base, None, 2) == base
    text = mk.with_hiscores(base, "shared;custom", 2)
    assert "hiscores=0|shared" in text.splitlines() and "hiscores=1|custom" in text.splitlines()
    assert "hiscores=1|old" not in text
    assert mk.conf_hiscores(text) == {0: "shared", 1: "custom"}
    assert mk.conf_hiscores(mk.with_hiscores(base, ";", 2)) == {}
    with pytest.raises(mk.Refused, match="names 3 images"):
        mk.with_hiscores(base, "a;b;c", 2)
    with pytest.raises(mk.Refused, match="not a group name"):
        mk.with_hiscores(base, "../x;", 2)
    # a line the hook would refuse is not read back either
    assert mk.conf_hiscores("hiscores=0|../x\nhiscores=1|ok\n") == {1: "ok"}


def test_conf_from_args_carries_the_high_score_tables():
    cards = [SimpleNamespace(label=lambda: "POKEMON LE 0.88.0", path="/x/pokemon_le-0_88_0_spike3.raw"),
             SimpleNamespace(label=lambda: "POKEMON LE 0.88.0", path="/x/pokemon_le-0_88_0_custom.raw")]
    a = SimpleNamespace(conf=None, titles=None, subtitles=None, volume=None, footer=None, footer_own=False,
                        default=0, timeout=None, theme=None, color=None, heading=None, text_size=None,
                        counter=None, countdown_word=None, hiscores="shared;custom")
    conf = mk.conf_from_args(a, cards, None)
    assert mk.conf_hiscores(conf) == {0: "shared", 1: "custom"}
    assert mk.parse_conf(conf)["timeout"] == 15
    a.hiscores = None
    assert "hiscores=" not in mk.conf_from_args(a, cards, None)


# ---------------------------------------------------------------------------- PAD-2148
def test_own_stores_in_images_conf():
    """An image named a store keeps its own settings, audits and scores: a scores=N|name line."""
    base = "timeout=15\nimage=img0|A|x\nimage=img1|B|y\nscores=0|old\n"
    assert mk.with_scores(base, None, 2) == base
    text = mk.with_scores(base, ";mine", 2)
    assert "scores=1|mine" in text.splitlines() and "scores=0|old" not in text
    assert mk.conf_scores(text) == {1: "mine"}
    assert mk.conf_scores(mk.with_scores(base, ";", 2)) == {}
    with pytest.raises(mk.Refused, match="names 3 images"):
        mk.with_scores(base, "a;b;c", 2)
    with pytest.raises(mk.Refused, match="not a store name"):
        mk.with_scores(base, "../x;", 2)
    assert mk.conf_scores("scores=0|../x\nscores=1|ok\n") == {1: "ok"}


def test_tree_diff_names_only_what_changed():
    old = {"a": ("f", 3, 10, ""), "d": ("d", 0, 0, ""), "d/b": ("f", 4, 10, ""),
           "game": ("l", 0, 0, "pokemon_le/game"), "gone": ("f", 1, 1, ""), "x": ("d", 0, 0, "")}
    new = {"a": ("f", 3, 10, ""), "d": ("d", 0, 0, ""), "d/b": ("f", 5, 11, ""),
           "game": ("l", 0, 0, "pokemon_le/game2"), "x": ("f", 7, 1, ""), "n": ("f", 9, 1, "")}
    remove, write, n = mk.tree_diff(old, new)
    assert sorted(remove) == ["game", "gone", "x"]
    assert write == ["d/b", "game", "n", "x"]
    assert n == 5 + 9 + 7
    assert mk.tree_diff(new, new) == ([], [], 0)


def test_apply_diff_makes_the_copy(tmp_path, monkeypatch):
    for f in ("chown", "lchown"):
        monkeypatch.setattr(mk.os, f, lambda *a, **k: None, raising=False)
    src, dst = tmp_path / "src", tmp_path / "dst"
    for root, files in ((src, {"a": "same", "d/b": "new text", "n": "added"}),
                        (dst, {"a": "same", "d/b": "old", "gone": "x", "old/z": "zz"})):
        for rel, body in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(body)
    os.utime(str(dst / "a"), ns=(os.stat(str(src / "a")).st_atime_ns, os.stat(str(src / "a")).st_mtime_ns))
    old, new = mk.dir_manifest(str(dst)), mk.dir_manifest(str(src))
    mk.apply_diff(str(src), str(dst), old, new)
    assert mk.dir_manifest(str(dst)) == new
    assert (dst / "d/b").read_text() == "new text" and not (dst / "old").exists()


def test_recovered_cards_are_named_after_the_card_they_came_from(tmp_path):
    rec = {"card": "pokemon_le-0_88_0_spike3.Release.64G.sdcard-secure.raw"}
    first = mk._recovered_name(str(tmp_path), rec, 1, "pokemon_le")
    assert os.path.basename(first) == rec["card"]
    open(first, "w").close()
    second = os.path.basename(mk._recovered_name(str(tmp_path), rec, 1, "pokemon_le"))
    # the stem (the key's name and the title the app reads) is kept
    assert second == "pokemon_le-0_88_0_spike3.recovered1.Release.64G.sdcard-secure.raw"
    assert os.path.basename(mk._recovered_name(str(tmp_path), None, 2, "fallout_le")) == "fallout_le-img2.raw"


def test_update_plan_keeps_syncs_adds_and_removes(monkeypatch):
    """Image 0's file unchanged: kept.  Image 1 another file of the same game: synced
    from the tree it replaces.  An old tree nothing claims: removed."""
    ts = SimpleNamespace(source_stamp=lambda p: {"path": p, "size": 1, "mtime_ns": 1},
                         stamps_equal=lambda a, b: a == b)
    monkeypatch.setattr(mk, "_ts", lambda: ts)
    trees = {"src:/c/new.raw": {"game": ("l", 0, 0, "p/game"), "p": ("d", 0, 0, ""), "p/x": ("f", 50, 2, "")},
             "pad/img1": {"game": ("l", 0, 0, "p/game"), "p": ("d", 0, 0, ""), "p/x": ("f", 40, 1, "")}}

    class R:
        pass
    import contextlib

    @contextlib.contextmanager
    def reader(path, keyfile=None):
        r = R()
        r.src = path
        yield r
    monkeypatch.setattr(mk, "card_reader", reader)
    monkeypatch.setattr(mk, "reader_manifest",
                        lambda r, rel="": trees[rel] if rel else trees["src:" + r.src])
    recs = {"img0": {"source": "/c/a.raw", "stamp": ts.source_stamp("/c/a.raw"), "title": "p"},
            "img1": {"source": "/c/old.raw", "stamp": ts.source_stamp("/c/old.raw"), "title": "p"},
            "img2": {"source": "/c/z.raw", "stamp": ts.source_stamp("/c/z.raw"), "title": "q",
                     "tree_bytes": 1000}}
    cards = [SimpleNamespace(path="/c/a.raw", title="p"), SimpleNamespace(path="/c/new.raw", title="p")]
    card = SimpleNamespace(fs_bytes=10 << 30, used=1 << 30)
    u = mk.plan_update(SimpleNamespace(keyfile=None), card, R(), cards, ["img0", "img1", "img2"], recs)
    assert [(x["action"], x["base"]) for x in u["acts"]] == [("keep", "img0"), ("replace", "img1")]
    assert u["acts"][1]["bytes"] == 50 and u["removed"] == ["img2"]
    assert u["size"] == 50 and u["fits"]
    assert u["room"] == (9 << 30) + 1000


def _files(root, files):
    for rel, body in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(body)


def test_compact_store_keeps_a_shared_file_once(tmp_path):
    """PAD-2148: a file of a later tree with image 0's bytes becomes a link to image 0's; a file of
    the same size and other bytes, and one of its own, stay files of their own."""
    a, b = tmp_path / "img0", tmp_path / "img1"
    _files(a, {"spk/x.bin": b"same" * 1000, "spk/z.bin": b"diff" * 1000, "game": b"elf0"})
    _files(b, {"spk/x.bin": b"same" * 1000, "spk/z.bin": b"abcd" * 1000, "spk/y.bin": b"own" * 10,
               "game": b"elf1"})
    t = os.stat(str(b / "spk")).st_mtime_ns
    store = mk.FileStore()
    assert store.share(str(a)) == (0, 0)
    assert store.share(str(b)) == (1, 4000)
    assert os.path.samefile(str(a / "spk/x.bin"), str(b / "spk/x.bin"))
    assert not os.path.samefile(str(a / "spk/z.bin"), str(b / "spk/z.bin"))
    assert (b / "spk/z.bin").read_bytes() == b"abcd" * 1000 and (b / "game").read_bytes() == b"elf1"
    assert os.stat(str(b / "spk")).st_mtime_ns == t, "the folder keeps its time"
    assert not list(b.rglob("*.pad_link"))
    # shared again: nothing more to do
    assert mk.FileStore().share(str(a)) == (0, 0)


def test_a_sync_never_writes_through_a_shared_file(tmp_path, monkeypatch):
    """A tree synced on a compact card: a changed file is a new file (the other tree keeps its
    bytes), a shared file of the same bytes is left as it is - its time is the other tree's."""
    for f in ("chown", "lchown"):
        monkeypatch.setattr(mk.os, f, lambda *a, **k: None, raising=False)
    other, dst, src = tmp_path / "img0", tmp_path / "img1", tmp_path / "src"
    _files(other, {"s": b"shared", "c": b"common"})
    _files(dst, {"s": b"shared", "c": b"common"})
    _files(src, {"s": b"shared", "c": b"CHANGED"})
    store = mk.FileStore()
    store.add(str(other))
    assert store.share(str(dst))[0] == 2
    os.utime(str(src / "s"), (1, 1))
    t0 = os.stat(str(other / "s")).st_mtime_ns
    old, new = mk.dir_manifest(str(dst)), mk.dir_manifest(str(src))
    wrote, same = mk.apply_diff(str(src), str(dst), old, new, shared=True)
    assert (other / "c").read_bytes() == b"common" and (dst / "c").read_bytes() == b"CHANGED"
    assert same == 1 and os.stat(str(other / "s")).st_mtime_ns == t0
    assert os.path.samefile(str(other / "s"), str(dst / "s"))
    assert mk._untimed(mk.dir_manifest(str(dst))) == mk._untimed(new)


def test_a_sync_gives_a_hard_linked_file_its_new_time(tmp_path, monkeypatch):
    """A tree with hard links of its own on a normal card: the same bytes under another time in the new
    release come out with the new time (the check after an update refused such a card)."""
    for f in ("chown", "lchown"):
        monkeypatch.setattr(mk.os, f, lambda *a, **k: None, raising=False)
    dst, src = tmp_path / "img0", tmp_path / "src"
    _files(dst, {"a": b"logo", "b": b"logo"})
    _files(src, {"a": b"logo", "b": b"logo"})
    os.unlink(str(dst / "b"))
    os.link(str(dst / "a"), str(dst / "b"))
    os.utime(str(src / "a"), (10, 10))
    os.utime(str(src / "b"), (20, 20))
    new = mk.dir_manifest(str(src))
    mk.apply_diff(str(src), str(dst), mk.dir_manifest(str(dst)), new)
    assert mk.dir_manifest(str(dst)) == new


def test_the_compact_plan_shows_the_saving(monkeypatch, capsys):
    """--layout store: the shared bytes from the cards' indexes, each image's row what it brings
    on its own, and the `shared` and `free` rows the tab's size bar reads."""
    cards = [SimpleNamespace(path="/c/a.raw", used=3000, fs_bytes=1 << 40, size=64 << 30, iid="pokemon_le-0_82_0",
                             title="pokemon_le", version="0.82"),
             SimpleNamespace(path="/c/b.raw", used=3500, fs_bytes=1 << 40, size=64 << 30, iid="pokemon_le-0_88_0",
                             title="pokemon_le", version="0.88")]
    monkeypatch.setattr(mk, "_inputs", lambda a: cards)
    idx = {"/c/a.raw": [(1000, "aa"), (500, "bb")], "/c/b.raw": [(1000, "aa"), (500, "cc"), (500, "cc")]}
    monkeypatch.setattr(mk, "card_contents", lambda p, keyfile=None: idx[p])
    assert mk.shared_estimate(cards) == [0, 1500]
    plan = mk.make_plan(SimpleNamespace(layout="store", keyfile=None, media_dir=None))
    assert plan["need"] == 2000 + mk.menu_bytes(None) and plan["peak"] == 3500 + mk.menu_bytes(None)
    mk.print_plan(plan)
    out = capsys.readouterr().out
    assert "image-size 1 img1 2000 " in out and "image-size shared 1500 " in out
    assert "image-size free %d " % (plan["room"] - plan["need"]) in out
    copy = mk.make_plan(SimpleNamespace(layout="auto", keyfile=None, media_dir=None))
    assert copy["layout"] == "copy" and copy["need"] == 3500 + mk.menu_bytes(None)
    mk.print_plan(copy)
    assert "image-size shared" not in capsys.readouterr().out


def test_a_recovered_tree_has_no_shared_files(tmp_path, monkeypatch):
    """PAD-2148: an image recovered from a compact card gets its own copy of every file the
    layout shared, so it is laid out like the stock card; bytes and folder times are kept."""
    monkeypatch.setattr(mk.os, "chown", lambda *a, **k: None, raising=False)
    root = tmp_path / "img"
    _files(root, {"spk/a.bin": b"same" * 100, "spk/b.bin": b"other", "game": b"elf"})
    os.link(str(root / "spk/a.bin"), str(root / "spk/a2.bin"))
    t = os.stat(str(root / "spk")).st_mtime_ns
    assert mk.unshare_tree(str(root)) == 1, "one copy splits a pair"
    assert not os.path.samefile(str(root / "spk/a.bin"), str(root / "spk/a2.bin"))
    assert (root / "spk/a2.bin").read_bytes() == b"same" * 100
    assert os.stat(str(root / "spk/a.bin")).st_nlink == 1
    assert os.stat(str(root / "spk")).st_mtime_ns == t, "the folder keeps its time"
    assert not list(root.rglob("*.pad-unshare"))
    assert mk.unshare_tree(str(root)) == 0


class _Tree:
    """A reader over {path: link text, or a list of names (a folder)}."""

    def __init__(self, nodes):
        self.nodes = nodes

    def read_inode(self, p):
        return {"mode": 0x4000 if isinstance(self.nodes[p], list) else 0xA000, "p": p}

    def read_symlink(self, node):
        return self.nodes[node["p"]]


def _tree_reader(monkeypatch):
    monkeypatch.setattr(mk, "_ino", lambda r, rel: rel if rel in r.nodes else None)
    monkeypatch.setattr(mk, "_listdir", lambda r, rel: r.nodes.get(rel, []))


def test_a_games_tree_says_which_custom_modes_it_runs(monkeypatch):
    """PAD-2508: the modes live in the games tree and run when its game link is their hook."""
    _tree_reader(monkeypatch)
    hook = mk.MODES_HOOK
    files = ["game.port", "game.target", "mode.cfg", "mode.so", "mode1.cfg", "padmode.sh", "stock.cfg", "x.assets"]
    says = "2 mode files, 1 code mode"
    assert mk.tree_modes(_Tree({"game": hook, "pad/padmode": files})) == says
    assert mk.tree_modes(_Tree({"game": "/games/" + hook, "pad/padmode": files})) == says
    # a tree inside a multi-boot card
    assert mk.tree_modes(_Tree({"pad/img1/game": hook, "pad/img1/pad/padmode": files}), "pad/img1") == says
    # stock; the hook taken off; a score feed by itself; no game link at all
    assert mk.tree_modes(_Tree({"game": "fallout_le/game"})) is None
    assert mk.tree_modes(_Tree({"game": "fallout_le/game", "pad/padmode": files})) is None
    assert mk.tree_modes(_Tree({"game": hook, "pad/padmode": ["game.port", "mode.so", "stock.cfg"]})) is None
    assert mk.tree_modes(_Tree({})) is None


def test_the_plan_names_the_images_with_modes_and_never_fails_on_one(monkeypatch, capsys):
    import contextlib
    _tree_reader(monkeypatch)
    trees = {"/c/a.raw": {"game": "p/game"},
             "/c/b.raw": {"game": mk.MODES_HOOK, "pad/padmode": ["mode.so", "mode.cfg"]}}

    @contextlib.contextmanager
    def reader(path, keyfile=None):
        if path not in trees:
            raise mk.Refused("no key for it")
        yield _Tree(trees[path])
    monkeypatch.setattr(mk, "card_reader", reader)
    cards = [SimpleNamespace(path=p) for p in ("/c/a.raw", "/c/b.raw", "/c/bad.raw")]
    found = mk.card_modes(cards)
    assert found == [None, "1 mode file, 0 code modes", None]
    assert "custom modes on bad.raw could not be read" in capsys.readouterr().out
    mk.report_modes(found)
    out = capsys.readouterr().out
    from pinball_decryptor.webui.multiboot_core import parse_plan
    assert parse_plan(out)["modes"] == {1: "1 mode file, 0 code modes"}
    mk.report_modes([None, None])
    assert capsys.readouterr().out == ""
