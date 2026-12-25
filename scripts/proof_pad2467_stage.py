"""PAD-2467 rig proof overlay for the Unity, Godot and P-ROC games: one small mode and a score feed to this PC, live.
proof_pad2467_stage.py <mkspkmodes|mkbofmodes|mkprocmodes> <port label> <feed port> <out dir> [dp]"""
import io, os, sys
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (("tools", "proc_modes"), ("tools", "bof_emu", "modes"), ("tools", "spooky_emu", "modes"), ()):
    sys.path.insert(0, os.path.join(REPO, *p))
START = {"halloween_78-1.18.1": "slingl", "legends_of_tera-2025.10.08": "inlane_left", "rick_and_morty-2022.09.02": "spinner",
         "labyrinth-2026.01.30": "inlane_left"}


def write(path, text):
    with io.open(path, "w", newline="\n") as f:
        f.write(text)


def main(maker, label, feed, out, dp=""):
    mk = __import__(maker)
    port = mk.load_port(label)
    md, pad = os.path.join(out, "modes"), os.path.join(out, "pad")
    os.makedirs(md, exist_ok=True)
    write(os.path.join(md, "title.cfg"), u"game = %s\n" % port.get("game", label))
    write(os.path.join(md, "1_life.mode"), u"name = LIFE\nstart = %s\nstart_count = 9\npoints = 1000\nseconds = 12\n"
          u"complete = 0\ncomplete_points = 0\n" % START.get(label, "leftInlane"))
    _m, problems = getattr(mk, "check", None)(md, port) if hasattr(mk, "check") else mk.check_modes(md, port)
    for p in problems:
        print("PROBLEM", p)
    if problems:
        return 1
    if not dp:                  # DP: run_game.sh takes the modes folder and lays the runtime beside it
        mk.stage(md, pad, port)
    write(os.path.join(md if dp else os.path.join(pad, "modes"), "scorefeed.cfg"),
          u"feed http://127.0.0.1:%s/scores\ntitle %s\nlive\n" % (feed, label))
    print("ok")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
