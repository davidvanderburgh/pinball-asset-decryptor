r"""PAD-1753 proof shots: Settings > Manage disk space, at the size the app really runs at.

    python scripts/shot_pad1753_disk.py <app tree> <out_dir> <prefix>

<app tree> is a checkout or a `git archive` export (main for "before", the ticket branch for "after").  WSL is
stood in with David's numbers (C: nearly full, the app's Linux 140 GB) and the list he filed the ticket with:
44 emulator items, the largest group Pinball Brothers (16).  Nothing runs in WSL.  The page is 1300x820, a
normal app window: an extra-tall page hides the fault, which is every section of the window being squeezed.

The WSL disks tab's "what is inside the app's Linux" list is stood in too (the 120 GB in use, sorted the way
core/wsl_inside sorts David's real disk: unpacked games, leftovers, working files, saved data, the Linux).

Writes <prefix>disk_inside.png (the WSL disks tab), <prefix>disk_space.png (the window as it opens), <prefix>disk_list.png (the list of leftovers, one group
picked) and <prefix>disk_wsl.png (reclaim / resize / move / card images).
"""

import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = r'''
import sys, tempfile
sys.path.insert(0, %(tree)r)
tempfile.tempdir = %(temp)r
GB = 1024 ** 3
MB = 1024 ** 2
from pinball_decryptor.core import host_temp, wsl_disk
host_temp.usage = lambda: {"total": 1846 * GB, "used": 1790 * GB, "free": 56 * GB, "pct": 97, "drive": "C:"}
host_temp.scan = lambda: [
    {"path": r"C:\T\pad_stern_x1", "size": 3 * GB + 200 * MB, "in_use": False, "manufacturer": "Stern",
     "detail": "Stern extract staging (pad_stern_x1)"},
    {"path": r"C:\T\pad_ffmpeg_7", "size": 412 * MB, "in_use": False, "manufacturer": "Shared",
     "detail": "ffmpeg scratch (pad_ffmpeg_7)"}]
wsl_disk.available = lambda: (True, "")
wsl_disk.is_running = lambda: True
wsl_disk.usage = lambda: {"total": 196 * GB, "used": 120 * GB, "free": 67 * GB, "pct": 61}
wsl_disk.scan_staging = lambda: [
    {"path": "/tmp/jjp_extract_81", "size": 6 * GB + 300 * MB, "manufacturer": "Jersey Jack",
     "detail": "Extract staging (jjp_extract_81)"}]


def _rigs():
    out = []
    def add(mfr, n, top, what="game"):
        for i in range(n):
            size = int(top * GB * (0.92 ** i))
            name = "%%s title %%d" %% (mfr.split()[0], i + 1)
            out.append({"path": "/home/pad/.pad-%%s/%%d" %% (mfr.split()[0].lower(), i),
                        "size": size, "manufacturer": mfr, "kind": what,
                        "detail": ("%%s: unpacked game" %% name) if i else "%%s: unpacked game" %% name,
                        "live": mfr == "Stern" and i == 0})
    add("Pinball Brothers", 16, 3.4)
    add("Jersey Jack", 9, 3.6)
    add("Stern", 8, 2.2)
    add("Spooky", 5, 1.5)
    add("American Pinball", 4, 1.1)
    out.append({"path": "/home/pad/.pad-venv", "size": 1 * GB + 100 * MB, "manufacturer": "Shared",
                "kind": "python", "detail": "The emulators' own Python", "live": False})
    out.append({"path": "/home/pad/.pad-venv2", "size": 700 * MB, "manufacturer": "Shared",
                "kind": "python", "detail": "Last runs' logs", "live": False})
    return out


wsl_disk.scan_rigs = _rigs
wsl_disk.vhdx_info = lambda: {"distro": "PAD-Runtime", "path": r"C:\x\ext4.vhdx", "size": 140 * GB,
                              "reclaimable": 20 * GB}
DISKS = [("distro", "PAD-Runtime", 140, 120), ("data", "", 94, 68), ("cards", "", 354, 246)]
wsl_disk.disks_info = lambda: [{"kind": k, "name": n, "drive": "C:", "size": s * GB, "used": u * GB,
                                "back": (s - u) * GB} for k, n, s, u in DISKS]
try:
    from pinball_decryptor.core import wsl_inside
except ImportError:                 # a tree from before the list existed
    wsl_inside = None
if wsl_inside:
    SIZES = {}

    def put(path, size):
        SIZES[path] = SIZES.get(path, 0) + size
        while path != "/":
            path = path.rsplit("/", 1)[0] or "/"
            SIZES[path] = SIZES.get(path, 0) + size

    for name, gb in (("bj", 5.0), ("scooby", 4.3), ("um", 3.5), ("ed", 1.9), ("h78", 1.8)):
        put("/var/tmp/pad_spooky/nv1/" + name, int(gb * GB))
    put("/var/tmp/pad_cgc/nv0", 38 * MB)
    put("/home/pad/padslots/2/override", 2 * GB)
    put("/home/pad/padslots/2/upper", 182 * MB)
    put("/home/pad/padslots/1/upper", 51 * MB)
    put("/home/pad/padslots/2/rigjob.godzilla_le-1_06_0", 429 * MB)
    put("/home/pad/padslots/2/rigjob.tmnt_le-1_55_0", 391 * MB)
    put("/home/pad/padslots/3/runs", 96 * MB)
    put("/home/pad/padslots/2/work", 4096)
    put("/home/pad/spike2root", 352 * MB)
    put("/home/pad/emusrc", 210 * MB)
    put("/var/tmp/spkselect_build", 64 * MB)
    put("/var/tmp/hasplmd_x86_64", 12 * MB)
    put("/root/.cache", 310 * MB)
    put("/tmp/qroot.img", 2 * GB + 300 * MB)
    for i in range(140):
        put("/tmp/tmp%%04d.log" %% i, 180 * 1024)
    put("/usr", 1 * GB + 200 * MB)
    put("/var/lib", 190 * MB)
    put("/opt", 120 * MB)
    put("/etc", 3 * MB)
    known = sum(e["size"] for e in _rigs()) + sum(e["size"] for e in wsl_disk.scan_staging())
    put("/tmp/dpsim2", 120 * GB - known - SIZES["/"] - 150 * MB)
    SIZES["/"] = 120 * GB
    wsl_inside.own = lambda: True
    wsl_inside.scan = lambda: {"sizes": dict(SIZES), "busy": ["/tmp/qroot.img"], "own": True}
from pinball_decryptor.core import disk_giveback
disk_giveback.low_drives = lambda disk_list=None: []
from pinball_decryptor.core import wsl_place
wsl_place.items = lambda: [
    {"key": "distro", "distro": "PAD-Runtime", "label": "the app's Linux (PAD-Runtime)",
     "path": r"C:\Users\david\AppData\Local\PinballAssetDecryptor\runtime\ext4.vhdx", "size": 140 * GB,
     "pinned": ""},
    {"key": "data", "label": "the emulators' data disk",
     "path": r"C:\Users\david\AppData\Local\PinballAssetDecryptor\paddata.vhdx", "size": 94 * GB, "pinned": ""},
    {"key": "cards", "label": "the Spike 2 card store",
     "path": r"C:\Users\david\AppData\Local\PinballAssetDecryptor\padcards.vhdx", "size": 354 * GB,
     "pinned": ""}]
from pinball_decryptor.webui import shellx_disk, emu_cache
shellx_disk._probes_allowed = lambda: True
CARDS = ["godzilla_le-1_06_0", "jurassic_park_le-1_15_0", "foo_fighters_le-1_02_0", "venom_le-1_03_0",
         "tmnt_le-1_55_0"]
emu_cache.scan_emu_cache = lambda: (
    [{"path": c, "size": int((7.4 - i * 0.6) * GB), "manufacturer": "Stern",
      "detail": c + "   last booted 2026-11-%%02d" %% (28 - i * 3)} for i, c in enumerate(CARDS)],
    {"total": 354 * GB, "used": 246 * GB, "free": 108 * GB, "pct": 69})
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def main():
    tree, out_dir, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    scratch = os.path.join(r"C:\tmp\PAD-1753", "shot_" + prefix.strip("_"))
    shutil.rmtree(scratch, ignore_errors=True)
    temp = os.path.join(scratch, "Temp")
    os.makedirs(temp)
    launcher = os.path.join(scratch, "launch1753.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % {"tree": tree, "temp": temp})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern"}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "", "PAD_UI_NO_PREREQS": "",
           "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PAD_SPACE_STATE": os.path.join(scratch, "keeper.json")}
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    print("tree", tree)

    def shot(page, name):
        path = os.path.join(out_dir, prefix + name + ".png")
        page.screenshot(path=path)
        print("shot", path)

    def shot_to(page, path):
        page.screenshot(path=path)
        print("shot", path)

    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1300, "height": 820})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(1)
            webui_shot.api(url, "ui.settings_action", "disk_space")
            for _ in range(60):
                d = (webui_shot.state(url).get("shellx") or {}).get("disk") or {}
                if d and not d.get("busy") and d.get("status"):
                    break
                time.sleep(0.5)
            time.sleep(1.5)
            shot(page, "disk_space")
            tabs = page.locator(".sx-disk-tabs button")
            new = bool(tabs.count())
            checks = []

            def check(name, ok, got=""):
                checks.append(bool(ok))
                print("PASS" if ok else "FAIL", name, got)

            def clean_btn():
                return page.locator(".sx-list-ft button", has_text="Clean selected")
            # the tiles are the tabs (one per place); the window opens on the Linux
            tiles = bool(page.locator(".sx-tab.sx-meter").count())
            if tiles:
                on = page.evaluate("document.querySelector('.sx-tab.on').id")
                check("the window opens on the app's Linux", on == "sx-disk-tab-wsl", on)
                check("three tiles, each a tab", page.locator(".sx-tab.sx-meter[role=tab]").count() == 3
                      and not page.locator(".sx-meters").count())
                tile = page.locator("#sx-disk-tab-wsl").inner_text()
                check("the Linux tile says what can go back to Windows", "can go back" in tile, tile.replace("\n", " | "))
                page.locator("#sx-disk-tab-clean").click()
                time.sleep(0.5)
                names = [t.strip() for t in page.locator(".sx-tree-row.lv0").all_inner_texts()]
                check("the Windows tile's folder holds only Windows leftovers",
                      len(names) == 1 and "Windows" in names[0], str(names))
            if new:
                # the fault itself: on a normal-height window the list was 90 px
                h = page.evaluate("document.querySelector('.sx-tree').getBoundingClientRect().height")
                check("the list has real room at 820 px tall", h >= 200, "%d px" % h)
                n = page.locator(".sx-tree-row").count()
                check("the long list opens folded to its groups", (1 if tiles else 4) <= n <= 20, "%d rows" % n)
                fits = page.evaluate("(() => { const b = document.querySelector('.modal.sx-disk > .bd');"
                                     " return b.scrollHeight <= b.clientHeight + 1; })()")
                check("the window's body does not scroll", fits)
                check("nothing ticked: Clean selected is off", clean_btn().is_disabled())
            # the list of leftovers, one manufacturer picked
            if tabs.count():
                page.locator("#sx-disk-tab-clean").click()
            page.locator(".sx-tree").scroll_into_view_if_needed()
            row = page.locator(".sx-tree-row.lv1").first
            if page.locator(".sx-tree-row.lv1 input[type=checkbox]").count():
                page.locator(".sx-tree-row.lv1 input[type=checkbox]").first.click()
            else:
                row.click()
            time.sleep(0.5)
            if new:
                check("ticking a group turns Clean selected on", clean_btn().is_enabled())
                picked = page.locator(".sx-picked").inner_text()
                check("the ticked total is shown", "ticked" in picked, picked)
            shot(page, "disk_list")
            if new and not tiles:
                # a running emulator's files: shown, marked, not tickable
                stern = page.locator(".sx-tree-row.lv1", has_text="Stern").first
                if not page.locator(".sx-tree-row.live").count():
                    stern.click()
                    time.sleep(0.3)
                live = page.locator(".sx-tree-row.live")
                check("the in-use item is marked", live.count() == 1 and "in use" in live.first.inner_text())
                check("the in-use item cannot be ticked",
                      live.first.locator("input[type=checkbox]").is_disabled())
                shot_to(page, os.path.join(scratch, "open_group.png"))
                # the header box takes everything but that one
                page.locator(".sx-tree-hd input[type=checkbox]").click()
                time.sleep(0.3)
                picked = page.locator(".sx-picked").inner_text()
                check("Everything ticks all but the in-use item", picked.startswith("51 "), picked)
                page.locator(".sx-tree-hd input[type=checkbox]").click()
                time.sleep(0.3)
                check("and unticks them again", clean_btn().is_disabled())
            # reclaim / resize / move, and the card images
            if tabs.count():
                page.locator("#sx-disk-tab-wsl").click()
            else:
                page.evaluate("document.querySelector('.modal .bd').scrollTop = 1e6")
            time.sleep(0.5)
            shot(page, "disk_wsl")
            shot(page, "disk_inside")
            inside = bool(page.locator(".sx-inside").count())
            if inside:
                tree = page.locator(".sx-inside .sx-tree")

                def remove_btn():
                    return page.locator(".sx-inside .sx-list-ft button", has_text="Remove ticked")
                tops = tree.locator(".sx-tree-row.lv0")
                check("the inside list has its five kinds", tops.count() == 5, "%d" % tops.count())
                total = page.evaluate(
                    "(() => { const g = (t) => { const m = /([\\d.]+) (GiB|MiB)/.exec(t);"
                    " return m ? parseFloat(m[1]) * (m[2] === 'GiB' ? 1 : 1 / 1024) : 0; };"
                    " return [...document.querySelectorAll('.sx-inside .sx-tree-row.lv0 .sx-ts')]"
                    ".reduce((n, e) => n + g(e.textContent), 0); })()")
                check("and they add up to what is in use (120 GiB)", abs(total - 120) < 0.2, "%.2f" % total)
                h = page.evaluate("document.querySelector('.sx-inside .sx-tree').getBoundingClientRect().height")
                check("the inside list has real room", h >= 170, "%d px" % h)
                seen = page.evaluate(
                    "(() => { const f = document.querySelector('.sx-folder').getBoundingClientRect();"
                    " return [...document.querySelectorAll('.sx-inside .sx-list-ft button, .sx-jobs button')]"
                    ".every((b) => b.getBoundingClientRect().bottom <= f.bottom + 1); })()")
                check("every button of the tab is in view without scrolling", seen)
                check("nothing ticked: Remove ticked is off", remove_btn().is_disabled())
                linux = tops.filter(has_text="Linux and the app's tools")
                check("the Linux itself is listed, with no tick box",
                      linux.count() == 1 and not linux.locator("input").count())
                linux.click()
                time.sleep(0.3)
                check("and opens to what it holds", tree.locator(".sx-tree-row.kept").count() >= 3)
                shot_to(page, os.path.join(scratch, "inside_linux.png"))
                linux.click()
                saved = tops.filter(has_text="Settings, high scores and saves")
                check("saved data cannot be ticked as a group", not saved.locator("input").count())
                tree.locator(".sx-tree-hd input[type=checkbox]").click()
                time.sleep(0.3)
                picked = page.locator(".sx-inside .sx-picked").inner_text()
                check("Everything leaves saved data and what is in use alone", picked.startswith("51 "), picked)
                tree.locator(".sx-tree-hd input[type=checkbox]").click()
                grp = tree.locator(".sx-tree-row.lv1", has_text="Spooky").last
                grp.scroll_into_view_if_needed()
                grp.click()
                time.sleep(0.3)
                one = tree.locator(".sx-tree-row.lv2", has_text="scooby")
                check("a saved item says it is not made again", "not made again" in one.inner_text())
                one.locator("input[type=checkbox]").click()
                time.sleep(0.3)
                check("and can be ticked by itself", remove_btn().is_enabled())
                shot_to(page, os.path.join(scratch, "inside_saved.png"))
                before = page.locator(".modal").count()
                remove_btn().click()
                time.sleep(0.8)
                text = page.locator(".modal").last.inner_text()
                check("Remove ticked asks, and says saved data is not made again",
                      page.locator(".modal").count() == before + 1 and "NOT made again" in text)
                shot_to(page, os.path.join(scratch, "inside_confirm.png"))
                page.keyboard.press("Escape")
                time.sleep(0.5)
                page.locator(".sx-inside button", has_text="Shrink to smallest").click()
                time.sleep(0.8)
                text = page.locator(".modal").last.inner_text()
                check("Shrink to smallest says what goes and what stays",
                      page.locator(".modal").count() == before + 1 and "working files: 51" in text
                      and "Keeps your settings" in text, text[:90])
                shot_to(page, os.path.join(scratch, "inside_shrink.png"))
                page.keyboard.press("Escape")
                time.sleep(0.5)
            if new:
                check("the WSL tab lists the virtual disks", page.locator(".sx-disks-row").count() == 3)
                jobs = page.locator(".sx-jobs .sx-job" if inside else ".sx-act").count()
                check("and its three jobs", jobs == 3, "%d" % jobs)
                box = page.evaluate("(() => { const f = document.querySelector('.sx-folder').getBoundingClientRect(),"
                                    " b = document.querySelector('.modal.sx-disk > .bd').getBoundingClientRect(),"
                                    " t = document.querySelector('.sx-tab.on').getBoundingClientRect();"
                                    " return [f.bottom <= b.bottom + 1, Math.abs(t.bottom - f.top) <= 1.5]; })()")
                check("the folder stays inside the window", box[0])
                check("the open tab sits on its folder", box[1])
                page.locator(".sx-tab.on").focus()
                page.keyboard.press("ArrowRight")
                time.sleep(0.3)
                check("Right arrow walks the tabs",
                      page.evaluate("document.querySelector('.sx-tab.on').id") == "sx-disk-tab-clean" if tiles
                      else page.locator(".sx-tab.on").inner_text().strip() == "Card images")
                page.keyboard.press("ArrowLeft")
                time.sleep(0.3)
                page.locator("#sx-disk-tab-cards").click()
                time.sleep(0.5)
                check("the card images tab", page.locator(".modal.sx-disk").inner_text().count("card") > 0)
                shot_to(page, os.path.join(scratch, "cards.png"))
                # Clean selected still ends at the app's own confirm
                page.locator("#sx-disk-tab-clean").click()
                if clean_btn().is_disabled():
                    page.locator(".sx-tree-row.lv1 input[type=checkbox]").first.click()
                before = page.locator(".modal").count()
                clean_btn().click()
                time.sleep(0.8)
                check("Clean selected asks before deleting", page.locator(".modal").count() == before + 1)
                shot_to(page, os.path.join(scratch, "confirm.png"))
                page.keyboard.press("Escape")
                time.sleep(0.5)
                # a small window: everything still reachable
                page.set_viewport_size({"width": 1000, "height": 620})
                time.sleep(0.6)
                h = page.evaluate("document.querySelector('.sx-tree').getBoundingClientRect().height")
                check("the list keeps its room on a 620 px window", h >= 190, "%d px" % h)
                shot_to(page, os.path.join(scratch, "small.png"))
                page.set_viewport_size({"width": 640, "height": 820})
                time.sleep(0.6)
                wide = page.evaluate("(() => { const m = document.querySelector('.modal.sx-disk');"
                                     " return m.scrollWidth <= m.clientWidth + 1 &&"
                                     " m.getBoundingClientRect().right <= innerWidth + 1; })()")
                check("a narrow window does not cut it off", wide)
                shot_to(page, os.path.join(scratch, "narrow.png"))
                # German, light theme: the new words are in the catalogs
                page.set_viewport_size({"width": 1300, "height": 820})
                page.evaluate("import('/static/js/core/i18n.js').then((m) => m.setLanguage('de'))")
                time.sleep(2.0)
                text = page.locator(".modal.sx-disk").inner_text()
                left = [w for w in ("Clean up", "WSL disks", "Tick what to remove", "Everything",
                                    "What it removes", "Clean selected", "full", "Unpacked games")
                        if w in text]
                check("the window reads in German", not left and "windows-laufwerk" in text.lower() and "Überreste der App" in text, repr(left))
                shot_to(page, os.path.join(scratch, "german.png"))
                page.locator("#sx-disk-tab-wsl").click()
                time.sleep(0.5)
                text = page.locator(".modal.sx-disk").inner_text()
                left = [w for w in ("Size on Windows", "Could come back", "None of these", "What is inside",
                                    "Working files", "Shrink to smallest",
                                    "Remove ticked", "can be removed", "smaller files", "Slot 2",
                                    "Never made again", "Leftovers of") if w in text]
                check("and so does its WSL tab", not left, repr(left))
                shot_to(page, os.path.join(scratch, "german_wsl.png"))
                print("CHECKS %d/%d" % (sum(checks), len(checks)))
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
