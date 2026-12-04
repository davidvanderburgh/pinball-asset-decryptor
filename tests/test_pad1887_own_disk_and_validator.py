"""PAD-1887: a Mac's own SSD was pre-selected as the SD card and a flash
was started on it, and a card whose program the Defaults step changed (the
topper unlock) reached the machine with Stern's validator still on."""

import pytest

from pinball_decryptor.core import drives as D
from pinball_decryptor.core import elevated_flash as EF
from pinball_decryptor.core import rawdevice as R

# diskutil info, trimmed to the lines that matter, from an Apple Silicon
# MacBook Pro: the built-in SDXC slot and the Mac's own SSD.
SDXC_INFO = """
   Device Identifier:         disk8
   Device / Media Name:       Built In SDXC Reader
   Protocol:                  Secure Digital
   Device Location:           Internal
   Removable Media:           Removable
   Disk Size:                 31.9 GB (31914983424 Bytes) (exactly 62333952 512-Byte-Units)
"""
SSD_INFO = """
   Device Identifier:         disk0
   Device / Media Name:       APPLE SSD AP1024Z
   Protocol:                  Apple Fabric
   Device Location:           Internal
   Removable Media:           Fixed
   Disk Size:                 1.0 TB (1000555581440 Bytes) (exactly 1954210120 512-Byte-Units)
"""
ROOT_INFO = """
   Device Identifier:         disk3s1s1
   Part of Whole:             disk3
   APFS Physical Store:       disk0s2
"""
USB_INFO = """
   Device Identifier:         disk4
   Device / Media Name:       Mass Storage Device
   Protocol:                  USB
   Device Location:           External
   Removable Media:           Removable
"""


def test_the_macs_built_in_sd_slot_reads_as_an_sd_card():
    assert D._parse_macos_sd_media(SDXC_INFO)
    assert not D._parse_macos_sd_media(SSD_INFO)
    assert not D._parse_macos_sd_media(USB_INFO)


def test_the_card_in_the_built_in_slot_is_picked(monkeypatch):
    listing = ("/dev/disk0 (internal, physical):\n"
               "/dev/disk8 (internal, physical):\n")
    infos = {"/dev/disk0": SSD_INFO, "/dev/disk8": SDXC_INFO}

    class _R:
        def __init__(self, out):
            self.stdout, self.returncode = out, 0

    def run(args, **_kw):
        return _R(listing if args[1] == "list" else infos[args[2]])
    monkeypatch.setattr(D.subprocess, "run", run)
    drives = D._list_physical_drives_macos()
    card = next(d for d in drives if d.device_path == "/dev/disk8")
    assert card.bus_type == "SD"
    best, conf, _why = D.pick_best_game_ssd(drives, prefer="sd_card")
    assert best is card and conf == "high"


def test_no_card_never_falls_back_to_the_computers_own_disk():
    own = D.PhysicalDrive(device_path="/dev/disk0", model="APPLE SSD AP1024Z",
                          size_bytes=int(1e12), bus_type="SATA")
    best, conf, why = D.pick_best_game_ssd([own], prefer="sd_card")
    assert best is None and conf == "low"
    assert "Refresh" in why


def test_the_dialog_preselects_nothing_without_a_card():
    from pinball_decryptor.webui.write_dialogs import FlashDialog
    own = D.PhysicalDrive(device_path="/dev/disk0", model="APPLE SSD AP1024Z",
                          size_bytes=int(1e12), bus_type="SATA")
    d = FlashDialog.__new__(FlashDialog)
    d.closed, d._enum_id = False, 1
    d.words = {"target_kind": "sd_card", "noun": "SD card"}
    d.drives, d.selected, d.drive_text = [], None, ""
    d.publish = lambda: None
    d._apply_drives(1, [own], D.pick_best_game_ssd([own], prefer="sd_card"))
    assert d.selected is None
    assert "pick the SD card yourself" in d.drive_text


def test_macos_refuses_the_system_disk_and_fixed_internal_disks():
    assert "system" in R._macos_system_disk_reason(SSD_INFO, ROOT_INFO)
    # a fixed internal disk that is not the system's still is not a card
    assert "built-in disk" in R._macos_system_disk_reason(
        SSD_INFO.replace("disk0", "disk1"), ROOT_INFO)
    assert R._macos_system_disk_reason(SDXC_INFO, ROOT_INFO) is None
    assert R._macos_system_disk_reason(USB_INFO, ROOT_INFO) is None
    # nothing read: nothing refused (a probe never blocks a real card)
    assert R._macos_system_disk_reason("", "") is None


def test_a_plain_file_is_never_probed(tmp_path):
    assert R.system_disk_refusal(str(tmp_path / "card.raw")) is None


def test_every_flash_refuses_the_system_disk_before_writing(tmp_path,
                                                            monkeypatch):
    img = tmp_path / "card.raw"
    img.write_bytes(b"\0" * 4096)
    said = "/dev/disk0 is not an SD card: it holds this Mac's system."
    monkeypatch.setattr(R, "system_disk_refusal", lambda _p: said)
    touched = []
    monkeypatch.setattr(R, "device_size", lambda p: touched.append(p))
    monkeypatch.setattr(EF, "_spawn_elevated_helper",
                        lambda *_a: touched.append("prompt"))
    for fn in (R.flash_image_to_device, R.flash_menu_to_device,
               EF.flash_image_with_privileges):
        with pytest.raises(R.FlashError) as e:
            fn(str(img), "/dev/disk0")
        assert str(e.value) == said
    assert touched == []


def test_a_remote_access_only_build_switches_the_validator_off(monkeypatch):
    """Remote access changes system files the validator checks (#6 SF), so a
    build with no asset changes still carries the bypass."""
    from pinball_decryptor.plugins.stern import engine as E

    def nothing(*_a, **_k):
        raise E._NothingToWrite()
    monkeypatch.setattr(E, "_compute_patches", nothing)
    bypass = [(100, b"\x1e\xff\x2f\xe1")]
    seen = []
    monkeypatch.setattr(E, "_empty_build_bypass",
                        lambda f, parts, log: seen.append((f, parts)) or bypass)
    got = E._compute_patches_or_restore(False, lambda *_a: None, "disk", "parts",
                                        "assets", allow_empty=True)
    assert got[0] == bypass and seen == [("disk", "parts")]


def test_putting_remote_access_on_a_card_switches_the_validator_off(monkeypatch):
    from pinball_decryptor.core import remote_setup as RS
    calls = []
    monkeypatch.setattr(RS, "validator_off", lambda p, say: calls.append(p))
    for res in ("done", "already", RS.ASK + "[]"):
        monkeypatch.setattr(RS, "_set_up", lambda *_a, _r=res, **_k: _r)
        assert RS.set_up("card.raw", pad_line="ssh-ed25519 AAAA x") == res
    # asked first (nothing changed yet): the card is left alone
    assert calls == ["card.raw", "card.raw"]


def test_validator_off_never_breaks_on_a_bad_card(tmp_path):
    from pinball_decryptor.core import remote_setup as RS
    bad = tmp_path / "card.raw"
    bad.write_bytes(b"\0" * 4096)
    said = []
    assert RS.validator_off(str(bad), lambda m, *a: said.append(m)) is False
    assert bad.read_bytes() == b"\0" * 4096
    assert said and "GAME VALIDATION ERROR" in said[0]
