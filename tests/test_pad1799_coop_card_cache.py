"""PAD-1799 (from PAD-1777, cutting the floor of an unchanged mode build): the co-op cards (the pick's, the style
chooser's and the award cards) took Pillow about 10 s a build, drawn again every time. Each is now kept in the
project's .write_cache under a key of everything it is drawn from, and read back when nothing changed: the same
pixels, without drawing. A change to a picture, the look, the words or the drawing code draws it again."""
import os
import time

import numpy as np
import pytest

from pinball_decryptor.plugins.stern import coop_play as CP

CHARS = [{"name": "SHODAIGOJI", "sub": "Godzilla (1954)", "ability": "longer_save", "picture": "a.png"},
         {"name": "BIOGOJI", "ability": "", "picture": "b.png"}]


def _png(path, rgb):
    from PIL import Image
    Image.new("RGB", (64, 48), rgb).save(path)


@pytest.fixture
def project(tmp_path):
    p = str(tmp_path / "p")
    os.makedirs(p)
    _png(os.path.join(p, "a.png"), (200, 30, 30))
    _png(os.path.join(p, "b.png"), (30, 30, 200))
    CP.save_characters(p, {"pick": True, "list": CHARS})
    return p


@pytest.fixture
def draws(monkeypatch):
    """How many times each card was really drawn."""
    got = {"pick": 0, "style": 0, "award": 0}
    for kind in got:
        real = getattr(CP, "_draw_%s_card" % kind)

        def counted(*a, _real=real, _kind=kind, **k):
            got[_kind] += 1
            return _real(*a, **k)
        counted.__name__ = real.__name__
        monkeypatch.setattr(CP, "_draw_%s_card" % kind, counted)
    return got


def _pick(project, index=0, **kw):
    chars = CP.load_characters(project)
    return CP.pick_card(project, chars, index, CP.words_for(), chars.get("theme"), **kw)


def _kept(project):
    folder = os.path.join(project, CP.CARD_CACHE_DIR)
    return sorted(os.listdir(folder)) if os.path.isdir(folder) else []


def test_an_unchanged_card_is_read_back_not_drawn(project, draws):
    first = _pick(project)
    again = _pick(project)
    assert draws["pick"] == 1 and np.array_equal(first, again) and again.dtype == np.uint8
    assert first.shape == (CP.CARD_SIZE[1], CP.CARD_SIZE[0], 4)
    view = _pick(project, view=True)                      # another card: another entry, the right size
    assert draws["pick"] == 2 and view.shape == (CP.VIEW_SIZE[1], CP.VIEW_SIZE[0], 4)
    assert len(_kept(project)) == 2 and all(n.endswith(".png") for n in _kept(project))


def test_the_kept_card_is_the_drawn_one_exactly(project):
    chars = CP.load_characters(project)
    drawn = CP._draw_pick_card(project, chars, 1, CP.words_for(), chars.get("theme"))
    _pick(project, 1)
    assert np.array_equal(_pick(project, 1), drawn)       # premultiplied RGBA, every byte


def test_a_changed_picture_or_look_draws_it_again(project, draws):
    _pick(project, 0)
    t = time.time() + 5                                    # the other character's picture: it is on the roster strip
    _png(os.path.join(project, "b.png"), (30, 200, 30))
    os.utime(os.path.join(project, "b.png"), (t, t))
    _pick(project, 0)
    assert draws["pick"] == 2
    CP.save_look(project, "name", "#ffd400")
    _pick(project, 0)
    assert draws["pick"] == 3
    _pick(project, 0)
    assert draws["pick"] == 3


def test_the_words_and_the_drawing_code_are_in_the_key(project, draws, monkeypatch):
    chars = CP.load_characters(project)
    CP.pick_card(project, chars, 0, CP.words_for(), chars.get("theme"))
    CP.pick_card(project, chars, 0, dict(CP.words_for(), longer_save="LONGEST SAVE"), chars.get("theme"))
    assert draws["pick"] == 2
    monkeypatch.setattr(CP, "_card_code_prints", {"_draw_pick_card": "another app"})
    CP.pick_card(project, chars, 0, CP.words_for(), chars.get("theme"))
    assert draws["pick"] == 3


def test_a_broken_kept_card_is_drawn_again(project, draws):
    first = _pick(project)
    (name,) = _kept(project)
    with open(os.path.join(project, CP.CARD_CACHE_DIR, name), "wb") as f:
        f.write(b"not a png")
    assert np.array_equal(_pick(project), first) and draws["pick"] == 2
    assert np.array_equal(_pick(project), first) and draws["pick"] == 2     # and kept again


def test_no_project_draws_without_keeping(draws):
    chars = CP._characters({"pick": True, "list": [dict(c, picture="") for c in CHARS]})
    CP.pick_card("", chars, 0)
    CP.pick_card("", chars, 0)
    assert draws["pick"] == 2


def test_style_and_award_cards_are_kept_too(project, draws):
    chars = CP.load_characters(project)
    s1 = CP.style_card(project, chars, 1, chars.get("theme"), team="your team")
    a1 = CP.award_card(project, chars, 0, chars.get("theme"))
    assert np.array_equal(CP.style_card(project, chars, 1, chars.get("theme"), team="your team"), s1)
    assert np.array_equal(CP.award_card(project, chars, 0, chars.get("theme")), a1)
    assert draws == {"pick": 0, "style": 1, "award": 1}
    CP.style_card(project, chars, 1, chars.get("theme"), team="the crew")      # its words: another card
    assert draws["style"] == 2 and a1.shape == (CP.AWARD_SIZE[1], CP.AWARD_SIZE[0], 4)


def test_an_unchanged_build_reads_every_screen_back(project, draws):
    first = CP.pick_screens(project, words_for=CP.words_for(), videos=False) + CP.award_screens(project)
    drawn = dict(draws)
    again = CP.pick_screens(project, words_for=CP.words_for(), videos=False) + CP.award_screens(project)
    assert draws == drawn and drawn["pick"] and drawn["style"] and drawn["award"]
    assert [s["name"] for s in again] == [s["name"] for s in first]
    assert all(np.array_equal(a["art_rgba"], b["art_rgba"]) for a, b in zip(first, again))


def test_cards_nobody_asked_for_in_a_month_are_dropped(project):
    _pick(project)
    folder = os.path.join(project, CP.CARD_CACHE_DIR)
    stale = os.path.join(folder, "0" * 32 + ".png")
    with open(stale, "wb") as f:
        f.write(b"x")
    old = time.time() - (CP.CARD_CACHE_DAYS + 1) * 86400
    os.utime(stale, (old, old))
    CP._prune_card_cache(folder)
    assert len(_kept(project)) == 1 and not os.path.exists(stale)
