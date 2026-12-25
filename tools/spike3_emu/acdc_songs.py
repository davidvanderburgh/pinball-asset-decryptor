#!/usr/bin/env python3
"""AC/DC's songs, for its port (PAD-2379).

    python tools/spike3_emu/acdc_songs.py <game program> <port>

A song is a record of a table the game fills in at boot, so the program on the card holds none of it. This runs
that one function of the game (unicorn, a developer tool: the app never needs it) and reads the table: record n's
first function says whether the song runs. A song is started by the game's own "the picked song begins", which
plays the record picked for the player up.

The addresses are AC/DC 0.87's. A newer build needs them found again: the program is refused when the table does
not come out as nineteen records of functions.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from pinball_decryptor.plugins.stern import stock_scan64  # noqa: E402

BEGIN = "# PAD-2379: AC/DC's songs (tools/spike3_emu/acdc_songs.py, from the game program)"
END = "# PAD-2379 songs end"
FILL, TABLE, STRIDE = 0x1B7080, 0x45F6488, 0x108
START, PICK = 0x2BA200, 0x45F5F10
SONGS = ("You Shook Me All Night Long", "Highway To Hell", "Rock 'n' Roll Train", "Whole Lotta Rosie", "Hells Bells",
         "Thunderstruck", "Back In Black", "War Machine", "For Those About To Rock", "TNT",
         "Hell Ain't A Bad Place To Be", "Let There Be Rock", "Shoot To Thrill", "Dirty Deeds Done Dirt Cheap",
         "If You Want Blood", "Girls Got Rhythm", "Live Wire", "Have A Drink On Me", "Encore")


def running(prog):
    """Each song's "am I running" function, as the game's own table fill leaves it."""
    import unicorn as U
    import unicorn.arm64_const as A
    uc, there = U.Uc(U.UC_ARCH_ARM64, U.UC_MODE_ARM), set()

    def page(a):
        a &= ~0xFFF
        if a in there:
            return
        there.add(a)
        uc.mem_map(a, 0x1000)
        for o in range(0, 0x1000, 4):
            w = prog.word(a + o) if prog.va2off(a + o) is not None else None
            if w:
                uc.mem_write(a + o, struct.pack("<I", w))
        for o in range(0, 0x1000, 8):
            if prog.ptrs.get(a + o):
                uc.mem_write(a + o, struct.pack("<Q", prog.ptrs[a + o]))

    def unmapped(_uc, _acc, a, size, _v, _u):
        page(a)
        page(a + size - 1)
        return True

    def step(_uc, a, _size, _u):                    # what it calls is not needed: each call answers 1
        if struct.unpack("<I", bytes(uc.mem_read(a, 4)))[0] >> 26 == 0x25:
            uc.reg_write(A.UC_ARM64_REG_X0, 1)
            uc.reg_write(A.UC_ARM64_REG_PC, a + 4)

    uc.hook_add(U.UC_HOOK_MEM_UNMAPPED, unmapped)
    uc.hook_add(U.UC_HOOK_CODE, step)
    uc.reg_write(A.UC_ARM64_REG_SP, 0x7F000800)
    uc.reg_write(A.UC_ARM64_REG_X30, 0x10)
    try:
        uc.emu_start(FILL, 0x10, count=20000)
    except U.UcError:
        pass                                        # it leaves past the table: what was filled is what is read
    out = []
    for i in range(len(SONGS)):
        page(TABLE + STRIDE * i + 0x48)
        f = struct.unpack("<Q", bytes(uc.mem_read(TABLE + STRIDE * i + 0x48, 8)))[0]
        if not f or not prog.in_text(f):
            raise ValueError("song record %d has no running function (another build?)" % i)
        out.append(f)
    return out


def main(argv):
    with open(argv[0], "rb") as f:
        prog = stock_scan64.Program64(f.read())
    prog._ensure()
    with open(argv[1], encoding="utf-8", newline="") as f:
        text = f.read()
    nl = "\r\n" if "\r\n" in text else "\n"
    if BEGIN in text:
        a, b = text.index(BEGIN), text.index(END)
        text = text[:a].rstrip("\r\n") + nl + text[b + len(END):].lstrip("\r\n")
    first = 1 + text.count("gmode_name_")

    def site(key, va):
        return "site  %s  0x%08x 0x%08x 0x%08x" % (key, va, prog.word(va), prog.word(va + 4))
    rows = [BEGIN, "# gmode_start puts the record (gmode_song) in the player's word of gmode_pick and begins the picked",
            "# song; gmode_is: that song's own \"am I running\"", "data  gmode_pick  0x%08x" % PICK]
    for i, f in enumerate(running(prog)):
        n = first + i
        rows += ["text  gmode_name_%d  %s" % (n, SONGS[i]), site("gmode_start_%d" % n, START),
                 "value gmode_song_%d  %d" % (n, i), site("gmode_is_%d" % n, f)]
    with open(argv[1], "w", encoding="utf-8", newline="") as f:
        f.write(text.rstrip("\r\n") + nl + nl.join(rows + [END]) + nl)
    print("%d songs written" % len(SONGS))


if __name__ == "__main__":
    main(sys.argv[1:])
