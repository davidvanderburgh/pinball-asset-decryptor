"""PAD-2078 round 26: the battle page's "End of the round" and Tiebreaker, for the ticket.

python scripts/shot_pad2078_r26.py <repo> <out dir> <before|after> --card <image>
Nothing is written to a card. A checkout from before the round shows its The fight card in their place.
"""
import json
import os
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402


def main():
    repo, out, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    card = sys.argv[sys.argv.index("--card") + 1]
    scratch = tempfile.mkdtemp(prefix="pad2078-")
    project = os.path.join(scratch, "project")
    os.makedirs(project)
    os.makedirs(out, exist_ok=True)
    put = lambda p, v: json.dump(v, open(p, "w", encoding="utf-8"))                                     # noqa: E731
    put(os.path.join(project, ".extract_source.json"), {"input_path": card, "input_name": os.path.basename(card)})
    put(os.path.join(project, ".staged_changes.json"), {"battle": {"on": True}})
    settings = os.path.join(scratch, "settings.json")
    put(settings, {"disclaimer_accepted": True, "last_manufacturer": "stern", "manufacturers": {
        "stern": {"extract_output": project, "write_assets": project, "extract_input": card}}})
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                                                      # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1500, "height": 1150})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.add_init_script("window.__heard = []; const A = window.Audio; window.Audio = function (u) { const a = new A(u);"
                                 " a.addEventListener('playing', () => window.__heard.push([u.slice(0, 15), u.length, a.duration]));"
                                 " return a; };")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(2)
            api("ui.select_tab", "playopts")
            for _ in range(60):
                if (api("playopts.open_sub", "battle"), page.locator(".goto-battle").count())[1]:
                    break
                time.sleep(0.5)
            time.sleep(3)
            hint = page.locator(".sx-hint-x")
            if hint.count():
                hint.first.click()

            def shoot(name, sel):
                page.locator(sel).first.evaluate("e => e.scrollIntoView({block: 'start'})")
                time.sleep(1.5)
                page.screenshot(path=os.path.join(out, "%s_r26_%s.png" % (prefix, name)))
            if "--music" in sys.argv:                             # round 27: the Music card, with the tiebreaker's part
                shoot("music", ".po-opt:has(.po-does:has-text('music for each part'))")
                return
            if prefix == "after":
                for k, v in (("tick.on", True), ("tick.secs", 10), ("timeup.on", True), ("timeup.sound", "gong"),
                             ("gi_dark", True), ("tie.min", 3.25), ("tie.max", 7.27)):
                    api("playopts.battle_set", k, v)
                    time.sleep(0.3)
                time.sleep(4)
                shoot("end_of_round", ".bt-end")
                shoot("tiebreaker_page", ".goto-battle-tie")
                hear = page.locator(".bt-end button:not([disabled])")
                print("buttons:", [hear.nth(i).inner_text() for i in range(hear.count())])
                hear.last.click()
                time.sleep(2)
                print("the sound played (kind, size, seconds):", page.evaluate("window.__heard"))
            else:
                shoot("end_of_round", ".po-opt:has(.hd .h2:text-is('The fight'))")
            print("page errors:", errors or "none")
    finally:
        proc.kill()


if __name__ == "__main__":
    main()
