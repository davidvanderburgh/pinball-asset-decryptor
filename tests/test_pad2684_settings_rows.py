"""PAD-2684: with only the Network tab's score feed on, the Write tab listed nothing and warned that the build would be
a copy of the original (Jim-Beam, Game of Thrones on Spike 1), though the build puts the feed on. Every setting a
Write puts on the card is a row now, and turning one on refreshes the list."""
import os
from types import SimpleNamespace

import pytest

from pinball_decryptor.core import staged_changes, staged_modes
from pinball_decryptor.plugins.cgc import score_feed as CGF
from pinball_decryptor.plugins.stern import (accessibility, coop_play, handicap, idle_pause, online_coop, score_feed,
                                             spike1_score_feed, start_menu, wifi_qr)
from pinball_decryptor.webui import write_scan, write_settings

URL = "http://192.168.1.50:8080/scores"


@pytest.fixture
def stern(manufacturers_by_key):
    mfr = manufacturers_by_key["stern"]
    was = mfr._era
    yield mfr
    mfr.set_era(was)


def _rows(mfr, project):
    return write_scan.pending_rows(SimpleNamespace(), mfr, project, grow_on=True, direct=False)


@pytest.mark.parametrize("era", ["spike1", "spike2", "spike3"])
def test_the_score_feed_alone_is_a_change(stern, tmp_path, era):
    stern.set_era(era)
    project = str(tmp_path)
    assert _rows(stern, project) == []                                  # an untouched project lists nothing
    window = SimpleNamespace(current_mfr=stern)
    before = write_scan.fingerprint(window, project, 0, True)
    (spike1_score_feed if era == "spike1" else score_feed).save(project, True, URL)
    rows = _rows(stern, project)
    assert len(rows) == 1 and rows[0][0].startswith("Score feed: ") and rows[0][2] == "Pending (Network)"
    assert write_scan.fingerprint(window, project, 0, True) != before   # the list is read again
    (spike1_score_feed if era == "spike1" else score_feed).save(project, False, URL)
    assert _rows(stern, project) == []                                  # off, its address kept: nothing to write


def test_a_feed_with_no_usable_address_is_no_change(stern, tmp_path):
    stern.set_era("spike2")
    score_feed.save(str(tmp_path), True, "not an address")
    assert _rows(stern, str(tmp_path)) == []


def test_online_coop_is_said_as_itself(stern, tmp_path):
    stern.set_era("spike2")
    online_coop.save(str(tmp_path), on=True, url=URL, campaign="Spring", machine="Mine",
                     design=dict(online_coop.vanilla_design(), title="Spring"))
    assert [r[0].split(":")[0] for r in _rows(stern, str(tmp_path))] == ["Online co-op"]


SAVES = {
    "Phone Wi-Fi QR codes": lambda p: wifi_qr.save(p, True),
    "Inactivity pauses the timers": lambda p: idle_pause.save(p, True),
    "Co-op play": lambda p: coop_play.save(p, True),
    "Start menu: your changes": lambda p: start_menu.save(p, 20),
}


@pytest.mark.parametrize("words", sorted(SAVES))
def test_a_setting_of_a_spike_2_card_is_a_row(stern, tmp_path, words):
    stern.set_era("spike2")
    SAVES[words](str(tmp_path))
    assert [r[0] for r in _rows(stern, str(tmp_path))] == [words]
    stern.set_era("spike1")                                             # a Spike 1 build takes none of these
    assert _rows(stern, str(tmp_path)) == []


def test_a_setting_its_service_menu_row_lists_is_listed_once(stern, tmp_path):
    stern.set_era("spike2")
    handicap.save(str(tmp_path), True)
    accessibility.save_captions(str(tmp_path), True)
    rows = [r[0] for r in _rows(stern, str(tmp_path))]
    assert "service menu: HANDICAP" in rows and "service menu: CAPTIONS" in rows
    assert all(r.startswith("service menu: ") for r in rows) and len(set(rows)) == len(rows)


def test_every_check_runs_on_an_empty_project(tmp_path):
    """A row's check that raises is taken for "off": none may do that quietly."""
    for table in (write_settings.SPIKE1, write_settings.SPIKE2, write_settings.CGC):
        for _key, tab, words in table:
            assert words(str(tmp_path)) == "", tab


def test_a_cgc_score_feed_is_a_change(manufacturers_by_key, tmp_path):
    project = str(tmp_path)
    data = staged_changes.load(project) or {}
    data[CGF._SF.STAGED_KEY] = {"on": True, "url": URL}
    staged_changes.save(project, data)
    assert [r[2] for r in write_scan.setting_rows(manufacturers_by_key["cgc"], project)] == ["Pending (Network)"]


@pytest.mark.parametrize("text, words", [
    ("feed %s\ntitle X\nport x\n" % URL, ["the score feed"]),
    ("feed %s\ntitle X\nport x\noff\n" % URL, []),                      # switched off, its address kept
    ("title X\nport x\noff\nlight 1 a b\n", ["room lights"]),
    ("feed %s\ntitle X\nport x\nlight 1 a b\n" % URL, ["the score feed", "room lights"]),
])
def test_a_feed_file_says_what_it_does(tmp_path, text, words):
    (tmp_path / "scorefeed.cfg").write_text(text, encoding="utf-8")
    assert staged_modes._feed_said(str(tmp_path / "scorefeed.cfg")) == words


def test_a_title_folders_feed_is_a_row(manufacturers_by_key, monkeypatch, tmp_path):
    jjp, mod = manufacturers_by_key["jjp"], staged_modes.module("jjp_modes")
    monkeypatch.setenv("PAD_JJP_MODES_DIR", str(tmp_path / "root"))
    label = sorted(n[:-5] for n in os.listdir(mod.ports_dir()) if n.endswith(".json"))[0]
    monkeypatch.setattr(mod, "label_for_card", lambda path: label if path else "")
    assert write_scan.setting_rows(jjp, str(tmp_path), "card.iso") == []
    folder = mod.title_dir(label, seed=False)
    os.makedirs(folder)
    before = staged_modes.fingerprint(jjp)
    with open(os.path.join(folder, "scorefeed.cfg"), "w", encoding="utf-8") as f:
        f.write("feed %s\ntitle X\nport x\n" % URL)
    assert [r[0] for r in write_scan.setting_rows(jjp, str(tmp_path), "card.iso")] == ["Score feed"]
    assert staged_modes.fingerprint(jjp) != before
    with open(os.path.join(folder, "lights.show"), "w", encoding="utf-8") as f:
        f.write("show\n")
    assert ("Light shows", "Pending (Hot rails)") in [(r[0], r[2]) for r in write_scan.setting_rows(jjp, str(tmp_path),
                                                                                                    "card.iso")]

