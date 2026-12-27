#!/usr/bin/env python3
"""cgcsyms.py <program> - give a stripped Chicago Gaming program its names back.
cgcsyms.py --is <version> <program> - exit 0 when it is that build, 1 when not.

The rig's shim (cgcshim.c) finds the machine I/O it stands in for by the
program's own symbol table.  Cactus Canyon up to 1.1.5 ships with one; the
1.1.7 build is stripped, so its routines and tables are listed here by
address, matched against the named build.  This appends a symbol table to
the program IN PLACE: run it on the build cache's copy (prepare.sh does),
never on a card.  Nothing the program loads or runs changes.

A build is known by where its sections sit, and every routine must still
start with the instruction it had when it was matched.  Neither changes when
PAD writes a card (it edits one instruction inside a routine, and text and
art in the data).

Prints what it did.  Exit 0: the program has names now, or always had.
Exit 1: stripped, and not a build listed here.
"""
import struct
import sys

SYMTAB, STRTAB = 2, 3
FUNC, OBJECT = 2, 1

# (address and size of .text, of .data) -> the names the shim asks for:
#   functions  name: (address, its first instruction)
#   objects    name: (address, size)
# and under "modes" the ones custom modes call and are named from (PAD-2516,
# modes/mkcgcmodes.py).  Those are not given to the rig's copy: the shim takes
# some of them over when it finds them.
BUILDS = {
    # Cactus Canyon, Lyman Sheats 1.1.7 (ARM code, glibc 2.38)
    ((0x12058, 0xE6D08), (0x10E000, 0x1821F8)): {
        "version": "1.1.7",
        "functions": {
            "z5_main": (0x8BC6C, 0xE92D4070),
            "z5_gpio_xfer": (0x88118, 0xE92D4FF0),
            "z5_sol_get_logical": (0x95478, 0xE59F301C),
            "z5_flash_get": (0x85478, 0xE59F301C),
            "z5_spi_setup": (0x95ABC, 0xE92D4800),
            "z5_spi_cs_on": (0x95D04, 0xE52DB004),
            "z5_spi_cs_off": (0x95D48, 0xE52DB004),
            "z5_spi_done": (0x963B8, 0xE59F3020),
            "z5_spix": (0x95D8C, 0xE92D4800),
            "z5_spi_packet_xfer": (0x963E4, 0xE92D4070),
        },
        "objects": {
            "g_z5io": (0x7D5684, 39620),
            "z5_sw_wms_to_cgc_map": (0x7DF148, 1024),
            "z5_flash_wms_to_cgc_map": (0x7DF6C8, 1024),
            "z5_sol_wms_to_cgc_map": (0x7DFAC8, 1024),
            "z5_lp_wms_to_cgc_map": (0x7E0008, 1024),
        },
        "modes": {
            "functions": {
                "z5_sw_get": (0x96AA0, 0xE59F105C),
                "z5_lamp_override": (0x8B658, 0xE59F302C),
                "z5_wmsio_sol_assert": (0x98488, 0xE59F2050),
                "sys_sound_req": (0xB999C, 0xE1A01000),
                "nvram_read": (0x538F0, 0xE92D4070),
                "z5_adj_get": (0x7DD14, 0xEA002600),
                "NVP_get_scores": (0x535A8, 0xE92D4010),
                "z5_need_override": (0x7DBC8, 0xE59F301C),
                "z5_spi_need_show_errors": (0x964D8, 0xE59F301C),
                "game_gameloop": (0x5D0D0, 0xE59F21D4),
                "game_gameloop_post_flip": (0x5D2F4, 0xE92D4010),
                "game_gameloop_post_sleep": (0x5D328, 0xE92D4070),
                "z5_fram_get_RTC_diff": (0x87678, 0xE59F3014),
            },
            "objects": {
                "sys": (0x863DB0, 680),
                "g_shaker": (0x45E258, 540),
                "hook_switch_english": (0x285DDC, 292),
                "hook_lamp_english": (0x2854B8, 260),
                "hook_lamp_table": (0x28484C, 65),
                "hook_coil_english": (0x2859F8, 120),
                "cc_coil_test": (0x284FE8, 372),
                "hook_sound_table": (0x28F9E0, 12),
                "hook_sound_table_start": (0x28E068, 6512),
            },
        },
    },
}

# Pulp Fiction (a BeagleBone game: Thumb code, stripped in every version), for
# custom modes only: the rig needs no names there.  version -> the routines the
# modes call ("code"), what they read ("ram"; SCORE is inside the game's data),
# the table of switch names, and each routine's first eight bytes.  "code" and
# "ram" become PF_<name> in padrules_pf.c, which says what each one is.
PF_BUILDS = {
    "1.0.2": {
        "code": {"LOOP": 0x21F60, "SWITCH": 0x72F50, "ADD": 0x23C40,
                 "SAVE": 0x24E48, "COIL": 0x132C0, "SOUND": 0x11E94, "SENT": 0x20C78},
        "ram": {"STATE": 0x4503B4, "BALLS": 0x4503E0, "LAMPS": 0x456F34, "SCORE": 0x484,
                "COILS": 0x4579D8},
        "switch_names": 0xEA584,
        "first": {"LOOP": "2de9f04383b00120", "SWITCH": "38b50546e4f718fd",
                  "ADD": "2de9f04f994689b0", "SAVE": "2de9f84304463048",
                  "COIL": "f8b50123274d0446", "SOUND": "084bdb6d43b13f28",
                  "SENT": "2de9f8436ff00605"},
    },
    "1.0.4": {
        "code": {"LOOP": 0x246C0, "SWITCH": 0x78944, "ADD": 0x28450,
                 "SAVE": 0x2743C, "COIL": 0x14D78, "SOUND": 0x1394C, "SENT": 0x233D8},
        "ram": {"STATE": 0x45AB18, "BALLS": 0x45AB48, "LAMPS": 0x461B3C, "SCORE": 0x484,
                "COILS": 0x4625E0},
        "switch_names": 0xF4BD0,
        "first": {"LOOP": "2de9f04383b00120", "SWITCH": "38b50546e2f706ff",
                  "ADD": "2de9f04f9a4689b0", "SAVE": "2de9f84304463048",
                  "COIL": "f8b50123274d0446", "SOUND": "084bdb6d43b13f28",
                  "SENT": "2de9f8436ff00605"},
    },
}


def pf_version(d):
    """The version of the Pulp Fiction program *d*, "" for anything else.  A
    program whose texts or settings PAD has changed is still known."""
    if len(d) < 52 or d[:6] != b"\x7fELF\x01\x01":
        return ""
    phoff, = struct.unpack_from("<I", d, 28)
    size, n = struct.unpack_from("<HH", d, 42)
    if size != 32 or phoff + n * 32 > len(d):
        return ""
    loads = [h for h in (struct.unpack_from("<8I", d, phoff + 32 * i) for i in range(n)) if h[0] == 1]

    def at(addr):
        return next((d[h[1] + addr - h[2]:][:8] for h in loads if h[2] <= addr < h[2] + h[4]), b"")
    return next((v for v, b in PF_BUILDS.items()
                 if all(at(a) == bytes.fromhex(b["first"][k]) for k, a in b["code"].items())), "")


def sections(d):
    """[(name, header)] of an ELF32 little-endian file, [] if it is not one."""
    if len(d) < 52 or d[:6] != b"\x7fELF\x01\x01":
        return []
    shoff, = struct.unpack_from("<I", d, 0x20)
    size, n, stri = struct.unpack_from("<HHH", d, 0x2E)
    if not shoff or size != 40 or shoff + n * 40 > len(d) or stri >= n:
        return []
    heads = [struct.unpack_from("<10I", d, shoff + 40 * i) for i in range(n)]
    names = heads[stri][4]
    return [(d[names + h[0]:d.index(b"\0", names + h[0])].decode("latin-1"), h)
            for h in heads]


def known(d):
    """The listed names of this build, or None."""
    at = {n: h for n, h in sections(d)}
    if ".text" not in at or ".data" not in at:
        return None
    text = at[".text"]
    build = BUILDS.get(((text[3], text[5]), (at[".data"][3], at[".data"][5])))
    if not build:
        return None
    for addr, first in [*build["functions"].values(),
                        *build.get("modes", {"functions": {}})["functions"].values()]:
        off = addr - text[3] + text[4]
        if off + 4 > len(d) or struct.unpack_from("<I", d, off)[0] != first:
            return None
    return build


def for_modes(build):
    """*build* with the names custom modes use beside the shim's."""
    return {k: {**build[k], **build["modes"][k]} for k in ("functions", "objects")}


def with_symbols(d, build):
    """The program with a .symtab and .strtab after everything it had."""
    heads = [h for _n, h in sections(d)]
    n, stri = struct.unpack_from("<HH", d, 0x30)
    strings, table = b"\0", bytes(16)
    todo = [(name, a, 0, FUNC) for name, (a, _f) in build["functions"].items()]
    todo += [(name, a, size, OBJECT) for name, (a, size) in build["objects"].items()]
    for name, addr, size, kind in todo:
        table += struct.pack("<IIIBBH", len(strings), addr, size,
                             1 << 4 | kind, 0, 0xFFF1)    # GLOBAL, SHN_ABS
        strings += name.encode() + b"\0"
    out = bytearray(d)
    out += bytes(-len(out) % 4)
    tab_off = len(out)
    out += table
    str_off = len(out)
    out += strings + bytes(-len(strings) % 4)
    heads.append((0, SYMTAB, 0, 0, tab_off, len(table), n + 1, 1, 4, 16))
    heads.append((0, STRTAB, 0, 0, str_off, len(strings), 0, 0, 1, 0))
    struct.pack_into("<I", out, 0x20, len(out))
    struct.pack_into("<HH", out, 0x30, n + 2, stri)
    for h in heads:
        out += struct.pack("<10I", *h)
    return bytes(out)


def main(argv):
    if len(argv) == 3 and argv[0] == "--is":
        with open(argv[2], "rb") as f:
            d = f.read()
        return 0 if argv[1] in ((known(d) or {}).get("version"), pf_version(d)) else 1
    if len(argv) != 1:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    with open(argv[0], "rb") as f:
        d = f.read()
    if any(h[1] == SYMTAB for _n, h in sections(d)):
        print("cgcsyms: the program has its own names")
        return 0
    build = known(d)
    if not build:
        print("cgcsyms: %s has no symbol table and is not a build listed here" % argv[0],
              file=sys.stderr)
        return 1
    with open(argv[0], "r+b") as f:       # in place: owner and mode stay
        f.write(with_symbols(d, build))
    print("cgcsyms: named %d routines and tables" %
          (len(build["functions"]) + len(build["objects"])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
