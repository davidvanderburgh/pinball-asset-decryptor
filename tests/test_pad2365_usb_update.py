"""PAD-2365: a built update goes onto a USB stick under the machine's own name, is read back and compared, and
nothing else on the stick is touched."""
import os
import shutil
import time
import zipfile

import pytest

from pinball_decryptor.core import usb_sticks, usb_update
from pinball_decryptor.core.usb_update import UsbUpdate
from tests.webui_harness import web_app


@pytest.fixture
def stick(tmp_path):
    root = tmp_path / "stick"
    root.mkdir()
    (root / "holiday.jpg").write_bytes(b"mine")
    return usb_sticks.Stick(str(root), "UPDATES", 8 * 10 ** 9, "FAT32")


@pytest.fixture
def built(tmp_path):
    p = tmp_path / "build" / "my build.fun"
    p.parent.mkdir()
    p.write_bytes(os.urandom(3 * (1 << 20) + 777))
    return p


def _files(stick):
    return sorted(os.path.relpath(os.path.join(d, f), stick.path).replace(os.sep, "/")
                  for d, _s, fs in os.walk(stick.path) for f in fs)


def _kinds(plan, stick):
    return [k for k, _w in usb_update.check(plan, stick)]


# ------------------------------------------------------------------ the copy
def test_copies_under_the_machines_name_and_checks_it(stick, built):
    seen = []
    plan = UsbUpdate(str(built), "lab.fun", takes=r"lab\.fun")
    assert usb_update.check(plan, stick) == []
    made = usb_update.copy(plan, stick, lambda step, f: seen.append((step, f)))
    assert made == [os.path.join(stick.path, "lab.fun")]
    assert (open(made[0], "rb").read()) == built.read_bytes()
    assert _files(stick) == ["holiday.jpg", "lab.fun"]
    assert [s for s, f in seen if f == 1.0] == ["copy", "check"]


def test_a_bad_copy_is_taken_off_and_the_old_update_stays(stick, built, monkeypatch):
    old = os.path.join(stick.path, "lab.fun")
    open(old, "wb").write(b"old update")
    real = usb_update.read_back

    def worn(path):
        for i, data in enumerate(real(path)):
            yield (b"\0" + data[1:] if data[:1] != b"\0" else b"\1" + data[1:]) if i == 1 else data
    monkeypatch.setattr(usb_update, "read_back", worn)
    with pytest.raises(usb_update.Refused, match="not the same"):
        usb_update.copy(UsbUpdate(str(built), "lab.fun"), stick)
    assert _files(stick) == ["holiday.jpg", "lab.fun"]
    assert open(old, "rb").read() == b"old update"


@pytest.mark.parametrize("at", ["copy", "check"])
def test_cancel_leaves_nothing_behind(stick, built, at):
    now = []
    with pytest.raises(usb_update.Canceled):
        usb_update.copy(UsbUpdate(str(built), "lab.fun"), stick, lambda step, f: now.append(step),
                        lambda: at in now)
    assert _files(stick) == ["holiday.jpg"]


def test_a_build_that_changes_during_the_copy_is_refused(stick, built):
    def meddle(step, f):
        if step == "copy" and f == 1.0:
            with open(built, "ab") as fh:
                fh.write(b"more")
    with pytest.raises(usb_update.Refused, match="changed"):
        usb_update.copy(UsbUpdate(str(built), "lab.fun"), stick, meddle)
    assert _files(stick) == ["holiday.jpg"]


# ------------------------------------------------------------------ the checks
def test_what_stops_a_copy(stick, built, monkeypatch):
    plan = UsbUpdate(str(built), "lab.fun")
    assert _kinds(UsbUpdate(str(built) + "x", "lab.fun"), stick) == ["err"]
    assert _kinds(UsbUpdate(why="Not this one."), stick) == ["err"]
    monkeypatch.setattr(usb_update.shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(10, 9, 1000))
    assert _kinds(plan, stick) == ["err"]
    open(os.path.join(stick.path, "lab.fun"), "wb").close()
    assert "Delete the old lab.fun" in usb_update.check(plan, stick)[0][1]
    with pytest.raises(usb_update.Refused):
        usb_update.copy(plan, stick)


def test_fat32_cannot_hold_over_4_gb(stick, built, monkeypatch):
    monkeypatch.setattr(usb_update.os.path, "getsize", lambda p, real=os.path.getsize:
                        2 ** 32 if str(p) == str(built) else real(p))
    monkeypatch.setattr(usb_update.shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(2 ** 40, 0, 2 ** 40))
    plan = UsbUpdate(str(built), "lab.fun")
    assert "4 GB" in usb_update.check(plan, stick)[0][1]
    assert _kinds(plan, usb_sticks.Stick(stick.path, "", 0, "exFAT")) == ["warn"]      # only the format


def test_what_is_only_warned_about(stick, built):
    for n in ("pbq-1.upd", "PBQ-2.UPD", "notes.upd"):
        open(os.path.join(stick.path, n), "wb").close()
    plan = UsbUpdate(str(built), "pbq-1.upd", takes=r"pb.*\.upd", like="pbq-queen.upd")
    said = usb_update.check(plan, stick)
    assert [k for k, _ in said] == ["warn", "warn"]
    assert "replaces" in said[0][1] and "PBQ-2.UPD" in said[1][1] and "notes.upd" not in said[1][1]
    odd = usb_update.check(UsbUpdate(str(built), "queen.upd", takes=r"pb.*\.upd", like="pbq-queen.upd"), stick)
    assert "pbq-queen.upd" in odd[0][1]


def test_american_pinball_refuses_a_second_update(stick, tmp_path):
    p = tmp_path / "houdini-gamecode_21.10.25.pkg"
    p.write_bytes(b"x")
    plan = _plan("ap", p)
    open(os.path.join(stick.path, "okto-gamecode_22.09.19.pkg"), "wb").close()         # another game's: no matter
    assert usb_update.check(plan, stick) == []
    open(os.path.join(stick.path, "houdini-inc-gamecode_20.01.01.pkg"), "wb").close()
    kind, words = usb_update.check(plan, stick)[0]
    assert kind == "err" and "houdini-inc-gamecode_20.01.01.pkg" in words and "okto" not in words


def test_the_build_folder_is_the_stick(stick):
    p = os.path.join(stick.path, "lab.fun")
    open(p, "wb").write(b"x")
    assert _kinds(UsbUpdate(p, "lab.fun"), stick) == ["err"]
    assert open(p, "rb").read() == b"x"


def test_a_zip_is_unpacked_into_its_folder(stick, tmp_path):
    z = tmp_path / "totan.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("rel/update/a.bin", b"A" * 5000)
        f.writestr("rel/update/sub/b.bin", b"B")
        f.writestr("rel/readme.txt", b"no")
    plan = UsbUpdate(str(z), "update", folder="update", unpack="rel/update/")
    usb_update.copy(plan, stick)
    assert _files(stick) == ["holiday.jpg", "update/a.bin", "update/sub/b.bin"]
    open(os.path.join(stick.path, "update", "old.bin"), "wb").close()
    assert "update/old.bin" in usb_update.check(plan, stick)[-1][1]


def test_a_zip_cannot_write_outside_the_stick(stick, tmp_path):
    z = tmp_path / "bad.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("update/../../evil.bin", b"x")
    assert _kinds(UsbUpdate(str(z), "update", folder="update", unpack="update/"), stick) == ["err"]


# ------------------------------------------------------------------ the makers
def _plan(maker, built, original=""):
    from pinball_decryptor.core.registry import get_manufacturer, load_plugins
    load_plugins()
    return get_manufacturer(maker).usb_update(str(built), str(original))


@pytest.mark.parametrize("maker, built, original, place", [
    ("ap", "houdini-gamecode_21.10.25-modified.pkg", "houdini-gamecode_21.10.25.pkg", "houdini-gamecode_21.10.25.pkg"),
    ("ap", "tank-gamecode_26.07.27B.pkg", "", "tank-gamecode_26.07.27B.pkg"),
    ("bof", "lab.fun", "", "lab.fun"),
    ("bof", "my dune.fun", "dune.fun", "dune.fun"),
    ("bof", "winchester-modified.fun", "winchester.fun", "winchester.fun"),
    ("pb", "pbq0210G-modified.upd", "pbq0210G.upd", "pbq0210G-modified.upd"),
    ("spooky", "ac-modified.pkg", "ac-gamecode.pkg", "ac-gamecode.pkg"),
    ("spooky", "code_H78-modified.pkg", "code_H78.pkg", "code_H78.pkg"),
    ("spooky", "code_UM.pkg", "", "code_UM.pkg"),
    ("spooky", "rm-gamecode-20220902-modified.pkg", "rm-gamecode-20220902.pkg", "rm-gamecode-20220902.pkg"),
    ("spooky", "2026.07.15-modified.ed", "2026.07.15.ed", "2026.07.15.ed"),
    ("spooky", "v2025.12.01.09-modified.scooby", "v2025.12.01.09.scooby", "v2025.12.01.09.scooby"),
    ("spooky", "x.beetlejuice", "v2026.09.15.11.beetlejuice", "v2026.09.15.11.beetlejuice"),
    ("spooky", "2025.10.08.looney", "", "2025.10.08.looney"),
    ("spooky", "tcm-1_21-modified.pkg", "tcm-1_21.pkg", "tcm-1_21-modified.pkg"),
    ("pedretti", "my sounds.code", "pinball-fh2-10.code", "pinball-fh2-my_sounds.code"),
])
def test_every_maker_gets_the_name_its_machine_looks_for(tmp_path, maker, built, original, place):
    (tmp_path / built).write_bytes(b"x")
    plan = _plan(maker, tmp_path / built, tmp_path / original if original else "")
    assert not plan.why and plan.place == place and plan.steps and plan.fs == ("FAT32",)
    if plan.takes:
        import re
        assert re.fullmatch(plan.takes, plan.name, re.I) and re.fullmatch(plan.takes, plan.like or plan.name, re.I)


@pytest.mark.parametrize("extra, name", [("start", "TBL-v1.16.zip"), ("pinmame/pinmamep.exe", "BOP2-v1.16.zip")])
def test_dutch_pinball_names_the_game_and_the_version_inside(tmp_path, extra, name):
    z = tmp_path / "lebowski.zip"
    with zipfile.ZipFile(z, "w") as f:
        for n in ("delta", "assets/a.cdmd", extra):
            f.writestr("1.16/" + n, b"1.15")
    plan = _plan("dp", z)
    assert plan.name == name and plan.unpack is None and "1.16" in plan.steps[-1]
    assert _plan("dp", tmp_path / "aaiw.img").why


def test_arabian_nights_goes_on_unpacked(tmp_path):
    from pinball_decryptor.plugins.pedretti.formats import TOTAN_MARKS
    z = tmp_path / "totan.zip"
    with zipfile.ZipFile(z, "w") as f:
        for n in TOTAN_MARKS:
            f.writestr("rel/" + n, b"x")
    plan = _plan("pedretti", z)
    assert (plan.folder, plan.unpack) == ("update", "rel/update/")


@pytest.mark.parametrize("maker, name", [("bof", "bon-jovi_2026.05.01.fun"), ("bof", "who.fun"), ("spooky", "DOM_v6.zip"),
                                         ("spooky", "who.txt")])
def test_updates_that_cannot_go_on_a_stick_say_why(tmp_path, maker, name):
    (tmp_path / name).write_bytes(b"x")
    assert _plan(maker, tmp_path / name).why


def test_spooky_no_longer_gives_other_games_the_rick_and_morty_name():
    from pinball_decryptor.plugins.spooky.games import USB_NAMING
    assert ".pkg" not in USB_NAMING


# ------------------------------------------------------------------ the window
def _wait(w, pred, timeout=15):
    end = time.time() + timeout
    while time.time() < end and not pred():
        w.drain()
        time.sleep(0.05)
    assert pred()


def test_the_window_copies_a_build(tmp_path, stick, monkeypatch):
    plugged = []
    monkeypatch.setattr(usb_sticks, "list_sticks", lambda: list(plugged))
    original = tmp_path / "lab.fun"
    original.write_bytes(b"x")
    out = tmp_path / "out"
    out.mkdir()
    with web_app(tmp_path, mfr="bof") as w:
        w.call("ui.set", "extract", "input", str(original))
        w.call("ui.set", "write", "output", str(out))
        w.call("ui.set", "write", "filename", "my labyrinth.fun")
        w.drain()
        svc = w.window.service("write")
        s = w.state("write")
        assert s["usb_cap"] and not s["usb_ready"] and w.run(svc.usb_open) is False
        build = svc._target_write_path()
        with open(build, "wb") as f:
            f.write(os.urandom(100000))
        w.run(svc._sync_buttons)
        assert w.run(svc.usb_open) is True
        d = w.state("write")["usb_dlg"]
        assert d["place"] == "lab.fun" and not d["can"] and d["stick"] == ""
        assert w.run(svc.usb_copy) is False
        plugged.append(stick)
        w.run(svc.usb_refresh)
        d = w.state("write")["usb_dlg"]
        assert d["can"] and d["stick"] == stick.path
        assert w.run(svc.usb_copy) is True
        _wait(w, lambda: w.state("write")["usb_dlg"]["phase"] == "done")
        assert open(os.path.join(stick.path, "lab.fun"), "rb").read() == open(build, "rb").read()
        assert w.run(svc.usb_copy) is False
        assert w.run(svc.usb_close) is True and w.state("write")["usb_dlg"] is None


def test_no_button_where_machines_do_not_update_from_a_stick(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        assert w.state("write")["usb_cap"] is False


# ----------------------------------------------------------- Stern SAM (PAD-2511)
@pytest.fixture
def stern():
    from pinball_decryptor.core.registry import get_manufacturer
    mfr = get_manufacturer("stern")
    yield mfr
    mfr.set_era("")


@pytest.mark.parametrize("built, original, place", [
    ("MTL170-modified.BIN", "MTL170.BIN", "MTL170.BIN"),
    ("mine.bin", "sman_261a.bin", "sman_261a.bin"),
    ("mine.bin", "mtl_170.ebi", "mtl_170.bin"),
    ("STLE0161.bin", "", "STLE0161.bin"),
])
def test_a_sam_build_goes_on_under_sterns_name(tmp_path, stern, built, original, place):
    stern.set_era("sam")
    (tmp_path / built).write_bytes(b"x")
    assert usb_update.offered(stern)
    plan = stern.usb_update(str(tmp_path / built), str(tmp_path / original) if original else "")
    assert not plan.why and plan.place == place and plan.fs == ("FAT32",) and not plan.unpack
    said = " ".join(plan.steps)
    assert place in said and "DIP switch 8" in said and "UPDATE COMPLETE!" in said


def test_a_sam_zip_original_gives_the_name_inside_it(tmp_path, stern, monkeypatch):
    from pinball_decryptor.plugins.pinmame_classic import sam
    monkeypatch.setattr(sam, "MIN_BIN_SIZE", 1)
    z = tmp_path / "mtl_170.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("readme.txt", b"x")
        f.writestr("update/MTL170.BIN", b"x" * 100)
    built = tmp_path / "mtl_170-modified.bin"
    built.write_bytes(b"x")
    stern.set_era("sam")
    monkeypatch.setattr("pinball_decryptor.plugins.stern.manufacturer._sam_identify",
                        lambda p: sam.SamMatch("metallica", "mtl_170", "update/MTL170.BIN", True, "Metallica"))
    assert stern.usb_update(str(built), str(z)).name == "MTL170.BIN"


@pytest.mark.parametrize("era", ["spike2", "spike1", "spike3", "whitestar"])
def test_the_other_stern_eras_have_no_stick_copy(tmp_path, stern, era):
    from pinball_decryptor.webui import shellx_get
    built = tmp_path / "game.bin"
    built.write_bytes(b"x")
    stern.set_era(era)
    assert not usb_update.offered(stern) and stern.usb_update(str(built), "") is None
    assert shellx_get.puts_on(stern, str(built)) == ([], "")


def test_a_spike_card_is_not_offered_while_sam_is_picked(tmp_path, stern):
    """My machines asks the same plugin, whatever era the window last had."""
    from pinball_decryptor.webui import shellx_get
    stern.set_era("sam")
    for name in ("primus-1_03_0.zip", "jaws_le-1_01_0.raw", "turtles.spk"):
        (tmp_path / name).write_bytes(b"x")
        assert shellx_get.puts_on(stern, str(tmp_path / name)) == ([], "")


def test_the_button_follows_the_stern_era(tmp_path, stick, monkeypatch):
    monkeypatch.setattr(usb_sticks, "list_sticks", lambda: [stick])
    original = tmp_path / "MTL170.BIN"
    original.write_bytes(b"x")
    out = tmp_path / "out"
    out.mkdir()
    with web_app(tmp_path, mfr="stern") as w:
        assert w.state("write")["usb_cap"] is False
        w.call("ui.set_era", "sam")
        w.drain()
        assert w.state("write")["usb_cap"] is True
        w.call("ui.set", "extract", "input", str(original))
        w.call("ui.set", "write", "output", str(out))
        w.call("ui.set", "write", "filename", "loud.bin")
        w.drain()
        svc = w.window.service("write")
        build = svc._target_write_path()
        with open(build, "wb") as f:
            f.write(os.urandom(100000))
        w.run(svc._sync_buttons)
        assert w.run(svc.usb_open) is True
        d = w.state("write")["usb_dlg"]
        assert d["place"] == "MTL170.BIN" and d["picked"]
        assert w.run(svc.usb_copy) is True
        _wait(w, lambda: w.state("write")["usb_dlg"]["phase"] == "done")
        with open(os.path.join(stick.path, "MTL170.BIN"), "rb") as a, open(build, "rb") as b:
            assert a.read() == b.read()
        w.run(svc.usb_close)
        w.call("ui.set_era", "spike2")
        w.drain()
        assert w.state("write")["usb_cap"] is False
