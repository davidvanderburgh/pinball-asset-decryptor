"""PAD-2283: how fast the page answers a click while a big job runs, and what the event buffer holds.

    git archive <before> | tar -x -C <dir>
    python scripts/perf_pad2283.py <scratch-dir> [runs] before=<dir> after=<this checkout>

Real app, real page (Edge, no window, muted), Replace Audio on a folder of 6,000 small sounds.  While the lengths are read
(8 at a time, 20 ms each) and a job reports in the footer 40 times a second, a row is clicked every 150 ms and timed until it
is painted as selected (and how far behind the job the page was at the end); then the same with the page's processor slowed to a sixth.  Last, the list is sent whole 100 times
and the buffer weighed.  The trees take turns.  One JSON line per run, then the medians.
"""

import json
import os
import shutil
import site
import statistics
import struct
import sys
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

N = int(os.environ.get("PERF_ROWS", "6000"))
SECS = 8

CLICKS = """async ([secs]) => {
  const frame = () => new Promise((ok) => requestAnimationFrame(ok));
  const list = () => [...document.querySelectorAll('.tbl')].sort((a, b) =>
    b.querySelectorAll('.tr.click').length - a.querySelectorAll('.tr.click').length)[0];
  const long = []; const po = new PerformanceObserver((l) => long.push(...l.getEntries().map((e) => e.duration)));
  po.observe({ entryTypes: ['longtask'] });
  const out = []; const end = performance.now() + secs * 1000; let n = 0;
  while (performance.now() < end) {
    const i = 2 + (n++ % 2) * 4;
    const el = list().querySelectorAll('.tr.click')[i];
    const t0 = performance.now();
    for (const type of ['mousedown', 'mouseup', 'click'])
      el.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, button: 0, detail: 1 }));
    while (!list().querySelectorAll('.tr.click')[i].classList.contains('sel') && performance.now() - t0 < 20000) await frame();
    await frame();
    out.push(performance.now() - t0);
    await new Promise((ok) => setTimeout(ok, 150));
  }
  po.disconnect();
  return { ms: out, long: long.length, longMs: long.reduce((a, b) => a + b, 0) };
}"""


# seconds from the job's last word in the footer until the page has it
BEHIND = """async () => {
  const at = performance.getEntriesByType('resource').map((e) => e.name).find((u) => /core\\/store\\.js/.test(u));
  const { state } = await import(at);
  for (;;) {
    const m = /^Last sound read at ([\\d.]+)/.exec((state.shell.footer || {}).status || '');
    if (m) return Date.now() / 1000 - Number(m[1]);
    await new Promise((ok) => setTimeout(ok, 5));
  }
}"""


def make_project(scratch):
    folder = os.path.join(scratch, "sounds_%d" % N)
    if not os.path.isdir(folder):
        tmp = folder + ".part"
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(os.path.join(tmp, "audio"))
        for i in range(N):
            with wave.open(os.path.join(tmp, "audio", "idx%05d - Sound %d.wav" % (i, i)), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(8000)
                w.writeframes(struct.pack("<h", i % 3000) * (400 + i % 4000))
        sys.path.insert(0, os.path.dirname(HERE))
        from pinball_decryptor.core import checksums
        checksums.generate_checksums(tmp)
        os.rename(tmp, folder)
    return folder


def one(p, tree, scratch, project):
    run = os.path.join(scratch, "run")
    shutil.rmtree(run, ignore_errors=True)
    os.makedirs(run)
    settings = os.path.join(run, "in.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    webui_shot.REPO = tree
    proc, url = webui_shot.start_server(settings, run, app_cmd=[sys.executable, os.path.join(HERE, "perf_pad2283_host.py")], extra_env={
        "PYTHONPATH": site.getusersitepackages(), "PAD_TITLE_CACHE": os.path.join(run, "titles")})
    browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
    got = {}
    try:
        page = browser.new_page(viewport={"width": 1280, "height": 820})
        page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        api = lambda m, *a: webui_shot.api(url, m, *a)                      # noqa: E731
        api("ui.pick_manufacturer", "stern")
        api("ui.set_era", "spike2")
        api("ui.select_tab", "audio")
        cdp = page.context.new_cdp_session(page)
        cdp.send("Performance.enable")

        def busy():
            return {m["name"]: m["value"] for m in cdp.send("Performance.getMetrics")["metrics"]}["TaskDuration"]

        def listed():
            end = time.time() + 15
            while time.time() < end:
                st = webui_shot.state(url)["audio"]
                if len(st.get("rows") or []) == N and not st.get("scanning"):
                    return
                time.sleep(0.1)
            raise RuntimeError("the sounds were not listed")

        for name, rate in (("", 1), ("slow_", 6)):
            listed()                        # the scan the tab starts by itself; Scan again would cancel it
            api("audio.scan")
            listed()
            page.wait_for_function("document.querySelectorAll('.tbl .tr.click').length > 8", timeout=12000)
            cdp.send("Emulation.setCPUThrottlingRate", {"rate": rate})
            api("ui.perf_progress", SECS)
            seq0, t0, b0 = api("ui.perf_held")["last"], time.time(), busy()
            prof = os.environ.get("PERF_PROFILE") == name + "run"
            if prof:
                cdp.send("Profiler.enable")
                cdp.send("Profiler.start")
            page.evaluate("(js) => { window.behind_ = eval(js)(); }", BEHIND)
            r = page.evaluate(CLICKS, [SECS])
            behind = page.evaluate("window.behind_")
            wall = time.time() - t0
            if prof:
                with open(os.path.join(scratch, "profile_%s.json" % os.path.basename(os.path.abspath(tree))), "w") as f:
                    json.dump(cdp.send("Profiler.stop")["profile"], f)
            got[name + "behind_s"] = round(behind, 2)
            ms = sorted(r["ms"])
            st = webui_shot.state(url)["audio"]
            got.update({name + "clicks": len(ms), name + "median": round(statistics.median(ms)),
                        name + "p95": round(ms[min(len(ms) - 1, int(len(ms) * .95))]), name + "worst": round(ms[-1]),
                        name + "busy_pct": round(100 * (busy() - b0) / wall), name + "long_tasks": r["long"],
                        name + "events": api("ui.perf_held")["last"] - seq0,
                        name + "lengths_read": sum(1 for x in st["rows"] if x.get("len") not in ("", "-", "…", None))})
            cdp.send("Emulation.setCPUThrottlingRate", {"rate": 1})
        api("ui.perf_refresh", 100)
        time.sleep(1.5)
        held = api("ui.perf_held")
        got.update(held_mb=round(held["bytes"] / 1e6, 1), held_events=held["events"])
    except Exception:
        page.screenshot(path=os.path.join(scratch, "failed.png"))
        st = webui_shot.state(url)
        print({k: st["shell"].get(k) for k in ("view", "tab", "opening")}, len(st.get("audio", {}).get("rows") or []),
              str(st.get("audio", {}).get("status"))[:200], flush=True)
        raise
    finally:
        browser.close()
        proc.kill()
        proc.wait()
    return got


def main():
    scratch = os.path.abspath(sys.argv[1])
    runs = next((int(a) for a in sys.argv[2:] if a.isdigit()), 1)
    trees = [a.split("=", 1) for a in sys.argv[2:] if "=" in a]
    project = make_project(scratch)
    from playwright.sync_api import sync_playwright
    all_ = {name: [] for name, _ in trees}
    with sync_playwright() as p:
        for n in range(runs):
            for name, tree in (trees if n % 2 == 0 else trees[::-1]):
                r = one(p, os.path.abspath(tree), scratch, project)
                all_[name].append(r)
                print(json.dumps({"tree": name, "run": n + 1, **r}), flush=True)
    for name, rs in all_.items():
        print(name, json.dumps({k: statistics.median(r[k] for r in rs) for k in rs[0]}), flush=True)


if __name__ == "__main__":
    main()
