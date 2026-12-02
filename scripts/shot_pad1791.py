"""PAD-1791 proof shots: the Network tab with a machine picked, and the Machine health page.

    python scripts/shot_pad1791.py <repo> <out dir> [--prefix after] [--health]

Serves <repo> on a scratch settings folder with one machine, "Godzilla at home".  The machine is not a real one:
``remote_send.connect`` is replaced by a stand-in that answers nothing.  Shoots ``<prefix>_network.png``.

With --health (a build that has the page), the page is opened from the Network tab's card and pointed at the
emulator's game on rig ``--rig N`` (a game must be running there, started with PAD_REC=1); shoots
``<prefix>_machine_health.png`` after the game has played a few seconds (``--wait`` seconds, 15 by default).
Needs Playwright (the user site-packages one), the installed Edge and the card.
"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = r'''
import os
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
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''
ADDRESS = "192.168.1.42"


def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def main():
    repo = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])
    prefix = _arg("--prefix", "after")
    health = "--health" in sys.argv
    card = _arg("--card", r"D:\Pinball\images\Stern\spike2\godzilla_pro-1_16_0_spike2.Release.8G.sdcard.raw")
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1791-")
    project = os.path.join(scratch, "Godzilla Pro")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": "1.16.0"}, f)
    launcher = os.path.join(scratch, "launch1791.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % {"repo": repo, "address": ADDRESS})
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
            {"address": ADDRESS, "host_key": None, "game": "godzilla_pro", "name": "Godzilla at home"}]}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_SHOT_ONLINE": ADDRESS}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 1300})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(3)
            if "--machines" in sys.argv:
                # My machines, with this machine's remote access panel open
                print("machines:", webui_shot.api(url, "shellx.machines_open"), flush=True)
                time.sleep(3)
                print("remote:", webui_shot.api(url, "shellx.machines_remote", ADDRESS, True), flush=True)
                time.sleep(4)
                page.evaluate("() => { const e = document.querySelector('.mach-remote-col:last-child')"
                              " || document.querySelector('.mach-remote-col'); if (e) e.scrollIntoView({block: 'center'}); }")
                time.sleep(1)
                path = os.path.join(out, "%s_my_machines.png" % prefix)
                page.screenshot(path=path)
                print("saved", path, flush=True)
                if page.locator("button.mach-health-open").count():
                    page.locator("button.mach-health-open").first.click()
                    page.wait_for_selector(".mh-wrap", timeout=15000)
                    print("the button opened:", page.locator(".mh-wrap h2").inner_text(), flush=True)
                print("page errors:", errors, flush=True)
                browser.close()
                return
            print("network:", webui_shot.api(url, "shellx.machines_go_network", ADDRESS), flush=True)
            time.sleep(4)
            # the remote-access cards' column, where Machine screen and (in a build with it) Machine health are
            page.get_by_text("Machine screen", exact=True).first.scroll_into_view_if_needed()
            page.evaluate("() => { const h = [...document.querySelectorAll('.net-page *')].find("
                          "e => e.textContent.trim() === 'Machine screen'); if (h) h.scrollIntoView({block: 'start'}); }")
            time.sleep(1)
            path = os.path.join(out, "%s_network.png" % prefix)
            page.screenshot(path=path)
            print("saved", path, flush=True)
            if health:
                page.locator("button.net-health-open").first.click()
                time.sleep(2)
                print("rig:", webui_shot.api(url, "network.open_health", "rig:%s" % _arg("--rig", "3")), flush=True)
                time.sleep(float(_arg("--wait", "15")))
                page.set_viewport_size({"width": 1500, "height": 2000})
                time.sleep(2)
                path = os.path.join(out, "%s_machine_health.png" % prefix)
                page.screenshot(path=path)
                print("saved", path, flush=True)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
