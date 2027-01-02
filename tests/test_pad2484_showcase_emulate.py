"""PAD-2484: Emulate on a Showcase game opens its maker's Emulate tab with the game's file picked."""

import os
import types

import pytest

from pinball_decryptor.core import custom_games as CG
from pinball_decryptor.webui import emulate_tabs as ET
from tests.webui_harness import web_app

#: maker, era, file name, the tab, how the tab reads its file
RUNS = [
    ("stern", "", "a.raw", "emulate", "_card"),
    ("stern", "spike2", "b.raw", "emulate", "_card"),
    ("stern", "spike3", "c.raw", "emulate", "_card"),
    ("stern", "spike1", "d.iso", "emulate_spike1", "card_path"),
    ("jjp", "", "e.iso", "emulate_jjp", "iso_path"),
    ("spooky", "", "v1.scooby", "emulate_spooky", "file_path"),
    ("pb", "", "pbpp_predator_game_1_0.upd", "emulate_pb", "file_path"),
    ("bof", "", "lab.fun", "emulate_bof", "fun_path"),
    ("bof", "", "bon-jovi_2026.10.01.fun", "emulate_bof", "fun_path"),
    ("ap", "", "my mod.pkg", "emulate_ap", "pkg_path"),
    ("dp", "", "f.img", "emulate_dp", "img_path"),
    ("dp", "", "TBL-v1.15.zip", "emulate_dp", "zip_path"),
    ("cgc", "", "AttackFromMars100Installer.img", "emulate_cgc", "file_path"),
    ("stern", "sam", "sam.bin", "emulate_sam", "file_path"),
    ("stern", "whitestar", "lotr.zip", "emulate_sam", "file_path"),
    ("sega", "", "xfiles.zip", "emulate_sam", "file_path"),
    ("data_east", "", "stwr.zip", "emulate_sam", "file_path"),
]
#: no emulator runs these, so they get no button
NOT = [("stern", "sam", "a.bin"), ("stern", "whitestar", "a.zip"), ("sega", "", "a.zip"), ("data_east", "", "a.zip"), ("williams", "", "a.zip"),
       ("pedretti", "", "a.zip"), ("spooky", "", "tna-gamecode.pkg"),
       ("pb", "", "renamed.upd"), ("jjp", "", "a.raw"), ("cgc", "", "a.zip"), ("ap", "", "a.zip")]


def put(folder, n, maker, era, name):
    path = os.path.join(str(folder), name)
    with open(path, "wb") as f:
        f.write(b"\0" * 510 + b"\x55\xaa" + b"\0" * 1536)      # the boot signature a CGC image needs
    gid = "example-%02d-00000000" % n
    CG.Shelf().put(CG.clean({"id": gid, "title": "Game %d" % n, "creator": "Example", "version": "1.0",
                             "about": "", "maker": maker, "era": era, "base": "", "page": ""}), None, image=path)
    return gid, path


def test_every_makers_game_opens_on_its_own_tab(tmp_path, monkeypatch):
    from pinball_decryptor.core import mod_library as ML
    monkeypatch.setattr(ML, "due", lambda *a, **k: False)
    from pinball_decryptor.plugins.pinmame_classic import data_east, sam, whitestar
    monkeypatch.setattr(sam, "identify", lambda path: types.SimpleNamespace(runnable=True, romset="x")
                        if os.path.basename(path) == "sam.bin" else None)
    monkeypatch.setattr(whitestar, "identify", lambda path: types.SimpleNamespace(runnable=True, romset="x")
                        if os.path.basename(path) in ("lotr.zip", "xfiles.zip") else None)
    monkeypatch.setattr(data_east, "identify", lambda path: types.SimpleNamespace(runnable=True, romset="x")
                        if os.path.basename(path) == "stwr.zip" else None)
    with web_app(tmp_path) as w:
        good = [put(tmp_path, n, m, e, f) + (m, e, ns, read) for n, (m, e, f, ns, read) in enumerate(RUNS)]
        bad = [put(tmp_path, 50 + n, *x)[0] for n, x in enumerate(NOT)]
        for var in {t[1] for t in ET.TABS.values()}:            # the game wins over the file picked last time
            getattr(w.window, var).set("old")
        assert w.call("shellx.games_open")
        rows = {r["id"]: r["emulate"] for r in w.state("shellx")["games"]["rows"]}
        assert [g for g in rows if rows[g]] and {g for g in rows if not rows[g]} == set(bad)
        for gid in bad:
            assert not w.call("shellx.games_emulate", gid)
        for gid, path, maker, era, ns, read in good:
            assert w.call("shellx.games_emulate", gid), path
            assert w.state("shell")["tab"] == ns
            assert w.window.tab_visible(w.window.service(ns).key)
            assert w.app._current_mfr.key == maker
            if maker == "stern":
                assert w.app._current_mfr.current_era == (era or "spike2")
            assert w.run(getattr(w.window.service(ns), read)) == os.path.normpath(path)
            assert not w.state("shellx")["games"]["open"]


def test_a_dutch_pinball_disk_runs_without_an_older_update(tmp_path):
    img, upd = str(tmp_path / "game.img"), str(tmp_path / "TBL-v1.15.zip")
    with web_app(tmp_path, mfr="dp") as w:
        dp = w.window.service("emulate_dp")

        def go():
            w.window.extract_input_var.set(upd)                 # on Select card
            w.window.dp_emulate_zip_var.set(upd)                # and on the tab
            ET.pick(w.window, "dp", "", img)
            first = dp.img_path(), dp.zip_path()
            w.window.dp_emulate_img_var.set(str(tmp_path / "other.img"))    # picked by hand: as it was
            return first, dp.zip_path()
        assert w.run(go) == ((os.path.normpath(img), ""), upd)


@pytest.mark.parametrize("key", ["stern", "jjp", "spooky", "pb", "bof", "ap", "dp", "cgc"])
def test_every_emulate_tab_has_a_place(key):
    """A maker that gains an Emulate tab belongs in TABS."""
    assert any(m == key for m, _e in ET.TABS)


def test_no_emulate_tab_is_forgotten():
    from pinball_decryptor.webui import tabs
    names = {row[0] for name in dir(tabs) for row in (getattr(tabs, name) if isinstance(
        getattr(tabs, name), (list, tuple)) else ()) if isinstance(row, tuple) and row
        and str(row[0]).split("_")[0] == "emulate"}
    assert names == {t[0] for t in ET.TABS.values()}
