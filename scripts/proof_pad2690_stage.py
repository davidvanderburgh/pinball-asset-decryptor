"""PAD-2690 rig proof overlays: one 20 s mode, every handicap row at 0, and a score feed to the stand-in app.
proof_pad2690_stage.py <title> <out dir> <feed port>   writes <out>/<title>/{modes,pad,names.sh}   (proof_pad2493_stage.py's games)"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import proof_pad2493_stage as S

write = S.P.write
CFG = "handicap = 0\nhandicap_ball_save = -5 -4 -1 5 10 20\n"


def put(path, text):
    """2493's modes, but title.cfg gets this ticket's rows and only one mode is kept."""
    name = os.path.basename(path)
    if name == "title.cfg":
        text += CFG
    elif name == "1_alpha.mode":
        keep = {ln.split(" = ")[0]: ln for ln in text.splitlines()}
        text = "\n".join(["name = ALPHA", " ".join(keep["start"].split()[:3]), keep["shots"], "points = 1000", "seconds = 20",
                          "complete = 0", "complete_points = 0"]) + "\n"
    elif name.endswith(".mode"):
        return
    write(path, text)


if __name__ == "__main__":
    title, out, port = sys.argv[1:4]
    S.P.write = put
    try:
        rc = S.main(title, out)
    except IndexError:                          # its last line prints 2493's third mode, which is not here
        rc = 0
    d = os.path.join(out, title)
    for at in (os.path.join(d, "modes"), os.path.join(d, "pad", "modes"), os.path.join(d, "pad")):
        if os.path.isdir(at):
            write(os.path.join(at, "scorefeed.cfg"), "feed http://127.0.0.1:%s/scores\ntitle %s\nlive\n" % (port, S.T[title][1]))
    print(title, "staged" if not rc else "FAILED")
    sys.exit(rc)
