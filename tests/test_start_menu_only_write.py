"""Simon (2026-12-20, the Godzilla Pro 1.17 proof): a project whose only change is the start menu - PRACTICE MODE or a
start menu row ticked on the Service menu tab, or a start menu laid out on the Start menu tab - is a change of its
own. The Write took it as "nothing to write" and gave back the stock card."""

import json
import os

from pinball_decryptor.plugins.stern import engine


def _project(tmp_path, sidecar):
    with open(os.path.join(str(tmp_path), ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump(sidecar, f)
    return str(tmp_path)


def test_nothing_ticked_is_not_due(tmp_path):
    assert not engine._start_menu_due(_project(tmp_path, {}))


def test_practice_mode_alone_is_due(tmp_path):
    assert engine._start_menu_due(_project(tmp_path, {"service_menu": {"on": ["mode_select"]}}))


def test_a_start_menu_row_alone_is_due(tmp_path):
    assert engine._start_menu_due(_project(tmp_path, {"service_menu": {"on": ["menu_countdown"]}}))


def test_another_row_alone_is_not_due(tmp_path):
    assert not engine._start_menu_due(_project(tmp_path, {"service_menu": {"on": ["game_history"]}}))


def test_the_check_counts_it():
    # both "nothing to write" checks in the Write ask it
    import inspect
    src = inspect.getsource(engine)
    assert src.count("_start_menu_due(assets_dir)") == 2
