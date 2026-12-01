"""PAD-1734 GUI proof: a Pinball Brothers line both programs hold is edited in both.

    python scripts/proof_pad1734_text_tab.py <repo to serve> <out dir> <before|after> <project>

Serves <repo> (this branch, or a main export for the before shot) on scratch settings, with
Pinball Brothers picked and a copy of <project> (a Queen extract holding both game programs) as
the project, edits pinprog's ``TESTS`` (a service-menu item) to ``PROBE`` on the Text tab and
captures the list filtered to ``TESTS`` as ``<which>_text_linked.png``.  Before: only pinprog's
row is edited, vidprog's copy (the one the game finds the item's icon by) is not; after: both.
"""
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402


def main():
    repo, out, which, src = (os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]),
                             sys.argv[3], sys.argv[4])
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1734-")
    project = os.path.join(scratch, "Queen Extract")
    shutil.copytree(src, project, ignore=shutil.ignore_patterns("text"))
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "pb",
                   "manufacturers": {"pb": {"write_assets": project,
                                            "extract_output": project}}}, f)
    os.makedirs(os.path.join(scratch, "cfg", "pinball_decryptor"), exist_ok=True)
    open(os.path.join(scratch, "cfg", "pinball_decryptor", "donations_prompted"), "w").close()
    boot = ("import sys, runpy; sys.path.insert(0, %r); "
            "runpy.run_module('pinball_decryptor.webui.host', run_name='__main__')" % repo)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, "-c", boot],
                                        extra_env={"PYTHONUSERBASE": os.path.join(
                                            os.environ["APPDATA"], "Python")})
    result = {}
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api = lambda *a: webui_shot.api(url, *a)       # noqa: E731
            api("ui.pick_manufacturer", "pb")
            api("ui.set", "write", "assets", project)
            api("ui.select_tab", "text")
            for _ in range(240):
                st = webui_shot.state(url)["text"]
                if not st.get("scanning") and st.get("rows"):
                    break
                time.sleep(0.5)
            rows = st["rows"]
            i = next(n for n, r in enumerate(rows)
                     if r["o"] == "TESTS" and "pinprog" in (r.get("sc", "") + r.get("nm", "")))
            api("text.select", i)
            api("text.apply", "PROBE")
            time.sleep(1)
            api("ui.set", "text", "search", "TESTS")
            time.sleep(1.5)
            st = webui_shot.state(url)["text"]
            result["tests_rows"] = [(r.get("sc"), r.get("nm"), r["n"], r["ed"])
                                    for r in st["rows"] if r["o"] == "TESTS"]
            result["edited"] = st.get("edited")
            page.screenshot(path=os.path.join(out, "%s_text_linked.png" % which))
            browser.close()
    finally:
        proc.terminate()
    with open(os.path.join(out, "%s_text_linked.json" % which), "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
