"""PAD-2506: the lines only the newest build of a Spike 3 title has.

The mode start rules, the shaker, light shows by number, the held coils and the pop bumpers' two calls (PAD-2687) went
to each title's newest port. A test that compares a port with the build it was carried from leaves them out: `carried`
is a port without them, `cannot` what a build can't do without their parts of the Modes tab."""

import re

LINES = {
    "site": r"block_start_\d+|drive_left|pop_get|pop_set|sling_get|sling_set|ball_save_serve|shake|shake_stop|show_stop_number|wizard_earned_\d+",
    "data": r"multiball_record",
    "value": r"coil_rec_size|magnet_proc|ball_save_launch_flag|countdown_(first|step|stride)|done_audit_\d+|place_audit_\w+|shake_adj|"
             r"shake_drive|shake_power_adj|show_count|wizard_mode_\d+|\w+_dev|\w+_max_ms|\w+_off_adj",
}
PARTS = {"hold", "place", "done", "with", "wizard", "countdown", "shows", "shaker", "coils"}


def carried(port):
    out = dict(port)
    for kind, names in LINES.items():
        out[kind] = {k: v for k, v in port[kind].items() if not re.fullmatch(names, k)}
    return out


def cannot(profile):
    return {k: v for k, v in dict(profile.cannot).items() if k not in PARTS}
