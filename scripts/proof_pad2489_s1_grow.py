"""PAD-2489 rig proof: a Spike 1 card's game grown with captions and nothing else: python proof_pad2489_s1_grow.py <card> <label> <out dir>
Every recording gets words with its own number, so a caption can be checked against the sound the game plays."""
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from pinball_decryptor.plugins import padrules_modes as RM  # noqa: E402
from pinball_decryptor.plugins.stern import spike1_captions as C, spike1_video_modes as V  # noqa: E402

card, label, out = sys.argv[1:4]
modes = os.path.join(out, "modes")
os.makedirs(modes, exist_ok=True)
with open(os.path.join(modes, "title.cfg"), "w", encoding="utf-8", newline="\n") as f:
    f.write("captions = on\n")
said = ["Recording number %d", "This is recording number %d, and it has rather more words than two lines of the display can hold, so they go by in pages"]
with open(os.path.join(modes, "captions.cfg"), "w", encoding="utf-8", newline="\n") as f:
    for r in C._records(card):
        for t, (_off, frames, _ch, div) in enumerate(r["tracks"]):
            ms = int(frames * 1000 * (div or 1) / 44100)
            if 500 <= ms <= 15000:
                words = said[ms > 4000] % r["idx"]
                n = len(words.split())
                due = "".join(",%d" % (ms * (0.05 + 0.8 * i / n)) for i in range(n)) if os.environ.get("TIMED") else ""     # PAD-2578
                f.write("audio/idx%04d%s.wav\t%d%s\t%s\n" % (r["idx"], "-t%d" % (t + 1) if t else "", ms, due, words))
mk = RM.maker("s1m").mk()
raw, _d = V._card_game(card)
elf = os.path.join(out, "game.stock")
with open(elf, "wb") as f:
    f.write(raw)
mk.grow(modes, mk.load_port(label), elf, os.path.join(out, "grown"), log=lambda m, *a: print(m[:300]), card=card)
