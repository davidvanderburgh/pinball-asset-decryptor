"""PAD-2097: Visual Pinball table maps are the players'. A map in the
player's own folder (~/.pad-vpx/maps) is used by `padvpx patch`, the tab's
list and the controller with no release; add-map checks and copies one in,
share-map saves one as a .zip with a note, remove-map goes back to the app's.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import zipfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, "tools", "spike2_emu")
VPX = os.path.join(EMU, "vpx")
for p in (EMU, VPX):
    if p not in sys.path:
        sys.path.insert(0, p)

pytestmark = pytest.mark.skipif(not os.path.isdir(VPX), reason="kit not present")


@pytest.fixture
def kit(monkeypatch, tmp_path):
    import padvpx
    import vpxusermaps
    mine = tmp_path / "maps"
    mine.mkdir()
    monkeypatch.setattr(padvpx, "USER_MAPS", str(mine))
    monkeypatch.setattr(vpxusermaps, "USER_MAPS", str(mine))
    return padvpx, vpxusermaps, mine


def _kit_map(name):
    with open(os.path.join(VPX, name), encoding="utf-8") as f:
        return json.load(f)


def test_a_players_map_takes_the_kits_place(kit):
    padvpx, _, mine = kit
    assert not padvpx.maps()["rush_le"]["mine"]
    m = _kit_map("rush_le.shadow.json")
    m["detect"] = m["detect"] + ["MyTweak"]
    (mine / "rush_le.shadow.json").write_text(json.dumps(m), encoding="utf-8")
    got = padvpx.maps()["rush_le"]
    assert got["mine"] and got["map"] == str(mine / "rush_le.shadow.json")
    assert got["replaces"] == os.path.join(VPX, "rush_le.shadow.json")
    assert "MyTweak" in got["detect"]


def test_a_players_new_map_and_a_broken_one(kit):
    padvpx, _, mine = kit
    m = _kit_map("rush_le.shadow.json")
    m["title"] = "my_table"
    (mine / "my_table.shadow.json").write_text(json.dumps(m), encoding="utf-8")
    (mine / "munsters_pro.shadow.json").write_text("{broken", encoding="utf-8")
    got = padvpx.maps()
    assert got["my_table"]["mine"] and not got["my_table"]["replaces"]
    # a broken map of the player's leaves the kit's in play
    assert not got["munsters_pro"]["mine"]


def test_a_generated_tables_map_stays_off_the_list(kit):
    """vpxgen writes maps with no detect words: nothing to patch."""
    padvpx, _, mine = kit
    (mine / "gen_x.shadow.json").write_text(json.dumps({"title": "gen_x", "switches": {"a": {"id": 1}}}),
                                            encoding="utf-8")
    assert padvpx.maps()["gen_x"]["listed"] is False


def test_a_rebuilt_tables_map_keeps_the_kits_patcher_and_gets_it_by_env(kit):
    padvpx, _, mine = kit
    m = _kit_map("ac_dc_remastered_fathawg.vpxmap.json")
    kit_patcher = padvpx.maps()["ac_dc_remastered_fathawg"]["patcher"]
    m.pop("patcher", None)
    (mine / "ac_dc_remastered_fathawg.vpxmap.json").write_text(json.dumps(m), encoding="utf-8")
    info = padvpx.maps()["ac_dc_remastered_fathawg"]
    assert info["patcher"] == kit_patcher
    assert padvpx.patch_env(info)["PAD_VPX_MAP"] == info["map"]
    # the kit's own maps hand nothing over
    assert "PAD_VPX_MAP" not in padvpx.patch_env(padvpx.maps()["godzilla_le"])
    # a shadow map goes to vpxshadow on its command line instead
    assert "PAD_VPX_MAP" not in padvpx.patch_env(dict(padvpx.maps()["rush_le"], mine=True))


def test_only_the_patcher_being_run_takes_the_players_map(monkeypatch):
    import vpxusermaps
    monkeypatch.setenv("PAD_VPX_MAP", r"C:\me\x.vpxmap.json")
    assert vpxusermaps.patcher_map("kit.json", "__main__") == r"C:\me\x.vpxmap.json"
    assert vpxusermaps.patcher_map("kit.json", "patch_walking_dead") == "kit.json"
    monkeypatch.delenv("PAD_VPX_MAP")
    assert vpxusermaps.patcher_map("kit.json", "__main__") == "kit.json"


def test_every_patcher_reads_its_map_through_patcher_map():
    for f in os.listdir(VPX):
        if f.startswith("patch_") and f.endswith(".py"):
            text = open(os.path.join(VPX, f), encoding="utf-8").read()
            m = re.search(r"^MAP = (.*)$", text, re.M)
            if m:
                assert "vpxusermaps.patcher_map(" in m.group(1) and "__name__" in m.group(1), f


def test_add_map_refuses_what_would_not_play(kit, tmp_path):
    _, U, mine = kit
    bad = tmp_path / "bad.json"
    bad.write_text("{nope", encoding="utf-8")
    empty = tmp_path / "empty.shadow.json"
    empty.write_text(json.dumps({"title": "rush_le", "detect": ["x"]}), encoding="utf-8")
    title = tmp_path / "t.shadow.json"
    title.write_text(json.dumps({"title": "Rush LE!", "switches": {"a": {"id": 1}}}), encoding="utf-8")
    new_rom = tmp_path / "newgame.vpxmap.json"
    new_rom.write_text(json.dumps({"title": "newgame", "solenoids": {"1": {}}}), encoding="utf-8")
    other = tmp_path / "x.vpxmap.json"
    other.write_text(json.dumps({"title": "x", "patcher": "nothere.py", "solenoids": {"1": {}}}), encoding="utf-8")
    for f, words in ((bad, "not readable JSON"), (empty, "no switches, coils or lights"),
                     (title, "short name"), (new_rom, "need a patcher"), (other, "does not have")):
        with pytest.raises(U.MapError, match=words):
            U.add(str(f), str(mine))
    assert not list(mine.iterdir())


def test_add_share_and_add_back_keeps_the_old_one(kit, tmp_path):
    padvpx, U, mine = kit
    m = _kit_map("rush_le.shadow.json")
    src = tmp_path / "my rush.json"                   # any name: the title is in it
    src.write_text(json.dumps(m), encoding="utf-8")
    got = U.add(str(src), str(mine))
    assert got["title"] == "rush_le" and got["replaces_app"] and not got["kept_old"]
    assert (mine / "rush_le.shadow.json").is_file()
    shared = U.share("rush_le", str(tmp_path / "shared"), padvpx.maps())
    assert shared["path"].endswith("shared.zip") and shared["mine"]
    with zipfile.ZipFile(shared["path"]) as z:
        assert sorted(z.namelist()) == ["About this map.txt", "rush_le.shadow.json"]
        note = z.read("About this map.txt").decode()
    assert "Table: Rush LE Tribute" in note and "drhotwing" in note and "Rush LE ver" in note
    again = U.add(shared["path"], str(mine))
    assert again["kept_old"] and os.path.isfile(again["kept_old"])
    assert os.path.basename(again["kept_old"]).endswith(".shadow.json")
    dest = U.remove("rush_le", str(mine))
    assert os.path.isfile(dest) and not (mine / "rush_le.shadow.json").exists()
    with pytest.raises(U.MapError):
        U.remove("rush_le", str(mine))


def test_a_starter_map_is_added_under_its_title(kit, tmp_path):
    _, U, mine = kit
    f = tmp_path / "rush_le.starter.shadow.json"
    m = _kit_map("rush_le.shadow.json")
    m.pop("title")
    f.write_text(json.dumps(m), encoding="utf-8")
    assert U.add(str(f), str(mine))["title"] == "rush_le"
    assert (mine / "rush_le.shadow.json").is_file()


def test_the_commands_answer_json_for_the_tab(tmp_path):
    env = dict(os.environ, USERPROFILE=str(tmp_path), HOME=str(tmp_path))
    src = tmp_path / "m.json"
    shutil.copy(os.path.join(VPX, "rush_le.shadow.json"), src)

    def pv(*a):
        r = subprocess.run([sys.executable, os.path.join(VPX, "padvpx.py")] + list(a) + ["--json"],
                           env=env, capture_output=True, text=True, timeout=120)
        return r.returncode, json.loads(r.stdout.strip().splitlines()[-1])

    code, got = pv("add-map", str(src))
    assert code == 0 and got["title"] == "rush_le" and got["replaces_app"]
    code, got = pv("maps")
    row = [r for r in got["maps"] if r["title"] == "rush_le"][0]
    assert row["mine"] and row["replaces"]
    code, got = pv("share-map", "rush_le", "--out", str(tmp_path / "s.zip"))
    assert code == 0 and os.path.isfile(got["path"])
    code, got = pv("remove-map", "rush_le")
    assert code == 0 and got["app_map"]
    code, got = pv("remove-map", "rush_le")
    assert code == 1 and "no map of your own" in got["error"]


# -- the tab --------------------------------------------------------------

def test_the_prompt_names_only_commands_the_kit_has():
    from pinball_decryptor.webui.tabs import vpx as V
    import padvpx
    used = set(re.findall(r"padvpx ([a-z][a-z-]+)", V.MAPPING_PROMPT))
    assert {"checklist", "probe", "match-leds", "stubs", "patch", "add-map", "share-map", "titles"} <= used
    for cmd in used:
        assert re.search(r"padvpx %s\b" % re.escape(cmd), padvpx.__doc__), cmd
    # the flags it names are the commands' own
    assert "--table" in padvpx.__doc__ and "--into" in padvpx.__doc__ and "--press" in padvpx.__doc__
    assert ".pad-vpx" in V.MAPPING_PROMPT and "maps" in V.MAPPING_PROMPT


def test_the_words_say_maps_are_the_players():
    from pinball_decryptor.webui.tabs import vpx as V
    assert "made and shared by players" in V.AUTHORS_INTRO
    assert "made and shared by players" in V.TABLES_TIP
    # David: the shipped maps are a starting point no longer updated, and the
    # communities are where maps are found and shared
    assert "no longer updated" in V.AUTHORS_INTRO
    assert "spike2-vpx" in V.MAPS_COMMUNITY and "Unspike" in V.MAPS_COMMUNITY
    for text in (V.AUTHORS_INTRO, V.MAPS_TIP) + tuple(V.MAPPING_STEPS):
        assert "see the" not in text.lower() and "as the" not in text.lower()


def test_the_tab_adds_shares_and_removes_through_the_kit(monkeypatch, tmp_path):
    from tests.test_vpx_tab import _Win, _wait
    from pinball_decryptor.webui.tabs import vpx as V
    from pinball_decryptor.core import runtime
    monkeypatch.setattr(V.sys, "platform", "win32")
    monkeypatch.setenv("PAD_VPX_PICTURES", str(tmp_path / "pictures"))
    monkeypatch.setattr(V.os.path, "isfile", lambda p, _f=os.path.isfile: True if p.endswith("vpxsetup.py") else _f(p))
    monkeypatch.setattr(runtime, "status", lambda **k: ("ready", "Runtime 6."))
    calls = []
    answers = {"add-map": {"title": "rush_le", "replaces_app": True, "kept_old": "", "warnings": []},
               "share-map": {"path": r"C:\x\rush_le - PAD table map.zip"},
               "remove-map": {"title": "rush_le", "app_map": True}}

    def fake(self, script, args, timeout=0, on_line=None):
        calls.append((script, list(args)))
        if args[0] == "state":
            return {"tables": [], "maps": [{"title": "rush_le", "mine": True, "replaces": True}]}
        return dict(answers.get(args[0], {}))
    monkeypatch.setattr(V.VpxTab, "_kit", fake)
    win = _Win(pick=r"C:\Downloads\rush_le.zip")
    win.ask_save = lambda *a, **k: r"C:\x\rush_le - PAD table map.zip"
    t = V.VpxTab(win)
    assert t.add_map()
    _wait(t)
    assert ("padvpx.py", ["add-map", os.path.normpath(r"C:\Downloads\rush_le.zip"), "--json"]) in calls
    assert any("in place of the app's map" in x for _, x in win.lines)
    assert t.share_map("rush_le")
    _wait(t)
    assert ("padvpx.py", ["share-map", "rush_le", "--out", os.path.normpath(r"C:\x\rush_le - PAD table map.zip"),
                          "--json"]) in calls
    assert t.remove_map("rush_le")
    _wait(t)
    assert any("plays with the app's map again" in x for _, x in win.lines)
    win.pick = ""
    n = len(calls)
    assert t.add_map() is False and len(calls) == n
