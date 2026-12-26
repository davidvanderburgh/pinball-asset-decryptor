#!/usr/bin/env python3
"""build_fh2.py - build what a Funhouse 2.0 Write puts in the game program (PAD-2516), like build_totan.py.

``prebuilt/fh2_rules.so`` (plugins/pedretti/padrules_fh2.c around tools/padvm/padrules.h) and ``prebuilt/fh2_stub.bin``
(fh2_stub.c, which starts it).  Run it again after changing any of the sources or the port's sounds:
``fh2_sources.json`` keeps their checksums and a test compares them.  Needs ``pip install ziglang``.  The game itself
needs glibc 2.34, so the library may too.

``--trace <file>`` builds only the library, into <file>, with the rig's log lines in it.
"""
import json
import os
import shutil
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mkfh2modes as FH  # noqa: E402
from build_totan import LD, zig  # noqa: E402

TARGET = ("-target", "arm-linux-gnueabihf.2.34", "-mcpu=cortex_a53", "-O2", "-Wall", "-fomit-frame-pointer")


def stub_bytes(elf):
    """The one section of the linked stub at *elf*, refused when it has any data or fixed address."""
    with open(elf, "rb") as f:
        raw = f.read()
    shoff, = struct.unpack_from("<I", raw, 32)
    shnum, stridx = struct.unpack_from("<HH", raw, 48)
    sec = [struct.unpack_from("<10I", raw, shoff + 40 * i) for i in range(shnum)]
    strs = sec[stridx][4]
    named = {raw[strs + s[0]:raw.index(b"\0", strs + s[0])].decode(): s for s in sec}
    t = named[".text"]
    if named.get(".bad", (0,) * 6)[5] or any(s[1] in (4, 9) for s in sec) or t[3]:
        raise SystemExit("the stub has data or fixed addresses: keep it to code and strings")
    return raw[t[4]:t[4] + t[5]]


def library(tmp, out, *more):
    with open(os.path.join(tmp, "fh2_title.h"), "w", encoding="utf-8", newline="\n") as f:
        f.write(FH.title_h())
    zig(*TARGET, "-shared", "-fPIC", "-fvisibility=hidden", "-Wno-unused-function", "-I" + tmp,
        "-I" + os.path.dirname(FH.CORE_H), *more, "-o", out, FH.HOST_C)


def main():
    with tempfile.TemporaryDirectory(prefix="pad_fh2_") as tmp:
        if sys.argv[1:2] == ["--trace"]:
            library(tmp, os.path.join(tmp, "t.so"), "-DFH_TRACE")
            shutil.copyfile(os.path.join(tmp, "t.so"), sys.argv[2])
            return
        library(tmp, os.path.join(tmp, FH.LIB))
        script, elf = os.path.join(tmp, "stub.ld"), os.path.join(tmp, "stub.elf")
        with open(script, "w", encoding="ascii") as f:
            f.write(LD)
        zig(*TARGET, "-marm", "-fPIC", "-nostdlib", "-static", "-fno-stack-protector", "-fno-builtin",
            "-fno-unwind-tables", "-fno-asynchronous-unwind-tables", "-Wl,-T," + script, "-o", elf, FH.STUB_C)
        stub = stub_bytes(elf)
        shutil.copyfile(os.path.join(tmp, FH.LIB), os.path.join(FH.MK.PREBUILT, FH.LIB))
    with open(os.path.join(FH.MK.PREBUILT, FH.STUB), "wb") as f:
        f.write(stub)
    with open(os.path.join(FH.MK.PREBUILT, "fh2_sources.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(FH.source_sums(), f, indent=1, sort_keys=True)
        f.write("\n")
    print("%s %d bytes, %s %d bytes" % (FH.LIB, os.path.getsize(os.path.join(FH.MK.PREBUILT, FH.LIB)), FH.STUB, len(stub)))


if __name__ == "__main__":
    main()
