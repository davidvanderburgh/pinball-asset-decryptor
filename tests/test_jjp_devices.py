"""Device tables for every JJP title, with or without symbols (PAD-1924).

A synthetic game binary stands in for the real one: a non-PIE ELF whose
writable segment holds pointer tables to objects that are zero on disk, exactly
the shape the retail binaries have.  The live objects are faked in a dict.
"""

import json
import os
import struct
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "jjp_emu"))

import jjpdevices as jd  # noqa: E402
from jjpelf import GameElf  # noqa: E402

TEXT = 0x400000
DATA = 0x600000
DATA_SIZE = 0x4000
SW_TAB, COIL_TAB, OVR_TAB, LAMP_TAB = 0x600100, 0x600400, 0x600600, 0x600800
SW_OBJ, COIL_OBJ, LAMP_OBJ = 0x601000, 0x602000, 0x603000
PAGE_TAB, PAGE_OBJ = 0x600a00, 0x603800
NAMES = 0x700000
N_SW, N_COIL, N_LAMP = 20, 12, 16


def build_elf(path, with_symbols=True, encrypted=False):
    """A minimal ET_EXEC: one r-x segment (dynamic, hash, dynsym, dynstr)
    and one rw segment with the tables filled and the objects left zero."""
    syms = []
    if with_symbols:
        syms = [("switch_table", SW_TAB, N_SW * 8),
                ("coil_table", COIL_TAB, N_COIL * 8),
                ("hook_coil_override_table", OVR_TAB, 4 * 8),
                ("hook_lamp_table", LAMP_TAB, N_LAMP * 8),
                ("jjpe_cb_lilypad_led_pages", PAGE_TAB, 16 * 2 * 8)]
        syms += [(f"switch_{i:03d}", SW_OBJ + i * 128, 104) for i in range(N_SW)]
        syms += [(COIL_SYMS[i], COIL_OBJ + i * 96, 80) for i in range(N_COIL)]
        syms += [(f"jjpe_cb_lilypad_{b:02X}_led_data_page{p:02d}",
                  PAGE_OBJ + (b * 2 + p) * 104, 104)
                 for b in range(16) for p in range(2)]
    strtab = b"\0"
    entries = [b"\0" * 24]
    for name, val, size in syms:
        entries.append(struct.pack("<IBBHQQ", len(strtab), 0x11, 0, 1, val, size))
        strtab += name.encode() + b"\0"
    dynsym = b"".join(entries)
    nsym = len(entries)
    hashv = struct.pack("<II", 1, nsym) + b"\0" * 4 * (1 + nsym)

    hdr = 0x40 + 3 * 56
    dyn_off = 0x200
    hash_off = dyn_off + 6 * 16
    sym_off = hash_off + len(hashv)
    str_off = sym_off + len(dynsym)
    text_size = str_off + len(strtab)
    data_off = (text_size + 0xfff) & ~0xfff
    dyn = b"".join(struct.pack("<Qq", t, v) for t, v in (
        (4, TEXT + hash_off), (5, TEXT + str_off), (6, TEXT + sym_off),
        (10, len(strtab)), (11, 24), (0, 0)))

    data = bytearray(DATA_SIZE)

    def put_ptrs(at, ptrs):
        struct.pack_into("<%dQ" % len(ptrs), data, at - DATA, *ptrs)
    put_ptrs(SW_TAB, [SW_OBJ + i * 128 for i in range(N_SW)])
    put_ptrs(COIL_TAB, [COIL_OBJ + i * 96 for i in range(N_COIL)])
    # The override table repeats four coils - the union must not double them.
    put_ptrs(OVR_TAB, [COIL_OBJ + i * 96 for i in (0, 3, 5, 7)] +
             [COIL_OBJ + 8 * 96] * 0)
    put_ptrs(LAMP_TAB, [LAMP_OBJ + i * 88 for i in range(N_LAMP)])
    put_ptrs(PAGE_TAB, [PAGE_OBJ + i * 104 for i in range(32)])
    # A run that points at NON-zero bytes on disk (a real initialised table of
    # something else) must not count as a device table.
    struct.pack_into("<Q", data, 0x3f00, 0x1234)
    put_ptrs(0x600e00, [DATA + 0x3f00] * 12)

    phdrs = struct.pack("<IIQQQQQQ", 1, 5, 0, TEXT, TEXT, text_size, text_size, 0x1000)
    phdrs += struct.pack("<IIQQQQQQ", 1, 6, data_off, DATA, DATA, DATA_SIZE,
                         DATA_SIZE, 0x1000)
    phdrs += struct.pack("<IIQQQQQQ", 2, 6, dyn_off, TEXT + dyn_off, TEXT + dyn_off,
                         len(dyn), len(dyn), 8)
    eh = bytearray(0x40)
    eh[:4] = b"\x7fELF"
    eh[4], eh[5], eh[6] = 2, 1, 1
    struct.pack_into("<HHI", eh, 0x10, 2, 0xb7, 1)
    struct.pack_into("<QQQ", eh, 0x18, TEXT, 0x40, 0)
    struct.pack_into("<HHHHHH", eh, 0x34, 0x40, 56, 3, 0, 0, 0)
    img = bytearray(data_off + DATA_SIZE)
    img[:0x40] = eh
    img[0x40:hdr] = phdrs
    img[dyn_off:dyn_off + len(dyn)] = dyn
    img[hash_off:hash_off + len(hashv)] = hashv
    img[sym_off:sym_off + len(dynsym)] = dynsym
    img[str_off:str_off + len(strtab)] = strtab
    img[data_off:] = os.urandom(DATA_SIZE) if encrypted else data
    with open(path, "wb") as fh:
        fh.write(img)
    return path


class FakeMem:
    """Live memory: the objects the constructors would have filled in."""

    def __init__(self):
        self.b = {}

    def put(self, addr, data):
        self.b[addr] = bytes(data)

    def read(self, addr, n):
        for base, blob in self.b.items():
            if base <= addr < base + len(blob):
                return blob[addr - base:addr - base + n]
        raise OSError(5, "unmapped")

    def cstr(self, addr, limit=128):
        b = self.read(addr, limit)
        return b.split(b"\0", 1)[0].decode("latin1")


COIL_NAMES = ["Trough Eject", "Left Flipper Power", "Left Flipper Hold",
              "Stepper Motor 1", "Shaker Motor", "Gobstopper Magnet",
              "Topper Flash Lamp", "Left Diverter", "Left Sling", "Right Sling",
              "Pop Bumper", "Kickback"]
COIL_SYMS = ["coil_trough", "coil_flipper_left", "coil_flipper_hold_left",
             "coil_motor_stepper_1", "coil_motor_shaker", "coil_magnet_1",
             "flash_bulb_topper", "coil_diverter_left", "coil_sling_left",
             "coil_sling_right", "coil_pop", "coil_kickback"]


def live():
    m = FakeMem()
    names = bytearray()
    off = {}

    def name(s):
        if s not in off:
            off[s] = NAMES + len(names)
            names.extend(s.encode() + b"\0")
        return off[s]

    for i in range(N_SW):
        b = bytearray(104)
        struct.pack_into("<IQ", b, 0, i, 0)
        struct.pack_into("<Q", b, 8, name(f"Switch {i}"))
        struct.pack_into("<I", b, 0x24, 2 if i == 4 else 0)
        struct.pack_into("<Iii", b, 48, 0x3c3c, 10 * i, 20 * i if i else -1)
        b[60], b[61] = 4 + i // 8, 1 << (i % 8)
        m.put(SW_OBJ + i * 128, b)
    for i in range(N_COIL):
        b = bytearray(80)
        struct.pack_into("<I", b, 0, i)
        struct.pack_into("<Q", b, 8, name(COIL_NAMES[i]))
        struct.pack_into("<I", b, 16, 400 if "Diverter" in COIL_NAMES[i] else 30)
        struct.pack_into("<ii", b, 24, 5, 6)
        b[36], b[37] = 2 + i // 8, 1 << (i % 8)
        m.put(COIL_OBJ + i * 96, b)
    for i in range(N_LAMP):
        b = bytearray(88)
        x, y = (0.0, 0.0) if i == 0 else (1.5 * i, 2.0 * i)
        struct.pack_into("<ff", b, 8, x, y)
        struct.pack_into("<ff", b, 32, x, y)
        struct.pack_into("<I", b, 40, i)
        struct.pack_into("<Q", b, 48, name(f"Lamp {i}"))
        struct.pack_into("<I", b, 56, 4 if i == 3 else 7)
        struct.pack_into("<I", b, 0x48, i)     # LED channel (0: none)
        heap = 0x900000 + i * 0x100
        struct.pack_into("<Q", b, 80, heap)
        m.put(LAMP_OBJ + i * 88, b)
        m.put(heap, bytearray(128))
    m.put(NAMES, names + b"\0" * 64)
    m.put(DATA + 0x3f00, struct.pack("<Q", 0x1234) + b"\0" * 120)
    return m


@pytest.fixture
def elf_sym(tmp_path):
    return GameElf(build_elf(str(tmp_path / "game_sym")))


@pytest.fixture
def elf_bare(tmp_path):
    return GameElf(build_elf(str(tmp_path / "game_bare"), with_symbols=False))


def test_elf_records_every_segment(elf_sym):
    assert [(s[0], s[4]) for s in elf_sym.segments] == [(TEXT, 5), (DATA, 6)]
    assert jd.data_segment(elf_sym)[0] == DATA


def test_static_scan_finds_the_tables_at_their_symbol_addresses(elf_sym):
    runs = dict(jd.pointer_runs(elf_sym))
    for name in ("switch_table", "coil_table", "hook_lamp_table"):
        addr, size = elf_sym.syms[name]
        assert addr in runs and len(runs[addr]) == size // 8
    # The run whose targets hold bytes on disk is not a device table.
    assert 0x600e00 not in runs


def test_scan_without_symbols_finds_what_symbols_find(elf_sym, elf_bare):
    mem = live()
    sym, src_s, _ = jd.find_devices(elf_sym, mem)
    bare, src_b, _ = jd.find_devices(elf_bare, mem)
    assert (src_s, src_b) == ("symbols", "scan")
    assert jd.compare(sym, bare) == {}
    assert (len(bare["switch"]), len(bare["coil"]), len(bare["lamp"])) == \
        (N_SW, N_COIL, N_LAMP)
    # The symbol path forced onto the scan agrees too (the live proof's shape).
    forced, src, _ = jd.find_devices(elf_sym, mem, use_symbols=False)
    assert src == "scan" and jd.compare(sym, forced) == {}


def test_signatures_do_not_cross(elf_bare):
    mem = live()
    sw = mem.read(SW_OBJ, 104)
    coil = mem.read(COIL_OBJ, 80)
    lamp = mem.read(LAMP_OBJ + 88, 88)
    assert jd.is_switch(mem, sw) and not jd.is_coil(mem, sw) and not jd.is_lamp(mem, sw)
    assert jd.is_coil(mem, coil) and not jd.is_switch(mem, coil + b"\0" * 24)
    assert jd.is_lamp(mem, lamp) and not jd.is_switch(mem, lamp + b"\0" * 16)


def test_decode_reads_the_fields_in_index_order(elf_bare):
    mem = live()
    found, _, _ = jd.find_devices(elf_bare, mem)
    dec = jd.decode_all(elf_bare, mem, found)
    s4 = dec["switches"][4]
    assert (s4["index"], s4["name"], s4["frame_byte"], s4["frame_bit"]) == \
        (4, "Switch 4", 4, 0x10)
    assert s4["inverted"] and dec["switches"][0]["y"] is None
    c = dec["coils"][7]
    assert (c["name"], c["pulse_ms"], c["frame_byte"]) == ("Left Diverter", 400, 2)
    assert [l["index"] for l in dec["lamps"]] == list(range(N_LAMP))
    assert not dec["lamps"][0]["placed"] and dec["lamps"][2]["x_in"] == 3.0


@pytest.mark.parametrize("sym,name,pulse,kind", [
    ("coil_motor_stepper_2", "Stepper 2", 10, "stepper"),
    ("coil_flipper_left", "Left Flipper Power", 30, "flipper"),
    ("coil_flipper_hold_left", "Left Flipper Hold", 0, "flipper_hold"),
    ("coil_motor_shaker", "Shaker", 0, "motor"),
    ("coil_servo_gate", "Gate", 0, "servo"),
    ("coil_magnet_1", "Gobstopper Magnet", 0, "magnet"),
    ("flash_bulb_topper", "Topper", 0, "lamp"),
    ("undercabinet_led_red", "Cabinet Red", 0, "lamp"),
    ("coil_diverter_left", "Left Diverter", 30, "hold"),
    ("coil_post", "Up Post", 250, "hold"),
    ("coil_sling_left", "Left Sling", 20, "pulse"),
])
def test_coil_kind(sym, name, pulse, kind):
    assert jd.coil_kind(sym, name, pulse) == kind


def test_led_address_comes_from_the_lamp_channel(elf_sym):
    mem = live()
    found, _, _ = jd.find_devices(elf_sym, mem)
    lamps = jd.decode_all(elf_sym, mem, found)["lamps"]
    pages = jd.led_page_objects(elf_sym)
    assert len(pages) == 32
    assert {(p["board"], p["page"]) for p in pages} == \
        {(b, p) for b in range(16) for p in range(2)}
    addr = jd.led_addresses(mem, lamps, pages)
    assert LAMP_OBJ not in addr                 # channel 0: no LED
    assert len(addr) == N_LAMP - 1
    a5 = addr[LAMP_OBJ + 5 * 88]
    assert (a5["board"], a5["channel"], a5["page"], a5["page_id"], a5["triplet"],
            a5["byte"], a5["colour"], a5["proof"]) == \
        ("led", 5, 0, 0x80, 4, 12, "rgb", "channel")
    a3 = addr[LAMP_OBJ + 3 * 88]                # kind 4: one byte, the last
    assert (a3["colour"], a3["colour_bytes"]) == ("mono", [2])


@pytest.mark.parametrize("channel,kind,page,triplet,colour,used", [
    (1, 7, 0, 0, "rgb", [0, 1, 2]),             # channel 1 = first triplet
    (21, 7, 0, 20, "rgb", [0, 1, 2]),           # last triplet of page 0x80
    (22, 0x2007, 1, 0, "rgb", [0, 1, 2]),       # page 0x81; the 0x2000 flag is ignored
    (216, 7, 10, 5, "rgb", [0, 1, 2]),          # Wonka's last lamp
    (84, 4, 3, 20, "mono", [2]),
    (60, 2, 2, 17, "mono", [1]),
    (61, 1, 2, 18, "mono", [0]),
    (70, 16, 3, 6, "grb", [1, 0, 2]),           # PAD-1929: red and green swapped
    (70, 23, 3, 6, "grb", [1, 0, 2]),
    (70, 0x2017, 3, 6, "grb", [1, 0, 2]),       # flag bits above the kind ignored
    (70, 0, 3, 6, "rgb", [0, 1, 2]),            # render_all's default
    (70, 3, 3, 6, "rgb", [0, 1, 2]),
    (70, 9, 3, 6, "rgb", [0, 1, 2]),
    (70, 24, 3, 6, "rgb", [0, 1, 2]),           # past the jump table: default
])
def test_lamp_led_address(channel, kind, page, triplet, colour, used):
    a = jd.lamp_led_address(channel, kind)
    assert (a["board"], a["page"], a["page_id"], a["triplet"], a["byte"]) == \
        ("led", page, 0x80 | page, triplet, 3 * triplet)
    assert (a["colour"], a["colour_bytes"]) == (colour, used)


# PAD-1929: render_all's jump table on the kind (low 5 bits), read out of the
# running Wonka 03.03.  1/2/4 = the mean in one byte; 8 = the mean in the
# one-byte LilyPad buffer; 16/23 = G, R, B; everything else R, G, B.
WONKA_KIND_TABLE = {1: ("mono", [0]), 2: ("mono", [1]), 4: ("mono", [2]),
                    8: ("mono", None), 16: ("grb", [1, 0, 2]),
                    23: ("grb", [1, 0, 2])}


@pytest.mark.parametrize("kind", range(32))
def test_every_lamp_kind_has_colour_bytes(kind):
    assert jd.lamp_colour(kind) == WONKA_KIND_TABLE.get(kind, ("rgb", [0, 1, 2]))
    assert jd.lamp_colour(kind | 0x2000) == jd.lamp_colour(kind)


def test_kind_8_is_a_lilypad_byte_not_an_led_triplet():
    a = jd.lamp_led_address(70, 8)
    assert (a["board"], a["channel"], a["colour"], a["colour_bytes"]) == \
        ("lilypad", 70, "mono", None)
    assert (a["page"], a["page_id"], a["triplet"], a["byte"]) == (None,) * 4
    # A LilyPad channel runs past the LED board's pages and still counts.
    assert jd.lamp_led_address(2000, 8)["board"] == "lilypad"
    assert jd.lamp_led_address(0, 8) is None


def test_no_led_address_off_the_board():
    assert jd.lamp_led_address(0) is None
    # PAD-1927: past channel 500 is no longer off the board: it is ACC.
    assert jd.lamp_led_address(jd.LED_PAGE_COUNT * 21 + 1)["board"] == "acc"
    # Read back out of the saved bytes when the dump predates the field.
    raw = bytearray(88)
    struct.pack_into("<I", raw, 0x48, 40)
    assert jd.lamp_channel({"raw": raw.hex()}) == 40


def test_devices_json(elf_sym, tmp_path):
    mem = live()
    found, src, _ = jd.find_devices(elf_sym, mem)
    dec = jd.decode_all(elf_sym, mem, found)
    dump = dict(dec, elf="/jail/jjpe/gen1/Wonka/game",
                playfield_inches={"width": 20.25, "height": 45.0},
                calibration={"ok": True, "x": {"scale": 10.0, "offset": 1.0},
                             "y": {"scale": 10.0, "offset": 2.0}})
    led_addr = jd.led_addresses(mem, dec["lamps"], jd.led_page_objects(elf_sym))
    dev = jd.build_devices(dump, led_addr=led_addr, source=src)
    assert dev["title"] == "Wonka" and dev["source"] == "symbols"
    assert set(dev) >= {"switches", "coils", "leds", "steppers", "servos", "motors"}
    assert dev["counts"] == {"switches": N_SW, "coils": N_COIL, "leds": N_LAMP,
                             "leds_addressed": N_LAMP - 1}
    sw = dev["switches"][4]
    assert (sw["name"], sw["bit"], sw["inverted"], sw["active_low"]) == \
        ("switch_004", 4, True, False)
    kinds = {c["name"]: c["kind"] for c in dev["coils"]}
    assert kinds["coil_flipper_hold_left"] == "flipper_hold"
    assert [s["number"] for s in dev["steppers"]] == [1]
    assert [m["name"] for m in dev["motors"]] == ["coil_motor_shaker"]
    led5 = dev["leds"][5]
    assert (led5["board"], led5["channel"], led5["page"], led5["page_id"],
            led5["triplet"], led5["byte"], led5["colour"], led5["address"]) == \
        ("led", 5, 0, 0x80, 4, 12, "rgb", "channel")
    assert (led5["x"], led5["y"]) == (76, 102)
    assert dev["leds"][0]["x"] is None and dev["leds"][0]["board"] is None
    path = jd.write_devices(dev, str(tmp_path))
    assert path.endswith(os.path.join("Wonka", "devices.json"))
    assert json.load(open(path))["counts"]["leds"] == N_LAMP


def test_a_generic_coil_on_a_named_output_is_an_alias():
    c = {"symbol": "coil_a", "name": "A", "frame_byte": 3, "frame_bit": 4,
         "pulse_ms": 20, "index": 0}
    dev = jd.build_devices({"coils": [c, dict(c, symbol="coil_9", index=1)]})
    assert len(dev["coils"]) == 1 and dev["coils"][0]["aliases"] == ["coil_9"]


def test_two_named_coils_on_one_output_both_stay():
    # Guns N' Roses: coil_coma_down_post, coil_coma_gate, coil_bass_light.
    c = {"symbol": "coil_coma_down_post", "name": "Post", "frame_byte": 3,
         "frame_bit": 4, "pulse_ms": 20, "index": 0}
    dev = jd.build_devices({"coils": [c, dict(c, symbol="coil_coma_gate"),
                                      dict(c, symbol="coil_bass_light")]})
    assert [x["name"] for x in dev["coils"]] == \
        ["coil_coma_down_post", "coil_coma_gate", "coil_bass_light"]
    assert dev["coils"][0]["shares_output_with"] == ["coil_coma_gate", "coil_bass_light"]
    assert dev["coils"][2]["kind"] == "lamp"


def test_a_generic_switch_on_a_named_input_is_an_alias():
    # Wonka: switch_table's switch_001 ("not used") and the override table's
    # switch_trough_5 are the same input, whichever table comes first.
    g = {"symbol": "switch_001", "name": "not used", "frame_byte": 4,
         "frame_bit": 1, "index": 33, "x": 10, "y": 20}
    t = dict(g, symbol="switch_trough_5", name="6-Ball Trough #5", x=None, y=None)
    for order in ([g, t], [t, g]):
        dev = jd.build_devices({"switches": [dict(x) for x in order]})
        (s,) = dev["switches"]
        assert (s["name"], s["label"], s["aliases"]) ==             ("switch_trough_5", "6-Ball Trough #5", ["switch_001"])
        assert (s["x"], s["y"]) == (10, 20) and dev["counts"]["switches"] == 1
    d = dict(g, symbol="dswitch_05", frame_byte=0, frame_bit=16)
    e = dict(d, symbol="dswitch_eos_elevator_diverter", name="Elevator Diverter EOS")
    (s,) = jd.build_devices({"switches": [d, e]})["switches"]
    assert (s["name"], s["aliases"]) == ("dswitch_eos_elevator_diverter", ["dswitch_05"])


def test_two_named_switches_on_one_input_are_flagged():
    a = {"symbol": "switch_lock_1", "name": "Lock 1", "frame_byte": 9,
         "frame_bit": 2, "index": 70}
    b = dict(a, symbol="switch_lock_kicker", name="Lock Kicker")
    g = dict(a, symbol="switch_042", name="not used")
    dev = jd.build_devices({"switches": [g, a, b]})
    assert [s["name"] for s in dev["switches"]] == ["switch_lock_1", "switch_lock_kicker"]
    assert dev["switches"][0]["shares_input_with"] == ["switch_lock_kicker"]
    assert dev["switches"][1]["shares_input_with"] == ["switch_lock_1"]
    assert dev["switches"][0]["aliases"] == ["switch_042"]


def test_unwired_switches_never_group():
    n = {"symbol": "dswitch_null", "name": "NULL switch", "frame_byte": 255,
         "frame_bit": 128, "index": 0}
    dev = jd.build_devices({"switches": [n, dict(n, symbol="switch_null")]})
    assert len(dev["switches"]) == 2
    assert not any("aliases" in s or "shares_input_with" in s for s in dev["switches"])


def test_the_titles_own_coil_name_wins_over_the_generic_one():
    # coil_table's coil_17 and the override table's coil_magnet_1 drive the
    # same output; the record carries the title's name and kind.
    g = {"symbol": "coil_17", "name": "Coil 17", "frame_byte": 5, "frame_bit": 2,
         "pulse_ms": 30, "index": 17}
    t = dict(g, symbol="coil_magnet_1", name="Gobstopper Magnet", index=2)
    dev = jd.build_devices({"coils": [g, t]})
    (c,) = dev["coils"]
    assert (c["name"], c["kind"], c["aliases"]) == ("coil_magnet_1", "magnet", ["coil_17"])


def test_an_encrypted_data_segment_is_scanned_live(tmp_path):
    # Avatar 01.03: the envelope encrypts the data segment on disk, so no
    # table can be read from the file - only from the running game.
    plain = GameElf(build_elf(str(tmp_path / "plain"), with_symbols=False))
    enc = GameElf(build_elf(str(tmp_path / "enc"), with_symbols=False,
                            encrypted=True))
    assert jd.segment_encrypted(enc) and not jd.segment_encrypted(plain)
    _va, off, fs, _ms = jd.data_segment(plain)
    mem = live()
    mem.put(DATA, plain.data[off:off + fs])     # after the objects: they win
    found, src, _ = jd.find_devices(enc, mem)
    assert src == "scan-live"
    assert (len(found["switch"]), len(found["coil"]), len(found["lamp"])) == (N_SW, N_COIL, N_LAMP)


def test_evidence_saves_pages_and_lamp_addresses(elf_sym):
    mem = live()
    for o in jd.led_page_objects(elf_sym):
        mem.put(o["addr"], bytes([o["page"]]) * o["size"])
    ev = jd.evidence(elf_sym, mem, samples=2, gap=0)
    assert len(ev["pages"]) == 32 and len(ev["samples"]) == 2
    assert ev["samples"][0]["pages"]["lilypad/3/1"] == "01" * 104
    assert ev["led_addresses"][str(LAMP_OBJ + 2 * 88)]["triplet"] == 1
    json.dumps(ev)


def test_live_table_adds_lamps_the_game_swapped_in():
    # Wonka's hook_lamp_table: the game swaps disk entries for placeholder
    # lamps as it starts. Keep both, in disk order then live order.
    mem = FakeMem()
    mem.put(0x5000, struct.pack("<4Q", 0x10, 0x30, 0x20, 0))
    out = jd.with_live_pointers([(0x5000, [0x10, 0x20, 0x40]), (0x9000, [0x50])], mem)
    assert out == [(0x5000, [0x10, 0x20, 0x40, 0x30]), (0x9000, [0x50])]
    assert jd.with_live_pointers([(0x5000, [1])], None) == [(0x5000, [1])]


def test_one_character_lamp_name_is_a_name():
    mem = FakeMem()
    mem.put(0x7000, b"!\0HI\0")
    assert jd.read_name(mem, 0x7000, min_len=1) == "!"
    assert jd.read_name(mem, 0x7000) is None


# --------------------------------------------------------------------------
# What the running game changes (PAD-1928, measured on Wonka 03.03)
# --------------------------------------------------------------------------

def test_a_switch_whose_debounce_count_moved_is_still_a_switch():
    # Byte 48 is the game's running debounce count: 0x3c3c just after start,
    # 0x3c3b (and 0x1e1d, 0xfffe ...) once it has run.  The 0x3c3c test kept
    # 70 of Wonka's 339 switches.
    mem = live()
    sw = bytearray(mem.read(SW_OBJ + 5 * 128, 104))
    for lo, hi in ((0x3b, 0x3c), (0x1d, 0x1e), (0x09, 0x0a), (0xfe, 0xff)):
        sw[48], sw[49] = lo, hi
        assert jd.is_switch(mem, bytes(sw)) and not jd.is_coil(mem, bytes(sw))
    sw[48], sw[49] = 0x3c, 0                    # no setting: not a switch
    assert not jd.is_switch(mem, bytes(sw))
    sw[49], sw[50] = 0x3c, 1                    # 50/51 are always zero
    assert not jd.is_switch(mem, bytes(sw))


NEW_SW = [0x600c00, 0x600c80, 0x600d00]         # free, zero-on-disk data
NEW_COIL = 0x601c00


def _game_swapped(mem, plain):
    """The running game rewrites table slots as it starts: switch slots 3 and
    4 and coil slot 1 get a named object on the same frame bit (Wonka's
    switch_004 -> switch_trough_2), switch slot 5 one on ANOTHER bit."""
    names = NAMES + 0x800
    mem.put(names, b"Trough 2\0Trough 1\0Other\0Gobstopper VUK\0" + bytes(64))
    off = {"Trough 2": 0, "Trough 1": 9, "Other": 18, "Gobstopper VUK": 24}
    for new, slot, label, bit in ((NEW_SW[0], 3, "Trough 2", None),
                                  (NEW_SW[1], 4, "Trough 1", None),
                                  (NEW_SW[2], 5, "Other", (9, 0x80))):
        b = bytearray(mem.read(SW_OBJ + slot * 128, 104))
        struct.pack_into("<Q", b, 8, names + off[label])
        if bit:
            b[60], b[61] = bit
        mem.put(new, b)
    c = bytearray(mem.read(COIL_OBJ + 96, 80))
    struct.pack_into("<Q", c, 8, names + off["Gobstopper VUK"])
    mem.put(NEW_COIL, c)
    _va, off_, fs, _ms = jd.data_segment(plain)
    img = bytearray(plain.data[off_:off_ + fs])
    for i, p in zip((3, 4, 5), NEW_SW):
        struct.pack_into("<Q", img, SW_TAB - DATA + 8 * i, p)
    struct.pack_into("<Q", img, COIL_TAB - DATA + 8, NEW_COIL)
    mem.put(DATA, bytes(img))                   # after the objects: they win
    return mem


def test_slots_the_game_swapped_keep_only_the_device_it_uses(tmp_path):
    sym_elf = GameElf(build_elf(str(tmp_path / "sym")))
    plain = GameElf(build_elf(str(tmp_path / "plain"), with_symbols=False))
    enc = GameElf(build_elf(str(tmp_path / "enc"), with_symbols=False,
                            encrypted=True))
    mem = _game_swapped(live(), plain)
    sym, _s, _n = jd.find_devices(sym_elf, mem)
    scan, src, _n = jd.find_devices(plain, mem)
    live_scan, src_live, _n = jd.find_devices(enc, mem)
    assert (src, src_live) == ("scan", "scan-live")
    # Each slot holds the switch the game put there; the old one, which no
    # table points at any more, is not read by the game and goes - on the
    # same bit (Wonka's placeholders) or not.
    sw = set(sym["switch"])
    assert not {SW_OBJ + i * 128 for i in (3, 4, 5)} & sw
    assert set(NEW_SW) <= sw and len(sw) == N_SW
    assert COIL_OBJ + 96 not in sym["coil"] and NEW_COIL in sym["coil"]
    assert len(sym["coil"]) == N_COIL
    # Every path names the same devices - the live scan of an encrypted
    # title included (Wonka missed 52 switches and 37 coils before).
    assert jd.compare(sym, scan) == {} and jd.compare(sym, live_scan) == {}


def test_table_swaps_reads_the_live_slots():
    mem = FakeMem()
    mem.put(0x5000, struct.pack("<3Q", 0x10, 0x99, 0))
    swaps, now = jd.table_swaps([(0x5000, [0x10, 0x20, 0x30]), (0x9000, [1])], mem)
    assert swaps == [(0x20, 0x99)] and now == {0x10, 0x99}
    assert jd.table_swaps([(0x5000, [1])], None) == ([], set())
