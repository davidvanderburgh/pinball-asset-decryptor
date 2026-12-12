"""PAD-2074: Pokemon LE and Pro 0.88 (Spike 3) - the Pikachu up post, the Meowth balloon, the shaker and the Action
button in custom modes.

The ports carry the shaker (shaker_lines.py now reads 64-bit programs), the Meowth balloon as a toy any mode may move
(`value meowth_balloon_modes 1`: made from the game's own process at its next bus call, put back by the game's own
settle when the mode ends, the ball drains or the game tilts) and the Pikachu up post as a held coil (board node 9
coil 6). A mode file's `toy start|shot|end <toy> <move> [mask]` lines move a toy; the Modes tab offers a move as the
mode starts and one on every hit of a shot. Button shots reach a Spike 3 port only when its build is proven.
"""
import importlib.util
import pathlib
import types

from pinball_decryptor.plugins.stern import cabinet_buttons as CB
from pinball_decryptor.plugins.stern import mode_project as MP

ROOT = pathlib.Path(__file__).resolve().parents[1]
SDK = ROOT / "tools" / "spike2_emu" / "modes" / "sdk"
PORTS = SDK / "ports" / "spike3"
EDITIONS = ("pokemon_le", "pokemon_pro")


def _port(ed):
    return (PORTS / ("%s-0.88.port" % ed)).read_text(encoding="utf-8")


def _lines(text, kind, name):
    return [ln.split() for ln in text.splitlines() if ln.split()[:2] == [kind, name]]


def _profile():
    shots = [("Left orbit", 0x40000), ("Action button", 1 << 63)]
    return types.SimpleNamespace(
        label="Pokemon LE 0.88", shots=shots,
        mode_toys=(("meowth_balloon", "Meowth balloon", ("down", "up")),),
        mask=lambda names: sum(m for n, m in shots if n in names))


def test_ports_carry_the_three_mechanisms_on_both_editions():
    for ed in EDITIONS:
        t = _port(ed)
        for site in ("shake", "shake_stop", "drive_left", "meowth_balloon_down", "meowth_balloon_up"):
            assert _lines(t, "site", site), (ed, site)
        assert _lines(t, "value", "shake_drive")[0][2] == "7"
        assert _lines(t, "text", "toys")[0][2:] == ["meowth_balloon"]
        assert _lines(t, "text", "meowth_balloon_actions")[0][2:] == ["down", "up"]
        assert _lines(t, "value", "meowth_balloon_modes")[0][2] == "1"
        assert _lines(t, "value", "meowth_balloon_from_process")[0][2] == "1"
        assert _lines(t, "value", "meowth_balloon_holder")[0][2] == "0x68"
        assert _lines(t, "text", "held_coils")[0][2:] == ["pikachu_post"]
        # group 8 index 6 in the device table is board node 9 (the balloon motor, group 8 index 7, runs as node 9
        # coil 7 on the rig's bus)
        assert _lines(t, "text", "pikachu_post_drive")[0][2:4] == ["9", "6"]


def test_balloon_stop_switches_are_the_same_on_both_editions():
    for ed in EDITIONS:
        t = _port(ed)
        down = int(_lines(t, "value", "meowth_balloon_down_arg")[0][2], 0)
        up = int(_lines(t, "value", "meowth_balloon_up_arg")[0][2], 0)
        assert down == up + 1          # MEOWTH UP then MEOWTH DOWN, right after the Meowth hit opto


def test_shaker_reader_knows_a_64_bit_program(tmp_path):
    spec = importlib.util.spec_from_file_location("shaker_lines", SDK / "shaker_lines.py")
    sl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sl)
    a64 = tmp_path / "a64.game"
    a64.write_bytes(b"\x7fELF\x02\x01\x01" + b"\0" * 11 + b"\xb7\x00" + b"\0" * 44)
    arm = tmp_path / "arm.game"
    arm.write_bytes(b"\x7fELF\x01\x01\x01" + b"\0" * 11 + b"\x28\x00" + b"\0" * 32)
    assert sl.is_a64(str(a64))
    assert not sl.is_a64(str(arm))


def test_button_shots_on_spike3_only_when_proven():
    shots = [("Left orbit", 0x40000)]
    _s, none = CB.with_button_shots(shots, "pokemon_le", "a64")
    assert none == ()
    _s, named = CB.with_button_shots(shots, "pokemon_le", "a64", proven=True)
    assert named == tuple(n for n, *_r in CB.offered("pokemon_le"))[:len(named)] and named


def test_toy_moves_validate_and_make_lines():
    p = _profile()
    spec = types.SimpleNamespace(toy_moves=[["meowth_balloon", "down", "start", ""],
                                            ["meowth_balloon", "up", "shot", "Action button"]])
    assert MP.validate_toy_moves(spec, p) == []
    assert MP.toy_move_lines(spec, p) == ["toy            start meowth_balloon down",
                                          "toy            shot meowth_balloon up 0x8000000000000000"]
    bad = types.SimpleNamespace(toy_moves=[["meowth_balloon", "sideways", "start", ""],
                                           ["meowth_balloon", "up", "shot", "Nowhere"],
                                           ["pikachu", "up", "start", ""]])
    out = MP.validate_toy_moves(bad, p)
    assert len(out) == 3 and "sideways" in out[0] and "Nowhere" in out[1] and "pikachu" in out[2]
    assert len(MP.validate_toy_moves(types.SimpleNamespace(toy_moves=[["meowth_balloon", "up", "start", ""]] * 5), p)) == 1


def test_toy_moves_dropped_on_a_title_without_the_toy():
    p = types.SimpleNamespace(label="X", shots=[], mode_toys=(), mask=lambda n: 0)
    assert MP._toy_moves_kept([["meowth_balloon", "down", "start", ""]], p) == []


def test_modes_tab_rows_round_trip():
    from pinball_decryptor.webui.tabs.modes import ModesTab
    toy = ("meowth_balloon", "Meowth balloon", ("down", "up"))
    tab = types.SimpleNamespace(_mode_toy=lambda: toy)
    f = {}
    spec = types.SimpleNamespace(toy_moves=[["meowth_balloon", "down", "start", ""],
                                            ["meowth_balloon", "up", "shot", "Action button"]])
    ModesTab._load_toys(tab, f, spec)
    assert f == {"toy_on_start": True, "toy_move_start": "down", "toy_on_shot": True, "toy_move_shot": "up",
                 "toy_shot": "Action button"}
    tab.f = f
    assert ModesTab._collect_toys(tab) == spec.toy_moves
    empty = {}
    ModesTab._load_toys(tab, empty, types.SimpleNamespace(toy_moves=[]))
    assert empty["toy_on_start"] is False and empty["toy_move_start"] == "down" and empty["toy_move_shot"] == "up"


def test_runtime_and_mode_file_know_toy_moves():
    rt = (SDK / "pad_mode_runtime.c").read_text(encoding="utf-8")
    mf = (SDK / "mode_file.c").read_text(encoding="utf-8")
    assert "toy_owed_run(1)" in rt and "toy_put_back(" in rt and "toy_holder(" in rt
    assert "static int toy_line(" in mf and "TOY_AT_SHOT" in mf


def test_profiles_offer_the_proven_mechanisms():
    from pinball_decryptor.plugins.stern import mode_project as MP
    for ed in ("le", "pro"):
        p = MP.profile_from_port(str(PORTS / ("pokemon_%s-0.88.port" % ed)))
        assert p.can("coils") and p.can("shaker")
        assert [n for n, _ in p.held_coils] == ["pikachu_post"]
        assert [t[0] for t in p.mode_toys] == ["meowth_balloon"]
        assert "Action button" in [n for n, _ in p.shots]
