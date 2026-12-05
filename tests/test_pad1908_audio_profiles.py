"""PAD-1908: audio profiles - named sets of loudness and EQ, picked on the machine with AUDIO PROFILE."""
import json
import os

import pytest

from pinball_decryptor.plugins.stern import audio_profiles as APr
from pinball_decryptor.plugins.stern import sound_modes as SMo

REL = "audio/idx0001 - Jackpot.wav"


def test_clean_needs_two_profiles_and_trims_names():
    assert APr.clean(None) is None
    assert APr.clean({"names": ["Only one"]}) is None
    prof = APr.clean({"names": ["  Standard   Audio ", "x" * 50, 7], "shown": 9,
                      "sets": {"2": {"levels": {REL: 30}}, "bad": {}, "5": {}}})
    assert prof["names"] == ["Standard Audio", "x" * APr.NAME_MAX, ""]
    assert prof["shown"] == 1                       # out of range: profile 1
    assert sorted(prof["sets"]) == [2, 3]           # profile 1 is the sidecar's own keys
    assert prof["sets"][2]["levels"][REL] == 12     # clamped to the tab's range
    assert APr.menu_names(prof)[2] == APr.default_name(3)
    assert APr.clean({"names": ["n"] * 20})["names"] == ["n"] * APr.MAX


@pytest.mark.parametrize("n", [1, 3])
def test_combined_mode_round_trips(n):
    seen = set()
    for p in range(1, APr.MAX + 1):
        for m in range(1, n + 1):
            c = APr.combined(p, m, n)
            assert APr.split(c, n) == (p, m)
            seen.add(c)
    assert len(seen) == APr.MAX * n
    assert APr.combined(1, 2, n if n > 1 else 2) == 2      # profile 1 is the music modes as they were


def test_expand_adds_only_the_sounds_a_profile_changes(tmp_path):
    src = tmp_path / "mine.wav"
    src.write_bytes(b"RIFF")
    staged = {"audio": {REL: str(src), "audio/idx0002.wav": str(src)},
              "audio_levels": {REL: 2},
              APr.STAGED_KEY: {"names": ["Standard", "Pinwoofer"],
                               "sets": {"2": {"levels": {REL: 5, "audio/idx0002.wav": 0}}}}}
    modes = SMo.Modes()
    logged = []
    assert APr.expand(modes, staged, str(tmp_path), lambda *a: logged.append(a)) == 2
    # no music modes: profile 2 is mode 2, and only Jackpot differs from profile 1
    assert modes.slots == {REL: {2: str(src)}}
    assert modes.levels[REL][2] == 5
    assert modes.count == 0 and modes.swaps
    assert modes.profile_of(2) == (2, 1)
    assert modes.profile_names == ["Standard", "Pinwoofer"]
    assert "Audio profiles: 2" in logged[0][0]


def test_expand_without_profiles_changes_nothing(tmp_path):
    modes = SMo.Modes()
    assert APr.expand(modes, {"audio_levels": {REL: 3}}, str(tmp_path)) == 0
    assert not modes.slots and not modes.swaps


def test_cfg_profile_line_and_repoint(tmp_path):
    text = SMo.cfg_text(0x1000, 0, [], False, profile=(0, 3, 1))
    assert "profile\t0x00000000\t3\t1" in text.splitlines()
    assert "profile" not in SMo.cfg_text(0x1000, 0, [], False)
    from pinball_decryptor.plugins.stern import engine as E
    cfg = tmp_path / "sounds.cfg"
    cfg.write_text(text, encoding="utf-8", newline="\n")
    assert E._profile_in(str(cfg))
    E._point_profile_cfg(str(cfg), 0x7A4E78)
    assert "profile\t0x007a4e78\t3\t1" in cfg.read_text(encoding="utf-8").splitlines()
    E._point_profile_cfg(str(cfg), None)             # no row on the card: profile 1 plays
    assert not E._profile_in(str(cfg))
    assert not E._profile_in(str(tmp_path / "missing.cfg"))


def test_menu_row_registered():
    from pinball_decryptor.plugins.stern import engine as E
    from pinball_decryptor.plugins.stern import menu_settings as MS
    from pinball_decryptor.plugins.stern import service_menu as SvM
    assert MS.AUDIO_PROFILE == "audio_profile"
    assert "audio_profile" in SvM.OFF_KEYS and "audio_profile" in SvM.ENGINE_ORDER
    job = E._AudioProfileMenu(["Standard", "Pinwoofer"], lambda *a: None)
    assert job.KEY == "audio_profile" and job.count == 2


def test_service_menu_wants_the_row_only_with_profiles(tmp_path):
    from pinball_decryptor.plugins.stern import service_menu as SvM
    from pinball_decryptor.core import staged_changes
    proj = str(tmp_path)
    keys = lambda off=False: [w[0] for w in SvM.wanted(proj, honour_off=off)]  # noqa: E731
    assert "audio_profile" not in keys()
    staged_changes.save(proj, {APr.STAGED_KEY: {"names": ["A", "B"]}})
    assert "audio_profile" in keys()
    assert "audio_profile" not in keys(True)            # unticked on the Service menu tab by default


# -- the Audio tab ---------------------------------------------------------------------------------

def _sidecar(folder):
    with open(os.path.join(folder, ".staged_changes.json"), encoding="utf-8") as f:
        return json.load(f)


def test_tab_profiles_switch_and_keep_profile_1_in_the_sidecar(tmp_path):
    from tests.test_webui_audio import _open, _project as _tab_project, _wait
    from tests.webui_harness import web_app
    folder = _tab_project(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        _open(w, folder)
        assert w.state("audio")["profiles"] is None
        w.call("audio.set_level", REL, 2)
        assert w.call("audio.profile_add") is True
        assert w.state("audio")["profiles"]["shown"] == 2
        w.call("audio.set_level", REL, 6)
        assert w.call("audio.profile_rename", 2, "  Pinwoofer   Audio ") is True
        data = _sidecar(folder)
        assert data["audio_levels"][REL] == 2                    # profile 1, though profile 2 is shown
        assert data["audio_profiles"]["names"] == ["Profile A", "Pinwoofer Audio"]
        assert data["audio_profiles"]["sets"]["2"]["levels"][REL] == 6
        assert data["audio_profiles"]["shown"] == 2
        assert w.call("audio.profile_select", 1) is True
        assert _wait(w, lambda: w.state("audio")["profiles"]["shown"] == 1)
        assert w.window.service("audio")._level[REL] == 2
        w.answers.append("yes")
        assert w.call("audio.profile_delete", 2) is True         # deletable while profile 1 is shown
        assert "audio_profiles" not in _sidecar(folder)
        assert w.state("audio")["profiles"] is None


def test_log_lines_name_a_profile_record_by_its_settings(monkeypatch):
    monkeypatch.setattr(SMo, "PROFILE_LAYOUT", (6, 2))
    assert SMo.when(12) == "while AUDIO PROFILE is 2 and MUSIC MODE is 6"
    assert SMo.when(7) == "while AUDIO PROFILE is 2"
    assert SMo.when(6) == "while MUSIC MODE is 6"                     # profile 1's own music mode
    assert SMo.what(REL, 12, "Stoner Rock, audio profile 2 B").startswith("idx0001 - Jackpot.wav's file for music mode 6")
    assert SMo.tag(REL, 12).endswith("(audio profile 2, mode 6)")
    SMo.load(None)
    assert SMo.PROFILE_LAYOUT is None and SMo.when(12) == "while MUSIC MODE is 12"


# -- moving mods to another game version, and comparing two folders ---------------------------------

def test_transfer_takes_each_profiles_settings_to_where_the_sound_went(tmp_path):
    from pinball_decryptor.core import mod_transfer, staged_changes
    from tests.test_pad494_mod_routes import BOC, TITLE, _extract
    src, tgt = tmp_path / "old", tmp_path / "new"
    _extract(src, {"audio/idx0001.wav": TITLE, "audio/idx0002.wav": BOC})
    _extract(tgt, {"audio/idx0001.wav": BOC, "audio/idx0007.wav": TITLE})   # the title moved
    eq = {"ls_g": 4.0}
    staged_changes.save(str(src), {
        "audio": {"audio/idx0001.wav": r"C:\m\title.wav"},
        "audio_levels": {"audio/idx0001.wav": 2},
        "sound_modes": {"names": ["", "Orchestral"],
                        "slots": {"audio/idx0002.wav": {"2": r"C:\m\boc.wav"}}},
        APr.STAGED_KEY: {"names": ["Standard", "Pinwoofer"], "shown": 2,
                         "sets": {"2": {"levels": {"audio/idx0001.wav": -6},
                                        "eq": {"audio/idx0001.wav": eq},
                                        "mode_levels": {"audio/idx0002.wav": {"2": -4}}}}}})
    staged_changes.save(str(tgt), {APr.STAGED_KEY: {"names": ["Cabinet", "Sub"],
                                                    "sets": {"2": {"levels": {"audio/idx0009.wav": 3}}}}})
    plan = mod_transfer.plan_transfer(str(src), str(tgt))
    mod_transfer.apply_transfer(str(src), str(tgt), plan)
    got = staged_changes.load(str(tgt))
    prof = got[APr.STAGED_KEY]
    assert prof["names"] == ["Cabinet", "Sub"]                      # the target's own names win
    two = prof["sets"]["2"]
    assert two["levels"] == {"audio/idx0009.wav": 3, "audio/idx0007.wav": -6}
    assert two["eq"]["audio/idx0007.wav"] == eq
    assert two["mode_levels"] == {"audio/idx0001.wav": {"2": -4}}  # BOC moved to idx 1
    assert got["audio_levels"] == {"audio/idx0007.wav": 2}          # profile 1 as before


def test_carry_into_a_target_without_profiles_and_drop_rel():
    raw = {"names": ["A", "B", "C"], "sets": {"3": {"levels": {REL: 4}}}}
    out = APr.carry(raw, None, {REL: ["audio/idx0005.wav"]})
    assert out["names"] == ["A", "B", "C"] and out["shown"] == 1
    assert out["sets"]["3"]["levels"] == {"audio/idx0005.wav": 4}
    assert APr.carry(None, None, {}) is None
    assert APr.drop_rel(out, "audio/idx0005.wav")["sets"]["3"]["levels"] == {}


def test_folder_compare_names_the_profiles():
    from pinball_decryptor.core import folder_compare as FC
    rows = FC._setting_rows("audio_profiles", None, {"names": ["Standard", ""]})
    assert rows == [("Audio: profiles", "none -> Standard, Profile B")]
