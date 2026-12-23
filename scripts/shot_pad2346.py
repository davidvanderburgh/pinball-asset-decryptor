"""PAD-2346 proof shots: files landing in their rows while an Extract runs.

    python scripts/shot_pad2346.py <repo to run> <out dir> <card image> --prefix before|after [--tabs audio,video]
                                   [--gif 8] [--reduced] [--maker stern] [--era spike2]

Serves <repo> on scratch settings and starts a real Extract of <card image> into a scratch folder.  Each tab is shot
(<prefix>_<tab>-extracting.png) once files are landing in it, scrolled to where they land; --gif N films N seconds of
the first tab at its own speed.  Each tab is also scrolled for 5 seconds and its frame times printed.  --reduced asks
for less motion and prints how many animations ran.  The run is cancelled and the scratch folder deleted at the end.
"""
import json
import os
import shutil
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad2280 import INIT, LAUNCHER, _arg, film  # noqa: E402

KEY = {"audio": "k", "video": "rel"}
SCROLL = """async ([sel, ms]) => {
  const el = document.querySelector(sel + ' .scroller'), t = [], from = el.scrollTop;
  let last = performance.now(), t0 = last, dir = 1;
  while (performance.now() - t0 < ms) {
    await new Promise(requestAnimationFrame);
    const now = performance.now();
    t.push(now - last); last = now;
    if (el.scrollTop + el.clientHeight >= el.scrollHeight - 4) dir = -1;
    if (el.scrollTop <= 0) dir = 1;
    el.scrollTop += dir * 40;
  }
  el.scrollTop = from;
  t.sort((a, b) => a - b);
  const p = (q) => +t[Math.floor(q * (t.length - 1))].toFixed(1);
  return { frames: t.length, p50: p(.5), p95: p(.95), p99: p(.99), max: p(1), over34: t.filter((x) => x > 34).length };
}"""
ANIMS = """async (ms) => { const seen = new Set(), t0 = performance.now();
  while (performance.now() - t0 < ms) { await new Promise(requestAnimationFrame);
    for (const a of document.getAnimations()) if (a.effect && a.effect.target.closest('.tbl, .roll, .chip')
      && a.effect.getComputedTiming().duration > 1) seen.add(a.animationName || a.transitionProperty || 'script'); }
  return [...seen]; }"""


def waiting(url, tab):
    """The list as it is shown, and which of its rows still wait."""
    st = webui_shot.state(url)
    st = (st.get("state") or st).get(tab) or {}
    rows = st.get("rows") or []
    if tab == "video" and st.get("view") is not None:
        rows = [rows[i] for i in st["view"] if i < len(rows)]
    return rows, {r.get(KEY[tab]) for r in rows if r.get("w")}


def landing_at(url, tab, limit=240, busy=3):
    """Wait until files land in *tab*'s list, *busy* of them in 1.5 s; the place in it where the next ones will."""
    t0 = time.time()
    _rows, before = waiting(url, tab)
    while time.time() - t0 < limit:
        time.sleep(1.5)
        rows, now = waiting(url, tab)
        new = [i for i, r in enumerate(rows) if r.get(KEY[tab]) in before - now]
        if len(new) >= busy and len(now) > 100:
            print(tab, len(rows), "rows,", len(now), "waiting,", len(new), "landed in 1.5 s at", new[0], "-", new[-1], flush=True)
            return new[-1] + len(new) // 2 if busy > 3 else new[len(new) // 2]
        before = now
    return None


def main():
    from playwright.sync_api import sync_playwright
    repo, out, card = (os.path.abspath(a) for a in sys.argv[1:4])
    prefix, tabs = _arg("--prefix", "after"), _arg("--tabs", "audio,video").split(",")
    maker, era, gif = _arg("--maker", "stern"), _arg("--era", "spike2"), float(_arg("--gif", "0"))
    reduced = "--reduced" in sys.argv
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2346-")
    project = os.path.join(scratch, "My card")
    os.makedirs(project)
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker, "theme": "dark", "manufacturers": {
            maker: {"extract_input": card, "extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env={
        "PYTHONPATH": site.getusersitepackages(), "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    try:
        webui_shot.api(url, "ui.pick_manufacturer", maker)
        time.sleep(1)
        if era:
            webui_shot.api(url, "ui.set_era", era)
            time.sleep(1)
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            pg = b.new_context(viewport={"width": 1400, "height": int(_arg("--height", "900"))},
                               reduced_motion="reduce" if reduced else "no-preference").new_page()
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.add_init_script(INIT)
            pg.goto(url + ("&" if "?" in url else "?") + "motion=1")
            pg.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.select_tab", "extract")
            time.sleep(2)
            t0 = time.time()
            webui_shot.api(url, "extract.start")
            for tab in tabs:
                while time.time() - t0 < 300:           # the tab opens once the run has listed its files
                    webui_shot.api(url, "ui.select_tab", tab)
                    time.sleep(1)
                    if waiting(url, tab)[1]:
                        break
                tour = pg.get_by_role("button", name="Got it")
                if tour.count():
                    tour.first.click()
                pg.mouse.move(5, 5)
                at = landing_at(url, tab, busy=int(_arg("--busy", "3")))
                print(tab, "%.0f s in, lands at row" % (time.time() - t0), at, flush=True)
                if at is None:
                    continue
                sel = ".aud-tbl" if tab == "audio" else ".vid-tbl"
                if "--here" not in sys.argv:
                    pg.evaluate("([s, i]) => { const el = document.querySelector(s + ' .scroller');"
                                " const h = document.querySelector(s + ' .tr:not(.th)').offsetHeight;"
                                " el.scrollTop = Math.max(0, i * h - el.clientHeight / 2); }", [sel, at])
                time.sleep(0.4)
                pg.screenshot(path=os.path.join(out, "%s_%s-extracting.png" % (prefix, tab)))
                if reduced:
                    print(tab, "animations seen with less motion:", pg.evaluate(ANIMS, 4000), flush=True)
                if gif and tab == tabs[0]:
                    film(pg, gif, os.path.join(out, "%s_%s-extracting-motion.gif" % (prefix, tab)),
                         nth=int(_arg("--nth", "3")))
                print(tab, "scrolling", pg.evaluate(SCROLL, [sel, 5000]), flush=True)
            print("page errors", errors, flush=True)
            b.close()
        webui_shot.api(url, "extract.cancel")
        time.sleep(3)
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
