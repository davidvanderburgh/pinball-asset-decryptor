#!/usr/bin/env python3
"""totan.py - what the Pedretti rig's scripts ask about an update zip and the game program in it.

  totan.py size <zip>            the unpacked size in bytes; exit 4 when it is not an Arabian Nights update
  totan.py unpack <zip> <dir>    <dir>/update/... and names.json; exit 4 for a version the rig does not know, 5 when
                                 the zip is damaged
  totan.py same <pp> <pp>        exit 0 when both are the same version of the program, with or without modes in it
"""
import importlib.util
import json
import os
import re
import struct
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
TITLE = "Tales of the Arabian Nights"
#: what the game opens; an update holds more (the maker's installer), which a machine never keeps
NEEDS = ("pp", "version.json", "andata/dtt.so", "andata/i2c.so", "andata/usb.so")
#: the switch the game's names leave without a word a person knows it by
RENAMED = {"D5": "ESCAPE", "D6": "DOWN", "D7": "UP", "D8": "ENTER"}


class Refused(Exception):
    """Not something this rig runs, in words for the user."""


def modes():
    """tools/pedretti_emu/modes/mkpedmodes.py: it reads the program's names already."""
    spec = importlib.util.spec_from_file_location("mkpedmodes", os.path.join(HERE, "modes", "mkpedmodes.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def members(path):
    """({name in NEEDS: ZipInfo}) of the update at *path*."""
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
    except (zipfile.BadZipFile, EOFError):
        raise Refused("%s is not a %s update zip" % (os.path.basename(path), TITLE)) from None
    for i in infos:
        name = i.filename.replace("\\", "/")
        if name.endswith("update/pp"):
            root = name[:-len("pp")]
            found = {j.filename.replace("\\", "/")[len(root):]: j for j in infos
                     if j.filename.replace("\\", "/").startswith(root)}
            missing = [n for n in NEEDS if n not in found]
            if not missing:
                return {n: found[n] for n in NEEDS}
            raise Refused("this update has no %s in it" % ", ".join(missing))
    raise Refused("%s is not a %s update zip" % (os.path.basename(path), TITLE))


def code_sum(raw):
    try:
        return modes().Program(raw).code_sum()
    except Exception:                                   # noqa: BLE001 - a file that is no such program at all
        return None


def names(raw):
    """names.json for cgcboard.py: the switches, flipper switches, coils and lamps in the program's own (English) words."""
    prog = modes().Program(raw)
    ptr = prog.pointers()

    def table(sym, count):
        at = ptr[prog.syms[sym]]
        return [prog.text(ptr[at + 8 * i]).strip().lstrip("*") if at + 8 * i in ptr else "" for i in range(count)]

    def used(n):
        return bool(n) and not re.match(r"(?i)(unused|not used|null|invalid|switch \w\d$)", n)

    def wpc(i):
        return str((i - 9) // 8 * 10 + (i - 9) % 8 + 11)
    sw = {"D%d" % i if i < 9 else wpc(i): n
          for i, n in enumerate(table("hook_switch_names", 73)) if i and used(n)}
    sw.update(RENAMED)
    fl = {"F%d" % i: n for i, n in enumerate(table("hook_flipper_switch_names", 9)) if i in (2, 4) and used(n)}
    coils = {str(i): n for i, n in enumerate(table("hook_coil_names", 22)) if i and used(n)}
    lamps = {}
    for i, n in enumerate(table("hook_lamp_names", 65)):
        if i and used(n):
            col, row = divmod(i - 1, 8)
            lamps["%d%d" % (col + 1, row + 1)] = n
    return {"switches": sw, "flippers": fl, "coils": coils, "lamps": lamps}


def unpack(path, out):
    found = members(path)
    total, done = sum(i.file_size for i in found.values()) or 1, 0
    print("progress 1", flush=True)
    try:
        with zipfile.ZipFile(path) as z:
            for name, info in found.items():
                to = os.path.join(out, "update", *name.split("/"))
                os.makedirs(os.path.dirname(to), exist_ok=True)
                with z.open(info) as src, open(to, "wb") as dst:
                    while True:
                        b = src.read(1 << 22)
                        if not b:
                            break
                        dst.write(b)
                        done += len(b)
                        print("progress %d" % (95 * done // total), flush=True)
    except (zipfile.BadZipFile, EOFError, OSError, struct.error) as e:
        print("totan.py: the update zip could not be unpacked: %s" % e, file=sys.stderr)
        return 5
    pp = os.path.join(out, "update", "pp")
    with open(pp, "rb") as f:
        raw = f.read()
    with open(os.path.join(HERE, "modes", "ports", "TOTAN.json"), encoding="utf-8") as f:
        port = json.load(f)
    if code_sum(raw) != port["code_sha256"]:
        raise Refused("PAD can only play version %s of %s, and this update is another one" % (port["version"], TITLE))
    os.chmod(pp, 0o755)
    with open(os.path.join(out, "names.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(names(raw), f, indent=1)
    print("progress 100", flush=True)
    return 0


def main(argv):
    try:
        if argv[:1] == ["size"] and len(argv) == 2:
            print(sum(i.file_size for i in members(argv[1]).values()))
            return 0
        if argv[:1] == ["unpack"] and len(argv) == 3:
            return unpack(argv[1], argv[2])
        if argv[:1] == ["same"] and len(argv) == 3:
            sums = []
            for p in argv[1:]:
                with open(p, "rb") as f:
                    sums.append(code_sum(f.read()))
            return 0 if sums[0] and sums[0] == sums[1] else 1
    except Refused as e:
        print("prepare.sh: %s" % e, file=sys.stderr)
        return 4
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
