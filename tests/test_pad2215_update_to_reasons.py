"""PAD-2215: after PAD-2208 eyeamred2u still saw no Update to on their Godzilla multi-boot row.  The button hid
when the card wasn't read since the app started, when the row had no project, and when the row's card file was
a single game while the machine runs a multi-boot card.  Now the waiting update is remembered, and the button
shows greyed out with the reason when it can't run."""
import types

import pinball_decryptor.plugins.stern.manufacturer  # noqa: F401 - registers Stern's machine kind
from pinball_decryptor.core import machines
from pinball_decryptor.core.machine_survey import stern_update
from pinball_decryptor.webui import shellx_machines
from pinball_decryptor.webui.machine_card_view import update_words
from pinball_decryptor.webui.shellx_machines import machine_waiting, update_why, waiting_of

SEC = {"sternupd": ["godzilla_le-1_17_0_spike2.spk"], "guarded": ["yes"]}


def _row(**kw):
    r = dict(id="m1", mfr="stern", game="godzilla_le", version=[1, 16, 0], newer="", address="10.0.0.5",
             multi=True, project="", project_missing=False, card_missing=False, noun="card image", waiting=None)
    r.update(kw)
    return r


def _view(kind="menu", sec=SEC):
    return {"game_dir": "godzilla_le", "kind": kind, "stern_update": update_words(stern_update(sec))}


def test_saved_update_offers_update_to_after_a_restart():
    saved = waiting_of(_view())
    assert saved["build"] == [1, 17, 0] and saved["game"] == "godzilla_le" and saved["multi"] is True
    (r,) = machine_waiting([_row(waiting=saved)], {})
    assert r["newer"] == "1.17" and r["update_why"] == ""


def test_a_fresh_read_wins_over_the_saved_one():
    saved = waiting_of(_view())
    # read again this session: nothing waiting any more
    (r,) = machine_waiting([_row(waiting=saved)], {"10.0.0.5": _view(sec={})})
    assert r["newer"] == ""
    assert waiting_of(_view(sec={})) is None


def test_set_waiting_stores_and_clears():
    settings = {}
    m = machines.add(settings, "C:/cards/godzilla.img", {}, "Godzilla", "stern")
    w = waiting_of(_view())
    assert machines.set_waiting(settings, m["id"], w) is True
    assert machines.set_waiting(settings, m["id"], dict(w, seen="2030-01-01")) is False   # same update
    assert machines.get(settings, m["id"])["waiting"]["build"] == [1, 17, 0]
    assert machines.set_waiting(settings, m["id"], None) is True
    assert "waiting" not in machines.get(settings, m["id"])
    assert machines.set_waiting(settings, m["id"], None) is False


def test_single_game_file_for_a_multi_boot_machine_says_so():
    (r,) = machine_waiting([_row(multi=False, project="C:/p/gz")], {"10.0.0.5": _view()})
    assert r["card_mismatch"] and "multi-boot card image with Change card" in r["update_why"]
    # remembered too
    (r,) = machine_waiting([_row(multi=False, project="C:/p/gz", waiting=waiting_of(_view()))], {})
    assert r["card_mismatch"]


def test_reasons():
    assert update_why(_row(newer="1.17")) == ""                                   # multi-boot: no project needed
    assert "no project" in update_why(_row(newer="1.17", multi=False))
    assert update_why(_row(newer="1.17", multi=False, project="C:/p/gz")) == ""
    assert "no project" in update_why(_row(newer="1.17", multi=False, project="C:/p/gz", project_missing=True))
    assert "can't find" in update_why(_row(newer="1.17", card_missing=True))
    assert update_why(_row(multi=False)) == ""                                    # nothing newer: no reason
    # a single-game machine with a single-game file is no mismatch
    (r,) = machine_waiting([_row(multi=False, project="C:/p/gz")], {"10.0.0.5": _view(kind="game")})
    assert not r.get("card_mismatch") and r["update_why"] == ""


def test_card_read_remembers_on_linked_rows():
    settings = {}
    m = machines.add(settings, "C:/cards/godzilla.img", {}, "Godzilla", "stern")
    saved = []
    host = types.SimpleNamespace(app=types.SimpleNamespace(_settings=settings, _save_settings=lambda: saved.append(1)))
    host._mach_settings = lambda: settings
    host._mach_save = lambda: saved.append(1)
    # linked by its game (link_network), not by a stored address
    host._mach_last = ([_row(id=m["id"])], False, [])
    shellx_machines.MachinesMixin._mach_remember_waiting(host, "10.0.0.5", _view())
    assert machines.get(settings, m["id"])["waiting"]["build"] == [1, 17, 0]
    assert host._mach_last[0][0]["waiting"]["build"] == [1, 17, 0] and saved
