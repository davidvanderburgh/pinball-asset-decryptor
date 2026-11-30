"""PAD-1721 proof shot (adapted from shot_pad1498.py): what the Multi-boot tab does when
Build & verify is refused because the images are not the same game code version.

    python scripts/shot_pad1721.py <out-dir> <name> <card image>

The tab gets <card image> twice and an output path in a scratch folder.  The build's tool run
is stubbed: it ends the way mkmulticard's `build` ends on papabong's pair (King Kong LE 1.01.0
stock + a mod on 1.00.0 whose game ELF record reads 0.01), with the refusal text made by THIS
checkout's own pick_version/check_versions - so the before shot carries the old '0.01.0' and the
after shot the corrected reading.  Before PAD-1721 the tab printed the refusal and stopped;
after, it asks whether to build anyway.
"""

import json
import os
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402

HOST = r'''
import sys, threading, collections
sys.path.insert(0, %(repo)r)
sys.path.insert(0, %(repo)r + "/tools/spike2_emu")
from pinball_decryptor.webui import multiboot_panel as mp
from pinball_decryptor.webui import host
import mkmulticard as mk
def log(*a):
    open(%(dbg)r, 'a', encoding='utf-8').write(' '.join(map(str, a)) + chr(10))

def refusal():
    ident = lambda ma, mi: {"version": "%%d.%%02d" %% (ma, mi), "raw": (ma << 8) | mi,
                            "name": "KING KONG LE", "date": None}
    recs = []
    for i, (dev, sidx, elf) in enumerate((("/dev/mmcblk0p2", "1.01.0", ident(1, 1)),
                                          ("/dev/mmcblk0p7", "1.00.0", ident(0, 1)))):
        v, src, notes = mk.pick_version(sidx, None, elf)
        recs.append(collections.OrderedDict([("index", i), ("device", dev),
            ("title", "king_kong_le"), ("version", v), ("version_source", src),
            ("node_fw", ["a-1_42_0.hex"]), ("node_fw_version", "1.42.0"),
            ("node_fw_digest", "x"), ("notes", notes)]))
    try:
        mk.check_versions(recs)
    except mk.Refused as e:
        return "[card] error: " + str(e)
    return ""

_orig = mp.WebMultibootPanel.on_shown
def on_shown(self, *a, **k):
    r = _orig(self, *a, **k)
    if not getattr(self, "_pad1721_done", False):
        self._pad1721_done = True
        def go():
            self._maybe_plan = lambda *a, **k: None
            self.add_image(%(card)r)
            self.add_image(%(card)r)
            self._out_var.set(%(out)r)
            text = refusal()
            log("refusal:", text)
            calls = []
            def fake_run(cmds, on_step=None, on_done=None, **k):
                calls.append([c[0] for c in cmds])
                argv = " ".join(str(x) for c in cmds for x in (c[1] if isinstance(c[1], (list, tuple)) else [c[1]]))
                log("run", len(calls), "allow flag:", "--allow-version-mismatch" in argv)
                if len(calls) == 1:
                    on_done(2, "build", {"build": text + "\nbuild: exit 2"})
                else:
                    on_done(0, None, {})
                return True
            self._run_commands = fake_run
            self._build_card()
            log("build_card returned; runs:", len(calls))
        def safe():
            try:
                go()
            except BaseException:
                import traceback; log(traceback.format_exc())
        threading.Timer(2.0, safe).start()
    return r
mp.WebMultibootPanel.on_shown = on_shown
sys.exit(host.main(sys.argv[1:]))
'''


def shoot(out_dir, name, card, wait):
    scratch = tempfile.mkdtemp(prefix="pad1721-")
    project = os.path.join(scratch, "Kong multi")
    os.makedirs(os.path.join(project, "multi"))
    sys.path.insert(0, REPO)
    from pinball_decryptor.core import project_file
    project_file._write_maybe_hidden(project_file.anchor_path(project), {"manufacturer": "stern"})
    dbg = os.path.join(out_dir, "%s.rig.log" % name)
    if os.path.exists(dbg):
        os.remove(dbg)
    host = os.path.join(scratch, "host.py")
    with open(host, "w", encoding="utf-8") as f:
        f.write(HOST % {"repo": REPO, "card": card, "dbg": dbg,
                        "out": os.path.join(project, "multi", "kong_multi.raw")})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"write_assets": project, "extract_output": project}}}, f)
    import site
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, host],
        extra_env={"PAD_UI_NO_RIG": "0", "PYTHONPATH": site.getusersitepackages(),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "multiboot")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(wait)
            out = os.path.join(out_dir, "%s.png" % name)
            page.screenshot(path=out)
            print("shot", out, flush=True)
            browser.close()
    finally:
        proc.terminate()


def main():
    out_dir, name, card = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    shoot(out_dir, name, card, float(os.environ.get("PAD1721_WAIT", "25")))


if __name__ == "__main__":
    main()
