"""PAD-2493's JJP proof modes: two on the mode list at one shot, one at a hole that holds the ball and lasts past its ball, one a
game event ends.  The build's own writer makes shotlamps.cfg.
proof_pad2493_jjp_stage.py <out dir> gnr|woz|wonka"""
import json, os, shutil, sys  # noqa: E401
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "tools", "jjp_emu"))
#          game, port, the list's shot, the hole, the event mode's shot, the two scoring shots
SW = {"gnr": ("GunsNRoses", "GunsNRoses-v03.03", "switch_target_jam", "switch_vuk_center_scoop", "switch_target_coma",
              "switch_orbit_right_hi switch_target_ramp_left_left"),
      "wonka": ("Wonka", "Wonka-v03.03", "switch_target_captiveball", "switch_vuk_tv", "switch_jet_top", "switch_loop_left switch_loop_right"),
      "woz": ("WizardOfOz", "WizardOfOz-v08.02", "switch_toto_1", "switch_vuk_throne", "switch_toto_4", "switch_rescue_1 switch_rescue_2")}


def main(out, title):
    game, port, shot, hole, last, score = SW[title]
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)

    def put(name, text):
        with open(os.path.join(out, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    put("title.cfg", "game = %s\ningame_state = 5\n" % game)
    base = "name = %s\ntitle = %s\nstart = %s\nshots = " + score + "\npoints = 1000\nseconds = %d\n"
    put("1_encore.mode", base % ("ENCORE", "ENCORE", shot, 14) + "starts_on = select\nselect_title = PICK YOUR SHOW\n")
    put("2_tour.mode", base % ("TOUR", "WORLD TOUR", shot + " " + hole, 40) +
        "starts_on = select\nends_on = clock\nlight_shots = #ff0000 chase\n")
    put("3_event.mode", base % ("SAVED", "UNTIL SAVED", last, 90) + "ball_save = 60\nends_on = event ball_saved\nlight_shots = #00ff00 solid\n")
    with open(os.path.join(REPO, "tools", "jjp_emu", "modes", "ports", port + ".json"), encoding="utf-8") as f:
        port = json.load(f)
    import mkjjpmodes as JM
    modes, bad = JM.check_modes(out, port)
    JM.write_shot_lamps(out, modes, port)
    print(title, "check:", bad)
    print(open(os.path.join(out, "shotlamps.cfg"), encoding="utf-8").read())


if __name__ == "__main__":
    main(*sys.argv[1:])
