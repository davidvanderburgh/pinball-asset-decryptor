"""PAD-1668: the proof project - a blocks mode that lights a scoop, plays a two-phase video mode from it, and starts a
multiball of one ball more for each phase won.

    python scripts/pad1668_project.py <project folder> [--scoop "Right scoop"] [--media]

Writes into <project folder>/modes:
  scoop-raid/    the video mode: Night Harbour (original placeholder art, scripts/vm_demo_art.py) cut to two phases,
                 the chase (survive 20 s) then the charge (alternate the flippers to 100 in 10 s), no clips. Losing the
                 chase still plays the charge. Each phase won pays an add-a-ball, two crates an extra ball; it pays its score, 250,000 to start
                 and at least 500,000 once played; the saved value scoop_raid_wins is set to 1 on a win.
  video_scoop/   the blocks mode VIDEO SCOOP: each ball lights the scoop (--scoop: the card's shot name; Godzilla
                 "Right scoop"); the scoop made while it is not running starts it, which plays SCOOP RAID with a multiplier of 2 passed in;
                 when the video mode is over it starts a multiball of 1 + the phases won (2 or 3 balls; none when no
                 phase was won), keeps the best points in a saved variable, and ends when its multiball is down to
                 one ball (its own multiball is not the game's, so no multiball_end event comes).
With --media the video mode's sounds are made too (needs ffmpeg for its music).
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vm_demo_art  # noqa: E402

VIDEO = "scoop-raid"
BLOCKS = "video_scoop"


def video_doc(doc):
    doc = json.loads(json.dumps(doc))
    doc["id"] = VIDEO
    doc["title"] = "Scoop Raid"
    keep = ("chase", "charge")
    doc["phases"] = [p for p in doc["phases"] if p["id"] in keep]
    for p in doc["phases"]:
        if p["id"] == "chase":
            p["length_s"] = 20
            p["win"] = [{"when": "survive_s", "value": 20}]
    doc["flow"] = {"start": "c_chase", "cards": [
        {"id": "c_chase", "card": "phase", "phase": "chase", "won": "c_charge", "lost": "c_charge"},
        {"id": "c_charge", "card": "phase", "phase": "charge", "won": "e_won", "lost": "e_lost"},
        {"id": "e_won", "card": "end", "outcome": "won"},
        {"id": "e_lost", "card": "end", "outcome": "lost"}]}
    doc["assets"]["clips"] = []
    doc["pays"] = {"multiplier_in": True, "start_score": 250000, "floor": 500000, "score_scale": 1, "awards": [
        {"when": "phase_won", "phase": "chase", "award": "add_a_ball", "amount": 1},
        {"when": "phase_won", "phase": "charge", "award": "add_a_ball", "amount": 1},
        {"when": "pickups_reach", "at": 2, "award": "extra_ball", "amount": 1},
        {"when": "won", "award": "saved_value", "name": "scoop_raid_wins", "amount": 1}]}
    doc.pop("levels", None)
    doc["entry"] = {"skip_clips": "none"}
    if "editor" in doc:
        doc["editor"] = {}
    return doc


def blocks_program(scoop):
    n = lambda v: {"k": "num", "v": v}                                         # noqa: E731
    var = lambda name: {"k": "var", "name": name}                              # noqa: E731
    res = lambda what: {"k": "video_result", "video": VIDEO, "what": what}     # noqa: E731
    return {
        "name": "VIDEO SCOOP", "seconds": 0, "ends_on_drain": True,
        "vars": [{"name": "best", "reset": "saved"}, {"name": "phases", "reset": "mode"},
                 {"name": "in mb", "reset": "mode"}],
        "timers": [],
        "scripts": [
            {"hat": {"kind": "event", "event": "ball_start", "when": "idle"},
             "do": [{"op": "light_shot", "shot": scoop, "color": "#20a0ff", "pattern": "blink"}]},
            {"hat": {"kind": "shot", "shot": scoop, "when": "idle"},
             "do": [{"op": "start_mode"}]},
            {"hat": {"kind": "mode_start"},
             "do": [{"op": "log", "text": "VIDEO SCOOP: the scoop starts SCOOP RAID"},
                    {"op": "video_play", "video": VIDEO, "multiplier": n(2)}]},
            {"hat": {"kind": "video_done", "video": VIDEO},
             "do": [{"op": "set", "var": "phases", "value": res("phases_won")},
                    {"op": "if", "cond": {"k": "cmp", "op": ">", "a": res("points"), "b": var("best")},
                     "then": [{"op": "set", "var": "best", "value": res("points")}], "else": None},
                    {"op": "if", "cond": {"k": "cmp", "op": ">", "a": var("phases"), "b": n(0)},
                     "then": [{"op": "log", "text": "VIDEO SCOOP: a multiball of 1 + the phases won"},
                              {"op": "set", "var": "in mb", "value": n(1)},
                              {"op": "multiball", "save": 10,
                               "balls": {"k": "op", "op": "+", "a": n(1), "b": var("phases")}}],
                     "else": [{"op": "log", "text": "VIDEO SCOOP: no phase won - no multiball"},
                              {"op": "end_mode"}]}]},
            # its own multiball is not one of the game's: no multiball_end event comes - it looks itself
            {"hat": {"kind": "every", "seconds": 2},
             "do": [{"op": "if", "cond": {"k": "and", "a": {"k": "cmp", "op": ">", "a": var("in mb"), "b": n(0)},
                                          "b": {"k": "cmp", "op": "<", "a": {"k": "balls"}, "b": n(2)}},
                     "then": [{"op": "log", "text": "VIDEO SCOOP: its multiball is over"}, {"op": "end_mode"}],
                     "else": None}]},
        ],
    }


def make(project, scoop="Right scoop", media=False):
    modes = os.path.join(project, "modes")
    vdir = os.path.join(modes, VIDEO)
    vm_demo_art.make_mode(vdir)
    if media:
        vm_demo_art.make_media(vdir)
    path = os.path.join(vdir, "video_mode.json")
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(video_doc(doc), f, indent=1)
    bdir = os.path.join(modes, BLOCKS)
    os.makedirs(bdir, exist_ok=True)
    with open(os.path.join(bdir, "blocks.json"), "w", encoding="utf-8") as f:
        json.dump(blocks_program(scoop), f, indent=1)
    return vdir, bdir


if __name__ == "__main__":
    a = sys.argv[1:]
    scoop = a[a.index("--scoop") + 1] if "--scoop" in a else "Right scoop"
    print(make(os.path.abspath(a[0]), scoop, "--media" in a))
