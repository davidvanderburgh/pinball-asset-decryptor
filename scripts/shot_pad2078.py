"""PAD-2078 screenshots: Play options on a Godzilla LE 1.16 project, before and after the Split Flipper Battle.

    python scripts/shot_pad2078.py <repo> <out dir> [--prefix before|after] [--card <Spike 2 card image>]

Serves the app from <repo> on scratch settings (Stern, Spike 2) with a scratch project that names the card, and
shoots:

* <prefix>_playopts.png - the Play options tab's overview (its pages in the left column);
* after only: after_battle.png - Play options > Split Flipper Battle;
* after only: after_battle_bonus.png - its Bonus shots table, round 3 with 2x and 3x shots;
* after only: after_battle_swap.png - round 9's Shots that change hands: the right ramp passed back and forth
  in round 1 (10 s each) and round 2 (30 s each, player 2 first), set through the page;
* after only: after_battle_size.png - The fight card with round 10's Fighter size (200 % by default);
* after only: after_battle_music.png - its Music card, the music mode list open;
* after only: after_battle_fighters.png - its Fighters dialog.

Nothing is written to a card.
"""
import json
import os
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

W, H = 1500, 950
CARD = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    card = sys.argv[sys.argv.index("--card") + 1] if "--card" in sys.argv else CARD
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2078-")
    project = os.path.join(scratch, "project")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card)}, f)
    staged = {"battle": {"on": True}} if prefix == "after" else {}
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump(staged, f)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "extract_input": card}}}, f)
    userbase = os.path.join(os.environ.get("APPDATA", ""), "Python")
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PYTHONUSERBASE": userbase})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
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
            time.sleep(2)
            api("ui.select_tab", "playopts")
            if "--r23" in sys.argv:                         # wait for the title probe itself, not a fixed time
                page.locator(".goto-battle, .po-sub-list, .po-opt").first.wait_for(timeout=30000)
                for _ in range(24):
                    if (api("playopts.open_sub", "battle"), page.locator(".goto-battle").count())[1]:
                        break
                    time.sleep(0.5)
            else:
                time.sleep(12)                              # the title probe reads the card's index off the UI thread
            page.screenshot(path=os.path.join(out, "%s_playopts.png" % prefix))
            if "--r23" in sys.argv:
                r23(api, page, project, out, prefix)
            elif "--r22" in sys.argv:
                r22(api, page, project, out, prefix)
            elif "--r21" in sys.argv:
                r21(api, page, project, out, prefix)
            elif "--r20" in sys.argv:
                r20(api, page, project, out, prefix)
            elif "--r19" in sys.argv:
                r19(api, page, project, out, prefix)
            elif "--r18" in sys.argv:
                r18(api, page, project, out, prefix)
            elif prefix == "after":
                api("playopts.open_sub", "battle")
                time.sleep(3)
                page.screenshot(path=os.path.join(out, "after_battle.png"))
                # round 7: Bonus shots - round 3 set to two 2x shots and one 3x shot, lit at the same time
                tbl = page.locator("h4.bt-h:has-text('Bonus shots') ~ table").first
                tbl.scroll_into_view_if_needed()
                rows = tbl.locator("tbody tr")
                for row, n in ((4, "2"), (5, "1")):            # round 3's 2x row, its 3x row
                    box_ = rows.nth(row).locator("input").first
                    box_.fill(n)
                    box_.press("Tab")
                    time.sleep(1.5)
                page.locator("h4.bt-h:has-text('Bonus shots')").first.scroll_into_view_if_needed()
                time.sleep(1)
                page.screenshot(path=os.path.join(out, "after_battle_bonus.png"))
                # round 9: Shots that change hands, set as an owner would
                swap = page.locator("h4.bt-h:has-text('Shots that change hands') ~ table").first
                swap.scroll_into_view_if_needed()
                for r in (0, 1):
                    swap.locator("tbody tr").nth(r).locator("label.chk:has-text('Right ramp')").first.click()
                    time.sleep(1.5)
                box_ = swap.locator("tbody tr").nth(1).locator("input[type=number]").first
                box_.fill("30")
                box_.press("Tab")
                time.sleep(1.5)
                swap.locator("tbody tr").nth(1).locator("select").last.select_option("2")
                time.sleep(1.5)
                page.locator("h4.bt-h:has-text('Shots that change hands')").first.scroll_into_view_if_needed()
                time.sleep(1)
                page.screenshot(path=os.path.join(out, "after_battle_swap.png"))
                size = page.locator(".po-opt:has-text('Fighter size')").first     # round 10: the fighters' size
                size.scroll_into_view_if_needed()
                page.mouse.wheel(0, 260)
                time.sleep(0.5)
                page.screenshot(path=os.path.join(out, "after_battle_size.png"))
                print("swap rounds:", [{k: r[k] for k in ("swap", "swap_every", "swap_first")}
                                       for r in json.load(open(os.path.join(project, ".staged_changes.json"),
                                                               encoding="utf-8"))["battle"]["rounds"]])
                card = page.locator(".po-opt:has(h3:has-text('Music')), .po-opt:has-text('Your own music')").first
                card.scroll_into_view_if_needed()
                time.sleep(1)
                card.locator("button, select, [role=combobox]").first.click()    # the music mode list, open
                time.sleep(1)
                page.screenshot(path=os.path.join(out, "after_battle_music.png"))
                page.keyboard.press("Escape")
                btn = page.locator("button", has_text="Fighters").first
                btn.click()
                time.sleep(4)
                page.screenshot(path=os.path.join(out, "after_battle_fighters.png"))
            if prefix == "after" and "--roundtrip" in sys.argv:
                roundtrip(api, page, project, scratch, out)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, "server log", os.path.join(scratch, "server.log"), flush=True)


def r23(api, page, project, out, prefix):
    """Round 23: The fight, Rounds, Fonts and Whose shots, then the Service menu tab's battle rows. After: the
    reporter's own examples set (health per round, harm per shot, seven tournament rounds)."""
    st = lambda: json.load(open(os.path.join(project, ".staged_changes.json"), encoding="utf-8"))["battle"]   # noqa: E731
    page.set_viewport_size({"width": W, "height": 1250})
    api("playopts.open_sub", "battle")
    time.sleep(3)
    if page.locator(".po-opt:has(.hd .h2:has-text('Allies and tournament'))").count() == 0:
        page.locator("label.chk").first.click()
        time.sleep(3)
    hint = page.locator(".sx-hint-x")                       # the "My machines" callout lies over the card
    if hint.count():
        hint.first.click()
    put = lambda k, v: (api("playopts.battle_set", k, v), time.sleep(0.4))                                 # noqa: E731
    put("tournament", True)
    if prefix == "after":
        put("n_rounds", 6)
        put("min_rounds", 2)
        put("tour.n_rounds", 7)
        put("tour.min_rounds", 3)
        put("health_var", True)
        for i, v in enumerate((10, 13, 10, 11, 15, 5)):
            put("round_health.%d" % i, v)
        put("harm_var", True)
        mine = st()["sides"]
        ramp = [n for s in mine for n in s["shots"] if "ramp" in n.lower()][:1]
        spin = [n for s in mine for n in s["shots"] if "spinner" in n.lower() or "loop" in n.lower()][:1]
        for n, v in zip(ramp + spin, (2, 0.3)):
            put("shot_harm." + n, v)
        put("power_fill", 10)
    time.sleep(1)

    def shoot(name, title):
        card = page.locator(".po-opt:has(.hd .h2:text-is('%s'))" % title).first
        card.evaluate("e => e.scrollIntoView({block: 'start'})")
        time.sleep(1)
        page.screenshot(path=os.path.join(out, "%s_r23_%s.png" % (prefix, name)))
    for name, title in (("fight", "The fight"), ("rounds", "Rounds"),
                        ("fonts", "Fonts and readability" if prefix == "after" else "Fonts")):
        shoot(name, title)
    if prefix == "after":
        mine = st()["fighters"]
        put("fighters", [mine[0], mine[1][:5]])             # fewer than the seven rounds: the page warns
        page.locator(".po-opt:has(.hd .h2:has-text('Fight settings')) select").first.select_option("tour")
        time.sleep(2)
        shoot("tournament", "The fight")
    b = st()
    print("staged:", {k: b.get(k) for k in ("n_rounds", "min_rounds", "health_var", "round_health", "harm_var",
                                            "shot_harm", "power_fill", "tour_set")}, flush=True)
    api("ui.select_tab", "svcmenu")
    time.sleep(3)
    want = "NUMBER OF ROUNDS" if prefix == "after" else "BATTLE ROUNDS"
    try:                                                     # the game's menu is read from the card
        page.wait_for_function("!document.querySelector('.sm-wait')", timeout=150000)
        page.get_by_text(want).first.wait_for(timeout=20000)
    except Exception as e:                                   # noqa: BLE001
        print("rows:", str(e)[:200], flush=True)
    row = page.get_by_text(want).first
    print("rows:", page.get_by_text(want).count(), flush=True)
    if row.count():
        row.evaluate("e => e.scrollIntoView({block: 'center'})")
    time.sleep(1)
    page.screenshot(path=os.path.join(out, "%s_r23_rows.png" % prefix))


def r22(api, page, project, out, prefix):
    """Round 22: the Allies dialog; after, with an ally's portrait, pictures and sound chosen."""
    import proof_pad2251_rig as RIG
    api("playopts.open_sub", "battle")
    time.sleep(3)
    if page.locator(".po-opt:has(.hd .h2:has-text('Allies and tournament'))").count() == 0:
        page.locator("label.chk").first.click()              # the battle is not on in the "before" project
        time.sleep(3)
    art = RIG.ally_art(os.path.join(project, "battle"))[0]
    path = os.path.join(project, ".staged_changes.json")
    for k, v in ([("name", "MEDIC BOT")] + list(art.items())):
        if prefix == "after" or k in ("name", "picture", "sound"):
            api("playopts.battle_set", "allies.0.0." + k, v)
            time.sleep(0.5)
    api("playopts.battle_set", "allies_on", True)
    time.sleep(2)
    card = page.locator(".po-opt:has(.hd .h2:has-text('Allies and tournament'))").first
    card.scroll_into_view_if_needed()
    card.locator("button", has_text="Allies").first.click()
    time.sleep(2)
    page.screenshot(path=os.path.join(out, "%s_r22_allies.png" % prefix))
    st = json.load(open(path, encoding="utf-8"))["battle"]
    print("staged:", (st.get("allies") or [[{}]])[0][0], flush=True)


def r21(api, page, project, out, prefix):
    """Round 21: the battle page's fight card with its victory settings; after, set through the page and read back."""
    if prefix != "after":                            # the battle is not on in the "before" project: tick it
        path = os.path.join(project, ".staged_changes.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"battle": {"on": True}}, f)
    api("playopts.open_sub", "battle")
    time.sleep(3)
    if page.locator(".po-opt:has-text('Fighter size')").count() == 0:
        page.locator("label.chk").first.click()
        time.sleep(2)
    fight = page.locator(".po-opt:has-text('Fighter size')").first
    fight.scroll_into_view_if_needed()
    page.locator("span.k:text-is('Fighter size')").first.evaluate("e => e.scrollIntoView({block: 'center'})")
    time.sleep(1)
    page.screenshot(path=os.path.join(out, "%s_r21_victory.png" % prefix))
    if prefix != "after":
        return
    for label, v in (("Winner glows for", "3"), ("Building push speed", "50")):
        box = page.locator("span.k:text-is('%s') + span input" % label).first
        box.fill(v)
        box.press("Enter")
        time.sleep(1)
    st = json.load(open(os.path.join(project, ".staged_changes.json"), encoding="utf-8"))["battle"]
    print("staged:", st.get("win_wait"), st.get("win_speed"), flush=True)


def r20(api, page, project, out, prefix):
    """Round 20: the Allies and tournament card with the tournament ticked and what follows it; after, the colours and
    helper text card filled in through the page, then the Service menu tab's battle rows."""
    api("playopts.open_sub", "battle")
    time.sleep(3)
    card = page.locator(".po-opt:has(.hd .h2:has-text('Allies and tournament'))").first
    card.locator("label.chk:has-text('Tournament')").first.click()
    time.sleep(2)
    new = page.locator(".goto-battle-colors").first
    if prefix == "after":
        for name in ("Simplified colors", "Helper text"):
            new.locator("label.chk", has_text=name).first.click()
            time.sleep(1.5)
        boxes = new.locator("input[type=text], input:not([type])")
        print("text boxes:", boxes.count(), flush=True)
        boxes.first.fill("SHOOT FOR BLUE SHOTS")
        boxes.first.press("Tab")
        time.sleep(1)
        boxes.last.fill("SHOOT FOR RED SHOTS")
        boxes.last.press("Tab")
        time.sleep(1.5)
    hint = page.locator(".sx-hint-x")                       # the "My machines" callout lies over the card
    if hint.count():
        hint.first.click()
    card.evaluate("e => e.scrollIntoView({block: 'start'})")
    time.sleep(1)
    page.screenshot(path=os.path.join(out, "%s_r20_battle.png" % prefix))
    if prefix == "after":
        st = json.load(open(os.path.join(project, ".staged_changes.json"), encoding="utf-8"))["battle"]
        print("staged:", {k: st.get(k) for k in ("tournament", "simple_on", "simple_colors", "helper_on", "helper")}, flush=True)
    api("ui.select_tab", "svcmenu")
    time.sleep(3)
    try:                                                     # the game's menu is read from the card
        page.wait_for_function("!document.querySelector('.sm-wait')", timeout=150000)
        page.get_by_text("BATTLE TOURNAMENT").first.wait_for(timeout=20000)
    except Exception as e:                                   # noqa: BLE001
        print("rows:", str(e)[:200], flush=True)
    row = page.get_by_text("BATTLE HELPER TEXT").first
    if not row.count():
        row = page.get_by_text("BATTLE TOURNAMENT").first
    print("rows:", [x for x in ("BATTLE TOURNAMENT", "BATTLE SIMPLE COLORS", "BATTLE HELPER TEXT")
                    if page.get_by_text(x).count()], flush=True)
    if row.count():
        row.evaluate("e => e.scrollIntoView({block: 'center'})")
    time.sleep(1)
    page.screenshot(path=os.path.join(out, "%s_r20_rows.png" % prefix))


def r19(api, page, project, out, prefix):
    """Round 19: the battle page with the tournament ticked; after, its Fight settings picker on Normal battle, then on
    Battle Tournament with the tournament's health set to 60 through the page."""
    api("playopts.open_sub", "battle")
    time.sleep(3)
    card = page.locator(".po-opt:has(.hd .h2:has-text('Allies and tournament'))").first
    card.scroll_into_view_if_needed()
    card.locator("label.chk:has-text('Tournament')").first.click()
    time.sleep(2)
    rounds = page.locator(".po-opt:has-text('Lit shot damage')").first
    rounds.scroll_into_view_if_needed()
    picker = page.locator(".po-opt:has(.hd .h2:has-text('Fight settings'))")
    print("picker cards:", picker.count(), "staged:", json.load(open(os.path.join(project, ".staged_changes.json"), encoding="utf-8")).get("battle", {}).get("tournament"),
          "h2s:", page.locator(".po-opt .hd .h2").all_inner_texts(), flush=True)
    if picker.count():
        picker.first.scroll_into_view_if_needed()
    else:
        page.locator(".po-opt:has-text('Seconds')").first.scroll_into_view_if_needed()
    time.sleep(1)
    page.screenshot(path=os.path.join(out, "%s_r19_battle.png" % prefix))
    if prefix != "after":
        return
    picker.first.locator("select").first.select_option("tour")
    time.sleep(1.5)
    health = page.locator("span.k:text-is('Health') + span input").first
    health.fill("60")
    health.press("Enter")
    time.sleep(2)
    picker.first.scroll_into_view_if_needed()
    time.sleep(1)
    page.screenshot(path=os.path.join(out, "after_r19_tournament.png"))
    page.locator(".po-opt:has-text('Lit shot damage')").first.scroll_into_view_if_needed()
    time.sleep(1)
    page.screenshot(path=os.path.join(out, "after_r19_tournament_fight.png"))
    st = json.load(open(os.path.join(project, ".staged_changes.json"), encoding="utf-8"))["battle"]
    print("staged: health", st.get("health"), "tour_set health", (st.get("tour_set") or {}).get("health"), flush=True)


def r18(api, page, project, out, prefix):
    """Round 18: the battle page's fight card and what follows it (before), then the Allies and tournament card,
    both ticked, and the Allies dialog with an ally set to come in on the Action button (after)."""
    api("playopts.open_sub", "battle")
    time.sleep(3)
    fight = page.locator(".po-opt:has-text('Fighter size')").first
    fight.scroll_into_view_if_needed()
    page.mouse.wheel(0, 400)
    time.sleep(1)
    page.screenshot(path=os.path.join(out, "%s_r18_battle.png" % prefix))
    if prefix != "after":
        return
    card = page.locator(".po-opt:has(.hd .h2:has-text('Allies and tournament'))").first
    card.scroll_into_view_if_needed()
    for label in ("Allies", "Tournament"):
        card.locator("label.chk:has-text('%s')" % label).first.click()
        time.sleep(1.5)
    card.scroll_into_view_if_needed()
    time.sleep(1)
    page.screenshot(path=os.path.join(out, "after_r18_card.png"))
    card.locator("button", has_text="Allies").first.click()
    time.sleep(2)
    page.screenshot(path=os.path.join(out, "after_r18_allies.png"))
    dlg = page.locator(".modal").last
    selects = dlg.locator("select")
    print("ally dialog selects:", selects.count(), flush=True)
    if selects.count() >= 2:
        selects.nth(1).select_option("action")
        time.sleep(1.5)
        page.screenshot(path=os.path.join(out, "after_r18_allies_action.png"))
    st = json.load(open(os.path.join(project, ".staged_changes.json"), encoding="utf-8"))["battle"]
    print("staged:", {k: st.get(k) for k in ("allies_on", "tournament")},
          "allies P1:", [(a.get("name"), a.get("kind"), a.get("trigger")) for a in st.get("allies", [[]])[0]],
          flush=True)


def roundtrip(api, page, project, scratch, out):
    """Round 8: Save to a file, back to the preset with the files gone, Load from a file - all through the page."""
    import wave
    import zipfile
    page.keyboard.press("Escape")                       # the Fighters window the shots above left open
    time.sleep(1)
    wav = os.path.join(scratch, "select.wav")
    with wave.open(wav, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(b"\0\0\0\0" * 44100)
    staged = os.path.join(project, ".staged_changes.json")
    battle = lambda: json.load(open(staged, encoding="utf-8")).get("battle", {})      # noqa: E731
    api("playopts.battle_set", "title", "MONSTER MASH")
    api("playopts.battle_set", "rounds.2.bonus3", 1)
    api("agent.use_files", [wav])
    api("playopts.battle_file", "music.select", "music")
    time.sleep(2)
    saved = os.path.join(scratch, "Monster Mash.padbattle")
    page.locator("button", has_text="Save to a file").first.scroll_into_view_if_needed()
    api("agent.use_files", [saved])
    page.locator("button", has_text="Save to a file").first.click()
    time.sleep(3)
    print("saved:", os.path.isfile(saved), sorted(zipfile.ZipFile(saved).namelist()) if os.path.isfile(saved) else "",
          flush=True)
    api("playopts.battle_reset")
    for f in os.listdir(os.path.join(project, "battle")):
        os.remove(os.path.join(project, "battle", f))
    time.sleep(2)
    b0 = battle()
    print("after reset: title=%r music=%r on=%r" % (b0.get("title"), b0.get("music"), b0.get("on")), flush=True)
    page.screenshot(path=os.path.join(out, "after_battle_reset.png"))
    api("agent.use_files", [saved])
    page.locator("button", has_text="Load from a file").first.click()
    time.sleep(3)
    b1 = battle()
    print("after load: title=%r music=%r bonus3=%r on=%r files=%r" % (
        b1.get("title"), b1.get("music"), b1.get("rounds", [{}] * 3)[2].get("bonus3"), b1.get("on"),
        os.listdir(os.path.join(project, "battle"))), flush=True)
    page.locator("button", has_text="Save to a file").first.scroll_into_view_if_needed()
    time.sleep(1)
    page.screenshot(path=os.path.join(out, "after_battle_loaded.png"))


if __name__ == "__main__":
    main()
