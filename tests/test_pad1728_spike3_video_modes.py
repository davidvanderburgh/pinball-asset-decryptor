"""PAD-1728: video modes are offered on the Spike 3 builds whose screen game the rig proved (docs/plans/video_mode_spike3.md,
"Verdict per Spike 3 build"), and refused with a reason of its own on any other Spike 3 build."""
import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from pinball_decryptor.plugins.stern import mode_project as MP  # noqa: E402
from pinball_decryptor.plugins.stern import mode_write as MW  # noqa: E402

S3 = ROOT / "tools" / "spike2_emu" / "modes" / "sdk" / "ports" / "spike3"
PROVEN = {"star_wars_elg-1.10", "star_wars_2025_le-0.96", "star_wars_2025_pro-0.84", "walking_dead_remastered_le-0.92",
          "pokemon_le-0.82", "pokemon_le-0.87", "pokemon_pro-0.87", "fallout_le-0.82",
          "pokemon_le-0.88", "pokemon_pro-0.88", "walking_dead_remastered_le-0.95",
          "fallout_le-0.83", "star_wars_2025_le-0.98", "star_wars_2025_pro-0.98",
          "ac_dc_remastered-0.87"}   # PAD-2378; PAD-2016; PAD-2204: WD 0.95, Fallout 0.83, Star Wars LE 0.98


def test_every_rig_proven_spike3_build_plays_a_video_mode_and_transformers_says_why():
    ports = {p.stem: p for p in S3.glob("*.port")}
    assert PROVEN <= set(ports)
    assert {k + "/spike3" for k in PROVEN} == set(MP.VIDEO_PROVEN_SPIKE3)
    for stem, port in sorted(ports.items()):
        prof = MP.profile_from_port(str(port))
        if stem in PROVEN:
            assert prof.can("video"), (stem, prof.why_not("video"))
        else:
            assert not prof.can("video"), stem
    tf = MP.profile_from_port(str(S3 / "transformers_mtmte_le-0.96.port"))
    assert tf.why_not("video") == ("A video mode cannot play on Transformers LE 0.96 (Spike 3) yet: the app has not been "
                                   "able to test how a video mode keeps its flipper and Start buttons from the game.")


def test_a_spike3_build_needs_the_sites_and_a_rig_proof():
    """Spike 2's add a player wrap is not asked of a Spike 3 port (the edge point's hider keeps Start from the game); the
    hider, flippers, a fire handler and the plunger device are; and a build with all of them waits for its rig proof."""
    port = MP.read_port(str(S3 / "pokemon_le-0.82.port"))
    assert MP._video_cannot("pokemon_le-0.82/spike3", "Pokemon LE 0.82 (Spike 3)", port, "a64") == []
    no_add = copy.deepcopy(port)       # PAD-2002 put coop_add_player on every Spike 3 port, for co-op's start menu
    no_add["site"].pop("coop_add_player", None)
    assert MP._video_cannot("pokemon_le-0.82/spike3", "Pokemon LE 0.82 (Spike 3)", no_add, "a64") == []
    [(part, why)] = MP._video_cannot("pokemon_le-0.99/spike3", "Pokemon LE 0.99 (Spike 3)", port, "a64")
    assert part == "video" and "has not yet seen it hold them for a video mode in the emulator" in why
    for drop in ("switch_edge", "flippers_off", "flippers_on", "device_fire_1"):
        bare = copy.deepcopy(port)
        del bare["site"][drop]
        [(_p, why)] = MP._video_cannot("pokemon_le-0.82/spike3", "Pokemon LE 0.82 (Spike 3)", bare, "a64")
        assert why.startswith("The app has not found how Pokemon LE 0.82 (Spike 3) keeps the ball"), drop
    bare = copy.deepcopy(port)
    bare["data"].pop("plunger_device")
    assert MP._video_cannot("pokemon_le-0.82/spike3", "Pokemon LE 0.82 (Spike 3)", bare, "a64")


def test_write_still_refuses_a_video_mode_on_transformers(tmp_path):
    import vm_demo_art
    md = tmp_path / "proj" / "modes" / "night_harbour"
    md.mkdir(parents=True)
    vm_demo_art.make_mode(str(md))
    code = MW.code_mode_list(str(tmp_path / "proj"))
    tf = MP.profile_from_port(str(S3 / "transformers_mtmte_le-0.96.port"))
    with pytest.raises(MW.ModeWriteError, match=r"video mode night_harbour cannot go on this card: A video mode cannot "
                                                r"play on Transformers LE 0\.96"):
        MW.code_plan(str(tmp_path / "proj"), object(), code, str(tmp_path / "tree"), tf, arch="a64")
