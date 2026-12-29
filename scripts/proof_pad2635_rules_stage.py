"""PAD-2635 rig proof, the games whose modes are built into the game program (Spike 1, Pedretti's Arabian Nights):
proof_pad2635_rules_stage.py s1 <card> <port label> <out dir>      <out>/{map,preset}/grown, and <out>/start.txt, shot.txt
proof_pad2635_rules_stage.py totan <pp> <out dir>                  <out>/{map,preset}/pp
The project's lamp colours, and one mode with two lamps of its own; `preset` has colour_blind = red_green as well."""
import os
import sys

R = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [R, os.path.join(R, "tools", "padvm", "s1"), os.path.join(R, "tools", "pedretti_emu", "modes")]
MAP = "red 00b4a0, orange 40ff90, yellow ff5aa0, green 8000ff, cyan ff9050, blue ffd000, purple 30c0ff, magenta 60ff20, white ffb060"
MODE = """name = ALPHA
title = ALPHA
start = %s
start_count = 1
shots = %s
points = 10000
seconds = 20
lamps = %s
lamp_color = ff2000
lamp_blink = 0
"""
SWITCHES = {"GOT_LE-1_37": ("left_ramp_entrance", "left_spinner"), "ghostbusters_le-1_17": ("spinner", "ghost_target"),
            "TOTAN": ("genie_standup", "mini_standups")}


def stage(out, port, label, make):
    start, shot = SWITCHES[label]
    lamps = [x for x in port["rgb_lamps"] if "button" not in x][:2]
    for leg, extra in (("map", ""), ("preset", "colour_blind = red_green\n")):
        d = os.path.join(out, leg)
        modes = os.path.join(d, "modes")
        os.makedirs(modes, exist_ok=True)
        for name, text in (("title.cfg", "lamp_colours = %s\n%s" % (MAP, extra)), ("1_alpha.mode", MODE % (start, shot, " ".join(lamps)))):
            with open(os.path.join(modes, name), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        make(modes, d)
    for name, sw in (("start", start), ("shot", shot)):
        i = port["switch_ids"][port["switches"].index(sw)] if isinstance(port["switch_ids"], list) else port["switch_ids"][sw]
        with open(os.path.join(out, name + ".txt"), "w", newline="\n") as f:
            f.write("%d %d\n" % divmod(i, 64))


def main(a):
    if a[0] == "s1":
        import mks1modes as M
        from pinball_decryptor.plugins.stern import spike1_video_modes as V
        card, label, out = a[1:4]
        os.makedirs(out, exist_ok=True)
        raw, _d = V._card_game(card)
        elf = os.path.join(out, "game.stock")
        with open(elf, "wb") as f:
            f.write(raw)
        port = M.load_port(label)
        stage(out, port, label, lambda modes, d: M.grow(modes, port, elf, os.path.join(d, "grown"), log=lambda m, *x: print(str(m)[:200]), card=card))
    else:
        import mkpedmodes as M
        pp, out = a[1:3]
        port = M.load_port("TOTAN")
        stage(out, port, "TOTAN", lambda modes, d: print(M.build(modes, port, pp, os.path.join(d, "pp"))))


if __name__ == "__main__":
    main(sys.argv[1:])
