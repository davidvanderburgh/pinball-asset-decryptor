"""PAD-2529: room lights on every maker whose games PAD puts its runtime in: the settings kept with a title's modes, the
sounds that say a jackpot, the machine's lines with and without a score feed, and the page."""
import importlib
import json
import os

import pytest

from pinball_decryptor.core import jackpot_sounds as JS
from pinball_decryptor.core import room_lights as RL
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
#: maker: (the setting that moves its mode folder, one of its titles)
FOLDER = {"jjp": ("PAD_JJP_MODES_DIR", "GunsNRoses-v03.03"), "spooky": ("PAD_SPOOKY_MODES_DIR", "beetlejuice-2026.09.15.11"),
          "bof": ("PAD_BOF_MODES_DIR", "dune-2026.11.10"), "pb": ("PAD_PB_MODES_DIR", "queen-2.1G"),
          "ap": ("PAD_AP_MODES_DIR", "houdini-21.10.25"), "dp": ("PAD_DP_MODES_DIR", "big_lebowski-1.15")}
URL = "http://192.168.1.50:8080/scores"


def _mod(key):
    return importlib.import_module("pinball_decryptor.plugins.%s.room_lights" % key)


def _rec():
    rec = RL.default()
    rec["on"], rec["lights"] = True, [RL.new_light("wled", "192.168.1.60", "Shelf")]
    return rec


@pytest.fixture(params=sorted(FOLDER))
def maker(request, tmp_path, monkeypatch):
    env, label = FOLDER[request.param]
    mod = _mod(request.param)
    feed = mod._feed()
    monkeypatch.setattr(feed._mk(), "modes_root", lambda: str(tmp_path))
    assert feed.title_refusal(label) == "", label
    return mod, feed, label


# ---- which sounds say a jackpot ----
@pytest.mark.parametrize("name", ["VO_mom_FP_Shoot_Airlock_for_Super_Jackpot", "FF_CS_EOh_Jackpot_READY", "se_BG_jackpot_loop",
                                  "MB_Camp_Attack_JACKPOT_MU_All", "jackpot_is_lit", "JackpotValueIncreased", "collect_the_jackpot",
                                  "jackpot_timer", "BallSaved", "", None])
def test_a_prompt_or_music_is_not_a_jackpot(name):
    assert not JS.is_jackpot(name)


@pytest.mark.parametrize("name", ["Jackpot", "super_jackpot_1", "VO_DoubleJackpot", "Slugworth_Jackpot_02", "bd_JACKPOT_03"])
def test_a_jackpot_scored_is_one(name):
    assert JS.is_jackpot(name)


def test_the_machine_gets_no_more_than_it_keeps():
    names = ["jackpot%04d" % i for i in range(400)] + ["jackpot" + "x" * 200, "jackpot\nlight 1 wled http://1.2.3.4/"]
    got = JS.pick(names + names)
    assert len(got) == JS.MAX and len(set(got)) == JS.MAX and all(len(n) <= JS.NAME_MAX and "\n" not in n for n in got)


#: port file: how many of its sounds say a jackpot (a change to the rule shows here, title by title)
PICKED = json.loads("""{"CHAKAs_LOTLJ_V1.0_GNR_LE_3.03": 77, "DialedIn-v02.02": 73, "EltonJohn-v02.03": 102, "Godfather-v02.03": 55,
 "GunsNRoses-v03.03": 77, "Hobbit-v04.02": 135, "Pirates-v01.01": 64, "ToyStory-v02.04": 136,
 "WizardOfOz-v08.02": 8, "Wonka-v03.03": 198, "abba-1.41": 15, "abba-1.45": 15, "alice_cooper-1.1.0.5": 10,
 "alien-4.1": 6, "alien-4.1.1": 6, "alien-4.1.2": 6, "bbq-24.07.04": 13, "beetlejuice-2026.09.15.11": 88,
 "big_lebowski-1.15": 48, "dune-2026.11.10": 4, "evil_dead-2026.07.15": 48, "galactic_tank_force-25.08.28": 122,
 "galactic_tank_force-26.07.27B": 122, "halloween_78-1.18.1": 35, "hot_wheels-21.10.24": 89,
 "houdini-21.10.25": 10, "labyrinth-2026.01.30": 19, "legends_of_tera-2025.03.01": 17,
 "legends_of_tera-2025.10.08": 18, "legends_of_valhalla-25.08.27": 22, "legends_of_valhalla-26.08.22": 22,
 "oktoberfest-22.09.19": 7, "predator-1.0": 8, "predator-1.0.1": 8, "queen-2.1G": 54,
 "rick_and_morty-2022.09.02": 19, "scooby_doo-2025.12.01.09": 101, "texas_chainsaw-1.00": 39, "ultraman-1.18": 39,
 "winchester-2026.04.29": 17}""")


#: titles with custom modes but no room lights yet: their names go nowhere, and nobody has looked at them (Alice has a
#: "growing jackpot").  A title that gets room lights leaves this list and joins PICKED
NO_LIGHTS = ("AAIW", "FH2", "bonjovi-2026.10.01")


def _ports():
    for folder, _dirs, files in os.walk(TOOLS):
        if os.path.basename(folder) != "ports" or "spike2_emu" in folder or "padvm" in folder:
            continue
        for fn in files:
            if fn.endswith(".json"):
                with open(os.path.join(folder, fn), encoding="utf-8") as f:
                    yield fn[:-5], json.load(f)


def test_every_titles_jackpot_sounds_are_the_ones_looked_at():
    got = {n: len(JS.pick(p.get("sounds"))) for n, p in _ports() if n not in NO_LIGHTS}
    assert {n: c for n, c in got.items() if c} == PICKED


# ---- the settings and the machine's lines ----
def test_lights_alone_write_the_machines_file(maker):
    mod, feed, label = maker
    assert mod.BY_TITLE and mod.refusal(label) == "" and mod.wanted(label) is None and not os.path.exists(feed.cfg_path(label))
    mod.save(label, _rec())
    lines = open(feed.cfg_path(label), encoding="utf-8").read().splitlines()
    assert any(l.startswith("light 1 wled http://192.168.1.60") for l in lines)
    assert any(l.startswith("look 1 playing ") for l in lines) and not any(l.startswith("feed ") for l in lines)
    looks = {l.split()[2] for l in lines if l.startswith("look ")}
    assert looks <= set(mod.moments(label)) | {"save", "normal", "over"}
    assert ("jackpot" in mod.moments(label)) == any(l.startswith("jackpot sound ") for l in lines)
    assert not feed.wanted(label)                                       # no score feed: nobody is posted to
    mod.save(label, RL.default())
    assert not os.path.exists(feed.cfg_path(label)) and mod.wanted(label) is None


def test_the_feed_and_the_lights_do_not_lose_each_other(maker):
    mod, feed, label = maker
    feed.save(label, True, URL)
    mod.save(label, _rec())
    assert feed.wanted(label) == URL and mod.wanted(label)
    feed.save(label, False)
    text = open(feed.cfg_path(label), encoding="utf-8").read()
    assert "\nlight 1 wled " in text and feed.load(label) == (False, URL)
    mod.save(label, RL.default())
    assert feed.load(label) == (False, URL) and "\nlight " not in open(feed.cfg_path(label), encoding="utf-8").read()


def test_the_page_says_what_the_lights_need_not_what_the_feed_needs(maker):
    mod, _feed, label = maker
    for text in (mod.refusal(""), mod.refusal("nosuch-1.0"), mod.goes(label)):
        assert text and "feed" not in text.lower(), text


def test_the_addresses_stay_out_of_a_shared_file():
    from pinball_decryptor.core import title_modes as TM
    from pinball_decryptor.plugins import mode_feed as MF
    assert MF.LIGHTS_NAME in TM.SECRETS and MF.CFG_NAME in TM.SECRETS


def test_a_game_the_feed_cannot_follow_takes_no_lights():
    assert "lights" in _mod("jjp").refusal("HarryPotter-v01.26")


# ---- Chicago Gaming: in the project ----
def test_a_chicago_gaming_project_carries_the_lights_alone(tmp_path):
    from pinball_decryptor.plugins.cgc import score_feed as SF
    CRL = _mod("cgc")
    assert not CRL.BY_TITLE
    CRL.save(str(tmp_path), _rec())
    lines = SF.cfg_text(str(tmp_path), "mm_remake").splitlines()
    assert any(l.startswith("light 1 wled ") for l in lines) and not any(l.startswith("feed ") for l in lines)
    assert SF.is_set(str(tmp_path)) and SF.wanted(str(tmp_path)) == ""


# ---- Spike 3 ----
def test_a_spike_3_card_carries_the_lights_alone(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import mode_write as MW, spike3_modes as S3M
    SRL = _mod("stern")
    monkeypatch.setattr(MW, "spike3_host_refusal", lambda: "")
    monkeypatch.setattr(S3M, "_feed_prof", lambda project, real_card: "prof")
    assert S3M.lights_wanted(str(tmp_path)) == (None, None)
    SRL.save(str(tmp_path), _rec())
    got, prof = S3M.lights_wanted(str(tmp_path))
    assert prof == "prof" and got["lights"][0]["name"] == "Shelf" and S3M.feed_wanted(str(tmp_path)) == ("", None)


def _a64(code, va=0x400000, copies=1):
    """A 64-bit program that holds ``code`` at 0x200 of a segment at ``va``."""
    import struct
    body = b"".join(struct.pack("<I", w) for w in code) * copies
    head = bytearray(0x200)
    head[:5] = b"\x7fELF\x02"
    struct.pack_into("<Q", head, 32, 64)
    struct.pack_into("<H", head, 56, 1)
    struct.pack_into("<IIQQQQ", head, 64, 1, 5, 0, va, va, 0x200 + len(body))
    return bytes(head) + body


#: the opening of Star Wars ELG 1.10's text setter shape, with its distances and offsets made up
SETTER = [0xA9BC7BFD, 0x910003FD, 0xA9025BF5, 0x91004015, 0xA90153F3, 0xAA0003F3, 0xAA1503E0, 0xAA0103F4, 0x94000123, 0x35000200,
          0xF9400A61, 0x91008262, 0xF9400280, 0xEB00005F, 0x54000100, 0xAA1403E1, 0xAA1603E0, 0xF9000280, 0x94000111, 0xF9400A60,
          0x91004000, 0x39000260, 0xF9400A60, 0xEB1402DF, 0x54000060, 0xAA1603F3, 0xAA1303E1, 0xF8410420, 0xEB01001F, 0x54000040]


def test_a_spike_3_text_setter_is_found_by_its_code():
    SRL = _mod("stern")
    want = " ".join(SRL._shape(w) for w in SETTER).split()
    code = [w if s == g else None for w, s, g in zip(SETTER, want, SRL._SET_TEXT)]
    assert None not in code, [(i, s, g) for i, (s, g) in enumerate(zip(want, SRL._SET_TEXT)) if s != g]
    assert SRL.text_setter(_a64(SETTER)) == (0x400200, 0xA9BC7BFD, 0x910003FD)
    assert SRL.text_setter(_a64(SETTER, copies=2)) is None                      # two places: not known, so not hooked
    assert SRL.text_setter(_a64(SETTER[:-1])) is None and SRL.text_setter(b"\x7fELF\x01" + bytes(99)) is None


def test_the_lines_that_say_how_a_spike_3_game_tells(monkeypatch):
    SRL = _mod("stern")
    raw = _a64(SETTER) + b"".join(b"\0%s JACKPOT!" % w for w in (b"RED", b"BLUE", b"GOLD", b"GREEN")) + b"\0"
    monkeypatch.setattr(SRL, "_audits", lambda raw: {115: "AUD_TOTAL_TILTS", 114: "AUD_TOTAL_TILT_WARNINGS",
                                                    193: "AUD_RV_JACKPOTS", 192: "AUD_POP_BUMPER_JACKPOT_INCREASE_AWARDS"})
    port = {"site": {"audit_add": (1, 2, 3)}, "event": [("game_start", "bus", "hook_dispatch")]}
    lines = SRL.card_lines(_rec(), raw, port)
    assert lines[:3] == ["jackpot audit 193", "jackpot text ! at 0x400200 0xa9bc7bfd 0x910003fd", "tilt audit 115"]
    assert not any(l.startswith("tilt") for l in SRL.card_lines(None, raw, port))       # the live events alone
    port["event"].append(("tilt", "bus", "hook_dispatch"))
    port["site"]["set_text"] = (1, 2, 3)
    assert SRL.card_lines(_rec(), raw, port)[:2] == ["jackpot audit 193", "jackpot text !"]
    assert not any(l.startswith("tilt") for l in SRL.card_lines(_rec(), raw, port))


# ---- the page ----
@pytest.mark.parametrize("key", ["jjp", "pb"])
def test_the_page_keeps_them_with_the_titles_modes(tmp_path, monkeypatch, key):
    mod, label = _mod(key), FOLDER[key][1]
    feed = mod._feed()
    monkeypatch.setattr(feed._mk(), "modes_root", lambda: str(tmp_path / "modes"))
    with web_app(tmp_path, mfr=key) as w:
        monkeypatch.setattr("pinball_decryptor.webui.tabs.modes.ModesTab._title_feed", lambda self: (feed, label))
        w.call("network.open_sub", "lights")
        st = w.state("network")["lights"]
        assert not st["missing"], st["missing"]
        w.call("network.lights_look", "tilt", {"level": 40})
        assert mod.load(label)["looks"]["tilt"]["level"] == 40


def test_the_page_says_how_the_settings_reach_a_game_whose_lights_go_with_its_modes():
    """No talk of a project or a card build there: the same choice the Score feed page makes."""
    import pathlib
    js = (pathlib.Path(__file__).parent.parent / "pinball_decryptor/webui/static/js/tabs/network.js").read_text("utf-8")
    assert "follow the game. Saved with this game's modes and put on the machine with them." in js
    assert 'ways=${s.feed_modes ? null : html`<${Ways} n=${n} panel="room_lights" />`}' in js
