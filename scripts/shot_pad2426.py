"""PAD-2426 screenshots: the Partition Explorer on JJP, PB, Spooky, DP and BoF.

    python scripts/shot_pad2426.py <repo> <out dir> <jobs.json> [--prefix before|after]

jobs.json is a list of {"screen", "mfr", "image", "part" (start of the partition's label), "open": [folders],
"select": a file, "settle": seconds}.  A maker without the tab is captured on Extract, where the tab strip shows
it is missing.  Images are only read; settings are scratch.
"""
import json
import os
import site
import sys
import tempfile
import time

W, H = 1500, 950


def main():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import webui_shot
    repo, out, jobs = (os.path.abspath(a) for a in sys.argv[1:4])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    with open(jobs, encoding="utf-8") as f:
        jobs = json.load(f)
    scratch = tempfile.mkdtemp(prefix="pad2426-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": jobs[0]["mfr"],
                   "manufacturers": {j["mfr"]: {} for j in jobs}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python"),
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles.json")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    state = lambda: webui_shot.state(url)                           # noqa: E731
    from playwright.sync_api import sync_playwright

    def ready(seconds=600):
        end = time.time() + seconds
        while time.time() < end:
            if not state()["partitions"].get("busy"):
                return
            time.sleep(0.5)

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": W, "height": H})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            for job in jobs:
                api("ui.pick_manufacturer", job["mfr"])
                time.sleep(2)
                tip = page.get_by_text("Got it", exact=True)
                if tip.count():
                    tip.first.click()
                shown = {t["ns"]: t["label"] for t in state()["shell"]["tabs"] if t["visible"]}
                print(job["screen"], "| tabs:", ", ".join(shown.values()), flush=True)
                if "partitions" not in shown:
                    api("ui.select_tab", "extract")
                    time.sleep(1.5)
                elif job.get("image"):
                    api("ui.select_tab", "partitions")
                    api("partitions.open_image", job["image"])
                    time.sleep(1)
                    ready()
                    labels = [x["label"] for x in state()["partitions"]["parts"]]
                    print("  partitions:", labels, flush=True)
                    part = [x for x in labels if x.startswith(job.get("part", "\0"))]
                    if part and state()["partitions"]["part"] != part[0]:
                        api("partitions.select_partition", part[0])
                        time.sleep(1)
                        ready()
                    for folder in job.get("open", []):
                        api("partitions.toggle", folder)
                        time.sleep(0.7)
                    if job.get("select"):
                        api("partitions.select", job["select"])
                    time.sleep(job.get("settle", 2))
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, job["screen"])))
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
