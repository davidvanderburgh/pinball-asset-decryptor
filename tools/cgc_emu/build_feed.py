#!/usr/bin/env python3
"""build_feed.py <sysroot> - build cgc_feed.so, the score feed's library (cgc_feed.c), the one the app ships.

<sysroot> is a folder with the machine's own libraries under lib/ (tools/cgc_emu/prepare.sh makes one in its cache:
$CGC_CACHE/<build>/sysroot).  Use a Debian 7 game's (Medieval Madness): the library then asks for nothing newer than
glibc 2.13, which every one of the five systems has.  The compile command is the Write's own (plugins/cgc/mods.py).
Run it on Linux with arm-linux-gnueabihf-gcc after changing any source in SOURCES, and commit both files it writes:
the library, and cgc_feed.sha256, by which a test tells a library older than its source."""
import hashlib
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SOURCES = ("tools/cgc_emu/cgc_feed.c", "tools/jjp_emu/jjp_feed.c", "tools/jjp_emu/mode_board.h", "tools/jjp_emu/jjp_week.h",
           "tools/jjp_emu/pad_names.h", "tools/jjp_emu/jjp_room_lights.h",
           "tools/spike2_emu/modes/sdk/room_lights.h", "tools/cgc_emu/cgc_names.h",
           "tools/cgc_emu/cgc_chat.h", "tools/jjp_emu/pad_chat.h", "pinball_decryptor/plugins/cgc/padrules_votes.h")


def source_hash(root=ROOT):
    h = hashlib.sha256()
    for rel in SOURCES:
        with open(os.path.join(root, rel), "rb") as f:
            h.update(f.read().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def main(sysroot):
    sys.path.insert(0, ROOT)
    from pinball_decryptor.plugins.cgc import mods as M
    libs = []
    for name in M.LINK_LIBS:
        for d in ("lib", "lib/arm-linux-gnueabihf"):
            if os.path.exists(os.path.join(sysroot, d, name)):
                libs.append(os.path.join(sysroot, d, name))
                break
        else:
            sys.exit("%s has no %s" % (sysroot, name))
    out = os.path.join(HERE, "cgc_feed.so")
    with tempfile.TemporaryDirectory() as tmp:
        compat = os.path.join(tmp, "compat.c")
        with open(compat, "w") as f:
            f.write(M.COMPAT_SOURCE)
        cmd = M.compile_command(M.CROSS_CC, out, [os.path.join(ROOT, SOURCES[0]), compat], [], libs)
        rc = subprocess.call(["sh", "-c", cmd + " -Wl,-s -Wl,--build-id=none -fdebug-prefix-map=%s=." % ROOT])
    if rc:
        sys.exit(rc)
    with open(os.path.join(HERE, "cgc_feed.sha256"), "w", newline="\n") as f:
        f.write(source_hash() + "\n")
    print("cgc_feed.so: %d bytes" % os.path.getsize(out))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
