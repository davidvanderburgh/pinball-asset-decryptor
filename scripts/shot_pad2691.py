"""PAD-2691 proof shots: the Blocks editor's drop target blocks on the makers that share the JJP editor.

    python scripts/shot_pad2691.py <repo to run> <out dir> --prefix before|after [--only jjp,pb,spooky,bof]

Serves <repo> on scratch settings and scratch mode folders with a blocks mode open on each maker's game and shoots the
coils group of the palette, <prefix>_drop-targets-<maker>.png; after, the script holds the drop target blocks, the
pointer is on the palette's first one, and <prefix>_drop-targets-<maker>-script.png shows the blocks alone. Nothing is
built and nothing real is touched.
"""
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from shot_pad2268 import _num as n, ready, start  # noqa: E402

IMAGES = os.environ.get("PAD2691_IMAGES", "E:/D-drive backup 2026-12-23/Pinball/images")
#: name -> (manufacturer, the api's prefix, its input, the drop target blocks of the after shot)
CASES = {"jjp": ("jjp", "jjp", "JJP/Godfather-v02.03.iso", "*:up bad_guy:down"),
         "pb": ("pb", "pb", "Pinball Brothers/pbpp_predator_game_1_0_1.upd", "*:up left:up"),
         "spooky": ("spooky", "spk", "Spooky/2026.07.15.ed", ""),
         "bof": ("bof", "bof", "BoF/dune.fun", "*:up sand_trap:down")}
HEAD = "The game's sounds and coils"


def program(drops):
    return {"format": 1, "vars": [], "scripts": [
        {"hat": {"kind": "mode_start"}, "do": [{"op": "score", "points": n(1000000)}]
         + [{"op": "drop", "what": w, "to": t} for w, t in drops]}]}


def one(repo, name, out, prefix, page):
    mfr, kit, card, words = CASES[name]
    scratch = tempfile.mkdtemp(prefix="PAD-2691-shot-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": mfr}, f)
    for k in ("SPOOKY", "PB", "BOF", "AP", "DP", "S1M", "CGM", "PGM", "JJP"):
        os.environ["PAD_%s_MODES_DIR" % k] = os.path.join(scratch, k.lower() + "_modes")
    api, url = start(repo, settings, scratch)
    page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.colorbar.open', '0');"
                         " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
    api("ui.pick_manufacturer", mfr)
    time.sleep(1)
    api("ui.set", "extract", "input", IMAGES + "/" + card)
    api("ui.select_tab", "modes")
    time.sleep(8)
    fn = api("modes.%s_new" % kit, "Target Practice", "blocks")
    fn = fn.get("fn") if isinstance(fn, dict) else fn
    time.sleep(2)
    drops = [d.split(":") for d in words.split()] if prefix == "after" else []
    print(name, fn, api("modes.%s_blocks_save" % kit, fn, program(drops)), flush=True)
    time.sleep(2)
    page.goto(url)
    ready(page)
    page.wait_for_selector(".bk-pal", timeout=180000)
    time.sleep(2)
    for g in page.get_by_role("button", name="Got it").all():
        g.click()
    page.evaluate("""(head) => { const p = document.querySelector('.bk-palette');
        const h = [...p.querySelectorAll('.bk-pal-h')].find((x) => x.textContent.trim() === head);
        if (h) p.scrollTop += h.getBoundingClientRect().top - p.getBoundingClientRect().top - 40; }""", HEAD)
    page.mouse.move(5, 5)
    time.sleep(1)
    first = page.locator(".bk-pal", has_text="drop target").first
    if drops and first.count():
        first.hover()
        time.sleep(1.5)
    path = os.path.join(out, "%s_drop-targets-%s.png" % (prefix, name))
    page.screenshot(path=path)
    print("shot", path, "problems:", page.locator(".bk-problem").count(), flush=True)


def main():
    repo, out = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    arg = lambda k, d="": sys.argv[sys.argv.index(k) + 1] if k in sys.argv else d       # noqa: E731
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        for name in arg("--only", ",".join(CASES)).split(","):
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            try:
                one(repo, name, out, arg("--prefix"), page)
            except Exception as e:      # noqa: BLE001 - the other makers still get their shot
                print(name, "FAILED", repr(e)[:600], flush=True)
                page.screenshot(path="C:/tmp/PAD-2691/failed-%s.png" % name)
            page.close()
        browser.close()


if __name__ == "__main__":
    main()
    os._exit(0)
