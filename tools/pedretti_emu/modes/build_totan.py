#!/usr/bin/env python3
"""build_totan.py - build what a Tales of the Arabian Nights Write puts in the game program (PAD-2384).

The app has no compiler for the machine's 64-bit Raspberry Pi, so the two pieces are built here, once, and kept in
``prebuilt/``: ``pad_rules.so`` (plugins/cgc/padrules_z5.c around tools/padvm/padrules.h, the video mode player,
plugins/cgc/vm_cgc_runtime.h, and the score feed, tools/cgc_emu/cgc_feed.c) and ``totan_stub.bin`` (the
code that starts it, totan_stub.c).  A project's modes and its video mode are data (mkpedmodes.py data), so neither changes with
them.  Run it again after changing any of the sources: ``sources.json`` keeps their checksums and a test compares them.

Needs ``pip install ziglang``.  Every glibc from 2.34 on can load the library; the machine has 2.36.
"""
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mkpedmodes as MK  # noqa: E402

LD = ("SECTIONS { . = 0; .text : { *(.text.entry) *(.text .text.*) *(.rodata .rodata.*) } "
      ".bad : { *(.data .data.* .bss .bss.* .got .got.*) } /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) "
      "*(.ARM*) *(.debug*) } }")


def zig(*args):
    subprocess.run([sys.executable, "-m", "ziglang", "cc", "-fno-sanitize=all", "-s", *args], check=True)


def stub_bytes(elf):
    """The one section of the linked stub at *elf*, refused when it has any data or fixed address."""
    with open(elf, "rb") as f:
        raw = f.read()
    shoff, = struct.unpack_from("<Q", raw, 40)
    shnum, stridx = struct.unpack_from("<HH", raw, 60)
    sec = [struct.unpack_from("<IIQQQQIIQQ", raw, shoff + 64 * i) for i in range(shnum)]
    strs = sec[stridx][4]
    named = {raw[strs + s[0]:raw.index(b"\0", strs + s[0])].decode(): s for s in sec}
    if named.get(".bad", (0,) * 6)[5] or any(s[1] in (4, 9) for s in sec):
        raise SystemExit("the stub has data or fixed addresses: keep it to code and strings")
    t = named[".text"]
    if t[3]:
        raise SystemExit("the stub does not start at 0")
    return raw[t[4]:t[4] + t[5]]


def main():
    out = MK.PREBUILT
    os.makedirs(out, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pad_totan_") as tmp:
        MK.write_sources(tmp)
        lib = os.path.join(tmp, MK.LIB)
        feed = os.path.join(tmp, "feed.o")                # on its own: the defines are its own too
        zig("-target", "aarch64-linux-gnu.2.34", "-c", "-fPIC", "-O2", "-Wall", "-Wno-unused-function", "-DPED_FEED",
            "-fvisibility=hidden", "-o", feed, MK.FEED_C)
        zig("-target", "aarch64-linux-gnu.2.34", "-shared", "-fPIC", "-O2", "-Wall", "-Wno-unused-function",
            "-fvisibility=hidden", "-I" + os.path.join(tmp, "include"), "-o", lib, os.path.join(tmp, "pad_rules.c"),
            os.path.join(tmp, "pad_video_modes.c"), feed, "-ldl", "-lpthread")
        script, elf = os.path.join(tmp, "stub.ld"), os.path.join(tmp, "stub.elf")
        with open(script, "w", encoding="ascii") as f:
            f.write(LD)
        zig("-target", "aarch64-linux-gnu.2.34", "-nostdlib", "-static", "-O2", "-Wall",
            "-mcmodel=tiny", "-fno-stack-protector", "-fno-builtin", "-fno-asynchronous-unwind-tables",
            "-Wl,-T," + script, "-o", elf, MK.STUB_C)
        stub = stub_bytes(elf)
        shutil.copyfile(lib, os.path.join(out, MK.LIB))
    with open(os.path.join(out, MK.STUB), "wb") as f:
        f.write(stub)
    with open(os.path.join(out, "sources.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(MK.source_sums(), f, indent=1, sort_keys=True)
        f.write("\n")
    print("%s %d bytes, %s %d bytes" % (MK.LIB, os.path.getsize(os.path.join(out, MK.LIB)), MK.STUB, len(stub)))


if __name__ == "__main__":
    main()
