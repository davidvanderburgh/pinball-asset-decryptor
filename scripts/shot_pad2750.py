"""PAD-2750 screenshots: the "New trophy" form for a game that is not Stern's.

    python scripts/shot_pad2750.py <repo> <out-dir> <before|after> [maker] [dark]"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad2608 as S  # noqa: E402
import webui_shot  # noqa: E402


def main():
    from playwright.sync_api import sync_playwright
    repo, out, prefix = sys.argv[1:4]
    maker = sys.argv[4] if len(sys.argv) > 4 else "jjp"
    os.makedirs(out, exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch, sync_playwright() as p:
        _proc, url, api = S.serve(repo, scratch)
        try:
            api("ui.pick_manufacturer", maker)
            api("network.phone_set", True)
            page = S.app_page(p, url, 1000)
            page.set_default_timeout(8000)
            api("ui.select_tab", "network")
            page.wait_for_selector(".sub-tile")
            api("network.open_sub", "trophies")
            page.wait_for_selector(".goto-net-trophies")
            page.get_by_role("button", name="New trophy").click()
            what = page.get_by_label("What earns it").first
            what.wait_for()
            page.get_by_placeholder("Half a billion").fill("Kaiju tamer")
            what.evaluate("(e) => { e.size = e.options.length; e.style.height = 'auto'; }")     # the whole list, in a still
            page.wait_for_timeout(300)
            page.screenshot(path=os.path.join(out, "%s_trophy-kinds.png" % prefix))
            what.evaluate("(e) => { e.size = 0; e.style.height = ''; }")
            what.select_option("mode")
            page.get_by_placeholder("The mode's name").fill("Pirate Attack")
            page.mouse.move(1200, 900)
            page.wait_for_timeout(500)
            page.screenshot(path=os.path.join(out, "%s_trophy-mode.png" % prefix))
            print(webui_shot.state(url)["network"]["trophies"]["won"] if prefix == "before" else "", flush=True)
        finally:
            webui_shot.stop_all()


if __name__ == "__main__":
    main()
