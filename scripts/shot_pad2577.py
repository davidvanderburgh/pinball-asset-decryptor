"""PAD-2577 shots: the Themes tab of the makers whose themes got dates.

    python scripts/shot_pad2577.py <repo to run> <out dir> --prefix before|after --projects <dir> [--only <name>]

shot_pad2497.py with other projects, and dates on the themes: Winter 1 December to 31 December, Black and white on one
day inside them."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_pad2497 as S  # noqa: E402

S.SHOTS = {"themes-bof": ("bof_labyrinth", "bof", "themes", 0), "themes-ap": ("ap_houdini", "ap", "themes", 0),
           "themes-pb": ("pb_abba", "pb", "themes", 0)}
_staged = S.staged


def staged(project):
    out = _staged(project)
    out["scene_variants"]["dates"] = {"2": {"from": "12-01", "to": "12-31"}, "3": {"from": "12-24", "to": "12-24"}}
    return out


S.staged = staged
if __name__ == "__main__":
    S.main()
