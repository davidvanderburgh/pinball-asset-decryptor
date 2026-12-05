"""PAD-1923 (PR #71) proof shots: the Service menu map's Adjustments -> Machine Settings line.

    python scripts/shot_pad1923.py <repo to run> <out dir> --prefix before|after [--source <project>]

Opens a scratch copy of a stock Godzilla project (the PAD-1911 harness), presses Example layout so Machine Settings
has folders under it, and shoots the whole map to <prefix>_svcmenu_root_line.png.
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
import shot_pad1911 as base  # noqa: E402


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    source = (sys.argv[sys.argv.index("--source") + 1] if "--source" in sys.argv
              else os.path.expandvars(r"%USERPROFILE%\OneDrive\Desktop\godzilla"))
    os.makedirs(out, exist_ok=True)
    webui_shot.REPO = repo
    work = os.path.join(out, "scratch_" + prefix)

    def shoot(page, api):
        page.locator("button", has_text="Example layout").first.click()
        time.sleep(4)
        board = page.locator("svg.mm-wires").first.locator("xpath=..")
        board.scroll_into_view_if_needed()
        time.sleep(0.7)
        board.screenshot(path=os.path.join(out, "%s_svcmenu_root_line.png" % prefix))
        print("hier path:", page.locator(".mm-hier").first.get_attribute("d"), flush=True)

    base.run(repo, base.scratch_project(source, os.path.join(work, "godzilla_stock")), shoot)


if __name__ == "__main__":
    main()
