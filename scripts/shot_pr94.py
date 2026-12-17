"""PR #94 (PAD-2196) proof shots: a Stern update waiting on a machine, as My machines shows it.

    python scripts/shot_pr94.py <repo to run> <out dir> <prefix> <card image (WSL path)>

The PR #87 rig (``shot_pr87.py``): a real Stern card attached READ-ONLY in WSL's Ubuntu stands in for a machine
behind an SSH server on 127.0.0.1, and only the card survey's own scripts run against it.  The stand-in adds what
a machine with a waiting download would print in the survey's PR #94 sections: Godzilla 1.17's ``.spk`` in
``/connectivity/update``, the update guard in place, the game's automatic install off and the guard's last log
line.  A survey without those sections (main) is passed on unchanged.  Writes:

* ``<prefix>my_machines.png``   My machines (the row's summary);
* ``<prefix>onboard_info.png``  the machine's Onboard Image Information, with the Stern update box after;
* ``<prefix>getting_started.png`` Getting started, with the help link to the new page after.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pr87  # noqa: E402

WAITING = {
    "@@sternupd\n": "godzilla_le-1_17_0_spike2.spk\n",
    "@@guarded\n": "yes\n",
    "@@guardlog\n": "Thu Dec 17 12:36:56 UTC 2026 a Stern update is downloaded and waiting: "
                    "INSTALL twice in the service menu installs it\n",
    "@@autooff\n": "yes\n",
}

_from_card = shot_pr87.StandIn.from_card


def from_card(self, out):
    out = _from_card(self, out)
    for head, lines in WAITING.items():
        out = out.replace(head, head + lines, 1)
    return out


shot_pr87.StandIn.from_card = from_card
shot_pr87.NAME = "Garage Godzilla"
shot_pr87.SEED = shot_pr87.SEED.replace('game="turtles_le"', 'game="godzilla_le"')

_screenshot_done = []


def _patch_playwright():
    """After the onboard shot, open Getting started from the top bar's ? menu and shoot it too."""
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import Page

    shot = Page.screenshot

    def screenshot(page, *a, **kw):
        r = shot(page, *a, **kw)
        path = kw.get("path") or ""
        if path.endswith("onboard_info.png") and not _screenshot_done:
            _screenshot_done.append(path)
            url = page.url.split("#", 1)[0]
            shot_pr87.webui_shot.api(url, "shellx.machines_close")
            shot_pr87.webui_shot.api(url, "shellx.getting_started_open")
            page.reload()
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_selector("[aria-label='Getting started']", timeout=20000)
            page.locator(".sx-gs-guide").last.scroll_into_view_if_needed()   # the guide links, under the tiles
            page.wait_for_timeout(1500)
            shot(page, path=path.replace("onboard_info.png", "getting_started.png"))
        return r
    Page.screenshot = screenshot


if __name__ == "__main__":
    _patch_playwright()
    shot_pr87.main()
