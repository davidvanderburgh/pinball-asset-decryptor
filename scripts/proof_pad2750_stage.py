"""PAD-2750 rig proof overlay for the Unity, Godot and P-ROC games and Pinball Brothers' Queen: WON starts with each ball and
has only its time; LOST starts at a lane, scores there and ends with the ball. The score feed goes to this PC, live.
proof_pad2750_stage.py unity|godot|bof|ap|dp|pb <feed port> <out dir>"""
import io
import os
import sys
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (("tools", "proc_modes"), ("tools", "bof_emu", "modes"), ("tools", "spooky_emu", "modes"), ()):
    sys.path.insert(0, os.path.join(REPO, *p))
KINDS = {"unity": ("mkspkmodes", "halloween_78-1.18.1", "slingl"), "godot": ("mkspkmodes", "legends_of_tera-2025.10.08", "inlane_left"),
         "bof": ("mkbofmodes", "labyrinth-2026.01.30", "inlane_left"), "ap": ("mkprocmodes", "", "leftInlane"),
         "dp": ("mkprocmodes", "", "leftInlane"), "pb": ("", "", "captive_ball")}


def write(path, text):
    with io.open(path, "w", newline="\n") as f:
        f.write(text)


def modes(folder, start):
    write(os.path.join(folder, "1_won.mode"), u"name = WON\nstart_on = ball_start\nshots = %s\npoints = 10\nseconds = 8\n" % start)
    write(os.path.join(folder, "2_lost.mode"), u"name = LOST\nstart = %s\nshots = %s\npoints = 1000\nseconds = 300\ncomplete = 50\n" % (start, start))


def queen(feed, out, start):
    os.environ["PAD_PB_MODES_DIR"] = os.path.abspath(os.path.join(out, "modes"))
    from pinball_decryptor.plugins.pb import custom_modes as CM, score_feed as PF
    label = next(x for x in CM.labels() if x.lower().startswith("queen") and "2.1" in x) if hasattr(CM, "labels") else os.environ["PB_LABEL"]
    d = CM.title_dir(label)
    for n in os.listdir(d):
        if n.endswith(".mode"):
            os.remove(os.path.join(d, n))
    modes(d, start)
    PF.save(label, True, "http://127.0.0.1:%s/scores" % feed)
    PF.save_live(label, True)
    vm = os.path.abspath(os.path.join(out, "vm"))
    os.makedirs(vm, exist_ok=True)
    CM.stage(label, vm)
    return 0


def main(kind, feed, out):
    maker, label, start = KINDS[kind]
    if kind == "pb":
        return queen(feed, out, start)
    label = label or os.environ["PORT_LABEL"]
    mk = __import__(maker)
    port = mk.load_port(label)
    md, pad = os.path.join(out, "modes"), os.path.join(out, "pad")
    os.makedirs(md, exist_ok=True)
    write(os.path.join(md, "title.cfg"), u"game = %s\n" % port.get("game", label))
    modes(md, start)
    _m, problems = mk.check(md, port) if hasattr(mk, "check") else mk.check_modes(md, port)
    for p in problems:
        print("PROBLEM", p)
    if problems:
        return 1
    if kind != "dp":            # DP: run_game.sh takes the modes folder and lays the runtime beside it
        mk.stage(md, pad, port)
    write(os.path.join(md if kind == "dp" else os.path.join(pad, "modes"), "scorefeed.cfg"),
          u"feed http://127.0.0.1:%s/scores\ntitle %s\nlive\n" % (feed, label))
    print("ok")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
