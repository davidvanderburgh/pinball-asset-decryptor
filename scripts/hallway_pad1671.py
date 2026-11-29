"""PAD-1671, the hallway test: the reference's boat chase built from the Night Harbour starter in one sitting, in the
app, with nothing but clicks, keys and files dropped from a folder (no call into the editor's insides; the page is
only read to see what happened).

    python scripts/hallway_pad1671.py <repo> <out dir>

The reference's chase, phase by phase: steer between lanes and shoot what flies in while dodging and picking up;
a boss whose weak spots are hit as a sight sweeps over them; mash Action; dodge the way the tell shows; hold
Action and steer a sight without overheating; alternate the flippers to charge. The starter has the chase, the boss
and the charge. The sitting adds a health pickup and a torpedo to the chase (two pictures dropped from a folder),
and a mash, a dodge and a held-sight phase between the boss and the charge, on the storyboard. Then the whole mode
is played from its start by the engine's own test player, natively and in the app, and must be won on both with
the same draw list hash.

Writes <out>/hallway.json (each step, how long it took, whether it worked first time) and hallway_*.png.
"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
import shot_pad1671 as S  # noqa: E402
import proof_pad1671 as P  # noqa: E402


def main():
    repo = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, repo)
    scratch = tempfile.mkdtemp(prefix="pad1671h-")
    project = os.path.join(scratch, "Hallway project")
    os.makedirs(os.path.join(project, "modes"))
    from PIL import Image, ImageDraw
    drops = os.path.join(scratch, "drops")
    os.makedirs(drops)
    im = Image.new("RGBA", (56, 56), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([4, 4, 52, 52], 8, fill=(240, 240, 240, 255))
    d.rectangle([24, 12, 32, 44], fill=(220, 40, 40, 255))
    d.rectangle([12, 24, 44, 32], fill=(220, 40, 40, 255))
    im.save(os.path.join(drops, "medkit.png"))
    im = Image.new("RGBA", (96, 28), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([2, 6, 80, 22], 8, fill=(90, 100, 110, 255))
    d.polygon([(80, 6), (94, 14), (80, 22)], fill=(200, 60, 50, 255))
    im.save(os.path.join(drops, "torpedo.png"))

    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(S.LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "theme": "dark",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "write_output": scratch}}}, f)
    import site
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD1671_DROP_DIR": drops})
    steps, errors, t_start = [], [], time.time()
    res = {"steps": steps}
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            pg = b.new_page(viewport={"width": 1600, "height": 1000})
            pg.on("pageerror", lambda e: (errors.append(str(e)), print("PAGE ERROR:", e)))
            pg.goto(url)
            pg.wait_for_function("window.__padReady === true", timeout=90000)
            webui_shot.api(url, "ui.select_tab", "vmodes")
            time.sleep(1.5)
            try:
                pg.click("button:has-text('Hide log')", timeout=3000)
            except Exception:  # noqa: BLE001
                pass
            kb = pg.keyboard

            def doc():
                pg.evaluate("window.__vmEditor.settled()")
                time.sleep(0.25)
                return pg.evaluate("window.__vmEditor.doc()")

            def step(what, fn, check=None):
                t0 = time.time()
                ok, note = True, ""
                try:
                    fn()
                    if check is not None:
                        ok = bool(check())
                except Exception as e:  # noqa: BLE001
                    ok, note = False, str(e)[:240]
                steps.append({"step": what, "ok": ok, "s": round(time.time() - t0, 1), "note": note})
                print(("ok   " if ok else "FAIL ") + what + ((" :: " + note) if note else ""), flush=True)
                return ok

            def shot(name):
                pg.screenshot(path=os.path.join(out, "hallway_%s.png" % name))

            # ---- 1: a new mode from the starter ------------------------------------------------------------------
            def new_mode():
                pg.click("button:has-text('New video mode')")
                pg.click(".nmw-starter[data-starter='night-harbour']")
                pg.fill(".vm-new input", "Boat chase")
                pg.click(".vm-new button:has-text('Make it')")
                S._wait(url, "vmodes", lambda s: s.get("slug") == "boat-chase", "the new mode", 30)
                time.sleep(1.5)
            step("New video mode, the Night Harbour starter, called Boat chase", new_mode)
            shot("1_new")

            def edit():
                pg.click(".vm-page .pagehead button:has-text('Edit')")
                pg.wait_for_function("window.__vmEditor && window.__vmEditor.ready", timeout=30000)
                time.sleep(1.0)
            step("Edit opens the editor", edit)
            res["tour_shown_first_time"] = pg.locator(".vmt-tour, [class*='vmt-']").count() > 0
            shot("2_first_open")

            def tour():
                for _ in range(12):
                    nxt = pg.locator("button:has-text('Next')")
                    if not nxt.count():
                        break
                    nxt.first.click()
                    time.sleep(0.3)
                done = pg.locator("[class*='vmt-'] button:has-text('Done')")
                if done.count():
                    done.first.click()
                time.sleep(0.4)
            step("The first-run tour, read to its end", tour, lambda: pg.locator("[class*='vmt-'] button").count() == 0)

            # ---- 2: the chase gains a health pickup and a torpedo, from two files in a folder --------------------------
            def pick_phase(word):
                opt = pg.locator(".vme-phase-pick select option", has_text=word).first.get_attribute("value")
                pg.select_option(".vme-phase-pick select", opt)
                time.sleep(0.5)
            step("The chase picked in the toolbar's phase list", lambda: pick_phase("Chase"), lambda: doc()["phases"][pg.evaluate("window.__vmEditor.ed.ph")]["id"] == "chase")

            def drop(name, fx, fy):
                pg.evaluate(P.DROP, [".vme-stage", [name], fx, fy])
                pg.wait_for_function("(n) => window.__vmEditor.doc().things.some((t) => t.id === n)", arg=os.path.splitext(name)[0], timeout=20000)
                time.sleep(0.5)
            step("medkit.png dropped on the stage from a folder", lambda: drop("medkit.png", 0.7, 0.3), lambda: pg.evaluate("window.__vmEditor.ed.sel.length") == 1)

            def team(value):
                pg.select_option(".vme-dock.right select:has(option:text-is('Enemy shot'))", value)
                time.sleep(0.4)
            step("its team set to Health in the inspector", lambda: team("health"), lambda: [t for t in doc()["things"] if t["id"] == "medkit"][0]["team"] == "health")

            def wave(thing):
                pg.click(".vtl-h button:has(.vtl-lbl:text-is('Spawn wave'))")
                pg.click(".vtl-menu .vtl-menu-i:has-text('%s')" % thing)
                time.sleep(0.5)
            def waves_of(thing):
                d = doc()
                return [s for s in d["phases"][0].get("spawns", []) if s["thing"] == thing]
            step("a spawn wave of medkits added on the timeline", lambda: wave("medkit"), lambda: len(waves_of("medkit")) == 1)

            def unplace(thing):
                pg.click(".vme-layers .vme-lay:has(.nm:text('%s'))" % thing)
                kb.press("Delete")
                time.sleep(0.4)
            step("the medkit placed by the drop taken off the stage (it arrives in its wave)", lambda: unplace("medkit"),
                 lambda: not [q for q in doc()["phases"][0]["place"] if q["thing"] == "medkit"])

            step("torpedo.png dropped on the stage", lambda: drop("torpedo.png", 0.8, 0.6), lambda: pg.evaluate("window.__vmEditor.ed.sel.length") == 1)
            step("its team set to Enemy shot", lambda: team("enemy_shot"), lambda: [t for t in doc()["things"] if t["id"] == "torpedo"][0]["team"] == "enemy_shot")

            def mover():
                pg.select_option(".vme-dock.right select:has(option:text-is('Stays put'))", "straight")
                time.sleep(0.4)
                for label, value in (("Speed", "520"), ("Heading", "180")):
                    f = pg.locator(".vme-dock.right .vme-nf:has(.l:text-is('%s')) input" % label).first
                    f.click()
                    f.fill(value)
                    f.press("Enter")
                    time.sleep(0.3)
            def torpedo_mover():
                t = [t for t in doc()["things"] if t["id"] == "torpedo"][0]
                mid = t.get("mover")
                mv = mid if isinstance(mid, dict) else next((m for m in doc().get("movers", []) if m.get("id") == mid), {})
                return mv.get("type") == "straight" and mv.get("speed") == 520 and mv.get("direction") == 180
            step("it moves straight, 520 px/s, heading 180 (to the left)", mover, torpedo_mover)
            step("a spawn wave of torpedoes", lambda: wave("torpedo"), lambda: len(waves_of("torpedo")) == 1)
            step("the placed torpedo taken off the stage", lambda: unplace("torpedo"), lambda: not [q for q in doc()["phases"][0]["place"] if q["thing"] == "torpedo"])
            shot("3_chase")

            # ---- 3: three phases between the boss and the charge, on the storyboard -----------------------------------
            def board():
                kb.press("Control+b")
                pg.wait_for_function("window.__vmStory && window.__vmStory.ready", timeout=20000)
                time.sleep(0.6)
            step("Ctrl B opens the storyboard", board)

            def insert(after_word, kind_word, kind):
                # the plus on the wire that leaves the card named after_word when it is won
                n = pg.locator(".vms-plus").count()
                for i in range(n):
                    pg.locator(".vms-plus").nth(i).click()
                    time.sleep(0.25)
                    head = pg.evaluate("(document.querySelector('.menu .mh') || {}).innerText || ''")
                    if (" " + after_word.lower() + " and ") in head.lower() and "lost" not in head.lower():
                        break
                    kb.press("Escape")
                    time.sleep(0.15)
                else:
                    raise RuntimeError("no plus after " + after_word)
                pg.click(".menu .mi:has-text('Phase')")
                pg.wait_for_selector(".vms-sheet")
                kb.type(kind_word)
                time.sleep(0.3)
                kb.press("Enter")
                pg.wait_for_function("(k) => window.__vmEditor.doc().phases.some((p) => p.kind === k)", arg=kind, timeout=20000)
                time.sleep(0.8)
            def order():
                d = doc()
                by = {c["id"]: c for c in d["flow"]["cards"]}
                kind = {p["id"]: p["kind"] for p in d["phases"]}
                out2, c = [], by[d["flow"]["start"]]
                while c and c["card"] != "end" and len(out2) < 20:
                    out2.append(kind[c["phase"]] if c["card"] == "phase" else "clip")
                    c = by.get(c.get("won") or c.get("then"))
                return out2
            step("a Mash phase put in after the boss", lambda: insert("Warship", "mash", "mash"), lambda: order()[:4] == ["clip", "chase", "boss", "mash"])
            mash_title = lambda: [p for p in doc()["phases"] if p["kind"] == "mash"][0].get("title") or "Mash"  # noqa: E731
            step("a Quick dodge phase after the mash", lambda: insert(mash_title(), "dodge", "dodge"), lambda: order()[:5] == ["clip", "chase", "boss", "mash", "dodge"])
            dodge_title = lambda: [p for p in doc()["phases"] if p["kind"] == "dodge"][0].get("title") or "Quick dodge"  # noqa: E731
            step("an Aim and fire phase after the dodge", lambda: insert(dodge_title(), "aim", "aim"),
                 lambda: order() == ["clip", "chase", "boss", "mash", "dodge", "aim", "alternate", "clip"])
            res["flow_problems"] = pg.evaluate("window.__vmStory.problems()")
            shot("4_storyboard")

            def open_aim():
                pg.click(".vms-card.phase:has(.kn:text-is('Aim and fire'))")
                pg.wait_for_function("!window.__vmStory", timeout=10000)
                time.sleep(0.6)
            step("the aim phase opened on the stage with one click on its card", open_aim, lambda: doc()["phases"][pg.evaluate("window.__vmEditor.ed.ph")]["kind"] == "aim")

            def title():
                f = pg.locator(".vme-dock.right .vme-row:has(.vme-k:text-is('Title')) input").first
                f.click()
                f.fill("Her lightning")
                f.press("Enter")
                f = pg.locator(".vme-dock.right .vme-row:has(.vme-k:text-is('Objective')) input").first
                f.click()
                f.fill("Hold Action, steer, do not overheat")
                f.press("Enter")
                time.sleep(0.4)
            step("its title and objective typed in the inspector", title, lambda: [p for p in doc()["phases"] if p["kind"] == "aim"][0].get("title") == "Her lightning")
            aim = [p for p in doc()["phases"] if p["kind"] == "aim"][0]
            res["aim_settings"] = {k: aim["settings"].get(k) for k in ("move", "fire", "heat", "heat_per_s", "cool_per_s", "overheat_lock_s")}
            shot("5_aim")

            # ---- 4: the History panel keeps the sitting -----------------------------------------------------------------
            def keep():
                kb.press("Escape")
                pg.evaluate("document.querySelector('.vme-stage').focus()")
                kb.press("Control+h")
                pg.wait_for_selector(".vmh")
                pg.fill(".vmh-name", "Boat chase, all six phases")
                kb.press("Enter")
                pg.wait_for_selector(".vmh-ver .nm:text-is('Boat chase, all six phases')")
                kb.press("Escape")
            step("the finished chase kept as a version", keep)
            res["undo_steps"] = pg.evaluate("window.__vmEditor.ed.hist.steps")
            final = doc()
            res["phases"] = [[q["id"], q["kind"], q.get("title")] for q in final["phases"]]

            # ---- 5: played from the start, by the engine's own test player, natively and in the app ----------------------
            def play():
                pg.evaluate("document.querySelector('.vme-stage').focus()")
                kb.press("Shift+F5")
                pg.wait_for_function("window.__vmPlayer && window.__vmPlayer.ready", timeout=30000)
                time.sleep(1.5)
            step("Shift F5 plays the whole mode from its start", play)
            shot("6_play")
            import shot_pad1662 as S62
            rec = pg.evaluate("window.__vmPlayer.recording()")
            data, native = S62.bot_inputs(os.path.join(project, "modes", "boat-chase"), rec["seed"], 0)
            res["native"] = native
            pg.evaluate("(rec) => window.__vmPlayer.replay(rec)", {"data": data, "seed": rec["seed"], "level": 0, "card": 0,
                                                                 "hash": native["hash"], "steps": int(native["steps"])})
            won = pg.evaluate("""async () => { const p = window.__vmPlayer; const t0 = performance.now();
                await new Promise(r => setTimeout(r, 300));
                while (!p.verdict() && performance.now() - t0 < 240000) await new Promise(r => setTimeout(r, 250));
                return { done: p.done(), verdict: p.verdict() }; }""")
            res["in_app"] = won
            shot("7_won")
            ok = bool(won and won.get("done") and won["done"].get("outcome") == 1 and won.get("verdict") and won["verdict"].get("same"))
            steps.append({"step": "played to a win in the app, on the same draw list hash as the native engine", "ok": ok, "s": 0, "note": ""})
            print(("ok   " if ok else "FAIL ") + steps[-1]["step"], flush=True)
            b.close()
    finally:
        proc.terminate()
    res["minutes"] = round((time.time() - t_start) / 60, 1)
    res["page_errors"] = errors
    res["ok"] = all(s["ok"] for s in steps) and not errors
    res["failed"] = [s["step"] for s in steps if not s["ok"]]
    with open(os.path.join(out, "hallway.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    print(json.dumps({k: v for k, v in res.items() if k != "steps"}, indent=1)[:2500])


if __name__ == "__main__":
    main()
