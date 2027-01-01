"""Assemble whitestar_feed.asm (without and with the initials), whitestar_initials.asm and whitestar_question.asm into
pinball_decryptor/resources/whitestar_feed/feed.json: the bytes, and where each game's own addresses go in.
Needs lwasm (http://www.lwtools.ca): python build.py <path to lwasm>."""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "..", "pinball_decryptor", "resources", "whitestar_feed", "feed.json")
FEED = {"ORG": 0xC000, "SCORES": 0x1650, "CUR": 0x0340, "RAM": 0x1510, "SHADOW": 0x0240}
ASK = {"SCORES": 0x1650, "CUR": 0x0340, "RAM": 0x1510, "NAMES": 0x1210, "FAR": 0xB3E6, "SLEEP": 0xA45E,
       "TYPING": 0x0258, "PPTR": 0x0487, "RPTR": 0x048D, "BUF": 0x0524, "COUNT": 0x053D, "TIMER": 0x085E,
       "CHAMP": 0x1651, "WHO": 0x0843, "WHOSE": 0x40CB, "PAGE": 0x407E, "TAIL": 0x40C7, "QUEST": 0x4123}
ASK_BYTES = {"PAGEB": 0x3B, "SKIP": 3, "RANKED": 6, "QUESTB": 0x3A}
QUESTION = {"NAMES": 0x1210, "RAM": 0x1510, "SLEEP": 0xA45E, "TUNE": 0xF490, "START": 0x0095, "QUEUE": 0x0616}


def assemble(lwasm, source, **names):
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "o")
        subprocess.run([lwasm, "--raw", "-o", out, "-I", HERE] + ["-D%s=%d" % kv for kv in names.items()] +
                       [os.path.join(HERE, source)], check=True)
        with open(out, "rb") as f:
            return f.read()


def build(lwasm, source, words, others=None, bytes_=None):
    """``(code, fixes)``: for each name where its value goes, as ``[offset, what is added to it]``."""
    others, base = others or {}, dict(words, **(bytes_ or {}))
    code = assemble(lwasm, source, **base, **others)
    fixes = {}
    for name in base:
        size = 1 if name in (bytes_ or {}) else 2
        step = 0x0101 if size == 2 else 1
        other = assemble(lwasm, source, **dict(base, **{name: base[name] + step}), **others)
        assert len(other) == len(code)
        at = [i for i in range(len(code)) if other[i] != code[i]]
        fixes[name] = []
        while at:                                   # a word each: both its bytes go up by one
            i = at.pop(0)
            old, new = (int.from_bytes(b[i:i + size], "big") for b in (code, other))
            assert new - old == step and (size == 1 or at.pop(0) == i + 1), (name, i)
            fixes[name].append([i, old - base[name]])
    return {"code": code.hex(), "fixes": fixes}


def feed(lwasm, initials):
    made = build(lwasm, "whitestar_feed.asm", FEED, {"LIVE": 0x85, "INITIALS": initials})
    quiet = assemble(lwasm, "whitestar_feed.asm", **FEED, LIVE=0, INITIALS=initials)
    return dict(made, live=[i for i, b in enumerate(quiet) if b != bytes.fromhex(made["code"])[i]])


if __name__ == "__main__":
    lw = sys.argv[1]
    made = dict(feed(lw, 0), initials={"feed": feed(lw, 1),
                                       "ask": build(lw, "whitestar_initials.asm", ASK, {"ORG": 0x4000}, ASK_BYTES),
                                       "question": build(lw, "whitestar_question.asm", QUESTION, {"ORG": 0x4000},
                                                         {"TUNEN": 0x10})})
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", newline="\n") as f:
        json.dump(made, f, indent=1)
        f.write("\n")
    for part in (made, made["initials"]["feed"], made["initials"]["ask"], made["initials"]["question"]):
        print(len(part["code"]) // 2, "bytes", {k: len(v) for k, v in part["fixes"].items()}, part.get("live"))
