"""PR #93 (PAD-2190) proof shots: the Themes tab, the Service menu's THEMES row, the Video tab's video looks.

    python scripts/shot_pr93.py <repo to run> <out dir> --prefix before|after [--source <project>]

A scratch copy of a stock Godzilla project (the PAD-1911 harness's files) with two themes, "Standard" and "Mono"
(theme 2: a black and white video look), and Themes and Image Set ticked on the Service menu tab. Shots:
<prefix>_themes.png (the Themes tab; before PR #93 there is none, so the Images tab where image sets lived),
<prefix>_svcmenu.png (the Look & Sound rows) and <prefix>_video.png (the top of the Video tab).
"""
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
import shot_pad1911 as base  # noqa: E402

BW = {"name": "Black and white", "saturation": 0.0}


def _layout():
    return {
        "service_menu": {"on": ["themes", "image_set"]},
        "scene_variants": {"names": ["Standard", "Mono"], "on": True, "video_on": [2]},
        "file_color_profiles_videos": {"@2:theme video": BW},
    }


def _staged(repo):
    """The sidecar keys as this checkout names them (main has no video look key)."""
    sys.path.insert(0, repo)
    from pinball_decryptor.plugins.stern import scene_variants as SV
    lay = _layout()
    lay[SV.STAGED_KEY] = lay.pop("scene_variants")
    try:
        from pinball_decryptor.core import colour_profile as cp
        key = cp.FILE_PROFILES_KEY["videos"]
        prof = cp._profile_dict(cp.Profile(**BW))
        lay[key] = {SV.video_key(2): prof}
    except (AttributeError, ImportError, KeyError):
        pass
    lay.pop("file_color_profiles_videos", None)
    return lay


def _clip(page, out, name, loc, above=40, height=560):
    loc.evaluate("e => e.scrollIntoView({block: 'start'})")
    page.mouse.move(5, 5)
    page.wait_for_timeout(800)
    b = loc.bounding_box()
    page.screenshot(path=os.path.join(out, name),
                    clip={"x": 0, "y": max(0, b["y"] - above), "width": 1440, "height": height})


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    source = (sys.argv[sys.argv.index("--source") + 1] if "--source" in sys.argv
              else os.path.expandvars(r"%USERPROFILE%\OneDrive\Desktop\godzilla"))
    work = sys.argv[sys.argv.index("--work") + 1] if "--work" in sys.argv else out
    os.makedirs(out, exist_ok=True)
    webui_shot.REPO = repo
    project = base.scratch_project(source, os.path.join(work, "scratch_" + prefix, "godzilla_stock"),
                                   staged=_staged(repo))
    import site
    import tempfile
    scratch = tempfile.mkdtemp(prefix="pr93-")
    proc, url = webui_shot.start_server(base.settings_for(project, os.path.dirname(project)), scratch,
                                        extra_env={"PYTHONPATH": repo + os.pathsep + site.getusersitepackages()})
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            box = {}

            def opener():
                try:
                    box["r"] = webui_shot.api(url, "ui.call_back", "on_open_recent_project", project)
                except Exception as e:  # noqa: BLE001
                    box["e"] = repr(e)
            t = threading.Thread(target=opener, daemon=True)
            t.start()
            t0 = time.time()
            while t.is_alive() and time.time() - t0 < 90:
                page.wait_for_timeout(1000)
            print("open project:", str(box)[:200], flush=True)
            # the Themes tab (after), or the Images tab where image sets were (before)
            has_themes = page.locator('[data-tab="themes"], #tab-themes').count() > 0 or prefix == "after"
            webui_shot.api(url, "ui.select_tab", "themes" if has_themes else "images")
            page.wait_for_timeout(8000)
            page.screenshot(path=os.path.join(out, prefix + "_themes.png"))
            # the Service menu tab: the Look & Sound rows
            webui_shot.api(url, "ui.select_tab", "svcmenu")
            page.wait_for_selector(".sm-board-card", timeout=120000)
            page.wait_for_timeout(6000)
            row = page.get_by_text("Look & Sound", exact=True).first
            if row.count():
                _clip(page, out, prefix + "_svcmenu.png", row, above=60, height=640)
            else:
                page.screenshot(path=os.path.join(out, prefix + "_svcmenu.png"))
            # the Video tab's top
            webui_shot.api(url, "ui.select_tab", "video")
            page.wait_for_timeout(8000)
            page.screenshot(path=os.path.join(out, prefix + "_video.png"))
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
