"""PAD-2369: the emulator proof of the blocks P-ROC, Unity and Godot games gained: a variable's changes, the gauge, a clip, the flippers,
an online count, a menu, and a video mode's result.

    python proof_pad2369.py <port label> <out dir> [spooky|ap|dp|bof [<a light show of the game>]]   -> <out>/pad (the rig's overlay), SWITCHES
    python proof_pad2369.py --check <log> [NEW]                  -> exit 0 when every line of EXPECT is there

The clip is a moving box ffmpeg draws. Two modes: NEW (start: its first switch) and VID (a mash video mode).
"""
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
EXPECT = ("NEW says: g = 1", "NEW: menu 1 closed", "NEW says: g became 4", "NEW: clip clip.", "NEW: the clip off",
          "NEW: the flippers off", "NEW: the flippers back on", 'NEW: menu 1 "PICK A REWARD" open, 3 choice(s), the ball held',
          'NEW: menu 1: picked 2 "MULTIBALL"', "NEW says: the item picked from REWARD = 2", "VID: its video mode is over: ", "VID says: its video mode's score = ",
          "VID says: its video mode is playing = yes")
#: a drawn light show, where the game's lamps have places (American and Dutch Pinball)
OWN = ("NEW: the game's light show ",)
SHOW = ("NEW: drawn light show 1, 3 step(s) over ", "NEW: drawn light show over, 3")


def n(v):
    return {"k": "num", "v": v}


def log(t):
    return {"op": "log", "text": t}


def data(name, v):
    return {"op": "log", "what": "data", "name": name, "value": v}


def programs(start, vid, clip, show=False, own=""):
    g = {"k": "var", "name": "g"}

    def ch(value, *do):
        return {"hat": {"kind": "var_changed", "var": "g", "test": "is" if value else "any", "value": value,
                        "when": "running"}, "do": list(do)}
    menu = {"name": "REWARD", "title": "PICK A REWARD", "items": ["BIG POINTS", "MULTIBALL", "EXTRA TIME"], "hold": "lane",
            "seconds": 20, "color": "#ffd000"}
    new = {"v": 1, "vars": [{"name": "g", "reset": "mode"}], "menus": [menu], "scripts": [
        {"hat": {"kind": "shot", "shot": start, "when": "idle"}, "do": [{"op": "start_mode"}]},
        {"hat": {"kind": "mode_start"}, "do": [{"op": "hud_gauge", "count": 8, "color": "#ff6000", "value": n(0)}]},
        {"hat": {"kind": "every", "seconds": 2}, "do": [{"op": "change", "var": "g", "by": n(1)}]},
        ch(0, data("", g), {"op": "hud_gauge", "count": 8, "color": "#ff6000", "value": g}),
        ch(1, {"op": "menu_open", "menu": "REWARD"}),          # closed again unpicked
        ch(2, {"op": "menu_close", "menu": "REWARD"}),
        ch(4, log("g became 4"), {"op": "flippers", "to": "off"}, {"op": "online_add", "count": "VUKS", "by": g}),
        ch(5, {"op": "flippers", "to": "on"}, {"op": "menu_open", "menu": "REWARD"}),
        {"hat": {"kind": "menu_pick", "menu": "REWARD"},
         "do": [data("", {"k": "menu_pick", "menu": "REWARD"}), {"op": "end_mode"}]}]}
    if show:
        steps = [{"fx": "burst", "ms": 1000, "a": "#ff2000", "b": "#000040", "at": "center", "gi": "dark"},
                 {"fx": "sweep_up", "ms": 1000, "a": "#ffffff", "b": "#0040ff", "gi": "flash", "rate": 120},
                 {"fx": "rainbow", "ms": 1000, "a": "#ffffff", "b": "#000000", "rate": 100, "blend": 300}]
        new["scripts"][1]["do"].append({"op": "show", "show": "own", "steps": steps})
    if own:
        new["scripts"].append(ch(3, {"op": "game_show", "name": own}))
    if clip:
        new["scripts"][4:4] = [ch(2, {"op": "clip", "clip": clip, "where": "loop"}), ch(3, {"op": "clip", "clip": ""})]
    video = {"v": 1, "vars": [], "scripts": [
        {"hat": {"kind": "shot", "shot": vid, "when": "idle"}, "do": [{"op": "start_mode"}]},
        {"hat": {"kind": "every", "seconds": 2}, "do": [data("", {"k": "video_playing"})]},
        {"hat": {"kind": "video_done"}, "do": [data("", {"k": "video_result", "what": w}) for w in ("won", "score", "paid")]}]}
    return new, video


def _played(cm, label):
    if hasattr(cm, "own_file"):
        return cm.own_file(label, "video_file", "clip.mp4")
    return cm.SM.played_video(cm.load_port(label), cm.title_dir(label), "clip.mp4")


def main(label, out, maker="spooky", own=""):
    out = os.path.abspath(out)
    shutil.rmtree(os.path.join(out, "home"), ignore_errors=True)
    for k in ("SPOOKY", "AP", "DP", "BOF"):
        os.environ["PAD_%s_MODES_DIR" % k] = os.path.join(out, "home")
    sys.path.insert(0, ROOT)
    import importlib
    from pinball_decryptor.core.video_mode import document as D
    base = "pinball_decryptor.plugins.%s." % ("spooky" if maker == "bof" else maker)
    vm = importlib.import_module(base + "video_modes")
    if maker in ("spooky", "bof"):
        base = "pinball_decryptor.plugins.%s." % maker
        cm = importlib.import_module(base + "custom_modes")
    else:
        from pinball_decryptor.plugins import proc_modes
        cm = proc_modes.maker(maker)
    port = cm.load_port(label)
    import re
    sw = [s for s in port["switches"] if re.search(r"(?i)inlane|orbit|sling|spinner|ramp|standup|target", s)
          and "flipper" not in s.lower()]
    sw = [s for s in ("leftOrbit", "leftInlane") if s in sw] + sw
    sw = sorted(set(sw), key=sw.index)
    start, vid = sw[0], sw[1]
    d = cm.title_dir(label)
    os.makedirs(d, exist_ok=True)
    for f in os.listdir(d):                              # the samples a new folder starts with
        if f.endswith(".mode"):
            os.remove(os.path.join(d, f))
    can = maker in ("spooky", "bof") and vm.can_play(label)[0]    # the same code plays it on the other two makers' games
    text = port.get("screen") == "unity_player"
    new, video = programs(start, vid, "" if text else "clip.mp4", bool(port.get("lamp_xy")),
                          own or next(iter(sorted(port.get("game_shows") or ())), ""))
    if not text:
        subprocess.check_call(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=2", "-pix_fmt",
                               "yuv420p", "-c:v", "libx264", os.path.join(d, "clip.mp4")])
        new = json.loads(json.dumps(new).replace("clip.mp4", _played(cm, label)))    # Lebowski's: .cdmd
    with open(os.path.join(d, "1_new.mode"), "w", encoding="utf-8", newline="\n") as f:
        f.write("name = NEW\nseconds = 60\npoints = 1000\ncomplete = 0\ncomplete_points = 0\n")
    files = [("1_new.mode", new)]
    if can:
        slug, fn = vm.new_video_mode(label, "VID", kind="mash")
        p = vm.doc_path(label, slug)
        doc = D.load(p)
        doc["phases"][0].update(length_s=6, win=[{"when": "time_up"}], lose=[])
        D.save(p, doc)
        files.append((fn, video))
    for fn, prog in files:
        with open(cm.blocks_path(label, fn), "w", encoding="utf-8", newline="\n") as f:
            json.dump(prog, f, indent=1)
    got = cm.check(label)
    if got[1]:
        return "\n".join("PROBLEM %s" % (p,) for p in got[1])
    shutil.rmtree(os.path.join(out, label), ignore_errors=True)
    pad = cm.stage_try(label, out)
    print("PAD=%s" % pad)
    _l, right, action = cm.SM.mk().spk().menu_buttons(port) if maker == "bof" else cm.mk().spk().menu_buttons(port)
    print("SWITCHES='%s wait:11 %s %s wait:3 %s wait:12'" % (start, right, action, vid))


def check(path, only=""):
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    want = EXPECT + (SHOW if "drawn light show" in text else ()) + (OWN if "'s light show" in text else ())
    gone = [e for e in want if e.startswith(only) and e not in text]
    print("\n".join("MISSING %s" % e for e in gone) or "every line is there")
    return 1 if gone else 0


if __name__ == "__main__":
    sys.exit(check(*sys.argv[2:]) if sys.argv[1] == "--check" else main(*sys.argv[1:]))
