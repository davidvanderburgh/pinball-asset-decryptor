"""pbdoors.py - PAD-2487: the doors a Pinball Brothers game's own modes and multiballs start through.

A mode of ours that runs keeps the game's own from starting. The game asks one small function whether a mode may start
("can_be_started_p", "is_lit"): that function is the door, and pbmodes.h answers no for it while ours runs. The game
then does what it does whenever a mode may not start (in a multiball, say): the ball is not kept, nothing earned is
used up, and the start is there again afterwards. A few modes have no such function: their start, or the switch rule
that leads to it, is skipped.

    python tools/pb_modes/pbdoors.py ports/<title>.json <game program> [<named sibling program> <its port label>]

A door in a port: [name, kind, address, length, fix, bytes]. The first *length* bytes of the function (*bytes*) are
moved aside for a jump; *fix* is where in them a value relative to the instruction sits (-1: none).
Kinds: "ask" the function says a mode is earned and may start, "may" it says only that the mode may, "start" the
function starts it, "again" the game's restart of a multiball just lost, for any of its multiballs. "busy" and "no"
are one call instead of a function (address: the call's): while the mode is held it answers 1 ("busy": it asked
whether a multiball runs) or 0, without the function it calls.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

#: game -> [(the game mode's name, kind, function)].  The names are the port's game_modes where it has the mode.
DOORS = {
    "alien": [
        ("mission", "ask", "mode_can_be_started_p"),
        ("all_out_war", "ask", "all_out_war_can_be_started_p"),
        ("sentry_mb", "ask", "sentry_mb_can_be_started_p"),
        ("ambush", "may", "ambush_permitted_p"),
        ("hypersleep_mb", "may", "hypersleep_permitted_p"),
        ("newt", "may", "lifecycle_permitted_p"),        # the last stage starts it at once, and starts over
        ("newt", "may", "newt_can_be_started_p"),
        ("rescue", "may", "rescue_permitted_p"),
        ("double_scoring", "may", "double_scoring_permitted_p"),
        ("double_scoring", "start", "double_scoring_start"),
        ("mother", "may", "mother_collect_permitted"),
        ("", "again", "mb_mode_restart"),
    ],
    "queen": [
        ("redmb", "may", "redmb_lock_permitted_p"),
        ("redmb", "ask", "redmb_can_be_started_p"),
        ("wembley", "may", "wembley_permitted_p"),
        ("encore", "ask", "encore_can_be_started_p"),
        ("hunter", "may", "hunter_permitted_p"),
        ("roadie", "may", "roadie_permitted_p"),
        ("stage_set", "ask", "stage_set_can_be_started_p"),
        ("championmb", "ask", "championmb_ready_p"),
        ("frenzy", "may", "frenzy_advance_permitted_p"),
        ("frenzy", "start", "frenzy_start"),
        ("super_pops", "start", "super_pops_start"),
        ("super_spinner", "may", "super_spinner_permitted_p"),
        ("super_spinner", "start", "super_spinner_start"),
        ("autograph_hunt", "may", "autograph_hunt_permitted_p"),
        ("instrument_jackpot", "may", "instrument_advance_permitted_p"),   # the last piano key starts it at once
        ("magic", "may", "magic_collect_permitted_p"),
        ("", "again", "mb_mode_restart"),
    ],
    # a super trouper target or disco spinner hit counts towards its multiball and starts it on an exact count: the
    # rule waits, not the start, or the count would run past it
    "abba": [
        ("final_challenge_mb", "ask", "final_challenge_multiball_is_lit"),
        ("voyage_mb", "ask", "voyage_multiball_is_lit"),
        ("helicopter_mb", "may", "helicopter_multiball_is_lock_allowed"),
        ("stugan_mb", "may", "stugan_multiball_is_lock_lit"),
        ("stugan_mb", "ask", "stugan_multiball_is_lit"),
        ("super_trooper_mb", "start", "super_trooper_multiball_sw_super_trouper_target"),
        ("disco_frenzy", "start", "disco_frenzy_sw_disco_spinner"),
        ("song_mode", "ask", "song_is_lit"),
        ("mc1", "ask", "mc1_lit"), ("mc2", "ask", "mc2_lit"), ("mc3", "ask", "mc3_lit"), ("mc4", "ask", "mc4_lit"),
        ("chance", "ask", "chance_is_lit"),
        ("hurry_up_band_member", "start", "hurry_up_band_member_start"),
    ],
    "predator": [
        ("camp_attack_mb", "ask", "camp_attack_can_be_started_p"),
        ("choppa_mb", "may", "choppa_permitted_p"),
        ("fc_mb", "ask", "fc_can_be_started_p"),
        ("hunter_mb", "ask", "hunter_can_be_started_p"),
        ("jb_mb", "may", "jb_permitted_p"),
        ("jungle_mania_mb", "ask", "jungle_mania_can_be_started_p"),
        ("mc_mb", "ask", "mc_can_be_started_p"),
        ("trophy_mb", "ask", "trophy_can_be_started_p"),
        ("attack", "ask", "attack_can_be_started_p"),
        ("special_mission", "ask", "sm_can_be_started_p"),
        ("jungle_encounter", "ask", "jungle_encounter_can_be_started_p"),
        ("ramp_frenzy", "ask", "ramp_frenzy_can_be_started_p"),
        ("mystery", "may", "mystery_collect_permitted_p"),
        ("", "again", "mb_mode_restart"),
    ],
}

#: Alien 4.1.2 has no names and was built so that small functions became part of their callers. The functions here have
#: the same callers as in 4.1.1; where one is gone, its own call to any_multiball_running_p is the door.
_LIFECYCLE = ("435794", "4357b7", "435a44", "435a74", "435aa4", "435ad4", "435b04", "435b34", "435b66", "435b80",
              "435c90", "435ca0", "434ff8")
VERSION_DOORS = {
    ("alien", "4.1.2"): [
        ("mission", "ask", "mode_can_be_started_p"),
        ("all_out_war", "ask", "all_out_war_can_be_started_p"),
        ("sentry_mb", "ask", "sentry_mb_can_be_started_p"),
        ("ambush", "may", "ambush_can_be_advanced_p"),
        ("hypersleep_mb", "may", "hypersleep_permitted_p"),
        ("hypersleep_mb", "may", "hypersleep_can_be_locked_p"),
        ("hypersleep_mb", "busy", "43ad38"), ("hypersleep_mb", "busy", "43b330"), ("hypersleep_mb", "busy", "43b674"),
        ("newt", "may", "435660"),                              # lifecycle_permitted_p
        ("newt", "may", "newt_can_be_started_p"),
        *[("newt", "busy", x) for x in _LIFECYCLE],
        ("rescue", "no", "4366f0"),                             # rescue_permitted_p, as the drops ask it
        ("double_scoring", "may", "43a990"),                    # double_scoring_permitted_p
        ("double_scoring", "start", "43a9c0"),                  # double_scoring_start
        ("mother", "may", "mother_collect_permitted"),
        ("", "again", "mb_mode_restart"),
    ],
}

#: game -> [(name, the game's function that says it runs, what it is asked about)]
RUNNING = {
    "alien": [("mission", "mode_running_p", ""), ("all_out_war", "all_out_war_running_p", ""),
              ("sentry_mb", "sentry_mb_running_p", ""), ("ambush", "ambush_running_p", ""),
              ("hypersleep_mb", "hypersleep_running_p", ""), ("newt", "newt_running_p", ""),
              ("rescue", "rescue_running_p", ""), ("double_scoring", "double_scoring_running_p", "")],
    "queen": [("redmb", "redmb_running_p", ""), ("wembley", "wembley_running_p", ""), ("encore", "encore_running_p", ""),
              ("hunter", "hunter_running_p", ""), ("roadie", "roadie_running_p", ""),
              ("stage_set", "stage_set_running_p", ""), ("championmb", "championmb_running_p", ""),
              ("frenzy", "frenzy_running_p", ""), ("super_pops", "super_pops_running_p", ""),
              ("super_spinner", "super_spinner_running_p", ""),
              ("autograph_hunt", "hurry_mode_running_p", "autograph_hunt_hurry_ops"),
              ("instrument_jackpot", "hurry_mode_running_p", "instrument_jackpot_hurry_ops")],
    "abba": [("final_challenge_mb", "final_challenge_multiball_is_running", ""),
             ("voyage_mb", "voyage_multiball_is_running", ""), ("helicopter_mb", "helicopter_multiball_is_running", ""),
             ("stugan_mb", "stugan_multiball_is_running", ""),
             ("super_trooper_mb", "super_trooper_multiball_is_running", ""),
             ("disco_frenzy", "disco_frenzy_is_running", ""), ("song_mode", "is_any_songmode_running", ""),
             ("mc1", "mc1_is_running", ""), ("mc2", "mc2_is_running", ""), ("mc3", "mc3_is_running", ""),
             ("mc4", "mc4_is_running", ""), ("hurry_up_band_member", "hurry_up_band_member_is_running", "")],
    "predator": [("camp_attack_mb", "camp_attack_running_p", ""), ("choppa_mb", "choppa_running_p", ""),
                 ("fc_mb", "fc_running_p", ""), ("hunter_mb", "hunter_running_p", ""), ("jb_mb", "jb_running_p", ""),
                 ("jungle_mania_mb", "jungle_mania_running_p", ""), ("mc_mb", "mc_running_p", ""),
                 ("trophy_mb", "trophy_running_p", ""), ("attack", "attack_running_p", ""),
                 ("special_mission", "mode_running_p", ""), ("jungle_encounter", "jungle_encounter_running_p", ""),
                 ("ramp_frenzy", "ramp_frenzy_running_p", "")],
}
JUMP = 5                    # the bytes a jump into PAD takes


#: ... and the running check without a name there
VERSION_RUNNING = {("alien", "4.1.2"): {"ambush_running_p": "43c000"}}


def _steal(prog, va, size):
    """-> (length, fix) of the whole instructions at the start of the function at *va* that the jump covers."""
    import mkpbmodes as mk
    ins = list(mk._insns(prog, va, size))
    n, fix = 0, -1
    for i in ins:
        if n >= JUMP:
            break
        if i.mnemonic[0] == "j" or i.mnemonic.startswith("loop") or i.mnemonic == "ret":
            raise mk.Refused("%x: %s among the first %d bytes" % (va, i.mnemonic, JUMP))
        if i.mnemonic == "call" or "rip" in i.op_str:
            if fix >= 0:
                raise mk.Refused("%x: two relative values in the first bytes" % va)
            fix = n + (i.size - 4 if i.mnemonic == "call" else i.disp_offset)
            if i.mnemonic == "call" and i.bytes[0] != 0xe8:
                raise mk.Refused("%x: a call through a register in the first bytes" % va)
        n += i.size
    if n < JUMP:
        raise mk.Refused("%x: only %d bytes" % (va, n))
    for i in ins:                                   # nothing in the function may jump back into them
        m = re.match(r"^0x([0-9a-f]+)$", i.op_str) if i.mnemonic[0] == "j" else None
        if m and va < int(m.group(1), 16) < va + n:
            raise mk.Refused("%x: jumps back to its own first bytes" % va)
    return n, fix


def make(prog, game, version=""):
    """-> (hold_doors, hold_running, hold_lamps) of a program whose functions have names (prog.sym)."""
    import mkpbmodes as mk
    starts = [v for v, _n in mk._funcs(prog)] if not any(s for _v, s in prog.sym.values()) else []

    def at(fn):
        fn = VERSION_RUNNING.get((game, version), {}).get(fn, fn)
        if re.fullmatch(r"[0-9a-f]{6}", fn):
            va = int(fn, 16)
            return va, next((s for s in starts if s > va), va + 64) - va
        if fn not in prog.sym:
            raise mk.Refused("%s has no %s" % (game, fn))
        va, size = prog.sym[fn]
        return va, size or next((s for s in starts if s > va), va + 64) - va
    doors = []
    for name, kind, fn in VERSION_DOORS.get((game, version)) or DOORS[game]:
        va, size = at(fn)
        if kind in ("busy", "no"):
            to = va + 5 + int.from_bytes(prog.read(va + 1, 4), "little", signed=True)
            if prog.read(va, 1) != b"\xe8" or (kind == "busy" and to != at("any_multiball_running_p")[0]):
                raise mk.Refused("%x is not the call it should be" % va)
            n, fix = 5, 1
        else:
            n, fix = _steal(prog, va, size)
        doors.append([name, kind, "%x" % va, n, fix, bytes(prog.read(va, n)).hex()])
    runs = [[name, "%x" % at(fn)[0], "%x" % prog.sym[arg][0] if arg else "0"] for name, fn, arg in RUNNING[game]]
    return doors, runs, "%x" % at("effect_update_request")[0]


def write(path, text, port):
    """The port with its doors before the "stock" block, a door a line, the rest as it was."""
    crlf = "\r\n" in text
    text = re.sub(r' "hold_doors": \[\n.*?\n "hold_lamps": "\w+",\n', "", text.replace("\r\n", "\n"), flags=re.S)
    rows = lambda k: ' "%s": [\n%s\n ],\n' % (k, ",\n".join("  " + json.dumps(r) for r in port[k]))
    at = text.index(' "stock": {\n')
    text = text[:at] + rows("hold_doors") + rows("hold_running") + ' "hold_lamps": "%s",\n' % port["hold_lamps"] + text[at:]
    if json.loads(text) != port:
        raise SystemExit("%s: did not write as meant" % path)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text.replace("\n", "\r\n") if crlf else text)


def main(path, program, sib=None, sib_port=None):
    """*sib*, *sib_port*: for a stripped program, the same game's program and port that have names."""
    import mkpbmodes as mk
    with open(path, encoding="utf-8", newline="") as f:
        text = f.read()
    port = json.loads(text)
    with open(program, "rb") as f:
        prog = mk.Prog(f.read())
    if sib:
        import pbstock
        with open(sib, "rb") as f:
            ref = mk.Prog(f.read())
        pbstock.moved(ref, mk.load_port(sib_port), prog, port)
    port["hold_doors"], port["hold_running"], port["hold_lamps"] = make(prog, port["game"],
                                                                           port["version"])
    write(path, text, port)
    print("%s: %d doors, %d running checks" % (os.path.basename(path), len(port["hold_doors"]), len(port["hold_running"])))


if __name__ == "__main__":
    main(*sys.argv[1:])
