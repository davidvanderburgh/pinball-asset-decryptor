"""PAD-2592 proof: the Pedretti, Pinball 2000, Spike 1 and Jersey Jack Emulate tabs as a Mac shows them.

    python scripts/shot_pad2592.py <out_dir> <before|after> [tree]

The real page from *tree* (default: this one), with the emulator tabs told they are on a Mac.  Nothing is started: the
rigs answer "nothing is running", and no Docker or WSL is asked.

    python scripts/shot_pad2592.py <out_dir> live <spike1|pedretti|p2k> <game file> [distro]

One tab played for real: Start, attract, a game, Stop, with every command going to rigbox.sh in a WSL distro that has
Docker and a copy of this tree in /root/app.  Muted.
"""
import importlib
import json
import os
import shutil
import site
import subprocess
import sys
import tempfile
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
#: shot name, manufacturer, era, tab, the file named in it
TABS = (("pedretti", "pedretti", "", "emulate_pedretti", "TOTAN_0.992.zip"),
        ("p2k", "pinball2000", "", "emulate_pinball2000", "rfm.zip"),
        ("spike1", "stern", "spike1", "emulate_spike1", "GOT_LE-1_37.iso"),
        ("jjp", "jjp", "", "emulate_jjp", "gnr.iso"))
MAC = types.SimpleNamespace(**{k: getattr(sys, k) for k in dir(sys) if not k.startswith("__")})
MAC.platform = "darwin"


def in_wsl(arg):
    """A Windows path as WSL has it; anything else as it is."""
    arg = str(arg)
    return "/mnt/%s/%s" % (arg[0].lower(), arg[3:].replace("\\", "/")) if arg[1:3] in (":\\", ":/") else arg


def play(page, url, api, state, tab, out, name):
    """Start, attract, coins and Start, Stop."""
    def until(what, test, secs):
        t0 = time.time()
        while time.time() - t0 < secs:
            st = state(url)[tab]
            if test(st):
                print("%-28s after %.0f s | %s | %s" % (what, time.time() - t0, st.get("state_label"),
                                                        st.get("state_hint")), flush=True)
                return st
            time.sleep(0.5)
        print("NOT REACHED: %s | %s" % (what, {k: v for k, v in st.items() if k in ("go_label", "go_busy", "state_label", "note")}), flush=True)
        return st

    def shot(what):
        page.screenshot(path=os.path.join(out, "after_box_%s-%s.png" % (name, what)))
    print("toggle", api(url, tab + ".toggle"))
    until("starting", lambda s: s.get("go_busy") or "Stop" in s["go_label"], 20)
    until("up", lambda s: "Stop" in s["go_label"] and not s.get("go_busy"), 420)
    if name == "spike1":
        until("display open", lambda s: s.get("view_open"), 30)
        time.sleep(25)
        shot("attract")
        first = api(url, tab + ".view_frame")
        for cmd in ("coin", "coin", "coin", "coin", "start"):
            print(cmd, api(url, tab + ".ball_cmd", cmd))
            time.sleep(1.5)
        time.sleep(6)
        shot("game")
        print("frames moving:", api(url, tab + ".view_frame") != first)
    else:
        distro = os.environ.get("SHOT_DISTRO", "pad2592-docker")

        def box(*args):
            return subprocess.run(["wsl.exe", "-d", distro, "-u", "root", "-e"] + list(args), capture_output=True,
                                  text=True, encoding="utf-8", errors="replace").stdout.strip()

        def screen(what):
            """The container's screen, which Screen Sharing would show."""
            box("docker", "exec", "pad-rig-" + name, "ffmpeg", "-loglevel", "error", "-y", "-f", "x11grab", "-i", ":0",
                "-frames:v", "1", "/tmp/s.png")
            box("docker", "cp", "pad-rig-%s:/tmp/s.png" % name,
                in_wsl(os.path.abspath(os.path.join(out, "after_box_%s-screen-%s.png" % (name, what)))))
        time.sleep(12)
        shot("up")
        screen("attract")
        coin, start = {"p2k": (91, 13), "pedretti": (101, 13)}[name]
        def press(n):
            return [("sw", n, 1), ("sw", n, 0)]
        for ask in press(coin) * 4 + press(start) + [("state",), ("plunge",)]:
            print(ask, box("bash", "/root/app/tools/rigbox/rigbox.sh", name, "ctl.sh", *map(str, ask))[:160])
            time.sleep(5 if ask[1:] == (start, 0) else 0.4)
        time.sleep(4)
        screen("game")
    page.evaluate("document.querySelector('.log-body, .log')?.scrollTo(0, 1e9)")
    print("toggle", api(url, tab + ".toggle"))
    until("stopped", lambda s: "Start" in s["go_label"] and not s.get("go_busy"), 90)
    time.sleep(3)
    shot("stopped")


def serve(tree, argv):
    """The app's server, its emulator tabs answered as on macOS."""
    sys.path.insert(0, tree)
    web = "pinball_decryptor.webui."
    idle = [sys.executable, "-c", "print('wsl=1'); print('running=0'); print('work=/x'); print('game_procs=0');"
            "print('qemu_built=1'); print('hwshim_built=1'); print('game_ready=1')"]
    rig = importlib.import_module(web + "rig")
    macbox = importlib.import_module(web + "macbox")
    macbox.in_box = macbox.platform_ok = lambda: True
    distro = os.environ.get("SHOT_DISTRO")
    if distro:
        def box(rig_dir, script, *args, env=()):
            kind = os.path.basename(os.path.normpath(rig_dir))[:-len("_emu")]
            env = [e for e in env if not e.startswith("PAD_AUDIO")] + ["PAD_AUDIO=0"]
            return (["wsl.exe", "-d", distro, "-u", "root", "-e", "/usr/bin/env"] + env
                    + ["bash", "/root/app/tools/rigbox/rigbox.sh", kind, script] + [in_wsl(a) for a in args])
        macbox.box_cmd = box
    else:
        rig.rig_cmd = rig.rig_cmd_root = macbox.box_cmd = lambda *a, **k: list(idle)
    for name in ("tabs.emulate_spike1", "tabs.emulate_jjp", "emulate_jjp_core", "emulate_spike1_core", "box_saves",
                 "emulate_pedretti_core", "emulate_pinball2000_core", "emulate_jjp_common", "save_slots"):
        mod = importlib.import_module(web + name)
        if hasattr(mod, "sys"):
            mod.sys = MAC
    from pinball_decryptor.webui import host
    return host.main(argv)


def main():
    out, when = sys.argv[1:3]
    live = sys.argv[3:] if when == "live" else None
    tree = os.path.abspath(sys.argv[3]) if len(sys.argv) > 3 and not live else os.path.dirname(HERE)
    sys.path.insert(0, HERE)
    import webui_shot
    webui_shot.REPO = tree
    scratch = tempfile.mkdtemp(prefix="pad2592-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False}, f)
    env = {"PYTHONPATH": os.pathsep.join([tree, site.getusersitepackages()]), "PAD_SPACE_KEEPER": "0",
           "PAD_DISK_GIVEBACK": "0", "PAD_LIBRARY_URL": "http://127.0.0.1:9/index.json"}
    if live:
        env["SHOT_DISTRO"] = live[2] if len(live) > 2 else "pad2592-docker"
        env["PAD_UI_NO_RIG"] = "0"
        env["PAD_HIDDEN"] = "0"             # the windows open on the container's own screen
    try:
        url = webui_shot.start_server(settings, scratch, extra_env=env,
                                      app_cmd=[sys.executable, os.path.abspath(__file__), "--host", tree])[1]
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge")
            page = b.new_page(viewport={"width": 1200, "height": 1300 if live else 800})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            for name, mfr, era, tab, image in TABS:
                if live and name != live[0]:
                    continue
                webui_shot.api(url, "ui.pick_manufacturer", mfr)
                if era:
                    webui_shot.api(url, "ui.set_era", era)
                webui_shot.api(url, "ui.select_tab", tab)
                time.sleep(2)
                box = page.locator("input[type=text]:visible, input:not([type]):visible").first
                if box.count() and box.is_enabled():
                    box.fill(live[1] if live else "/Users/you/Downloads/" + image)
                    box.press("Tab")
                page.mouse.move(2, 700)
                time.sleep(3)
                if live:
                    play(page, url, webui_shot.api, webui_shot.state, tab, out, name)
                    continue
                page.screenshot(path=os.path.join(out, "%s_emulate_%s.png" % (when, name)))
                st = webui_shot.state(url)[tab]
                print(name, "| start:", st.get("go_enabled"), "| state:", st.get("state_label"), "|", st.get("note"))
            b.close()
    finally:
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--host"]:
        sys.exit(serve(sys.argv[2], sys.argv[3:]))
    main()
