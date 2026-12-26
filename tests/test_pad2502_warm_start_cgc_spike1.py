"""PAD-2502: Spike 1 and Chicago Gaming start an edited game from the boot they
saved, and Chicago Gaming saves states."""
import importlib.util
import os
import struct
import time
import types

import pytest

from pinball_decryptor.core import warm_start as W
from pinball_decryptor.plugins.cgc import warm_start as C
from pinball_decryptor.plugins.stern import warm_start as spike2
from pinball_decryptor.plugins.stern import warm_start1 as S
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _decide(was, now):
    return W.decide(W.make_record({}, was, {"read": 1}), {}, now, {"read": 1})


# -- Chicago Gaming: which file is which --------------------------------------
def _wav(samples, rate=44100):
    fmt = struct.pack("<HHIIHH", 1, 1, rate, rate * 2, 2, 16)
    return (b"RIFF" + struct.pack("<I", 36 + len(samples)) + b"WAVEfmt " + struct.pack("<I", 16) + fmt
            + b"data" + struct.pack("<I", len(samples)) + samples)


def _cgc(tmp_path, rel, *datas):
    p = tmp_path / os.path.basename(rel)
    out = []
    for d in datas:
        p.write_bytes(d)
        out.append({rel: C.describe(str(p), rel)})
    return out


def test_a_sound_of_the_same_length_goes_into_the_saved_boot(tmp_path):
    a, b, longer, rate = _cgc(tmp_path, "wav/x.wav", _wav(b"a" * 400), _wav(b"b" * 400),
                              _wav(b"a" * 402), _wav(b"a" * 400, 22050))
    got = _decide(a, b)
    assert got.load and list(got.swap) == ["wav/x.wav"]
    for other in (longer, rate):
        got = _decide(a, other)
        assert not got.load and got.reason in ("more than a sound changed", "the sounds no longer fit where they were")


@pytest.mark.parametrize("rel,word", [("boot.raw", "a picture"), ("rom/mb_g11.rom", "a game ROM"),
                                      ("emumm", "a game program"), ("usr/x.cfg", "a game file")])
def test_anything_else_the_game_reads_is_a_boot(tmp_path, rel, word):
    a, b = _cgc(tmp_path, rel, b"a" * 64, b"b" * 64)
    got = _decide(a, b)
    assert not got.load and got.reason == word + " changed"


def test_the_changed_samples_are_what_is_put_in(tmp_path):
    (tmp_path / "a.wav").write_bytes(_wav(b"a" * 400))
    (tmp_path / "b.wav").write_bytes(_wav(b"b" * 400))
    got = C.swaps(str(tmp_path / "a.wav"), str(tmp_path / "b.wav"), "a.wav")
    assert [(s.old, s.new) for s in got] == [(b"a" * 400, b"b" * 400)]


def test_scores_and_credits_are_kept_and_an_adjustment_is_a_boot():
    was = bytes(0x8000)

    def at(i):
        return was[:i] + b"\1" + was[i + 1:]
    assert C.fram_changes("emumm", was, was) == ("", [])
    assert C.fram_changes("emumm", was, at(0x1711)) == ("", [(0x1711, 1)])
    assert C.fram_changes("emumm", was, at(0x100)) == ("a game setting changed", [])
    assert C.fram_changes("emumm", was, was[:-1])[0]


# -- Spike 1: image.bin --------------------------------------------------------
#: A made-up image.bin: a text, two pictures and their table, and one sound.
TEXT, TABLE, ART, SOUND, SIZE = 0x40, 0x100, 0x200, 0x400, 0x600


def _image(text=b"HELLO", pics=(b"P" * 16, b"Q" * 16), at=(ART, ART + 16), samples=b"s" * 64):
    d = bytearray(SIZE)
    d[TEXT:TEXT + len(text)] = text
    struct.pack_into("<2Q", d, TABLE, *at)
    for o, p in zip(at, pics):
        d[o:o + len(p)] = p
    d[SOUND:SOUND + 8] = b"SNDHEAD!"
    d[SOUND + 8:SOUND + 8 + len(samples)] = samples
    return bytes(d)


@pytest.fixture
def readers(monkeypatch):
    """The two readers of image.bin, for the made-up one above."""
    from pinball_decryptor.plugins.stern import spike1, spike1_images as pics
    monkeypatch.setattr(spike1, "parse_master", lambda m: {"records": [{"tracks": [(SOUND, 32, 1, 1)]}]})
    lay = pics.Layout(TABLE, 2, 0, 0, TABLE)
    monkeypatch.setattr(pics, "locate", lambda elf: lay)
    monkeypatch.setattr(pics, "art_extent", lambda read, size, lay: SOUND)
    monkeypatch.setattr(pics, "read_table", lambda data, lay: types.SimpleNamespace(
        lowest=TABLE, records=[types.SimpleNamespace(offset=o, length=16)
                               for o in struct.unpack_from("<2Q", data, TABLE)]))
    return pics


def _card(folder, image=None, game=b"GAME"):
    os.makedirs(folder, exist_ok=True)
    for name, data in (("image.bin", image or _image()), ("game", game)):
        with open(os.path.join(folder, name), "wb") as f:
            f.write(data)
    return str(folder)


def test_moved_pictures_and_samples_load_and_a_text_boots(readers, tmp_path):
    stock = _card(tmp_path / "a")
    cut = S.cut(os.path.join(stock, "image.bin"), os.path.join(stock, "game"))
    assert cut == [[TABLE, 16], [ART, 32], [SOUND + 8, 64]]
    was = S.describe(stock, cut)

    def now(**kw):
        return _decide(was, S.describe(_card(tmp_path / "b", **kw), cut))
    assert now(image=_image(pics=(b"X" * 16, b"Y" * 16))).load
    assert now(image=_image(at=(ART + 16, ART))).load                  # Write moved them
    got = now(image=_image(samples=b"t" * 64))
    assert got.load and got.changed
    got = now(image=_image(text=b"JELLO"))
    assert not got.load and got.reason == "a text or a sound's length changed"
    got = now(game=b"MAGE")
    assert not got.load and got.reason == "a game program changed"


def test_pictures_that_cannot_be_placed_are_a_boot(readers, tmp_path, monkeypatch):
    def broken(elf):
        raise readers.Spike1ImagesError("no symbols")
    monkeypatch.setattr(readers, "locate", broken)
    stock = _card(tmp_path / "a")
    cut = S.cut(os.path.join(stock, "image.bin"), os.path.join(stock, "game"))
    assert cut == [[SOUND + 8, 64]]
    was = S.describe(stock, cut)
    assert not _decide(was, S.describe(_card(tmp_path / "b", _image(pics=(b"X" * 16, b"Y" * 16))), cut)).load


def test_places_that_touch_are_one():
    assert S.merged([(8, 4), (0, 4), (4, 4), (20, 0), (30, 2)]) == [[0, 12], [30, 2]]


# -- Spike 1: the rig's half ---------------------------------------------------
@pytest.fixture
def rig(readers, tmp_path, monkeypatch):
    path = os.path.join(ROOT, "tools", "spike1_emu", "s1warm.py")
    spec = importlib.util.spec_from_file_location("pad2502_s1warm", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    work = tmp_path / "work"
    monkeypatch.setenv("S1_WORK", str(work))
    for name in ("S1_QEMU", "S1_SHIM_DIR"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.setattr(m.Rig, "facts", lambda self, nv: {"nv": [nv, "the game's settings or scores changed"]})

    def card(name="card", settings=b"", **kw):
        """The rig with this card unpacked."""
        tree = tmp_path / name
        r = m.Rig.__new__(m.Rig)
        monkeypatch.setattr(m.os.path, "realpath", os.path.abspath)
        _card(tree / "game", **kw)
        os.makedirs(tree / "rootfs", exist_ok=True)
        r.__init__()
        r.tree, r.game, r.root = str(tree), str(tree / "game"), str(tree / "rootfs")
        r.title, r.boot = "gb", str(work / "saves" / ".boot" / "gb")
        r.record, r.aside = os.path.join(r.boot, "record.json"), os.path.join(r.boot, "record.loading")
        r.nv, r.first = os.path.join(r.root, "data", "nv"), os.path.join(r.tree, ".nv_first")
        os.makedirs(work, exist_ok=True)
        if settings:
            os.makedirs(r.nv, exist_ok=True)
            with open(os.path.join(r.nv, "a"), "wb") as f:
                f.write(settings)
        return r

    def saved(r, fresh=True):
        """The saved boot of the run of *r*, as `keep` leaves it."""
        import json
        os.makedirs(r.boot, exist_ok=True)
        cut = S.cut(os.path.join(r.game, "image.bin"), os.path.join(r.game, "game"))
        rec = W.make_record(r.facts(m.tree_digest(r.nv)), S.describe(r.game, cut), {"read": 1})
        rec.update(cut=cut, fresh=fresh)
        with open(r.record, "w") as f:
            json.dump(rec, f)
        with open(os.path.join(r.boot, "restore.kept"), "w") as f:
            f.write("root " + m.TREE + "/rootfs\n")
    return types.SimpleNamespace(card=card, saved=saved, m=m)


def test_a_save_being_loaded_is_not_used_twice(rig, capsys):
    r = rig.card(settings=b"S")
    assert r.open() == 1                                   # nothing saved yet
    rig.saved(r)
    assert r.open() == 0
    assert "Starting from the saved boot" in capsys.readouterr().out
    with open(os.path.join(r.boot, "restore.env")) as f:
        assert f.read() == "root " + r.tree + "/rootfs\n"
    # that load never said it came up, so the next start boots
    assert r.open() == 1


def test_a_card_just_unpacked_takes_only_a_first_boots_save(rig, capsys):
    stock = rig.card("stock", settings=b"FIRST")
    new = rig.card("new", image=_image(pics=(b"X" * 16, b"Y" * 16)))
    rig.saved(stock, fresh=False)
    assert new.open() == 1
    assert "settings or scores changed" in capsys.readouterr().out
    rig.saved(stock, fresh=True)
    os.makedirs(new.nv)                                    # an empty folder is no settings either
    assert new.open() == 0
    assert "only pictures or sounds changed" in capsys.readouterr().out


def test_other_settings_or_a_changed_text_boot_and_say_so(rig, capsys):
    stock = rig.card("stock", settings=b"FIRST")
    rig.saved(stock)
    assert rig.card("b", settings=b"OTHER").open() == 1
    assert "settings or scores changed" in capsys.readouterr().out
    assert rig.card("c", settings=b"FIRST", image=_image(text=b"JELLO")).open() == 1
    assert "Booting: a text or a sound's length changed." in capsys.readouterr().out


def test_the_settings_pages_file_is_part_of_the_boot(rig, monkeypatch, capsys):
    """PAD-2519: the frozen game holds the page's values, so other ones need a boot."""
    monkeypatch.setattr(rig.m.Rig, "facts", lambda self, nv: {"nv": [nv, "x"], "page": [self.page(), "the page changed"]})
    r = rig.card(settings=b"FIRST")
    assert r.page() == ""
    rig.saved(r)
    with open(os.path.join(r.root, "data", "pad_settings.cfg"), "w") as f:
        f.write("hcap1 = 2\n")
    assert r.open() == 1 and "Booting: the page changed" in capsys.readouterr().out
    rig.saved(r)
    assert r.open() == 0


def test_a_boot_that_could_not_be_saved_leaves_nothing(rig, monkeypatch, capsys):
    r = rig.card(settings=b"FIRST")
    rig.saved(r)
    calm = (("", "", ""), 0, False, True)
    monkeypatch.setattr(rig.m.os, "nice", lambda n: 0, raising=False)
    monkeypatch.setattr(rig.m.time, "sleep", lambda s: None)
    monkeypatch.setattr(r, "wait", lambda: (7, calm))
    monkeypatch.setattr(rig.m.shutil, "disk_usage", lambda p: types.SimpleNamespace(free=1 << 40))
    monkeypatch.setattr(rig.m.subprocess, "run",
                        lambda *a, **k: types.SimpleNamespace(returncode=1, stdout=b"criu: no"))
    assert r.keep() == 1
    assert "could not be saved" in capsys.readouterr().out
    assert not os.path.exists(r.boot)


# -- the app -------------------------------------------------------------------
def _wait(until):
    end = time.time() + 5
    while not until() and time.time() < end:
        time.sleep(0.02)
    assert until()


@pytest.fixture
def cgc_runs(monkeypatch):
    """Every rig command the Chicago Gaming tab would run."""
    from pinball_decryptor.webui import emulate_cgc_core as core
    from pinball_decryptor.webui.tabs import emulate_cgc as tab
    seen = []
    monkeypatch.setattr(core, "rig_available", lambda kind=None: True)
    monkeypatch.setattr(core, "platform_ok", lambda: True)
    monkeypatch.setattr(core, "in_box", lambda: False)
    monkeypatch.setattr(core, "rig_cmd_root", lambda *a, **k: seen.append((a, k)) or ["true"])
    monkeypatch.setattr(tab.EmulateCGCTab, "_refuse_off", lambda self: False)
    monkeypatch.setattr(tab.EmulateCGCTab, "_run_streaming", lambda self, *a, **k: 1)
    monkeypatch.setattr(tab.EmulateCGCTab, "slots_refresh", lambda self: None)
    return seen


def test_a_chicago_gaming_start_asks_for_the_saved_boot(cgc_runs, tmp_path):
    img = tmp_path / "MonsterBash103Installer.img"
    img.write_bytes(b"\0" * 510 + b"\x55\xaa")
    with web_app(tmp_path, mfr="cgc") as w:
        assert w.window.service("emulate_cgc").launch_file(str(img))
        _wait(lambda: any(a[0] == "watch.sh" for a, _k in cgc_runs))
    env = next(k["env"] for a, k in cgc_runs if a[0] == "watch.sh")
    assert "PAD_WARM=1" in env


def test_chicago_gaming_saves_and_loads_its_own_slots(cgc_runs, tmp_path, monkeypatch):
    from pinball_decryptor.webui import emulate_cgc_core as core
    game, name = next(iter(core.RIG_TITLES.items()))
    with web_app(tmp_path, mfr="cgc") as w:
        svc = w.window.service("emulate_cgc")
        assert svc._slots_ok()
        svc._slots_cmd(svc.SLOTS_LOAD, game + "/ball2")
        svc._slots_cmd(svc.SLOTS_SAVE, "ball2")
    (load, kw), (save, _kw) = cgc_runs[-2:]
    assert load == ("cgcrestorestate.sh", game + "/ball2") and save == ("cgcsavestate.sh", "ball2")
    assert "PAD_VISIBLE=1" in kw["env"] and "PAD_TITLE=" + name in kw["env"]


def test_pulp_fiction_says_it_has_no_save_states(cgc_runs, tmp_path):
    from pinball_decryptor.webui.tabs import emulate_cgc as tab
    with web_app(tmp_path, mfr="cgc") as w:
        svc = w.window.service("emulate_cgc")
        svc._kind = "cgcpf"                               # as the poll sets it for this card
        w.run(svc._apply, {"wsl": "1"})
        s = w.state("emulate_cgc")
        assert not s["slots_enabled"] and s["slots_sum"] == tab.NO_STATES_PF


def test_a_mac_says_it_has_no_save_states(cgc_runs, tmp_path, monkeypatch):
    """Its container (PAD-2501) has no criu."""
    from pinball_decryptor.webui import emulate_cgc_core as core
    from pinball_decryptor.webui.tabs import emulate_cgc as tab
    monkeypatch.setattr(core, "in_box", lambda: True)
    with web_app(tmp_path, mfr="cgc") as w:
        svc = w.window.service("emulate_cgc")
        w.run(svc._apply, {"wsl": "1", "running": "1", "saves_mtime": "5"})
        s = w.state("emulate_cgc")
        assert not s["slots_enabled"] and s["slots_sum"] == tab.NO_STATES_MAC


def test_the_spike_1_start_asks_for_the_saved_boot():
    with open(os.path.join(ROOT, "pinball_decryptor", "webui", "tabs", "emulate_spike1.py"), encoding="utf-8") as f:
        assert '"PAD_WARM=1"' in f.read()


def test_which_makers_the_matrix_ticks():
    def mfr(key, era=""):
        return types.SimpleNamespace(key=key, current_era=era)
    assert all(spike2.offered(mfr("stern", e)) for e in ("spike1", "spike2", "spike3"))
    assert not spike2.offered(mfr("stern", "sam"))
    assert C.offered(mfr("cgc")) and not C.offered(mfr("jjp"))


def test_the_scripts_ship_with_unix_line_ends():
    for rel in ("cgc_emu/cgcwarm.py", "cgc_emu/cgcsavestate.sh", "cgc_emu/cgcrestorestate.sh",
                "cgc_emu/cgcslots.sh", "cgc_emu/cgcthaw.sh", "spike1_emu/s1warm.py"):
        with open(os.path.join(ROOT, "tools", rel), "rb") as f:
            assert b"\r" not in f.read(), rel


@pytest.mark.skipif(os.name == "nt", reason="runs the rig's shell")
@pytest.mark.parametrize("save,now,marks", [("xx", "xx", 2), ("x", "xx", 3), (None, None, 0), (None, "x", 2)])
def test_loading_a_save_keeps_the_saved_boot_unless_the_service_menu_was_used(tmp_path, save, now, marks):
    """Every named load used to mark the settings as changed, so the next start booted for nothing."""
    import subprocess
    with open(os.path.join(ROOT, "tools", "cgc_emu", "run_game.sh"), encoding="utf-8") as f:
        text = f.read()
    at = text.index('    [ $WARMLOAD = 1 ] || cmp -s "$LOAD/nv/service"')
    rule = text[at:text.index('    [ $WARMLOAD = 1 ] || for f in', at)]
    (tmp_path / "load" / "nv").mkdir(parents=True)
    (tmp_path / "nv").mkdir()
    if save:
        (tmp_path / "load" / "nv" / "service").write_text(save)
    if now:
        (tmp_path / "nv" / "service").write_text(now)
    subprocess.run(["bash", "-c", "WARMLOAD=0 LOAD=%s NV=%s\n%s" % (tmp_path / "load", tmp_path / "nv", rule)], check=False)
    got = tmp_path / "nv" / "service"
    assert (got.stat().st_size if got.exists() else 0) == marks
