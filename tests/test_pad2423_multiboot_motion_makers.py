"""PAD-2423: the Multi-boot preview and size bar move on every maker as they do
on Spike 2 (PAD-2351).

Every maker's boot menu is built from the same selector, which cuts from game
to game in one frame, so the preview cuts there too, with the next pictures
drawn ahead.  The size bar went wrong past Spike 2: those planners say how a
game is stored ("root B, verbatim"), not which game it is, so the wrong band
moved when a game came or went."""
import os

import pytest

from pinball_decryptor.webui import multiboot_core as mt
from tests.test_pad2351_multiboot_motion import _card, _settle, snaps  # noqa: F401
from tests.webui_harness import web_app

GB = 1000 ** 3
SIZES = (6 * GB, 4 * GB, 2 * GB)

#: maker -> (start of the total row, the first game's row, every later game's row), in the planners' own words
ROWS = {
    "stern": ("image: 9 sectors =", "sda3 {n} {f}", "sda{i} {n} {f}"),
    "s3": ("card-size", "img0 {n} {s}, already on the card", "img{i} {n} {s}'s games tree"),
    "jjp": ("iso-size", "rootA {n} re-imaged root A + the menu", "rootB {n} root B, verbatim"),
    "bof": ("fun-size", "Game.x86_64 {n} the primary .fun as it is",
            "pad_image{i}.bin {n} delta: 0.31 GB of its 3.94 GB differ from image 0"),
    "spooky": ("upd-size", "b0 {n} {s}, whole", "b{i} {n} {s}'s own files (0.20 GB unpacked)"),
    "dp": ("zip-size", "1.15 {n} the stock version", "9.0{i} {n} {f}'s files (0.20 GB unpacked)"),
    "ap": ("zip-size", "stock {n} {f}, whole", "1.4.{i} {n} the 22 files of {f} that differ (0.02 GB unpacked)"),
    "pb": ("zip-size", "stock {n} {f}, whole", "1.4.{i} {n} the 22 files of {f} that differ (0.02 GB unpacked)"),
    "s1": ("card-size", "stock {n} {f}, its whole card", "{s} {n} what differs in {f} (0.41 GB in all)"),
    "cgc": ("card-size", "stock {n} {f}, its whole card", "{s} {n} what differs in {f} (0.41 GB in all)"),
}

FITS = {"stern": "fits Stern %dG image size %d: %s (spare %d)", "s3": "fits SD %dG card size %d: %s (spare %d)"}


def plan_text(key, games):
    """What *key*'s planner prints for ``[(path, bytes), ...]``."""
    total, first, later = ROWS[key]
    out = []
    for i, (path, n) in enumerate(games):
        f = os.path.basename(path)
        out.append("image-size %d " % i + (later if i else first).format(i=i, n=n, f=f, s=f.split(".")[0]))
    need = sum(n for _p, n in games) + 4000000
    out += ["image-size overhead 4000000 the menu and its pictures", "%s %d bytes" % (total, need)]
    for gb in (16, 32, 64):
        room = gb * GB - need
        out.append(FITS.get(key, "fits USB %dG stick size %d: %s (spare %d)") % (
            gb, gb * GB, "YES" if room >= 0 else "NO", room))
    return "\n".join(out + ["stick: 16G", ""])


def test_every_maker_is_covered():
    from pinball_decryptor.webui import multiboot_backend as mb
    assert set(ROWS) == set(mb.BACKENDS)


@pytest.mark.parametrize("key", sorted(ROWS))
def test_a_band_stays_with_its_game(tmp_path, monkeypatch, key):
    for name in ("AUTO", "PLAN", "PROBE"):
        monkeypatch.setenv("PAD_MULTIBOOT_" + name, "0")
    paths = [str(tmp_path / ("game%d.bin" % i)) for i in range(3)]
    size = dict(zip(paths, SIZES))

    with web_app(tmp_path, mfr="stern") as w:
        panel = w.window._multiboot_panel

        def bands(games):
            def go():
                panel._rows[:] = [mt.ImageRow(path=p, title=os.path.basename(p)) for p in games]
                panel._plan_step("plan", 0, plan_text(key, [(p, size[p]) for p in games]))
                out = {}
                panel._pub_size(out)
                assert out["size"]["known"], out
                return [(b["key"], b["gb"]) for b in out["size"]["bands"] if b["kind"] == "image"]
            return w.run(go)
        w.run(panel.set_platform, key)
        a, b, c = paths
        both = bands([a, b])
        assert len({k for k, _gb in both}) == 2
        assert bands([b]) == [both[1]]                      # the first game leaves
        assert bands([c, b])[1] == both[1]                  # another comes in front of it
        assert bands([b, a]) == both[::-1]                  # they swap
        twice = bands([a, a])
        assert twice[0] == both[0] and twice[1][0] != both[0][0]


@pytest.mark.parametrize("key", sorted(set(ROWS) - {"stern"}))
def test_the_next_pictures_are_drawn_ahead(tmp_path, snaps, monkeypatch, key):  # noqa: F811
    from pinball_decryptor.webui import multiboot_panel as mbp
    asked, stand_in = [], mbp._GLOBALS["snapshot_commands"]

    def commands(*a, **k):
        asked.append(k.get("platform"))
        return stand_in(*a, **k)
    monkeypatch.setitem(mbp._GLOBALS, "snapshot_commands", commands)
    with web_app(tmp_path, mfr="stern") as w:
        w.run(w.window._multiboot_panel.set_platform, key)
        panel = _card(w, tmp_path, 2)
        assert w.run(panel._draw_ahead)
        _settle(w, panel, lambda: len(panel._pv_cache) == 2)
        assert snaps.drawn == [1] and asked == [key]
        pv = w.state("multiboot")["preview"]
        w.call("multiboot.flip", 1)
        w.drain()
        now = w.state("multiboot")["preview"]
        assert now["hl"] == 1 and [now["frame"]["src"]] == pv["near"]
        assert snaps.drawn == [1]                           # the press drew nothing
