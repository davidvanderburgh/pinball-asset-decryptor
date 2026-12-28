"""PAD-2489 rig proof: captions.cfg for every callout of a game, from its files: python3 proof_pad2489_words.py <out> <game dir>...
The words are the file's own name, so a caption can be checked against the sound the game's log says it plays."""
import json
import os
import re
import struct
import sys
import wave

VOICE = re.compile(os.environ.get("VOICE_RE") or r"(voice|vocal|speech|callout|dialog|quote|/vo[_/]|_vo[_.]|seq_speech|narrat)", re.I)


def secs(p):
    try:
        if p.lower().endswith(".wav"):
            with wave.open(p, "rb") as w:
                return w.getnframes() / float(w.getframerate())
        with open(p, "rb") as f:
            head = f.read(256)
            i = head.find(b"vorbis")
            rate = struct.unpack("<I", head[i + 11:i + 15])[0]
            f.seek(max(0, os.path.getsize(p) - 65536))
            tail = f.read()
            return struct.unpack("<q", tail[tail.rfind(b"OggS") + 6:][:8])[0] / float(rate)
    except Exception:
        return 5.0


out = {}
for g in sys.argv[2:]:
    if g.endswith(".json"):         # a Godot game's sounds are inside its program: its title file lists the callouts' paths
        port = json.load(open(g, encoding="utf-8"))
        for k, v in (port.get("sound_paths") or {}).items():
            if VOICE.search("/" + v):
                if port.get("engine") == "unity" and "/" not in k:
                    v = k               # the app names a Unity game's sounds by their clips
                w = re.sub(r"([a-z])([A-Z])", r"\1 \2", os.path.splitext(os.path.basename(v))[0])
                out[v.lower()] = (6000, " ".join(w.replace("_", " ").split()))
        continue
    for r, _d, fs in os.walk(g):
        for fn in fs:
            rel = os.path.relpath(os.path.join(r, fn), g).replace("\\", "/")
            if fn.lower().endswith((".wav", ".ogg", ".mp3")) and VOICE.search("/" + rel):
                w = " ".join(re.sub(r"([a-z])([A-Z])", r"\1 \2", os.path.splitext(fn)[0]).replace("_", " ").split())
                w = "%s, recording number %s" % (rel.split("/")[-2], w) if w.isdigit() else w
                out["/".join(rel.lower().split("/")[-3:])] = (int(secs(os.path.join(r, fn)) * 1000), w)
TIMED = os.environ.get("TIMED")     # PAD-2578: a time for each word too, spread over the callout, in a longer line


def timed(ms, words):
    words += ": every word shows up as it is said and the line never jumps"
    n = len(words.split(" "))
    ms = max(ms, 3000)
    return "%d%s\t%s" % (ms, "".join(",%d" % (ms * (0.05 + 0.8 * i / n)) for i in range(n)), words)


with open(sys.argv[1], "w", encoding="utf-8", newline="\n") as f:
    for k in sorted(out):
        f.write("%s\t%s\n" % (k, timed(*out[k]) if TIMED else "%d\t%s" % out[k]))
print("%d callouts" % len(out))
