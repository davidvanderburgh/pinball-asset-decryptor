"""PAD-1827 shot: My machines, Machine care, Save the logs pressed while a game is being played on the machine.

    python scripts/shot_pad1827.py <repo> <out.png>

Serves <repo> on a scratch settings folder with one machine in My machines (shot_pad1790.py's set-up). The machine
is a stand-in: the trace check answers a game that started 3 minutes ago, everything else nothing. Save the logs is
pressed (its file dialog answered with a scratch path) and the panel shot 4 s later: after, it waits for the game
with Grab now; before (main), it has grabbed at once.

Needs Playwright (the user site-packages one), the installed Edge and the card in D:\\Pinball\\images\\Stern\\spike2.
"""
import json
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
        import time
        if 'ms game [0-9]+ (start|over)' in script:
            now = int(time.time())
            return 0, ('[trace] 5000 ms game 12 start at %%d - godzilla_le 1.16.0, switches 1..120\n'
                       'now %%d up 7200.5\n' %% (now - 185, now))
        return 0, ''

    def raw(self, command):
        return b'log text\n'

    def close(self):
        pass


remote_send.connect = lambda address, log=None: StandIn()
try:
    from pinball_decryptor.core import machine_history
    machine_history.root = lambda: %(store)r
    machine_history.id_for_address = lambda address: %(mid)r
except ImportError:
    pass
from pinball_decryptor.webui import window as _w
_w.%(cls)s.ask_save = lambda self, *a, **k: %(zip)r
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
    mid = _arg("--mid", "id-pad1827")
    card = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"
    scratch = tempfile.mkdtemp(prefix="pad1827-")
    store = os.path.join(scratch, "machine_history")
    if _arg("--store", ""):
        shutil.copytree(os.path.join(_arg("--store", ""), mid), os.path.join(store, mid))
    project = os.path.join(scratch, "Godzilla LE")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": "1.16.0"}, f)
    launcher = os.path.join(scratch, "launch1827.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % {"repo": repo, "address": ADDRESS, "store": store, "mid": mid, "cls": "WebWindow", "zip": os.path.join(scratch, "logs.zip")})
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
    print("repo", repo, flush=True)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(3)
            btn = page.locator("button.sx-mach-open")
            if btn.count():
                btn.first.click()
            time.sleep(2)
            print("add:", webui_shot.api(url, "shellx.machines_add", card, "Godzilla at home"), flush=True)
            time.sleep(4)
            print("remote:", webui_shot.api(url, "shellx.machines_remote", ADDRESS, True), flush=True)
            time.sleep(4)
            print("grab:", webui_shot.api(url, "network.grab_logs"), flush=True)
            time.sleep(4)
            net = webui_shot.state(url).get("network") or {}
            print("care:", {k: v for k, v in net.items() if k.startswith("care_") and k != "care_status"}, flush=True)
            # the whole Machine care column, however tall
            page.set_viewport_size({"width": 1500, "height": 1500})
            time.sleep(1.5)
            page.screenshot(path=out)
            print("saved", out, "page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
