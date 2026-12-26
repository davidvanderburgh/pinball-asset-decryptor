#!/usr/bin/env python3
"""build_rig.py - build the 64-bit ARM library the Pedretti rig runs the game on (PAD-2510; developers only).

PAD has no compiler for the machine's Raspberry Pi 5, so ``prebuilt/totan_shim.so`` is built here, once, from
``totan_shim.c`` and kept.  Run it again after changing the source: ``prebuilt/sources.json`` keeps the checksums of the
source, the library and the four system libraries in ``prebuilt/sys`` (see the NOTICE there), and a test compares them.

Needs ``pip install ziglang``.
"""
import hashlib
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "prebuilt")
SRC = os.path.join(HERE, "totan_shim.c")
LIB = "totan_shim.so"


def sums():
    """{name: sha256}: the source by its text (line ends do not count), the rest byte for byte."""
    out = {}
    with open(SRC, "rb") as f:
        out["totan_shim.c"] = hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest()
    for name in [LIB] + ["sys/" + n for n in sorted(os.listdir(os.path.join(OUT, "sys"))) if ".so" in n]:
        with open(os.path.join(OUT, *name.split("/")), "rb") as f:
            out[name] = hashlib.sha256(f.read()).hexdigest()
    return out


def main():
    os.makedirs(OUT, exist_ok=True)
    subprocess.run([sys.executable, "-m", "ziglang", "cc", "-target", "aarch64-linux-gnu.2.34", "-shared", "-fPIC",
                    "-O2", "-s", "-fno-sanitize=all", "-Wall", "-Wextra", "-o", os.path.join(OUT, LIB), SRC,
                    "-Wl,-soname," + LIB, "-lpthread", "-ldl"], check=True)
    for junk in ("totan_shim.lib", "totan_shim.pdb"):
        if os.path.exists(os.path.join(OUT, junk)):
            os.remove(os.path.join(OUT, junk))
    with open(os.path.join(OUT, "sources.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(sums(), f, indent=1, sort_keys=True)
        f.write("\n")
    print("%s %d bytes" % (LIB, os.path.getsize(os.path.join(OUT, LIB))))


if __name__ == "__main__":
    main()
