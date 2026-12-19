"""PAD-2204: two things the Editions and Music Mode walk on WD Remastered LE 0.95 found the app's own code getting wrong.

- The Service menu tab's Machine Settings list left out the pages a Spike 3 game fills as it runs (Device Enables,
  Coil Settings, Audio Content): the program's table gives them no rows, yet the machine lists them. The rig's
  Machine Settings screen on 0.95 lists nine pages; Wireless Audio Devices, empty too, is not one of them.
- Try it staged the grown game program without its execute bit on a Linux disk.
"""
import os
from types import SimpleNamespace

import pytest

from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import service_menu as SM
from pinball_decryptor.plugins.stern import spike3_modes as S3M

NAMES = {8: "Machine Operation", 9: "Device Enables", 10: "Coil Settings", 11: "LCD/Lamp", 12: "Audio Settings",
         13: "Audio Content", 14: "Audio Configuration", 15: "Wireless Audio Devices", 16: "Attract Mode",
         17: "Test Menu Settings"}
#: WD Remastered LE 0.95's Machine Settings screen on the rig (edmusproof's frames)
SCREEN = ["Machine Operation", "Device Enables", "Coil Settings", "LCD/Lamp", "Audio Settings", "Audio Content",
          "Audio Configuration", "Attract Mode", "Test Menu Settings"]


def _table(cats):
    return SimpleNamespace(records=[(c, MS.KIND_ADJUSTMENT, i) for i, c in enumerate(cats)])


def test_spike3_lists_the_pages_the_game_fills():
    t = SimpleNamespace(wide=True, elem=0)
    got = SM._machine_pages(t, _table([8, 11, 12, 14, 16, 17]), NAMES)
    assert [NAMES[c] for c in got] == SCREEN


def test_spike2_still_lists_pages_by_their_rows():
    t = SimpleNamespace(wide=False, elem=0)
    assert SM._machine_pages(t, _table([8, 11, 13, 16, 17]), NAMES) == [8, 11, 13, 16, 17]
    assert SM._machine_pages(t, _table([8, 11]), None) == [8, 11]


def test_wd_095_program_lists_what_the_machine_shows():
    progs = os.environ.get("PAD_S3_PROGRAMS", "")
    path = os.path.join(progs, "walking_dead_remastered_le-0.95.game")
    if not (progs and os.path.isfile(path)):
        pytest.skip("PAD_S3_PROGRAMS has no walking_dead_remastered_le-0.95.game")
    with open(path, "rb") as f:
        out = SM.pages(f.read(), [])
    assert out["machine_list"] == SCREEN


def test_try_it_program_is_staged_executable(tmp_path, monkeypatch):
    prog = tmp_path / "grown.game"
    prog.write_bytes(b"\x7fELF")
    scene = tmp_path / "scene.bin"
    scene.write_bytes(b"x")
    modes = {}
    real = os.chmod
    monkeypatch.setattr(S3M.os, "chmod", lambda p, m: (modes.__setitem__(os.path.basename(p), m), real(p, m)))
    plan = SimpleNamespace(jobs=[("assets/a.bin", str(scene))], program=str(prog), target="/games/game")
    assert S3M.stage_try_it_scenes(plan, str(tmp_path / "files")) == 2
    assert modes == {"w1": 0o755}                       # the program, not the scene
    lines = (tmp_path / "files" / S3M.GAMES_PATCH / "patches").read_text().split()
    assert lines == ["assets/a.bin|whole|w0|", "game|whole|w1|"]
