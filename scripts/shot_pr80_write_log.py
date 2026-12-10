"""PR #80 (PAD-2024) screenshot: the Write tab's log pane right after a real Write of a Service-menu-only project.

    python scripts/shot_pr80_write_log.py <tag> <out.png>

Built from THIS tree (the folder this script sits in): a fresh project for the stock Godzilla LE 1.16 card with only
the Service menu rows (nothing ticked on), served headless from a scratch settings folder, and the app's own Write:
the Write tab's button, the Build / flash dialog with "Build" ticked (no card written), its questions answered Yes.
Once the build ends the log pane is shot at 1440x900 and the built .raw is deleted.
Scratch: C:\\tmp\\PAD-2024\\shots\\<tag>.
"""
import json
import os
import shutil
import site
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
import webui_shot  # noqa: E402

CARD = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"
LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
if __name__ == "__main__":          # a build's worker pool spawns this file again: no second server there
    from pinball_decryptor.webui import host
    sys.argv = ["host"] + sys.argv[1:]
    sys.exit(host.main())
'''


def say(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def reply(url, mid, v):
    base = url.split("/?")[0]
    token = url.split("t=")[1].split("&")[0]
    req = urllib.request.Request(base + "/api/reply", data=json.dumps({"id": mid, "v": v}).encode(),
                                 headers={"Content-Type": "application/json", "X-PAD-Token": token})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def answer_modals(url, seen):
    for m in (webui_shot.state(url).get("modals") or {}).get("open") or []:
        if m["id"] in seen:
            continue
        seen.add(m["id"])
        ids = [b["id"] for b in m.get("buttons") or []]
        v = "yes" if "yes" in ids else ("ok" if "ok" in ids else (ids[0] if ids else None))
        say("modal %r: %r -> %s" % (m.get("title"), (m.get("message") or "")[:160], v))
        reply(url, m["id"], v)


def main():
    tag, png = sys.argv[1], os.path.abspath(sys.argv[2])
    scratch = os.path.join(r"C:\tmp\PAD-2024\shots", tag)
    if os.path.isdir(scratch):
        shutil.rmtree(scratch)
    os.makedirs(scratch)
    proj = os.path.join(scratch, "Godzilla LE 1.16 Extract")
    os.makedirs(proj)
    from pinball_decryptor.core.extract_source import write_extract_source
    from pinball_decryptor.plugins.stern import service_menu as SM
    write_extract_source(proj, CARD)
    keys = [k for k in SM.TICK_KEYS if k in SM.STANDIN_OK]
    SM.save(proj, dict(SM.example_layout(keys, 2), on=[]))
    outdir = os.path.join(scratch, "build")
    os.makedirs(outdir)
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % REPO)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes,
                   "donations": {"prompted": True},          # no donation window over the log after the Write
                   "manufacturers": {"stern": {"extract_input": CARD, "extract_output": proj, "write_assets": proj,
                                               "write_output": outdir}}}, f)
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_PREREQS": "1",
           "PAD_PWLIB": r"C:\tmp\pwlib", "PAD_AUDIO": "0"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    say("server", url.split("?")[0], "scratch", scratch)
    api, state = webui_shot.api, webui_shot.state
    rc = 1
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")          # headless
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '1');"
                                 " localStorage.setItem('pad.log.h', '470'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api(url, "ui.pick_manufacturer", "stern")
            api(url, "ui.select_tab", "write")
            time.sleep(8)
            w = state(url).get("write", {})
            say("write tab: build_path", w.get("build_path"), "primary", w.get("primary_label"))
            seen = set()
            res = {}

            def call(name, *a):
                try:
                    res[name] = api(url, name, *a)
                except Exception as e:                          # noqa: BLE001
                    res[name] = "ERR %s" % e

            t = threading.Thread(target=call, args=("write.primary",), daemon=True)
            t.start()
            while t.is_alive():
                answer_modals(url, seen)
                time.sleep(0.5)
            say("primary ->", res.get("write.primary"))
            dlg = state(url).get("write", {}).get("flash_dlg") or {}
            say("dialog:", json.dumps({k: dlg.get(k) for k in ("build", "write", "build_path", "can_build")}))
            api(url, "write.flash_set", "write", False)
            api(url, "write.flash_set", "build", True)
            dlg = state(url).get("write", {}).get("flash_dlg") or {}
            build_path = dlg.get("build_path") or ""
            say("build to", build_path)
            if not build_path.lower().startswith(scratch.lower()):
                say("refused: the build path is not in the scratch folder")
                return 2
            t = threading.Thread(target=call, args=("write.flash_start",), daemon=True)
            t.start()
            while t.is_alive():
                answer_modals(url, seen)
                time.sleep(0.5)
            say("flash_start ->", res.get("write.flash_start"))
            t0, was = time.time(), False
            while time.time() - t0 < 1200:
                answer_modals(url, seen)
                running = bool(state(url).get("write", {}).get("running"))
                was = was or running
                if was and not running:
                    break
                time.sleep(2)
            say("write ran %s, done after %d s" % (was, time.time() - t0))
            time.sleep(4)
            answer_modals(url, seen)
            time.sleep(2)
            os.makedirs(os.path.dirname(png), exist_ok=True)
            page.screenshot(path=png)
            say("shot", png)
            rc = 0 if was else 1
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(15)
        except Exception:                                       # noqa: BLE001
            proc.kill()
        for root, _d, files in os.walk(outdir):
            for n in files:
                if n.lower().endswith(".raw"):
                    os.remove(os.path.join(root, n))
                    say("deleted", n)
    return rc


if __name__ == "__main__":
    sys.exit(main())
