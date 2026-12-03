"""PAD-1861 proof shot: the Service menu tab's map when the app's settings outnumber the room the pages under Special
Settings have.

    python scripts/shot_pad1861.py <repo> <out_dir> <before|after>

Godzilla LE 1.16 has room for all 24 of the app's settings, so the shot server is started with a hook
(sitecustomize) that gives the game one free page and no added ones (room for 3 settings on the pages), and every
setting the tab can switch on is switched on. Writes <out_dir>/<kind>_service_menu.png. Playwright + Edge.
"""
import json
import os
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad232 as S  # noqa: E402
import webui_shot  # noqa: E402

CARD = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"
HOOK = '''import sys
sys.path.insert(0, %r)
from pinball_decryptor.plugins.stern import menu_settings as MS
_free = MS.free_pages
MS.free_pages = lambda *a, **k: _free(*a, **k)[:1]
MS.MAX_NEW_PAGES = 0
'''


def main():
    repo, out_dir, kind = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1861-")
    project = os.path.join(scratch, "Godzilla LE project")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.16.0"}, f)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"handicap": {"on": True}, "coop_play": {"on": True}}, f)
    hook = os.path.join(scratch, "hook")
    os.makedirs(hook)
    with open(os.path.join(hook, "sitecustomize.py"), "w", encoding="utf-8") as f:
        f.write(HOOK % repo)
    real = os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json")
    with open(real, encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher = os.path.join(scratch, "launch232.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(S.LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes,
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                        extra_env={"PYTHONPATH": hook + os.pathsep + site.getusersitepackages()})
    try:
        def shots(page):
            webui_shot.api(url, "ui.select_tab", "svcmenu")

            def menu():
                end = time.time() + 180
                s = {}
                while time.time() < end:
                    s = webui_shot.state(url).get("svcmenu") or {}
                    if s.get("menu") and not s.get("busy"):
                        break
                    time.sleep(1)
                return s
            s = menu()
            for x in s.get("settings") or []:
                if x.get("can") and not x.get("on"):
                    try:
                        webui_shot.api(url, "svcmenu.set_row", x["key"], True)
                    except Exception as e:      # noqa: BLE001 - a setting its tab cannot switch on is left off
                        print("skip", x["key"], e, flush=True)
            end = time.time() + 240             # until the tab has planned every setting switched on
            while time.time() < end:
                s = menu()
                m = s.get("menu") or {}
                on = [x["key"] for x in s.get("settings") or [] if x.get("on")]
                if set(on) <= set(m.get("wanted") or ()):
                    break
                time.sleep(2)
            print("on:", len([x for x in s.get("settings") or [] if x.get("on")]), "sub_room:", m.get("sub_room"),
                  "refused:", len(m.get("refused") or {}), flush=True)
            time.sleep(3)
            out = os.path.join(out_dir, "%s_service_menu.png" % kind)
            page.screenshot(path=out, full_page=True)
            print("shot", out, flush=True)
        S._shoot(url, shots, height=1400)
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
