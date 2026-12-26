"""PAD-2506: the mode start rules and effects on the Spike 3 titles: the port lines, the tables, the tools."""

import pathlib
import re
import sys

import pytest

from pinball_decryptor.plugins.stern import mode_project as MP

ROOT = pathlib.Path(__file__).resolve().parents[1]
SDK = ROOT / "tools" / "spike2_emu" / "modes" / "sdk"
PORTS = SDK / "ports"
NEWEST = ("ac_dc_remastered-0.87", "fallout_le-0.83", "pokemon_le-0.88", "pokemon_pro-0.88", "star_wars_2025_le-0.98",
          "star_wars_2025_pro-0.98", "star_wars_elg-1.10", "transformers_mtmte_le-1.00",
          "walking_dead_remastered_le-0.95")


def _port(name):
    return MP.read_port(str(PORTS / "spike3" / (name + ".port")))


@pytest.fixture
def sdk(monkeypatch):
    monkeypatch.syspath_prepend(str(SDK))
    return sys.modules


@pytest.mark.parametrize("name", NEWEST)
def test_the_start_rules_are_offered(name):
    """Every title's newest build lets a mode hold off, replace, follow and run beside the game's own modes."""
    p = MP.profile_from_port(str(PORTS / "spike3" / (name + ".port")))
    for part in ("hold", "place", "done"):
        assert p.can(part), (name, part, dict(p.cannot).get(part))
    assert p.game_modes


@pytest.mark.parametrize("name", NEWEST)
def test_every_mode_to_follow_has_its_start_and_name(name):
    port = _port(name)
    starts = {k[len("block_start_"):] for k in port["site"] if k.startswith("block_start_")}
    names = {k[len("block_name_"):] for k in port["text"] if k.startswith("block_name_")}
    assert starts and names <= starts


def test_a_held_coils_name_fits_the_runtimes():
    """struct held_coil's and the mode file's names hold 15 characters: a longer one is never armed."""
    assert "struct held_coil {\n    char name[16];" in (SDK / "pad_mode_runtime.c").read_text(encoding="utf-8")
    for path in PORTS.rglob("*.port"):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("text held_coils"):
                for coil in line.split("#")[0].split()[2:]:
                    assert len(coil) <= 15, (path.name, coil)


@pytest.mark.parametrize("name", NEWEST)
def test_a_held_coils_lines_are_whole(name):
    port = _port(name)
    for coil in port["text"].get("held_coils", "").split():
        drive = port["text"][coil + "_drive"].split()
        assert len(drive) in (5, 6) and all(re.fullmatch(r"a?\d+", d) for d in drive), coil
        assert port["text"][coil + "_label"] and port["value"][coil + "_dev"]
        assert 0 < port["value"].get(coil + "_max_ms", 1) <= 20000


@pytest.mark.parametrize("name", NEWEST)
def test_shows_that_stop_a_game_are_inside_its_count(name):
    port = _port(name)
    for n in port["text"].get("show_hangs", "").split():
        assert 0 < int(n) < port["value"]["show_count"]


def test_a_proven_entry_names_a_port():
    have = {p.stem for p in (PORTS / "spike3").glob("*.port")}
    for table in ("HOLD_PROVEN", "PLACE_PROVEN", "DONE_PROVEN", "WITH_PROVEN", "WIZARDS_PROVEN", "SHAKER_PROVEN"):
        for key in getattr(MP, table):
            if str(key).endswith("/spike3"):
                assert key[:-len("/spike3")] in have, (table, key)


def test_a_part_a_machine_lacks_settles_the_matrix():
    import importlib.util
    spec = importlib.util.spec_from_file_location("pad2506_parity", ROOT / "scripts" / "parity.py")
    parity = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(parity)

    class Profile:
        def __init__(self, game, can=(), limit=()):
            self.game_dir, self._can, self._limit = game, can, limit

        def can(self, part):
            return part in self._can

        def limit(self, part):
            return part in self._limit
    assert parity._settled(Profile("star_wars_elg", can=("hold",)), "hold")
    assert not parity._settled(Profile("star_wars_elg"), "hold")
    assert parity._settled(Profile("star_wars_elg"), "shaker")                 # the machine has none
    assert not parity._settled(Profile("star_wars_2025_le"), "shaker")
    assert parity._settled(Profile("fallout_le"), "wizard")                    # its game has none
    assert not parity._settled(Profile("star_wars_2025_le"), "wizard")
    assert parity._settled(Profile("pokemon_le", limit=("countdown",)), "countdown")


def test_the_split_shaker_routine_is_found(sdk):
    """The Walking Dead's: a kind out of range returns, and the setting is read in a second half past that return."""
    pytest.importorskip("capstone")
    import shaker_lines as S
    B, ADJ = 0x1000, 337
    ret, nop = 0xd65f03c0, 0xd503201f
    first = [ret, 0x7100081f, 0x54000049, ret, 0x52800000 | ADJ << 5, 0x94000010, ret, nop]
    # ret | cmp w0, #2 ; b.ls +8 ; ret | mov w0, #adj ; bl ; ret

    class Fake:
        def words(self):
            return B, first

        def word(self, va):
            return first[(va - B) // 4] if 0 <= va - B < 4 * len(first) else ret

        def disasm(self, start, end):
            import struct
            from capstone import CS_ARCH_ARM64, CS_MODE_ARM, Cs
            raw = struct.pack("<%dI" % len(first), *first)
            return list(Cs(CS_ARCH_ARM64, CS_MODE_ARM).disasm(raw[start - B:end - B], start))
    seen = []
    real = S.read_routine64
    try:
        S.read_routine64 = lambda e, f: seen.append(f) or {"call": "kind level"}
        assert S.find_split64(Fake(), ADJ) == B + 4 and seen == [B + 4]
        assert S.find_split64(Fake(), ADJ + 1) is None
        S.read_routine64 = lambda e, f: {"call": "ms strength force"}
        assert S.find_split64(Fake(), ADJ) is None
    finally:
        S.read_routine64 = real
