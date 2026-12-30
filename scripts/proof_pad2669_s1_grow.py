"""PAD-2669 rig proof on Spike 1: a game program with the score feed, its "Also during the game" tick and one mode the spinner
starts: python proof_pad2669_s1_grow.py <card.iso> <port label> <out dir>; then, as root in WSL,
PROOF_LIVE=1 python3 tools/padvm/s1/proof_scorefeed.py <card.iso> <out dir>/grown <results dir> <prefix>"""
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from pinball_decryptor.plugins import padrules_modes as RM  # noqa: E402
from pinball_decryptor.plugins.stern import spike1_video_modes as V  # noqa: E402

card, label, out = sys.argv[1:4]
modes = os.path.join(out, "modes")
os.makedirs(modes, exist_ok=True)
with open(os.path.join(modes, "1_kaiju.mode"), "w", encoding="utf-8", newline="\n") as f:
    f.write("name = KAIJU RUSH\ntitle = KAIJU RUSH\nstart = spinner\nstart_count = 1\nshots = ghost_target\npoints = 10000\nseconds = 10\n")
mk = RM.maker("s1m").mk()
port = mk.load_port(label)
elf = os.path.join(out, "game.stock")
with open(elf, "wb") as f:
    f.write(V._card_game(card)[0])
V.build(None, None, os.path.join(out, "grown"), "modes", port["game"], game_elf=elf, log=lambda m, *a: print(str(m)[:200]),
        rules=mk.rules_h(modes, port), feed=dict(V.feed_names(card), initials=False, live=True))
