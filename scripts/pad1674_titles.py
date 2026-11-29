"""PAD-1674: every JJP title's video mode verdict, from the static checks (C:/tmp/PAD-1674/titles.sh in the app's Linux:
each title's root restored from its stock ISO, this runtime built against its glibc, `jjpport.py --video-into` read off
its game binary and Allegro), into the port reports and the plan doc's table.

    python scripts/pad1674_titles.py <titles dir>            the table (markdown) on stdout
    python scripts/pad1674_titles.py <titles dir> --write    and each title's video section into modes/ports/<title>.json
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
PORTS = os.path.join(REPO, "tools", "jjp_emu", "modes", "ports")
sys.path.insert(0, REPO)
from pinball_decryptor.plugins.jjp import custom_modes as CM  # noqa: E402
from pinball_decryptor.plugins.jjp import video_modes as JV  # noqa: E402

ORDER = ["Wonka-v03.03", "GunsNRoses-v03.03", "CHAKAs_LOTLJ_V1.0_GNR_LE_3.03", "EltonJohn-v02.03", "Godfather-v02.03",
         "Pirates-v01.01", "ToyStory-v02.04", "Hobbit-v04.02", "DialedIn-v02.02", "WizardOfOz-v08.02"]


def built(tdir, label):
    log = os.path.join(tdir, "titles.log")
    lines = open(log, encoding="utf-8", errors="replace").read().splitlines() if os.path.isfile(log) else []
    ok = [ln for ln in lines if ln.startswith(label + ": runtime build rc=0")]
    return ok[-1].split("(")[-1].rstrip(")") if ok else ""


def row(tdir, label):
    p = os.path.join(tdir, label + ".port.json")
    port = CM.load_port(label) or {}
    v = (json.load(open(p, encoding="utf-8")).get("video") if os.path.isfile(p) else None) or port.get("video")
    name = CM.display_name(label, port)
    sw, word = JV.third_button(label)
    holders = ", ".join(s.replace("switch_", "") for s in JV.holder_switches(label)[:4])
    proven = {"Wonka-v03.03": "emulator-proven (win, loss, live, a tilt; 3 screen sizes)"}.get(label, "")
    if not v:
        return "| %s | %s | %s | not read yet | | | %s |" % (name, word.title(), holders, proven or "statically: switches only")
    lvl = "the game's read" if v.get("third_button_level") else "its releases reported"
    rt = built(tdir, label) or ("built (the rig's)" if label == "Wonka-v03.03" else "-")
    holds = ", ".join(v.get("kick_classes", [])[:5]) + (" + BallHolder" if v.get("ball_holder") else "")
    verdict = "plays" if v.get("can_play") else "does NOT play: missing " + ", ".join(v.get("missing", []))
    return "| %s | %s (%s) | %s | %s | %s | %s | %s |" % (
        name, word.title(), lvl, holders, holds, rt, verdict, proven or "statically")


def main():
    tdir = sys.argv[1]
    out = ["| Title | Third button (its read) | Ball places by switch (New video mode starts at the first) | "
           "Ball devices it can hold (kick gate) | This runtime built on its glibc | Verdict | How |",
           "|---|---|---|---|---|---|---|"]
    for label in ORDER:
        out.append(row(tdir, label))
    print("\n".join(out))
    if "--write" in sys.argv:
        for label in ORDER:
            p = os.path.join(tdir, label + ".port.json")
            if not os.path.isfile(p):
                continue
            v = json.load(open(p, encoding="utf-8")).get("video")
            dst = os.path.join(PORTS, label + ".json")
            import collections
            rep = json.load(open(dst, encoding="utf-8"), object_pairs_hook=collections.OrderedDict)
            rep["video"] = v
            with open(dst, "w", encoding="utf-8", newline="\n") as f:
                json.dump(rep, f, indent=1)
                f.write("\n")
            print("wrote", os.path.basename(dst), "video:", "can play" if v.get("can_play") else v.get("missing"))


if __name__ == "__main__":
    main()
