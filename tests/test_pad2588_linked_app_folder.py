"""PAD-2588: the app reached through a linked folder (the Mac app: Contents/Frameworks links to Contents/Resources) knows
the same games as one that is not, and the Attract tab names a game it knows whose build it does not."""
import json
import os
import subprocess
import sys

import pytest

from pinball_decryptor.plugins.stern import attract_items as AI

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CODE = """
import json, sys
from pinball_decryptor.plugins.stern import mode_project as MP
assert MP.__file__.startswith(sys.argv[1]), MP.__file__
card, prof = MP.project_profile(sys.argv[2], probe=True)
print(json.dumps([sorted(MP.profiles()), card.game_dir, prof.key if prof else None]))
"""


def _link(link):
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(ROOT, link)          # a symlink takes a right most accounts do not have
    else:
        os.symlink(ROOT, link)


def _project(folder, version):
    os.makedirs(folder)
    with open(os.path.join(folder, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": os.path.join(folder, "gone.raw"), "card_version": version,
                   "stock": {"sidx": "jurassic_park_le-%s.sidx" % version.replace(".", "_")}}, f)
    return folder


def _ask(root, project, home):
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([root] + [p for p in sys.path if p and p != ROOT]),
               PYTHONDONTWRITEBYTECODE="1")
    out = subprocess.run([sys.executable, "-c", CODE, root, project], cwd=str(home), env=env, capture_output=True,
                         text=True, timeout=300)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_every_game_is_known_through_a_linked_folder(tmp_path):
    link = str(tmp_path / "Frameworks")
    try:
        _link(link)
    except OSError as e:
        pytest.skip("no links here: %s" % e)
    try:
        proj = _project(str(tmp_path / "jp"), "1.16.0")
        linked, plain = _ask(link, proj, tmp_path), _ask(ROOT, proj, tmp_path)
    finally:
        os.rmdir(link) if os.name == "nt" else os.unlink(link)      # the link only, never what it leads to
    assert linked == plain
    assert linked[1:] == ["jurassic_park_le", "jurassic_park_le_1_16"] and len(linked[0]) > 50


def test_a_known_game_of_an_unknown_build_is_named(tmp_path):
    why = AI.no_title(_project(str(tmp_path / "jp"), "0.01.0"))
    assert "Jurassic Park LE" in why and "cannot tell which game" not in why


def test_a_folder_with_no_card_is_still_no_game(tmp_path):
    assert AI.no_title(str(tmp_path)) == AI.NO_TITLE
