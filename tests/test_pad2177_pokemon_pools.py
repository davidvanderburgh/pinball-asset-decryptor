"""PAD-2177: Pokemon's native roster and Discover encounter pools (Spike 3, LE and Pro 0.88).

The real-program tests read ``PAD_S3_PROGRAMS/<title>-0.88.game`` (skipped without it) and run
the game's own Discover pick under unicorn (scripts/proof_pad2177_pools.py) on an edited
program; the rest use a :class:`Dex` built by hand.
"""

import importlib.util
import os
import struct

import pytest

from pinball_decryptor.plugins.stern import pokemon_dex as P

PROGS = os.environ.get("PAD_S3_PROGRAMS", "")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _raw(title):
    path = os.path.join(PROGS, "%s-0.88.game" % title)
    if not PROGS or not os.path.isfile(path):
        pytest.skip("PAD_S3_PROGRAMS has no %s-0.88.game" % title)
    with open(path, "rb") as f:
        return f.read()


_DEX = {}


def _dex(title):
    if title not in _DEX:
        _DEX[title] = P.Dex(_raw(title))
    return _DEX[title]


def _proof():
    spec = importlib.util.spec_from_file_location(
        "proof_pad2177", os.path.join(ROOT, "scripts", "proof_pad2177_pools.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# -- a Dex by hand ---------------------------------------------------------------------------

def _species(dex, name, slot=1):
    rec = struct.pack("<I4xI4xQIIIIIII", dex, dex, 0, 40, 0, 1, 0, 0x300 + dex, slot, 0)
    return P.Species(rec + bytes(P._REC - len(rec)), name)


def _fake():
    d = P.Dex.__new__(P.Dex)
    d.species = {s.dex: s for s in (_species(1, "Bulbasaur"), _species(4, "Charmander"),
                                    _species(7, "Squirtle"), _species(25, "Pikachu"),
                                    _species(143, "Snorlax", slot=0))}
    d.pools = {b: [(1, 20)] for b in range(4)}
    d.props, d.map_addr = None, 0      # no property table found: nothing can be made catchable
    d.stock_n, d.new = len(d.species), {}
    return d


def test_a_file_names_species_by_dex_or_by_name_with_tabs_or_commas():
    d = _fake()
    csv_text = "biome,dex,weight\nForest,1,20\nLake,7,5\nDesert,4,1\nMountain,25,3\n"
    tsv_text = "Biome\tName\tWeight\nforest\tbulbasaur\t20\ncoast\tSquirtle\t5\n" \
               "Desert\tCharmander\t1\nMountain\tPikachu\t3\n"
    want = {2: [(1, 20)], 0: [(7, 5)], 1: [(4, 1)], 3: [(25, 3)]}
    assert d.parse_pools(csv_text) == want
    assert d.parse_pools(tsv_text) == want


@pytest.mark.parametrize("text, says", [
    ("biome,dex,weight\nSwamp,1,20\n", "line 2: 'Swamp' is not a biome"),
    ("biome,dex,weight\nForest,999,20\n", "the game has no species 999"),
    ("biome,name,weight\nForest,Mewthree,20\n", "no species called 'Mewthree'"),
    ("biome,dex,weight\nForest,143,20\nLake,1,1\nDesert,1,1\nMountain,1,1\n",
     "Snorlax (143) can't be caught"),
    ("biome,dex,weight\nForest,1,0\nLake,1,1\nDesert,1,1\nMountain,1,1\n",
     "Forest needs at least one species with a weight above 0"),
    ("biome,dex,weight\nForest,1,20001\nLake,1,1\nDesert,1,1\nMountain,1,1\n",
     "weights go from 0 to 10000"),
    ("dex,weight\n1,20\n", "the first line has to name the columns"),
])
def test_a_bad_file_is_refused_with_its_line(text, says):
    with pytest.raises(P.DexError) as e:
        _fake().parse_pools(text)
    assert says in str(e.value)


def test_the_four_pools_share_the_block_desert_and_mountain_one_length():
    pools = {2: [(1, 1)] * 100, 0: [(1, 1)] * 41, 1: [(1, 1)] * 10, 3: [(1, 1)] * 49}
    first, need = P._layout(pools)
    # Forest at the start, each next one on a 16-byte (2-row) boundary
    assert first == {2: 0, 0: 100, 1: 142, 3: 192}
    assert need == 241 <= P.TOTAL_ROWS
    assert P._layout({2: [(1, 1)] * 75, 0: [(1, 1)] * 53, 1: [(1, 1)] * 56,
                      3: [(1, 1)] * 56}) == ({2: 0, 0: 76, 1: 130, 3: 186}, 242)
    d = _fake()
    with pytest.raises(P.DexError, match="room for 242"):
        d.check({2: [(1, 1)] * 100, 0: [(1, 1)] * 41, 1: [(1, 1)], 3: [(1, 1)] * 51})


def test_the_staged_pools_are_kept_in_the_project(tmp_path):
    assert P.load(str(tmp_path)) is None
    pools = {2: [(1, 20), (25, 5)], 0: [(7, 10)], 1: [(4, 1)], 3: [(25, 0), (1, 3)]}
    P.save(str(tmp_path), pools)
    assert P.load(str(tmp_path)) == pools
    P.save(str(tmp_path), None)
    assert P.load(str(tmp_path)) is None


def test_the_card_write_puts_staged_pools_into_the_program(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import spike3_write, spike3_settings
    P.save(str(tmp_path), {b: [(1, 20)] for b in range(4)})
    seen = []
    monkeypatch.setattr(spike3_settings, "_patch_programs",
                        lambda vol, patch, log, whole=None: seen.append((vol, patch, whole)))
    spike3_write._stock_words(None, "orig.img", str(tmp_path), lambda *a, **k: None,
                              key_source=object(), vol="VOL", whole={"game": "host"})
    assert len(seen) == 1 and seen[0][0] == "VOL" and seen[0][2] == {"game": "host"}


# -- the real programs -----------------------------------------------------------------------

@pytest.mark.parametrize("title", P.TITLES)
def test_the_roster_and_pools_are_read_from_the_program(title):
    d = _dex(title)
    assert len(d.species) == 377
    assert sum(s.collectible for s in d.species.values()) == 245
    bulba, ivy = d.species[1], d.species[2]
    assert (bulba.name, bulba.value, bulba.evolves_from, bulba.slot) == ("Bulbasaur", 40, 0, 1)
    assert (ivy.name, ivy.evolves_from, ivy.slot) == ("Ivysaur", 1, 0)
    assert d.species[1011].name == "Dipplin"
    assert {P.BIOMES[b]: len(r) for b, r in d.pools.items()} == \
        {"Lake": 53, "Desert": 56, "Forest": 75, "Mountain": 56}
    assert sum(len(r) for r in d.pools.values()) == 240
    assert d.pools[2][0] == (10, 20)                  # Forest opens with Caterpie
    assert d.pools[0][0] == (54, 20)                  # Lake with Psyduck
    assert all(d.species[x].collectible for r in d.pools.values() for x, _w in r)


@pytest.mark.parametrize("title", P.TITLES)
def test_the_stock_pools_give_the_program_back_byte_for_byte(title):
    d = _dex(title)
    assert d.parse_pools(d.pools_text(sep="\t")) == d.pools
    assert d.patched(d.pools) == d.raw
    assert d.roster_text().splitlines()[1] == "1,Bulbasaur,,10,14,40,1,"


@pytest.mark.parametrize("title", P.TITLES)
def test_the_games_own_pick_follows_the_edited_pools(title):
    d = _dex(title)
    text = ("biome,name,weight\nForest,Pikachu,30\nForest,Bulbasaur,10\nForest,Eevee,0\n"
            "Forest,Caterpie,60\nDesert,Charmander,1\nLake,Squirtle,5\nLake,Magikarp,95\n"
            "Lake,Lapras,25\nMountain,Onix,7\nMountain,Larvitar,3\nMountain,Dratini,10\n")
    new = d.patched(d.parse_pools(text))
    assert len(new) == len(d.raw)
    proof = _proof()
    f = proof.picker(d)
    # dex: rolls (Caterpie 10, Pikachu 25, Bulbasaur 1; Eevee at 0 is never met)
    want = {2: {10: 60, 25: 30, 1: 10}, 0: {7: 5, 129: 95, 131: 25}, 1: {4: 1},
            3: {95: 7, 246: 3, 147: 10}}
    for b, odds in want.items():
        got, total = proof.odds(new, b, f)
        assert dict(got) == odds and total == sum(odds.values()), (P.BIOMES[b], got)
    got, _t = proof.odds(new, 2, f, exclude=25)        # the species just met is skipped
    assert dict(got) == {10: 60, 1: 10}
    stock, total = proof.odds(d.raw, 2, f)
    assert total == 880 and len(stock) == 75


# -- the app's Encounters page ---------------------------------------------------------------

def test_the_page_shows_each_place_with_weights_and_chances(tmp_path):
    d, project = _fake(), str(tmp_path)
    st = P.page_state(project, d)
    assert not st["edited"] and not st["problem"] and st["species"] == 5 and st["catchable"] == 4
    assert [x["name"] for x in st["places"]] == ["Forest", "Lake", "Desert", "Mountain"]
    with pytest.raises(P.DexError, match="Forest"):          # no one left to meet there: refused, nothing staged
        P.set_weight(project, d, 2, 1, 0)
    assert P.load(project) is None
    P.save(project, {0: [(1, 20)], 1: [(1, 20)], 2: [(25, 30), (1, 10)], 3: [(1, 20)]})
    forest = P.page_state(project, d)["places"][0]["rows"]
    assert [(r["name"], r["weight"], r["pct"]) for r in forest] == [("Pikachu", 30, 75.0), ("Bulbasaur", 10, 25.0)]
    with pytest.raises(P.DexError):
        P.set_weight(project, d, 2, 25, P.MAX_WEIGHT + 1)


def test_the_page_saves_and_loads_files(tmp_path):
    d, project = _fake(), str(tmp_path / "proj")
    os.makedirs(project)
    tsv = tmp_path / "pools.tsv"
    tsv.write_text("biome\tname\tweight\nforest\tPikachu\t30\nlake\tSquirtle\t5\n"
                   "desert\tCharmander\t1\nmountain\tBulbasaur\t3\n", encoding="utf-8")
    P.import_file(project, d, str(tsv))
    assert P.load(project)[2] == [(25, 30)]
    out = tmp_path / "back.csv"
    P.export_pools(project, d, str(out))
    assert out.read_text(encoding="utf-8").splitlines()[:2] == ["biome,dex,name,weight", "Forest,25,Pikachu,30"]
    P.export_species(d, str(tmp_path / "all.tsv"))
    assert (tmp_path / "all.tsv").read_text(encoding="utf-8").splitlines()[1].split("\t")[:2] == ["1", "Bulbasaur"]
    P.save(project, None)
    assert P.load(project) is None


def test_the_play_options_tab_offers_encounters_on_pokemon_only(tmp_path, monkeypatch):
    from pinball_decryptor.webui.tabs import playopts as PO
    assert ("encounters", "Encounters", "list") in PO.SUBS
    card = tmp_path / "pokemon.raw"
    card.write_bytes(b"x")
    tab = PO.PlayOptionsTab.__new__(PO.PlayOptionsTab)
    tab.window = type("W", (), {"service": lambda self, ns: None})()
    monkeypatch.setattr(tab, "_enc_card", lambda project: "", raising=False)
    assert tab._encounters("P") == {"offered": False}
    assert "encounters" not in [x["key"] for x in tab._subs("P")]
    monkeypatch.setattr(tab, "_enc_card", lambda project: str(card), raising=False)
    st = os.stat(card)
    monkeypatch.setitem(P._CARD_DEX, (os.path.abspath(card), st.st_mtime_ns, st.st_size), (_fake(), None))
    got = tab._encounters(str(tmp_path))
    assert got["offered"] and len(got["places"]) == 4
    assert "encounters" in [x["key"] for x in tab._subs(str(tmp_path))]
    page = open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "playopts.js"),
                encoding="utf-8").read()
    for rpc in ("playopts.enc_import", "playopts.enc_export", "playopts.enc_set_weight", "playopts.enc_reset",
                "playopts.enc_add", "playopts.enc_remove"):
        assert rpc in page and hasattr(PO.PlayOptionsTab, rpc.split(".")[1])


# ---------- phase 2: species the game can't catch, made catchable by the card ----------

@pytest.mark.parametrize("title, table, count, smap", [
    ("pokemon_le", 0x3208240, 0x3207e30, 0x33375e8),
    ("pokemon_pro", 0x320a250, 0x3209e38, 0x33377a8)])
def test_the_player_property_table_and_species_map_are_found(title, table, count, smap):
    d = _dex(title)
    assert (d.props.table_got, d.props.count_got, d.props.count, d.props.flags) == (table, count, 266, 380)
    assert d.map_addr == smap
    assert sum(1 for n in d.props.names if n[7:].isdigit() and n.startswith("pok_pk_")) == 245


def test_a_species_the_game_cant_catch_gets_a_property_of_its_own():
    d = _dex("pokemon_le")
    ivysaur = d.species[2]
    assert ivysaur.slot == 0                         # the stock game can't catch Ivysaur
    forest = P.BIOMES.index("Forest")
    pools = {b: list(v) + ([(2, 900)] if b == forest else []) for b, v in d.pools.items()}
    d.check(pools)                                   # no longer refused
    assert d.made_catchable(pools) == [2]
    assert d.extra_properties(pools) == [("pok_pk_0002", 380)]
    cfg = d.dex_cfg(pools).splitlines()
    assert "props 0x3208240 0x3207e30 266" in cfg
    assert "map 0x33375e8 %d" % len(d.species) in cfg
    assert "prop pok_pk_0002 380" in cfg and "slot 2 266" in cfg
    # a weight of 0 makes nothing catchable; the stock pools need no dex.cfg at all
    assert d.dex_cfg({b: list(v) + ([(2, 0)] if b == forest else []) for b, v in d.pools.items()}) == ""
    assert d.dex_cfg(d.pools) == ""


def test_the_card_gets_dex_cfg_and_says_so(tmp_path):
    from pinball_decryptor.plugins.stern import mode_write as MW
    result = MW.ModePlan(project=str(tmp_path), profile=None, port="", build=None)
    text = "props 0x1 0x2 266\nmap 0x3 377\nprop pok_pk_0002 380\nslot 2 266\n"
    MW.dex_into(result, str(tmp_path / "scratch"), text)
    assert open(result.dex_file, encoding="utf-8").read() == text
    assert any(ln.startswith("species: 1 Pokemon") for ln in result.lines)


def test_offline_insider_keeps_the_added_properties():
    from pinball_decryptor.core import offline_insider as OI
    rows = OI.card_added_properties("# x\nprops 0x1 0x2 266\nprop pok_pk_0002 380\nslot 2 266\nprop bad\n")
    assert rows == [("pok_pk_0002", 380)]
    raw = _raw("pokemon_le")
    text = OI.properties_text(raw, rows)
    assert text.startswith(OI.properties_text(raw)) and text.endswith("pok_pk_0002 380\n")
    assert "pok_pk_0002" in {i["property"] for i in OI.achievement_list(raw, rows)}
    assert OI.properties_text(b"not a program", rows) == ""


def test_the_runtime_adds_the_rows_before_the_game_starts_and_the_slots_on_its_first_tick():
    src = open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"),
               encoding="utf-8").read()
    start = src.index("addcab_arm();", src.index("pad_mode_start"))
    assert src.index("dex_arm();", start) - start < 200
    tick = src.index("if (!started)", src.index("static void on_tick"))
    assert tick < src.index("dex_slots();", tick) < src.index("m->init", tick)
    for words in ('"invalid")', "dex_map + 0x28", "node + 0x20", "node + 0x4c"):
        assert words.replace(" ", "") in src.replace(" ", ""), words


# -- phase 3: species the program has no record of -----------------------------------------------

_GODOT = """number,name,energy_type_1,energy_type_2,biome,relative_scale,size,hit_points,evolves_from,char_color_1,char_color_2,is_mirror,category,description,H,in_game,collectable,batch
0,,Grass,,N/A,1,Small,10,Blank,blue,yellow,TRUE,,,,FALSE,FALSE,1
1,Bulbasaur,Grass,Poison,N/A,1,Small,40,Blank,blue,green,FALSE,Seed,"Seeds, on its back.",28,TRUE,TRUE,1
144,Articuno,Ice,Flying,N/A,1,Large,120,Blank,blue,white,FALSE,Freeze,"A bird.",17,FALSE,FALSE,1
152,Chikorita,Grass,,Forest,1,Small,40,Blank,green,yellow,FALSE,Leaf,"A leaf.",9,TRUE,TRUE,4
153,Bayleef,Grass,,Forest,1,Medium,60,Chikorita,green,yellow,FALSE,Leaf,"Leaves.",12,TRUE,FALSE,4
154,Meganium,Grass,,Forest,1,Large,80,Bayleef,green,pink,FALSE,Herb,"A flower.",18,TRUE,FALSE,4
155,Cyndaquil,Fire,,Desert,1,Small,40,Blank,red,yellow,FALSE,Mouse,"No picture yet.",9,TRUE,TRUE,4
9999,Skip,Skip,,N/A,1,Medium,0,Blank,grey,grey,FALSE,,,,,,
"""


def _with_props():
    d = _fake()
    d.props = P.Props(0x3208240, 0x3207e30, 266, ["invalid"], 380)
    d.map_addr = 0x33375e8
    return d


def test_godot_rows_with_a_picture_become_species_records():
    d = _fake()
    found = {s.dex: s for s in P.godot_species(_GODOT, {0, 1, 144, 152, 153, 154, 9999}, d.species)}
    assert sorted(found) == [1, 144, 152, 153, 154]       # no row 0 or 9999, Cyndaquil has no picture
    a = found[144]
    assert (a.name, a.value, a.evolves_from, a.type1, a.type2) == ("Articuno", 120, 0, 12, 8)
    assert P.TYPES[a.type1] == "Ice" and P.TYPES[a.type2] == "Flying"
    assert (a.asset, a.slot, a.flag) == (0, 0, 0)          # no cry, and kept only once the card gives it a property
    assert found[154].evolves_from == 153 and found[153].evolves_from == 152
    d.add_species(found.values())
    assert sorted(d.new) == [144, 152, 153, 154] and d.species[1].name == "Bulbasaur"


def test_added_species_go_into_dex_cfg_with_a_property_each_one_is_met():
    d = _with_props()
    d.add_species(P.godot_species(_GODOT, {144, 152, 153, 154}, d.species))
    pools = {b: [(1, 20)] for b in range(4)}
    pools[2] = [(1, 20), (152, 50), (143, 10)]
    d.check(pools)
    assert d.new_needed(pools) == [152, 153, 154]         # Chikorita, and what it evolves into
    assert d.made_catchable(pools) == [143, 152]
    cfg = d.dex_cfg(pools).splitlines()
    assert "map 0x33375e8 5" in cfg                          # the program's own count, not the added ones
    assert cfg.count("prop pok_pk_0143 380") == 1 and cfg.count("prop pok_pk_0152 380") == 1
    assert "slot 143 266" in cfg and not any(ln.startswith("slot 152") for ln in cfg)
    assert "species 152 40 0 10 0 0 267 1 Chikorita" in cfg
    assert "species 153 60 152 10 0 0 0 0 Bayleef" in cfg
    assert "species 154 80 153 10 0 0 0 0 Meganium" in cfg
    pools[2] = [(1, 20), (152, 0)]
    assert d.dex_cfg(pools) == ""                           # weight 0: never met, nothing added


def test_added_species_are_staged_with_the_pools(tmp_path):
    d = _with_props()
    d.add_species(P.godot_species(_GODOT, {144}, d.species))
    pools = {b: [(1, 20)] for b in range(4)}
    pools[0] = [(1, 20), (144, 5)]
    P.save(str(tmp_path), pools, d)
    got = P.load_new(str(tmp_path))
    assert [s.facts() for s in got] == [[144, "Articuno", 120, 0, 12, 8]]
    again = _with_props()
    again.add_species(got)
    assert again.dex_cfg(pools) == d.dex_cfg(pools)
    P.save(str(tmp_path), None)
    assert P.load_new(str(tmp_path)) == []


def test_a_names_file_can_name_an_added_species(tmp_path):
    d = _with_props()
    d.add_species(P.godot_species(_GODOT, {144}, d.species))
    pools = d.parse_pools("biome,name,weight\nForest,Bulbasaur,10\nForest,Articuno,30\nLake,Pikachu,1\n"
                          "Desert,Squirtle,1\nMountain,Charmander,1\n")
    assert pools[2] == [(1, 10), (144, 30)]
    assert "yes" in d.roster_text().splitlines()[-1]
    P.save(str(tmp_path), pools, d)
    page = P.page_state(str(tmp_path), d)
    assert [r["extra"] for r in page["places"][0]["rows"]] == [False, True]
    assert page["new"] == ["Articuno"] and page["can_add"] == 1 and page["species"] == 5


def test_the_extracted_godot_project_gives_the_owners_own_species(tmp_path):
    import json
    from pinball_decryptor.plugins.stern import spike3_godot_project as GP
    proj = tmp_path / GP.PROJECT_DIR
    (proj / GP.META_DIR).mkdir(parents=True)
    (proj / GP.META_DIR / GP.META_FILE).write_text(json.dumps({"pack": "games/pokemon_le/assets/godot/main.pck"}))
    (proj / "data").mkdir()
    (proj / "data" / "pokemon_data.txt").write_text(_GODOT, encoding="utf-8")
    pics = proj.joinpath(*P.GODOT_PICTURES.rstrip("/").split("/"))
    pics.mkdir(parents=True)
    for n in ("152_CHIKORITA_3up.png", "153_BAYLEEF_3up.png.import", "notes.txt"):
        (pics / n).write_bytes(b"")
    text, dexes = P.project_godot(str(tmp_path))
    assert text == _GODOT and dexes == {152, 153}
    assert P.project_godot(str(tmp_path / "nothing")) is None


def test_the_real_program_takes_an_added_species():
    d = _dex("pokemon_le")
    assert d.species[669].name == "Flab\u00e9b\u00e9"          # Latin-1 in the program
    e = P.Dex(d.raw)
    e.add_species(P.godot_species(_GODOT, {144}, e.species))
    pools = {b: list(r) for b, r in e.pools.items()}
    pools[2].append((144, 2000))
    out = e.patched(pools)
    assert len(out) == len(d.raw) and struct.pack("<II", 144, 2000) in out[e.base_off:e.base_off + 8 * P.TOTAL_ROWS]
    cfg = e.dex_cfg(pools)
    assert "species 144 120 0 12 8 0 266 1 Articuno" in cfg and "map 0x33375e8 377" in cfg
    with pytest.raises(P.DexError):
        P.Dex(d.raw).patched(pools)                          # not without the added species


def test_the_runtime_puts_added_species_in_the_game_map():
    src = open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"),
               encoding="utf-8").read()
    body = src[src.index("static int dex_insert"):src.index("#else", src.index("static int dex_insert"))]
    assert '"_ZSt29_Rb_tree_insert_and_rebalancebPSt18_Rb_tree_node_baseS0_RS_"' in body
    for words in ("malloc(0x58)", "n + 0x20) = dex_new[k].dex", "n + 0x4c) = dex_new[k].slot",
                  "(dex_map + 0x28))++", "if (key == dex_new[k].dex) return 0;"):
        assert words in body, words
    assert 'str_starts(s, "species ")' in src


# -- round 2: pools past the game's own 242 rows (PokeyCat: "allow expansion of the rows") ---------

def test_the_big_layout_starts_an_array_past_4k_on_the_next_4k():
    pools = {2: [(1, 1)] * 300, 0: [(1, 1)] * 300, 1: [(1, 1)] * 10, 3: [(1, 1)] * 20}
    assert not P.fits(pools)
    first, need = P._layout(pools, big=True)
    # Lake at row 300 (2400 bytes: an add's 12 bits); Desert would be at 600 (4800 bytes): on to 1024 (8 KB),
    # and Mountain, after it at 1044 (8352 bytes, no add makes that), on to 1536 (12 KB)
    assert first == {2: 0, 0: 300, 1: 1024, 3: 1536} and need == 1556
    assert P._layout(pools)[1] == 640                      # the in-place layout, for comparison
    w = 0x91098020                                          # add x0, x1, #0x260
    assert P._site_word("off", 1, w, first, pools) == (w & ~((1 << 22) | (0xfff << 10))) | (1 << 22) | (2 << 10)
    assert P._site_word("count", 13, 0xd2800714, first, pools) == 0xd2800014 | (20 << 5)
    assert P._site_word("size", 2, 0xd2802580, first, pools) == 0xd2800000 | (1200 << 5)


def test_a_build_without_the_base_pairs_keeps_the_242_limit():
    d = _fake()                                             # no anchors found: the game's own block only
    assert d.room == P.TOTAL_ROWS
    with pytest.raises(P.DexError, match="game has room for 242"):
        d.check({2: [(1, 1)] * 300, 0: [(1, 1)], 1: [(1, 1)], 3: [(1, 1)]})


@pytest.mark.parametrize("title", P.TITLES)
def test_big_pools_leave_the_program_and_the_games_own_pick_follows_them_moved(title):
    d = _dex(title)
    assert d.room == P.MAX_ROWS and len(d.anchors) == 9
    sp = [x for x, s in d.species.items() if s.collectible]
    pools = {2: [(x, 1 + x % 3) for x in sp[:240]], 0: [(x, 2) for x in sp[:200]],
             1: [(x, 1) for x in sp[50:150]], 3: [(x, 1 + x % 2) for x in sp[:245]]}
    d.check(pools)
    assert d.patched(pools) == d.raw                        # the program keeps its own: the runtime moves them
    rows, pins, anchors = d.moved(pools)
    first = P._layout(pools, big=True)[0]
    assert first[3] * 8 > 0xfff and len(pins) == 18 and len(anchors) == 9
    assert rows[first[1]:first[1] + 245] == pools[1] + [(sp[50], 0)] * 145   # Desert filled to Mountain's length
    proof = _proof()
    new, block = d.relocated(pools, proof.BLOCK)
    f = proof.picker(d)
    for b in P.ORDER:
        got, total = proof.odds(new, b, f, block=block)
        assert dict(got) == {x: w for x, w in pools[b]}, P.BIOMES[b]
    got, _t = proof.odds(new, 3, f, exclude=sp[0], block=block)
    assert sp[0] not in got
    # stock pools still go in place, byte for byte
    assert d.patched(d.pools) == d.raw


@pytest.mark.parametrize("title", P.TITLES)
def test_big_pools_go_into_dex_cfg_whole(title):
    d = _dex(title)
    sp = [x for x, s in d.species.items() if s.collectible]
    pools = {2: [(x, 5) for x in sp], 0: [(25, 1)], 1: [(4, 1)], 3: [(7, 1)]}
    cfg = d.dex_cfg(pools).splitlines()
    assert cfg[1].startswith("props ") and cfg[2].startswith("map ")
    assert ("pools %d" % P._layout(pools, big=True)[1]) in cfg
    rows = [ln for ln in cfg if ln.startswith("rows ")]
    assert len(rows) == 4 and rows[0].split()[1:4] == ["0", str(sp[0]), "5"]
    assert sum(ln.startswith("anchor ") for ln in cfg) == 9
    assert sum(ln.startswith("pin ") for ln in cfg) == 18
    for ln in cfg:
        if ln.startswith("anchor "):
            _a, adrp, wa, add, wd = ln.split()
            assert int(wa, 16) == d._word(int(adrp, 16)) and int(wd, 16) == d._word(int(add, 16))
    assert d.dex_cfg(d.pools) == ""                         # pools that fit: nothing for the runtime


def test_the_page_adds_and_takes_out_a_pokemon(tmp_path):
    d, project = _fake(), str(tmp_path)
    P.add_row(project, d, 2, "pikachu", 15)
    P.add_row(project, d, 2, "#4")
    assert P.load(project)[2] == [(1, 20), (25, 15), (4, 10)]
    with pytest.raises(P.DexError, match="already"):
        P.add_row(project, d, 2, "Pikachu")
    with pytest.raises(P.DexError, match="no Pokemon called"):
        P.add_row(project, d, 2, "Mewtwo")
    P.remove_row(project, d, 2, 1)
    assert P.load(project)[2] == [(25, 15), (4, 10)]
    with pytest.raises(P.DexError, match="Lake needs"):
        P.remove_row(project, d, 0, 1)
    st = P.page_state(project, d)
    assert st["room"] == P.TOTAL_ROWS and st["stock_room"] == P.TOTAL_ROWS


def test_the_runtime_moves_the_pools_only_when_every_word_is_the_builds():
    src = open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"),
               encoding="utf-8").read()
    arm = src[src.index("static void dex_pools_arm"):src.index("static void dex_line_end")]
    # every anchor and pin checked before the block is made, and before any word is written
    assert arm.index("pool_anc[k].wa") < arm.index("pool_block(") < arm.index("pool_write(")
    assert arm.index("pool_pin[k].old") < arm.index("pool_block(")
    assert "#define POOL_ROWS %d" % P.MAX_ROWS in src
    body = src[src.index("static void dex_arm(void)"):]
    assert body.index("dex_pools_arm(n);") < body.index('"species: off - dex.cfg names no property table"')


# -- round 3: a card without the runtime (PokeyCat: "only shows 'was caught' instead of '<pokemon> was caught'") --

@pytest.mark.parametrize("title", P.TITLES)
def test_a_card_without_the_runtime_leaves_out_what_only_the_runtime_serves(title):
    """The catch texts ("%s WAS CAUGHT!", "%s CAUGHT!") name the Pokemon from the game's species map (0x5868f0
    on LE): an added species is in it only when the card's runtime put it there, and a species made catchable is
    kept only in the runtime's property. Without dex.cfg on the card those rows stay out of the program."""
    d = _dex(title)
    added = P.godot_species(_GODOT, {144}, d.species)
    pools = {b: list(r) for b, r in d.pools.items()}
    forest = pools[2][:-2]                                   # room in the game's own block for two more
    pools[2] = forest + [(144, 2000), (2, 900)]              # Articuno (added), Ivysaur (made catchable)
    assert P.fits(pools)
    pools[1] = [(144, 5)]                                    # a place with nothing else
    logs = []
    out = P.patch(pools, lambda m, *a: logs.append(m), added, carried=False)(d.raw, "game", True)
    assert any("Ivysaur and Articuno left out" in m and "can't carry the mode software" in m for m in logs)
    proof = _proof()
    f = proof.picker(d)
    got, _t = proof.odds(out, 2, f)
    assert dict(got) == {x: w for x, w in forest}           # the Forest without the two
    got, _t = proof.odds(out, 1, f)
    assert dict(got) == {x: w for x, w in d.pools[1]}       # the emptied Desert: the game's own
    assert struct.pack("<II", 144, 2000) not in out[d.base_off:d.base_off + 8 * P.TOTAL_ROWS]
    # with the runtime on the card both stay (the pick meets 144 once the runtime has put it in the map)
    out = P.patch(pools, None, added, carried=True)(d.raw, "game", True)
    block = out[d.base_off:d.base_off + 8 * P.TOTAL_ROWS]
    assert struct.pack("<II", 144, 2000) in block and struct.pack("<II", 2, 900) in block


def test_without_the_runtime_a_card_keeps_only_what_the_game_can_name():
    d = _fake()
    d.add_species([_species(144, "Articuno", slot=0)])
    pools = {2: [(1, 20), (144, 30)], 0: [(7, 10)], 1: [(144, 3)], 3: [(1, 3)]}
    kept, out = P.without_runtime(d, pools)
    assert out == [144] and kept[2] == [(1, 20)] and kept[1] == list(d.pools[1]) and kept[0] == [(7, 10)]


def test_a_modes_plan_that_carries_dex_cfg_says_so(tmp_path):
    """v1.849.1 asked the Spike 3 modes plan for dex_file, which only its mode_write result had, so every
    Write and Emulate override set thought the runtime was missing and left the added species out."""
    from types import SimpleNamespace
    from pinball_decryptor.plugins.stern import spike3_modes
    cfg = tmp_path / "dex.cfg"
    cfg.write_text("species 403 45 0 4 0 0 266 1 Shinx\n")
    plan = spike3_modes.Spike3ModePlan(SimpleNamespace(replaced=[], new=[], dex_file=str(cfg)), {}, [], [])
    assert plan.dex_file == str(cfg)
    assert spike3_modes.Spike3ModePlan(SimpleNamespace(replaced=[], new=[]), {}, [], []).dex_file == ""


def test_the_card_write_asks_the_plan_whether_dex_cfg_goes_along():
    """Both Spike 3 write paths take dex_carried from the plan's dex_file."""
    import inspect
    from pinball_decryptor.plugins.stern import spike3_write
    src = inspect.getsource(spike3_write)
    assert src.count('dex_carried=bool(getattr(mplan, "dex_file", ""))') == 2


def _section(src, start, end):
    i = src.index(start)
    return src[i:src.index(end, i)]


def test_an_only_card_still_adds_the_species_on_its_first_tick():
    """PokeyCat (v1.851.1): a clips.cfg with `only` (a screen time and no modes) returned before the tick was
    hooked, so dex.cfg's new species were never put in the game's map and the catch screen named none of them."""
    src = open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"),
               encoding="utf-8").read()
    hand = _section(src, "static void on_hand_tick(pm_reg *r)", "\n}\n")
    assert "dex_slots();" in hand and "if (!started)" in hand
    start = _section(src, "static void pad_mode_start(void)", "\n}\n")
    gate = _section(start, 'say("armed: %s%s', "        return;\n    }\n")
    assert "dex_wanted() || icn.on || quiet_wanted() || lock_wanted() || race_wanted())\n            && !hook(fn(\"tick\"), on_hand_tick)" in gate
    after = _section(start, "if (!insider_arm())", "saved_arm();")
    assert "(dex_wanted() || icn.on || quiet_wanted() || lock_wanted() || race_wanted()) && !hook(fn(\"tick\"), on_hand_tick)" in after
    assert "static int dex_wanted(void) { return 0; }" in src


def test_the_emulator_retires_mode_files_an_earlier_run_staged():
    """PokeyCat: a clips.cfg from an earlier run stayed in the slot's /dump once the set had none."""
    sh = open(os.path.join(ROOT, "tools", "spike3_emu", "s3run.sh"), encoding="utf-8").read()
    retire = sh.index("MF=$R/connectivity/dump/.pad_staged")
    copy = sh.index('-exec cp {} "$R/connectivity/dump/"')
    assert retire < copy and retire < sh.index('if [ -n "${PAD_S3_MODE_SO:-}" ]; then', retire - 1)
    assert "ls -1 -- *.cfg" in sh[retire:copy]
    assert "-printf '%f\\n' > \"$MF\"" in sh[copy:copy + 300]
