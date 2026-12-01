"""PAD-1761 proof: Pack for the machine names the machine of the manufacturer and era picked in the header.

    python scripts/proof_pad1761_machine.py <repo> <out dir> [--prefix after|before]

Serves <repo> on a scratch Stern project, opens Video modes on SPIKE 2 and reads what the Pack card offers, then
switches the header to SPIKE 3 and reads it again. Writes <out>/<prefix>_machine.json and shots
<prefix>_machine.png (Spike 2) and <prefix>_machine3.png (Spike 3), each cropped to the Pack card.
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
    scratch = tempfile.mkdtemp(prefix="pad1761m-")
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

    def read(pg, name):
        st = webui_shot.api(url, "ui.state", "vmodes") if False else None
        card = pg.locator(".vm-pack")
        card.scroll_into_view_if_needed()
        time.sleep(0.5)
        card.screenshot(path=os.path.join(out, name))
        return {"offered": pg.locator(".vm-pack .seg button, .vm-pack [role=radio]").all_inner_texts(),
                "shown": card.locator(".row").first.inner_text().split("\n")[0],
                "says": card.locator(".vm-none").inner_text() if card.locator(".vm-none").count() else ""}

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
            res["spike2"] = read(pg, prefix + "_machine.png")
            webui_shot.api(url, "ui.set_era", "spike3")
            time.sleep(1.0)
            webui_shot.api(url, "ui.select_tab", "vmodes")
            time.sleep(2.0)
            res["spike3"] = read(pg, prefix + "_machine3.png")
            b.close()
    finally:
        proc.terminate()
    res["errors"] = errors
    with open(os.path.join(out, prefix + "_machine.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    print(json.dumps(res))


if __name__ == "__main__":
    main()
