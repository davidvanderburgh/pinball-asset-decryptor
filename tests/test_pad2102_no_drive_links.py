"""PAD-2102: PAD shares no Google Drive or Google Docs links. A player's table
in someone's personal Drive folder (Msaint30's TMNT LE with Glider) is theirs,
not PAD's to hand out, so no file PAD ships may carry such a link."""

import os
import re
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "spike2_emu", "vpx"))
# built in pieces so this file does not match itself; a host's bare name is no link (core/custom_games.py names the
# hosts it refuses)
LINK = re.compile(r"(drive|docs)\.google" + r"\.com/|drive\.usercontent\.google" + r"\.com/|goo\.gl/", re.I)


def _tracked():
    try:
        out = subprocess.run(["git", "-C", ROOT, "ls-files", "-z"], capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("needs a git checkout")
    return [f for f in out.decode("utf-8", "replace").split("\0") if f]


def test_no_file_carries_a_google_drive_link():
    hits = []
    for rel in _tracked():
        path = os.path.join(ROOT, rel)
        try:
            if os.path.getsize(path) > 20 * 1024 * 1024:
                continue
            data = open(path, "rb").read()
        except OSError:
            continue
        if b"\0" in data[:4096]:
            continue
        for n, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
            if LINK.search(line):
                hits.append("%s:%d" % (rel, n))
    assert not hits, hits


def test_the_glider_table_row_has_no_link():
    vs = pytest.importorskip("vpxsetup")
    row = {r["title"]: r for r in vs.known_tables("")}["turtles_le_glider"]
    assert row["url"] == "" and row["where"] == ""
