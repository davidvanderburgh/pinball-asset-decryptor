#!/usr/bin/env python3
"""PAD-2134: a music-modes card for a JJP title's rig proof.
    python3 mkcard.py <title root> <game> <out modes dir>
Writes <out>/sounds.cfg and <out>/sounds/s001-s003.wav (short tones): two music modes, every music and fx
sound of the game played in turn from s001/s002 (turn lines hold in every mode, so the default mode 1 swaps
too), one mode-2 set line, a shot sound on the plunge's orbit spinner, two attract flipper sounds, and a jukebox
that holds the player-select music (streamed from memory on Godfather) with s003 its one song, so the first
game's player-select music is ours."""
import math, os, struct, sys, wave

root, game, out = sys.argv[1:4]
snd = os.path.join(root, "jjpe/gen1", game, "edata/sound")
os.makedirs(os.path.join(out, "sounds"), exist_ok=True)
for i, hz in enumerate((440, 660, 880), 1):
    with wave.open(os.path.join(out, "sounds", "s%03d.wav" % i), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(44100)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * hz * t / 44100))) for t in range(22050)))
keys = []
for sub in ("music", "fx"):
    for f in sorted(os.listdir(os.path.join(snd, sub))):
        if f.lower().endswith((".wav", ".ogg", ".opus", ".flac")):
            keys.append(sub + "/" + f)
lines = ["modes\t2\tOriginal|Remix"]
lines += ["turn\t%s\ts001.wav\ts002.wav" % k for k in keys]
lines += ["set\t2\tmusic/%s\ts003.wav" % next(k for k in keys if k.startswith("music/")).split("/", 1)[1],
          "shot\tswitch_l_orbit_spinner\ts003.wav", "attract\ts003.wav", "attract\ts001.wav", "agap\t0"]
psel = [k for k in keys if "playerselect" in k.lower()]
if psel:
    lines += ["jpool\tsongs\t" + "\t".join(psel), "jsong\tsongs\t1\ts003.wav"]
with open(os.path.join(out, "sounds.cfg"), "w", newline="\n") as f:
    f.write("\n".join(lines) + "\n")
print("card: %d game sounds in turn, %s" % (len(keys), out))
