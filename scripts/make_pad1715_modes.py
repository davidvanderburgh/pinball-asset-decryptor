"""PAD-1715: the Godzilla video modes as challenges of their own and a mystery award, for a project.

    python scripts/make_pad1715_modes.py <project folder> [--videos <folder>[;<folder>...]] [--folder "VIDEO MODES"]

David: "add these all as selectable video mode options ... I should be able to start them from the challenge select
menu, and also they should be started by a mystery award at the scoop during gameplay", and on the menu: "a drill
down where you select the video mode first and then select one of the video modes from there".

Writes into <project folder>/modes:
  <video>/            each video mode of --videos (default C:\\tmp\\PAD-1711\\modes: PAD-1711's gz_tokyo_twilight,
                      gz_titan_clash, gz_block_city, gz_bay_run, made by scripts/make_godzilla_video_modes.py, and
                      PAD-1745's gz_torpedo_bay and gz_blood_moon, by make_godzilla_video_modes_2.py; several folders
                      joined by os.pathsep are looked in in turn), copied as it is (one already there is left alone)
  vm_<video>/         a blocks mode named after the video mode: a challenge of its own on the game's start menu, in
                      the menu folder --folder (MODE CHALLENGE shows the folder as one step; Action opens it, the
                      flippers step through its video modes, Start begins one). Picked, its one-ball challenge game
                      starts it as the ball starts: it plays the video mode, the ball waiting in the shooter lane
                      (launched by the player), and ends when the video mode is over - the ball then plays on.
  vm_mystery/         the blocks mode MYSTERY VIDEO: a mystery award the game gives (its mystery_award event, the
                      game's own AUD_MYSTERY_AWARDS audit counted - Godzilla's at the right scoop) starts it while it
                      is not running; it plays the next of the video modes in turn (a saved count: the turn goes on
                      from game to game), the ball held where it is, and ends when that one is over.
"""
import json
import os
import re
import shutil
import sys

#: PAD-1711's four, then PAD-1745's two after Fish Tales and Dracula (David: "put the fish tales and dracula inspired
#: video modes on the card too")
VIDEOS = ("gz_tokyo_twilight", "gz_titan_clash", "gz_block_city", "gz_bay_run", "gz_torpedo_bay", "gz_blood_moon")
FOLDER = "VIDEO MODES"
MYSTERY = "vm_mystery"
CHALLENGE_NEW = "A new challenge of its own"      # block_modes.CHALLENGE_NEW
DEFAULT_VIDEOS = r"C:\tmp\PAD-1711\modes"


def n(v):
    return {"k": "num", "v": v}


def var(name):
    return {"k": "var", "name": name}


def video_title(project, slug):
    """The video mode's own title, in capitals (its challenge's name on the menu), else its folder's words."""
    try:
        with open(os.path.join(project, "modes", slug, "video_mode.json"), encoding="utf-8") as f:
            title = str(json.load(f).get("title") or "").strip()
    except (OSError, ValueError):
        title = ""
    title = (title or slug.replace("gz_", "").replace("_", " ")).upper()
    title = re.sub(r"^GODZILLA\s*[:-]\s*", "", title)      # (the folder says what they are on Godzilla)
    return title[:39]


def challenge_program(slug, title, folder=FOLDER):
    return {
        "name": title, "seconds": 0, "ends_on_drain": True, "vars": [], "timers": [],
        "scripts": [
            {"hat": {"kind": "challenge", "challenge": CHALLENGE_NEW, "launch": "player", "folder": folder},
             "do": [{"op": "start_mode"}]},
            {"hat": {"kind": "mode_start"},
             "do": [{"op": "log", "text": "%s: the challenge plays %s" % (title[:24], slug)},
                    {"op": "video_play", "video": slug, "multiplier": n(1)}]},
            {"hat": {"kind": "video_done", "video": slug},
             "do": [{"op": "log", "text": "%s: the video mode is over" % title[:24]}, {"op": "end_mode"}]},
        ],
    }


def mystery_program(slugs):
    """The video mode in turn: an if for each, the count going on to the next (back to the first after the last)."""
    turn = None
    for k in range(len(slugs) - 1, -1, -1):
        play = [{"op": "log", "text": "MYSTERY VIDEO: a mystery award plays %s" % slugs[k]},
                {"op": "video_play", "video": slugs[k], "multiplier": n(1)}]
        turn = play if turn is None else [{"op": "if", "cond": {"k": "cmp", "op": "=", "a": var("next"), "b": n(k)},
                                           "then": play, "else": turn}]
    scripts = [
        {"hat": {"kind": "event", "event": "mystery_award", "when": "idle"}, "do": [{"op": "start_mode"}]},
        {"hat": {"kind": "mode_start"},
         "do": (turn or []) + [
             {"op": "set", "var": "next", "value": {"k": "op", "op": "+", "a": var("next"), "b": n(1)}},
             {"op": "if", "cond": {"k": "cmp", "op": ">=", "a": var("next"), "b": n(len(slugs))},
              "then": [{"op": "set", "var": "next", "value": n(0)}], "else": None}]},
    ]
    for s in slugs:
        scripts.append({"hat": {"kind": "video_done", "video": s},
                        "do": [{"op": "log", "text": "MYSTERY VIDEO: %s is over" % s}, {"op": "end_mode"}]})
    return {"name": "MYSTERY VIDEO", "seconds": 0, "ends_on_drain": True,
            "vars": [{"name": "next", "reset": "saved"}], "timers": [], "scripts": scripts}


def _write(folder, program):
    """Save it as the Modes tab does: blocks.json, the C it makes and its assets.json. A folder with blocks.json alone
    is not a mode to the build (PAD-1715: the two challenges added later were left off the card)."""
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from pinball_decryptor.plugins.stern import block_modes as BM
    BM.save(os.path.dirname(os.path.dirname(folder)), os.path.basename(folder), program)


def make(project, videos=DEFAULT_VIDEOS, folder=FOLDER):
    modes = os.path.join(project, "modes")
    os.makedirs(modes, exist_ok=True)
    made = []
    for slug in VIDEOS:
        dst = os.path.join(modes, slug)
        if not os.path.isdir(dst):
            roots = videos.split(os.pathsep) if isinstance(videos, str) else list(videos)
            src = next((os.path.join(r, slug) for r in roots
                        if os.path.isfile(os.path.join(r, slug, "video_mode.json"))), None)
            if src is None:
                raise SystemExit("no video mode %s in %s (make them with scripts/make_godzilla_video_modes.py and "
                                 "make_godzilla_video_modes_2.py)" % (slug, videos))
            shutil.copytree(src, dst)
        title = video_title(project, slug)
        _write(os.path.join(modes, "vm_" + slug[3:] if slug.startswith("gz_") else "vm_" + slug),
               challenge_program(slug, title, folder))
        made.append((slug, title))
    _write(os.path.join(modes, MYSTERY), mystery_program(list(VIDEOS)))
    return made


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        raise SystemExit(__doc__)
    videos = a[a.index("--videos") + 1] if "--videos" in a else DEFAULT_VIDEOS
    folder = a[a.index("--folder") + 1] if "--folder" in a else FOLDER
    for slug, title in make(os.path.abspath(a[0]), videos, folder):
        print("%-18s challenge %s in %s" % (slug, title, folder))
    print("vm_mystery         MYSTERY VIDEO on a mystery award, the %d in turn" % len(VIDEOS))
