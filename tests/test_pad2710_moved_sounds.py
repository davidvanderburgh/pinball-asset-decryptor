"""PAD-2710: "See it in the game" plays a replaced sound from the record it moved to.

A sound replaced by one of another length plays from a record of its own, and the stock record's audio
comes out of the card's sound file. Asked for by its stock key, the game played hiss (Godzilla Pro 1.17)."""
import json
import os

import pytest

from pinball_decryptor.core import see_in_game as SIG
from pinball_decryptor.plugins.stern import emulator_log as EL
from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern import see_in_game as SSG
from pinball_decryptor.webui import see_in_game as WSG

OLD, NEW, QUIET = "7c87b3a5bf000000", "7a4e83a7bf060010", "1122334455667788"


def _row(idx, key, stock=None):
    return dict({"idx": idx, "findkey": bytes.fromhex(key), "grown": stock is not None},
                **({"stock_findkey": bytes.fromhex(stock)} if stock else {}))


def test_a_sound_with_a_record_of_its_own_is_named_by_its_new_key():
    rows = [_row(1, "00" * 7 + "01"), _row(16, NEW, OLD)]
    assert E.moved_sound_keys(rows) == {OLD: NEW}
    assert E.moved_sound_keys(None) == {}


def test_a_modes_own_sound_leaves_its_hosts_recording_where_it_was():
    assert E.moved_sound_keys([_row(16, NEW, OLD)], keep={16}) == {}


def test_a_sound_in_a_sound_bank_has_no_key_to_ask_for():
    assert E.moved_sound_keys([_row(16, OLD), _row(17, NEW)], banked={16}) == {OLD: ""}


def test_the_sounds_left_out_play_the_silent_record():
    got = E.moved_sound_keys([_row(16, NEW, OLD)], silence={16: {bytes.fromhex(OLD): 5, bytes.fromhex(QUIET): 9}})
    assert got == {OLD: NEW, QUIET: NEW}


@pytest.mark.parametrize("args,moved,want", [
    (("sound", "319", OLD), {OLD: NEW}, ("sound", "319", NEW)),
    (("sound", "319", OLD.upper()), {OLD: NEW}, ("sound", "319", NEW)),
    (("sound", "319", OLD), {OLD: ""}, ("sound", "319")),
    (("sound", "319", OLD), {QUIET: NEW}, ("sound", "319", OLD)),
    (("sound", "319", OLD), {}, ("sound", "319", OLD)),
    (("sound", "319"), {OLD: NEW}, ("sound", "319")),
    (("rule", "7"), {OLD: NEW}, ("rule", "7")),
])
def test_the_game_is_asked_for_the_record_that_plays(args, moved, want):
    assert SSG.moved_args(args, moved) == want


def test_the_running_sets_keys_reach_the_game(tmp_path, monkeypatch):
    (tmp_path / E.OVERRIDE_MANIFEST).write_text(json.dumps({"version": E.OVERRIDE_VERSION, "sound_keys": {OLD: NEW}}))
    asked = []

    class Emu(WSG.SeeInGameMixin):
        _live_set = {"assets": "p", "out": str(tmp_path)}
        _last_up = True

        def _log(self, *a):
            pass

        def _see_request(self, alive, say, target):
            asked.append(target.args)
            return "started", "start a mode: sound 319 started", 0

        def _see_seen(self, *a):
            return True

    monkeypatch.setattr(SSG, "heard_reader", lambda *a: None)
    plan = SIG.Plan(SIG.AUDIO, "audio/a.wav", "Launch", [SIG.Target(SIG.DIRECT, "Launch", ("sound", "319", OLD))])
    emu = Emu()
    emu._see_play(lambda: True, lambda t: None, plan, "p")
    emu._live_set = None                                     # a run without edits plays the stock record
    emu._see_play(lambda: True, lambda t: None, plan, "p")
    assert asked == [("sound", "319", NEW), ("sound", "319", OLD)]


def test_the_sound_list_names_the_file_by_its_new_key(tmp_path):
    os.makedirs(tmp_path / "audio")
    (tmp_path / "audio" / "idx0016.wav").write_bytes(b"")
    (tmp_path / "sound_keys.tsv").write_text("# key\tsound\n%s\t16\n" % OLD)
    names = EL.Names(str(tmp_path))
    if names.idx_of_key(OLD) != 16:
        names._keys, names._files = {OLD: 16}, {16: "audio/idx0016.wav"}
    assert names.idx_of_key(NEW) is None
    names.add_moved({OLD: NEW, QUIET: "", "ff" * 8: "ee" * 8})
    assert names.idx_of_key(NEW) == names.idx_of_key(OLD) == 16 and names.idx_of_key("") is None
