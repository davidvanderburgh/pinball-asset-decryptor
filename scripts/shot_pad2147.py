"""PAD-2147 proof shots: the machine tools on a Stern Spike 3 project.

    python scripts/shot_pad2147.py <repo> <out_dir> <prefix>

<repo> is the source tree to serve (the ticket branch, or a ``git archive`` of main for the "before" shots).
Writes into <out_dir>:

- <prefix>_network_spike3.png   the Network tab's Remote access section for a Fallout LE 0.82 (Spike 3) project
- <prefix>_testcard_spike3.png  (argv[4] "testcard") the Test card tab with the library's Fallout LE 0.82 card as its
                                source: what a Spike 3 test card gets
"""

import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''

CARD = "fallout_le-0_82_0_spike3.Release.64G.sdcard-secure.raw"


def _project(scratch, name):
    project = os.path.join(scratch, name)
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": os.path.join(project, CARD), "input_name": CARD}, f)
    return project


def _serve(repo, scratch, project):
    launcher = os.path.join(scratch, "launch2147.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    import site
    return webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages()})


def main():
    repo = os.path.abspath(sys.argv[1])
    out_dir = os.path.abspath(sys.argv[2])
    prefix = sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright

    scratch = tempfile.mkdtemp(prefix="pad2147-")
    project = _project(scratch, "Fallout LE 0.82 Extract")
    if len(sys.argv) > 4 and sys.argv[4] == "testcard":
        os.makedirs(os.path.join(scratch, "cfg", "pinball_decryptor"), exist_ok=True)
        with open(os.path.join(scratch, "cfg", "pinball_decryptor", "testcard.json"), "w", encoding="utf-8") as f:
            json.dump({"items": [], "source": os.path.join(r"D:\Pinball\images\Stern\spike3", CARD), "out": "",
                       "network": {"ssh": True}}, f)
    proc, url = _serve(repo, scratch, project)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 1900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            print("era set:", webui_shot.api(url, "ui.set_era", "spike3"), flush=True)
            time.sleep(1)
            webui_shot.api(url, "ui.select_tab", "network")
            time.sleep(4)
            for label in ("Got it", "Hide log"):
                b = page.get_by_role("button", name=label)
                if b.count():
                    b.first.click()
                    time.sleep(0.5)
            if len(sys.argv) > 4 and sys.argv[4] == "testcard":
                print("tab:", webui_shot.api(url, "ui.select_tab", "testcard"), flush=True)
                time.sleep(5)
                try:
                    page.get_by_text("Remote access").last.evaluate("e => e.scrollIntoView({block: 'center'})",
                                                                     timeout=5000)
                except Exception as exc:                        # noqa: BLE001
                    print("no Remote access on the tab:", str(exc)[:80], flush=True)
                time.sleep(1)
                out = os.path.join(out_dir, "%s_testcard_spike3.png" % prefix)
                page.screenshot(path=out)
                print("shot", out, "errors", errors, flush=True)
                browser.close()
                return
            if len(sys.argv) > 4 and sys.argv[4] == "health":
                # the Machine health page on a running Spike 3 rig: argv[5] is its id (rig:spike3:N)
                print("health:", webui_shot.api(url, "network.open_health", sys.argv[5] if len(sys.argv) > 5 else None),
                      flush=True)
                time.sleep(40)
                out = os.path.join(out_dir, "%s_health_spike3.png" % prefix)
                page.screenshot(path=out)
                print("shot", out, flush=True)
                browser.close()
                return
            sec = page.locator("section[aria-label='Remote access']")
            sec.evaluate("e => e.scrollIntoView({block: 'start'})")
            time.sleep(1)
            out = os.path.join(out_dir, "%s_network_spike3.png" % prefix)
            page.screenshot(path=out)
            print("shot", out, flush=True)
            browser.close()
            if errors:
                print("PAGE ERRORS:", errors, flush=True)
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
