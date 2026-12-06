"""The video mode game kinds (PAD-1662): chase, thrust, aim, boss, defend, catch, runner, lander, route.

Each kind has a starter in pinball_decryptor/core/video_mode/kinds.py that opens already playable. Its
golden replays are frozen in tests/data/video_mode/kinds/: the starter's document as it was recorded,
the bot's winning inputs, and an idle player's run (every button up), which must lose. Both play to the
recorded draw list hash on the native engine and on the WebAssembly one the app plays. Beside the frozen
runs, the live starters must still be won by the bot and lost by an idle player, and each rule a kind
adds is shown by its events.

Regenerate after a deliberate change to a starter or a kind:
    python tests/test_video_mode_kinds.py --regenerate
"""
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_video_mode_engine as eng  # noqa: E402
from pinball_decryptor.core.video_mode import compiler, document, kinds  # noqa: E402
import pinball_decryptor.core.video_mode as vm  # noqa: E402

KDATA = os.path.join(eng.DATA, "kinds")
GOLD = os.path.join(KDATA, "golden.json")
MINE = ["chase", "thrust", "aim", "boss", "defend", "catch", "runner", "lander", "route"]
TITLE = 90          # the title card's steps: play starts after it
IDLE = bytes(20000)

pytestmark = pytest.mark.xdist_group("video_mode_engine")

EV = {"PHASE_START": 3, "PHASE_WON": 4, "PHASE_LOST": 5, "SCORE": 6, "KILL": 7, "PICKUP": 8, "HURT": 9,
      "FIRE": 10, "HIT": 11, "FINISHED": 12}


def starter_doc(kind):
    doc, _ = kinds.new_doc(kind, kind, kinds.KINDS[kind]["label"])
    return doc


def pack(doc):
    r = compiler.compile_doc(doc)
    assert r.ok, r.problems
    return r.pack


def play(doc_or_pack, *args, runner=None):
    p = doc_or_pack if isinstance(doc_or_pack, bytes) else pack(doc_or_pack)
    out = eng.run(runner or eng.native(), p, *(list(args) + ["--max", 20000])).stdout
    evs = [tuple(int(x) for x in ln.split()[1:]) for ln in out.splitlines() if ln.startswith("E ")]
    return eng.end_of(out), evs


def count(evs, name):
    return sum(1 for e in evs if e[1] == EV[name])


def presses(*at, bit=4, n=20000):
    """Inputs: a one-step press of ``bit`` at each step in ``at``."""
    b = bytearray(n)
    for s in at:
        b[s] |= bit
    return bytes(b)


def gold():
    return eng.load_json(GOLD)["runs"] if os.path.exists(GOLD) else {}


def gold_args(spec):
    p = pack(eng.load_json(os.path.join(KDATA, spec["doc"])))
    inputs = IDLE if spec["inputs"] == "idle" else open(os.path.join(KDATA, spec["inputs"]), "rb").read()
    return p, ["--inputs", inputs, "--seed", spec["seed"], "--max", 20000, "--quiet"]


# ---- the catalog ------------------------------------------------------------------------------------
def test_every_kind_of_this_ticket_is_in_the_catalog_and_plays():
    for k in MINE:
        assert k in kinds.KINDS and k in compiler.PLAYED_KINDS
        assert kinds.KINDS[k]["group"] in kinds.GROUPS
    assert compiler.UNPLAYED_WHENS == {"cashed_out", "busted"}


@pytest.mark.parametrize("kind", MINE)
def test_the_inspector_page_covers_every_setting_the_schema_allows(kind):
    props = vm.schema()["$defs"]["k_" + kind]["properties"]
    names = [s["name"] for s in kinds.KINDS[kind]["settings"]]
    assert sorted(names) == sorted(props), "page and schema differ for %s" % kind
    for s in kinds.KINDS[kind]["settings"]:
        assert s["label"] and s["help"] and s["help"][0].isupper(), s
        enum = props[s["name"]].get("enum")
        if s.get("choices") and enum:
            assert {c[0] for c in s["choices"]} <= set(enum), s["name"]
        if s["type"] in ("number", "int", "seconds") and s["default"] is not None:
            assert s.get("min", -1e9) <= s["default"] <= s.get("max", 1e9), s["name"]


def test_the_catalog_the_page_reads_has_no_functions():
    json.dumps(kinds.catalog())


@pytest.mark.parametrize("kind", MINE)
def test_a_starter_checks_compiles_and_says_nothing_is_missing(kind):
    doc = starter_doc(kind)
    assert document.check(doc) == []
    r = compiler.compile_doc(doc)
    assert r.ok, r.problems
    assert not [n for n in r.notes if "placeholder" not in n], r.notes


def test_phases_added_one_after_another_play_in_order():
    doc = starter_doc("chase")
    for k in ("aim", "boss", "route"):
        doc, pid, art = kinds.add_phase(doc, k)
        assert art and all(a["shape"] for a in art.values())
    assert document.check(doc) == []
    cards = {c["id"]: c for c in doc["flow"]["cards"]}
    order, c = [], cards[doc["flow"]["start"]]
    while c["card"] == "phase":
        order.append(c["phase"])
        c = cards[c["won"]]
    assert order == ["chase", "aim", "boss", "route"]
    doc2, pid, _ = kinds.add_phase(doc, "chase")   # a second chase gets its own ids
    assert pid != "chase" and document.check(doc2) == []
    end, evs = play(doc, "--bot")
    assert count(evs, "PHASE_START") >= 4


@pytest.mark.parametrize("kind", MINE)
def test_a_starter_art_is_drawn_at_its_frame_size(kind, tmp_path):
    from pinball_decryptor.core.video_mode import art_placeholder
    from PIL import Image
    doc, art = kinds.new_doc(kind, kind, kind)
    paths = art_placeholder.write_all(str(tmp_path), doc, art)
    pics = {p["id"]: p for p in doc["assets"]["pictures"]}
    assert len(paths) == len(pics) == len(art)
    for pid, pc in pics.items():
        im = Image.open(os.path.join(str(tmp_path), pc["file"]))
        assert im.size == (pc["frame_w"], pc["frame_h"]) and im.mode == "RGBA"
        assert im.getextrema()[3][1] > 0, pid      # something is drawn
    r = compiler.compile_doc(doc, mode_dir=str(tmp_path))
    assert r.ok and not [n for n in r.notes if "placeholder" in n]


def test_the_first_kind_takes_a_new_modes_empty_phase_and_the_next_comes_after():
    doc, pid, _ = kinds.add_phase(document.new("m", "M"), "aim")
    assert [p["id"] for p in doc["phases"]] == ["aim"] and doc["flow"]["start"] == "c_aim"
    doc, pid, _ = kinds.add_phase(doc, "route")
    assert [p["id"] for p in doc["phases"]] == ["aim", "route"] and document.check(doc) == []
    changed = document.new("m", "M")
    changed["phases"][0]["title"] = "Mine"     # touched: kept
    doc, _, _ = kinds.add_phase(changed, "aim")
    assert [p["id"] for p in doc["phases"]] == ["main", "aim"]


def test_the_picker_in_the_app_adds_a_kind_as_one_undo_step(tmp_path):
    from tests.webui_harness import web_app
    project = tmp_path / "proj"
    (project / "modes").mkdir(parents=True)
    with web_app(tmp_path, mfr="stern") as w:
        w.run(lambda: w.window.write_assets_var.set(str(project)))
        w.drain()
        cat = w.call("vmodes.kinds")
        assert set(MINE) <= set(cat["kinds"]) and set(MINE) <= set(cat["played"])
        assert all("starter" not in v for v in cat["kinds"].values())
        slug = w.call("vmodes.new_mode", "Picker test")     # before the tab ever loaded the project
        assert slug == "picker-test" and (project / "modes" / slug / document.FILE_NAME).is_file()
        op = w.call("vmodes.edit_open")
        assert op["ok"], (slug, op)
        r = w.call("vmodes.edit_add_phase", "lander")
        assert r["ok"] and r["pack"] and r["pictures"] and r["phase"] == 0, r.get("problems")
        assert [p["kind"] for p in r["doc"]["phases"]] == ["lander"]
        md = project / "modes" / slug
        for pc in r["doc"]["assets"]["pictures"]:
            assert (md / pc["file"]).is_file(), pc["file"]
        assert w.state("vmodes")["history"]["undo_label"] == "Add a lander phase"
        r = w.call("vmodes.edit_add_phase", "boss")
        assert r["ok"] and r["phase"] == 1
        r = w.call("vmodes.edit_undo")
        assert r["ok"] and [p["kind"] for p in r["doc"]["phases"]] == ["lander"]
        assert w.call("vmodes.edit_add_phase", "nonsense")["ok"] is False
        # the storyboard's Add a phase (PAD-1664) gets the same starter, art drawn, and wires it in itself
        cur = w.call("vmodes.edit_open")["doc"]
        t = w.call("vmodes.phase_template", cur, "route")
        assert t["ok"] and t["doc"]["phases"][-1]["kind"] == "route" and t["doc"]["flow"] == cur["flow"]
        assert t["doc"]["phases"][-1]["settings"]["vehicle"] in {x["id"] for x in t["doc"]["things"]}
        for pc in t["doc"]["assets"]["pictures"]:
            assert (md / pc["file"]).is_file(), pc["file"]
        assert w.call("vmodes.phase_template", cur, "custom")["ok"]          # kinds outside the catalog: its own
        # a new mode made from a kind opens playable, its art on the disk
        slug2 = w.call("vmodes.new_mode", "Runner from the start", "runner")
        doc2 = document.load(str(project / "modes" / slug2 / document.FILE_NAME))
        assert [p["kind"] for p in doc2["phases"]] == ["runner"]
        assert compiler.compile_doc(doc2, str(project / "modes" / slug2)).ok


# ---- every starter: the bot wins it, an idle player loses it, on both engines ---------------------
@pytest.mark.parametrize("kind", MINE)
def test_the_bot_wins_the_starter_and_an_idle_player_loses_it(kind):
    doc = starter_doc(kind)
    p = pack(doc)
    won, evs = play(p, "--bot")
    assert won["outcome"] == "1", (kind, won)
    assert count(evs, "PHASE_WON") == 1
    lost, evs = play(p, "--inputs", IDLE)
    assert lost["outcome"] == "0", (kind, lost)
    assert count(evs, "PHASE_LOST") == 1
    assert play(p, "--bot", runner=eng.wasm())[0] == won
    assert play(p, "--inputs", IDLE, runner=eng.wasm())[0] == lost


# ---- the frozen golden replays -------------------------------------------------------------------
@pytest.mark.parametrize("name", sorted(gold()))
def test_kind_golden_native(name):
    spec = gold()[name]
    p, args = gold_args(spec)
    end = eng.end_of(eng.run(eng.native(), p, *args).stdout)
    assert (end["hash"], int(end["steps"]), int(end["outcome"]), int(end["score"])) == \
        (spec["hash"], spec["steps"], spec["outcome"], spec["score"])


@pytest.mark.parametrize("name", sorted(gold()))
def test_kind_golden_wasm(name):
    spec = gold()[name]
    p, args = gold_args(spec)
    end = eng.end_of(eng.run(eng.wasm(), p, *args).stdout)
    assert (end["hash"], int(end["steps"]), int(end["outcome"]), int(end["score"])) == \
        (spec["hash"], spec["steps"], spec["outcome"], spec["score"])


def test_every_kind_has_a_winning_and_a_losing_golden():
    runs = gold()
    for k in MINE:
        assert runs[k + "_win"]["outcome"] == 1 and runs[k + "_lose"]["outcome"] == 0


# ---- what each kind adds, shown by its events -----------------------------------------------------
def _chase_one_torpedo(jump):
    doc = starter_doc("chase")
    ph = doc["phases"][0]
    ph["settings"].update(fire="none", jump=jump, jump_s=3)
    ph["spawns"] = [{"thing": "torpedo", "at_s": 0.5, "x": 1440, "lane": 2}]
    ph["win"] = [{"when": "survive_s", "value": 5}]
    return doc


def test_a_chase_jump_clears_what_is_on_the_water():
    hit = play(_chase_one_torpedo("action"), "--inputs", IDLE)[1]
    assert count(hit, "HURT") == 1
    jumped = play(_chase_one_torpedo("action"), "--inputs", presses(TITLE + 5))[1]
    assert count(jumped, "HURT") == 0
    doc = _chase_one_torpedo("action")
    doc["phases"][0]["settings"]["fire"] = "action"
    assert any("Action already fires" in p for p in compiler.compile_doc(doc).problems)


def test_a_route_with_a_fixed_layout_is_the_same_every_play():
    doc = starter_doc("route")
    doc["phases"][0]["layout"] = "fixed"
    a, b = play(doc, "--bot", "--seed", 1)[0], play(doc, "--bot", "--seed", 2)[0]
    assert a == b
    doc["phases"][0]["layout"] = "per_play"
    assert play(doc, "--bot", "--seed", 1)[0]["hash"] != play(doc, "--bot", "--seed", 2)[0]["hash"]


def test_a_route_with_fixed_forks_takes_them_in_order():
    doc = starter_doc("route")
    doc["phases"][0]["settings"]["forks"] = ["left", "right", "right"]
    end, evs = play(doc, "--bot")
    assert end["outcome"] == "1" and count(evs, "HIT") == 3 and count(evs, "HURT") == 0
    # always going left meets the closed way at the second and third forks
    left = bytearray(20000)
    for s in range(TITLE, 20000, 30):
        left[s] = 1
    end, evs = play(doc, "--inputs", bytes(left))
    assert count(evs, "HIT") == 1 and count(evs, "HURT") == 2


def test_an_aim_gun_overheats_when_held_too_long():
    def held_fire(heat):
        doc = starter_doc("aim")
        ph = doc["phases"][0]
        if not heat:
            del ph["settings"]["heat"]
        ph["spawns"] = []
        ph["win"] = [{"when": "survive_s", "value": 10}]
        ph["lose"] = []
        return count(play(doc, "--inputs", bytes([4]) * 20000)[1], "FIRE")
    cool, hot = held_fire(False), held_fire(True)
    assert cool >= 55 and hot < cool * 0.75, (cool, hot)


def test_aim_accuracy_is_judged_when_the_ammo_is_spent():
    doc = starter_doc("aim")
    ph = doc["phases"][0]
    ph["settings"].update(fire="press", ammo=10)
    del ph["settings"]["heat"]
    ph["win"] = [{"when": "accuracy", "value": 50}]
    ph["lose"] = [{"when": "accuracy", "value": 50}]
    wild = presses(*range(TITLE + 2, TITLE + 42, 4))        # ten shots at the empty sky
    end, evs = play(doc, "--inputs", wild)
    assert count(evs, "FIRE") == 10 and count(evs, "PHASE_LOST") == 1
    lost_at = [e[0] for e in evs if e[1] == EV["PHASE_LOST"]][0]
    assert lost_at <= TITLE + 45
    end, evs = play(doc, "--bot")
    assert count(evs, "PHASE_WON") == 1


def test_auto_fire_shoots_what_the_sweeping_sight_crosses():
    doc = starter_doc("aim")
    doc["phases"][0]["settings"].update(move="sweep", fire="auto")
    end, evs = play(doc, "--inputs", IDLE)
    assert count(evs, "KILL") >= 3


def test_the_bomb_clears_the_screen_once():
    doc = starter_doc("chase")
    doc["phases"][0]["bomb"] = {"button": "action", "uses": 1}
    doc["phases"][0]["settings"]["fire"] = "none"
    end, evs = play(doc, "--inputs", presses(TITLE + 400, TITLE + 600))
    first = [e for e in evs if e[1] == EV["KILL"] and e[0] == TITLE + 400]
    second = [e for e in evs if e[1] == EV["KILL"] and e[0] == TITLE + 600]
    assert len(first) >= 2 and not second
    assert any("also plays the chase" in n for n in compiler.compile_doc(doc).notes)


def test_the_difficulty_curve_shapes_the_speed_and_linear_is_as_before():
    doc = starter_doc("catch")
    ph = doc["phases"][0]
    ph["length_s"] = 30
    ph["ramp"] = {"speed_from": 1, "speed_to": 2}
    plain = play(doc, "--bot")[0]["hash"]
    ph["ramp"]["curve"] = "linear"
    assert play(doc, "--bot")[0]["hash"] == plain
    ph["ramp"]["curve"] = "in"
    assert play(doc, "--bot")[0]["hash"] != plain


def test_a_boss_has_phases_of_its_own():
    doc = starter_doc("boss")
    end, evs = play(doc, "--bot")
    w = doc["phases"][0]["settings"]["weak_points"]
    assert count(evs, "HIT") == sum(x["hits"] for x in w) * doc["phases"][0]["settings"]["stages"]
    doc["phases"][0]["settings"]["stages"] = 1
    assert count(play(doc, "--bot")[1], "HIT") == sum(x["hits"] for x in w)


def test_a_landing_pays_its_pad_and_a_crash_loses():
    doc = starter_doc("lander")
    end, evs = play(doc, "--bot")
    pads = doc["phases"][0]["settings"]["pads"]
    assert int(end["score"]) == max(p["points"] for p in pads)
    end, evs = play(doc, "--inputs", IDLE)
    assert count(evs, "HURT") == 1 and count(evs, "PHASE_LOST") == 1


def test_defend_from_the_top_strikes_by_column():
    doc = starter_doc("defend")
    doc["phases"][0]["settings"]["from"] = "top"
    end, evs = play(doc, "--bot")
    assert end["outcome"] == "1" and count(evs, "KILL") == doc["phases"][0]["settings"]["count"]


def test_defend_ends_once_too_many_get_through():
    doc = starter_doc("defend")
    doc["phases"][0]["lose"] = []          # the kind ends it by itself
    end, evs = play(doc, "--inputs", IDLE)
    assert count(evs, "HURT") == doc["phases"][0]["settings"]["let_through"] + 1 and end["outcome"] == "0"


def test_runner_waves_come_round_and_the_wall_needs_the_long_jump():
    doc = starter_doc("runner")
    end, evs = play(doc, "--bot")
    assert end["outcome"] == "1" and count(evs, "HURT") == 0
    doc["phases"][0]["settings"]["long_jump"] = "none"   # the bot can only jump short: a wall is too tall
    assert count(play(doc, "--bot")[1], "HURT") >= 1


def test_catch_lost_after_too_many_misses():
    doc = starter_doc("catch")
    doc["phases"][0]["lose"] = []
    end, evs = play(doc, "--inputs", IDLE)
    assert end["outcome"] == "0"


# ---- bounds: random buttons and broken packs never leave the engine's tables ---------------------
def all_nine():
    doc = starter_doc(MINE[0])
    for k in MINE[1:]:
        doc, _, _ = kinds.add_phase(doc, k)
    return doc


@pytest.mark.parametrize("kind", MINE)
def test_random_buttons_never_leave_bounds(kind):
    out = eng.run(eng.native(), pack(starter_doc(kind)), "--fuzz", 200000, "--seed", 1662).stdout
    assert re.search(r"FUZZ steps=200000 plays=\d+ won=\d+ phases_reached=1 max_things=\d+ ok", out), out


@pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"), reason="sanitizers: gcc on Linux")
def test_every_kind_under_the_address_and_undefined_behaviour_sanitizers():
    with tempfile.TemporaryDirectory() as td:
        try:
            exe = eng.build.build_native(td, cc=["gcc"], extra=["-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all"])
        except RuntimeError as e:
            pytest.skip("gcc has no sanitizers here: %s" % str(e)[-200:])
        for k in MINE:
            out = eng.run([exe], pack(starter_doc(k)), "--fuzz", 60000, "--seed", 5).stdout
            assert " ok" in out, (k, out)
        out = eng.run([exe], pack(all_nine()), "--fuzz", 150000, "--seed", 6).stdout
        assert " ok" in out, out


def test_broken_packs_of_every_kind_are_refused_or_played_safely():
    good = bytearray(pack(all_nine()))
    rng = random.Random(1662)
    refused = 0
    for k in range(160):
        bad = bytearray(good)
        for _ in range(rng.randrange(1, 4)):
            i = rng.randrange(12, len(bad) - 4) & ~3
            bad[i:i + 4] = rng.choice([0xFFFFFFFF, 0x7FFFFFFF, 0x80000000, rng.randrange(1 << 32), 1000, 97, 3]).to_bytes(4, "little")
        r = eng.run(eng.native(), bytes(bad), "--fuzz", 3000, "--seed", k, check=False)
        assert r.returncode in (0, 3), (k, r.returncode, r.stdout[-300:], r.stderr[-300:])
        refused += r.returncode == 3
    assert refused >= 20


# ---- on the machine: the Godzilla proof's own parts ---------------------------------------------------
def test_a_kinds_picture_set_names_every_atlas_the_engine_asks_for(tmp_path):
    sys.path.insert(0, os.path.join(eng.ROOT, "scripts"))
    import pad1662_godzilla as G
    from pinball_decryptor.plugins.stern import gfx_set
    G.build("lander", str(tmp_path), runner=eng.native())   # skips with no compiler, as every native test does (PAD-1940)
    d = tmp_path / "lander"
    data = open(d / "vm_test.padgfx", "rb").read()
    names = {p["name"] for p in gfx_set.read(data)["pictures"]}
    doc = eng.load_json(os.path.join(KDATA, "lander.json"))
    want = {"a%d" % i for i in range(len(doc["assets"]["pictures"]))}
    assert want <= names and any(n.startswith("a10") for n in names), names      # the pictures and the font's atlas
    exp = eng.load_json(str(d / "expected.json"))
    assert exp["bot"]["outcome"] == "1" and exp["idle"]["outcome"] == "0"


@pytest.mark.skipif(not shutil.which("arm-linux-gnueabihf-gcc"), reason="needs the Spike 2 cross compiler")
def test_the_machines_test_mode_builds_under_the_mode_rules(tmp_path):
    sdk = os.path.join(eng.ROOT, "tools", "spike2_emu", "modes", "sdk")
    for f in os.listdir(eng.ENGINE):   # the engine and every file it includes (PAD-1663's vm_kinds2.c, vm_sound.h)
        if f.endswith((".c", ".h")) and f not in ("vm_cli.c", "vm_wasm.c"):
            shutil.copy(os.path.join(eng.ENGINE, f), str(tmp_path))
    shutil.copy(os.path.join(sdk, "vm_test_mode.c"), str(tmp_path))
    r = subprocess.run(["bash", os.path.join(sdk, "build_mode.sh"), "-o", "vm_test.so", "vm_test_mode.c", "vm_engine.c", "vm_bot.c"],
                       cwd=str(tmp_path), capture_output=True, text=True, timeout=600)
    assert r.returncode == 0 and (tmp_path / "vm_test.so").is_file(), r.stdout[-800:] + r.stderr[-800:]


# ---- regenerate ----------------------------------------------------------------------------------
def regenerate():
    exe = eng.harness.native_runner()
    assert exe, "a C compiler is needed"
    os.makedirs(KDATA, exist_ok=True)
    runs = {}
    import subprocess
    import tempfile
    for k in MINE:
        doc = starter_doc(k)
        name = "%s.json" % k
        with open(os.path.join(KDATA, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(document.dumps(doc))
        rec = os.path.join(KDATA, "%s_bot.inputs" % k)
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "m.pack")
            with open(p, "wb") as f:
                f.write(pack(doc))
            subprocess.run(exe + [p, "--bot", "--record", rec, "--quiet", "--max", "20000"], check=True, capture_output=True)
        for tag, inputs in (("win", "%s_bot.inputs" % k), ("lose", "idle")):
            spec = {"doc": name, "inputs": inputs, "seed": 1}
            pk, args = gold_args(spec)
            end = eng.end_of(eng.run(exe, pk, *args).stdout)
            spec.update(hash=end["hash"], steps=int(end["steps"]), outcome=int(end["outcome"]), score=int(end["score"]))
            runs["%s_%s" % (k, tag)] = spec
            print(k, tag, end)
    with open(GOLD, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"about": "PAD-1662 game kinds: each starter's bot win and idle loss -> draw list hash. "
                            "Regenerate: python tests/test_video_mode_kinds.py --regenerate", "runs": runs}, f, indent=2)
        f.write("\n")


if __name__ == "__main__" and "--regenerate" in sys.argv:
    regenerate()
