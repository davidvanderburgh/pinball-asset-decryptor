"""PAD-2367 rig proof overlays, from generated media only: a challenge game with a score table, a mode with moved boxes that
plays on to its last ball, one that holds the balls, and a wizard mode with a progress board.
proof_pad2367_stage.py <title> <out dir>   writes <out>/modes, <out>/pad and <out>/names.sh (the switches the proof taps)"""
import io, os, shutil, sys
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (("tools", "proc_modes"), ("tools", "bof_emu", "modes"), ("tools", "pb_modes"), ("tools", "spooky_emu", "modes"), ()):
    sys.path.insert(0, os.path.join(REPO, *p))
T = {   # checker, port, two of the game's modes that run from the ball's start
    "bj": ("mkspkmodes", "beetlejuice-2026.09.15.11", ("BaseMode", "Skillshot_mode")),
    "h78": ("mkspkmodes", "halloween_78-1.18.1", ("basegamemode", "skillshotmode")),
    "ultraman": ("mkspkmodes", "ultraman-1.18", ("basegamemode", "skillshotmode")),
    "looney": ("mkspkmodes", "legends_of_tera-2025.10.08", ("base", "skillshot")),
    "rm": ("mkspkmodes", "rick_and_morty-2022.09.02", ("BaseGameMode", "Skillshot")),
    "ac": ("mkspkmodes", "alice_cooper-1.1.0.5", ("BaseGameMode", "SkillshotMode")),
    "dune": ("mkbofmodes", "dune-2026.11.10", ("base", "skillshot")),
    "labyrinth": ("mkbofmodes", "labyrinth-2026.01.30", ("base", "skillshot")),
    "winchester": ("mkbofmodes", "winchester-2026.04.29", ("base", "skillshot")),
    "houdini": ("mkprocmodes", "houdini-21.10.25", ("BaseGameMode", "skillShot")),
    "tbl": ("mkprocmodes", "big_lebowski-1.15", ("Skillshot", "SkillShotButtons")),
    "predator": ("mkpbmodes", "predator-1.0.1", ("skillshot", "super_skillshot")),
}


def write(path, text):
    with io.open(path, "w", newline="\n", encoding="utf-8") as f:
        f.write(text)


def card(path, size, colour, words):
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", size, colour)
    d = ImageDraw.Draw(im)
    d.rectangle((6, 6, size[0] - 7, size[1] - 7), outline="white", width=6)
    d.text((size[0] // 2, size[1] // 2), words, font=ImageFont.truetype("arialbd.ttf", size[1] // 3), fill="white", anchor="mm")
    im.save(path)


def main(title, out):
    maker, label, (one, two) = T[title]
    mk = __import__(maker)
    port = mk.load_port(label)
    names = [s if isinstance(s, str) else s["name"] for s in port["switches"]]
    taken = []
    for word in ("inlane", "spinner", "sling", "target", "standup", "orbit", "lane", "ramp"):
        taken += [n for n in names if word in n.lower() and n not in taken and "shooter" not in n.lower()
                  and "opto" not in n.lower() and "passive" not in n.lower()]
    if title == "predator":
        taken = ["left_inlane", "village_target_1", "raven_1", "raven_2", "raven_3"]
    shot, start, at, quiet, wiz = taken[:5]
    md = os.path.join(out, "modes")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(md)
    card(os.path.join(md, "lit.png"), (480, 270), (20, 120, 40), "BASE")
    card(os.path.join(md, "dark.png"), (480, 270), (60, 60, 60), "BASE")
    card(os.path.join(md, "lit2.png"), (480, 270), (150, 90, 0), "SKILL")
    card(os.path.join(md, "dark2.png"), (480, 270), (60, 60, 60), "SKILL")
    out_keys = mk.ms().keys_not_here(port) if hasattr(mk, "ms") else mk.keys_not_here(port)

    def mode(name, lines):
        write(os.path.join(md, name), "".join(x + "\n" for x in lines if x.split(" = ")[0] not in out_keys))
    write(os.path.join(md, "title.cfg"), "game = %s\ngame_type_title = PICK A GAME\n" % port.get("game", label))
    mode("1_speed.mode", ["name = SPEED RUN", "game_type = SPEED RUN", "game_over = yes", "shots = " + shot, "points = 5000",
                          "seconds = 25", "score_table = 5", "score_table_every = 15", "score_table_seconds = 8"])
    mode("2_boxes.mode", ["name = BOXES", "start = " + start, "start_at = " + at, "shots = " + shot, "points = 1000", "seconds = 0",
                          "panel_at = 4 56 40 38", "title_at = 5 58 38 10", "value_at = 5 70 38 10", "timer_at = 5 83 38 8",
                          "hud = yes", "multiball = 2", "multiball_until = last_ball", "game_sounds = none"])
    mode("3_quiet.mode", ["name = STOPPED", "start = " + quiet, "shots = " + shot, "points = 1000", "seconds = 12",
                          "game_sounds = speech", "music_duck = none", "panel_at = 56 56 40 38"] +
         (["picture = lit.png", "picture_at = 0 0 100 100", "hud = yes"] if title in ("ultraman", "bj") else []))
    mode("4_wizard.mode", ["name = WIZARD", "start_all = %s,%s" % (one, two) if port.get("engine") != "proc" else
                           "start_all = %s %s" % (one, two), "start_at = " + wiz, "start_once = game", "seconds = 15",
                           "shots = " + shot, "points = 1000",
                           "progress = %s lit.png dark.png 10 20 35 35" % one, "progress = %s lit2.png dark2.png 55 20 35 35" % two,
                           "setting = speed | HOW FAST | Slow, Normal, Fast | Normal"])
    held, hole = HOLES.get(title, ("", ""))
    if held:
        mode("5_hold.mode", ["name = HELD", "start = " + held, "shots = " + shot, "points = 1000",
                             "seconds = %d" % (16 if title == "winchester" else 30),     # its clock runs at a third there
                             "hold_ball = yes"])
        import json
        with open(os.path.join(md, "5_hold.blocks.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump({"vars": [], "timers": [], "scripts": [{"hat": {"kind": "seconds_left", "seconds": 8}, "do": [
                {"op": "hold_ball", "to": "off"}, {"op": "log", "text": "HELD lets go"}]}]}, f, indent=1)
    bad = (mk.check if hasattr(mk, "check") else mk.check_modes)(md, port)[1]
    for p in bad:
        print("PROBLEM", p)
    if not bad and title == "predator":
        os.environ["PAD_PB_MODES_DIR"] = os.path.join(out, "all")
        sys.path.insert(0, REPO)
        from pinball_decryptor.plugins.pb import custom_modes
        os.makedirs(custom_modes.title_dir(label), exist_ok=True)
        custom_modes.stage(label, os.path.join(out, "pad"), folder=md)
    elif not bad and maker != "mkprocmodes" or (title == "houdini" and not bad):
        mk.stage(md, os.path.join(out, "pad"), port)
    ids = port.get("switch_ids") or {}
    write(os.path.join(out, "names.sh"), "".join("N_%s=%s I_%s=%s\n" % (k, v, k, ids.get(v, v)) for k, v in
          (("HELD", held), ("HOLE", hole), ("SHOT", shot), ("START", start), ("AT", at), ("QUIET", quiet), ("WIZ", wiz))))
    print(title, "problems" if bad else "ok", taken[:5], "not here:", sorted(k for k in out_keys if k in mk_keys))
    return 1 if bad else 0


# the switch that starts the mode that holds the ball, and the hole the ball lies in
HOLES = {"predator": ("village_target_2", "scoop"), "bj": ("camera_target_left", "mystery_scoop"),
         "rm": ("noobTarget", "scoop"), "winchester": ("target_drum", "vuk_hall")}
mk_keys = ("panel_at", "title_at", "hud", "start_at", "multiball_until", "auto_launch", "hold_ball", "game_sounds", "music_duck",
           "start_all", "progress", "game_type", "game_over", "score_table", "setting")
if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
