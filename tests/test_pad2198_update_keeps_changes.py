"""PAD-2198: the Stern update box on My machines offers the way that keeps the card's PAD changes (Update to)
before the ways that replace them."""
from pinball_decryptor.webui.machine_card_view import update_words


def _u(**kw):
    u = dict(version="1.17", waiting=True, asked=False, guarded=True, auto_off=False, last="")
    u.update(kw)
    return u


def test_older_card_offers_update_to_first():
    lines = update_words(_u())["lines"]
    keep = ("To get 1.17 and keep your PAD changes, download Stern's 1.17 card image, then use Update to on this "
            "machine's row in My machines.")
    assert keep in lines
    assert lines.index(keep) < next(i for i, l in enumerate(lines) if l.startswith("To install it anyway"))


def test_newer_card_offers_it_too():
    lines = update_words(_u(auto_off=True))["lines"]
    assert any("keep your PAD changes, download Stern's 1.17 card image" in l for l in lines)


def test_unknown_version_and_unguarded():
    assert any("To get the update and keep your PAD changes, download Stern's new card image" in l for l in update_words(_u(version=""))["lines"])
    assert not any("Update to" in l for l in update_words(_u(guarded=False))["lines"])
