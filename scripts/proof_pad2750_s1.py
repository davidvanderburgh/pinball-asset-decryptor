"""PAD-2750 rig proof on Spike 1: a grown Ghostbusters program whose feed tells how each run of a mode ended.

    proof_pad2750_s1.py grow <card.iso> <port label> <out dir>             (Windows or WSL)
    PROOF_LIVE=1 PROOF_ONLY_TWO=1 PROOF_START=9:17,8:14 python3 tools/padvm/s1/proof_scorefeed.py <card.iso> <out dir>/grown <out dir> s1
    proof_pad2750_s1.py check <out dir> s1

WON has only its time, so it is won when that runs out; LOST wants 50 shots and dies with the ball."""
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)


def grow(card, label, out):
    from pinball_decryptor.plugins import padrules_modes as RM
    from pinball_decryptor.plugins.stern import spike1_video_modes as V
    modes = os.path.join(out, "modes")
    os.makedirs(modes, exist_ok=True)
    for name, text in (("1_won", "name = WON\nstart = spinner\nshots = spinner\npoints = 10\nseconds = 8\n"),
                       ("2_lost", "name = LOST\nstart = terror_dog_target\nshots = terror_dog_target\npoints = 1000\n"
                                  "seconds = 300\ncomplete = 50\n")):
        with open(os.path.join(modes, name + ".mode"), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    mk = RM.maker("s1m").mk()
    port = mk.load_port(label)
    elf = os.path.join(out, "game.stock")
    with open(elf, "wb") as f:
        f.write(V._card_game(card)[0])
    V.build(None, None, os.path.join(out, "grown"), "modes", port["game"], game_elf=elf, log=lambda m, *a: print(str(m)[:200]),
            rules=mk.rules_h(modes, port), feed=dict(V.feed_names(card), initials=False, live=True))


def check(out, prefix):
    """What came during the games, through the app's trophies, then the same check as every other maker's."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import proof_pad2750_server as S
    during = json.load(open(os.path.join(out, prefix + "_live.json")))["during"]
    folder = os.path.join(out, "seen")
    os.makedirs(folder)
    book = S.book(folder)
    names = {v["id"]: v["name"] for v in book.view()}
    with open(os.path.join(folder, "posts.jsonl"), "w") as f, open(os.path.join(folder, "awards.txt"), "w") as w:
        for t, doc in during:
            f.write(json.dumps([t, doc]) + "\n")
            for a in book.heard("10.0.0.5", doc, S.NAMES):
                w.write("%s -> %s\n" % (names[a["trophy"]], a["name"]))
    return S.check(folder)


if __name__ == "__main__":
    if sys.argv[1] == "grow":
        grow(*sys.argv[2:5])
    else:
        sys.exit(check(*sys.argv[2:4]))
