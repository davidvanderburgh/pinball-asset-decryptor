"""PAD-2130: handicap and difficulty on the Spooky Unity runtime (PadModes.cs): the same arithmetic as JJP's
(mkjjpmodes.level_scale) and the P-ROC runtime's, each start scaled for the player up from the values as written,
and the operator's page (both flipper buttons held 5 s in attract) that changes the levels and keeps them in
pad_settings.cfg.  The runtime runs inside the game (proven on the Spooky rig); these hold its source to that."""
import importlib.util
import os
import re

import pytest

from pinball_decryptor.plugins.spooky import custom_modes as SM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UNITY = os.path.join(ROOT, "tools", "spooky_emu", "modes", "unity")
CS = os.path.join(UNITY, "PadModes.cs")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def mj():
    return _load("pad_mkjjpmodes_t2130u", os.path.join(ROOT, "tools", "jjp_emu", "mkjjpmodes.py"))


@pytest.fixture(scope="module")
def src():
    with open(CS, encoding="utf-8") as f:
        return f.read()


def _body(src, head, n=1600):
    assert head in src, head
    return src.split(head, 1)[1][:n]


def _ints(src, name):
    return tuple(int(x) for x in re.search(r"int\[\] %s = \{([^}]*)\}" % name, src).group(1).split(","))


def _strs(src, name):
    return tuple(re.findall(r'"([^"]*)"', re.search(r"string\[\] %s = \{([^}]*)\}" % name, src).group(1)))


def test_tables_match_jjp(src, mj):
    assert _ints(src, "HcTime") == tuple(mj.HANDICAP_TIME)
    assert _ints(src, "DfTime") == tuple(mj.DIFFICULTY_TIME)
    assert _strs(src, "DfKeys") == tuple(mj.DIFFICULTY_KEYS)
    assert _strs(src, "DfNames") == tuple(mj.DIFFICULTY_NAMES)
    assert "public const int DfMedium = %d;" % mj.DIFFICULTY_MEDIUM in src
    assert "public const int Players = 4;" in src


def test_scale_is_jjps_formula(src):
    """C#'s integer division truncates, as Python's // does for these (never negative) values."""
    body = _body(src, "public static int Scale(int n, int h, int d, bool count) {", 400)
    assert "if (n <= 0) return n;" in body
    assert "long th = HcShare[h + 3], td = DfTime[d];" in body
    assert "if (count) { th = 200 - th; td = 200 - td; }" in body
    assert "Math.Max(1L, (n * th * td + 5000) / 10000)" in body


def test_each_start_scales_from_the_values_as_written(src):
    load = _body(src, "public void Load() {", 6000)
    assert "PadLevels.Load(Title, Dir);" in load
    assert "m.Seconds0 = m.Seconds; m.Complete0 = m.Complete; m.BallSave0 = m.BallSave; m.MbSave0 = m.MbSave;" in load
    assert 'm.HcOff = m.Get("use_handicap", "yes").Trim().ToLowerInvariant() == "no";' in load
    # the start: levels before its clock is set, and from the base values every time
    start = _body(src, "void StartMode(CMode m) {", 900)
    assert start.index("ApplyLevels(m);") < start.index("m.EndsAt = m.Seconds > 0")
    lv = _body(src, "void ApplyLevels(CMode m) {", 1900)
    assert "m.Seconds = m.Seconds0; m.Complete = m.Complete0; m.BallSave = m.BallSave0; m.MbSave = m.MbSave0;" in lv
    assert "if (!(PadLevels.HcOn || PadLevels.DfOn) || m.HcOff) return;" in lv
    for k, c in (("Seconds", "false"), ("Complete", "true")):
        assert "m.%s = PadLevels.Scale(m.%s0, h, d, %s);" % (k, k, c) in lv
    for k in ("BallSave", "MbSave"):
        assert "m.%s = Math.Min(120, PadLevels.Scale(m.%s0, h, d, false));" % (k, k) in lv
    # the P-ROC runtime's log line, word for word
    for part in ('": player "', '" handicap "', '", difficulty "', '" s ("', '"), shots to finish "', '"), starts "',
                 '"), ball save "', '"), multiball save "'):
        assert part in lv, part
    # the start count: the player up's, only when it is more than one
    need = _body(src, "int Need(CMode m) {", 400)
    assert "if (n <= 1 || m.HcOff) return n;" in need and "PadLevels.Scale(n, h, d, true)" in need
    fire = _body(src, "void Fire(CMode m, string why, bool isSwitch = false, bool count = true) {", 900)
    assert "int need = Need(m);" in fire and "m.StartCount" not in fire
    assert "m.Hits >= Need(m)) Fire(" in _body(src, "public void OnSwitch(int sw) {", 2000)


def test_title_cfg_then_the_saved_choices(src):
    load = _body(src, "public static void Load(Dictionary<string, string> title, string modeDir) {", 3600)
    assert 'PadRuntime.Get(title, "handicap", "")' in load and 'PadRuntime.Get(title, "difficulty", "")' in load
    assert load.index("ParseHandicap(") < load.index("File.ReadAllText(SavePath)")
    assert '"hcap" + (p + 1)' in load and 'got.TryGetValue("difficulty", out ds)' in load
    assert 'public const string SettingsFile = "pad_settings.cfg";' in src
    # the game's own keeping place, else Unity's, else the mode folder
    folder = _body(src, "static string Folder(string modeDir) {", 1200)
    assert 'GetType("staticVars", false)' in folder and '"safe_location"' in folder
    assert folder.index("safe_location") < folder.index("Application.persistentDataPath")
    # the P-ROC runtime's file, written beside and renamed over
    save = _body(src, "public static void Save() {", 1500)   # PAD-2131+2132: both rows saved first
    assert '"# PAD custom mode settings, changed on the machine (PAD-2130)\\n"' in save
    assert '"hcap" + (p + 1) + " = "' in save and '"difficulty = " + DfKeys[Df]' in save
    assert 'string tmp = SavePath + ".tmp";' in save and "rename(tmp, SavePath)" in save


def test_the_settings_page(src):
    page = _body(src, "public static class PadPage {", 9000)
    assert "public const float Hold = 5f, Idle = 20f;" in page
    # attract only: no players, no video mode playing
    assert "lDown && rDown && PadRuntime.Attract && !PadVideo.Any()" in page
    assert "bool l = Glue.SwitchHeld(left), r = Glue.SwitchHeld(right);" in page
    for name in ("left_flipper_button", "leftFlipper", "right_flipper_button", "rightFlipper"):
        assert '"%s"' % name in page
    for line in ('"settings page ready: hold "', '"settings page: OPEN"', '"settings page: CLOSED ("',
                 '"settings page: " + now.Label + " = " + now.Values[now.At]', '"both flippers"', '" s with no press"',
                 '"LEFT FLIPPER: NEXT  RIGHT FLIPPER: CHANGE\\nBOTH FLIPPERS: SAVE AND CLOSE"',
                 'x.Label.ToUpperInvariant() + "  (" + (row + 1) + " of " + rows.Count + ")"',
                 'style.K["panel_color"] = "000000";'):
        assert line in page, line
    assert '"Player " + (p + 1) + " Handicap"' in src and '"Custom Mode Difficulty"' in src
    assert "try { PadPage.Tick(); }" in _body(src, "public void Frame() {", 450)
    assert "PadPage.Ready(Title);" in _body(src, "public void Load() {", 10000)
    # the titles whose glue can stop a switch keep the page's buttons from the game while it is open
    with open(os.path.join(UNITY, "glue_pc.cs"), encoding="utf-8") as f:
        pc = f.read()
    assert pc.count("PadPage.Owns(sw)") == 2


def test_the_checker_keys_are_read_with_levels_on_unity(src, monkeypatch):
    """With unity among mkspkmodes.LEVEL_ENGINES, every key the check takes is still one PadModes.cs reads
    (the test_spooky_modes key test, with the level keys let in)."""
    for more in ("PadMix.cs", "PadTypes.cs"):       # PAD-2367: the ball's, the sounds' and the game types' keys
        with open(os.path.join(os.path.dirname(CS), more), encoding="utf-8") as f:
            src += f.read()
    mk = SM.mk()
    monkeypatch.setattr(mk, "LEVEL_ENGINES", tuple(mk.LEVEL_ENGINES) + ("unity",))
    read = set(re.findall(r'(?:Get\(|SwitchList\(m, |Sound\(m, |Coil\(m, |Lines\(m, )"([a-z_]+)"', src))
    if "shot_lamps" in read:
        read.add("light_shots")                     # PAD-2493: the build writes it out as the lamps to light
    refused = mk.keys_not_here({"engine": "unity"})
    assert "use_handicap" not in refused and "use_handicap" in read
    assert set(mk.KEYS) - {"name", "title"} - refused <= read, set(mk.KEYS) - read - refused
