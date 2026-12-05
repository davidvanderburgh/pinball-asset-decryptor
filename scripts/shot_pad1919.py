"""PAD-1919 proof shot: Check for Updates when the newest release has no
installer for this computer and went out hours ago (its build failed).

    python scripts/shot_pad1919.py <app-tree> <out-dir> <name>

Runs the web UI from <app-tree> (this checkout, or one of main for the
before shot) with GitHub's release list replaced by a fake one: a release
one minor version up, published five hours ago with no installer for this
computer, on top of this copy's own release.  Then it presses Check for
Updates and shoots the window with the log open.  Before PAD-1919 the app
says the newer release "is being published"; after, that it has no download
for this computer and this copy is the newest that has one.
"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

HOST = r'''
import datetime, io, json, sys
sys.path.insert(0, %(repo)r)
from pinball_decryptor import __version__
from pinball_decryptor.core import net
from pinball_decryptor.webui import host
parts = [int(x) for x in __version__.split(".")]
newer = "v%%d.%%d.0" %% (parts[0], parts[1] + 1)
five_h = (datetime.datetime.now(datetime.timezone.utc)
          - datetime.timedelta(hours=5)).strftime("%%Y-%%m-%%dT%%H:%%M:%%SZ")
def assets(tag, mac_only):
    names = ["Pinball_Asset_Decryptor_%%s_macOS_AppleSilicon.dmg" %% tag,
             "Pinball_Asset_Decryptor_%%s_macOS_Intel.dmg" %% tag]
    if not mac_only:
        names += ["Pinball_Asset_Decryptor_%%s_Windows.exe" %% tag,
                  "Pinball_Asset_Decryptor_%%s_Linux_x86_64.AppImage" %% tag]
    return [{"name": n, "browser_download_url": "https://example.invalid/" + n}
            for n in names]
# The newer release is missing THIS computer's installer (a Windows PC
# here), the way v1.719.0 was missing the Apple Silicon DMG.
FEED = [{"tag_name": newer, "html_url": "https://example.invalid/" + newer,
         "body": "notes", "published_at": five_h,
         "assets": [a for a in assets(newer, False)
                    if not a["name"].endswith("_Windows.exe")]},
        {"tag_name": "v" + __version__,
         "html_url": "https://example.invalid/v" + __version__,
         "body": "notes", "published_at": "2026-12-01T00:00:00Z",
         "assets": assets("v" + __version__, False)}]
class Resp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False
_real = net.urlopen
def urlopen(req, *a, **k):
    url = getattr(req, "full_url", req)
    if "api.github.com" in url and "/releases" in url:
        return Resp(json.dumps(FEED if "&page=" not in url else []).encode())
    return _real(req, *a, **k)
net.urlopen = urlopen
sys.exit(host.main(sys.argv[1:]))
'''


def shoot(repo, out_dir, name):
    scratch = tempfile.mkdtemp(prefix="pad1919-")
    host = os.path.join(scratch, "host.py")
    with open(host, "w", encoding="utf-8") as f:
        f.write(HOST % {"repo": repo})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "background_updates": False}, f)
    import site
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, host],
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PAD_UI_NO_RIG": "1",
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""),
                                                  "Python")})
    print("repo", repo, "url", url, flush=True)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        time.sleep(3)
        webui_shot.api(url, "ui.settings_action", "check_updates")
        time.sleep(4)
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(3)
            out = os.path.join(out_dir, "%s.png" % name)
            page.screenshot(path=out)
            print("shot", out, flush=True)
            st = webui_shot.state(url)
            lines = json.dumps(st)
            for key in ("being published", "no download for this computer"):
                print(key, "->", key in lines, flush=True)
            browser.close()
    finally:
        proc.terminate()


def main():
    repo, out_dir, name = (os.path.abspath(sys.argv[1]),
                           os.path.abspath(sys.argv[2]), sys.argv[3])
    os.makedirs(out_dir, exist_ok=True)
    shoot(repo, out_dir, name)


if __name__ == "__main__":
    main()
