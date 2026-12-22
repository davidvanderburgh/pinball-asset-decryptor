"""PAD-2267 proof shots: the bit operators (AND, OR, XOR, AND NOT, shifts) in the Modes tab's Blocks.

    python scripts/shot_pad2267.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings with a scratch project recorded as made from the Godzilla LE 1.16 card, makes one
blocks mode that keeps drop targets as bits of one variable and shoots:
  <prefix>_bit_ops_compare.png   an If on a value worked out from the variable, its operator list laid open
  <prefix>_bit_ops_change.png    the Change block, its pick laid open
Before PAD-2267 both lists only had add, take away, multiply and divide. Nothing is built. The lists are the page's own
selects given a size, as a browser's drop-down window is not part of a page shot.
"""
import json
import os
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

CARD = os.environ.get("PAD2267_CARD", r"D:\Pinball\images\Stern\spike2\older versions\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw")
W, H = 1400, 1000
LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''

TARGETS = {"k": "var", "name": "targets"}


def program(after):
    """The mode shot: before, the nearest the old lists could say."""
    num = lambda v: {"k": "num", "v": v}                            # noqa: E731
    return {"name": "TARGET BANK", "seconds": 60, "vars": [{"name": "targets", "reset": "mode"}],
            "scripts": [{"hat": {"kind": "any_shot"}, "do": [
                dict({"op": "change", "var": "targets", "by": num(4)}, **({"how": "or"} if after else {})),
                {"op": "if", "cond": {"k": "cmp", "op": "!=", "b": num(0),
                                      "a": {"k": "op", "op": "&" if after else "+", "a": TARGETS, "b": num(4)}},
                 "then": [{"op": "score", "points": num(1000)}], "else": []}]}]}


def shoot_lists(page, out, prefix):
    for name, option in (("bit_ops_compare", "*"), ("bit_ops_change", "mul")):
        sel = page.locator("select:has(option[value='%s'])" % option).first
        sel.scroll_into_view_if_needed()
        print(name, sel.evaluate("""e => { e.size = e.options.length; e.style.height = "auto"; e.style.minWidth = "104px"; e.parentElement.style.minWidth = "104px";
            return [...e.options].map(o => o.text).join(" | "); }"""))
        time.sleep(1)
        page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
        sel.evaluate("e => { e.size = 0; e.style.height = ''; e.style.minWidth = ''; e.parentElement.style.minWidth = ''; }")


def main(program=program, shoot=shoot_lists):
    sys.stdout.reconfigure(encoding="utf-8")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2267-")
    project = os.path.join(scratch, "Godzilla Extract")
    os.makedirs(os.path.join(project, "modes"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.16.0"}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                                 "write_original": CARD, "extract_input": "", "era": "spike2"}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": W, "height": H})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(1)
            api("ui.select_tab", "modes")
            time.sleep(4)
            slug = api("modes.new_blocks_mode", "TARGET BANK")
            print("new mode:", slug)
            time.sleep(2)
            print("saved:", api("modes.blocks_save", slug, program(prefix != "before")))
            page.reload()
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.select_tab", "modes")
            page.wait_for_selector(".bk-pal", timeout=180000)
            got_it = page.get_by_role("button", name="Got it")
            if got_it.count():
                got_it.first.click()
            time.sleep(2)
            shoot(page, out, prefix)
            browser.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
