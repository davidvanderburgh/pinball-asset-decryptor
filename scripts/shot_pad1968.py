"""PAD-1968 (PR #74) proof: the footer during a real Stern Spike 2 Extract.

    python scripts/shot_pad1968.py <card.raw> <out dir> --prefix before|after [--at 20,60,120]

Serves this checkout on a scratch settings copy, starts an Extract of <card.raw> into a scratch folder,
samples the footer every half second into <out>/<prefix>_footer.json, and shoots the window at each
--at second of the run (<prefix>_t<sec>.png).  Its step times go to C:\tmp\PAD-1968\times_<prefix>.json (kept
between runs, so a second run shows the bar sized by the first), never the user's own.
"""
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402


def main():
    card, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    marks = [int(x) for x in (sys.argv[sys.argv.index("--at") + 1] if "--at" in sys.argv else "20,60,120").split(",")]
    os.makedirs(out, exist_ok=True)
    scratch = os.path.join(r"C:\tmp\PAD-1968", prefix)
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    project = os.path.join(scratch, "project")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "getting_started_at_launch": False,
                   "manufacturers": {"stern": {"extract_input": card, "extract_output": project}}}, f)
    env = {"PAD_PROGRESS_TIMES": os.path.join(r"C:\tmp\PAD-1968", "times_%s.json" % prefix), "PAD_UI_CAPTURE": "",
           # the scratch APPDATA would hide the pip --user packages (Crypto, PIL) and with them the Stern plugin
           "PYTHONUSERBASE": os.path.join(os.environ["APPDATA"], "Python")}
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env)
    samples = []
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1400, "height": 900})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            webui_shot.api(url, "ui.select_tab", "extract")
            time.sleep(3)
            print("start:", webui_shot.api(url, "extract.start"))
            t0 = time.time()
            todo = list(marks)
            seen_run = False
            while time.time() - t0 < 1500:
                sh = webui_shot.state(url).get("shell", {})
                f = dict(sh.get("footer") or {})
                t = round(time.time() - t0, 1)
                samples.append({"t": t, "running": sh.get("running"), **{k: f.get(k) for k in (
                    "pct", "status", "busy", "index", "step_no", "step_of", "step_label", "step_pct")}})
                seen_run = seen_run or bool(sh.get("running"))
                if todo and t >= todo[0]:
                    shot = os.path.join(out, "%s_t%d.png" % (prefix, todo.pop(0)))
                    page.screenshot(path=shot)
                    print("shot", shot, f.get("pct"), f.get("step_no"), f.get("status"))
                if seen_run and not sh.get("running") and t > 5:
                    page.screenshot(path=os.path.join(out, "%s_end.png" % prefix))
                    break
                time.sleep(0.5)
    finally:
        with open(os.path.join(out, "%s_footer.json" % prefix), "w", encoding="utf-8") as f:
            json.dump(samples, f, indent=0)
        webui_shot.stop_all()
        shutil.rmtree(project, ignore_errors=True)
    print("samples", len(samples), "run took", samples[-1]["t"] if samples else None)


if __name__ == "__main__":
    main()
