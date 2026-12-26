#!/usr/bin/env python3
"""build_aaiw.py - build what an Alice's Adventures in Wonderland Write puts on the machine (PAD-2516).

``prebuilt/aaiw_rules.so`` is plugins/dp/padrules_aaiw.c around tools/padvm/padrules.h.  Run it again after changing
either, or the port's sounds: ``aaiw_sources.json`` keeps their checksums and a test compares them.  Needs
``pip install ziglang``.  The machine has glibc 2.37; the library asks for 2.34, where threads moved into it.

``--trace <file>`` builds only the library, into <file>, with the rig's log lines in it.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mkaaiwmodes as AW  # noqa: E402

FLAGS = ("-target", "x86_64-linux-gnu.2.34", "-mcpu=x86_64_v2", "-O2", "-Wall", "-Wno-unused-function",
         "-shared", "-fPIC", "-fvisibility=hidden", "-fno-sanitize=all", "-s")


def library(tmp, out, *more):
    with open(os.path.join(tmp, "aaiw_title.h"), "w", encoding="utf-8", newline="\n") as f:
        f.write(AW.title_h())
    subprocess.run([sys.executable, "-m", "ziglang", "cc", *FLAGS, "-I" + tmp, "-I" + os.path.dirname(AW.CORE_H), *more,
                    "-o", out, AW.HOST_C], check=True)


def main():
    with tempfile.TemporaryDirectory(prefix="pad_aaiw_") as tmp:
        out = os.path.join(tmp, AW.LIB)
        if sys.argv[1:2] == ["--trace"]:
            library(tmp, out, "-DAW_TRACE")
            shutil.copyfile(out, sys.argv[2])
            return
        library(tmp, out)
        os.makedirs(AW.PREBUILT, exist_ok=True)
        shutil.copyfile(out, os.path.join(AW.PREBUILT, AW.LIB))
    with open(os.path.join(AW.PREBUILT, "aaiw_sources.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(AW.source_sums(), f, indent=1, sort_keys=True)
        f.write("\n")
    print("%s %d bytes" % (AW.LIB, os.path.getsize(os.path.join(AW.PREBUILT, AW.LIB))))


if __name__ == "__main__":
    main()
