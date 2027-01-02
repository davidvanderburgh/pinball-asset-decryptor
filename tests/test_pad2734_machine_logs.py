"""PAD-2734: Save machine logs for every maker whose machine keeps its logs on a card or drive."""
import fnmatch
import json
import os
import re
import struct
import zipfile

import pytest

from pinball_decryptor.core import card_logs, elevated_flash, machine_care, registry
from pinball_decryptor.core.rawdevice import FlashError

registry.load_plugins()
MAKERS = ("jjp", "pb", "dp", "spooky", "ap", "bof", "cgc", "pedretti")
ROOT = {"/etc/fstab": b"LABEL=x / ext4", "/usr/bin/x": b"x"}


class _E:
    def __init__(self, path, is_dir, data=b"", link=None):
        self.path, self.name, self.is_dir = path, path.rsplit("/", 1)[-1], is_dir
        self.size, self.is_symlink, self.link_target = len(data), link is not None, link


class _P:
    def __init__(self, index, browsable=True):
        self.index, self.browsable = index, browsable


class _Img:
    """A drive: [{path: bytes, or the target of a link, or None for an empty folder}] a partition; None = locked."""

    def __init__(self, parts, **kw):
        self.parts = parts
        self.__dict__.update(kw)

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        pass

    def partitions(self):
        return [_P(i, p is not None) for i, p in enumerate(self.parts)]

    def list_dir(self, part, path="/"):
        base, out = path.rstrip("/") + "/", {}
        for f, data in self.parts[part].items():
            if f.startswith(base):
                name, _s, rest = f[len(base):].partition("/")
                link = data if isinstance(data, str) and not rest else None
                out.setdefault(name, _E(base + name, bool(rest) or data is None,
                                        data if isinstance(data, bytes) and not rest else b"", link))
        if not out:
            raise FileNotFoundError(path)
        return list(out.values())

    def preview(self, part, path, cap=None):
        return self.parts[part][path]


def _save(monkeypatch, tmp_path, maker, parts, **kw):
    monkeypatch.setattr(card_logs, "_open", lambda *_a: (_Img(parts, **kw), "The Maker"))
    path, said = str(tmp_path / "logs.zip"), []
    n = card_logs.save("drive", path, maker=maker, log=lambda t, *_a: said.append(t))
    with zipfile.ZipFile(path) as z:
        got = {i: z.read(i) for i in z.namelist()}
    assert n == len(got) - 1
    return got, got.pop("contents.txt").decode(), " ".join(said)


def _journal(when):
    return b"LPKSHHRH" + b"\0" * 184 + struct.pack("<Q", when) + b"\0" * 60


# ---- which makers --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("maker", MAKERS)
def test_the_maker_offers_it_and_says_where_its_logs_are(maker):
    assert registry.get_manufacturer(maker).capabilities.card_logs
    place = card_logs.PLACES[maker]
    assert place.paths and place.marks


@pytest.mark.parametrize("maker", sorted(set(MAKERS) - {"pedretti"}))
def test_every_log_the_network_tab_gets_is_read_off_the_drive_too(maker):
    listed = re.sub(r"\$\(find (\S+) -type f 2>/dev/null\)", r"\1/**", machine_care.PROFILES[maker]["logs"])
    words = re.search(r"for f in (.*?); *do", listed).group(1).replace('"', "").split()
    missing = []
    for w in words:
        if w.startswith(("/run/", "/var/run/", "/tmp/")):       # in memory: gone when the machine is off
            continue
        w = re.sub(r"^\$G/", "GAME/", w)
        have = card_logs.PLACES[maker].paths
        if not any(p == w or fnmatch.fnmatchcase(w, p) or (w.startswith("GAME/") and p.endswith("/*/" + w[5:]))
                   for p in have):
            missing.append(w)
    assert not missing


# ---- finding them --------------------------------------------------------------------------------------------------------
def test_a_log_partition_no_mount_table_names_is_found(monkeypatch, tmp_path):
    got, _c, said = _save(monkeypatch, tmp_path, "pb", [
        {"/kernel": b"k"}, dict(ROOT, **{"/game/alien/pad/vm/padvm.log": b"vm", "/mnt/log": None}), {"/pinprog.log": b"rules"}])
    assert got == {"mnt/log/pinprog.log": b"rules", "game/alien/pad/vm/padvm.log": b"vm"}
    assert "score feed" not in said


def test_a_log_at_the_top_of_the_system_partition_is_not_taken_for_a_mounted_one(monkeypatch, tmp_path):
    got, _c, _s = _save(monkeypatch, tmp_path, "pb", [dict(ROOT, **{"/stray.log": b"x", "/game/alien/x": b"x"})])
    assert got == {}


def test_two_systems_on_one_drive_keep_both_logs(monkeypatch, tmp_path):
    half = lambda t: dict(ROOT, **{"/jjpe/x": b"x", "/var/log/syslog": t})      # noqa: E731
    got, _c, _s = _save(monkeypatch, tmp_path, "jjp", [half(b"A"), half(b"B")])
    assert got == {"var/log/syslog": b"A", "partition 2/var/log/syslog": b"B"}


@pytest.mark.parametrize("target", ["/home/game", "home/game"])
def test_a_folder_that_is_a_link_is_followed_and_keeps_its_name(monkeypatch, tmp_path, target):
    got, _c, _s = _save(monkeypatch, tmp_path, "spooky", [
        dict(ROOT, **{"/game": target}), {"/game/logs/rm.log": b"rm", "/me/.bash_history": b"secret"}])
    assert got == {"game/logs/rm.log": b"rm"}


def test_links_in_a_circle_end(monkeypatch, tmp_path):
    got, _c, _s = _save(monkeypatch, tmp_path, "spooky", [dict(ROOT, **{"/game": "/home/game", "/home/game": "/game"})])
    assert got == {}


def test_nothing_private_is_taken(monkeypatch, tmp_path):
    private = {p: b"secret" for p in (
        "/var/log/auth.log", "/var/log/wtmp", "/root/.bash_history", "/etc/wpa_supplicant.conf", "/etc/shadow",
        "/etc/NetworkManager/system-connections/home", "/var/log/journal/a/user-1000.journal")}
    for maker, place in card_logs.PLACES.items():
        mark = {place.marks[0] + "/x": b"x"}
        got, listed, _s = _save(monkeypatch, tmp_path, maker, [dict(ROOT, **private, **mark)])
        assert b"secret" not in got.values() and "auth" not in listed, maker


def test_the_newest_journals_are_copied_whole(monkeypatch, tmp_path):
    big = _journal(900) + b"j" * (card_logs.FILE_MAX + 1)
    d = "/var/log/journal/"
    got, listed, _s = _save(monkeypatch, tmp_path, "dp", [dict(ROOT, **{
        d + "new/system.journal": big, d + "new/system@1-2-0b.journal": b"older", d + "new/system@1-1-0a.journal": b"oldest",
        d + "was/system.journal": _journal(5), "/home/dp/game/run.log": b"r"})])
    assert set(got) == {"home/dp/game/run.log", "var/log/journal/new/system.journal", "var/log/journal/new/system@1-2-0b.journal"}
    assert got["var/log/journal/new/system.journal"] == big
    assert "journalctl --file" in listed


def test_a_long_system_log_gives_its_end(monkeypatch, tmp_path):
    got, listed, _s = _save(monkeypatch, tmp_path, "cgc", [
        dict(ROOT, **{"/var/log/syslog": b"a" * card_logs.FILE_MAX + b"end"}), {"/emmc.img": b"x"}])
    assert got["var/log/syslog"].endswith(b"end") and len(got["var/log/syslog"]) == card_logs.FILE_MAX
    assert "only its last" in listed


# ---- Spike 3 -------------------------------------------------------------------------------------------------------------
def test_a_spike_3_card_gives_its_dump_named_as_on_the_machine(monkeypatch, tmp_path):
    got, _c, said = _save(monkeypatch, tmp_path, "stern", [
        None, dict(ROOT, **{"/dump": "/connectivity/dump/", "/connectivity": None}),
        {"/dump/mode.log": b"mode", "/dump/log/game.log": b"game"}], spike3=True)
    assert got == {"dump/mode.log": b"mode", "dump/log/game.log": b"game"}
    assert "score feed" not in said


def test_a_spike3_multiboot_card_gives_the_boot_menus_log(monkeypatch, tmp_path):
    """PAD-2793: the menu logs on the machine's own /data partition, with the start before kept beside it."""
    got, _c, _s = _save(monkeypatch, tmp_path, "stern", [
        None, dict(ROOT, **{"/dump": "/connectivity/dump/", "/connectivity": None}),
        {"/padselect.log": b"s3bus: no board answers", "/padselect.log.1": b"before", "/nv/settings": b"own"},
        {"/dump/mode.log": b"mode"}], spike3=True)
    assert got == {"data/padselect.log": b"s3bus: no board answers", "data/padselect.log.1": b"before",
                   "dump/mode.log": b"mode"}


def test_a_locked_spike_3_card_says_to_add_the_key(monkeypatch, tmp_path):
    with pytest.raises(FlashError, match="locked: no Spike 3 key for this card .add it on the Extract tab"):
        _save(monkeypatch, tmp_path, "stern", [None, None], spike3=True,
              spike3_locked="no Spike 3 key for this card (add it on the Extract tab)")


def test_the_card_opens_with_the_key_file_it_is_given(monkeypatch, tmp_path):
    from pinball_decryptor.plugins.stern import explorer, spike3, spike3_keys
    monkeypatch.setenv("PAD_SPIKE3_KEYFILE", "")
    monkeypatch.setenv("USERPROFILE", str(tmp_path))            # a home folder with no key: the elevated helper's
    monkeypatch.setenv("HOME", str(tmp_path))
    keyfile = tmp_path / "elsewhere.json"
    keyfile.write_text(json.dumps({"otp_keyfile": "ab" * 32}))
    part = {"index": 5, "start_lba": 8, "sectors": 8, "ptype": 0x83, "luks": True}
    monkeypatch.setattr(spike3, "parse_partitions", lambda _f: [part])
    monkeypatch.setattr(spike3, "is_spike3_card_parts", lambda _p: True)
    asked = []

    def unlock(_f, _p, ks, role=None):
        asked.append(isinstance(ks, spike3_keys.Spike3KeySource) and ks.has_any())
        raise OSError("not a real card")
    monkeypatch.setattr(spike3, "open_partition_ext4", unlock)
    card = tmp_path / "card.raw"
    card.write_bytes(b"\0" * 16384)
    stern = registry.get_manufacturer("stern")
    stern.open_for_card_logs(str(card), str(keyfile)).close()
    assert asked == [True]
    with stern.open_for_card_logs(str(card)) as img:
        assert asked == [True] and "add it on the Extract tab" in img.spike3_locked


# ---- what it says when there is nothing ----------------------------------------------------------------------------------
def test_a_drive_from_another_computer_is_refused(monkeypatch, tmp_path):
    for maker in MAKERS:
        with pytest.raises(FlashError, match="doesn't look like the drive out of a The Maker machine"):
            _save(monkeypatch, tmp_path, maker, [dict(ROOT, **{"/var/log/syslog": b"mine"})])
    assert not os.path.exists(tmp_path / "logs.zip")


def test_a_drive_that_cannot_be_opened_says_so(monkeypatch, tmp_path):
    with pytest.raises(FlashError, match="nothing on this drive can be opened"):
        _save(monkeypatch, tmp_path, "spooky", [None])


def test_the_right_drive_with_no_logs_yet_lists_where_pad_looked(monkeypatch, tmp_path):
    got, listed, _s = _save(monkeypatch, tmp_path, "ap", [dict(ROOT, **{"/game": None})])
    assert got == {} and "written no logs" in listed and "/game/log.txt*" in listed


def test_the_run_says_when_there_were_none(monkeypatch):
    from pinball_decryptor.core.pipeline_base import CardLogsPipeline
    done = []
    monkeypatch.setattr(elevated_flash, "save_card_logs_with_privileges", lambda *_a, **_k: 0)
    nop = lambda *_a, **_k: None                                # noqa: E731
    CardLogsPipeline("d", "x.zip", nop, nop, nop, lambda ok, text: done.append((ok, text)), maker="ap").run()
    assert done[0][0] and "written no logs" in done[0][1]


# ---- the elevated read ---------------------------------------------------------------------------------------------------
def test_the_elevated_read_carries_the_maker_and_the_key_files_path(monkeypatch, tmp_path):
    job, asked = {}, []

    def spawn(ipc):
        with open(os.path.join(ipc, elevated_flash._JOB), encoding="utf-8") as f:
            job.update(json.load(f))
        monkeypatch.setattr(card_logs, "save", lambda *a, **k: asked.append((a, k["maker"], k["keyfile"])) or 3)
        elevated_flash.run_helper_main(["--flash-helper", ipc])
        return object()
    monkeypatch.setattr(elevated_flash, "is_admin", lambda: False)
    monkeypatch.setattr(elevated_flash, "is_device_path", lambda _p: True)
    monkeypatch.setattr(elevated_flash, "_spawn_elevated_helper", spawn)
    monkeypatch.setattr(elevated_flash, "_relay_until_done",
                        lambda _run, ipc, **_k: elevated_flash._read_json(os.path.join(ipc, elevated_flash._RESULT)))
    res = elevated_flash.save_card_logs_with_privileges("/dev/sdx", "out.zip", maker="stern", keyfile="/home/me/key.json")
    assert (job["maker"], job["keyfile"]) == ("stern", "/home/me/key.json")
    assert asked == [(("/dev/sdx", "out.zip"), "stern", "/home/me/key.json")] and res == {"ok": True, "written": 3}


# ---- the button ----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("maker, noun, shown", [
    ("pb", "SSD", 2), ("spooky", "SSD or SD card", 2), ("pedretti", "SD card", 1), ("jjp", "SSD", 2)])
def test_the_dialog_asks_for_what_that_maker_uses(tmp_path, monkeypatch, maker, noun, shown):
    from pinball_decryptor.core import drives
    from tests.test_webui_extract import _settle, web_app
    found = [drives.PhysicalDrive(device_path="\\\\.\\PHYSICALDRIVE%d" % n, model=m, size_bytes=size, bus_type="USB")
             for n, m, size in ((8, "Generic SD Reader", 31914983424), (9, "USB SATA Adapter", 500107862016))]
    monkeypatch.setattr(drives, "list_physical_drives", lambda *_a, **_k: list(found))
    with web_app(tmp_path, mfr=maker) as w:
        st = w.state("extract")
        assert st["card_logs"] is True and st["logs_noun"] == noun
        w.call("extract.open_read_card", True)
        for _ in range(100):
            _settle(w)
            if not w.state("extract")["rc"]["detecting"]:
                break
        rc = w.state("extract")["rc"]
        assert rc["noun"] == noun and len(rc["drives"]) == shown
