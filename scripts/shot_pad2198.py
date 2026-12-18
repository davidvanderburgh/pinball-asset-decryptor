"""PAD-2198 proof shot: the Stern update box on an older PAD card (automatic install still on), as eyeamred2u saw it.

    python scripts/shot_pad2198.py <repo to run> <out dir> <prefix> <card image (WSL path)>

The PR #94 rig (``shot_pr94.py``) with the game's automatic install NOT turned off, so the box shows the lines a
card written before PR #94 gets.  Writes ``<prefix>onboard_info.png`` (and the rig's other shots).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pr94  # noqa: E402

shot_pr94.WAITING["@@autooff\n"] = "no\n"
shot_pr94.WAITING["@@guardlog\n"] = ("Thu Dec 17 12:36:56 UTC 2026 a Stern update is downloaded: not installed, "
                                      "this card is updated with PAD\n")

if __name__ == "__main__":
    shot_pr94._patch_playwright()
    shot_pr94.shot_pr87.main()
