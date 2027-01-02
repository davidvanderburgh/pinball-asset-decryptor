"""PAD-2078 round 28: the Fighters dialog and the Fight settings card, with the tournament's own fighter values.

python scripts/shot_pad2078_r28.py <repo> <out dir> <before|after> --card <image>
Nothing is written to a card. Serves the app from <repo> on scratch settings with a scratch project that names the card.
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
    scratch = tempfile.mkdtemp(prefix="PAD-2078-")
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
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1500, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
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

            def put_set(k, v):
                api("playopts.battle_set", k, v)
                time.sleep(0.4)

            def shoot(name):
                page.mouse.move(5, 995)
                time.sleep(1.2)
                page.screenshot(path=os.path.join(out, "%s_r28_%s.png" % (prefix, name)))
            put_set("tournament", True)
            put_set("fighters.0.0.power_own", True)
            put_set("fighters.0.0.power_fill", 80)
            time.sleep(4)                                       # the recommended health is worked out
            page.locator(".po-opt:has(.hd .h2:text-is('Fight settings'))").first.evaluate(
                "e => e.scrollIntoView({block: 'start'})")
            shoot("settings")
            page.locator("button:has-text('Fighters…')").first.click()
            page.wait_for_selector(".bt-fighters")
            shoot("fighters")
            if prefix == "after":
                pick = page.locator(".bt-fversion select")
                if not pick.count():
                    raise SystemExit("no Settings for select in the dialog")
                pick.first.select_option("tour")
                time.sleep(0.5)
                shoot("fighters_tour_same")
                for k, v in (("power_fill", 40), ("ability.kind", "freeze"), ("ability.value", 2), ("size", 120)):
                    put_set("tour.fighters.0.0." + k, v)
                shoot("fighters_tour")
                print("one fighter's own-values buttons:", page.locator(".bt-fsame").count())
                page.locator(".bt-fighter button:has-text('Preview')").first.click()
                page.wait_for_selector("img[alt=''][src^='data:image/png'][style*='100%']", timeout=30000)
                shoot("preview_tour")
                page.locator("button:text-is('Close')").first.click()      # the preview's: its dialog is inside the other
                page.locator(".bt-fsame").first.click()
                time.sleep(1)
                print("after 'Same as the normal battle':", page.locator(".bt-fsame").count(),
                      (json.load(open(os.path.join(project, ".staged_changes.json"), encoding="utf-8")) or {}).keys())
            print("page errors:", errors or "none")
    finally:
        proc.kill()


if __name__ == "__main__":
    main()
