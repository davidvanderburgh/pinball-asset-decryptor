#!/usr/bin/env python3
"""build_rig.py - build the 64-bit ARM libraries the Pedretti rig runs the game on (PAD-2510; developers only).

PAD has no compiler for the machine's Raspberry Pi 5, so ``prebuilt/totan_shim.so`` is built here, once, from
``totan_shim.c`` and kept, and so is ``prebuilt/padspeed.so``, the game's clock (``../replay/padspeed.c``), which Rewind
takes back with the game (PAD-2735).  Run it again after changing a source: ``prebuilt/sources.json`` keeps the checksums of the
sources, the libraries and the four system libraries in ``prebuilt/sys`` (see the NOTICE there), and a test compares them.

Needs ``pip install ziglang``.
"""
import hashlib
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "prebuilt")
BUILDS = {"totan_shim.so": os.path.join(HERE, "totan_shim.c"),
          "padspeed.so": os.path.join(HERE, "..", "replay", "padspeed.c")}


def sums():
    """{name: sha256}: the sources by their text (line ends do not count), the rest byte for byte."""
    out = {}
    for src in BUILDS.values():
        with open(src, "rb") as f:
            out[os.path.basename(src)] = hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest()
    for name in list(BUILDS) + ["sys/" + n for n in sorted(os.listdir(os.path.join(OUT, "sys"))) if ".so" in n]:
        with open(os.path.join(OUT, *name.split("/")), "rb") as f:
            out[name] = hashlib.sha256(f.read()).hexdigest()
    return out


def main():
    os.makedirs(OUT, exist_ok=True)
    for lib, src in BUILDS.items():
        subprocess.run([sys.executable, "-m", "ziglang", "cc", "-target", "aarch64-linux-gnu.2.34", "-shared", "-fPIC",
                        "-O2", "-s", "-fno-sanitize=all", "-Wall", "-Wextra", "-o", os.path.join(OUT, lib), src,
                        "-Wl,-soname," + lib, "-lpthread", "-ldl"], check=True)
        for junk in (lib[:-3] + ".lib", lib[:-3] + ".pdb"):
            if os.path.exists(os.path.join(OUT, junk)):
                os.remove(os.path.join(OUT, junk))
        print("%s %d bytes" % (lib, os.path.getsize(os.path.join(OUT, lib))))
    with open(os.path.join(OUT, "sources.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(sums(), f, indent=1, sort_keys=True)
        f.write("\n")


if __name__ == "__main__":
    main()
