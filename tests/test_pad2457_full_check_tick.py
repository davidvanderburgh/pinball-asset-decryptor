"""PAD-2457: "Check the whole card" from the flash dialog down to the write.

A tick that got lost on the way would look exactly like one that worked, so
each hand-over is pinned: dialog, build then flash, the pipelines, the elevated
helper.  Nothing here touches a real card."""
import importlib
import json
import os

import pytest

from pinball_decryptor.core import drives as drv
from pinball_decryptor.core import elevated_flash as ef
from pinball_decryptor.core import rawdevice as rd
from pinball_decryptor.core import registry
from tests.test_flash_keep_data import (FAKE_DEVICE, FAKE_IMG, FLASHERS,
                                        _card, _open)
from tests.test_webui_write import fake_drives, recorder, wait_for
from tests.webui_harness import web_app

CARD = r"\\.\PhysicalDrive9"


def _job(monkeypatch, **k):
    seen = {}
    monkeypatch.setattr(ef, "is_admin", lambda: False)
    monkeypatch.setattr(ef, "is_device_path", lambda p: True)

    def _spawn(ipc):
        with open(os.path.join(ipc, "job.json"), encoding="utf-8") as f:
            seen.update(json.load(f))
        return None                         # "could not elevate": stop here
    monkeypatch.setattr(ef, "_spawn_elevated_helper", _spawn)
    with pytest.raises(rd.FlashError):
        ef.flash_image_with_privileges(FAKE_IMG, FAKE_DEVICE, **k)
    return seen


@pytest.mark.parametrize("menu_only", [False, True])
def test_the_parent_writes_it_into_the_job(monkeypatch, menu_only):
    seen = _job(monkeypatch, full_check=True, menu_only=menu_only)
    assert seen["full_check"] is True and seen["menu_only"] is menu_only
    assert _job(monkeypatch)["full_check"] is False


def test_network_settings_alone_do_not_ask_to_keep_the_cards_data(monkeypatch):
    seen = _job(monkeypatch, network={"ssid": "x"})
    assert seen["keep_data"] is False and seen["network"] == {"ssid": "x"}


@pytest.mark.parametrize("asked", [True, False])
def test_the_helper_hands_it_to_the_write(tmp_path, monkeypatch, asked):
    img, card = _card(tmp_path / "img.raw"), _card(tmp_path / "card.raw")
    ipc = tmp_path / "ipc"
    ipc.mkdir()
    (ipc / "job.json").write_text(json.dumps(
        {"image": img, "device": card, "verify": True, "menu_only": False,
         "keep_data": False, "full_check": asked}), encoding="utf-8")
    seen = {}
    monkeypatch.setattr(ef, "flash_image_to_device",
                        lambda *a, **k: seen.update(k) or 1)
    assert ef.run_helper_main(["x", "--flash-helper", str(ipc)]) == 0
    assert seen.get("full_check", False) is asked


def test_who_offers_it():
    assert {m.key: m.flash_full_check for m in FLASHERS
            if m.flash_full_check} == {
        "stern": "card", "cgc": "card", "spooky": "card", "jjp": "stick"}


@pytest.mark.parametrize("key, module, name, kwargs, arg, passed", [
    ("stern", "pinball_decryptor.plugins.stern.manufacturer",
     "SternFlashImagePipeline", {}, "full_check", True),
    ("cgc", "pinball_decryptor.plugins.cgc.manufacturer",
     "FlashImagePipeline", {}, "full_check", True),
    ("stern", "pinball_decryptor.plugins.stern.manufacturer",
     "SternFlashImagePipeline", {"verify": False}, "full_check", False),
    ("jjp", "pinball_decryptor.plugins.jjp.usbstick",
     "UsbStickPreparePipeline", {}, "write_all", True),
])
def test_start_flash_image_hands_it_on(tmp_path, monkeypatch, key, module,
                                       name, kwargs, arg, passed):
    made = []

    class _Pipe:
        def __init__(self, *args, **kw):
            made.append(kw)

        def run(self):
            pass

        def cancel(self):
            pass

    monkeypatch.setattr(importlib.import_module(module), name, _Pipe)
    with web_app(tmp_path, mfr=key) as w:
        try:
            w.run(lambda: w.app._start_flash_image(
                FAKE_IMG, FAKE_DEVICE, full_check=True, **kwargs))
            assert len(made) == 1
            assert bool(made[0].get(arg, False)) is passed
        finally:
            def _reset():
                w.app._active_mode = None
                w.window.set_running(False, mode="write")
            w.run(_reset)


def test_build_then_flash_carries_it(tmp_path, monkeypatch):
    with web_app(tmp_path, mfr="stern") as w:
        app = w.app
        seen = {}
        monkeypatch.setattr(app, "_start_write", lambda **k: seen.update(k))
        w.run(lambda: app._on_build_flash_request(FAKE_IMG, FAKE_DEVICE,
                                                  full_check=True))
        assert seen["chain_flash_full_check"] is True
        assert "chain_flash_keep_data" not in seen

        import pinball_decryptor.app as app_mod
        flashed = []
        monkeypatch.setattr(app, "_start_flash_image",
                            lambda *a, **k: flashed.append((a, k)))
        monkeypatch.setattr(app_mod.messagebox, "showinfo",
                            lambda *a, **k: None)

        def _go():
            app._active_mode = "write"
            app._chain_flash_after_build = (FAKE_DEVICE, FAKE_IMG, True,
                                            False, True)
            app._on_done(True, "built.")
        w.run(_go)
        assert wait_for(w, lambda: flashed, timeout=3)
        assert flashed == [((FAKE_IMG, FAKE_DEVICE),
                            {"verify": True, "full_check": True})]


def test_dialog_tick_is_off_each_time_and_reaches_the_flash(tmp_path,
                                                            monkeypatch):
    image = tmp_path / "backup.raw"
    image.write_bytes(b"\0" * 2048)
    with web_app(tmp_path, mfr="stern") as w:
        flashes = recorder(w, "on_flash_image")
        f = _open(w, tmp_path, monkeypatch, changed=False)
        assert f["full_offered"] and f["full_enabled"]
        assert f["full_check"] is False
        assert f["full_label"].startswith("Check the whole card")
        w.call("write.flash_set", "image_path", str(image))
        w.call("write.flash_set", "full_check", True)
        assert w.state("write")["flash_dlg"]["full_check"] is True
        w.answers += ["yes", "yes"]           # Nothing modified, Erase
        assert w.call("write.flash_start") is True
        assert flashes == [((str(image), CARD),
                            {"menu_only": False, "full_check": True})]
        w.call("write.primary")
        assert wait_for(w, lambda: w.state("write")["flash_dlg"])
        assert w.state("write")["flash_dlg"]["full_check"] is False
        w.call("write.flash_close")


def test_skip_verify_switches_it_off(tmp_path, monkeypatch):
    with web_app(tmp_path, mfr="stern") as w:
        builds = recorder(w, "on_build_flash")
        f = _open(w, tmp_path, monkeypatch, changed=True)
        w.call("write.flash_set", "full_check", True)
        w.call("write.flash_set", "skip_verify", True)
        s = w.state("write")["flash_dlg"]
        assert s["full_check"] is False and s["full_enabled"] is False
        w.answers.append("yes")
        assert w.call("write.flash_start") is True
        assert builds == [((f["build_path"], CARD), {"verify": False})]


def test_the_jjp_stick_has_its_own_wording(tmp_path, monkeypatch):
    fake_drives(monkeypatch, [drv.PhysicalDrive(
        device_path=r"\\.\PhysicalDrive3", model="USB Stick",
        size_bytes=32 * 10 ** 9, bus_type="USB")])
    with web_app(tmp_path, mfr="jjp") as w:
        w.call("write.primary")
        assert wait_for(w, lambda: w.state("write")["flash_dlg"])
        w.call("write.flash_set", "full_check", True)
        f = w.state("write")["flash_dlg"]
        assert f["full_offered"] and f["full_check"] is True
        assert "stick" in f["full_label"]
        w.call("write.flash_close")
