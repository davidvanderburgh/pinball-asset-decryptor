"""PAD-2357 rig proof overlay: every setting on, the spoken words, and a 12 s LIFE mode on a playfield switch.
proof_pad2357_stage.py ap|dp|bof <port label> <start switch> <out dir>   (run with the app's Python on Windows)"""
import io, os, sys
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (("tools", "proc_modes"), ("tools", "bof_emu", "modes"), ("tools", "spooky_emu", "modes"), ()):
    sys.path.insert(0, os.path.join(REPO, *p))

def write(path, text):
    with io.open(path, "w", newline="\n") as f:
        f.write(text)

def main(kind, label, start, out):
    from pinball_decryptor.plugins import mode_access
    mk = __import__("mkbofmodes" if kind == "bof" else "mkprocmodes")
    port = mk.load_port(label)
    md, pad = os.path.join(out, "modes"), os.path.join(out, "pad")
    os.makedirs(md, exist_ok=True)
    write(os.path.join(md, "title.cfg"),
          u"game = %s\npractice = on\ncolour_blind = red_green\nspoken_scores = on\ncoop = on\ncompetition = on\n"
          u"handicap = 2 -2\ndifficulty = on\n" % port.get("game", label))
    write(os.path.join(md, "1_life.mode"),
          u"name = LIFE\nstart = %s\nstart_count = 1\npoints = 1000\nseconds = 12\ncomplete = 0\n"
          u"complete_points = 0\n" % start)
    print("words", mode_access.sync(md, log=lambda m, *a, **k: print(m)))
    _m, problems = mk.check(md, port)
    for p in problems:
        print("PROBLEM", p)
    if problems:
        return 1
    if kind != "dp":            # DP: run_game.sh takes the modes folder and lays the runtime beside it
        mk.stage(md, pad, port)
    print("ok")
    return 0

if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:5]))
