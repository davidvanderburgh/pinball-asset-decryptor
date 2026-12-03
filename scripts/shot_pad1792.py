r"""PAD-1792 proof shots: a recorded machine game opened as a timeline.

    python scripts/shot_pad1792.py <repo> <out.png> <view> --store <PC history store> [--zip <logs.zip>]

<view> is one of:
  history   My machines, Machine care's Game history (an Open button on each game after the change)
  timeline  the rig game opened from the history on its VIDEO SCOOP start, zoomed out to the ball's drain
  zip       the timeline of a logs zip from another PC (``--zip``)
  mode      the mode maker's page of a mode called VIDEO SCOOP, with the recorded games it ran in

Serves <repo> on a scratch settings folder with one machine in My machines.  The machine is not a real one:
``remote_send.connect`` is a stand-in that answers every question with nothing.  The PC's copy of the history is a
COPY of <store>/<mid> (``--mid``, default id-pad1792rig), the folder the rig proof (scripts/proof_pad1792_rig.py)
filled from the emulator.

Needs Playwright (the user site-packages one), the installed Edge and the card in D:\Pinball\images\Stern\spike2.
"""
import json
import re
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %(repo)r)
from pinball_decryptor.core import remote_send


class StandIn:
    host, sftp = %(address)r, None

    def sh(self, script, timeout=60, check=True):
        return 0, ''

    def close(self):
        pass


remote_send.connect = lambda address, log=None: StandIn()
try:
    from pinball_decryptor.core import machine_history
    machine_history.root = lambda: %(store)r
    machine_history.id_for_address = lambda address: %(mid)r
except ImportError:
    pass
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''
ADDRESS = "192.168.1.42"
GAME_FILE = "1796250201-001.part"


def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def _wheel(page, sel, fx, notches):
    box = page.locator(sel).first.bounding_box(timeout=5000)
    page.mouse.move(box["x"] + box["width"] * fx, box["y"] + 40)
    for _ in range(notches):
        page.mouse.wheel(0, 120)
        time.sleep(0.15)


def main():
    repo = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])
    view = sys.argv[3]
    mid = _arg("--mid", "id-pad1792rig")
    card = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"
    scratch = tempfile.mkdtemp(prefix="pad1792-")
    store = os.path.join(scratch, "machine_history")
    shutil.copytree(os.path.join(_arg("--store", ""), mid), os.path.join(store, mid))
    project = os.path.join(scratch, "Godzilla LE")
    os.makedirs(os.path.join(project, "modes"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": "1.16.0"}, f)
    launcher = os.path.join(scratch, "launch1792.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % {"repo": repo, "address": ADDRESS, "store": store, "mid": mid})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {
                       "extract_input": card, "write_original": card,
                       "extract_output": project, "write_assets": project,
                       "write_output": scratch}}}, f)
    net = os.path.join(scratch, "cfg", "pinball_decryptor", "remote_access")
    os.makedirs(net, exist_ok=True)
    with open(os.path.join(net, "machines.json"), "w", encoding="utf-8") as f:
        json.dump({"current": ADDRESS, "machines": [
            {"address": ADDRESS, "host_key": None, "game": "godzilla_le", "name": "Godzilla at home"}]}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_SHOT_ONLINE": ADDRESS}
    print("repo", repo, "view", view, flush=True)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            page = browser.new_page(viewport={"width": 1500, "height": 1000})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(3)
            if view == "mode":
                webui_shot.api(url, "ui.select_tab", "modes")
                time.sleep(4)
                print("new mode:", webui_shot.api(url, "modes.new"), flush=True)
                time.sleep(4)
                box = page.locator("#m-name input, input#m-name").first
                box.fill("VIDEO SCOOP")
                box.press("Tab")
                time.sleep(4)
                sec = page.get_by_text("Recorded games", exact=False)
                if sec.count():
                    sec.first.scroll_into_view_if_needed()
                    time.sleep(1)
                else:
                    page.mouse.move(900, 600)
                    page.mouse.wheel(0, 20000)
                    time.sleep(1)
            else:
                btn = page.locator("button.sx-mach-open")
                if btn.count():
                    btn.first.click()
                time.sleep(2)
                print("add:", webui_shot.api(url, "shellx.machines_add", card, "Godzilla at home"), flush=True)
                time.sleep(4)
                print("remote:", webui_shot.api(url, "shellx.machines_remote", ADDRESS, True), flush=True)
                time.sleep(4)
                if view == "history":
                    page.set_viewport_size({"width": 1500, "height": 1500})
                elif view in ("timeline", "zip", "replay"):
                    print("network:", webui_shot.api(url, "shellx.machines_go_network", ADDRESS), flush=True)
                    time.sleep(3)
                if view == "replay":                         # the timeline's Replay button: the Emulate tab's replay
                    webui_shot.api(url, "network.timeline_open", mid, GAME_FILE)
                    time.sleep(4)
                    page.get_by_role("button", name="Replay this on the emulator").click()
                    time.sleep(8)
                    mr = (webui_shot.state(url).get("emulate") or {}).get("mreplay") or {}
                    print("replay:", {k: v for k, v in mr.items() if not isinstance(v, (list, dict))},
                          [g.get("label") if isinstance(g, dict) else g for g in mr.get("games") or []][:6],
                          flush=True)
                if view == "timeline":
                    print("open:", webui_shot.api(url, "network.timeline_open", mid, GAME_FILE, "VIDEO SCOOP"),
                          flush=True)
                    time.sleep(4)
                    tl = (webui_shot.state(url).get("network") or {}).get("tl") or {}
                    print("tl:", {k: v for k, v in tl.items() if k != "page"}, bool(tl.get("page")), flush=True)
                    want = float(_arg("--span", "140"))         # from the mode's start out to the ball's drain
                    for _ in range(20):
                        shown = page.get_by_text(re.compile(r"shown\. Drag")).first.inner_text()
                        m = re.match(r"([\d.]+) (s|min)", shown)
                        if not m or float(m.group(1)) * (60 if m.group(2) == "min" else 1) >= want:
                            break
                        page.get_by_role("button", name="Zoom out").click()
                        time.sleep(0.6)
                    print("span:", shown, flush=True)
                    for lane in ("tl-k-mark", "tl-k-mode"):        # the game's marks and our modes, a row each
                        head = page.locator(".tl-head.%s button" % lane)
                        if head.count():
                            head.first.click()
                            time.sleep(0.5)
                elif view == "zip":
                    print("zip:", webui_shot.api(url, "network.timeline_open_zip", _arg("--zip", "")), flush=True)
                    time.sleep(4)
                    tl = (webui_shot.state(url).get("network") or {}).get("tl") or {}
                    print("games:", [g.get("label") for g in tl.get("games") or []], flush=True)
                time.sleep(2)
            page.screenshot(path=out)
            print("saved", out, "page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(20)
        except Exception:                               # noqa: BLE001
            proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
