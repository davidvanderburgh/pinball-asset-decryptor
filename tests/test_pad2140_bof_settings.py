"""PAD-2140: Barrels of Fun factory defaults - the compiled-GDScript token
reader/patcher, the settings provider, and the packer's baked-file path.

The scripts here are built by a tiny token encoder below, so nothing needs a
real multi-gigabyte game; the real Winchester / Labyrinth scripts saved in the
ticket's artifacts are checked too when they are there.
"""
import hashlib
import os
import struct
import sys

import pytest

zstandard = pytest.importorskip("zstandard")

from pinball_decryptor.core import default_settings as DS
from pinball_decryptor.plugins.bof import gdc_tokens as G
from pinball_decryptor.plugins.bof import settings as S


# -- a minimal GDScript token-buffer writer (Godot's parse_code_string) ------
_PUNCT = {"[": "BRACKET_OPEN", "]": "BRACKET_CLOSE", "{": "BRACE_OPEN",
          "}": "BRACE_CLOSE", "=": "EQUAL", ":": "COLON", ",": "COMMA",
          ".": "PERIOD", "-": "MINUS", "(": "PARENTHESIS_OPEN",
          ")": "PARENTHESIS_CLOSE", "\n": "NEWLINE", "func": "FUNC",
          ">": "INDENT", "<": "DEDENT"}


def _gdc(tokens, version=101, compress=True):
    names = G.token_names(version)
    ids, consts, toks = [], [], []
    for t in tokens:
        if isinstance(t, tuple):
            kind, v = t
            table = ids if kind == "id" else consts
            if v not in table or kind == "lit" and any(
                    type(x) is not type(v) for x in table if x == v):
                table.append(v)
            idx = max(i for i, x in enumerate(table)
                      if x == v and type(x) is type(v))
            typ = G.IDENTIFIER if kind == "id" else G.LITERAL
        else:
            typ, idx = names.index(_PUNCT[t]), 0
        toks.append(struct.pack("<II", typ | idx << 8 | 0x80, 1))
    head = [len(ids), len(consts), 0] + ([0] if version <= 100 else []) \
        + [len(toks)]
    body = struct.pack("<%dI" % len(head), *head)
    for s in ids:
        raw = s.encode("utf-32-le")
        body += struct.pack("<I", len(s)) + bytes(b ^ 0xB6 for b in raw)
    for v in consts:
        body += G.encode_variant(v)
    body += b"".join(toks)
    if compress:
        return (b"GDSC" + struct.pack("<II", version, len(body))
                + zstandard.ZstdCompressor().compress(body))
    return b"GDSC" + struct.pack("<II", version, 0) + body


def _entry(table, key, fields):
    out = [("id", table), "[", ("lit", key), "]", "=", "{"]
    for i, (k, v) in enumerate(fields):
        out += [("lit", k), ":"]
        if isinstance(v, list):
            out.append("[")
            for j, x in enumerate(v):
                out += ([","] if j else []) + [("lit", x)]
            out.append("]")
        elif isinstance(v, (int, float)) and not isinstance(v, bool) and v < 0:
            out += ["-", ("lit", -v)]
        else:
            out.append(("lit", v))
        if i < len(fields) - 1:
            out.append(",")
    return out + ["}", "\n"]


def _stem(version=101):
    t = ["func", ("id", "_init"), "(", ")", ":", "\n", ">"]
    t += _entry("standard", "balls_per_game", [
        ("type", "INT"), ("min_value", 1), ("max_value", 10),
        ("increments", 1), ("current", 3),
        ("display_string", "01. BALLS PER GAME"), ("default", 3),
        ("desc", "NUMBER OF BALLS PER PLAYER")])
    t += _entry("pricing", "free_play", [
        ("type", "BOOL"), ("current", True),
        ("display_string", "01. FREE PLAY"), ("default", True),
        ("desc", "IF FREEPLAY IS ENABLED ALL COIN/CREDIT ACTIVITY IS DISABLED")])
    t += _entry("feature", "orbit_timeout", [
        ("type", "FLOAT1"), ("min_value", 1.0), ("max_value", 3.0),
        ("increments", 0.5), ("current", 1.5),
        ("display_string", "ORBIT TIMEOUT"), ("default", 1.5)])
    t += _entry("feature", "player_title", [
        ("type", "STRING"), ("current", 0),
        ("options", ["Player", "Visitor", "Guest"]),
        ("display_string", "TITLE USED FOR PLAYERS"), ("default", 0)])
    t += _entry("audio", "balance", [
        ("type", "INT"), ("min_value", -10), ("max_value", 10),
        ("increments", 1), ("current", -2), ("display_string", "BALANCE"),
        ("default", -2)])
    t += _entry("network", "ssid", [("type", "NET"), ("current", "")])
    return _gdc(t + ["<"], version)


def _game(version=101):
    t = ["func", ("id", "_init"), "(", ")", ":", "\n", ">"]
    # the title's own script turns the stock balance back to 0 over the stem
    t += [("id", "audio"), ".", ("id", "balance"), ".", ("id", "current"),
          "=", ("lit", 0), "\n"]
    t += [("id", "audio"), ".", ("id", "balance"), ".", ("id", "default"),
          "=", ("lit", 0), "\n"]
    return _gdc(t + ["<"], version)


def _data(version=101):
    t = ["func", ("id", "load_default_classic"), "(", ")", ":", "\n", ">"]
    for key, title, ini, score in (("grand_champ", "GRAND CHAMP", "SARAH", 5000000),
                                   ("high_score1", "HIGH SCORE 1", "YFM", 4000000)):
        t += _entry("classic_scores", key, [
            ("title", title), ("inits", ini), ("score", score),
            ("key", "score"), ("extra", False)])
    t += _entry("last_scores", "one", [("index", 0), ("score", 0)])
    return _gdc(t + ["<"], version)


def _scripts(version=101):
    return {S.STEM: (_stem(version), None, None),
            S.GAME: (_game(version), None, None),
            S.DATA: (_data(version), None, None)}


# -- the token buffer -------------------------------------------------------
@pytest.mark.parametrize("version", [100, 101])
@pytest.mark.parametrize("compress", [True, False])
def test_token_buffer_reads_and_writes_back(version, compress):
    raw = _gdc([("id", "a"), "=", ("lit", 3), "\n", ("id", "b"), "=",
                ("lit", "x")], version, compress)
    g = G.Gdc(raw)
    assert g.version == version
    assert g.identifiers == ["a", "b"] and g.constants == [3, "x"]
    assert G.Gdc(g.to_bytes()).constants == [3, "x"]
    g.set_literal(2, 7)
    back = G.Gdc(g.to_bytes())
    assert back.literal(2) == 7 and back.literal(6) == "x"
    assert back.types == g.types


def test_variants_round_trip():
    for v in (None, True, False, 0, -5, 2**40, 1.5, 0.1, "", "héllo",
              G.StringName("n")):
        got, end = G.decode_variant(G.encode_variant(v), 0)
        assert got == v and type(got) is type(v)
        assert end == len(G.encode_variant(v))


def test_not_a_compiled_script():
    with pytest.raises(G.GdcError):
        G.Gdc(b"extends Node\n")


# -- rows and slots ---------------------------------------------------------
@pytest.mark.parametrize("version", [100, 101])
def test_rows_from_the_settings_scripts(version):
    rows = {r["name"]: r for r in S.rows_from(_scripts(version))}
    assert "network.ssid" not in rows
    b = rows["standard.balls_per_game"]
    assert (b["kind"], b["default"], b["min"], b["max"], b["label"],
            b["group"]) == ("number", 3, 1, 10, "BALLS PER GAME", "Standard")
    assert b["help"] == "Number of balls per player."
    f = rows["pricing.free_play"]
    assert (f["kind"], f["default"], f["labels"]) == ("toggle", 1, ["Off", "On"])
    o = rows["feature.orbit_timeout"]
    assert o["kind"] == "enum" and o["labels"] == ["1", "1.5", "2", "2.5", "3"]
    assert o["default"] == 1
    p = rows["feature.player_title"]
    assert p["labels"] == ["Player", "Visitor", "Guest"] and p["default"] == 0
    # the title's script set the balance over the shared one's -2
    assert rows["audio.balance"]["default"] == 0
    assert rows["audio.balance"]["min"] == -10


def test_slots_from_the_data_script():
    slots = S.slots_from(_scripts())
    assert [s["label"] for s in slots] == ["classic_scores.grand_champ",
                                           "classic_scores.high_score1"]
    assert slots[0]["display"] == "Grand Champ"
    assert slots[0]["initials"] == "SARAH"
    assert slots[0]["initials_max"] == S.INITIALS_MAX


# -- bake -------------------------------------------------------------------
def test_bake_sets_current_and_default_and_names():
    scripts = _scripts()
    lines = []
    n, out = S.bake_scripts(
        scripts,
        {"standard.balls_per_game": 5, "pricing.free_play": 0,
         "feature.orbit_timeout": 4, "feature.player_title": 2,
         "audio.balance": -3, "nope.nothing": 1},
        {"classic_scores.grand_champ": {"initials": "pad"}},
        log=lambda m, s="info": lines.append(m))
    assert n == 6
    assert set(out) == {S.STEM, S.GAME, S.DATA}
    new = {p: (out.get(p, scripts[p][0]), None, None) for p in scripts}
    rows = {r["name"]: r["default"] for r in S.rows_from(new)}
    assert rows["standard.balls_per_game"] == 5
    assert rows["pricing.free_play"] == 0
    assert rows["feature.orbit_timeout"] == 4
    assert rows["feature.player_title"] == 2
    assert rows["audio.balance"] == -3
    stem = {(t, k): f for t, k, f, _s in G.dict_assignments(G.Gdc(out[S.STEM]))}
    assert stem[("standard", "balls_per_game")]["current"] == 5
    assert stem[("standard", "balls_per_game")]["default"] == 5
    assert stem[("pricing", "free_play")]["current"] is False
    assert stem[("feature", "orbit_timeout")]["current"] == 3.0
    assert S.slots_from(new)[0]["initials"] == "PAD"
    assert S.slots_from(new)[1]["initials"] == "YFM"
    assert any("isn't a setting" in m for m in lines)
    assert any("BALLS PER GAME: 5" in m for m in lines)


def test_bake_keeps_a_minus_sign_working():
    scripts = {S.STEM: (_stem(), None, None)}
    _n, out = S.bake_scripts(scripts, {"audio.balance": 4}, {})
    rows = {r["name"]: r["default"] for r in
            S.rows_from({S.STEM: (out[S.STEM], None, None)})}
    assert rows["audio.balance"] == 4


def test_bake_clamps_to_the_range():
    _n, out = S.bake_scripts({S.STEM: (_stem(), None, None)},
                             {"standard.balls_per_game": 99}, {})
    rows = {r["name"]: r["default"] for r in
            S.rows_from({S.STEM: (out[S.STEM], None, None)})}
    assert rows["standard.balls_per_game"] == 10


def test_nothing_to_bake_changes_nothing():
    assert S.bake_scripts(_scripts(), {}, {}) == (0, {})


# -- the game binary, the pack, and the Write -------------------------------
def _pck_binary(files, base=104):
    body, blob, ofs = bytearray(), bytearray(), 0
    for path, data in files:
        praw = path + b"\0" * (((len(path) + 3) // 4 * 4) - len(path))
        body += struct.pack("<I", len(praw)) + praw
        body += struct.pack("<QQ", ofs, len(data)) + hashlib.md5(data).digest()
        body += struct.pack("<I", 0)
        blob += data
        ofs += len(data)
    hdr = bytearray(104)
    hdr[0:4] = b"GDPC"
    struct.pack_into("<I", hdr, 4, 3)
    struct.pack_into("<III", hdr, 8, 4, 5, 2)
    struct.pack_into("<I", hdr, 20, 2)
    struct.pack_into("<Q", hdr, 24, base)
    struct.pack_into("<Q", hdr, 32, base + ofs)
    pck = bytes(hdr) + bytes(blob) + struct.pack("<I", len(files)) + bytes(body)
    return b"\x7fELF" + b"\0" * 60 + pck + struct.pack("<Q", len(pck)) + b"GDPC"


@pytest.fixture
def game(tmp_path):
    proj = tmp_path / "Winchester"
    proj.mkdir()
    files = [(b"icon.png", b"\x89PNG" + b"\0" * 40),
             (S.STEM.encode(), _stem()), (S.GAME.encode(), _game()),
             (S.DATA.encode(), _data())]
    (proj / "Small.x86_64").write_bytes(b"\0" * 10)
    binary = proj / "GDHarvest.x86_64"
    binary.write_bytes(_pck_binary(files))
    return proj, binary


def test_read_the_game_binary_and_its_project_folder(game):
    proj, binary = game
    assert S.find_binary(str(proj)) == str(binary)
    for path in (str(binary), str(proj)):
        d = S.read(path)
        assert d.where == S.WHERE and d.title == "GDHarvest"
        assert {r["name"] for r in d.rows} >= {"standard.balls_per_game",
                                                "pricing.free_play"}
        assert not any(k.startswith("_") for r in d.rows for k in r)
        assert d.slots[0]["initials"] == "SARAH"


def test_a_fun_file_points_at_the_project_folder(game, tmp_path):
    proj, _b = game
    fun = tmp_path / "winchester_2026.05.27.fun"
    fun.write_bytes(b"x")
    d = S.read(str(fun))
    assert d.rows == [] and d.slots == [] and d.where == S.FUN_WHERE
    assert S.prefer_project(str(fun), str(proj))
    assert not S.prefer_project(str(fun), str(tmp_path / "empty"))
    with pytest.raises(S.BofSettingsError):
        S.read(str(tmp_path))


def test_bof_is_a_default_settings_maker(game):
    from pinball_decryptor.plugins.bof.manufacturer import BOFManufacturer
    assert DS.supported("bof")
    # PAD-2356: without it the tab is hidden and Write never gets the values
    assert BOFManufacturer().capabilities.settings_editor
    d = DS.read("bof", str(game[1]))
    assert d.rows and d.slots


def test_baked_scripts_pack_into_the_binary(game, tmp_path):
    from pinball_decryptor.plugins.bof.may_packer import pack_pck
    _proj, binary = game
    n, files = S.bake(str(binary), {"pricing.free_play": 0,
                                    "standard.balls_per_game": 5},
                      {"classic_scores.grand_champ": {"initials": "PAD"}})
    assert n == 3 and set(files) == {S.STEM, S.DATA}
    out = tmp_path / "out.x86_64"
    logs = []
    st = pack_pck(str(binary), str(tmp_path / "no_changes"), str(out),
                  log_cb=lambda m, s="info": logs.append(m),
                  changed_pck=["-none-"],
                  extra=dict(files, **{"res://missing.gdc": b"x"}))
    assert st["files_replaced"] == 2
    assert any("missing.gdc isn't in this game's pack" in m for m in logs)
    d = S.read(str(out))
    rows = {r["name"]: r["default"] for r in d.rows}
    assert rows["pricing.free_play"] == 0
    assert rows["standard.balls_per_game"] == 5
    assert d.slots[0]["initials"] == "PAD"


def test_write_pipeline_bakes_only_when_asked(game):
    from pinball_decryptor.plugins.bof.pipeline import ModifyPipeline
    _proj, binary = game
    p = ModifyPipeline.__new__(ModifyPipeline)
    p.default_settings = None
    logs = []
    p._log = lambda m, s="info": logs.append(m)
    assert not p._wants_defaults() and p._bake_defaults(str(binary)) == {}
    p.default_settings = {"settings": {"standard.balls_per_game": 5},
                          "high_scores": {}}
    assert p._wants_defaults()
    assert set(p._bake_defaults(str(binary))) == {S.STEM}
    p.default_settings = {"settings": {"standard.balls_per_game": 5}}
    assert p._bake_defaults(str(binary / "gone")) == {}
    assert any("Couldn't write the default settings" in m for m in logs)
    # so the app doesn't end with "The build carries your default settings"
    assert p.default_settings is None


def _bonjovi_binary(path):
    """Bon Jovi's pack: the shared scripts sit under BICS_cooper."""
    path.write_bytes(_pck_binary([(("BICS_" + S.STEM).encode(), _stem()),
                                  (S.GAME.encode(), _game()),
                                  (S.DATA.encode(), _data())]))


def test_bon_jovi_reads_from_its_own_folder_and_says_it_cant_be_built(tmp_path):
    binary = tmp_path / "BonJovi.x86_64"
    _bonjovi_binary(binary)
    d = S.read(str(tmp_path))
    assert {r["name"] for r in d.rows} >= {"standard.balls_per_game",
                                           "pricing.free_play"}
    assert d.where == S.NO_BUILD_WHERE
    # baked files are keyed by the path in the pack, so the packer finds them
    _n, files = S.bake(str(binary), {"standard.balls_per_game": 5}, {})
    assert set(files) == {"BICS_" + S.STEM}
    fun = tmp_path / "bon-jovi_2026.10.01.fun"
    fun.write_bytes(b"x")
    assert S.read(str(fun)).where == S.NO_BUILD_FUN_WHERE


def test_an_encrypted_script_is_refused_with_a_plain_reason(tmp_path,
                                                            monkeypatch):
    from pinball_decryptor.plugins.bof import pck_directory as pd
    binary = tmp_path / "GDCraze_l.x86_64"
    _bonjovi_binary(binary)
    real = pd.read

    def flagged(*a):
        d = real(*a)
        for e in d.entries:
            e["flags"] |= 1
        return d
    monkeypatch.setattr(pd, "read", flagged)
    for call in (lambda: S.read(str(binary)),
                 lambda: S.bake(str(binary), {"standard.balls_per_game": 5},
                                {})):
        with pytest.raises(S.BofSettingsError, match="encrypted"):
            call()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows path rules")
def test_long_path_prefix_on_a_share():
    from pinball_decryptor.plugins.bof import pck_directory as pd
    assert pd._long_path(r"\\wsl.localhost\X\a.bin") == r"\\?\UNC\wsl.localhost\X\a.bin"
    assert pd._long_path(r"C:\a\b.bin") == r"\\?\C:\a\b.bin"
    assert pd._long_path(r"\\?\C:\a") == r"\\?\C:\a"


# -- the real games' scripts (saved from the builds), when present ----------
_ART = os.path.join(os.path.dirname(__file__), "..", "..", "..", "artifacts",
                    "PAD-2140", "bof_proof")


@pytest.mark.parametrize("folder,version,rows,slots", [
    ("gdc_GDHarvest", 101, 118, 8),      # Winchester, Godot 4.5
    ("gdc_GDCraze_l", 100, 170, 32),     # Labyrinth, Godot 4.4
])
def test_real_game_scripts(folder, version, rows, slots):
    base = os.path.join(_ART, folder)
    if not os.path.isdir(base):
        pytest.skip("the game's scripts aren't saved here")
    def _f(name):
        with open(os.path.join(base, name), "rb") as fh:
            return fh.read(), None, None
    scripts = {S.STEM: _f("cooper__autoload_stems__settings_stem.gdc"),
               S.GAME: _f("autoloads__settings.gdc"),
               S.DATA: _f("autoloads__data.gdc")}
    assert G.Gdc(scripts[S.STEM][0]).version == version
    got = {r["name"]: r for r in S.rows_from(scripts)}
    assert len(got) == rows and len(S.slots_from(scripts)) == slots
    assert got["standard.balls_per_game"]["default"] == 3
    assert got["pricing.free_play"]["default"] == 1
    _n, out = S.bake_scripts(scripts, {"standard.balls_per_game": 5}, {})
    assert G.Gdc(out[S.STEM]).to_bytes()
