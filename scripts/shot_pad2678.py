r"""PAD-2678 proof shots: the footer while a Write measures how loud the music mode files can go.

    python scripts/shot_pad2678.py <app tree> <out_dir> <prefix>

Serves <app tree> on scratch settings and puts its footer where a Write of 102 such files stands at file 23, through
that tree's own Write steps: a tree without the step shows the one those files were measured under before.
"""
import atexit
import json
import os
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.core.progress_plan import ProgressPlan
from pinball_decryptor.plugins.stern.pipeline import SternWritePipeline as W
from pinball_decryptor.webui import host
real_wire = host._wire_app
def wire(ctx, server, app):
    real_wire(ctx, server, app)
    def build():
        w = app.window
        w.set_running(True, mode="write")
        plan = ProgressPlan("shot", W.PLAN_STEPS, lambda d, t, s: w.set_progress(d, t, s, mode="write"),
                            lambda no, of, label, pct: w.set_step(no, of, label, pct, mode="write"), times=None)
        plan.step("play_tables")
        plan.progress(10, 100, "Reading the game's play tables...")
        if any(st[0] == "mode_room" for st in W.PLAN_STEPS):
            plan.step("mode_room")
            plan.progress(12 * 102 + 2 * 22, 100 * 102, "Measuring music mode loudness: file 23 of 102...")
    app.root.after(6000, build)
host._wire_app = wire
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def main():
    tree, out, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    scratch = tempfile.mkdtemp(prefix="PAD-2678-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "theme": "dark", "auto_backup": False}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % tree)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}
    _proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    atexit.register(webui_shot.stop_all)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1300, "height": 800},
                                                          device_scale_factor=1.5)
        page.set_default_timeout(8000)
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=120000)
        time.sleep(2)
        if page.locator(".sx-gs-close").count():
            page.locator(".sx-gs-close").click()
            time.sleep(0.6)
        page.locator(".mfrcard", has_text="Stern").first.click()
        time.sleep(9)
        got = page.get_by_role("button", name="Got it")
        if got.count() and got.first.is_visible():
            got.first.click()
            time.sleep(0.4)
        page.screenshot(path=os.path.join(out, prefix + "_write-progress.png"))
        print((webui_shot.state(url).get("shell") or {}).get("footer"))


if __name__ == "__main__":
    main()
