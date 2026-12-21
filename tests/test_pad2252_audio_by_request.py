"""PAD-2252: carrying baked sound mods with no stock extract of the modded
version.  Between versions Stern renumbers every sound, so the sound slots
are lined up through the game's own sound requests (sound_requests.tsv,
written by the Stern extract), which stay the same."""

import os

from pinball_decryptor.core import mod_transfer, staged_changes
from pinball_decryptor.plugins.stern import clip_sounds

N = 30


def _sound(r):
    return (b"STOCK-SOUND-%02d|" % r) * (40 + r)


def _game(root, order, sounds=None, extra=None):
    """An extract whose request r plays audio/idx<order[r]>.wav."""
    sounds = sounds or {}
    os.makedirs(os.path.join(root, "audio"), exist_ok=True)
    for r in range(N):
        with open(os.path.join(root, "audio", "idx%04d.wav" % order[r]), "wb") as f:
            f.write(sounds.get(r, _sound(r)))
    for name, data in (extra or {}).items():
        with open(os.path.join(root, "audio", name), "wb") as f:
            f.write(data)
    clip_sounds.write_requests(os.path.join(root, clip_sounds.REQUESTS_TSV),
                               [[r] for r in range(N)],
                               {r: [order[r]] for r in range(N)}, {}, also={})


OLD = list(range(N))                       # 1.15: request r plays idx r
NEW = [(r * 7 + 3) % N for r in range(N)]  # 1.16: every number moved
NEW_SWAP = b"MY-OWN-SOUND" * 50


def _modded(root):
    """Request 3 holds a sound of the user's own; request 5's slot holds the
    stock audio of request 6; idx0099 (no request plays it) is changed."""
    _game(root, OLD, sounds={3: NEW_SWAP, 5: _sound(6)},
          extra={"idx0099.wav": b"MINE-TOO" * 30})


def test_request_pairs_follow_the_requests(tmp_path):
    old, new = str(tmp_path / "old"), str(tmp_path / "new")
    _game(old, OLD)
    _game(new, NEW)
    pairs = mod_transfer.request_sound_pairs(old, new)
    assert pairs == {OLD[r]: NEW[r] for r in range(N)}


def test_request_pairs_need_both_tables(tmp_path):
    old, new = str(tmp_path / "old"), str(tmp_path / "new")
    _game(old, OLD)
    _game(new, NEW)
    os.remove(os.path.join(new, clip_sounds.REQUESTS_TSV))
    assert mod_transfer.request_sound_pairs(old, new) is None


def test_stock_of_the_new_version_in_field_three(tmp_path):
    """Field 3 holds a stock extract of the NEW version (Pro 1.16), the
    mods move onto the other model (LE 1.16): every mod lands on its sound."""
    mod, stk, le = (str(tmp_path / n) for n in ("mod", "stk", "le"))
    _modded(mod)
    _game(stk, NEW)
    _game(le, NEW)
    logs = []
    diff = mod_transfer.diff_baked_mods(mod, stk, log_cb=lambda m, *a: logs.append(m))
    assert diff["notes"]["audio_by_request"] is True
    want = {"audio/idx%04d.wav" % NEW[3], "audio/idx%04d.wav" % NEW[5]}
    assert set(diff["saved"]["audio"]) == want
    assert diff["notes"]["unpaired_audio"] == 1
    assert any("idx0099" in m for m in logs)

    plan = mod_transfer.plan_transfer(stk, le, saved=diff["saved"])
    mod_transfer.apply_transfer(stk, le, plan, src_saved=diff["saved"])
    got = staged_changes.load(le)["audio"]
    assert got == {"audio/idx%04d.wav" % NEW[3]: os.path.join(mod, "audio", "idx0003.wav"),
                   "audio/idx%04d.wav" % NEW[5]: os.path.join(mod, "audio", "idx0005.wav")}


def test_field_three_empty_carries_sounds_too(tmp_path):
    mod, new = str(tmp_path / "mod"), str(tmp_path / "new")
    _modded(mod)
    _game(new, NEW)
    plan = mod_transfer.plan_direct_diff(mod, new)
    assert plan["notes"]["audio_by_request"] is True
    assert plan["notes"]["audio_unmatched"] == 1
    assert plan["totals"]["transfer"] == 2
    mod_transfer.apply_transfer(mod, new, plan, src_saved={})
    got = staged_changes.load(new)["audio"]
    assert got == {"audio/idx%04d.wav" % NEW[3]: os.path.join(mod, "audio", "idx0003.wav"),
                   "audio/idx%04d.wav" % NEW[5]: os.path.join(mod, "audio", "idx0005.wav")}


def test_tables_that_disagree_fall_back(tmp_path):
    """Two tables that don't describe one game (almost no paired sound is the
    same) are not trusted: the old index-keyed compare runs instead."""
    mod, new = str(tmp_path / "mod"), str(tmp_path / "new")
    _modded(mod)
    _game(new, NEW, sounds={r: b"OTHER-GAME-%02d" % r * 60 for r in range(N)})
    plan = mod_transfer.plan_direct_diff(mod, new)
    assert not plan["notes"].get("audio_by_request")
    diff = mod_transfer.diff_baked_mods(mod, new)
    assert not diff["notes"].get("audio_by_request")


def test_same_version_stock_keeps_the_index_compare(tmp_path):
    mod, stk = str(tmp_path / "mod"), str(tmp_path / "stk")
    _modded(mod)
    _game(stk, OLD)
    diff = mod_transfer.diff_baked_mods(mod, stk)
    assert not diff["notes"].get("audio_by_request")
    assert {"audio/idx0003.wav", "audio/idx0005.wav"} <= set(diff["saved"]["audio"])


def _fake_app(logs, confirms):
    from types import SimpleNamespace
    return SimpleNamespace(
        window=SimpleNamespace(append_log=lambda t, level="info": logs.append((t, level))),
        _confirm_apply_transfer=lambda *a, **k: confirms.append(k))


def test_the_app_doesnt_ask_same_version_for_a_request_compare(monkeypatch):
    """A stock extract of another version is expected now: no "Same code
    version?" question, and the intro says how the sounds were lined up."""
    from pinball_decryptor import app as app_mod
    asked = []
    monkeypatch.setattr(app_mod.messagebox, "askyesno", lambda *a, **k: asked.append(a) or False)
    logs, confirms = [], []
    saved = {"audio": {"audio/idx%04d.wav" % i: "x" for i in range(40)}, "video": {}, "image": {}}
    diff = {"saved": saved, "text_rows": [],
            "notes": {"paired_audio": 50, "audio_by_request": True, "unpaired_audio": 2}}
    app_mod.App._baked_diff_ready(_fake_app(logs, confirms), "mod", "stk", "new", diff, {"p": 1})
    assert asked == []
    intro = confirms[0]["intro"]
    assert "sound requests" in intro and "2 changed sound(s)" in intro


def test_the_app_counts_sounds_on_the_empty_field_route():
    from pinball_decryptor import app as app_mod
    logs, confirms = [], []
    plan = {"video": {"matched": []}, "image": {"matched": []},
            "audio": {"remapped": [{"tgt_rel": "audio/idx0001.wav"}] * 3},
            "totals": {"transfer": 3, "flagged": 0, "dropped": 0},
            "notes": {"video_old_only": 0, "image_old_only": 0, "audio_unmatched": 1,
                      "text_unmatched": 0, "audio_by_request": True}}
    app_mod.App._direct_diff_ready(_fake_app(logs, confirms), "mod", "new", plan)
    intro = confirms[0]["intro"]
    assert intro.startswith("Found 3 changed sound(s)")
    assert not any("images and video only" in t for t, _ in logs)


def _shifted(root, inserted_at, count, sounds=None):
    """A build whose requests are 1.15's with *count* new ones put in at
    *inserted_at*: every later request number moves up by *count* (what
    Jurassic Park LE 1.16 does to 1.15's), and the sounds are renumbered."""
    sounds = sounds or {}
    lists = list(range(N))
    lists[inserted_at:inserted_at] = [100 + k for k in range(count)]
    os.makedirs(os.path.join(root, "audio"), exist_ok=True)
    idx_of = {}
    for req, sid in enumerate(lists):
        idx = (req * 7 + 3) % (N + count)
        idx_of[req] = [idx]
        data = sounds.get(sid, _sound(sid) if sid < 100 else b"NEW-REQ-%d|" % sid * 90)
        with open(os.path.join(root, "audio", "idx%04d.wav" % idx), "wb") as f:
            f.write(data)
    clip_sounds.write_requests(os.path.join(root, clip_sounds.REQUESTS_TSV),
                               [[s] for s in lists], idx_of, {}, also={})
    return idx_of


def test_new_requests_put_in_move_the_later_numbers(tmp_path):
    """A version that adds requests: the numbers are lined up on the sounds
    both builds share, so a mod before and one after the new requests each
    land on their own sound, never on the sound that now has their number."""
    old, new = str(tmp_path / "old"), str(tmp_path / "new")
    _game(old, OLD, sounds={4: NEW_SWAP, 20: b"MINE-AFTER" * 33})
    idx_of = _shifted(new, 10, 2)
    diff = mod_transfer.diff_baked_mods(old, new)
    assert diff["notes"]["audio_by_request"] is True
    assert set(diff["saved"]["audio"]) == {"audio/idx%04d.wav" % idx_of[4][0],
                                           "audio/idx%04d.wav" % idx_of[22][0]}
    assert mod_transfer.request_sound_pairs(old, new)[OLD[25]] == idx_of[27][0]


def test_a_mod_where_the_new_requests_went_in_is_not_guessed(tmp_path):
    """Requests 9 and 10 are modded around the point where two requests went
    in, so no anchor between them tells which way they moved: request 9 is
    bracketed by anchors 8 (no move) and 11 (moved by 2), and is left out."""
    old, new = str(tmp_path / "old"), str(tmp_path / "new")
    _game(old, OLD, sounds={9: b"MINE-9" * 70, 10: b"MINE-10" * 71})
    _shifted(new, 10, 2)
    logs = []
    diff = mod_transfer.diff_baked_mods(old, new, log_cb=lambda m, *a: logs.append(m))
    assert diff["notes"]["audio_by_request"] is True
    assert diff["saved"]["audio"] == {}
    assert diff["notes"]["unpaired_audio"] == 2
    assert any("idx0009" in m for m in logs) and any("idx0010" in m for m in logs)


def _songs(root, order, changed=None):
    """Category 8's three licensed songs, in *order* (song s at slot order[s])."""
    changed = changed or {}
    for s, slot in enumerate(order):
        with open(os.path.join(root, "audio", "music_cat08_%04d.wav" % slot), "wb") as f:
            f.write(changed.get(s, b"SONG-%d|" % s * (300 + 17 * s)))


def test_reordered_songs_are_not_taken_for_mods(tmp_path):
    """A new version can put a category's songs in another order (Foo
    Fighters LE 1.04 to 1.05 swapped two): unchanged songs are found by their
    audio wherever they moved, and nothing is carried."""
    old, new = str(tmp_path / "old"), str(tmp_path / "new")
    _game(old, OLD)
    _game(new, NEW)
    _songs(old, [0, 1, 2])
    _songs(new, [0, 2, 1])
    diff = mod_transfer.diff_baked_mods(old, new)
    assert diff["notes"]["audio_by_request"] is True
    assert diff["saved"]["audio"] == {}


def test_a_modded_song_follows_its_song_when_they_reorder(tmp_path):
    """Song 1 is modded and the new version moved song 1 to slot 2 and song 2
    to slot 1: the mod goes onto slot 2, the one song of the category left
    over, not onto the slot with its old name (now song 2)."""
    old, new = str(tmp_path / "old"), str(tmp_path / "new")
    _game(old, OLD)
    _game(new, NEW)
    _songs(old, [0, 1, 2], changed={1: b"MY-OWN-SONG" * 400})
    _songs(new, [0, 2, 1])
    diff = mod_transfer.diff_baked_mods(old, new)
    assert diff["saved"]["audio"] == {
        "audio/music_cat08_0002.wav": os.path.join(old, "audio", "music_cat08_0001.wav")}
