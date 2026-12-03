"""PAD-1823: a sound bank record with no level of its own matches its own stock record,
and a copy of the game's own part (a song in parts, e.g. Godzilla Pro's shooter groove
idx 167 played with a music mode's idx 540 file) keeps the game's own level at 0 dB.
Before, such a record was matched to the bank's half-made record and came out about
8 dB loud and squashed (proven on the Pro 1.16 card: -5.2 dBFS against the stock -13.1)."""
from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern.bank_build import BankJob


def _jobs():
    return [BankJob(1, "b1", [], {540: "mode5.wav", 167: "seq_part_idx0167.wav",
                                  700: "user_long.wav"}),
            BankJob(2, "b2", [], {900: "other.wav", 99999: "not_on_card.wav"})]


def test_records_without_a_level_match_their_own_stock_record():
    byidx = {i: {"idx": i} for i in (167, 540, 700, 900)}
    refs, gains = E._bank_level_refs(_jobs(), byidx, {540: E._LEVEL_WAV + "mode5.wav"},
                                     {540: -2.0}, [])
    assert refs[540] == E._LEVEL_WAV + "mode5.wav"     # the mode's own level kept
    assert refs[700] == 700 and refs[900] == 900 and refs[167] == 167
    assert 99999 not in refs                            # nothing to match there
    assert gains == {540: -2.0}                         # a user's loudness left alone


def test_game_parts_copied_in_play_at_the_games_own_level():
    byidx = {i: {"idx": i} for i in (167, 540, 700, 900)}
    refs, gains = E._bank_level_refs(_jobs(), byidx, {}, {}, [167])
    assert refs[167] == 167 and gains[167] == 0.0


def test_inputs_not_changed():
    byidx = {i: {"idx": i} for i in (167, 540)}
    refs_in, gains_in = {540: 540}, {540: 1.0}
    E._bank_level_refs(_jobs(), byidx, refs_in, gains_in, [167])
    assert refs_in == {540: 540} and gains_in == {540: 1.0}
