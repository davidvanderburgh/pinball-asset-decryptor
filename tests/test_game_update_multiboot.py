"""PAD-1585: Update on a machine whose card is multi-boot - every image of the game on it, the rest left alone
(core/game_update.multiboot_plan, app._start_multiboot_update)."""
import os
import threading
import time
from types import SimpleNamespace

import pytest

from pinball_decryptor.core import game_update as G

GAMES = {"old100.raw": ("king_kong_le", "1.00.0"), "new.raw": ("king_kong_le", "1.01.0"), "mod100.raw": ("king_kong_le", "1.00.0"),
         "stock100.raw": ("king_kong_le", "1.00.0"), "gz.raw": ("godzilla_pro", "1.16.0"),
         "else100.raw": ("king_kong_le", "1.00.0"), "gone100.raw": ("king_kong_le", "1.00.0"),
         "kk101.raw": ("king_kong_le", "1.01.0")}


def _reader(card):
    return GAMES[os.path.basename(card)]


def test_every_image_of_the_game_is_planned_and_every_other_row_kept(tmp_path, monkeypatch):
    proj = tmp_path / "kk mods"; proj.mkdir()
    projects = {"mod100.raw": str(proj), "gone100.raw": str(tmp_path / "deleted")}
    status = {"stock100.raw": "official", "else100.raw": "modified", "old100.raw": "unknown"}
    monkeypatch.setattr(G, "_stock_status", lambda p: status.get(os.path.basename(p), ""))
    rows = [(0, "gz.raw", False), (1, "mod100.raw", False), (2, "stock100.raw", False),
            (3, "else100.raw", False), (4, "gone100.raw", False), (5, "kk101.raw", False), (6, "", True),
            (7, "old100.raw", False)]
    label, plan = G.multiboot_plan(rows, "new.raw", reader=_reader,
                                   project_of=lambda p: projects.get(os.path.basename(p)))
    got = {i: (k, w) for i, k, w in plan}
    assert "1.01" in label
    assert got[0][0] == "keep" and "another game" in got[0][1]
    assert got[1] == ("project", str(proj))
    assert got[2] == ("stock", "")
    assert got[3][0] == "keep" and "made elsewhere" in got[3][1]
    assert got[4][0] == "keep" and "is gone" in got[4][1]
    assert got[5][0] == "keep" and "already" in got[5][1]
    assert got[6][0] == "keep" and "random card" in got[6][1]
    # an older release the stock records cannot check (every build an update starts from): taken as Stern's
    assert got[7] == ("stock", "unchecked")


def test_a_card_with_none_of_the_games_images_is_refused():
    with pytest.raises(G.UpdateRefused, match="No image on this card"):
        G.multiboot_plan([(0, "gz.raw", False)], "new.raw", reader=_reader, project_of=lambda p: None)


def test_the_new_extract_is_named_for_its_project_so_two_never_share_one(tmp_path):
    a = G.workspace_for(str(tmp_path / "heisei"), "Godzilla Pro 1.17")
    b = G.workspace_for(str(tmp_path / "orchestral"), "Godzilla Pro 1.17")
    assert a != b and os.path.dirname(a) == str(tmp_path) and a.endswith("heisei (Godzilla Pro 1.17)")


# ---- the app's flow, against a stand-in Multi-boot panel ----------------------------------------------
class _Panel:
    def __init__(self, rows):
        self._rows = [SimpleNamespace(path=p, title=t, members=None, keep=False) for p, t in rows]
        self._busy, self._loaded_card, self.replaced, self.updated = False, "", [], []

    def load_card(self, card):
        self._loaded_card = card
        return True

    def replace_image(self, path, index):
        self.replaced.append((index, path))
        return True

    def update_card(self, after=None):
        self.updated.append(True)
        if after:
            after()
        return True


def test_the_flow_updates_the_projects_image_swaps_the_stock_one_and_updates_the_card_in_place(tmp_path,
                                                                                               monkeypatch):
    from pinball_decryptor import app as A
    from pinball_decryptor.core import mod_port
    from pinball_decryptor.webui import multiboot_core
    proj = tmp_path / "kk mods"; proj.mkdir()
    card = str(tmp_path / "kk.multi.raw")
    panel = _Panel([("gz.raw", "GODZILLA"), ("mod100.raw", "KONG MODS"), ("stock100.raw", "KING KONG")])
    monkeypatch.setattr(G, "multiboot_plan", lambda rows, raw: (
        "King Kong LE 1.01", [(0, "keep", "another game (Godzilla Pro 1.16)"), (1, "project", str(proj)),
                              (2, "stock", "")]))
    monkeypatch.setattr(multiboot_core, "is_group", lambda r: False)
    q, asked, chains, done = [], [], [], {}

    class Q:
        def put(self, m):
            q.append(m)
            fn = getattr(m, "fn", None)
            if fn is not None:
                fn()                                    # the UI loop, at once
    app = SimpleNamespace(window=SimpleNamespace(_multiboot_panel=panel, select_tab=lambda t: None),
                          msg_queue=Q(), _cancel_requested=False)
    app._ask_on_ui = lambda title, msg: asked.append((title, msg)) or True

    def run_jobs(jobs, raw, label, after, more=False):
        chains.append(jobs)
        after([(jobs[0], "ok", "1 audio transferred")])
    app._run_update_jobs = run_jobs
    assert A.App._start_multiboot_update(app, card, "new.raw", lambda c, rep, plan: done.update(c=c, rep=rep))
    for _ in range(100):
        if done:
            break
        time.sleep(0.05)
    assert asked and "Update the card to King Kong LE 1.01?" == asked[0][0]
    assert "GODZILLA: stays as it is: another game" in asked[0][1] and "KING KONG: becomes Stern's" in asked[0][1]
    assert "updated in place" in asked[0][1]                  # the first image is another game: in place
    job = chains[0][0]
    assert job["project"] == str(proj) and job["row"] == 1
    assert job["workspace"].endswith("kk mods (King Kong LE 1.01)")
    assert sorted(panel.replaced) == [(1, job["output"]), (2, "new.raw")]
    assert panel.updated == [True] and done["c"] == card and set(done["rep"]) == {1, 2}


def test_a_no_at_the_question_changes_nothing(tmp_path, monkeypatch):
    from pinball_decryptor import app as A
    from pinball_decryptor.webui import multiboot_core
    panel = _Panel([("mod100.raw", "KONG"), ("stock100.raw", "KING KONG")])
    monkeypatch.setattr(G, "multiboot_plan", lambda rows, raw: ("KK 1.01", [(0, "project", str(tmp_path)),
                                                                           (1, "stock", "")]))
    monkeypatch.setattr(multiboot_core, "is_group", lambda r: False)
    started, answered = [], threading.Event()
    app = SimpleNamespace(window=SimpleNamespace(_multiboot_panel=panel, select_tab=lambda t: None),
                          msg_queue=SimpleNamespace(put=lambda m: getattr(m, "fn", lambda: None)()),
                          _run_update_jobs=lambda *a, **k: started.append(a))
    app._ask_on_ui = lambda t, m: answered.set() or False
    assert A.App._start_multiboot_update(app, str(tmp_path / "c.raw"), "new.raw")
    assert answered.wait(5)
    time.sleep(0.2)
    assert not started and not panel.replaced and not panel.updated


def test_a_card_the_tab_refuses_to_update_is_said_not_left_silent(tmp_path, monkeypatch):
    from pinball_decryptor import app as A
    from pinball_decryptor.webui import multiboot_core
    panel = _Panel([("gz.raw", "GODZILLA"), ("stock100.raw", "KING KONG")])
    panel._msg = "Image 1: no such file"
    panel.update_card = lambda after=None: False
    monkeypatch.setattr(G, "multiboot_plan", lambda rows, raw: ("KK 1.01", [(0, "keep", "another game"),
                                                                           (1, "stock", "")]))
    monkeypatch.setattr(multiboot_core, "is_group", lambda r: False)
    warned, done = [], threading.Event()
    monkeypatch.setattr(A.messagebox, "showwarning", lambda t, m: warned.append(m) or done.set())
    app = SimpleNamespace(window=SimpleNamespace(_multiboot_panel=panel, select_tab=lambda t: None),
                          msg_queue=SimpleNamespace(put=lambda m: getattr(m, "fn", lambda: None)()))
    app._ask_on_ui = lambda t, m: True
    assert A.App._start_multiboot_update(app, str(tmp_path / "c.raw"), "new.raw")
    assert done.wait(5)
    assert "not updated: Image 1: no such file" in warned[0] and "Nothing on it was written" in warned[0]


def test_a_new_release_as_the_first_image_builds_a_fresh_card_beside_the_old(tmp_path, monkeypatch):
    """The card's system partition is its first image's; a new release brings its own, and mkmulticard will not
    update that in place, so the update builds the card again beside the old one."""
    from pinball_decryptor import app as A
    from pinball_decryptor.webui import multiboot_core
    panel = _Panel([("stock100.raw", "KING KONG"), ("gz.raw", "GODZILLA")])
    built = {}

    class _Var:
        def set(self, v):
            built["out"] = v
    panel._out_var = _Var()

    def build(after=None):
        built["built"] = True
        if after:
            after()
        return True
    panel._build_card = build
    monkeypatch.setattr(G, "multiboot_plan", lambda rows, raw: ("King Kong LE 1.01", [(0, "stock", ""),
                                                                                      (1, "keep", "another game")]))
    monkeypatch.setattr(multiboot_core, "is_group", lambda r: False)
    done = threading.Event()
    got = {}
    app = SimpleNamespace(window=SimpleNamespace(_multiboot_panel=panel, select_tab=lambda t: None),
                          msg_queue=SimpleNamespace(put=lambda m: getattr(m, "fn", lambda: None)()))
    asked = []
    app._ask_on_ui = lambda t, m: asked.append(m) or True
    card = str(tmp_path / "kk.multi.raw")
    assert A.App._start_multiboot_update(app, card, "new.raw",
                                         lambda c, rep, plan: got.update(c=c, rep=rep) or done.set())
    assert done.wait(5)
    assert built["out"] == str(tmp_path / "kk (King Kong LE 1.01).multi.raw") and built.get("built")
    assert not panel.updated and panel.replaced == [(0, "new.raw")] and got["c"] == built["out"]
    assert "a new card is then built beside the old one" in asked[0] and "updated in place" not in asked[0]


def _image(path, starts=(8192, 10240, 12288), p3=2046, p5=2046, p6=2046):
    """A partition table as Stern's cards have it, and nothing else: three primaries, an extended one, p5, p6."""
    import struct

    def entry(kind, start, count):
        return bytes([0, 0, 0, 0, kind, 0, 0, 0]) + struct.pack("<II", start, count)

    def sector(*entries):
        return (bytes(446) + b"".join(entries)).ljust(510, b"\0") + b"\x55\xaa"
    ext = starts[2] + p3 + 2
    second = 2048 + p5 + 2
    with open(path, "wb") as f:
        f.write(sector(entry(0x0C, starts[0], 2048), entry(0x83, starts[1], 2048), entry(0x83, starts[2], p3),
                       entry(0x0F, ext, 8192)))
        f.seek(ext * 512)
        f.write(sector(entry(0x83, 2048, p5), entry(0x05, second, 4096)))
        f.seek((ext + second) * 512)
        f.write(sector(entry(0x83, 2, p6)))
    return str(path)


def test_a_new_release_fits_a_card_only_when_its_partitions_do(tmp_path):
    card, same = _image(tmp_path / "card.raw"), _image(tmp_path / "same.raw")
    bigger_games, bigger_p6 = _image(tmp_path / "p3.raw", p3=4094), _image(tmp_path / "p6.raw", p6=3000)
    for layout in ("parts", "multi", "store", None):
        assert G.release_fits_in_place(card, same, layout)
        assert not G.release_fits_in_place(card, bigger_p6, layout)
        assert G.release_fits_in_place(card, bigger_games, layout) == (layout == "store")
    (tmp_path / "text.raw").write_bytes(b"not a card" * 100)
    assert not G.release_fits_in_place(card, str(tmp_path / "text.raw"), "store")
    assert not G.release_fits_in_place(card, str(tmp_path / "gone.raw"), "store")


def test_a_spike3_release_fits_when_boot_and_system_do(tmp_path):
    """PAD-2408: the images are folders of one games partition, so only its place has to match."""
    card = _image(tmp_path / "card.raw")
    assert G.release_fits_in_place(card, _image(tmp_path / "same.raw"), "spike3")
    assert G.release_fits_in_place(card, _image(tmp_path / "p6.raw", p6=3000), "spike3")
    assert not G.release_fits_in_place(card, _image(tmp_path / "p3.raw", p3=4094), "spike3")
    assert not G.release_fits_in_place(card, str(tmp_path / "gone.raw"), "spike3")


def test_a_new_release_as_the_first_image_goes_onto_the_same_card_when_it_fits(tmp_path, monkeypatch):
    from pinball_decryptor import app as A
    from pinball_decryptor.webui import multiboot_core
    card, new = _image(tmp_path / "kk.multi.raw"), _image(tmp_path / "new.raw")
    panel = _Panel([("stock100.raw", "KING KONG"), ("gz.raw", "GODZILLA")])
    panel._loaded_info = {"layout": "parts"}
    panel._build_card = lambda after=None: pytest.fail("built again")
    monkeypatch.setattr(G, "multiboot_plan", lambda rows, raw: ("King Kong LE 1.01", [(0, "stock", ""),
                                                                                      (1, "keep", "another game")]))
    monkeypatch.setattr(multiboot_core, "is_group", lambda r: False)
    done, got, asked = threading.Event(), {}, []
    app = SimpleNamespace(window=SimpleNamespace(_multiboot_panel=panel, select_tab=lambda t: None),
                          msg_queue=SimpleNamespace(put=lambda m: getattr(m, "fn", lambda: None)()))
    app._ask_on_ui = lambda t, m: asked.append(m) or True
    assert A.App._start_multiboot_update(app, card, new, lambda c, rep, plan: got.update(c=c) or done.set())
    assert done.wait(5)
    assert panel.updated == [True] and panel.replaced == [(0, new)] and got["c"] == card
    assert "updated in place" in asked[0]
