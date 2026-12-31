"""PAD-2789's JJP proof mode on Guns N' Roses, whose key is the one at hand and which has no drop targets: three of its standup
targets stand in for two banks, so the C++ the block makes runs on the real game.  proof_pad2789_jjp_stage.py <out dir>"""
import json, os, shutil, sys  # noqa: E401
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from pinball_decryptor.plugins.jjp import block_drops as DR, block_modes as BM  # noqa: E402

LEFT, OTHER = ["switch_target_ramp_left_left", "switch_target_ramp_left_right"], ["switch_target_upf"]
START = "switch_target_coma"
DR.GROUPS["GunsNRoses"] = [("left", "left", [DR._u("coil_coma_gate", None, *LEFT)]), ("other", "other", [DR._u("coil_coma_gate", None, *OTHER)])]


def main(out):
    with open(os.path.join(REPO, "tools", "jjp_emu", "modes", "ports", "GunsNRoses-v03.03.json"), encoding="utf-8") as f:
        port = json.load(f)

    def hit(what, when, text):
        return {"hat": {"kind": "drop_hit", "what": what, "when": when}, "do": [{"op": "log", "text": "SAYS " + text}]}
    prog = {"format": 1, "scripts": [
        {"hat": {"kind": "shot", "shot": START, "when": "idle"}, "do": [{"op": "start_mode"}]},
        {"hat": {"kind": "mode_start"}, "do": [{"op": "log", "text": "SAYS runs"}]},
        hit("left", "running", "one"), hit("*", "any", "any"), hit("*", "idle", "idle")]}
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    bad = BM.problems(prog)
    print("problems:", bad)
    for name, text in (("title.cfg", "game = GunsNRoses\ningame_state = 5\n"),
                       ("1_drops.mode", "name = DROPS\ntitle = DROPS\nstart = switch_trough_jam\nshots = %s\npoints = 10\n"
                        "seconds = 60\ncode = drops\n" % LEFT[0]),
                       ("drops.cpp", BM.to_cpp(prog, "DROPS", "drops", port=port)), ("switches.txt", " ".join(LEFT + OTHER + [START]) + "\n")):
        with open(os.path.join(out, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
