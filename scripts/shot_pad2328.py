r"""PAD-2328 proof shot: Settings > Manage disk space, the Jersey Jack games the app keeps unpacked.

    python scripts/shot_pad2328.py <app tree> <out_dir> <prefix>

The window and its numbers are shot_pad1753_disk.py's stand-ins, except the list of games: that is <app tree>'s
own scan of this PC's Ubuntu (it only reads), Jersey Jack alone, so each size is what that tree really shows.
Writes <prefix>kept_games.png.
"""
import json
import os
import shutil
import site
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad1753_disk as base  # noqa: E402
import webui_shot  # noqa: E402

REAL = '''
def _jjp_only():
    from pinball_decryptor.core import runtime
    old, runtime.wsl_distro = runtime.wsl_distro, lambda runner=None: "Ubuntu"
    try:
        return [e for e in _scan_real() if "jjp_" in e["path"] and "Jersey" in str(e.get("manufacturer")) and e["size"] > 100 * MB]
    finally:
        runtime.wsl_distro = old
_kept = _jjp_only()
wsl_disk.scan_staging = lambda: [dict(e) for e in _kept]
'''


def main():
    tree, out_dir, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    scratch = os.path.join(r"C:\tmp\pad2328", "shot_" + prefix.strip("_"))
    shutil.rmtree(scratch, ignore_errors=True)
    temp = os.path.join(scratch, "Temp")
    os.makedirs(temp)
    os.makedirs(out_dir, exist_ok=True)
    text = base.LAUNCHER % {"tree": tree, "temp": temp}
    first = "from pinball_decryptor.core import host_temp, wsl_disk\n"
    assert text.count("wsl_disk.scan_rigs = _rigs\n") == 1 and text.count(first) == 1
    text = text.replace(first, first + "_scan_real = wsl_disk.scan_staging\n")
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(text.replace("wsl_disk.scan_rigs = _rigs\n", REAL + "wsl_disk.scan_rigs = _rigs\n"))
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "jjp"}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "", "PAD_UI_NO_PREREQS": "",
           "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PAD_SPACE_STATE": os.path.join(scratch, "keeper.json")}
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1300, "height": 1150})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=90000)
            webui_shot.api(url, "ui.settings_action", "disk_space")
            for _ in range(120):
                d = (webui_shot.state(url).get("shellx") or {}).get("disk") or {}
                if d and not d.get("busy") and d.get("status"):
                    break
                time.sleep(0.5)
            time.sleep(1)
            row = page.locator(".sx-tree-row.lv1", has_text="Jersey Jack Pinball").first
            row.scroll_into_view_if_needed()
            if page.locator(".sx-tree-row.lv2", has_text="GunsNRoses").count() == 0:
                row.click()
            time.sleep(0.5)
            page.locator(".sx-tree-row.lv2", has_text="GunsNRoses").first.scroll_into_view_if_needed()
            page.mouse.move(5, 5)
            time.sleep(0.3)
            print("\n".join(t.replace("\n", " | ") for t in page.locator(".sx-tree-row").all_inner_texts()))
            page.screenshot(path=os.path.join(out_dir, prefix + "kept_games.png"))
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
