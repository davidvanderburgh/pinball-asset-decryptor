"""PAD-2755 emulator proof: the modes' folder of Alice's Adventures in Wonderland for one scene, as the app's own Network tab
writes its score feed.

    python scripts/proof_pad2755_stage.py <scene> <out dir> <server port>      prints nothing, <out>/modes is the folder
    python scripts/proof_pad2755_stage.py --check <scene> <out dir>            what the run showed; exit 1 when it is wrong

play: WON (time only) and LOST (ends with the ball), the feed with the live events, a light. only: the feed and no mode, in an
online co-op campaign. off: the modes with the feed off. absent: nothing answers at the address. week: two modes that take
turns on a weekly board. restart: Start is held on ball 2, so that game is left and a new one is played."""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]

MODE = ("name = %s\ntitle = %s\nstart = %s\nstart_count = 1\nshots = pop_bumper_top pop_bumper_left pop_bumper_right\n"
        "points = 1000\nseconds = %d\n")
LEFT, RIGHT = "inlane_left_rollover", "inlane_right_rollover"


def stage(scene, out, port):
    os.environ["PAD_DP_MODES_DIR"] = os.path.join(out, "home")
    from pinball_decryptor.plugins import proc_modes
    feed, M = proc_modes.score_feed("dp"), proc_modes.maker("dp")
    url = "http://192.168.1.60:%s/scores" % port            # the app refuses the machine's own address; the rig needs it
    folder = M.title_dir("AAIW", seed=False)
    os.makedirs(folder, exist_ok=True)
    names = {"only": (), "restart": (), "week": ("KAIJU RUSH", "KING'S LAST RANSOM")}.get(scene, ("WON", "LOST"))
    for name, start, secs in zip(names, (LEFT, RIGHT), (15, 15) if scene == "week" else (6, 600)):
        with open(os.path.join(folder, name.split()[0].lower().replace("'", "") + ".mode"), "w", encoding="utf-8") as f:
            f.write(MODE % (name, name, start, secs))
    with open(os.path.join(folder, "title.cfg"), "w", encoding="utf-8") as f:
        f.write("game = Alice's Adventures in Wonderland\n")
    if scene == "week":
        import proof_pad2629_stage as W
        with open(feed.cfg_path("AAIW"), "w", encoding="utf-8", newline="\n") as f:
            f.write("off\ntitle AAIW\n" + W.board(out, port))
    else:
        assert not feed.title_refusal("AAIW")
        feed.save("AAIW", True, url)
        feed.save_live("AAIW", True)
        if scene == "only":
            from pinball_decryptor.plugins.stern import online_coop as OC
            feed.online_save("AAIW", on=True, url=url, campaign="Wonderland", team=OC.vanilla_design()["teams"][0]["name"],
                             machine="Shop floor")
            assert feed.online_wanted("AAIW")
        if scene == "play":
            feed._F.lights_save("AAIW", {"on": True, "lights": [{"kind": "wled", "address": "192.168.1.60:%s" % port}]})
        if scene == "off":
            feed.save("AAIW", False, url)
    cfg = open(feed.cfg_path("AAIW"), encoding="utf-8").read().replace("192.168.1.60", "127.0.0.1")
    md = os.path.join(out, "modes")
    os.makedirs(md, exist_ok=True)
    for fn in os.listdir(folder):
        with open(os.path.join(folder, fn), encoding="utf-8") as f, open(os.path.join(md, fn), "w", encoding="utf-8", newline="\n") as g:
            g.write(cfg if fn == "scorefeed.cfg" else f.read())


def check(scene, out):
    path = os.path.join(out, "posts.jsonl")
    docs = [json.loads(ln)[1] for ln in open(path, encoding="utf-8")] if os.path.exists(path) else []
    lights = [d for d in docs if "source" not in d]          # what the lamp was told
    docs = [d for d in docs if "source" in d]
    rules = open(os.path.join(out, "rules.log"), encoding="utf-8", errors="replace").read()
    bad, seen = [], {}
    if scene == "restart":                                   # the scores of the last game only
        rules = [g for g in rules.split("state 2 up 0") if "state 4 up" in g][-1]
    for up, score in re.findall(r"state (?:3|4|5|8|10) up (\d+) .* score (\d+)", rules):
        seen[int(up)] = max(int(score), seen.get(int(up), 0))
    if scene in ("off", "absent"):
        if docs:
            bad.append("%d posts came" % len(docs))
    else:
        final = [d for d in docs if "event" not in d]
        events = [d["event"] for d in docs if "event" in d]
        print("events:", " ".join(events))
        for d in final:
            print("report:", json.dumps(d))
        if len(final) != 1:
            bad.append("%d reports, not 1" % len(final))
        else:
            most = final[0]["players"]
            print("the game's own scores:", [seen.get(n) for n in range(1, most + 1)])
            if final[0]["scores"] != [seen.get(n) for n in range(1, most + 1)]:
                bad.append("the report's scores are not the game's")
            if scene != "only" and final[0].get("names") != ["Ann", "Bob"][:most]:
                bad.append("the names are missing")
            if scene == "only" and not (final[0].get("campaign") == "Wonderland" and final[0].get("team")):
                bad.append("the campaign is missing")
        if scene == "play" and not lights:
            bad.append("the lamp was told nothing")
        print("the lamp was told %d times" % len(lights))
        balls = [(d["player"], d["ball"]) for d in docs if d.get("event") == "ball_start"]
        print("balls:", balls)
        if scene == "restart":
            print("games started:", events.count("game_start"))
            if events.count("game_start") != 2:
                bad.append("not two games")
        if scene != "restart" and len(balls) != len(set(balls)) or events.count("ball_start") != events.count("ball_end"):
            bad.append("a ball was told twice, or not ended")
    print("\n".join("BAD: " + b for b in bad) or "GOOD: %s, %d posts" % (scene, len(docs)))
    return bool(bad)


if __name__ == "__main__":
    if sys.argv[1] == "--check":
        sys.exit(check(*sys.argv[2:4]))
    stage(*sys.argv[1:4])
