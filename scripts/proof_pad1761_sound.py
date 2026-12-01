"""PAD-1761 proof: the video mode player's sound is on from the moment Play is pressed.

    python scripts/proof_pad1761_sound.py <repo> <out dir> [--prefix after|before]

Serves <repo> on a scratch project with the Night Harbour starter, presses Play on the mode's page with the mouse
(the browser runs with --mute-audio, so nothing is heard) and, a few seconds in, reads the player's sound state:
on, the Web Audio context's state and how many sounds and music beds it played. Writes <out>/<prefix>_sound.json
and <prefix>_sound.png.
"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
import shot_pad1671 as S  # noqa: E402


def main():
    repo = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])
    prefix = S._arg("--prefix", "after")
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1761s-")
    project = S.make_project(repo, scratch)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(S.LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "theme": "dark",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "write_output": scratch}}}, f)
    import site
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                        extra_env={"PYTHONPATH": site.getusersitepackages()})
    res, errors = {}, []
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            pg = b.new_page(viewport={"width": 1600, "height": 1000})
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.add_init_script("try { localStorage.setItem('pad.vmode.tour_seen', '1'); } catch (e) {}")
            pg.goto(url)
            pg.wait_for_function("window.__padReady === true", timeout=90000)
            webui_shot.api(url, "ui.select_tab", "vmodes")
            S._wait(url, "vmodes", lambda s: s.get("modes"), "the modes")
            webui_shot.api(url, "vmodes.select", "night-harbour")
            S._wait(url, "vmodes", lambda s: s.get("slug") == "night-harbour", "the mode")
            time.sleep(1.0)
            pg.click(".vm-page .pagehead button:has-text('Play')")        # a real mouse click, as a player makes
            pg.wait_for_function("window.__vmPlayer && window.__vmPlayer.ready", timeout=60000)
            time.sleep(6.0)
            snd = pg.evaluate("window.__vmPlayer.sound()")
            res = {"on": snd["on"], "state": snd["state"], "played": snd["played"], "music": snd["music"],
                   "button": pg.locator(".vmp-top button:has-text('Sound on')").count() > 0}
            pg.screenshot(path=os.path.join(out, prefix + "_sound.png"))
            # and it still turns off and on
            pg.click(".vmp-top button:has-text('Sound on')") if res["button"] else None
            time.sleep(0.5)
            res["off_after_press"] = not pg.evaluate("window.__vmPlayer.sound()")["on"] if res["button"] else None
            b.close()
    finally:
        proc.terminate()
    res["errors"] = errors
    with open(os.path.join(out, prefix + "_sound.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    print(json.dumps(res))


if __name__ == "__main__":
    main()
