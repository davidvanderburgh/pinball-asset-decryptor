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


def test_a_shows_starter_gives_its_count_and_its_list(sdk):
    """The starter compares the number with the count, reads the list of running shows and each one's number."""
    pytest.importorskip("capstone")
    import show_lines64 as L

    class Ins:
        def __init__(self, text, imm=0):
            self.mnemonic, _, self.op_str = text.partition(" ")
            self.imm = imm

    class Fake:
        def __init__(self, ins):
            self.ins = ins

        def disasm(self, start, end):
            return self.ins
    real = L.S._imm64
    try:
        L.S._imm64 = lambda x: x.imm
        body = [Ins("adrp x1, #0x5000", 0x5000), Ins("ldr x1, [x1, #0x10]"), Ins("ldr w2, [x1]"),
                Ins("cmp w2, w0, uxth"), Ins("adrp x3, #0x6000", 0x6000), Ins("ldr x3, [x3, #0x20]"),
                Ins("ldr x4, [x3]"), Ins("cbz x4, #0x90"), Ins("ldrh w5, [x4, #0x18]"),
                Ins("add x6, x7, x5, lsl #4"), Ins("nop"), Ins("nop"), Ins("nop"), Ins("ret")]
        assert L.slot_loads(body) == [(1, 0x5010), (5, 0x6020)]
        assert L.read_starter(Fake(body), 0) == {"count_slot": 0x5010, "head_slot": 0x6020, "num_off": 0x18}
        assert L.read_starter(Fake(body[4:]), 0) is None
    finally:
        L.S._imm64 = real


def _blocks():
    from pinball_decryptor.plugins.stern import spike3_blocks
    return spike3_blocks


def test_the_block_lines_name_each_start_and_only_known_audits():
    lines = _blocks().port_lines([{"id": 4, "name": "Riot", "start": 0x1000, "started": 7, "completed": 0}],
                                 [("Multiball", 9)], lambda va: va)
    body = "\n".join(lines)
    assert re.search(r"(?m)^site  block_start_4\s+0x00001000 0x00001000 0x00001004$", body)
    assert "value place_audit_started_4  7" in body and "place_audit_completed_4" not in body
    assert re.search(r"(?m)^text  done_name_0\s+Multiball$", body) and "value done_audit_0  9" in body


@pytest.mark.parametrize("nl", ["\n", "\r\n"])
def test_the_block_is_written_once_in_the_ports_own_line_ends(tmp_path, monkeypatch, nl):
    from pinball_decryptor.plugins.stern import stock_scan64
    B = _blocks()
    port = tmp_path / "x.port"
    port.write_bytes(("arch a64" + nl + "text gmode_name_0  Riot" + nl).encode())
    modes = [{"id": 0, "name": "Riot", "start": 0x1000, "started": 0, "completed": 0}]
    monkeypatch.setattr(B, "read", lambda raw, songs=(): (modes, []))
    monkeypatch.setattr(stock_scan64, "Program64", lambda raw: type("P", (), {"word": staticmethod(lambda va: 1)})())
    B.apply(str(port), b"")
    once = port.read_bytes()
    B.apply(str(port), b"")
    again = port.read_bytes()
    assert once.count(b"block_start_0") == again.count(b"block_start_0") == 1
    assert again.count(b"\n") == again.count(nl.encode())
    monkeypatch.setattr(B, "read", lambda raw, songs=(): ([], []))
    with pytest.raises(ValueError):
        B.apply(str(port), b"")
    assert port.read_bytes() == again


@pytest.mark.parametrize("name", NEWEST)
def test_a_spoken_countdown_is_one_whole_line(name):
    """The voice counts 5..1: a request for it is one number, and only a list that starts at zero says so."""
    text = (PORTS / "spike3" / (name + ".port")).read_text(encoding="utf-8")
    rows = re.findall(r"(?m)^callout[ \t]+countdown[ \t]+(.*?)[ \t]*(?:#.*)?$", text)
    assert len(rows) <= 1 and all(int(r, 0) > 0 for r in rows)
    assert _port(name)["value"].get("countdown_first", 1) == 1


def test_a_builds_own_modes_not_yet_held_off_say_why():
    assert MP._hold_cannot("some_title-1.00/spike3", "Some Title", None)[0][0] == "hold"
    assert "has not found how" in MP._hold_cannot("some_title-1.00/spike3", "Some Title", None)[0][1]
    assert MP._hold_cannot("fallout_le-0.83/spike3", "Fallout", None) == ()
    assert MP._hold_cannot("some_title-1.00", "Some Title", None) == ()        # Spike 2


def test_a_running_mode_is_known_from_its_row():
    port = {"arch": "a64", "rule": {5: 1}, "value": {"stock_slot_running": 3, "gmode_flag_2": 9}, "data": {},
            "site": {"block_start_1": (0x10,), "gmode_start_2": (0x10,), "block_start_8": (0x20,)}}
    assert MP._seen_running(port, 5) and MP._seen_running(port, 1)
    assert not MP._seen_running(port, 8)
    assert not MP._seen_running(dict(port, arch="arm"), 5)


def test_a_show_by_number_needs_only_the_games_count():
    src = (SDK / "mode_file.c").read_text(encoding="utf-8")
    body = src[src.index("static int show_plays("):]
    assert "show[0] == '#' ? pm_game_show_numbers() > 0" in body[:body.index("\n}")]


def test_a_plain_c_wizard_kept_as_a_flag_can_be_told():
    src = (SDK / "pad_mode_runtime.c").read_text(encoding="utf-8")
    body = src[src.index("static int wizf_can_tell("):]
    body = body[:body.index("\n}")]
    assert body.index('gmode_value("flag", id) >= 0) return data("game_flags") != 0') < body.index("gmode_running(id)")
