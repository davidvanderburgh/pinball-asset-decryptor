r"""PAD-2166 proof shots: the Emulate tab preparing a Spike 3 Godot project's edits.

    python scripts/shot_pad2166.py <app tree> <out dir> <prefix> <card> <project>

Serves <app tree> on scratch settings and presses Start with "apply my edits" ticked, so the real
override set is prepared from <project> (nothing is booted: the set's result is thrown away, which
the tab reports as a cancel, and the rig claim is faked).  Shoots:

* <prefix>_preparing.png - the State line while the Godot game's pictures are encoded;
* <prefix>_cancel_note.png - the next Start's preparation, beside the note the canceled one left.
"""
import sys as _sys
_sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import json
import os
import re
import shutil
import site
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
SETS = %r
from pinball_decryptor.webui import emulate_rig, host
from pinball_decryptor.core import rigslot
from pinball_decryptor.plugins.stern import spike3_write
emulate_rig.spike3_overrides_dir = lambda: SETS        # never the real set cache
rigslot.claim_for_run = lambda *a, **k: 7              # no real rig is claimed
_real = spike3_write.write_overrides
def _set_only(*a, **k):
    _real(*a, **k)
    return None                                        # nothing boots: "canceled"
spike3_write.write_overrides = _set_only
from pinball_decryptor.webui.tabs import emulate as _tab
import subprocess as _sp
# no rig in this session: the card is answered as the Spike 3 card it is, and the Spike 3 rig's
# own check as ready; every other rig command stays refused
emulate_rig.spike3_rig_present = lambda: True
emulate_rig.spike3_check_cmd = lambda: ["pad2166-s3check"]
emulate_rig.parse_s3check = lambda text: (True, "")
_run = _tab.EmulateTab._run
def _run_fake(self, cmd, **kw):
    if cmd == ["pad2166-s3check"]:
        return _sp.CompletedProcess(cmd, 0, b"", b"")
    return _run(self, cmd, **kw)
_tab.EmulateTab._run = _run_fake
def _kick(self):
    path = self._card()
    self._spike3_probed = path
    if path:
        self._post(self._spike3_apply, path, True, "")
_tab.EmulateTab._spike3_kick = _kick
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def _state(page):
    m = re.search(r"(Preparing your edits[^\n]*|Canceling[^\n]*|Not running[^\n]*|Starting[^\n]*)",
                  page.inner_text("body"))
    return m.group(1) if m else "?"


def main():
    tree, out, prefix, card, project = (os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]),
                                        sys.argv[3], os.path.abspath(sys.argv[4]),
                                        os.path.abspath(sys.argv[5]))
    os.makedirs(out, exist_ok=True)
    scratch = os.path.join(out, "_scratch_" + prefix)
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % (tree, os.path.join(scratch, "sets")))
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "emulate_card": card,
                   "manufacturers": {"stern": {"write_assets": project, "extract_output": project,
                                               "extract_input": card}}}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0"}
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1400, "height": 1250})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            api("ui.select_tab", "emulate")
            api("ui.set", "emulate", "card", card)
            time.sleep(8)
            api("ui.set", "emulate", "overrides", True)
            time.sleep(2)
            api("emulate.toggle")
            t0, last, shot = time.monotonic(), None, False
            while time.monotonic() - t0 < 600:
                s = _state(page)
                if s != last:
                    print("%6.1f s  %s" % (time.monotonic() - t0, s), flush=True)
                    last = s
                # the shot: once the pictures are being encoded (new), or well into that step (old)
                if not shot and ("Godot game's pictures: " in s and " of " in s
                                 and not s.endswith(": 0 of 0") or time.monotonic() - t0 > 75):
                    page.screenshot(path=os.path.join(out, "%s_preparing.png" % prefix))
                    print("   shot preparing at %.1f s: %s" % (time.monotonic() - t0, s), flush=True)
                    shot = True
                if s.startswith("Not running") and time.monotonic() - t0 > 5:
                    break
                time.sleep(0.3)
            print("OVR after the first:", page.locator(".emu-ovr").first.inner_text(timeout=3000)[:160])
            api("emulate.toggle")                                    # the next Start
            time.sleep(6)
            print("second Start:", _state(page))
            page.screenshot(path=os.path.join(out, "%s_cancel_note.png" % prefix))
            print("OVR during the second:", page.locator(".emu-ovr").first.inner_text(timeout=3000)[:160])
            browser.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
