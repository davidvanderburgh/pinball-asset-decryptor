"""PAD-2415 shots: Quiet Hours on the Service menu tab of a Spike 3 project.

    python scripts/shot_pad2415.py <repo to run> <out dir> --prefix before|after [--name <card file name>]

A scratch project that names a stand-in card file (an empty Spike 3 partition table under Stern's name; the game's menu
comes from the copy the app kept from an earlier read) with Game History and Quiet Hours ticked. <prefix>_service-menu.png is the tab with that row in view. Nothing is written to a card.
"""
import json
import os
import site
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

CARD = "pokemon_le-0_87_0_spike3.Release.64G.sdcard-secure.raw"


def stand_in(path):
    """A Spike 3 card's partition table (a 64 MB FAT, then a LUKS volume) and nothing else, the file sparse."""
    mbr = bytearray(512)
    struct.pack_into("<4xB3xII", mbr, 446, 0x0C, 1, 131072)
    struct.pack_into("<4xB3xII", mbr, 462, 0x83, 131073, 4096)
    mbr[510:] = b"\x55\xaa"
    with open(path, "wb") as f:
        f.write(mbr)
        f.seek(131073 * 512)
        f.write(b"LUKS\xba\xbe" + bytes(506))


def staged():
    pages = [{"id": "ex", "name": "Extras", "keys": ["game_history", "quiet_hours", "boot_timer"], "under": "machine"}]
    return {"quiet_hours": {"on": True, "start": "22:00", "end": "08:00", "volume": 10},
            "service_menu": {"on": ["game_history", "quiet_hours", "boot_timer"], "pages": pages}}


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    name = sys.argv[sys.argv.index("--name") + 1] if "--name" in sys.argv else CARD
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2415-")
    project = os.path.join(scratch, name.split("-")[0])
    os.makedirs(project)
    card = os.path.join(scratch, name)
    stand_in(card)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card)}, f)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump(staged(), f)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "extract_input": card}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            page.wait_for_timeout(1000)
            webui_shot.api(url, "ui.set_era", "spike3")
            page.wait_for_timeout(2000)
            webui_shot.api(url, "ui.select_tab", "svcmenu")
            try:
                page.wait_for_selector(".sm-ours .sm-our", timeout=30000)
            except Exception:
                page.screenshot(path=os.path.join(out, "%s_stuck.png" % prefix))
                raise
            page.wait_for_timeout(3000)
            row = page.locator(".sm-our", has_text="Quiet Hours").first
            row.evaluate("e => e.scrollIntoView({block: 'center'})")
            page.wait_for_timeout(800)
            got = page.get_by_text("Got it", exact=True)
            if got.count() and got.first.is_visible():
                got.first.click()
                page.wait_for_timeout(500)
            page.mouse.move(5, 5)
            page.screenshot(path=os.path.join(out, "%s_service-menu.png" % prefix))
            print("row:", row.inner_text().replace("\n", " | "), flush=True)
            print("on the machine:", page.locator(".sm-main").inner_text()[:700], flush=True)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
