"""PAD-2516: custom modes on Pulp Fiction 1.0.2 and 1.0.4, whose program has no names of its own and whose start script
is outside the game folder."""

import os
import struct

import pytest

from pinball_decryptor.core import ssh_cgc as C
from pinball_decryptor.core.card_extras import ExtrasError
from pinball_decryptor.plugins import padrules_modes as RM
from pinball_decryptor.plugins.cgc import remote_access as RA

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MK = RM.maker("cgm").mk()
S = MK.cgcsyms()
PF = "/home/ubuntu/pin"
START = (b"#!/bin/bash\n\ncd /home/ubuntu/pin\nbinary_name=./pin\n/home/ubuntu/spi.sh\n/home/ubuntu/gpio.sh\n\n"
         b"nice -n -20 $binary_name &\n#//sleep 10\n")
VERSIONS = {"1.0.2": "PF102", "1.0.4": "PF104"}


def _program(version, change=None):
    """A program holding only the first bytes of each routine PAD calls."""
    build, base = S.PF_BUILDS[version], 0x8000
    body = bytearray(max(build["code"].values()) + 16 - base)
    for k, a in build["code"].items():
        body[a - base:a - base + 8] = bytes(8) if k == change else bytes.fromhex(build["first"][k])
    head = b"\x7fELF\x01\x01\x01" + bytes(9) + struct.pack("<HHIIIIIHHHHHH", 2, 40, 1, base, 52, 0, 0x5000400, 52, 32, 1,
                                                          40, 0, 0)
    return head + struct.pack("<8I", 1, 84, base, base, len(body), len(body), 5, 4) + bytes(body)


@pytest.mark.parametrize("version", sorted(VERSIONS))
def test_each_version_is_told_by_its_code_and_nothing_else_is(version):
    assert S.pf_version(_program(version)) == version
    for part in S.PF_BUILDS[version]["code"]:
        assert S.pf_version(_program(version, part)) == ""
    assert S.pf_version(b"") == S.pf_version(b"\x7fELF\x01\x01") == ""


@pytest.mark.parametrize("version,label", sorted(VERSIONS.items()))
def test_modes_go_into_their_own_version_only(tmp_path, version, label):
    (tmp_path / "pin").write_bytes(_program(version))
    port, starters = MK.load_port(label), os.path.join(ROOT, "tools", "cgc_emu", "modes", "examples", label)
    assert port["build"] == version
    assert MK.refresh(str(tmp_path), starters, port)
    head = (tmp_path / "pad_mods" / "pad_rules.so" / "include" / "cgr_title.h").read_text(encoding="utf-8").lower()
    assert "0x%x" % S.PF_BUILDS[version]["code"]["LOOP"] in head
    assert MK.refresh(str(tmp_path), None, None) is False
    assert not (tmp_path / "pad_mods" / "pad_rules.so").exists()
    other = next(x for v, x in VERSIONS.items() if v != version)
    with pytest.raises(MK.Refused):
        MK.refresh(str(tmp_path), starters, MK.load_port(other))


@pytest.mark.parametrize("label", sorted(VERSIONS.values()))
def test_a_sound_keeps_its_bank_in_the_engines_16_bits(label):
    ids = MK.load_port(label)["sound_ids"]
    banks = {name: bank for bank, name in MK.PF_BANKS.values()}
    assert ids and max(ids.values()) < 0x8000
    for name, n in ids.items():
        kind, _, number = name.rpartition("_")
        assert (n >> 12, n & 0xFFF) == (banks[kind], int(number))


def test_the_start_script_gets_the_modes_and_loses_them_again():
    on = C.hook_modes(START, True, PF)
    lines = on.split(b"\n")
    at = next(i for i, x in enumerate(lines) if b"pad_rules.so" in x)
    assert lines[at].startswith(b"[ -f /home/ubuntu/pin/pad_rules.so ] && export LD_PRELOAD=")
    assert lines[at + 1] == b"nice -n -20 $binary_name &"
    assert C.hook_modes(on, True, PF) == on and C.hook_modes(on, False, PF) == START
    both = C.hook_start(on, True, PF)                   # the score feed beside them
    assert both.count(b"export LD_PRELOAD=") == 2 and C.hook_modes(both, False, PF) == C.hook_start(START, True, PF)
    with pytest.raises(ExtrasError):
        C.hook_modes(b"#!/bin/sh\n./pin\n", True, PF)


def test_only_pulp_fictions_script_is_writes_to_change():
    assert RA.modes_wanted("pulp_fiction", {"pad_rules.so": "x"}) is True
    assert RA.modes_wanted("pulp_fiction", {"pin": "x"}) is False
    assert RA.modes_wanted("cactus_canyon", {"pad_rules.so": "x"}) is None


class _Fs:
    """A partition of one file, the start script."""
    disk = {}

    def __init__(self, pipeline, image):
        self.staged, self.wrote = {}, 0

    def close(self):
        pass

    def stage(self, name, data):
        self.staged[name] = data
        return name

    def stats(self, paths):
        return {p: "Inode: 9   Type: regular    Mode:  0755   Flags: 0x0\nUser:  1000   Group:  1001   Size: 1\n"
                if p in self.disk else "" for p in paths}

    def run(self, lines, write=False):
        self.wrote += 1
        for ln in lines:
            if ln.startswith("write "):
                self.disk[ln.split()[2]] = self.staged[ln.split()[1].strip('"')]
        return ""

    def read(self, path):
        return self.disk.get(path)


@pytest.mark.parametrize("had,modes,now", [(False, True, True), (True, False, False), (False, False, False)])
def test_write_leaves_the_card_with_the_line_only_when_it_has_modes(monkeypatch, had, modes, now):
    path = C.start_path(PF)
    assert path == "/home/ubuntu/startup.sh"
    monkeypatch.setattr(_Fs, "disk", {path: C.hook_modes(START, had, PF)})
    monkeypatch.setattr(RA, "_Fs", _Fs)
    monkeypatch.setattr(RA, "_script_text", lambda pipe, fs, *a: fs.disk[path])

    class Pipe:
        _written_inodes = set()

        def _log(self, *a):
            pass
    paths = RA.apply(Pipe(), "img", None, "pulp_fiction", {}, PF, modes)
    assert paths == ([path] if had != now else [])
    assert _Fs.disk[path] == C.hook_modes(START, now, PF)
