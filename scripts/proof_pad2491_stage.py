"""PAD-2491 rig proof overlay: two ordinary modes, RUNNER and CHASER (no game_type), with a high score table each.
proof_pad2491_stage.py <out dir> <title>...   writes <out>/<title>/{modes,pad,names.sh} (PAD-2367's names for the switches)"""
import os, shutil, sys
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "scripts"))
import proof_pad2367_stage as P                                               # its title table and small helpers


def main(title, out):
    maker, label, _ = P.T[title]
    out = os.path.join(out, title)
    shutil.rmtree(out, ignore_errors=True)
    md = os.path.join(out, "modes")
    os.makedirs(md)
    mk = __import__(maker)
    port = mk.load_port(label)
    names = [s if isinstance(s, str) else s["name"] for s in port["switches"]]
    taken = []
    for word in ("inlane", "spinner", "sling", "target", "standup", "orbit", "lane", "ramp"):
        taken += [n for n in names if word in n.lower() and n not in taken and "shooter" not in n.lower()
                  and "opto" not in n.lower() and "passive" not in n.lower()]
    if title == "predator":
        taken = ["left_inlane", "village_target_1", "raven_1", "raven_2", "raven_3"]
    shot, start, at = taken[:3]
    P.write(os.path.join(md, "title.cfg"), "game = %s\npractice = on\n" % port.get("game", label))
    for n, name, sw, points in (("1_runner", "RUNNER", start, 5000), ("2_chaser", "CHASER", at, 7000)):
        P.write(os.path.join(md, n + ".mode"), "name = %s\nstart = %s\nshots = %s\npoints = %d\nseconds = 7\nscore_table = 5\n"
                "score_table_every = 15\nscore_table_seconds = 8\n" % (name, sw, shot, points))
    bad = (mk.check if hasattr(mk, "check") else mk.check_modes)(md, port)[1]
    for p in bad:
        print("PROBLEM", p)
    if not bad and title == "predator":
        os.environ["PAD_PB_MODES_DIR"] = os.path.join(out, "all")
        from pinball_decryptor.plugins.pb import custom_modes
        os.makedirs(custom_modes.title_dir(label), exist_ok=True)
        custom_modes.stage(label, os.path.join(out, "pad"), folder=md)
    elif not bad and title != "tbl":
        mk.stage(md, os.path.join(out, "pad"), port)
    ids = port.get("switch_ids") or {}
    P.write(os.path.join(out, "names.sh"), "".join("N_%s=%s I_%s=%s\n" % (k, v, k, ids.get(v, v))
                                                   for k, v in (("SHOT", shot), ("START", start), ("AT", at))))
    print(title, "problems" if bad else "ok", shot, start, at)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(max(main(t, sys.argv[1]) for t in sys.argv[2:]))
