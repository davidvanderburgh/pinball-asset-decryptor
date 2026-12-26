#!/usr/bin/env python3
"""PAD-2369 proof: the two Blocks modes run.sh plays, made by the Modes tab's own compiler (block_modes.to_cpp).
    mkmode.py <title> <out dir>     title: Wonka, GunsNRoses or Godfather
SHOWS: the gauge, the panel's number, an online count, then every GAP seconds the next of the game's own light shows.
DRAWN: a drawn show of the mode's own that runs until the mode ends, so it finishes its pass after the mode is over."""
import json, os, sys  # noqa: E401
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", ".."))
from pinball_decryptor.plugins.jjp import block_modes as BM  # noqa: E402

GAP = 5
#: the shows to try, when the port has no proven list yet: functions that play one light show and end by themselves
TRY = {
    "Wonka": """leff_dots_jackpot leff_dots_shot leff_gobstopper_lock1 leff_gobstopper_lock2 leff_gobstopper_mbstart
        leff_gumball_achcoin leff_gumbaward leff_tcm_jackpot leff_tcm_shot leff_ukb_jackpot leff_ukb_shot leff_wbc_jackpot
        leff_wbc_shot leff_wonkavator_lock mle_leff_center_ramp_enter mle_leff_center_ramp_made mle_leff_center_ramp_rollback
        mle_leff_flashy_big mle_leff_flashy_small mle_leff_gobstopper_hit mle_leff_loop_right""",
    "GunsNRoses": """proc_leff_afd_mode_intro proc_leff_baron_hit proc_leff_knockout_ready proc_leff_power_hit
        proc_leff_robot_hit proc_leff_stun_hit proc_leff_target_hit proc_leff_uyi1_intro proc_leff_uyi1_mode_lose
        proc_leff_uyi1_mode_win proc_leff_uyi1_shot_made lane_eb_leff_proc""",
    "Godfather": """proc_leff_bad_guy_kill proc_leff_baptism_jackpot proc_leff_five_families_mb_start
        proc_leff_five_families_mb_super_jackpot leff_turf_war_mb_double_super_jackpot leff_turf_war_mb_intro
        leff_turf_war_mb_jackpot leff_turf_war_mb_lock leff_turf_war_mb_super_jackpot bad_guy_hit_leff bonus_leff_proc""",
}
SWITCH = {"Wonka": ("switch_target_bank_1", "switch_target_l_loop"), "GunsNRoses": ("switch_target_jam", "switch_target_coma"),
          "Godfather": ("", "")}


def num(v):
    return {"k": "num", "v": v}


def var(n):
    return {"k": "var", "name": n}


def program(names):
    """SHOWS: one more of the gauge, the number and the game's own shows every GAP seconds."""
    steps = [{"op": "if", "cond": {"k": "cmp", "op": "=", "a": var("n"), "b": num(i + 1)},
              "then": [{"op": "game_show", "name": s}], "else": None} for i, s in enumerate(names)]
    return {"v": 1, "vars": [{"name": "n", "start": 0, "reset": "mode"}], "scripts": [
        {"hat": {"kind": "mode_start"}, "do": [
            {"op": "show", "show": "burst"}, {"op": "hud_gauge", "value": num(0)}, {"op": "hud_progress", "value": num(1234567)},
            {"op": "online_add", "count": "rescued", "by": num(1)}]},
        {"hat": {"kind": "every", "seconds": GAP}, "do": [
            {"op": "change", "var": "n", "by": num(1)}, {"op": "hud_gauge", "value": var("n")},
            {"op": "hud_progress", "value": {"k": "op", "op": "*", "a": var("n"), "b": num(1000)}}] + steps}]}


def drawn():
    show = {"name": "Mine", "repeat": 0, "steps": [
        {"fx": "sweep_up", "ms": 1500, "a": "#ff2000", "b": "#ffd000", "at": "center", "gi": "dark"},
        {"fx": "sweep_lr", "ms": 1500, "a": "#0040ff", "b": "#00ffff", "at": "center", "gi": "dark", "blend": 300},
        {"fx": "burst", "ms": 1500, "a": "#ffffff", "b": "#ff00ff", "at": "top", "gi": "flash", "rate": 100}]}
    return {"v": 1, "vars": [], "shows": [show], "scripts": [
        {"hat": {"kind": "mode_start"}, "do": [{"op": "show", "show": "mine", "name": "Mine"},
                                               {"op": "hud_gauge", "value": num(3), "color": "#00c0ff"}]}]}


def main():
    title, out = sys.argv[1:3]
    os.makedirs(out, exist_ok=True)
    names = TRY[title].split()
    for fn, prog, sw, secs in (("shows", program(names), SWITCH[title][0], GAP * (len(names) + 1) + 2),
                               ("drawn", drawn(), SWITCH[title][1], 10)):
        bad = BM.problems(prog, {"kit": "jjp", "game_shows": [{"name": n} for n in names]})
        if bad:
            sys.exit("\n".join(bad))
        with open(os.path.join(out, fn + BM.SUFFIX), "w", newline="\n") as f:
            json.dump(prog, f, indent=1)
        with open(os.path.join(out, fn + ".cpp"), "w", newline="\n") as f:
            f.write(BM.to_cpp(prog, fn.upper(), fn))
        with open(os.path.join(out, fn + ".mode"), "w", newline="\n") as f:
            f.write("name = %s\ntitle = %s\ncode = %s\nstart = %s\nstart_count = 1\nseconds = %d\n" % (fn.upper(), fn.upper(), fn, sw, secs))
    with open(os.path.join(out, "steps.txt"), "w", newline="\n") as f:
        f.write("""note PAD-2369: drawn and own light shows, the gauge, the panel's number on %s
wait installed: 240
wait game state 2 -> 4 240
sleep 25
press dswitch_coin_1
press dswitch_coin_1
sleep 1
press dswitch_start
wait game state \\d+ -> 5 90
sleep 3
plunge
sleep 3
autodrain 0
note DRAWN
press %s
wait "DRAWN": drawn light show, 3 step.s. over \\d+ lamps, until the mode ends 10
sleep 4
shot /var/tmp/pad2369/%s/drawn.png
wait "DRAWN" over 30
wait "DRAWN": drawn light show over .its last step. 10
sleep 2
note SHOWS
press %s
wait "SHOWS": gauge 0 of 5 10
wait "SHOWS": the panel's number is 1234567 5
wait "SHOWS": gauge 3 of 5 %d
sleep 1
shot /var/tmp/pad2369/%s/shows.png
wait "SHOWS" over %d
sleep 3
""" % (title, SWITCH[title][1], title, SWITCH[title][0], GAP * 4 + 5, title, GAP * (len(names) + 3) * 2))


if __name__ == "__main__":
    main()
