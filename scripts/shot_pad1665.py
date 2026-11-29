"""PAD-1665 proof: rule cards in the video mode editor, and a game made of cards only, by hand, in the app.

    python scripts/shot_pad1665.py <repo> <out dir> [--prefix after|before]

Serves <repo> (this branch, or an export of main for the before shots) on a scratch project. Shoots:

  <prefix>_vmodes_picker.png      the phase picker (after: Custom, in its own group "Your own")
  <prefix>_vmodes_rules.png       an empty custom phase's inspector (before); after: the apple catch made below, its
                                  cards in the inspector
  <prefix>_vmodes_play_rules.png  that mode playing in the app's player (before: the empty custom phase playing)
  after_vmodes_budget.png         after: a sixth card that would spawn without end, refused with its plain message

After, the build: a mode whose only start is two imported pictures (a basket, an apple) and the empty custom phase
the picker makes. Its two things are made and the basket placed through the editor's own edit path (the things and
the stage are earlier tickets' work); then by hand in the page, by clicks, picks and typing only: a timer and a
counter in Numbers (renamed, started, the counter put on the HUD) and the five rule cards of
core/video_mode/rules.apple_catch. The saved mode is then compiled and played natively against the example
(the engine's bot and a play with no buttons must give the same hashes), and in the app's player: the bot's
inputs replayed there must end on the native hash. after_pad1665_build.json says what happened.
"""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import webui_shot  # noqa: E402
import shot_pad1662 as S  # noqa: E402  (open_editor, close_editor, write_mode, _wait)
from pinball_decryptor.core.video_mode import document as D, kinds as K  # noqa: E402


def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def built_start(project):
    """The mode the build starts from: two pictures imported, one empty custom phase (the picker's own)."""
    from pinball_decryptor.core.video_mode import rules as RU
    ex, art = RU.apple_catch("built-catch", "Built catch")
    doc, _ = K.new_doc("custom", "built-catch", "Built catch")
    doc["assets"]["pictures"] = [p for p in ex["assets"]["pictures"]]
    doc["phases"][0].update({"title": ex["phases"][0]["title"], "objective": ex["phases"][0]["objective"]})
    S.write_mode(project, "built-catch", doc, {k: v for k, v in art.items() if k in ("pic_basket", "pic_apple")})
    return ex


# ---- the page: one card at a time, by hand ------------------------------------------------------------------
def card_el(pg, i):
    return pg.locator(".vmr-card[data-card='%d']" % i)


def settle(pg):
    pg.evaluate("window.__vmEditor.settled()")
    time.sleep(0.25)


def pick(loc, value):
    loc.select_option(value)


def type_in(pg, loc, text):
    loc.click()
    loc.fill(str(text))
    loc.press("Enter")
    settle(pg)


def build(pg, url, out):
    log = {"steps": []}
    note = lambda s: (log["steps"].append(s), print("  ", s))  # noqa: E731
    S.open_editor(pg, url, "built-catch")
    # the things (earlier tickets' editor): a basket on the player team placed low, an apple that falls
    pg.evaluate("""() => window.__vmEditor.ed.edit("Make the basket and the apple", (d, p) => {
        d.things = [{ id: "basket", picture: "pic_basket", team: "player", depth: 10 },
                    { id: "apple", picture: "pic_apple", team: "scenery", mover: { type: "straight", speed: 300, direction: 90 } }];
        p.place = [{ thing: "basket", x: 680, y: 660 }];
      })""")
    settle(pg)
    note("things: basket (player) placed at 680, 660; apple (scenery) falling 300 px/s")
    # Numbers, by hand
    insp = pg.locator(".vme-dock-b").last
    nums = pg.locator(".vme-group:has(> .vme-lab span:text-is('Numbers'))")
    nums.scroll_into_view_if_needed()
    nums.locator("button:has-text('Timer')").click(); settle(pg)
    row = nums.locator(".vmr-val").nth(0)
    type_in(pg, row.locator(".vmr-name input"), "drop")
    type_in(pg, nums.locator(".vmr-val").nth(0).locator(".vme-nf input"), "0.6")
    nums.locator("button:has-text('Counter')").click(); settle(pg)
    type_in(pg, nums.locator(".vmr-val").nth(1).locator(".vmr-name input"), "caught")
    nums.locator(".vmr-val").nth(1).locator("button[aria-pressed]").click(); settle(pg)
    note("numbers: timer drop (0.6 s), counter caught (on the HUD), typed and clicked")
    rules = pg.locator(".vme-group:has(> .vme-lab span:text-is('Rule cards'))")
    for _ in range(5):
        rules.locator("button:has-text('Add a card')").last.click(); settle(pg)
    # 1: when the timer drop runs out, spawn an apple at the top, spread across; set drop to 0.9
    c = card_el(pg, 0)
    pick(c.locator(".vmr-ev select"), "timer_ends"); settle(pg)
    pick(card_el(pg, 0).locator(".vmr-step").nth(0).locator(".vmr-do select"), "spawn"); settle(pg)
    st = card_el(pg, 0).locator(".vmr-step").nth(0)
    nums_in = st.locator(".vmr-args .vme-nf input")
    type_in(pg, nums_in.nth(2), "-30")                     # count, x (stays 680), y, spread
    type_in(pg, card_el(pg, 0).locator(".vmr-step").nth(0).locator(".vmr-args .vme-nf input").nth(3), "560")   # spread
    card_el(pg, 0).locator("button:has-text('And then')").click(); settle(pg)
    pick(card_el(pg, 0).locator(".vmr-step").nth(1).locator(".vmr-do select"), "set_value"); settle(pg)
    st = card_el(pg, 0).locator(".vmr-step").nth(1)
    pick(st.locator(".vmr-args select").nth(0), "drop"); settle(pg)
    type_in(pg, card_el(pg, 0).locator(".vmr-step").nth(1).locator(".vmr-args .vme-nf input").nth(0), "0.9")
    note("card 1: when the timer drop runs out, spawn apple at 680, -30 spread 560; set drop to 0.9")
    # 2 and 3: held left / right, move the basket
    for i, (btn, dx) in ((1, ("left", -14)), (2, ("right", 14))):
        pick(card_el(pg, i).locator(".vmr-ev select"), "held"); settle(pg)
        pick(card_el(pg, i).locator(".vmr-when select").nth(0), btn); settle(pg)
        pick(card_el(pg, i).locator(".vmr-step").nth(0).locator(".vmr-do select"), "move"); settle(pg)
        type_in(pg, card_el(pg, i).locator(".vmr-step").nth(0).locator(".vmr-args .vme-nf input").nth(0), str(dx))
        note("card %d: when the %s flipper is held, move every basket by %d, 0" % (i + 1, btn, dx))
    # 4: basket touches apple: score 100, remove the apple, add 1 to caught
    pick(card_el(pg, 3).locator(".vmr-ev select"), "touch"); settle(pg)
    card_el(pg, 3).locator("button:has-text('And then')").click(); settle(pg)
    pick(card_el(pg, 3).locator(".vmr-step").nth(1).locator(".vmr-do select"), "remove"); settle(pg)
    card_el(pg, 3).locator("button:has-text('And then')").click(); settle(pg)
    pick(card_el(pg, 3).locator(".vmr-step").nth(2).locator(".vmr-do select"), "change_value"); settle(pg)
    pick(card_el(pg, 3).locator(".vmr-step").nth(2).locator(".vmr-args select").nth(0), "caught"); settle(pg)
    note("card 4: when basket touches apple, score 100, remove the apple, add 1 to caught")
    # 5: an apple leaves the screen: take a life, shake
    pick(card_el(pg, 4).locator(".vmr-ev select"), "leaves_screen"); settle(pg)
    pick(card_el(pg, 4).locator(".vmr-step").nth(0).locator(".vmr-do select"), "add_health"); settle(pg)
    card_el(pg, 4).locator("button:has-text('And then')").click(); settle(pg)
    pick(card_el(pg, 4).locator(".vmr-step").nth(1).locator(".vmr-do select"), "shake"); settle(pg)
    note("card 5: when apple leaves the screen, add -1 health, shake the screen 8")
    status = pg.evaluate("(() => { const s = window.__vmEditor.ed.status || {}; return [s.kind, s.text, s.why || []]; })()")
    log["status"] = status
    doc = pg.evaluate("window.__vmEditor.doc()")
    log["doc"] = doc
    # the inspector, on its cards
    card_el(pg, 0).scroll_into_view_if_needed()
    time.sleep(0.4)
    pg.screenshot(path=os.path.join(out, "after_vmodes_rules.png"))
    # the budget check: a sixth card that spawns an apple on the apple it touches, refused in plain words
    rules.locator("button:has-text('Add a card')").last.click(); settle(pg)
    pick(card_el(pg, 5).locator(".vmr-ev select"), "touch"); settle(pg)
    pick(card_el(pg, 5).locator(".vmr-step").nth(0).locator(".vmr-do select"), "spawn"); settle(pg)
    time.sleep(0.5)
    why = pg.evaluate("(() => { const s = window.__vmEditor.ed.status || {}; return [s.kind, s.text, s.why || []]; })()")
    log["budget"] = why
    pg.locator(".vmr-prob").first.scroll_into_view_if_needed()
    time.sleep(0.3)
    pg.screenshot(path=os.path.join(out, "after_vmodes_budget.png"))
    log["cards_after_refusal"] = len(pg.evaluate("window.__vmEditor.doc()").get("phases")[0].get("rules") or [])
    # the refused step was not kept; the card as it stood (touch, score 100) was: take it out by its trash button
    card_el(pg, 5).locator(".vmr-tools button").last.click(); settle(pg)
    final = pg.evaluate("window.__vmEditor.doc()")
    log["cards_at_end"] = len(final["phases"][0].get("rules") or [])
    log["doc"] = final
    return log


def native_hashes(doc, mode_dir):
    from pinball_decryptor.core.video_mode import compiler as C, harness as Hs, fonts as F
    exe = Hs.native_runner(os.path.join(tempfile.gettempdir(), "pad1665_vmrun"))
    try:
        _, metrics = F.sheets(mode_dir, doc, os.path.join(tempfile.gettempdir(), "pad1665_fonts"))
    except Exception:  # noqa: BLE001 - as the app: the stand-in grid
        metrics = {}
    res = C.compile_doc(doc, mode_dir, fonts=metrics)
    assert res.ok, res.problems
    with tempfile.TemporaryDirectory() as td:
        pp, rec = os.path.join(td, "m.pack"), os.path.join(td, "bot.inputs")
        open(pp, "wb").write(res.pack)
        bot = subprocess.run(exe + [pp, "--bot", "--record", rec, "--quiet"], capture_output=True, text=True, check=True).stdout
        idle_in = os.path.join(td, "idle.inputs")
        open(idle_in, "wb").write(bytes(4000))
        idle = subprocess.run(exe + [pp, "--inputs", idle_in, "--max", "4000", "--quiet"], capture_output=True, text=True, check=True).stdout
        end = lambda o: dict(kv.split("=") for kv in [x for x in o.splitlines() if x.startswith("END")][-1].split()[1:])  # noqa: E731
        return end(bot), end(idle), base64.b64encode(open(rec, "rb").read()).decode("ascii")


def main():
    repo = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])
    prefix = _arg("--prefix", "after")
    after = prefix == "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1665-")
    project = os.path.join(scratch, "Cards project")
    S.write_mode(project, "empty-mode", D.new("empty-mode", "Empty mode"), {}, fmt=None if after else 1)
    if after:
        ex = built_start(project)
    launcher = os.path.join(scratch, "launch1665.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(S.LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "theme": "dark",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project, "write_output": scratch}}}, f)
    import site
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                        extra_env={"PYTHONPATH": site.getusersitepackages()})
    shot = lambda pg, name: pg.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))  # noqa: E731
    report = {}
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            pg = b.new_page(viewport={"width": 1600, "height": 1000})
            errors = []
            pg.on("pageerror", lambda e: (errors.append(str(e)), print("PAGE ERROR:", e)))
            pg.goto(url)
            pg.wait_for_function("window.__padReady === true", timeout=90000)
            webui_shot.api(url, "ui.select_tab", "vmodes")
            S._wait(url, "vmodes", lambda s: s.get("modes"), "the modes")
            try:
                pg.click("button:has-text('Hide log')", timeout=3000)
            except Exception:  # noqa: BLE001 - already folded
                pass
            # 1. the picker
            S.open_editor(pg, url, "empty-mode")
            pg.keyboard.press("Control+p")
            pg.wait_for_selector(".vme-kinds", timeout=10000)
            time.sleep(0.4)
            pg.evaluate("(() => { const b = document.querySelector('.vme-kinds-b'); if (b) b.scrollTop = b.scrollHeight; })()")
            time.sleep(0.3)
            shot(pg, "vmodes_picker")
            pg.keyboard.press("Escape")
            time.sleep(0.3)
            if not after:   # 2. the empty custom phase's inspector; 3. it playing
                shot(pg, "vmodes_rules")
                pg.click(".vme-top button:has-text('Play')")
                pg.wait_for_function("window.__vmPlayer && window.__vmPlayer.ready", timeout=30000)
                time.sleep(4.0)
                shot(pg, "vmodes_play_rules")
                return
            S.close_editor(pg)
            try:
                report["build"] = build(pg, url, out)
            except Exception:
                pg.screenshot(path=os.path.join(out, "debug_build_failed.png"))
                report["debug"] = pg.evaluate("""(() => ({ cards: document.querySelectorAll('.vmr-card').length,
                    status: (window.__vmEditor.ed.status || {}), rules: (window.__vmEditor.doc().phases[0].rules || []).length,
                    ev: [...document.querySelectorAll('.vmr-ev select')].map((s) => [s.offsetWidth, s.offsetHeight]) }))()""")
                raise
            mode_dir = os.path.join(project, "modes", "built-catch")
            with open(os.path.join(mode_dir, "video_mode.json"), encoding="utf-8") as f:
                saved = D.migrate(json.load(f))
            bot, idle, rec = native_hashes(saved, mode_dir)
            ebot, eidle, _ = native_hashes(ex, mode_dir)
            from pinball_decryptor.core.video_mode import rules as RU
            report["cards_same_as_example"] = saved["phases"][0].get("rules") == ex["phases"][0]["rules"]
            report["values_same_as_example"] = saved.get("values") == ex.get("values")
            report["native"] = {"built": {"bot": bot, "idle": idle}, "example": {"bot": ebot, "idle": eidle},
                                "same": bot["hash"] == ebot["hash"] and idle["hash"] == eidle["hash"]}
            # 4. it plays in the app's player: the bot's inputs replayed there end on the native hash
            pg.click(".vme-top button:has-text('Play')")
            pg.wait_for_function("window.__vmPlayer && window.__vmPlayer.ready", timeout=30000)
            time.sleep(1.0)
            rc = pg.evaluate("window.__vmPlayer.recording()")
            pg.evaluate("(r) => window.__vmPlayer.replay(r)", dict(rc, data=rec))
            time.sleep(14.0)
            shot(pg, "vmodes_play_rules")
            t0 = time.time()
            while not pg.evaluate("window.__vmPlayer.done()") and time.time() - t0 < 60:
                time.sleep(0.5)
            report["player"] = {"hash": pg.evaluate("window.__vmPlayer.hash()"), "verdict": pg.evaluate("window.__vmPlayer.verdict()")}
            report["player"]["same_as_native"] = str(report["player"]["hash"]).lower().lstrip("0x") == bot["hash"].lower().lstrip("0x") \
                or bot["hash"].lower() in str(report["player"]["hash"]).lower()
            report["page_errors"] = errors
            b.close()
    finally:
        proc.terminate()
        if after:
            with open(os.path.join(out, "after_pad1665_build.json"), "w", encoding="utf-8") as f:
                json.dump(report, f, indent=2, default=str)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
