"""Says which sources the shipped Unity and pinHeck mode runtimes were built from (PAD-2367).

    python prebuilt_stamp.py            print what is out of date
    python prebuilt_stamp.py --write    after a rebuild: write the stamps

A changed source with an old prebuilt beside it would ship a runtime without the change.  Each prebuilt
folder's sources.sha names the sources it was built from; tests/test_pad2367_prebuilts.py compares.
"""
import glob
import hashlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
#: runtime folder: what its build reads.  BlocksStandIn.cs is only for the tests
SOURCES = {"unity": ("Pad*.cs", "glue_*.cs", "hold_*.cs", "own_*.cs", "*.c", "../../../padvm/padvm_health.h",
                     "../../../jjp_emu/padclips.h", "../../../jjp_emu/padthemes.h", "../../../jjp_emu/padcalendar.h"),
           "pinheck": ("*.c", "*.ld", "hooks.py", "../../../pb_modes/sdk/pad_mode.h")}


def digest(folder):
    h = hashlib.sha256()
    for path in sorted(p for pat in SOURCES[folder] for p in glob.glob(os.path.join(HERE, folder, pat))):
        with open(path, "rb") as f:
            h.update(os.path.basename(path).encode() + b"\0" + f.read().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


def stamp(folder):
    return os.path.join(HERE, folder, "prebuilt", "sources.sha")


def current(folder):
    try:
        with open(stamp(folder), encoding="ascii") as f:
            return f.read().strip() == digest(folder)
    except OSError:
        return False


if __name__ == "__main__":
    for name in SOURCES:
        if "--write" in sys.argv[1:]:
            with open(stamp(name), "w", encoding="ascii", newline="\n") as out:
                out.write(digest(name) + "\n")
        print("%s: %s" % (name, "current" if current(name) else "OUT OF DATE, build it again"))
