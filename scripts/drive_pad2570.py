"""PAD-2570: drive a blocks mode's full screen and Save as text in the real page and check them.

    python scripts/drive_pad2570.py <repo to run> stern [edit|views]
    python scripts/drive_pad2570.py <repo to run> jjp <JJP image> [edit|views]

edit: covering, scrolling, menus, a drag, the text file and Escape. views: every tab, narrow windows, light theme.
Neither named: both. Prints ok / FAIL a line per check; exit 1 when one fails. Runs can go side by side. Nothing is built.
"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_pad2268 as S  # noqa: E402
import shot_pad2570 as T  # noqa: E402
import webui_shot  # noqa: E402

BAD = []
BOX = """(q) => { const e = document.querySelector(q); if (!e) return null; const r = e.getBoundingClientRect();
  return [r.left, r.top, r.right, r.bottom].map(Math.round); }"""


def ok(what, good, got=""):
    print("ok  " if good else "FAIL", what, "" if good else got, flush=True)
    if not good:
        BAD.append(what)


def main():
    from playwright.sync_api import sync_playwright
    repo, maker = os.path.abspath(sys.argv[1]), sys.argv[2]
    part = sys.argv[-1] if sys.argv[-1] in ("edit", "views") else ""
    saved = tempfile.mkdtemp(prefix="pad2570-saved-")
    S.LAUNCHER = S.LAUNCHER.replace("sys.exit(host.main())", """import os
from pinball_decryptor.webui import compat
compat.filedialog.asksaveasfilename = lambda **k: os.path.join(r'%s', k["initialfile"])
sys.exit(host.main())""" % saved.replace("%", "%%"))
    api, url, _project, _settings = S.serve(repo)
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1400, "height": 1000})
            page.set_default_timeout(8000)
            page.on("pageerror", lambda e: ok("no page error", False, str(e)))
            if maker == "stern":
                S.open_blocks(page, api, url, T.long_program(S.PROGRAM))
            else:
                T.open_jjp(page, api, url, sys.argv[3])
            wait = lambda s=0.4: time.sleep(s)                                             # noqa: E731
            btn = lambda n: page.get_by_role("button", name=n, exact=True).first           # noqa: E731
            tab = lambda n: (page.get_by_role("tab", name=n, exact=True).first.click(), wait(1))  # noqa: E731
            isfull = lambda: page.locator(".bk-full").count() == 1                         # noqa: E731
            box = lambda q: page.evaluate(BOX, q)                                          # noqa: E731
            top = lambda: page.evaluate("document.querySelector('.bk-ws').scrollTop")      # noqa: E731

            def covers(w, h, what):
                got = box(".bk-full")
                ok("%s covers the window" % what, got == [0, 0, w, h], got)
                hit = page.evaluate("""() => [[3, 3], [innerWidth - 3, 3], [3, innerHeight - 3], [innerWidth - 3, innerHeight - 3]]
                    .every(([x, y]) => document.elementFromPoint(x, y).closest('.bk-full'))""")
                ok("%s is on top in every corner" % what, hit)
                side = page.evaluate("""() => { const f = document.querySelector('.bk-full');
                    return Math.max(f.scrollWidth - innerWidth, ...[...f.querySelectorAll('.btn, [role=tab]')].filter((b) => !b.closest('.bd'))
                        .map((b) => b.getBoundingClientRect().right - innerWidth)); }""")
                ok("%s has nothing past its right edge" % what, side <= 0, side)

            room = lambda: (lambda b: min(b[3], page.viewport_size["height"]) - b[1])(box(".bk-ws"))  # noqa: E731
            page.locator(".bk-foldx").nth(1).click(); wait()
            shut, was = page.locator(".bk-shut").count(), room()
            btn("Full screen").click(); wait(0.6)
            covers(1400, 1000, "full screen")
            print("     room for the blocks: %d -> %d px" % (was, room()))
            ok("the blocks get the window", room() > 800, room())
            pal, ws = box(".bk-palette"), box(".bk-ws")
            ok("the palette runs to the bottom beside them", pal[3] >= 995 and pal[2] <= ws[0] + 1, (pal, ws))
            ok("the folds are kept", page.locator(".bk-shut").count() == shut)
            page.evaluate("document.querySelector('.bk-ws').scrollTop = 500"); wait()
            ok("the blocks scroll by themselves", top() == 500 and box(".bk-palette") == pal, top())
            if part != "views":
                # menus and boxes come up over it and take their own Escape
                page.locator(".bk-ws .bk-gap button, .bk-ws .bk-add").first.evaluate("(e) => e.scrollIntoView({block: 'center'})")
                page.locator(".bk-ws .bk-add, .bk-ws .bk-gap button").first.click(); wait()
                m = page.locator(".menu").first
                ok("an add menu opens on top", m.count() == 1 and m.evaluate(
                    "(e) => { const r = e.getBoundingClientRect(); return e.contains(document.elementFromPoint(r.left + 20, r.top + 12)); }"))
                page.keyboard.press("Escape"); wait()
                ok("its Escape closes only the menu", page.locator(".menu").count() == 0 and isfull())
                # a drag from the palette
                n = page.locator(".bk-ws .bk").count()
                page.locator(".bk-pal", has_text="Score points").first.scroll_into_view_if_needed()
                page.evaluate("document.querySelector('.bk-scripts .bk').scrollIntoView({block: 'center'})"); wait()
                page.locator(".bk-pal", has_text="Score points").first.drag_to(page.locator(".bk-scripts .bk").first); wait(1)
                ok("a palette block is dragged in", page.locator(".bk-ws .bk").count() == n + 1, (n, page.locator(".bk-ws .bk").count()))
                btn("Undo").click(); wait()
                ok("Undo takes it back", page.locator(".bk-ws .bk").count() == n)
                # the text file
                btn("Save as text…").click(); wait(1.5)
                files = os.listdir(saved)
                said = open(os.path.join(saved, files[0]), encoding="utf-8").read() if files else ""
                ok("Save as text writes the mode", len(files) == 1 and files[0].lower() == "monster rush.txt" and said.count("too slow") == 3, (files, said[:200]))
                print("     | " + "\n     | ".join(said.splitlines()[:8]))
                ok("it says so on top", page.locator(".toasts").get_by_text("Saved", exact=False).count() > 0)
            if part != "edit":
                # every other view, full
                tabs = [t.strip() for t in page.locator('.bk-full [role="tab"]').all_inner_texts()]
                for t in tabs[1:]:
                    tab(t)
                    got = page.evaluate("""() => { const f = document.querySelector('.bk-full'); if (!f) return 'left';
                        const b = f.querySelector(':scope > .bd'); let room = b.scrollHeight <= b.clientHeight + 1;
                        const o = getComputedStyle(b).overflowY; return room || o !== 'hidden' ? '' : 'cut off'; }""")
                    ok("%s stays full, all of it reachable" % t, got == "" and btn("Leave full screen").is_visible(), got)
                tab("Blocks")
                for w, h in ((1000, 700), (760, 900), (420, 800)):
                    page.set_viewport_size({"width": w, "height": h}); wait(0.8)
                    covers(w, h, "%dx%d" % (w, h))
                    ok("%dx%d leaves the blocks room" % (w, h), room() > 200 and btn("Leave full screen").is_visible(), room())
                    if os.environ.get("PAD2570_SHOTS"):
                        page.screenshot(path=os.path.join(os.environ["PAD2570_SHOTS"], "%s_%d.png" % (maker, w)))
                page.set_viewport_size({"width": 1400, "height": 1000}); wait(0.8)
                page.evaluate("document.documentElement.classList.add('light')"); wait()
                bg = page.evaluate("getComputedStyle(document.querySelector('.bk-full')).backgroundColor")
                ok("light theme: a solid light page", bg.startswith("rgb(") and min(int(x) for x in bg[4:-1].split(",")) > 200, bg)
                page.evaluate("document.documentElement.classList.remove('light')")
            # out: Escape, then the button
            page.keyboard.press("Escape"); wait()
            ok("Escape leaves", not isfull() and btn("Full screen").is_visible())
            ok("the folds are still kept", page.locator(".bk-shut").count() == shut)
            btn("Full screen").click(); wait(); btn("Leave full screen").click(); wait()
            ok("the button leaves", not isfull())
            btn("Full screen").click(); wait(); page.reload(); S.ready(page); page.wait_for_selector(".bk-pal", timeout=60000)
            ok("a reload opens beside the list", not isfull())
    finally:
        webui_shot.stop_all()
    sys.exit(1 if BAD else 0)


if __name__ == "__main__":
    main()
