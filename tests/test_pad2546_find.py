"""PAD-2546: Find anything (Ctrl+K). One box finds any sound, video, picture, text line, setting, tab or menu action and goes
to it. The matching is tested bare; the rest runs in the real app, in a real browser, on a made-up 8,400-file project."""
import json
import os
import re
import sys
import time

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import shot_pad2546 as S  # noqa: E402
import webui_shot  # noqa: E402

from pinball_decryptor.webui import find_index as F  # noqa: E402

JS = os.path.join(REPO, "pinball_decryptor", "webui", "static", "js")


def _hits(groups, kind):
    return next((g for g in groups if g["kind"] == kind), {"total": 0, "hits": []})


# ------------------------------------------------------------------ matching
def _e(label, detail="", more="", kind="audio"):
    return F.entry(kind, F.TABS.get(kind, "defaults"), label, label, detail, more)


def test_every_word_counts_in_any_order_and_accents_do_not():
    rows = [_e("idx1 - The dragon is awake"), _e("Dragon ramp"), _e("Pokémon center", kind="image")]
    names = lambda q: [h.label for g in F.search(rows, q) for h in g["hits"]]
    assert names("awake DRAG") == ["idx1 - The dragon is awake"]
    assert names("pokemon") == ["Pokémon center"]
    assert names("dragon castle") == [] and names("castle dragon") == [] and names("   ") == []


def test_the_closest_name_comes_first():
    rows = [_e("snapdragon"), _e("x", more="dragon"), _e("the dragon"), _e("dragon")]
    assert [h.label for h in F.search(rows, "dragon")[0]["hits"]] == ["dragon", "the dragon", "snapdragon", "x"]


def test_a_kind_shows_a_few_and_counts_them_all():
    g, = F.search([_e("jackpot %03d" % i) for i in range(300)], "jackpot")
    assert g["total"] == 300 and len(g["hits"]) == F.PER_KIND


def test_every_place_named_in_the_page_is_drawn_by_a_page():
    with open(os.path.join(JS, "core", "find_places.js"), encoding="utf-8") as f:
        src = f.read()
    names = set(re.findall(r'(?:po|net)\("\w*", "([\w-]+)"', src))
    sels = {"goto-" + n for n in names} | {x[1:] for x in re.findall(r'at\("\w+", "(\.[\w-]+)"', src)}
    assert len(sels) > 40
    pages = ""
    for n in os.listdir(os.path.join(JS, "tabs")):
        if n.endswith(".js"):
            with open(os.path.join(JS, "tabs", n), encoding="utf-8") as f:
                pages += f.read()
    # some are made: "goto-" + goto, "dflt-card-" + key
    gone = [s for s in sorted(sels) if s not in pages and not re.search(
        r'["\'`=]%s\b' % re.escape(s.replace("goto-", "", 1) if s.startswith("goto-") else s.replace("dflt-card-", "", 1)), pages)]
    assert not gone


# ------------------------------------------------------------------ the app
@pytest.fixture(scope="module")
def app(tmp_path_factory):
    scratch = str(tmp_path_factory.mktemp("PAD-2546"))
    project = S.make_project(os.path.join(scratch, "Dragon Castle"))
    other = S.make_project(os.path.join(scratch, "Other"), 6, 1, 3, 10)
    os.replace(os.path.join(other, "video", "dragon_awakes_000.mp4"), os.path.join(other, "video", "zebra_000.mp4"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": os.path.join(scratch, "godzilla_le-1_17_0.raw"), "manufacturer": "stern"}, f)
    proc, url = S.serve(REPO, scratch, project)
    url_ = type("App", (), {"url": url, "project": project, "other": other})()
    url_.call = lambda name, *a: webui_shot.api(url, name, *a)
    yield url_
    proc.kill()
    proc.wait(10)


def _wait(what, seconds=30):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        got = what()
        if got:
            return got
        time.sleep(0.1)
    raise AssertionError("timed out")


def _state(app, ns):
    return webui_shot.state(app.url)[ns]


def _read(app):
    app.call("find.open")
    _wait(lambda: not _state(app, "find")["building"])


def _find(app, q, kind):
    return _hits(app.call("find.search", q), kind)


def test_what_a_tab_never_opened_offers_is_known(app):
    """First to open the box after the start: no settings tab was shown yet."""
    assert not {x["key"] for x in _state(app, "playopts").get("subs") or []}
    _read(app)
    assert {"handicap", "coop"} <= {x["key"] for x in _state(app, "playopts")["subs"]}
    assert {"feed", "lights", "league"} <= {x["key"] for x in _state(app, "network")["subs"]}


def test_8400_rows_answer_in_under_a_fifth_of_a_second(app):
    _read(app)
    took = []
    for q in ("dragon", "a", "ramp bonus", "head dragon", "nothing like it", "e"):
        best = []                                           # of three: a busy PC slows one reading, a slow search slows all
        for _ in range(3):
            t = time.perf_counter()
            _find(app, q, "image")
            best.append(time.perf_counter() - t)
        took.append(min(best))
    print("search over the web, ms:", [round(1000 * t) for t in took])
    assert sum(_find(app, q, k)["total"] for q, k in (("idx", "audio"), (".mp4", "video"), (".png", "image"))) == 7400
    assert max(took) < 0.2


@pytest.mark.parametrize("kind,words,tab", [
    ("audio", "castle gates open", "audio"), ("video", "dragon awakes", "video"), ("image", "dragon head", "images"),
    ("text", "castle bonus", "text")])
def test_going_to_a_row_opens_its_tab(app, kind, words, tab):
    _read(app)
    app.call("ui.select_tab", "extract")
    hit = _find(app, words, kind)["hits"][0]
    app.call("find.go", kind, hit["key"])
    _wait(lambda: _state(app, "shell")["tab"] == tab)


def test_an_edited_line_is_found_by_its_new_words(app):
    p = os.path.join(app.project, "text", "strings.tsv")
    with open(p, encoding="utf-8") as f:
        was = f.read()
    try:
        with open(p, "w", encoding="utf-8") as f:
            f.write(was.replace("game\tJACKPOT LIT\t", "game\tJACKPOT LIT\tGIRAFFE LIT"))
        _read(app)
        assert _find(app, "giraffe", "text")["total"] == 1
    finally:
        with open(p, "w", encoding="utf-8") as f:
            f.write(was)
        _read(app)


@pytest.fixture(scope="module")
def browser():
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    sync = pytest.importorskip("playwright.sync_api")
    pw, b = sync.sync_playwright().start(), None
    for how in ({}, {"channel": "msedge"}, {"channel": "chrome"}):
        try:
            b = pw.chromium.launch(headless=True, **how)
            break
        except Exception:                               # noqa: BLE001 - the next one
            continue
    if b is None:
        pw.stop()
        pytest.skip("no browser for playwright")
    yield b
    b.close()
    pw.stop()


@pytest.fixture(scope="module")
def page(app, browser):
    pg = browser.new_page(viewport={"width": 1360, "height": 850})
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    S.ready(pg, app.url)
    yield pg
    assert not errors


IN_VIEW = """() => { const r = document.querySelector('.tbl .tr.sel'); if (!r) return '';
  const a = r.getBoundingClientRect(), b = r.parentElement.closest('.tbl').getBoundingClientRect();
  return a.top >= b.top - 1 && a.bottom <= b.bottom + 1 ? r.innerText : ''; }"""


@pytest.mark.parametrize("start,words,kind,says", [
    ("extract", "castle gates open", "audio", "castle gates"), ("audio", "dragon awakes", "video", "dragon_awakes"),
    ("video", "dragon head", "image", "dragon_head"), ("playopts", "enter initials", "text", "ENTER YOUR INITIALS")])
def test_enter_goes_to_the_row_from_any_tab(app, page, start, words, kind, says):
    app.call("ui.select_tab", start)
    page.wait_for_timeout(400)
    S.ask(page, words)
    first = page.locator(".find-row.on")
    assert first.get_attribute("data-kind") == kind
    page.keyboard.press("Enter")
    page.wait_for_function("(w) => ((%s)()).includes(w)" % IN_VIEW, arg=says, timeout=15000)
    assert page.locator(".find-in").count() == 0


def test_a_filter_that_hides_the_row_is_cleared(app, page):
    app.call("ui.select_tab", "images")
    page.wait_for_selector(".tbl .tr")
    page.locator('.page input[placeholder^="Search"]').first.fill("comet")
    page.wait_for_timeout(600)
    S.ask(page, "dragon head")
    page.keyboard.press("Enter")
    page.wait_for_function("(w) => ((%s)()).includes(w)" % IN_VIEW, arg="dragon_head", timeout=15000)


def test_enter_waits_for_a_match_that_is_not_read_yet(app, page):
    p = os.path.join(app.project, "text", "strings.tsv")
    with open(p, encoding="utf-8") as f:
        was = f.read()
    app.call("ui.select_tab", "extract")
    try:
        S.ask(page, "okapi")
        assert page.locator(".find-row").count() == 0
        page.keyboard.press("Enter")
        page.wait_for_timeout(300)
        assert page.locator(".find-in").count() == 1 and _state(app, "shell")["tab"] == "extract"
        with open(p, "w", encoding="utf-8") as f:
            f.write(was.replace("game\tJACKPOT LIT\t", "game\tJACKPOT LIT\tOKAPI LIT"))
        _read(app)
        _wait(lambda: _state(app, "shell")["tab"] == "text")
        assert page.locator(".find-in").count() == 0
    finally:
        with open(p, "w", encoding="utf-8") as f:
            f.write(was)
        _read(app)
        page.keyboard.press("Escape")


def _keystroke_to_list(page):
    S.ask(page, "drago")
    ms = page.evaluate("""() => new Promise((done) => { const i = document.querySelector('.find-in'), l = document.querySelector('.modal.find');
      const t = performance.now(); new MutationObserver(() => { if (document.querySelector('.find-row mark')?.textContent.length === 6)
        requestAnimationFrame(() => done(performance.now() - t)); }).observe(l, { childList: true, subtree: true, characterData: true });
      i.value = 'dragon'; i.dispatchEvent(new Event('input', { bubbles: true })); })""")
    page.keyboard.press("Escape")
    return ms


def test_typing_to_list_takes_under_a_fifth_of_a_second(app, page):
    took = []                                               # the best of five: a busy PC slows one reading, a slow list slows all
    while len(took) < 5 and (not took or min(took) >= 200):
        took.append(_keystroke_to_list(page))
    print("keystroke to list: %s ms" % ", ".join("%d" % ms for ms in took))
    assert min(took) < 200


def test_only_tabs_and_settings_this_maker_shows(app, page):
    S.ask(page, "emulate")
    tabs = [r.get_attribute("data-key") for r in page.locator('.find-row[data-kind="tab"]').all()]
    page.keyboard.press("Escape")
    shown = {t["ns"] for t in _state(app, "shell")["tabs"] if t["visible"]}
    assert set(tabs) <= shown


def test_a_page_of_a_tab_never_opened_is_found(app, page):
    app.call("ui.select_tab", "extract")
    S.ask(page, "league night")
    page.locator('.find-row[data-kind="setting"]').first.click()
    _wait(lambda: _state(app, "shell")["tab"] == "network" and _state(app, "network")["sub"] == "league")


def test_the_british_spelling_finds_a_setting(app, page):
    S.ask(page, "colour ranges")
    assert page.locator('.find-row[data-kind="setting"]').count() == 1
    page.keyboard.press("Escape")


def test_a_setting_an_action_and_a_tab_are_found(app, page):
    app.call("ui.select_tab", "extract")
    S.ask(page, "color ranges")
    page.locator('.find-row[data-kind="setting"]').first.click()
    page.wait_for_selector(".cp-ranges.goto-flash", timeout=10000)
    S.ask(page, "report a problem")
    assert page.locator(".find-row.on").get_attribute("data-kind") == "action"
    page.keyboard.press("Escape")
    S.ask(page, "defaults")
    page.locator('.find-row[data-kind="tab"]').first.click()
    page.wait_for_function("document.querySelector('.find-in') === null")


def test_escape_gives_the_keyboard_back(app, page):
    app.call("ui.select_tab", "text")
    page.wait_for_selector(".tbl .tr")
    box = page.locator('.page input[placeholder^="Search"]').first
    box.focus()
    S.ask(page, "dragon")
    page.keyboard.press("Escape")
    assert box.evaluate("(e) => document.activeElement === e")
    page.keyboard.press("Control+k")
    page.wait_for_selector(".find-in")
    page.keyboard.press("Control+k")
    page.wait_for_selector(".find-in", state="detached")


def test_the_video_mode_editor_keeps_its_own_list():
    with open(os.path.join(JS, "core", "find.js"), encoding="utf-8") as f:
        assert 'document.querySelector(".vme")' in f.read()


def test_another_projects_rows_never_come_back(app):
    """Last: it leaves the app on the other project."""
    _read(app)
    assert _find(app, "dragon awakes", "video")["total"] == 1
    _switch(app)
    app.call("find.open")
    assert _find(app, "dragon awakes", "video")["total"] == 0
    _wait(lambda: not _state(app, "find")["building"])
    assert _find(app, "dragon awakes", "video")["total"] == 0 and _find(app, "zebra", "video")["total"] == 1


def _switch(app):
    from pinball_decryptor.core import project_file
    project_file.save(project_file.anchor_path(app.other), manufacturer_key="stern", paths={"write_assets": app.other}, extract_options={})
    app.call("ui.call_back", "on_open_recent_project", app.other)
    _wait(lambda: app.other.lower().replace("\\", "/") in json.dumps(_state(app, "write")).lower().replace("\\\\", "/"))
