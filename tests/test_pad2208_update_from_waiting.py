"""PAD-2208: a Stern update the machine downloaded and holds puts Update to on its My machines row, even with the
daily game-code check off (eyeamred2u's Godzilla multi-boot row showed "Stern 1.17 waiting" and no Update to)."""
import pinball_decryptor.plugins.stern.manufacturer  # noqa: F401 - registers Stern's machine kind
from pinball_decryptor.core.machine_survey import stern_update
from pinball_decryptor.webui.machine_card_view import update_words
from pinball_decryptor.webui.shellx_machines import machine_waiting

SEC = {"sternupd": ["godzilla_le-1_17_0_spike2.spk"], "guarded": ["yes"]}


def _row(**kw):
    r = dict(id="m1", mfr="stern", game="godzilla_le", version=[1, 16, 0], newer="", address="10.0.0.5")
    r.update(kw)
    return r


def _views(game_dir="godzilla_le", sec=SEC):
    return {"10.0.0.5": {"game_dir": game_dir, "stern_update": update_words(stern_update(sec))}}


def test_survey_keeps_the_update_numbers():
    assert stern_update(SEC)["build"] == [1, 17, 0]
    assert update_words(stern_update(SEC))["build"] == [1, 17, 0]
    assert stern_update(SEC)["game"] == "godzilla_le"


def test_the_download_names_its_game_over_the_running_one():
    # a multi-boot card running another of its games still offers Update to for the game the download is for
    (r,) = machine_waiting([_row()], _views(game_dir="jurassic_park_le"))
    assert r["newer"] == "1.17"
    other = {"sternupd": ["jurassic_park_le-1_17_0_spike2.spk"]}
    assert machine_waiting([_row()], _views(sec=other))[0]["newer"] == ""


def test_waiting_update_offers_update_to():
    (r,) = machine_waiting([_row()], _views())
    assert r["newer"] == "1.17" and r["newer_from"] == "machine"


def test_other_edition_of_the_same_game_counts():
    # a multi-boot card holding the LE and the Pro may run either
    (r,) = machine_waiting([_row(game="godzilla_pro")], _views())
    assert r["newer"] == "1.17"


def test_left_alone_when_not_newer_or_another_game_or_unread():
    assert machine_waiting([_row(version=[1, 17, 0])], _views())[0]["newer"] == ""
    assert machine_waiting([_row()], {})[0]["newer"] == ""
    assert machine_waiting([_row(address="")], _views())[0]["newer"] == ""
    assert machine_waiting([_row(mfr="jjp")], _views())[0]["newer"] == ""


def test_daily_check_wins_and_rows_are_not_changed_in_place():
    row = _row(newer="1.18")
    assert machine_waiting([row], _views())[0]["newer"] == "1.18"
    plain = _row()
    machine_waiting([plain], _views())
    assert plain["newer"] == ""
