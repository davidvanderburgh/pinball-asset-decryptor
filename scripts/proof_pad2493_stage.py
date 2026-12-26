"""PAD-2493 rig proof overlays: two modes picked from a list on one shot, a mode that runs on after its ball with its
scoring shots lit, and a mode that ends on a game event
(it starts as a ball starts and ends on that ball's first playfield switch).
proof_pad2493_stage.py <title> <out dir>   writes <out>/<title>/{modes,pad,names.sh}"""
import os, shutil, sys
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(REPO, "scripts"), REPO] + [os.path.join(REPO, "tools", *d) for d in (
    ("mode_ties",), ("proc_modes",), ("bof_emu", "modes"), ("pb_modes",), ("spooky_emu", "modes"))]
import proof_pad2367_stage as P                                               # its title table and small helpers
import ties
T = dict(P.T)
T.update({"queen": ("mkpbmodes", "queen-2.1G", ("", "")), "ed": ("mkspkmodes", "evil_dead-2026.07.15", ("", "")), "scooby": ("mkspkmodes", "scooby_doo-2025.12.01.09", ("", "")),
          "bbq": ("mkprocmodes", "bbq-24.07.04", ("", "")), "hw": ("mkprocmodes", "hot_wheels-21.10.24", ("", ""))})


def main(title, out):
    maker, label, _runs = T[title]
    out = os.path.join(out, title)
    shutil.rmtree(out, ignore_errors=True)
    md = os.path.join(out, "modes"); os.makedirs(md)
    mk = __import__(maker)
    port = mk.load_port(label)
    names = [ties.token(s if isinstance(s, str) else s["name"]) for s in port["switches"]]
    tied = {n.lower(): ls for n, ls in ties.load(port).items()}
    free = []
    for word in ("inlane", "spinner", "sling", "target", "standup", "orbit", "lane", "ramp"):
        free += [n for n in names if word in n.lower() and n not in free and not ties.rests(n)
                 and not any(w in n.lower() for w in ("shooter", "eos", "flipper", "opto", "passive", "drop"))]
    lit = ([n for n in free if n.lower() in tied] or [n for n in names if n.lower() in tied and not ties.rests(n)])[:3]
    start, at, quiet = [n for n in free if n not in lit][:3]
    scoop = next((n for n in names if ties.rests(n)), "")

    def mode(name, *lines):
        P.write(os.path.join(md, name), "".join(x + "\n" for x in lines))
    ex = os.path.join(REPO, "tools", "spooky_emu", "modes", "examples", label, "title.cfg")      # a game's fonts: Evil Dead's
    fonts = [ln for ln in open(ex, encoding="utf-8") if ln.startswith("font_")] if os.path.isfile(ex) else []     # default draws blocks
    P.write(os.path.join(md, "title.cfg"), "game = %s\n" % port.get("game", label) + "".join(fonts))
    shots = "shots = " + " ".join(lit)
    for f, n in (("1_alpha.mode", "ALPHA"), ("2_beta.mode", "BETA")):
        mode(f, "name = " + n, "start = %s %s" % (start, scoop), "starts_on = select", "select_title = PICK YOUR MODE", shots,
             "points = 1000", "seconds = 6")
    mode("3_carry.mode", "name = CARRY ON", "start = " + at, shots, "points = 1000", "seconds = 60", "ends_on = clock",
         "light_shots = #ff0000 blink")
    mode("4_event.mode", "name = EVENT", "start_on = ball_start", shots, "points = 1000", "seconds = 90", "ends_on = event valid_playfield")
    got, bad = (mk.check if hasattr(mk, "check") else mk.check_modes)(md, port)
    for p in bad:
        print("PROBLEM", p)
    if bad:
        return 1
    if maker == "mkpbmodes":
        os.environ["PAD_PB_MODES_DIR"] = os.path.join(out, "all")
        from pinball_decryptor.plugins.pb import custom_modes
        os.makedirs(custom_modes.title_dir(label), exist_ok=True)
        custom_modes.stage(label, os.path.join(out, "pad"), folder=md)
    else:
        mk.stage(md, os.path.join(out, "pad"), port)
        if title == "tbl":                       # its rig takes the mode files themselves: the staged ones, as the app's Try it
            for f in os.listdir(md):
                if os.path.isfile(os.path.join(out, "pad", "modes", f)):
                    shutil.copy(os.path.join(out, "pad", "modes", f), os.path.join(md, f))
    ids = {ties.token(k): v for k, v in (port.get("switch_ids") or {}).items()}
    pick = ""
    for d, _s, fs in os.walk(out):
        for f in fs:
            if f == "1_alpha.mode":
                for ln in open(os.path.join(d, f), encoding="utf-8"):
                    if ln.startswith("select_buttons"):
                        pick = ln.split()[-1]
    P.write(os.path.join(out, "names.sh"), "VID= EXT=\n" + "".join("N_%s=%s I_%s=%s\n" % (k, v, k, ids.get(v, v)) for k, v in (
        ("SHOT", lit[0]), ("START", start), ("AT", at), ("QUIET", quiet), ("SCOOP", scoop), ("PICK", pick))))
    print(title, "ok", open(os.path.join(out, "names.sh")).read().replace("\n", " | "), "lit", ties.lit(got[2], port)[0])
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
