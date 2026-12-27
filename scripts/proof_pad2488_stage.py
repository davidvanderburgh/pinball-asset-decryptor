"""PAD-2488 rig proof, the Windows half: a title folder with quiet hours on and two modes, KNOCK and SHAKE, that fire the
knocker and the shaker from a switch each, and the overlay the app's own stage makes of it.

    python scripts/proof_pad2488_stage.py <out dir> [<name> ...]

proof_pad2488.sh writes the hours into the staged title.cfg (from the clock) and boots the overlay."""
import json
import os
import shutil
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
#: name: maker, how the title's label starts, then switch and coil of KNOCK and of SHAKE ("" for no coil)
GAMES = {
    "ap_houdini": ("ap", "houdini", "standup1", "topPop", "standup2", "shakerMotor"),
    "ap_hotwheels": ("ap", "hot_wheels", "car4", "bottomPop", "skill3", "shaker"),
    "dp_tbl": ("dp", "big_lebowski", "", "", "", ""),
    "spooky_rm": ("spooky", "rick_and_morty", "sd1", "knocker", "sd2", "shaker"),
    "spooky_h78": ("spooky", "halloween_78", "middle_left_target", "knocker", "middle_right_target", "shaker"),
    "spooky_um": ("spooky", "ultraman", "middle_left_target", "knocker", "middle_right_target", "shaker"),
    "spooky_tcm": ("spooky", "texas_chainsaw", "left_inlane", "knocker", "right_inlane", "shaker"),
    "spooky_scooby": ("spooky", "scooby_doo", "standing_target_1", "knocker", "left_spinner", "shaker"),
    "spooky_bj": ("spooky", "beetlejuice", "camera_target_left", "knocker", "camera_target_right", "shaker"),
    "spooky_ed": ("spooky", "evil_dead", "lift_bank_left_target", "knocker", "lift_bank_right_target", "shaker"),
    "spooky_lt": ("spooky", "legends_of_tera", "carrot_left", "knocker", "carrot_right", "shaker"),
    "bof_dune": ("bof", "dune", "target9", "knocker", "target8", "shaker"),
    "bof_labyrinth": ("bof", "labyrinth", "target_wiseman2", "knocker", "target_wiseman1", "shaker"),
    "bof_bonjovi": ("bof", "bonjovi", "target2", "knocker", "target3", "shaker"),
    "bof_winchester": ("bof", "winchester", "target_hall_right", "knocker", "ramp_right_made", "shaker"),
    "pb_predator": ("pb", "predator", "village_target_1", "KNOCKER", "village_target_2", ""),
    "pb_queen": ("pb", "queen", "guitar_target_high", "", "guitar_target_low", "SHAKER_MOTOR"),
    "pb_alien": ("pb", "alien", "left_sling", "", "right_sling", "SHAKER_MOTOR"),
}


def one(out, name):
    from pinball_decryptor.plugins import title_store as TS
    key, start, sw1, c1, sw2, c2 = GAMES[name]
    d = os.path.join(out, name)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    os.environ["PAD_%s_MODES_DIR" % key.upper()] = os.path.join(d, "titles")
    SM = TS.store(key)
    label = [fn[:-5] for fn in os.listdir(SM.ports_dir()) if fn.startswith(start)]
    label = max(label)
    td = SM.title_dir(label)
    os.makedirs(td, exist_ok=True)
    SM.write_title(label, dict(SM.read_title(label), quiet_hours="22:00 08:00"))
    for i, (n, sw, coil) in enumerate((("KNOCK", sw1, c1), ("SHAKE", sw2, c2))):
        if sw:
            with open(os.path.join(td, "%d_%s.mode" % (i + 1, n.lower())), "w", newline="\n") as f:
                f.write("name = %s\nstart = %s\nstart_count = 1\npoints = 0\nseconds = 2\ncomplete = 0\n"
                        "complete_points = 0\n%s" % (n, sw, "coil_start = %s\n" % coil if coil else ""))
    got = SM.stage_try(label, os.path.join(d, "try"))
    got = got if os.path.isdir(got) else os.path.dirname(got)
    cfg = [os.path.join(r, "padmodes.cfg" if key == "pb" else "title.cfg") for r, _d, fs in os.walk(got) if ("padmodes.cfg" if key == "pb" else "title.cfg") in fs]
    more = ""
    if key in ("bof", "pb") or start == "legends_of_tera":      # the Godot games' rigs press a switch by its number
        ids = json.load(open(os.path.join(SM.ports_dir(), label + ".json"), encoding="utf-8"))["switch_ids"]
        sw1, sw2 = ids[sw1], ids[sw2]
        more = "FLIP_L=%s\nFLIP_R=%s\n" % ((ids["left_button"], ids["right_button"]) if key == "pb"
                                          else (ids["flipper_button_ll"], ids["flipper_button_lr"]))
        if key == "pb":
            more += "COIN=%s\nSTART=%s\n" % (ids["coin_2"], ids["start_button"])
        if key == "bof":
            more += "COIN=%s\nSTART=%s\nLAUNCH=%s\n" % (ids["coin_1"], ids["start"], ids.get("launch", ids["start"]))
    with open(os.path.join(d, "env.sh"), "w", encoding="utf-8", newline="\n") as f:
        f.write("LABEL=%s\nPAD_REL=%s\nCFG_REL=%s\nSW1=%s\nSW2=%s\n%s" % (
            label, os.path.relpath(got, d).replace("\\", "/"), os.path.relpath(cfg[0], d).replace("\\", "/"), sw1, sw2, more))
    print(name, label, open(os.path.join(d, os.path.relpath(cfg[0], d))).read()[-600:].split("\n"), sorted(os.listdir(got))[:12])


if __name__ == "__main__":
    for n in sys.argv[2:] or GAMES:
        one(os.path.abspath(sys.argv[1]), n)
