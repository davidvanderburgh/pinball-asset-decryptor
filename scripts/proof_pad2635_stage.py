"""PAD-2635 rig proof overlays: the project's lamp colours and one mode with lamps of its own.
proof_pad2635_stage.py <title> <out dir>   writes <out>/{map,preset}/<title>/{modes,pad,names.sh}   (proof_pad2493_stage.py's games)
`preset` is the same with colour_blind = red_green: the preset shows and the map waits."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import proof_pad2493_stage as S

MAP = "red 00b4a0, orange 40ff90, yellow ff5aa0, green 8000ff, cyan ff9050, blue ffd000, purple 30c0ff, magenta 60ff20, white ffb060"
write = S.P.write


def run(title, out, extra):
    mk = __import__(S.T[title][0])
    tied = S.ties.load(mk.load_port(S.T[title][1]))

    def put(path, text):
        name = os.path.basename(path)
        if name == "title.cfg":
            text += "lamp_colours = %s\n%s" % (MAP, extra)
        elif name == "1_alpha.mode":
            keep = {ln.split(" = ")[0]: ln for ln in text.splitlines()}
            low = {k.lower(): v for k, v in tied.items()}
            lamps = []
            for sw in keep["shots"].split(" = ")[1].split():
                lamps += [x for x in low.get(sw.lower(), ()) if x not in lamps]
            text = "\n".join(["name = ALPHA", "start = " + keep["start"].split(" = ")[1].split()[0], keep["shots"], "points = 1000",
                              "seconds = 15", "lamps = " + ("arrow3 arrow5" if title == "tbl" else " ".join(lamps[:2])), "lamp_color = ff2000", "lamp_blink = 0"]) + "\n"
        elif name.endswith(".mode"):
            return
        write(path, text)
    S.P.write = put
    try:
        rc = S.main(title, out)
    except IndexError:                          # its last line prints 2493's third mode, which is not here
        rc = 0
    return rc


if __name__ == "__main__":
    t, o = sys.argv[1:3]
    rc = run(t, os.path.join(o, "map"), "") or run(t, os.path.join(o, "preset"), "colour_blind = red_green\n")
    print(t, "staged" if not rc else "FAILED")
    sys.exit(rc)
