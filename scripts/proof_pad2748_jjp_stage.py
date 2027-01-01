"""PAD-2748's JJP proof mode on Guns N' Roses, run by proof_pad2789_jjp.sh: three standup targets stand in for two banks, as in
PAD-2789's, and proof_pad2748.py's mode logs how they stand: left bank, every bank, its two targets (1 up, 2 partly down, 4 down).
Their switches are then held closed, as a target that is down holds its own.  proof_pad2748_jjp_stage.py <out dir>"""
import json, os, shutil, sys  # noqa: E401
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools", "spooky_emu", "modes", "proc")]
import proof_pad2789_jjp_stage as J  # noqa: E402  (names the two stand-in banks)
import proof_pad2748 as P  # noqa: E402

A, B, C = J.LEFT + J.OTHER
HOLDS = [(A, 2241), (",".join((A, B)), 4244), (",".join((A, B, C)), 4444), (C, 1211)]


def main(out):
    with open(os.path.join(J.REPO, "tools", "jjp_emu", "modes", "ports", "GunsNRoses-v03.03.json"), encoding="utf-8") as f:
        port = json.load(f)
    made = P.program("left", 2)(J.START)
    prog = {"format": 1, "vars": made["vars"], "scripts": [s for s in made["scripts"] if s["hat"].get("when") != "running"]}
    prog["scripts"][1]["do"][0]["text"] = "SAYS runs"
    bad = J.BM.problems(prog)
    print("problems:", bad)
    steps = ["press " + J.START, "wait SAYS runs 8", "sleep 3"] + [s for h, _n in HOLDS for s in ("hold %s 3" % h, "sleep 3")]
    want = "1111 " + " ".join("%d 1111" % n for _h, n in HOLDS)
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    for name, text in (("title.cfg", "game = GunsNRoses\ningame_state = 5\n"),
                       ("1_drops.mode", "name = DROPS\ntitle = DROPS\nstart = switch_trough_jam\nshots = %s\npoints = 10\n"
                        "seconds = 60\ncode = drops\n" % A),
                       ("drops.cpp", J.BM.to_cpp(prog, "DROPS", "drops", port=port)), ("switches.txt", " ".join((A, B, C, J.START)) + "\n"),
                       ("steps.txt", "\n".join(steps) + "\n"), ("want.txt", want + "\n")):
        with open(os.path.join(out, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
