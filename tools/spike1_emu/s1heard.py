"""Put the sound listener (s1heard.c) into the rig's copy of a Spike 1 game program, for the app's Sound and video
log (PAD-2754).

    python3 s1heard.py put <game program> <image.bin or "">  [what "f" says, default image.bin]
    python3 s1heard.py has <game program>                     exit 0 = the listener is in it
    python3 s1heard.py build                                  make CODE below again from s1heard.c (needs ziglang)

The listener is one more segment of the program (as tools/padvm/s1grow.py grows one for custom modes), put in the place
of a program header the game does not need: the stack's, or the note's when custom modes already took the stack's. Only
the calls that start a recording go through it. A program without the routine it listens at is left alone, and the
reason printed.

``put`` also writes ``<image.bin>``'s table of recordings beside the log (played.map.json): the game asks for one by its
place in the file, the project names it by its number.

STDLIB ONLY, like everything the rig's own python3 runs.
"""
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import zlib

from s1elf import _Elf   # same dir; the minimal ELF reader

HERE = os.path.dirname(os.path.abspath(__file__))
PLACE = "_Z36sys_flash_memory_decode_location_pdiyRhRy"
#: The routine that turns a place into a recording that plays. The other callers read fonts, scripts and check sums.
STARTS = ("_ZL20sscr_execute_op_playP12sscr_state_s",)
WAVE, LIST = "_ZL13LL_SOUND_Play", "_Z21LL_SOUND_PlaySequence"
#: What tells a program with the listener in it.
MARK = b"PAD-2754 s1heard"
PT_LOAD, PT_NOTE, PT_GNU_STACK = 1, 4, 0x6474E551
PAGE = 0x8000

#: s1heard.c, compiled; SOURCE is the checksum of the source it was made from.
SOURCE = "6fb530aa4078c1989afb380385fbdfddfcd9010e9e6ccd13a9c2f1d5771ff5aa"
CODE = (
    "eNqVUs9rE0EUfpNN0jT0MLYIomLX3Kxts157WmmlRSqsRUE91Bai+KO2kbQHqWIjSASN6aF6k8zdiwe9CIGAHnqs7T8wu5tl2/TQ"
    "gCKKh/V72/bowYW3M/N+fPO9700PUVvCjsLoP75+e2inj2i3325s283+4GSUd9knSLkvD/xX/uG/c+DPUM0juRoIWtGncH4VRRGZ"
    "yiVSvrCUi2O7Mz60s75xyTNWlNs8Vw8Sq4gr5eZN5ZNU/geqeoZV08K0Q2GOaiHPe8LcDHrpof87io6TpfxUEbkmYyIHNcaJso8W"
    "9ogc/zrRxS6Oz+zfm5FVT9pVTzyuxDnLyJ8U9YCopg05FhrS1sIa9YT8FqSoFN+RMd+hB2A4MKoGBo1pvvcm+h1GPe+FbLa6se9B"
    "LslqcA0xKir3B9WDQc4BfkqOhynGdy7E+L20FON/jKJdkhvgcNnPEmWFueIxV7IqqBkNSW6G0NDjOOcDRxOVYdRO0bhek/VgzeQe"
    "boBHTSdM1ksJ1MWYyRjzmccchdxsse8PcFirbswjg1kw57PgnIUvWYz7CZ4wb6xJsnVSKjcBXmliHWkvXdyfD+t+6FvfqHqdSmP7"
    "a4JoGXYG9l4QfRL8ohwfb0Dw/GMtodlTzP/Qb00M7ZANHGicOr0WEk35KeZ9kLsIjYTz3MvQVf8nuFsTjW1+Ux3UHWuy5uCM2qyN"
    "VSv/TaGixZGyLsuKTjtT0HxLg8ZAD0270GNA6Nde2lFuH03734HXh5psc78nAYwE/F1EnxkzibfDdzPe20nMBBiM+4t5xHHgz2xp"
    "g2gkafJdyLW+cLwt9LQnnGar86KRCXHOF5YeFPPFudlHtwrD90oL83OUG8zNLuZGaDlXwh+nuwWsg7n7uZFcaWFpvgDXbezpLz0c"
    "gKo="
)


def _code():
    import base64
    return zlib.decompress(base64.b64decode(CODE))


def _headers(raw):
    off, size, n = struct.unpack_from("<I", raw, 28)[0], *struct.unpack_from("<HH", raw, 42)
    return [(off + i * size,) + struct.unpack_from("<8I", raw, off + i * size) for i in range(n)]


def _calls(raw, loads, targets):
    """``(file offset, address, target)`` of every branch in the program to one of *targets*."""
    for (_h, _t, off, va, _pa, fs, _ms, fl, _al) in loads:
        if not fl & 1:
            continue
        words = struct.unpack_from("<%dI" % (fs // 4), raw, off)
        for i, w in enumerate(words):
            if (w & 0x0E000000) == 0x0A000000 and w >> 28 != 0xF:
                d = w & 0xFFFFFF
                to = va + i * 4 + 8 + ((d - ((d & 0x800000) << 1)) << 2)
                if to in targets:
                    yield off + i * 4, va + i * 4, to


def put(raw, name="image.bin"):
    """The program *raw* with the listener in it. ValueError says why it cannot be."""
    if MARK in raw:
        return raw
    elf = _Elf(raw)
    heads = _headers(raw)
    loads = [h for h in heads if h[1] == PT_LOAD]
    spare = [h for t in (PT_GNU_STACK, PT_NOTE) for h in heads if h[1] == t]
    if not spare:
        raise ValueError("there is no room for the listener in this game program")

    def sym(prefix):
        return next((v for k, v in sorted(elf.syms.items()) if k.startswith(prefix)), 0)
    place, wave, seq = elf.syms.get(PLACE, 0), sym(WAVE), sym(LIST)
    inside = []
    for s in STARTS:
        for k, v in elf.syms.items():
            if k.startswith(s):
                inside.append((v, v + elf.sizes.get(k, 0)))
    # custom modes' own code calls the game's routine for the sounds it passes on
    own = elf.sections and max((s["addr"] + s["size"] for s in elf.sections), default=0)
    base = (max(h[3] + h[6] for h in loads) + 0xFFFFF) & ~0xFFFFF
    code = bytearray(_code())
    struct.pack_into("<3I", code, 12, place, wave, seq)
    label = name.encode()[:31]
    code[24:24 + len(label)] = label
    code += MARK
    out = bytearray(raw)
    n = 0
    slots = {place: 0, wave: 4, seq: 8}
    slots.pop(0, None)
    ends = {v: v + elf.sizes.get(k, 0) for k, v in elf.syms.items()}
    for off, pc, to in list(_calls(raw, loads, slots)):
        if to == wave and seq <= pc < ends.get(seq, 0):
            continue                                    # the first of a sequence, listed with the rest of it
        if to == place and not (pc >= own or any(a <= pc < b for a, b in inside)):
            continue
        d = (base + slots[to] - (pc + 8)) >> 2
        if not -0x800000 <= d < 0x800000:
            raise ValueError("the listener would be out of this program's reach")
        struct.pack_into("<I", out, off, (struct.unpack_from("<I", raw, off)[0] & 0xFF000000) | (d & 0xFFFFFF))
        n += 1
    if not n:
        raise ValueError("this game program starts its sounds another way")
    at = (len(out) + PAGE - 1) & ~(PAGE - 1)
    out += bytes(at - len(out)) + code
    struct.pack_into("<8I", out, spare[0][0], PT_LOAD, at, base, base, len(code), len(code), 5, PAGE)
    return bytes(out)


def table(image):
    """``{place in image.bin: file name Extract gives the recording}``."""
    import mmap
    sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
    from pinball_decryptor.plugins.stern import spike1
    out = {}
    with open(image, "rb") as f:
        m = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            for rec in spike1.parse_master(m)["records"]:
                for track, body in enumerate(rec["tracks"]):
                    out.setdefault(body[0], spike1.wav_name(rec["idx"], track))
        finally:
            m.close()
    return out


def build():
    """CODE and SOURCE from s1heard.c, written into this file."""
    import base64
    import tempfile
    src = os.path.join(HERE, "s1heard.c")
    with tempfile.TemporaryDirectory() as tmp:
        ld, elf = os.path.join(tmp, "s.ld"), os.path.join(tmp, "s.elf")
        with open(ld, "w") as f:
            f.write("SECTIONS { . = 0; .all : { KEEP(*(.head)) KEEP(*(.text*)) KEEP(*(.rodata*)) } "
                    "/DISCARD/ : { *(.ARM*) *(.comment) *(.note*) } }")
        zig = [sys.executable, "-m", "ziglang"]
        subprocess.run(zig + ["cc", "-target", "arm-linux-musleabi", "-mcpu=arm926ej_s", "-marm", "-Os", "-fPIC",
                              "-ffreestanding", "-fno-builtin", "-fno-stack-protector", "-fno-unwind-tables", "-nostdlib", "-static",
                              "-fno-sanitize=all", "-Wl,-T," + ld, "-Wl,-e,0", "-o", elf, src], check=True)
        with open(elf, "rb") as f:
            raw = f.read()
        code = b"".join(raw[s["off"]:s["off"] + s["size"]] for s in _Elf(raw).sections
                        if s["type"] == 1 and s["addr"] == 0 and s["size"] > 56)[:4096]
        if not code:
            raise SystemExit("nothing was linked")
    me = os.path.join(HERE, "s1heard.py")
    with open(me, encoding="utf-8") as f:
        text = f.read()
    with open(src, "rb") as f:
        digest = hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest()
    b64 = base64.b64encode(zlib.compress(code, 9)).decode()
    lines = "\n".join('    "%s"' % b64[i:i + 100] for i in range(0, len(b64), 100))
    text = re.sub(r'(?m)^SOURCE = ".*"$', 'SOURCE = "%s"' % digest, text, count=1)
    text = re.sub(r'(?ms)^CODE = (""|\(.*?\n\))$', "CODE = (\n%s\n)" % lines, text, count=1)
    with open(me, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print("%d bytes" % len(code))


def main(argv):
    if argv[:1] == ["build"]:
        build()
        return 0
    if len(argv) == 2 and argv[0] == "has":
        with open(argv[1], "rb") as f:
            return 0 if MARK in f.read() else 1
    if len(argv) < 3 or argv[0] != "put":
        print(__doc__)
        return 2
    path, image = argv[1:3]
    with open(path, "rb") as f:
        raw = f.read()
    try:
        new = put(raw, *argv[3:4])
    except (ValueError, struct.error) as exc:
        print(exc)
        return 1
    # a new file, never written through: the old one may be open in a game that is going down
    with open(path + ".new", "wb") as f:
        f.write(new)
    os.chmod(path + ".new", 0o755)
    os.replace(path + ".new", path)
    if image and os.path.isfile(image):
        try:
            names = table(image)
        except Exception as exc:                           # noqa: BLE001 - the rows then show the place
            print("the recordings have no names here: %s" % exc)
            names = {}
        print(json.dumps(names))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
