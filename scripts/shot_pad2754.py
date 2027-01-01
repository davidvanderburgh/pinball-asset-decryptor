"""PAD-2754 proof shots: the Sound and video log on the other makers' Emulate tabs.

    python scripts/shot_pad2754.py <out dir> <before|after> <maker> <project> [recording.jsonl]

<prefix>_emulate_<maker>.png is the tab. With a recording (the lines the rig's listener wrote during a real run),
after_log_<maker>.png and after_log_<maker>-motion.gif are the log window with those lines arriving at their own pace.
Nothing is emulated. Scratch settings, deleted at the end.
"""
import io
import json
import os
import shutil
import site
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

SECS = 14                       # of the run the GIF shows
#: the app, told that the game is up (the window's bars only run while it is) and where the lines come from
APP = """import os, sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import emulate_playlog as P
P.PlayLogMixin._plog_file = lambda self: os.environ["SHOT_LINES"]
get = P.PlayLogMixin._elog_get
def up(self):
    self._last_up = True
    return get(self)
P.PlayLogMixin._elog_get = up
from pinball_decryptor.webui import host
sys.exit(host.main(sys.argv[1:]))
"""


def lines(path):
    """[(seconds into the recording, line)]"""
    out = []
    for raw in open(path, encoding="utf-8"):
        ev = json.loads(raw)
        at = ev.pop("s", None)
        at = -ev.pop("ago", 0) if at is None else at
        out.append((at, ev))
    return [(at - out[0][0], ev) for at, ev in out]


def busiest(rows):
    """Where the recording's liveliest SECS start: clips count double, and a few rows come before."""
    best = (-1, 0)
    for i, (at, _ev) in enumerate(rows[6:], 6):
        part = [ev for t, ev in rows[i:] if t < at + SECS]
        best = max(best, (len({ev.get("f") for ev in part}) + 2 * sum(ev.get("k") == "video" for ev in part), -i))
    return rows[-best[1]][0] - 1.0


def film(page, url, maker, out, rows, file):
    from PIL import Image
    page.set_viewport_size({"width": 760, "height": 640})
    page.goto(url + "&motion=1")           # a driven browser gets the still list otherwise
    page.wait_for_selector(".elog-table", timeout=30000)
    start, t0 = busiest(rows), time.time()

    def put(at, ev):
        with open(file, "a", encoding="utf-8") as f:
            f.write(json.dumps(dict(ev, t=round(t0 + at - start, 3))) + "\n")
    late = [r for r in rows if start <= r[0] < start + SECS]
    for r in rows:
        if r[0] < start:
            put(*r)

    def feed():
        for at, ev in late:
            time.sleep(max(0, t0 + at - start - time.time()))
            put(at, ev)
    threading.Thread(target=feed, daemon=True).start()
    shots, marks = [], []
    while time.time() < t0 + SECS:
        marks.append(time.time())
        shots.append(page.screenshot())
        time.sleep(max(0, marks[-1] + 1 / 15 - time.time()))
    marks.append(time.time())
    with open(os.path.join(out, "after_log_%s.png" % maker), "wb") as f:
        f.write(shots[len(shots) * 3 // 4])
    cs = [round((m - marks[0]) * 100) for m in marks]       # a GIF counts in hundredths: no drift
    pal = [Image.open(io.BytesIO(s)).convert("RGB").quantize(128, dither=Image.Dither.NONE) for s in shots]
    gif = os.path.join(out, "after_log_%s-motion.gif" % maker)
    pal[0].save(gif, save_all=True, append_images=pal[1:], loop=0, optimize=False,
                duration=[10 * (b - a) for a, b in zip(cs, cs[1:])])
    print("gif", len(pal), "frames", os.path.getsize(gif) // 1024, "KB", len(late), "rows arrived")


def main():
    from playwright.sync_api import sync_playwright
    out, prefix, maker, project = sys.argv[1:5]
    tab = "emulate_" + maker
    scratch = tempfile.mkdtemp(prefix="PAD-2754-shot-")
    settings, file = os.path.join(scratch, "settings.json"), os.path.join(scratch, "lines.jsonl")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker, "theme": "dark", "manufacturers": {maker: {
            "extract_output": os.path.abspath(project), "write_assets": os.path.abspath(project)}}}, f)
    app = os.path.join(scratch, "app.py")
    with open(app, "w", encoding="utf-8") as f:
        f.write(APP % webui_shot.REPO)
    _proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, app] if prefix == "after" else None,
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_SPACE_KEEPER": "0", "PAD_SLOT": "27",
                   "PAD_HIDDEN": "1", "SHOT_LINES": file})
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            page.wait_for_selector(".app", timeout=60000)
            time.sleep(2)
            webui_shot.api(url, "ui.select_tab", tab)
            time.sleep(2)
            tip = page.get_by_role("button", name="Got it")
            if tip.count():
                tip.first.click()
            row = page.get_by_text("Sound and video log", exact=True)
            print("log row on the tab:", row.count())
            if row.count():
                row.first.scroll_into_view_if_needed()
            time.sleep(0.5)
            page.screenshot(path=os.path.join(out, "%s_emulate_%s.png" % (prefix, maker)))
            if len(sys.argv) > 5:
                log = webui_shot.api(url, tab + ".log_open")["url"]
                film(page, url.split("/?")[0] + log if log.startswith("/") else log, maker, out, lines(sys.argv[5]), file)
                got = webui_shot.api(url, tab + ".log_rows", -1)
                print("project", got["project"], "rows", len(got["rows"]), "named",
                      sum(bool(r.get("rel")) for r in got["rows"]), got["rows"][-1])
            print("page errors:", errors)
            browser.close()
    finally:
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
