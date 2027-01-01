"""Assemble whitestar_feed.asm into pinball_decryptor/resources/whitestar_feed/feed.json: the bytes, and where each
game's own addresses go in. Needs lwasm (http://www.lwtools.ca): python build.py <path to lwasm>."""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "..", "pinball_decryptor", "resources", "whitestar_feed", "feed.json")
BASE = {"ORG": 0xC000, "SCORES": 0x1650, "CUR": 0x0340, "RAM": 0x1510, "SHADOW": 0x0240, "LIVE": 0x85}


def assemble(lwasm, **moved):
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "o")
        subprocess.run([lwasm, "--raw", "-o", out, "-I", HERE] +
                       ["-D%s=%d" % kv for kv in dict(BASE, **moved).items()] +
                       [os.path.join(HERE, "whitestar_feed.asm")], check=True)
        with open(out, "rb") as f:
            return f.read()


def build(lwasm):
    code = assemble(lwasm)
    fixes = {}
    for name in list(BASE)[:-1]:
        other = assemble(lwasm, **{name: BASE[name] + 0x0101})
        assert len(other) == len(code)
        at = [i for i in range(len(code)) if other[i] != code[i]]
        fixes[name] = []
        while at:                                   # a word each: both its bytes go up by one
            i = at.pop(0)
            old, new = (int.from_bytes(b[i:i + 2], "big") for b in (code, other))
            assert new - old == 0x0101 and at.pop(0) == i + 1, (name, i)
            fixes[name].append([i, old - BASE[name]])
    quiet = assemble(lwasm, LIVE=0)
    return {"code": code.hex(), "fixes": fixes, "live": [i for i, b in enumerate(quiet) if b != code[i]]}


if __name__ == "__main__":
    made = build(sys.argv[1])
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", newline="\n") as f:
        json.dump(made, f, indent=1)
        f.write("\n")
    print(len(made["code"]) // 2, "bytes", {k: len(v) for k, v in made["fixes"].items()}, made["live"])
