"""PAD-1896 (PR #64) proof shots: a folder let go on the empty space of the Service menu map.

    python scripts/shot_pad1896.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings (Stern, Spike 2) with a scratch project whose game program is the cached Godzilla Pro
one (find_program is stubbed: no card), puts in the Example layout and drags Alt. Mode Options by real DOM drag events:

* <prefix>_drop_above_hover.png - the pointer over the empty space just above Alt. Mode Extras (main: nothing lit;
  PR #64: Extras' green line above it);
* <prefix>_drop_above.png - after letting go there (main: under Machine Settings; PR #64: inside Alternative Modes,
  above Extras);
* <prefix>_drop_below.png - then dragged onto the empty space just below Accessibility and let go (main: under Machine
  Settings; PR #64: beside Accessibility, under Custom Code).

Prints where the folder landed (its parent) after each drop. Nothing is built and nothing talks to a machine.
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

W, H = 1700, 1100
ELF = os.path.join(os.environ.get("LOCALAPPDATA", ""), "pinball_decryptor", "titles", "menu_programs",
                   "godzilla_pro-1_16.elf")
LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.plugins.stern import service_menu as SM
_elf = open(%r, "rb").read()
SM.find_program = lambda project, extra=(): (_elf, "godzilla_pro-1_16 (cached)")
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''

# drag the folder named `src` and hold it over the map at (x, y) relative to the map; `drop` lets go there
DRAG_JS = r'''([src, dx, dy, drop]) => {
  const node = (name) => [...document.querySelectorAll(".mm-page")].find((n) => n.textContent.includes(name));
  const mm = document.querySelector(".mm");
  const r = mm.getBoundingClientRect();
  const x = r.left + dx, y = r.top + dy;
  const dt = new DataTransfer();
  const s = node(src);
  if (!window.__held) { s.dispatchEvent(new DragEvent("dragstart", { bubbles: true, dataTransfer: dt })); window.__held = true; }
  const under = document.elementFromPoint(x, y);
  under.dispatchEvent(new DragEvent("dragover", { bubbles: true, cancelable: true, clientX: x, clientY: y, dataTransfer: dt }));
  if (drop) {
    under.dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, clientX: x, clientY: y, dataTransfer: dt }));
    window.__held = false;
  }
  return under.className && under.className.baseVal !== undefined ? under.className.baseVal : under.className;
}'''
# where a folder sits on the map, relative to the map
RECT_JS = r'''(name) => {
  const n = [...document.querySelectorAll(".mm-page")].find((n) => n.textContent.includes(name));
  const a = n.getBoundingClientRect(), m = document.querySelector(".mm").getBoundingClientRect();
  return { x: a.left - m.left, y: a.top - m.top, w: a.width, h: a.height };
}'''


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1896-")
    project = os.path.join(scratch, "proj")
    os.makedirs(project)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % (repo, ELF))
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1"})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright

    def parent_of(name):
        lay = json.load(open(os.path.join(project, ".staged_changes.json"), encoding="utf-8"))
        menu = lay.get("service_menu") or lay.get("svcmenu") or lay
        pages = menu.get("pages") or []
        by = {p["id"]: p for p in pages}
        me = next((p for p in pages if p["name"] == name), None)
        if not me:
            return "?"
        if me.get("in"):
            sibs = [p["name"] for p in pages if p.get("in") == me["in"]]
            return "in %s; that folder's list: %s" % (by[me["in"]]["name"], sibs)
        return "on parent %s (no folder)" % me.get("under")

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": W, "height": H})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(1)
            api("ui.select_tab", "svcmenu")
            time.sleep(4)
            page.get_by_role("button", name="Example layout").first.click(timeout=30000)
            time.sleep(2)
            for b in page.get_by_role("button", name="Example layout").all()[1:]:   # a yes/no, if it asks
                try:
                    b.click(timeout=2000)
                except Exception:                    # noqa: BLE001
                    pass
            page.wait_for_selector(".mm-page", timeout=30000)
            page.mouse.move(W - 5, H - 5)                # no toolbar tooltip in the shots
            time.sleep(1.5)
            mm = page.locator(".mm-wrap").first
            shot = lambda name: mm.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))  # noqa: E731
            # 1: the empty space just above Alt. Mode Extras, in its column
            ex = page.evaluate(RECT_JS, "Alt. Mode Extras")
            at = (ex["x"] + ex["w"] / 2, ex["y"] - 10)
            page.evaluate(DRAG_JS, ["Alt. Mode Options", at[0], at[1], False])     # picks it up
            time.sleep(0.4)                              # (a real drag's dragover comes after the map has redrawn)
            hit = page.evaluate(DRAG_JS, ["Alt. Mode Options", at[0], at[1], False])
            time.sleep(0.6)
            print("above Extras, pointer over:", hit, "; Extras is drawn as", page.evaluate(
                "() => [...document.querySelectorAll('.mm-page')].find((n) => n.textContent.includes('Alt. Mode Extras'))"
                ".className"), flush=True)
            shot("drop_above_hover")
            page.evaluate(DRAG_JS, ["Alt. Mode Options", at[0], at[1], True])
            time.sleep(2)
            print("after drop above Extras: Alt. Mode Options is", parent_of("Alt. Mode Options"), flush=True)
            shot("drop_above")
            # 2: the empty space just below Accessibility, in its column
            ac = page.evaluate(RECT_JS, "Accessibility")
            at = (ac["x"] + ac["w"] / 2, ac["y"] + ac["h"] + 10)
            hit = page.evaluate(DRAG_JS, ["Alt. Mode Options", at[0], at[1], False])
            time.sleep(0.6)
            print("below Accessibility, pointer over:", hit, flush=True)
            page.evaluate(DRAG_JS, ["Alt. Mode Options", at[0], at[1], True])
            time.sleep(2)
            print("after drop below Accessibility: Alt. Mode Options is", parent_of("Alt. Mode Options"), flush=True)
            shot("drop_below")
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, "server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
