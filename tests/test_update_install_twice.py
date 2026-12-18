"""Simon (2026-12-17): a Stern update downloaded over Insider Connected restarted a Godzilla on a PAD card every 10.7
minutes. The game program asks for the install by itself when the operator's UPDATE AUTO/MANUAL is "install
automatically" (Stern's default); a Write now turns that one comparison off (plugins/stern/auto_update.py), and the
update guard (core/update_guard.py) installs the update only when INSTALL is pressed twice in the service menu.

These run the guard's own lines in a real shell, with the machine's folders in a scratch folder and the screen,
the game and the USB drives stood in for."""
import os
import shutil
import struct
import subprocess

import pytest

from pinball_decryptor.core import update_guard as U
from pinball_decryptor.plugins.stern import auto_update as AU

GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"

#: the guard's lines up to (not including) its last call, which ends the script
BODY = "\n".join(U.GUARD_LINES[:-2])

#: the machine, stood in for: the screen writes to a file, the game is never stopped, no USB drive is in, no waits,
#: and the clock reads the file "now" (hexdump: Git bash has none; the machine's BusyBox one was checked by hand;
#: stat -c: a Mac's BSD stat has no -c, so the size comes from wc there)
STANDINS = r'''
pad_print() { echo "$1" >> "$R/screen"; }
pad_tell() { echo "$1" >> "$R/screen"; pad_dp=pad_print; }
pad_back() { echo back >> "$R/screen"; }
mount() { return 1; }
umount() { :; }
sleep() { :; }
date() { if [ "$1" = "+%s" ]; then cat "$R/now"; else echo "Thu Dec 17 12:00:00 UTC 2026"; fi; }
command -v hexdump >/dev/null 2>&1 || hexdump() { od -An -tx1 | tr -d ' \n'; }
stat -L -c %s / >/dev/null 2>&1 || stat() { for a; do f=$a; done; [ -e "$f" ] && wc -c < "$f" | tr -d ' '; }
'''


def _bash():
    if os.name == "nt":
        return GIT_BASH if os.path.isfile(GIT_BASH) else None
    return shutil.which("bash")


def _unix(p):
    w = str(p).replace("\\", "/")
    if os.name == "nt" and w[1:2] == ":":
        w = "/" + w[0].lower() + w[2:]
    return w


class Machine:
    """A scratch machine: /connectivity, /dump, /games and the guard's programs list under one folder."""

    def __init__(self, tmp_path):
        self.root = tmp_path
        for d in ("connectivity/update", "dump", "games/godzilla_le"):
            (tmp_path / d).mkdir(parents=True)
        self.program = tmp_path / "games" / "godzilla_le" / "game"
        # a stand-in program: the changed comparison at offset 64
        self.program.write_bytes(b"\0" * 64 + bytes([AU.NEVER, 0x00, 0x50, 0xe3]) + b"\0" * 60)
        self.now = 1_000_000

    def listed(self, word=None):
        w = word or bytes([AU.NEVER, 0x00, 0x50, 0xe3])
        (self.root / "programs").write_text(
            "%s/games/godzilla_le/game %d 64 %s\n" % (_unix(self.root), self.program.stat().st_size, w.hex()),
            newline="\n")

    def download(self, ask=True):
        (self.root / "connectivity/update/godzilla_le-1_17_0_spike2.spk.003.000").write_bytes(b"spk")
        if ask:
            (self.root / "connectivity/update/UPDATE_REQUESTED").write_text("Y 0 0\n")

    def asked(self):
        return (self.root / "connectivity/update/UPDATE_REQUESTED").exists()

    def screen(self):
        p = self.root / "screen"
        return p.read_text() if p.exists() else ""

    def log(self):
        p = self.root / "dump/pad-update-guard.log"
        return p.read_text() if p.exists() else ""

    def power_up(self, bash, minutes_later=0):
        """One power-up's guard: its return code (0 = Stern's updater runs)."""
        self.now += minutes_later * 60
        (self.root / "now").write_text(str(self.now))
        r = _unix(self.root)
        body = (BODY.replace("/connectivity", r + "/connectivity").replace("/dump/", r + "/dump/")
                .replace(U.PROGRAMS, r + "/programs"))
        script = body + "\n" + STANDINS + "\npad_guard\necho RC=$?\n"
        (self.root / "guard.sh").write_text(script, newline="\n")
        out = subprocess.run([bash, r + "/guard.sh"], capture_output=True, text=True, timeout=60,
                             env=dict(os.environ, R=r))
        rc = [l for l in out.stdout.splitlines() if l.startswith("RC=")]
        assert rc, out.stdout + out.stderr
        return int(rc[-1][3:])


@pytest.fixture
def machine(tmp_path):
    bash = _bash()
    if not bash:
        pytest.skip("no bash here")
    m = Machine(tmp_path)
    m.bash = bash
    return m


def test_install_pressed_twice_installs_the_update(machine):
    machine.listed()
    machine.download()
    assert machine.power_up(machine.bash) == 1                        # the first press: refused
    assert not machine.asked()
    assert U.CONFIRM_MESSAGE in machine.screen() and U.WHERE_MESSAGE in machine.screen()
    assert "INSTALL again" in machine.log()
    machine.download()                                                # INSTALL pressed again
    assert machine.power_up(machine.bash, minutes_later=5) == 0       # Stern's updater runs
    assert machine.asked()                                            # its flag left for it
    assert "pressed twice" in machine.log()


def test_a_second_press_too_late_starts_again(machine):
    machine.listed()
    machine.download()
    assert machine.power_up(machine.bash) == 1
    machine.download()
    assert machine.power_up(machine.bash, minutes_later=U.TWICE_SECONDS // 60 + 1) == 1   # too late: asks again
    machine.download()
    assert machine.power_up(machine.bash, minutes_later=2) == 0


def test_a_game_whose_automatic_install_is_still_on_never_installs_by_pressing(machine):
    # the guard reads the program on the machine: here its comparison is still Stern's (cmp #1)
    machine.listed()
    machine.program.write_bytes(b"\0" * 64 + bytes([AU.AUTO_INSTALL, 0x00, 0x50, 0xe3]) + b"\0" * 60)
    for minutes in (0, 10, 10, 10):
        machine.download()
        assert machine.power_up(machine.bash, minutes_later=minutes) == 1
    assert U.NET_MESSAGE in machine.screen() and U.CONFIRM_MESSAGE not in machine.screen()


def test_a_card_with_no_programs_list_keeps_the_usb_stick_as_the_only_way(machine):
    for minutes in (0, 5):
        machine.download()
        assert machine.power_up(machine.bash, minutes_later=minutes) == 1
    assert U.CONFIRM_MESSAGE not in machine.screen()


def test_a_waiting_download_is_told_once(machine):
    machine.listed()
    machine.download(ask=False)                                       # downloaded, nobody asked
    assert machine.power_up(machine.bash) == 1
    assert machine.screen().count(U.WAITING_MESSAGE) == 1
    assert machine.power_up(machine.bash, minutes_later=60) == 1
    assert machine.screen().count(U.WAITING_MESSAGE) == 1             # not again for the same download
    assert not machine.asked()


def test_nothing_waiting_says_nothing(machine):
    machine.listed()
    assert machine.power_up(machine.bash) == 1
    assert machine.screen() == "" and machine.log() == ""


def test_the_screen_words_fit_the_display():
    for words in (U.CONFIRM_WORDS, U.WHERE_WORDS, U.WAITING_WORDS, U.HELP_WORDS):
        assert len(words) == 4 and all(len(w) <= 16 for w in words)
    for m in (U.CONFIRM_MESSAGE, U.WHERE_MESSAGE, U.WAITING_MESSAGE, U.HELP_MESSAGE):
        assert not set(m) & set('"$`\\')


# ---- the game program ----------------------------------------------------------------------------------
def _program(cmp_imm=AU.AUTO_INSTALL, idx=50, twice=False):
    """A small ARM ELF shaped as Godzilla 1.16's check: .swdl_tod's address built by movw/movt, then
    ``mov r0,#idx; bl; cmp r0,#imm; beq``. *twice* puts the check in a second place too."""
    base = 0x8000
    code_off = 0x100
    text = bytearray()
    mark_off = 0x400
    mark_va = base + mark_off + 1

    def movw(rd, v):
        return 0xe3000000 | ((v >> 12) & 0xf) << 16 | rd << 12 | (v & 0xfff)

    def movt(rd, v):
        return 0xe3400000 | ((v >> 12) & 0xf) << 16 | rd << 12 | (v & 0xfff)

    for _ in range(2 if twice else 1):
        for w in (movw(0, mark_va & 0xffff), movt(0, mark_va >> 16), 0xe1a00000,
                  0xe3a00000 | idx, 0xeb000000, 0xe3500000 | cmp_imm, 0x0a000000):
            text += struct.pack("<I", w)
    data = bytearray(0x600)
    data[0:4] = b"\x7fELF"
    data[4], data[5] = 1, 1
    struct.pack_into("<I", data, 0x1c, 0x34)                          # e_phoff
    struct.pack_into("<HH", data, 0x2a, 32, 1)                        # e_phentsize, e_phnum
    struct.pack_into("<7I", data, 0x34, 1, 0, base, base, len(data), len(data), 5)
    data[code_off:code_off + len(text)] = text
    data[mark_off:mark_off + 2 + len(AU.DOWNLOAD_MARK)] = b"\0" + AU.DOWNLOAD_MARK + b"\0"
    return bytes(data), code_off + 20


@pytest.fixture
def adjustment(monkeypatch):
    monkeypatch.setattr(AU, "_adjustment_index", lambda elf: 50)


def test_the_write_changes_the_one_comparison(adjustment):
    elf, at = _program()
    s = AU.site(elf)
    assert s == {"off": at, "word": elf[at:at + 4], "state": "open"}
    ov, _ = AU.overlay(elf)
    assert ov == {at: bytes([AU.NEVER, 0x00, 0x50, 0xe3])}
    done = bytearray(elf)
    done[at:at + 4] = ov[at]
    assert AU.site(bytes(done))["state"] == "off" and AU.overlay(bytes(done))[0] == {}
    assert AU.guard_line("/games/g/game", 9, s).endswith(" %d ff0050e3" % at)


def test_a_program_it_does_not_know_is_left_alone(adjustment):
    assert AU.site(_program(twice=True)[0]) is None                   # two places: not sure which
    assert AU.site(_program(cmp_imm=2)[0]) is None                    # a different test
    assert AU.site(_program(idx=51)[0]) is None                       # a different adjustment
    assert AU.site(b"\x7fELF" + b"\0" * 100) is None


def test_godzilla_116(tmp_path):
    """The real program, when this PC has it (PAD_GODZILLA_116_GAME = Godzilla LE 1.16's game program)."""
    p = os.environ.get("PAD_GODZILLA_116_GAME")
    if not p or not os.path.isfile(p):
        pytest.skip("no Godzilla 1.16 game program here")
    s = AU.site(open(p, "rb").read())
    assert s is not None and s["off"] == 0x4f96c8 and s["word"][1:] == b"\x00\x50\xe3"
