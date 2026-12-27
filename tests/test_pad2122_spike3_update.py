"""PAD-2122: "Update to x.y" on My machines for Stern Spike 3 cards.

The one-game update (core/game_update + the port chain) reads Spike 3 cards through the title reader; what this
ticket adds: a renamed Spike 3 card's build read off its own index (never a crash comparing builds), and a Spike 3
multi-boot card told apart and answered in words, since its builder cannot update a card in place."""
from types import SimpleNamespace

import pytest

from pinball_decryptor.core import game_update as G
from pinball_decryptor.plugins.stern import spike3_modes as S3M
from tests._ext4_fake import FakeExt4Reader


class _Reader(FakeExt4Reader):
    def read_symlink(self, node):
        return bytes(node["i_block"][:node["size"]]).decode()


def _tree(link="pokemon_le/game", index=("pokemon_le-0_88_0.sidx", "pokemon_le.sidx")):
    return {"game": ("symlink", link),
            "pokemon_le": {"game": b"\x7fELF\x02" + b"\0" * 64},
            "spk": {"index": {n: b"SIDX" for n in index}}}


class _Vol:
    size = 1 << 20

    def __init__(self, closed):
        self._closed = closed

    def close(self):
        self._closed.append(1)


def _card(monkeypatch, tree):
    from pinball_decryptor.plugins.stern import ext4, spike3, spike3_card
    closed = []
    monkeypatch.setattr(spike3, "is_spike3_card", lambda p: True)
    monkeypatch.setattr(spike3_card, "open_games", lambda p: _Vol(closed))
    monkeypatch.setattr(ext4, "Ext4Reader", lambda f, off, size: _Reader(tree))
    return closed


# ---- the build of a renamed Spike 3 card ---------------------------------------------------------------
def test_a_renamed_spike3_card_says_its_build_from_its_own_index(monkeypatch):
    from pinball_decryptor.plugins.stern import title_reader as TR
    closed = _card(monkeypatch, _tree())
    game, version, elf = TR.game_program(r"C:\builds\My Pokemon (PAD build).raw")
    assert (game, version) == ("pokemon_le", "0.88.0") and elf.startswith(b"\x7fELF")
    assert closed == [1]


def test_stern_names_still_win_and_a_card_with_no_index_has_no_build(monkeypatch):
    from pinball_decryptor.plugins.stern import title_reader as TR
    _card(monkeypatch, _tree())
    assert TR.game_program(r"D:\c\pokemon_le-0_82_0.Release.64G.sdcard-secure.raw")[:2] == ("pokemon_le", "0.82.0")
    _card(monkeypatch, _tree(index=()))
    assert TR.game_program(r"C:\builds\mine.raw")[:2] == ("pokemon_le", "")


# ---- builds that cannot be compared are refused in words, never a TypeError ------------------------------
def test_a_new_image_with_no_build_is_refused_in_words():
    r = lambda c: {"old": ("pokemon_le", "0.82.0"), "new": ("pokemon_le", "")}[c]  # noqa: E731
    with pytest.raises(G.UpdateRefused, match="does not say which build"):
        G.check_new_card("old", "new", r)


def test_a_machine_card_with_no_build_still_takes_a_newer_one():
    r = lambda c: {"old": ("pokemon_le", None), "new": ("pokemon_le", "0.88.0")}[c]  # noqa: E731
    old, new = G.check_new_card("old", "new", r)
    assert old.startswith("Pokemon") and "0.88" in new and "0.88" not in old


def test_the_spike3_library_versions_compare():
    r = lambda c: {"a": ("fallout_le", "0.81.0"), "b": ("fallout_le", "0.82.0")}[c]  # noqa: E731
    assert G.check_new_card("a", "b", r)
    with pytest.raises(G.UpdateRefused, match="already runs"):
        G.check_new_card("b", "a", r)


def test_a_multiboot_row_whose_build_cannot_be_read_is_kept(monkeypatch):
    r = lambda c: {"new": ("godzilla_le", "1.16.0"), "a": ("godzilla_le", ""),  # noqa: E731
                   "b": ("godzilla_le", "1.15.0")}[c]
    monkeypatch.setattr(G, "_stock_status", lambda p: "official")
    _label, plan = G.multiboot_plan([(0, "a", False), (1, "b", False)], "new", r, project_of=lambda p: "")
    assert plan[0][1] == "keep" and "could not be read" in plan[0][2]
    assert plan[1][1] == "stock"


# ---- a Spike 3 multi-boot card -----------------------------------------------------------------------------
def test_a_spike3_multiboot_card_is_told_apart(monkeypatch):
    closed = _card(monkeypatch, _tree(S3M.MULTIBOOT_LINK))
    assert G.spike3_multiboot("multi.raw") is True and closed == [1]
    _card(monkeypatch, _tree())
    assert G.spike3_multiboot("stock.raw") is False


def test_a_card_that_is_not_spike3_or_has_no_key_is_not_one(monkeypatch, tmp_path):
    from pinball_decryptor.plugins.stern import spike3, spike3_card
    f = tmp_path / "x.raw"
    f.write_bytes(b"\0" * 4096)
    assert G.spike3_multiboot(str(f)) is False
    monkeypatch.setattr(spike3, "is_spike3_card", lambda p: True)

    def nokey(p):
        raise RuntimeError("No Spike 3 key for this card")
    monkeypatch.setattr(spike3_card, "open_games", nokey)
    assert G.spike3_multiboot(str(f)) is False


def test_update_on_a_spike3_multiboot_card_takes_the_multiboot_way(monkeypatch):
    """PAD-2408: the picker opens, and the card is updated as a multi-boot one, never built as a one-game card."""
    from pinball_decryptor import app as A
    took = []
    monkeypatch.setattr(G, "spike3_multiboot", lambda card: True)
    monkeypatch.setattr(A.filedialog, "askopenfilename", lambda **k: "new.raw")
    host = SimpleNamespace(_current_mfr=SimpleNamespace(capabilities=SimpleNamespace(mod_transfer=True)),
                           window=SimpleNamespace(_running=False), _new_file_types=list, _version_layout=lambda project: None,
                           _new_file_words=str, _card_is_multiboot=A.App._card_is_multiboot,
                           _start_multiboot_update=lambda card, raw, on, quiet=None: took.append((card, raw)) or True)
    assert A.App._start_machine_update(host, "m1", "", "card.multi.raw") is True
    assert took == [("card.multi.raw", "new.raw")]


def test_the_row_marks_a_spike3_multiboot_card_only_when_newer_code_is_out(monkeypatch, tmp_path):
    from pinball_decryptor.webui import shellx_machines as SM
    card = tmp_path / "pk.multi.raw"
    card.write_bytes(b"x")
    looked = []
    monkeypatch.setattr(G, "spike3_multiboot", lambda c: looked.append(c) or True)
    SM._MULTI_S3.clear()
    assert SM._multi_s3(str(card)) and SM._multi_s3(str(card)) and len(looked) == 1   # cached on the file
    assert SM._multi_s3(str(tmp_path / "gone.raw")) is False


def test_the_tooltip_no_longer_turns_a_spike3_multiboot_card_away():
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "pinball_decryptor" / "webui" / "static" / "js"
          / "shell.js").read_text(encoding="utf-8")
    line = next(ln for ln in js.splitlines() if ln.strip().startswith("update: (r) =>"))
    assert "multi_s3" not in js and "Updates every image of this game on the multi-boot card" in line


def _entering(monkeypatch, era_now, spike3_cards):
    """A MachinesMixin with just what _enter touches: the Stern plugin in *era_now*, the window's set_era recorded."""
    from pinball_decryptor.plugins.stern import spike3
    from pinball_decryptor.webui import shellx_machines as SM
    monkeypatch.setattr(spike3, "is_spike3_card", lambda p: p in spike3_cards)
    mfr = SimpleNamespace(key="stern", current_era=era_now)
    asked = []
    window = SimpleNamespace(manufacturers=[mfr], _is_running=lambda: False, show_mfr_view=lambda: None,
                             pick_manufacturer=lambda k: None, set_era=asked.append)
    host = SM.MachinesMixin.__new__(SM.MachinesMixin)
    host.window, host.app = window, SimpleNamespace(_current_mfr=mfr)
    host._remote_quiet = lambda: None
    return host, asked


def test_a_spike3_machine_is_worked_on_in_the_spike3_era(monkeypatch):
    # its Update, Write, Extract and Transfer ran the Spike 2 pipelines ("not a recognized Stern Spike card image")
    host, asked = _entering(monkeypatch, "spike2", {"s3.raw"})
    assert host._enter("stern", "s3.raw") and asked == ["spike3"]


def test_a_spike2_machine_or_no_card_still_goes_to_spike2(monkeypatch):
    host, asked = _entering(monkeypatch, "spike3", {"s3.raw"})
    assert host._enter("stern", "s2.raw") and host._enter("stern") and asked == ["spike2", "spike2"]
    host, asked = _entering(monkeypatch, "spike3", {"s3.raw"})
    assert host._enter("stern", "s3.raw") and asked == []          # already there


def test_every_machine_action_passes_its_card(monkeypatch):
    import inspect
    from pinball_decryptor.webui import shellx_machines as SM
    src = inspect.getsource(SM.MachinesMixin)
    calls = [ln.strip() for ln in src.splitlines() if "self._enter(" in ln and "def _enter" not in ln]
    assert calls and all(", " in c.split("self._enter(", 1)[1] for c in calls), calls


def test_spike3_multiboot_card_prints_as_image_0():
    """A Spike 3 multi-boot card links spk/ into pad/img0, so the walk finds no index at the top: it prints
    as image 0's tree (and can be added to My machines); other cards' nodes are left as they are."""
    from pinball_decryptor.plugins.stern.stock_prints import _spike3_multi_img0
    multi = {"pad/img0/spk/index/pokemon_le-0_82_0.sidx": 1, "pad/img0/spk/a.bin": 2,
             "pad/img1/spk/index/pokemon_pro-0_87_0.sidx": 3, "pad/s3select/menu": 4}
    assert _spike3_multi_img0(multi) == {"spk/index/pokemon_le-0_82_0.sidx": 1, "spk/a.bin": 2}
    one = {"spk/index/pokemon_le-0_88_0.sidx": 1, "pad/img0/spk/index/x.sidx": 2}
    assert _spike3_multi_img0(one) is one
    none = {"data/x": 1}
    assert _spike3_multi_img0(none) is none
