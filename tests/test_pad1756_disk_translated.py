"""PAD-1756: Manage disk space reads in German (and Spanish, French).

PAD-1753 left English in the window: the tile amounts' "of", the disk
labels, Move to another drive, the clean-up / give-back summary line.  The
page translates text by the catalogs (core/i18n.js; webui/i18n.py is its
twin), so each text the window really composes is run through the catalog
here, line by line as the page does, and must come out with no English
sentence left (paths and numbers stay what they are).
"""

import re
import time

import pytest

from pinball_decryptor.core import space_keeper, wsl_place
from pinball_decryptor.webui import i18n
from pinball_decryptor.webui import shellx_disk

GB = 2 ** 30
LANGS = ("de", "es", "fr")
PATH = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\|/[\w.-]+/)")


def _lines(text):
    """The page looks a multi-line text up a line at a time, and never a path."""
    for line in text.split("\n"):
        s = i18n.normalize(line)
        if s and not PATH.match(s) and re.search(r"[A-Za-z]{2}", s):
            yield s


def _all_translated(code, text):
    cat = i18n.catalog(code)
    left = [s for s in _lines(text) if cat.lookup(s) is None]
    assert not left, "%s lacks %r" % (code, left)
    return [cat.lookup(s) for s in _lines(text)]


@pytest.mark.parametrize("code", LANGS)
def test_summary_line_translates(code):
    now = time.time()
    st = {"checked": now - 2 * 3600, "freed_total": 31 * GB,
          "last": {"at": now - 2 * 3600, "count": 3, "freed": 4 * GB},
          "giveback": {"at": now - 3 * 3600, "freed": 23 * GB, "disks": []},
          "giveback_total": 48 * GB}
    out = _all_translated(code, space_keeper.summary(st, now))
    assert "ago" not in out[0] and "Gave" not in out[0]
    if code == "de":
        assert out[0].startswith("Letzte Bereinigung vor 2 Stunden: 3 Elemente")
        assert "an Windows zurückgegeben, vor 3 Stunden (48.0 GiB insgesamt)." in out[0]
    # one item, days ago, checked since, turned off
    st = {"checked": now - 3600, "last": {"at": now - 4 * 86400, "count": 1,
                                          "freed": GB},
          "auto": False}
    _all_translated(code, space_keeper.summary(st, now))
    _all_translated(code, space_keeper.summary({"checked": now - 600}, now))


def test_dates_are_days_not_an_english_month():
    now = time.time()
    assert space_keeper._when(now - 2 * 86400, now) == "2 days ago"
    assert space_keeper._when(now - 37 * 3600, now) == "2 days ago"
    assert space_keeper._when(now - 30 * 3600, now) == "30 hours ago"
    assert space_keeper._when(now - 86400 * 40, now) == "40 days ago"


@pytest.mark.parametrize("code", LANGS)
def test_disk_labels_and_move_confirm_translate(code):
    labels = ["the app's Linux (PAD-Runtime)", "your Linux, Ubuntu, that the app uses",
              "the emulators' data disk", "the Spike 2 card store",
              "the Spike 2 card cache"]
    for lbl in labels:
        _all_translated(code, shellx_disk._cap(lbl))
    # the confirm as disk_move composes it: a name a line, then its paths
    confirm = (
        "Move to %s (%s)?\n\n%s\n\n• WSL will be shut down, and "
        "the app holds it off until the move is done: close any "
        "running extract, build or emulator first.\n• Copying %s "
        "can take a while.\n• Close Docker Desktop and any Linux "
        "terminal windows first: they start WSL again and keep its "
        "disk in use.%s\n\nContinue?" % (
            "E:", "40.0 GiB", "\n".join(
                "%s\n    %s  →  %s" % (shellx_disk._cap(lbl), r"C:\x\%d.vhdx" % n,
                                       r"E:\pinball_decryptor\%d" % n)
                for n, lbl in enumerate(labels[:2])),
            "40.0 GiB",
            "\n• %s stays on %s: %s." % ("the Spike 2 card store", "C:",
                                          wsl_place.SLOW_WHY % "E:")))
    out = _all_translated(code, confirm)
    if code == "de":
        assert out[0] == "Nach E: verschieben (40.0 GiB)?"
        assert out[1] == "Das Linux der App (PAD-Runtime)"
    moved = "Moved to %s:\n\n%s\n\nThe app uses them there from now on." % (
        "E:", "\n".join("%s\n    %s" % (shellx_disk._cap(lbl), r"E:\pinball_decryptor\x")
                        for lbl in labels[:3]))
    _all_translated(code, moved)


@pytest.mark.parametrize("code", LANGS)
def test_card_rows_and_freed_lines_translate(code):
    for row in ("Godzilla_LE_1_05   last booted 2026-11-30 12:00",
                "Venom_PRO_0_95   never booted",
                "JP_1_13   unfinished copy",
                "Elvira_3_LE_0_98   last booted 2026-11-30 12:00   (image rebuilt since: never used again)",
                "Elvira_3_LE_0_98   never booted   (image deleted or renamed)",
                "Godzilla_LE_1_05   last booted 2026-11-30 12:00   IN USE"):
        out = _all_translated(code, row)
        assert "booted" not in out[0] and "copy" not in out[0]
    for msg in ("Freed 3.0 GiB inside WSL: it goes back to Windows by itself once "
                "nothing is running, or now with Reclaim space to Windows, under "
                "The app's Linux.",
                "Freed 5.0 GiB (3.0 GiB inside WSL: that goes back to Windows by "
                "itself once nothing is running, or now with Reclaim space to "
                "Windows, under The app's Linux).",
                "Freed 5.0 GiB."):
        _all_translated(code, msg)


def test_tile_hands_the_page_its_numbers():
    bar = shellx_disk.DiskMixin._bar(
        "wsl", "WSL disk", "WSL disk", {"used": 120 * GB, "total": 196 * GB,
                                       "free": 67 * GB, "pct": 61})
    assert bar["amount"] == "120.00 GiB of 196.00 GiB"
    assert (bar["used"], bar["total"]) == ("120.00 GiB", "196.00 GiB")
    bare = shellx_disk.DiskMixin._bar("x", "X", "X")
    assert bare["used"] == bare["total"] == ""
