"""PAD-1833: a replacement encoded into a sound bank (or an appended record of
image.bin) is matched in loudness to its own STOCK sound.  Both start their
bodies as copies of the stock bytes, which decoded on the new chain are not
the stock sound: on Godzilla LE 1.16 the Match Cue's (idx 7) decoded at
+1.4 LUFS against the stock -11.7, so the replacement was driven ~12 dB hot
into the limiter.  Proven on the emulator (bank and appended paths); these pin
the rule the encoders follow."""

from pinball_decryptor.plugins.stern import bank_build as BB
from pinball_decryptor.plugins.stern import bank_reuse as BR
from pinball_decryptor.plugins.stern import engine as E


def test_a_sound_without_a_reference_matches_its_own_stock_record():
    byidx = {7: {"idx": 7}, 9: {"idx": 9}, 12: {"idx": 12, "shadows": 2600}}
    got = BB.own_level_refs({9: 400}, [7, 9, 12, 55], byidx)
    # 7: its own record; 9: the music mode's reference kept; 12: a sound the card
    # came in with already grown keeps the encoders' default; 55: no row at all
    assert got == {7: 7, 9: 400}
    assert BB.own_level_refs(None, [], byidx) == {}


def test_kept_bank_key_treats_no_reference_as_its_own_record(tmp_path):
    c = E._ChainResultCache(str(tmp_path / "proj"), "base", "banks")
    wav, bank = str(tmp_path / "a.wav"), str(tmp_path / "bank.bin")
    for p, b in ((wav, b"RIFF a"), (bank, b"staged")):
        with open(p, "wb") as f:
            f.write(b)
    job = BB.BankJob(40, bank, [], {7: wav})
    params = [{"idx": 7, "scale": 1}, {"idx": 8, "scale": 1}]
    k = BR.bank_own_key(c, job, params, set(), None, None)
    assert k is not None
    assert k == BR.bank_own_key(c, job, params, set(), None, {7: 7})
    assert k != BR.bank_own_key(c, job, params, set(), None, {7: 8})
