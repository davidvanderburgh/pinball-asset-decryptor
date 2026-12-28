"""PAD-2496 rig proof overlays: a two-player co-op game with edited handicap levels, awards and characters, and one mode.
proof_pad2496_stage.py <title> <out dir>   writes <out>/<title>/{modes,pad,names.sh}   (proof_pad2493_stage.py's games)"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import proof_pad2493_stage as S

write = S.P.write
CFG = """coop = on
handicap = 2 -2
handicap_levels = 60 75 90 110 150 175
handicap_ball_save = -6 -4 -2 4 10 15
awards = points, mode_points, modes_won: MODE MASTER, modes_started, longest_ball
characters = on
character1 = THE CLOCK | more_time | Modes last longer
character2 = LUCKY | fewer_shots | Modes need fewer shots
character3 = THE STAR | double_points | Modes score double
character4 = THE GUARD | ball_save | Longer ball save
"""


def put(path, text):
    """2493's modes, but the title.cfg gets this ticket's rows and only one mode is kept, a finishable one."""
    name = os.path.basename(path)
    if name == "title.cfg":
        text += CFG
    elif name == "1_alpha.mode":
        keep = {ln.split(" = ")[0]: ln for ln in text.splitlines()}
        text = "\n".join(["name = ALPHA", keep["start"], keep["shots"], "points = 1000", "seconds = 40", "complete = 4",
                          "complete_points = 5000"]) + "\n"
    elif name.endswith(".mode"):
        return
    write(path, text)
    if name == "names.sh":
        for d, _s, fs in os.walk(os.path.dirname(path)):
            for f in fs:
                if f in ("title.cfg", "padmodes.cfg"):
                    for ln in open(os.path.join(d, f), encoding="utf-8"):
                        if ln.startswith("character_buttons"):
                            pick = ln.split()[-1]
                            with open(path, "a", newline="\n", encoding="utf-8") as o:
                                o.write("N_PICK=%s I_PICK=%s\n" % (pick, IDS.get(pick, pick)))
                            return


IDS = {}
if __name__ == "__main__":
    mk = __import__(S.T[sys.argv[1]][0])
    IDS.update((S.ties.token(k), v) for k, v in (mk.load_port(S.T[sys.argv[1]][1]).get("switch_ids") or {}).items())
    S.P.write = put
    try:
        rc = S.main(*sys.argv[1:3])
    except IndexError:                          # its last line prints 2493's third mode, which is not here
        rc = 0
    print(sys.argv[1], "staged" if not rc else "FAILED")
    sys.exit(rc)
