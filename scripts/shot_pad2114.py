"""PAD-2114 shot: the My machines hint after "Got it" and a restart of the app.

    python scripts/shot_pad2114.py <repo> <out.png>

Plays what the real window does: one browser profile that is kept (as the
app's WebView2 profile is), the app started, the hint's Got it pressed, the
app quit and started again (on a new port, as every launch is), and the page
opened once more.  *out* is that second start.  Prints whether the hint came
back.  *repo* is the code to serve.
"""
import os
import shutil
import site
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    os.makedirs(os.path.dirname(out), exist_ok=True)
    webui_shot.REPO = repo
    real = os.path.join(os.environ.get("APPDATA", ""), "pinball_decryptor", "settings.json")
    scratch = tempfile.mkdtemp(prefix="pad2114-")
    env = {"PYTHONPATH": repo + os.pathsep + site.getusersitepackages(),
           "PAD_TITLE_CACHE": os.path.join(scratch, "titles")}
    from playwright.sync_api import sync_playwright
    hint = ".sx-hint"
    try:
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                os.path.join(scratch, "webview"), channel="msedge",
                viewport={"width": 1440, "height": 900})
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            urls = []
            for run in (1, 2):
                _proc, url = webui_shot.start_server(real, scratch, extra_env=env)
                urls.append(url.split("/?")[0])
                page.goto(url)
                page.wait_for_function("window.__padReady === true", timeout=60000)
                page.wait_for_timeout(1500)
                shown = page.locator(hint).count() > 0
                print("start %d (%s): hint %s" % (run, urls[-1], "shown" if shown else "not shown"), flush=True)
                if run == 1:
                    if shown:
                        page.get_by_role("button", name="Got it").click()
                        page.wait_for_timeout(1500)
                    page.goto("about:blank")
                    webui_shot.stop_all()
            page.screenshot(path=out)
            print("saved", out, "errors:", errors, flush=True)
            ctx.close()
    finally:
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
