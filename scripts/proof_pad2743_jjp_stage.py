"""PAD-2743's JJP proof mode: a Ball save block on each of six switches, and what the ball saves say of themselves.
proof_pad2743_jjp_stage.py <out dir> gnr|wonka   (then build_code.sh <out dir>/saves.cpp, in Linux)"""
import json, os, shutil, sys  # noqa: E401
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from pinball_decryptor.plugins.jjp import block_modes as BM  # noqa: E402
#           game, seven switches of the playfield: short, long, stop, two at most, keep, by hand, is one on
SW = {"gnr": ("GunsNRoses", "switch_target_ramp_left_left switch_target_ramp_left_right switch_target_ramp_right_left "
              "switch_target_ramp_right_right switch_target_upf switch_target_coma switch_target_jam"),
      "wonka": ("Wonka", "switch_target_bank_1 switch_target_bank_2 switch_target_bank_3 switch_target_tv switch_target_factory "
                "switch_target_gobstopper switch_target_l_loop")}
FULL = {"flash_ms": 2000, "grace_ms": 3000, "launch": "auto", "again": "restart", "max_saves": 0, "insert": ""}


def save(seconds, **more):
    return dict(FULL, op="ball_save", seconds=seconds, **more)


def main(out, title):
    game, sw = SW[title]
    sw = sw.split()

    def on(switch, *do):
        return {"hat": {"kind": "shot", "shot": switch, "when": "any"}, "do": list(do)}
    prog = {"format": 1, "vars": [{"name": "n", "reset": "kept"}], "scripts": [
        on(sw[0], save(6)), on(sw[1], save(30, grace_ms=1000)), on(sw[2], {"op": "ball_save_stop"}),
        on(sw[3], save(30, max_saves=2)), on(sw[4], save(10, again="keep")), on(sw[5], save(20, launch="manual")),
        on(sw[6], {"op": "if", "cond": {"k": "ball_save_on"}, "then": [{"op": "log", "text": "SAYS a save is on"}],
                   "else": [{"op": "log", "text": "SAYS no save is on"}]}),
        {"hat": {"kind": "ball_saved", "when": "any"},
         "do": [{"op": "change", "var": "n", "by": {"k": "num", "v": 1}},
                {"op": "log", "what": "data", "text": "SAYS balls saved", "value": {"k": "var", "name": "n"}}]}]}
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    bad = BM.problems(prog)
    print(title, "problems:", bad)
    for name, text in (("title.cfg", "game = %s\ningame_state = 5\n" % game),
                       ("1_saves.mode", "name = SAVES\ntitle = SAVES\nstart = switch_trough_jam\nshots = %s\npoints = 10\n"
                        "seconds = 20\ncode = saves\n" % sw[0]),
                       ("saves.cpp", BM.to_cpp(prog, "SAVES", "saves")), ("switches.txt", " ".join(sw) + "\n")):
        with open(os.path.join(out, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    json.dump(prog, open(os.path.join(out, "saves.json"), "w"), indent=1)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
