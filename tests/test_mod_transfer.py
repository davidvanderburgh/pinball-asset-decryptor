"""Tests for core.mod_transfer — moving a user's pending mods from an old
extract folder onto a new-version extract, reconciling layout changes."""

import os

from pinball_decryptor.core import (checksums, mod_transfer, staged_changes,
                                    staged_originals, text_manifest)


def _wav(path, payload):
    """Write a fake WAV-ish file (content signature only cares about bytes)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(payload)


def _mk_extract(root, sounds, images=None, strings=()):
    """sounds: {rel: bytes stock content}; images: {rel: bytes};
    strings: list of (path, original, replacement)."""
    images = images or {}
    for rel, data in sounds.items():
        _wav(os.path.join(root, rel.replace("/", os.sep)), data)
    for rel, data in images.items():
        _wav(os.path.join(root, rel.replace("/", os.sep)), data)
    if strings:
        text_manifest.save(root, [{"path": p, "original": o, "replacement": r}
                                  for p, o, r in strings])


def test_audio_same_index_matches(tmp_path):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {"audio/idx0001.wav": b"SOUND-A" * 100})
    _mk_extract(tgt, {"audio/idx0001.wav": b"SOUND-A" * 100})
    staged_changes.save(src, {"audio": {"audio/idx0001.wav": r"C:\r\a.mp3"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert len(plan["audio"]["matched"]) == 1
    assert plan["audio"]["matched"][0]["tgt_rel"] == "audio/idx0001.wav"
    assert plan["totals"]["transfer"] == 1

    mod_transfer.apply_transfer(src, tgt, plan)
    saved = staged_changes.load(tgt)
    assert saved["audio"]["audio/idx0001.wav"] == r"C:\r\a.mp3"


def test_audio_shifted_index_is_remapped(tmp_path):
    # The sound the user modded moved from idx0001 to idx0005 in the new build.
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {"audio/idx0001.wav": b"THE-SONG" * 100})
    _mk_extract(tgt, {"audio/idx0001.wav": b"a-new-intro" * 50,
                      "audio/idx0005.wav": b"THE-SONG" * 100})
    staged_changes.save(src, {"audio": {"audio/idx0001.wav": r"C:\r\song.mp3"},
                              "audio_loop": {"audio/idx0001.wav": True}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert len(plan["audio"]["remapped"]) == 1
    assert plan["audio"]["remapped"][0]["tgt_rel"] == "audio/idx0005.wav"

    mod_transfer.apply_transfer(src, tgt, plan)
    saved = staged_changes.load(tgt)
    assert saved["audio"]["audio/idx0005.wav"] == r"C:\r\song.mp3"
    # The per-slot Loop flag follows the remapped index.
    assert saved["audio_loop"]["audio/idx0005.wav"] is True
    assert "audio/idx0001.wav" not in saved["audio"]


def test_audio_reused_index_is_flagged_not_applied(tmp_path):
    # idx0001 exists in both, but now holds a DIFFERENT sound -> must flag, not
    # silently mis-apply.
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {"audio/idx0001.wav": b"OLD-SOUND" * 100})
    _mk_extract(tgt, {"audio/idx0001.wav": b"DIFFERENT" * 100})
    staged_changes.save(src, {"audio": {"audio/idx0001.wav": r"C:\r\a.mp3"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert len(plan["audio"]["flagged"]) == 1
    assert not plan["audio"]["matched"] and not plan["audio"]["remapped"]

    res = mod_transfer.apply_transfer(src, tgt, plan)
    assert res["audio"] == 0
    assert staged_changes.load(tgt).get("audio") in (None, {})

    # ...unless the user opts in.
    res2 = mod_transfer.apply_transfer(src, tgt, plan, include_flagged=True)
    assert res2["audio"] == 1
    assert staged_changes.load(tgt)["audio"]["audio/idx0001.wav"] == r"C:\r\a.mp3"


def test_audio_missing_sound_is_dropped(tmp_path):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {"audio/idx0009.wav": b"GONE" * 100})
    _mk_extract(tgt, {"audio/idx0001.wav": b"stays" * 100})
    staged_changes.save(src, {"audio": {"audio/idx0009.wav": r"C:\r\g.mp3"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert len(plan["audio"]["dropped"]) == 1
    assert plan["totals"]["transfer"] == 0


def _build(root, edits):
    """Put *root* in the state a project the user has actually BUILT is in:
    each edited slot's pristine bytes snapshotted into ``.orig/``, the
    replacement written over the slot file.  Mirrors what
    ``core.audio_slots.stage_replacements`` does at build time."""
    baseline = checksums.read_checksums(root)
    for rel, data in edits.items():
        staged_originals.snapshot(root, rel, baseline.get(rel))
        _wav(os.path.join(root, rel.replace("/", os.sep)), data)


def test_built_source_matches_from_its_orig_snapshot(tmp_path):
    # Building writes the replacement OVER audio/idxNNNN.wav, so the slot file
    # is no longer the sound the matcher has to recognise.  The pristine bytes
    # are in .orig/ and that is what must be compared.
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {"audio/idx0001.wav": b"THE-ROAR" * 100})
    _mk_extract(tgt, {"audio/idx0001.wav": b"THE-ROAR" * 100})
    staged_changes.save(src, {"audio": {"audio/idx0001.wav": r"C:\mods\roar.wav"}})
    checksums.generate_checksums(src)
    _build(src, {"audio/idx0001.wav": b"MY-OWN-ROAR" * 90})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert len(plan["audio"]["matched"]) == 1
    assert not plan["audio"]["flagged"] and not plan["audio"]["dropped"]


def test_built_source_remaps_across_models(tmp_path):
    # DoomWalrus666's case: a built Pro project onto the Premium code, whose
    # sound table numbers the same sounds differently.  Before the .orig read
    # every pick landed in dropped ("dropping all the audio").
    src, tgt = str(tmp_path / "pro"), str(tmp_path / "prem")
    _mk_extract(src, {"audio/idx0001.wav": b"ROAR" * 100,
                      "audio/idx0004.wav": b"CRY" * 100})
    _mk_extract(tgt, {"audio/idx0011.wav": b"ROAR" * 100,
                      "audio/idx0014.wav": b"CRY" * 100})
    staged_changes.save(src, {"audio": {"audio/idx0001.wav": r"C:\mods\roar.wav",
                                        "audio/idx0004.wav": r"C:\mods\cry.wav"},
                              "audio_loop": {"audio/idx0001.wav": True}})
    checksums.generate_checksums(src)
    _build(src, {"audio/idx0001.wav": b"MY-ROAR" * 90,
                 "audio/idx0004.wav": b"MY-CRY" * 80})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert not plan["audio"]["dropped"] and not plan["audio"]["flagged"]
    assert sorted((e["src_rel"], e["tgt_rel"])
                  for e in plan["audio"]["remapped"]) == [
        ("audio/idx0001.wav", "audio/idx0011.wav"),
        ("audio/idx0004.wav", "audio/idx0014.wav")]

    mod_transfer.apply_transfer(src, tgt, plan)
    saved = staged_changes.load(tgt)
    assert saved["audio"]["audio/idx0011.wav"] == r"C:\mods\roar.wav"
    assert saved["audio_loop"]["audio/idx0011.wav"] is True


def test_built_source_without_a_snapshot_falls_back_to_the_baseline(tmp_path):
    # Edited before .orig snapshots existed, or replaced by hand outside the
    # Replace tabs (snapshot() refuses an already-diverged file): the pristine
    # bytes are gone for good, but both Extract baselines still record what the
    # sound hashed to when it came off the card.
    src, tgt = str(tmp_path / "pro"), str(tmp_path / "prem")
    _mk_extract(src, {"audio/idx0001.wav": b"ROAR" * 100})
    _mk_extract(tgt, {"audio/idx0011.wav": b"ROAR" * 100})
    staged_changes.save(src, {"audio": {"audio/idx0001.wav": r"C:\mods\roar.wav"}})
    checksums.generate_checksums(src)
    checksums.generate_checksums(tgt)
    _wav(os.path.join(src, "audio", "idx0001.wav"), b"MY-ROAR" * 90)  # no .orig

    plan = mod_transfer.plan_transfer(src, tgt)
    assert len(plan["audio"]["remapped"]) == 1
    assert plan["audio"]["remapped"][0]["tgt_rel"] == "audio/idx0011.wav"

    # ...and with no baseline to fall back on there is nothing left to match.
    os.remove(os.path.join(src, checksums.CHECKSUMS_FILE))
    assert len(mod_transfer.plan_transfer(src, tgt)["audio"]["dropped"]) == 1


def test_baseline_fallback_ignores_a_sound_the_new_version_dropped(tmp_path):
    # The baseline is bookkeeping, not the folder: a rel it still lists but the
    # new extract no longer has on disk must not become a transfer target.
    src, tgt = str(tmp_path / "pro"), str(tmp_path / "prem")
    _mk_extract(src, {"audio/idx0001.wav": b"ROAR" * 100})
    _mk_extract(tgt, {"audio/idx0011.wav": b"ROAR" * 100})
    staged_changes.save(src, {"audio": {"audio/idx0001.wav": r"C:\mods\roar.wav"}})
    checksums.generate_checksums(src)
    checksums.generate_checksums(tgt)
    _wav(os.path.join(src, "audio", "idx0001.wav"), b"MY-ROAR" * 90)
    os.remove(os.path.join(tgt, "audio", "idx0011.wav"))

    plan = mod_transfer.plan_transfer(src, tgt)
    assert len(plan["audio"]["dropped"]) == 1
    assert not plan["audio"]["remapped"]


def test_built_source_still_flags_a_reused_index(tmp_path):
    # The .orig read must not turn into "match anything": a slot whose sound
    # genuinely changed in the new version is still flagged, not applied.
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {"audio/idx0001.wav": b"OLD-SOUND" * 100})
    _mk_extract(tgt, {"audio/idx0001.wav": b"DIFFERENT" * 100})
    staged_changes.save(src, {"audio": {"audio/idx0001.wav": r"C:\mods\a.mp3"}})
    checksums.generate_checksums(src)
    checksums.generate_checksums(tgt)
    _build(src, {"audio/idx0001.wav": b"MY-SOUND" * 90})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert len(plan["audio"]["flagged"]) == 1
    assert not plan["audio"]["matched"] and not plan["audio"]["remapped"]


def test_target_with_its_own_staged_edit_indexes_by_stock(tmp_path):
    # Transferring onto an extract the user has already worked on: the target
    # slot holds ITS replacement, so it too must be indexed from .orig/.
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {"audio/idx0001.wav": b"THE-SONG" * 100})
    _mk_extract(tgt, {"audio/idx0005.wav": b"THE-SONG" * 100})
    staged_changes.save(src, {"audio": {"audio/idx0001.wav": r"C:\mods\song.mp3"}})
    checksums.generate_checksums(tgt)
    _build(tgt, {"audio/idx0005.wav": b"TARGETS-OWN-EDIT" * 60})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert len(plan["audio"]["remapped"]) == 1
    assert plan["audio"]["remapped"][0]["tgt_rel"] == "audio/idx0005.wav"


def test_image_matches_by_relpath(tmp_path):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {}, images={"images/logo.png": b"PNGDATA"})
    _mk_extract(tgt, {}, images={"images/logo.png": b"PNGDATA-v2"})
    staged_changes.save(src, {"image": {"images/logo.png": r"C:\r\logo.png"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert len(plan["image"]["matched"]) == 1
    # Same name, different stock art -> flagged as content_changed (still moves).
    assert plan["image"]["matched"][0]["content_changed"] is True

    mod_transfer.apply_transfer(src, tgt, plan)
    assert staged_changes.load(tgt)["image"]["images/logo.png"] == r"C:\r\logo.png"


def test_image_gone_is_dropped(tmp_path):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {}, images={"images/old.png": b"X"})
    _mk_extract(tgt, {}, images={"images/other.png": b"Y"})
    staged_changes.save(src, {"image": {"images/old.png": r"C:\r\old.png"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert not plan["image"]["matched"]
    assert len(plan["image"]["dropped"]) == 1


def test_text_transfers_by_original(tmp_path):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {}, strings=[
        ("a/scene.radium", "HELLO", "GOODBYE"),   # edited
        ("b/scene.radium", "UNCHANGED", ""),      # not edited
        ("c/scene.radium", "REMOVED", "NEW"),     # edited, but original gone in tgt
    ])
    _mk_extract(tgt, {}, strings=[
        ("a/scene.radium", "HELLO", ""),
        ("d/scene.radium", "HELLO", ""),          # same original in a 2nd scene
        ("b/scene.radium", "UNCHANGED", ""),
    ])
    plan = mod_transfer.plan_transfer(src, tgt)
    assert len(plan["text"]["matched"]) == 1
    assert plan["text"]["matched"][0]["targets"] == 2   # applies to both scenes
    assert len(plan["text"]["dropped"]) == 1

    mod_transfer.apply_transfer(src, tgt, plan)
    rows = {(r["path"], r["original"]): r["replacement"]
            for r in text_manifest.load(tgt)}
    assert rows[("a/scene.radium", "HELLO")] == "GOODBYE"
    assert rows[("d/scene.radium", "HELLO")] == "GOODBYE"
    assert rows[("b/scene.radium", "UNCHANGED")] == ""


def test_diff_baked_mods_pairs_audio_across_naming_settings(tmp_path):
    # The modded extract used plain idx names; the stock one has the duration
    # prefix + a transcribe rename.  The idx token pairs them regardless.
    mod, stk = str(tmp_path / "modded"), str(tmp_path / "stock")
    _mk_extract(mod, {"audio/idx0001.wav": b"1987-SONG" * 100,
                      "audio/idx0002.wav": b"SAME" * 100})
    _mk_extract(stk, {"audio/00m01s000 - idx0001 - Theme.wav": b"STOCK" * 100,
                      "audio/00m02s000 - idx0002 - Hit.wav": b"SAME" * 100})

    diff = mod_transfer.diff_baked_mods(mod, stk)
    assert diff["notes"]["paired_audio"] == 2
    assert list(diff["saved"]["audio"]) == [
        "audio/00m01s000 - idx0001 - Theme.wav"]
    repl = diff["saved"]["audio"]["audio/00m01s000 - idx0001 - Theme.wav"]
    assert os.path.isabs(repl) and repl.endswith("idx0001.wav")
    assert not diff["saved"]["video"] and not diff["saved"]["image"]


def test_diff_baked_mods_music_image_and_unpaired(tmp_path):
    mod, stk = str(tmp_path / "modded"), str(tmp_path / "stock")
    _mk_extract(mod,
                {"audio/music_cat01_0001 - Battery.wav": b"NEW-MUSIC" * 100,
                 "audio/idx0031.wav": b"only-in-modded" * 10},
                images={"images/scene_textures/logo.dds": b"1987-ART",
                        "images/same.png": b"SAME"})
    _mk_extract(stk,
                {"audio/music_cat01_0001.wav": b"OLD-MUSIC" * 100},
                images={"images/scene_textures/logo.dds": b"STOCK-ART",
                        "images/same.png": b"SAME"})

    diff = mod_transfer.diff_baked_mods(mod, stk)
    assert list(diff["saved"]["audio"]) == ["audio/music_cat01_0001.wav"]
    assert diff["notes"]["paired_audio"] == 1
    assert diff["notes"]["unpaired_audio"] == 1          # idx0031 only in modded
    assert list(diff["saved"]["image"]) == ["images/scene_textures/logo.dds"]


def test_diff_baked_mods_text_positional_pairing(tmp_path):
    mod, stk = str(tmp_path / "modded"), str(tmp_path / "stock")
    # The modded extract's manifest shows the MODDED strings as "original".
    _mk_extract(mod, {}, strings=[
        ("a/scene.radium", "COWABUNGA", ""),
        ("a/scene.radium", "SAME LINE", ""),
        ("b/scene.radium", "UNTOUCHED", ""),
    ])
    _mk_extract(stk, {}, strings=[
        ("a/scene.radium", "WELL DONE", ""),
        ("a/scene.radium", "SAME LINE", ""),
        ("b/scene.radium", "UNTOUCHED", ""),
    ])
    diff = mod_transfer.diff_baked_mods(mod, stk)
    assert diff["text_rows"] == [{"path": "a/scene.radium",
                                  "original": "WELL DONE",
                                  "replacement": "COWABUNGA"}]
    assert diff["notes"]["skipped_text_assets"] == 0


def test_baked_mods_end_to_end_transfer(tmp_path):
    # Full flow: modded old extract + stock old extract -> plan onto a new
    # version whose sound moved to a different index -> the new extract's
    # sidecar points the moved slot at the modded extract's WAV.
    mod, stk, tgt = (str(tmp_path / "modded"), str(tmp_path / "stock"),
                     str(tmp_path / "new"))
    _mk_extract(mod, {"audio/idx0003.wav": b"1987-THEME" * 100},
                strings=[("a/scene.radium", "COWABUNGA", "")])
    _mk_extract(stk, {"audio/idx0003.wav": b"STOCK-THEME" * 100},
                strings=[("a/scene.radium", "WELL DONE", "")])
    _mk_extract(tgt, {"audio/idx0007.wav": b"STOCK-THEME" * 100},
                strings=[("a/scene.radium", "WELL DONE", "")])

    diff = mod_transfer.diff_baked_mods(mod, stk)
    plan = mod_transfer.plan_transfer(stk, tgt, saved=diff["saved"],
                                      src_text_rows=diff["text_rows"])
    assert len(plan["audio"]["remapped"]) == 1
    assert plan["audio"]["remapped"][0]["tgt_rel"] == "audio/idx0007.wav"
    assert len(plan["text"]["matched"]) == 1

    mod_transfer.apply_transfer(stk, tgt, plan, src_saved=diff["saved"])
    saved = staged_changes.load(tgt)
    assert saved["audio"]["audio/idx0007.wav"] == os.path.abspath(
        os.path.join(mod, "audio", "idx0003.wav"))
    rows = {r["original"]: r["replacement"] for r in text_manifest.load(tgt)}
    assert rows["WELL DONE"] == "COWABUNGA"


def test_plan_direct_diff_images_videos_no_baseline(tmp_path):
    # No stock old-version extract: diff the modded old extract directly
    # against the new one.  Same-named differing image/video = staged;
    # manifest.txt (extractor metadata, always differs) is never a slot.
    mod, tgt = str(tmp_path / "modded158"), str(tmp_path / "stock159")
    _mk_extract(mod, {},
                images={"images/backglass.png": b"1987-ART",
                        "images/same.png": b"SAME",
                        "video/intro.mp4": b"1987-VIDEO",
                        "video/manifest.txt": b"old manifest",
                        "video/gone_in_159.mp4": b"ORPHAN"})
    _mk_extract(tgt, {},
                images={"images/backglass.png": b"STOCK-ART-159",
                        "images/same.png": b"SAME",
                        "video/intro.mp4": b"STOCK-VIDEO-159",
                        "video/manifest.txt": b"new manifest"})

    plan = mod_transfer.plan_direct_diff(mod, tgt)
    assert [e["rel"] for e in plan["video"]["matched"]] == ["video/intro.mp4"]
    assert [e["rel"] for e in plan["image"]["matched"]] == [
        "images/backglass.png"]
    assert plan["notes"]["video_old_only"] == 1    # gone_in_159.mp4
    assert plan["notes"]["image_old_only"] == 0
    assert plan["totals"] == {"transfer": 2, "flagged": 0, "dropped": 0}
    assert not plan["audio"]["matched"] and not plan["text"]["matched"]

    mod_transfer.apply_transfer(mod, tgt, plan, src_saved={})
    saved = staged_changes.load(tgt)
    assert saved["video"]["video/intro.mp4"] == os.path.abspath(
        os.path.join(mod, "video", "intro.mp4"))
    assert saved["image"]["images/backglass.png"] == os.path.abspath(
        os.path.join(mod, "images", "backglass.png"))


def test_direct_diff_never_stages_the_extractor_manifests(tmp_path):
    """PAD-107: ``images/scene_textures/scene_layout.json`` is the Scenes
    preview's bookkeeping, not an image slot.

    It records per-scene positions and the content-hashed PNG names around
    them, so it differs between ANY two extracts — the byte diff staged it as
    an image "mod", and because no image slot has that rel, the Replace-Image
    scan then reported it as an unrestorable saved replacement (a red line at
    the end of every transfer, and on every scan afterwards).
    """
    mod, tgt = str(tmp_path / "modded127"), str(tmp_path / "stock129")
    _mk_extract(mod, {}, images={
        "images/backglass.png": b"MODDED-ART",
        "images/scene_textures/scene_layout.json": b'{"Attract": ["old"]}',
        "images/scene_textures/glyph_scope.txt": b"old scope",
        "video/intro.mp4": b"MODDED-VIDEO"})
    _mk_extract(tgt, {}, images={
        "images/backglass.png": b"STOCK-ART-129",
        "images/scene_textures/scene_layout.json": b'{"Attract": ["new"]}',
        "images/scene_textures/glyph_scope.txt": b"new scope",
        "video/intro.mp4": b"STOCK-VIDEO-129"})

    plan = mod_transfer.plan_direct_diff(mod, tgt)
    staged = [e["rel"] for e in plan["image"]["matched"]]
    assert staged == ["images/backglass.png"]
    assert plan["notes"]["image_old_only"] == 0     # not counted as orphans
    assert [e["rel"] for e in plan["video"]["matched"]] == ["video/intro.mp4"]

    mod_transfer.apply_transfer(mod, tgt, plan, src_saved={})
    assert list(staged_changes.load(tgt)["image"]) == ["images/backglass.png"]


def test_baked_diff_never_stages_the_extractor_manifests(tmp_path):
    # Same trap on the field-3 route: a modded extract's scene_layout.json
    # names its own (content-hashed) PNGs, so it differs from the stock
    # same-version one even though nothing about it is a mod.
    mod, stk = str(tmp_path / "modded"), str(tmp_path / "stock")
    _mk_extract(mod, {}, images={
        "images/logo.png": b"MODDED-ART",
        "images/scene_textures/scene_layout.json": b'{"Attract": ["mod"]}'})
    _mk_extract(stk, {}, images={
        "images/logo.png": b"STOCK-ART",
        "images/scene_textures/scene_layout.json": b'{"Attract": ["stk"]}'})

    diff = mod_transfer.diff_baked_mods(mod, stk)
    assert list(diff["saved"]["image"]) == ["images/logo.png"]


def test_baseline_excludes_vendor_rebake_that_direct_diff_carries(tmp_path):
    """A file the VENDOR re-baked between versions but the user never modded:

    ``system_font`` is byte-identical in the modded old extract and the stock
    OLD extract (the user didn't touch it) but differs in the new version (the
    factory re-baked it).  ``game_art`` is a genuine user mod.

    * ``diff_baked_mods`` (stock same-version baseline) stages ONLY the genuine
      mod — the re-bake is ``modded == old-stock`` so it is correctly left out.
    * ``plan_direct_diff`` (no baseline) has nothing to compare the old bytes
      against but the NEW stock, so it wrongly stages the re-bake too.

    On a real card the no-baseline route therefore writes old-version bytes over
    an asset the new firmware re-baked, and the new firmware's per-asset content
    check counts every one as a mismatch (the TMNT ``#5`` second counter).  The
    baseline flow is the fix; this locks that contrast in."""
    mod = str(tmp_path / "modded158")
    old_stock = str(tmp_path / "stock158")
    new_stock = str(tmp_path / "stock159")
    _mk_extract(mod, {}, images={
        "images/system_font.png": b"FONT-158",     # untouched (== old stock)
        "images/game_art.png": b"1987-ART",        # a genuine user mod
    })
    _mk_extract(old_stock, {}, images={
        "images/system_font.png": b"FONT-158",
        "images/game_art.png": b"STOCK-ART-158",
    })
    _mk_extract(new_stock, {}, images={
        "images/system_font.png": b"FONT-159",     # vendor re-baked it
        "images/game_art.png": b"STOCK-ART-159",
    })

    # Baseline flow: only the genuine mod; the vendor re-bake is excluded.
    diff = mod_transfer.diff_baked_mods(mod, old_stock)
    assert list(diff["saved"]["image"]) == ["images/game_art.png"]

    # No-baseline flow: carries the vendor re-bake as if it were a mod.
    plan = mod_transfer.plan_direct_diff(mod, new_stock)
    assert sorted(e["rel"] for e in plan["image"]["matched"]) == [
        "images/game_art.png", "images/system_font.png"]


def _write_manifest(root, rows):
    """rows: list of (output filename, on-card path)."""
    d = os.path.join(root, "video")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "manifest.txt"), "w", encoding="utf-8") as f:
        f.write("# output\tcard path\tbytes\n")
        for out, card in rows:
            f.write("%s\t%s\t0\n" % (out, card))


def test_plan_direct_diff_pairs_videos_by_card_path(tmp_path):
    # Video output filenames are scene-title-derived and shift across
    # versions (dup suffixes renumber, video_NNNN fallbacks reorder).  The
    # extract manifest's on-card path is the stable identity: a renamed but
    # same-clip video must pair (and diff), not land in "old only".
    mod, tgt = str(tmp_path / "modded158"), str(tmp_path / "stock159")
    _mk_extract(mod, {}, images={"video/intro_2.mp4": b"1987-VIDEO",
                                 "video/video_0007.mp4": b"SAME-CLIP"})
    _mk_extract(tgt, {}, images={"video/intro_3.mp4": b"STOCK-VIDEO-159",
                                 "video/video_0009.mp4": b"SAME-CLIP"})
    _write_manifest(mod, [("intro_2.mp4", "/videos/intro.mp4"),
                          ("video_0007.mp4", "/videos/attract.mp4")])
    _write_manifest(tgt, [("intro_3.mp4", "/videos/intro.mp4"),
                          ("video_0009.mp4", "/videos/attract.mp4")])

    plan = mod_transfer.plan_direct_diff(mod, tgt)
    # The modded intro pairs across the rename and lands on the TARGET's rel.
    assert [e["rel"] for e in plan["video"]["matched"]] == [
        "video/intro_3.mp4"]
    assert plan["video"]["matched"][0]["repl"] == os.path.abspath(
        os.path.join(mod, "video", "intro_2.mp4"))
    # The identical (also-renamed) clip pairs and compares equal — no diff,
    # and nothing lands in old-only.
    assert plan["notes"]["video_old_only"] == 0


def test_plan_transfer_video_remaps_by_card_path(tmp_path):
    # The shipped pending-edits transfer has the same rename hazard: a video
    # assignment must follow its clip's on-card path onto the new version's
    # (renamed) rel instead of being dropped.
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {}, images={"video/battle_2.mp4": b"OLD-STOCK"})
    _mk_extract(tgt, {}, images={"video/battle_4.mp4": b"NEW-STOCK"})
    _write_manifest(src, [("battle_2.mp4", "/videos/battle.mp4")])
    _write_manifest(tgt, [("battle_4.mp4", "/videos/battle.mp4")])
    staged_changes.save(src, {"video": {"video/battle_2.mp4": r"C:\r\b.mp4"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert [e["rel"] for e in plan["video"]["matched"]] == [
        "video/battle_4.mp4"]
    assert not plan["video"]["dropped"]

    mod_transfer.apply_transfer(src, tgt, plan)
    assert staged_changes.load(tgt)["video"]["video/battle_4.mp4"] == \
        r"C:\r\b.mp4"


_SCENE = "/sw_le/assets/lcd/auto_loaded/abc123/scene.assets/2.asset/"


def test_plan_transfer_video_follows_content_past_a_shifted_index(tmp_path):
    # PAD-231: a clip's card path is its POSITION in its scene's asset list.
    # 1.31 inserted a clip ahead of Game Over, so 1.27's Game Over path is
    # 1.31's Extra Ball.  The unchanged clip bytes must win over the path.
    src, tgt = str(tmp_path / "sw127"), str(tmp_path / "sw131")
    _mk_extract(src, {}, images={"video/gameover.mov": b"GAME-OVER",
                                 "video/extraball.mov": b"EXTRA-BALL"})
    _mk_extract(tgt, {}, images={"video/newclip.mov": b"NEW-IN-131",
                                 "video/gameover.mov": b"GAME-OVER",
                                 "video/extraball.mov": b"EXTRA-BALL"})
    _write_manifest(src, [("gameover.mov", _SCENE + "1.asset"),
                          ("extraball.mov", _SCENE + "2.asset")])
    _write_manifest(tgt, [("newclip.mov", _SCENE + "1.asset"),
                          ("gameover.mov", _SCENE + "2.asset"),
                          ("extraball.mov", _SCENE + "3.asset")])
    staged_changes.save(src, {"video": {"video/gameover.mov": r"C:\m\go.mov",
                                        "video/extraball.mov": r"C:\m\eb.mov"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    got = {e["repl"]: e["rel"] for e in plan["video"]["matched"]}
    assert got == {r"C:\m\go.mov": "video/gameover.mov",
                   r"C:\m\eb.mov": "video/extraball.mov"}
    assert all(e["how"] == "content" and not e["content_changed"]
               for e in plan["video"]["matched"])
    # Same names on both sides: nothing to call out.
    assert not [t for _l, t in mod_transfer.plan_detail_lines(plan)
                if "video" in t]


def test_plan_transfer_video_content_match_names_a_rename(tmp_path):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {}, images={"video/Hoth_BG.mov": b"HOTH"})
    _mk_extract(tgt, {}, images={"video/Hoth_BG_2.mov": b"HOTH",
                                 "video/Holocron_BG.mov": b"HOLOCRON"})
    _write_manifest(src, [("Hoth_BG.mov", _SCENE + "4.asset")])
    _write_manifest(tgt, [("Holocron_BG.mov", _SCENE + "4.asset"),
                          ("Hoth_BG_2.mov", _SCENE + "5.asset")])
    staged_changes.save(src, {"video": {"video/Hoth_BG.mov": r"C:\m\h.mov"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert [e["rel"] for e in plan["video"]["matched"]] == [
        "video/Hoth_BG_2.mov"]
    lines = [t for _l, t in mod_transfer.plan_detail_lines(plan)]
    assert any("same clip under a different name" in t for t in lines)
    assert any("video/Hoth_BG.mov  ->  video/Hoth_BG_2.mov" in t
               for t in lines)


def test_plan_transfer_video_warns_when_only_the_position_pairs(tmp_path):
    # No identical clip in the new version: the path is all there is, but a
    # different scene title on the other end is worth a warning.
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {}, images={"video/gameover.mov": b"GAME-OVER-127",
                                 "video/video_0005.mov": b"UNNAMED-127"})
    _mk_extract(tgt, {}, images={"video/extraball.mov": b"EXTRA-BALL-131",
                                 "video/video_0006.mov": b"UNNAMED-131"})
    _write_manifest(src, [("gameover.mov", _SCENE + "1.asset"),
                          ("video_0005.mov", _SCENE + "7.asset")])
    _write_manifest(tgt, [("extraball.mov", _SCENE + "1.asset"),
                          ("video_0006.mov", _SCENE + "7.asset")])
    staged_changes.save(src, {"video": {"video/gameover.mov": r"C:\m\go.mov",
                                        "video/video_0005.mov": r"C:\m\u.mov"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert sorted(e["rel"] for e in plan["video"]["matched"]) == [
        "video/extraball.mov", "video/video_0006.mov"]
    warn = [t for lvl, t in mod_transfer.plan_detail_lines(plan)
            if lvl == "warning"]
    assert any("1 video replacement(s) went to the clip in the same place"
               in t for t in warn)
    assert any("video/gameover.mov  ->  video/extraball.mov" in t
               for t in warn)
    # A positional video_NNNN name says nothing, so it is not flagged.
    assert not any("video_0005" in t for t in warn)


def test_plan_transfer_video_shared_clip_prefers_its_position(tmp_path):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {}, images={"video/loop.mov": b"LOOP"})
    _mk_extract(tgt, {}, images={"video/loop.mov": b"LOOP",
                                 "video/loop_2.mov": b"LOOP"})
    _write_manifest(src, [("loop.mov", _SCENE + "3.asset")])
    _write_manifest(tgt, [("loop.mov", _SCENE + "9.asset"),
                          ("loop_2.mov", _SCENE + "3.asset")])
    staged_changes.save(src, {"video": {"video/loop.mov": r"C:\m\l.mov"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert [e["rel"] for e in plan["video"]["matched"]] == [
        "video/loop_2.mov"]


def _write_texture_manifest(root, rows):
    """rows: list of (out_rel under images/, asset card path)."""
    d = os.path.join(root, "images", "scene_textures")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "manifest.txt"), "w", encoding="utf-8") as f:
        f.write("# output\tcard path\tbytes\twidth\theight\tformat\n")
        for out, card in rows:
            f.write("%s\t%s\t0\t64\t64\t5\n" % (out, card))


def _write_radium_manifest(root, rows):
    """rows: list of (out_rel under images/, radium card path) — one row per
    on-card occurrence, in offset order."""
    d = os.path.join(root, "images", "scene_textures")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "radium_images.txt"), "w",
              encoding="utf-8") as f:
        f.write("# output\tradium card path\tdata offset\tlength\tpad_w"
                "\tpad_h\tfmt\n")
        for out, card in rows:
            f.write("%s\t%s\t0\t0\t64\t64\t5\n" % (out, card))


def test_plan_direct_diff_pairs_scene_textures_by_card_path(tmp_path):
    # Scene-texture filenames (<scene8>_<ref>_<WxH> + dedup suffix) shift
    # across versions; the manifest's on-card asset path is the identity.
    mod, tgt = str(tmp_path / "modded158"), str(tmp_path / "stock159")
    _mk_extract(mod, {}, images={
        "images/scene_textures/Bonus_3_64x64.png": b"1987-ART",
        "images/scene_textures/Bonus_3_64x64_2.png": b"SAME"})
    _mk_extract(tgt, {}, images={
        "images/scene_textures/Bonus_4_64x64.png": b"STOCK-159",
        "images/scene_textures/Bonus_3_64x64.png": b"SAME"})
    _write_texture_manifest(mod, [
        ("scene_textures/Bonus_3_64x64.png", "/scenes/Bonus/scene.assets/3"),
        ("scene_textures/Bonus_3_64x64_2.png", "/scenes/Bonus/scene.assets/7"),
    ])
    _write_texture_manifest(tgt, [
        ("scene_textures/Bonus_4_64x64.png", "/scenes/Bonus/scene.assets/3"),
        ("scene_textures/Bonus_3_64x64.png", "/scenes/Bonus/scene.assets/7"),
    ])

    plan = mod_transfer.plan_direct_diff(mod, tgt)
    # The modded texture follows its asset card path onto the RENAMED target
    # rel; the identical one pairs (also renamed) and compares equal.
    assert [e["rel"] for e in plan["image"]["matched"]] == [
        "images/scene_textures/Bonus_4_64x64.png"]
    assert plan["image"]["matched"][0]["repl"] == os.path.abspath(os.path.join(
        mod, "images", "scene_textures", "Bonus_3_64x64.png"))
    assert plan["notes"]["image_old_only"] == 0


def test_plan_direct_diff_pairs_radium_images_by_occurrence(tmp_path):
    # Radium-image filenames embed a CONTENT hash, so a modded image can
    # never pair by name — pairing is (radium card path, occurrence ordinal).
    mod, tgt = str(tmp_path / "modded158"), str(tmp_path / "stock159")
    _mk_extract(mod, {}, images={
        "images/scene_textures/radimg_Title_64x64_aaaaaaaa.png": b"1987-GLYPH",
        "images/scene_textures/radimg_Score_64x64_bbbbbbbb.png": b"SAME"})
    _mk_extract(tgt, {}, images={
        "images/scene_textures/radimg_Title_64x64_cccccccc.png": b"STOCK-GLYPH",
        "images/scene_textures/radimg_Score_64x64_bbbbbbbb.png": b"SAME"})
    _write_radium_manifest(mod, [
        ("scene_textures/radimg_Title_64x64_aaaaaaaa.png",
         "/scenes/Title/scene.radium"),
        ("scene_textures/radimg_Score_64x64_bbbbbbbb.png",
         "/scenes/Title/scene.radium"),
    ])
    _write_radium_manifest(tgt, [
        ("scene_textures/radimg_Title_64x64_cccccccc.png",
         "/scenes/Title/scene.radium"),
        ("scene_textures/radimg_Score_64x64_bbbbbbbb.png",
         "/scenes/Title/scene.radium"),
    ])

    plan = mod_transfer.plan_direct_diff(mod, tgt)
    assert [e["rel"] for e in plan["image"]["matched"]] == [
        "images/scene_textures/radimg_Title_64x64_cccccccc.png"]
    assert plan["image"]["matched"][0]["repl"] == os.path.abspath(os.path.join(
        mod, "images", "scene_textures",
        "radimg_Title_64x64_aaaaaaaa.png"))
    # The hash-renamed old file must NOT be counted as old-only — it paired.
    assert plan["notes"]["image_old_only"] == 0


def test_diff_baked_mods_pairs_modded_radium_images(tmp_path):
    # Same-version stock-baseline route: a modded radium image's NAME differs
    # from stock (content hash) — without ordinal pairing it was silently
    # invisible to the diff.
    mod, stk = str(tmp_path / "modded"), str(tmp_path / "stock")
    _mk_extract(mod, {}, images={
        "images/scene_textures/radimg_Title_64x64_aaaaaaaa.png": b"1987-GLYPH"})
    _mk_extract(stk, {}, images={
        "images/scene_textures/radimg_Title_64x64_cccccccc.png": b"STOCK-GLYPH"})
    _write_radium_manifest(mod, [
        ("scene_textures/radimg_Title_64x64_aaaaaaaa.png",
         "/scenes/Title/scene.radium")])
    _write_radium_manifest(stk, [
        ("scene_textures/radimg_Title_64x64_cccccccc.png",
         "/scenes/Title/scene.radium")])

    diff = mod_transfer.diff_baked_mods(mod, stk)
    # Keyed by the STOCK rel (plan_transfer's source side), replacement = the
    # modded extract's differently-named PNG.
    assert diff["saved"]["image"] == {
        "images/scene_textures/radimg_Title_64x64_cccccccc.png":
            os.path.abspath(os.path.join(
                mod, "images", "scene_textures",
                "radimg_Title_64x64_aaaaaaaa.png"))}


def test_plan_transfer_image_remaps_by_manifest(tmp_path):
    # The pending-edits transfer follows a scene-texture assignment onto the
    # new version's renamed rel via the manifests.
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {}, images={
        "images/scene_textures/Bonus_3_64x64.png": b"OLD-STOCK"})
    _mk_extract(tgt, {}, images={
        "images/scene_textures/Bonus_5_64x64.png": b"NEW-STOCK"})
    _write_texture_manifest(src, [
        ("scene_textures/Bonus_3_64x64.png", "/scenes/Bonus/scene.assets/3")])
    _write_texture_manifest(tgt, [
        ("scene_textures/Bonus_5_64x64.png", "/scenes/Bonus/scene.assets/3")])
    staged_changes.save(src, {"image": {
        "images/scene_textures/Bonus_3_64x64.png": r"C:\r\art.png"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert [e["rel"] for e in plan["image"]["matched"]] == [
        "images/scene_textures/Bonus_5_64x64.png"]
    assert not plan["image"]["dropped"]

    mod_transfer.apply_transfer(src, tgt, plan)
    assert staged_changes.load(tgt)["image"][
        "images/scene_textures/Bonus_5_64x64.png"] == r"C:\r\art.png"


def test_plan_direct_diff_fans_deduped_src_image_to_all_ordinals(tmp_path):
    # Extraction content-dedupes radium images: an animation whose frames were
    # all baked identical is ONE old-side PNG occupying two occurrence slots.
    # The new version's frames differ per slot, so the modded image must land
    # on BOTH target rels, not just the first pairing.
    mod, tgt = str(tmp_path / "modded158"), str(tmp_path / "stock159")
    _mk_extract(mod, {}, images={
        "images/scene_textures/radimg_Anim_64x64_aaaaaaaa.png": b"1987-FRAME"})
    _mk_extract(tgt, {}, images={
        "images/scene_textures/radimg_Anim_64x64_cccccccc.png": b"STOCK-F1",
        "images/scene_textures/radimg_Anim_64x64_dddddddd.png": b"STOCK-F2"})
    _write_radium_manifest(mod, [
        ("scene_textures/radimg_Anim_64x64_aaaaaaaa.png",
         "/scenes/Anim/scene.radium"),
        ("scene_textures/radimg_Anim_64x64_aaaaaaaa.png",
         "/scenes/Anim/scene.radium"),
    ])
    _write_radium_manifest(tgt, [
        ("scene_textures/radimg_Anim_64x64_cccccccc.png",
         "/scenes/Anim/scene.radium"),
        ("scene_textures/radimg_Anim_64x64_dddddddd.png",
         "/scenes/Anim/scene.radium"),
    ])

    plan = mod_transfer.plan_direct_diff(mod, tgt)
    repl = os.path.abspath(os.path.join(
        mod, "images", "scene_textures", "radimg_Anim_64x64_aaaaaaaa.png"))
    assert sorted(e["rel"] for e in plan["image"]["matched"]) == [
        "images/scene_textures/radimg_Anim_64x64_cccccccc.png",
        "images/scene_textures/radimg_Anim_64x64_dddddddd.png"]
    assert all(e["repl"] == repl for e in plan["image"]["matched"])
    assert plan["notes"]["image_old_only"] == 0
    assert plan["totals"]["transfer"] == 2


def test_plan_transfer_image_fans_deduped_assignment_to_all_ordinals(tmp_path):
    # Same fan-out through the sidecar route: one pending assignment on a
    # deduped source rel becomes one matched entry PER target occurrence rel.
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {}, images={
        "images/scene_textures/radimg_Anim_64x64_aaaaaaaa.png": b"OLD-STOCK"})
    _mk_extract(tgt, {}, images={
        "images/scene_textures/radimg_Anim_64x64_cccccccc.png": b"NEW-F1",
        "images/scene_textures/radimg_Anim_64x64_dddddddd.png": b"NEW-F2"})
    _write_radium_manifest(src, [
        ("scene_textures/radimg_Anim_64x64_aaaaaaaa.png",
         "/scenes/Anim/scene.radium"),
        ("scene_textures/radimg_Anim_64x64_aaaaaaaa.png",
         "/scenes/Anim/scene.radium"),
    ])
    _write_radium_manifest(tgt, [
        ("scene_textures/radimg_Anim_64x64_cccccccc.png",
         "/scenes/Anim/scene.radium"),
        ("scene_textures/radimg_Anim_64x64_dddddddd.png",
         "/scenes/Anim/scene.radium"),
    ])
    staged_changes.save(src, {"image": {
        "images/scene_textures/radimg_Anim_64x64_aaaaaaaa.png":
            r"C:\r\frame.png"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert sorted(e["rel"] for e in plan["image"]["matched"]) == [
        "images/scene_textures/radimg_Anim_64x64_cccccccc.png",
        "images/scene_textures/radimg_Anim_64x64_dddddddd.png"]
    assert all(e["repl"] == r"C:\r\frame.png"
               for e in plan["image"]["matched"])
    assert not plan["image"]["dropped"]

    mod_transfer.apply_transfer(src, tgt, plan)
    saved = staged_changes.load(tgt)["image"]
    assert saved == {
        "images/scene_textures/radimg_Anim_64x64_cccccccc.png":
            r"C:\r\frame.png",
        "images/scene_textures/radimg_Anim_64x64_dddddddd.png":
            r"C:\r\frame.png"}


def _png(path, color, comment):
    """A real PNG: same *color* + different *comment* = byte-different files
    that decode to identical pixels (a re-encode, not a mod)."""
    from PIL import Image
    from PIL.PngImagePlugin import PngInfo
    os.makedirs(os.path.dirname(path), exist_ok=True)
    info = PngInfo()
    info.add_text("Comment", comment)
    Image.new("RGBA", (4, 4), color).save(path, pnginfo=info)


def test_plan_direct_diff_skips_pixel_identical_rebake(tmp_path):
    # A vendor/tool re-encode byte-differs but is a pixel no-op — it must be
    # skipped (and counted), while a real pixel change still stages.
    mod, tgt = str(tmp_path / "modded158"), str(tmp_path / "stock159")
    _png(os.path.join(mod, "images", "rebaked.png"), (255, 0, 0, 255), "old")
    _png(os.path.join(tgt, "images", "rebaked.png"), (255, 0, 0, 255), "new")
    _png(os.path.join(mod, "images", "modded.png"), (0, 255, 0, 255), "old")
    _png(os.path.join(tgt, "images", "modded.png"), (0, 0, 255, 255), "new")
    with open(os.path.join(mod, "images", "rebaked.png"), "rb") as f_a, \
            open(os.path.join(tgt, "images", "rebaked.png"), "rb") as f_b:
        assert f_a.read() != f_b.read()     # fixture sanity: bytes DO differ

    plan = mod_transfer.plan_direct_diff(mod, tgt)
    assert [e["rel"] for e in plan["image"]["matched"]] == [
        "images/modded.png"]
    assert plan["notes"]["image_rebake_skipped"] == 1
    assert plan["totals"]["transfer"] == 1


def test_diff_baked_mods_skips_pixel_identical_rebake(tmp_path):
    # Same filter on the stock-baseline route: an external tool re-encoded an
    # image it never modified — bytes differ, pixels don't, so it isn't a mod.
    mod, stk = str(tmp_path / "modded"), str(tmp_path / "stock")
    _png(os.path.join(mod, "images", "reencoded.png"), (255, 0, 0, 255), "a")
    _png(os.path.join(stk, "images", "reencoded.png"), (255, 0, 0, 255), "b")
    _png(os.path.join(mod, "images", "modded.png"), (0, 255, 0, 255), "a")
    _png(os.path.join(stk, "images", "modded.png"), (0, 0, 255, 255), "b")

    diff = mod_transfer.diff_baked_mods(mod, stk)
    assert list(diff["saved"]["image"]) == ["images/modded.png"]
    assert diff["notes"]["image_rebake_skipped"] == 1


def test_plan_direct_diff_audio_text_headsup_counts(tmp_path):
    # Audio/text can't transfer without a baseline, but the plan counts what
    # it couldn't attribute so the GUI can warn.
    mod, tgt = str(tmp_path / "modded158"), str(tmp_path / "stock159")
    _mk_extract(mod, {"audio/idx0001.wav": b"1987-SONG" * 50,
                      "audio/idx0002.wav": b"SAME" * 50},
                strings=[("a/scene.radium", "COWABUNGA", ""),
                         ("b/scene.radium", "SAME LINE", "")])
    _mk_extract(tgt, {"audio/idx0001.wav": b"STOCK" * 50,
                      "audio/idx0002.wav": b"SAME" * 50},
                strings=[("a/scene.radium", "WELL DONE", ""),
                         ("b/scene.radium", "SAME LINE", "")])

    plan = mod_transfer.plan_direct_diff(mod, tgt)
    assert plan["totals"]["transfer"] == 0
    assert plan["notes"]["audio_unmatched"] == 1
    assert plan["notes"]["text_unmatched"] == 1


def test_apply_preserves_existing_target_edits(tmp_path):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {"audio/idx0001.wav": b"A" * 300})
    _mk_extract(tgt, {"audio/idx0001.wav": b"A" * 300,
                      "audio/idx0002.wav": b"B" * 300})
    staged_changes.save(src, {"audio": {"audio/idx0001.wav": r"C:\r\a.mp3"}})
    # target already has an edit on a different slot
    staged_changes.save(tgt, {"audio": {"audio/idx0002.wav": r"C:\r\b.mp3"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    mod_transfer.apply_transfer(src, tgt, plan)
    saved = staged_changes.load(tgt)["audio"]
    assert saved["audio/idx0001.wav"] == r"C:\r\a.mp3"
    assert saved["audio/idx0002.wav"] == r"C:\r\b.mp3"


# ---- font glyph slices: (radium, atlas ordinal, char) identity ---------------

def _write_glyph_manifest(root, rows):
    """rows: list of (glyph out_rel under images/, atlas out_rel, char str)."""
    d = os.path.join(root, "images", "scene_textures")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "glyph_images.txt"), "w", encoding="utf-8") as f:
        f.write("# glyph output\tatlas output\tchar\tx\ty\tw\th\tfont\n")
        for out, atlas, char in rows:
            f.write("%s\t%s\t%s\t1\t1\t8\t8\tFace\n" % (out, atlas, char))


def _glyph_fixture(root, stem, glyph_bytes, chars=("0x0041",)):
    """One font atlas + its glyph slice(s) with matching manifests."""
    atlas_rel = "scene_textures/radimg_Font_64x64_%s.png" % stem
    imgs = {"images/" + atlas_rel: b"ATLAS-" + stem.encode()}
    rows = []
    for i, ch in enumerate(chars):
        g_rel = "scene_textures/glyphs/radimg_Font_64x64_%s/U+%s_G%d.png" % (
            stem, ch[2:], i)
        imgs["images/" + g_rel] = glyph_bytes + ch.encode()
        rows.append((g_rel, atlas_rel, ch))
    _mk_extract(root, {}, images=imgs)
    _write_radium_manifest(root, [(atlas_rel, "/scenes/Font/scene.radium")])
    _write_glyph_manifest(root, rows)
    return ["images/" + r[0] for r in rows]


def test_plan_transfer_glyph_follows_char_across_atlas_rename(tmp_path):
    # The font art changed between versions, so every path under glyphs/
    # (atlas content hash) is new — the char identity carries the edit over.
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    (src_glyph,) = _glyph_fixture(src, "aaaaaaaa", b"OLD")
    (tgt_glyph,) = _glyph_fixture(tgt, "cccccccc", b"NEW")
    staged_changes.save(src, {"image": {src_glyph: r"C:\r\A.png"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert [e["rel"] for e in plan["image"]["matched"]] == [tgt_glyph]
    assert not plan["image"]["dropped"]

    mod_transfer.apply_transfer(src, tgt, plan)
    assert staged_changes.load(tgt)["image"][tgt_glyph] == r"C:\r\A.png"


def test_plan_transfer_glyph_char_gone_is_dropped(tmp_path):
    # The new font dropped the character: the manifests are authoritative, so
    # the edit is dropped even though a same-named file happens to exist.
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    (src_glyph,) = _glyph_fixture(src, "aaaaaaaa", b"SAME")
    _glyph_fixture(tgt, "aaaaaaaa", b"SAME", chars=("0x0042",))
    # forge the same-rel file on the target (stale leftover)
    _wav(os.path.join(tgt, src_glyph.replace("/", os.sep)), b"stale")
    staged_changes.save(src, {"image": {src_glyph: r"C:\r\A.png"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert not plan["image"]["matched"]
    assert len(plan["image"]["dropped"]) == 1


def test_plan_direct_diff_stages_modded_glyph(tmp_path):
    # Baked-mods direct diff: a glyph slice whose pixels differ is staged onto
    # the TARGET's (renamed) glyph rel through the same identity.
    mod, tgt = str(tmp_path / "modded"), str(tmp_path / "stock159")
    (mod_glyph,) = _glyph_fixture(mod, "aaaaaaaa", b"MODDED")
    (tgt_glyph,) = _glyph_fixture(tgt, "cccccccc", b"STOCK")

    plan = mod_transfer.plan_direct_diff(mod, tgt)
    staged = {e["rel"]: e["repl"] for e in plan["image"]["matched"]}
    assert tgt_glyph in staged
    assert staged[tgt_glyph] == os.path.abspath(
        os.path.join(mod, mod_glyph.replace("/", os.sep)))


# ---- renamed image groups (image_group_tags) ---------------------------------

def _write_loose_manifest(root, rows):
    """rows: list of (out_rel under images/, card path)."""
    d = os.path.join(root, "images")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "manifest.txt"), "w", encoding="utf-8") as f:
        f.write("# output\tcard path\tbytes\n")
        for out, card in rows:
            f.write("%s\t%s\t9\n" % (out, card))


def test_plan_transfer_carries_group_tags(tmp_path):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {}, images={"images/x.png": b"X"})
    _mk_extract(tgt, {}, images={"images/x.png": b"X"})
    _write_radium_manifest(tgt, [
        ("scene_textures/radimg_T_64x64_cc.png", "/scenes/Title/scene.radium")])
    _write_texture_manifest(tgt, [
        ("scene_textures/Bonus_3_64x64.png", "/scenes/Bonus/scene.assets/3")])
    _write_loose_manifest(tgt, [("loose/logo.png", "/game/assets/loose/logo.png")])
    staged_changes.save(src, {"image_group_tags": {
        "rad::/scenes/Title/scene.radium": "Title Anim",
        "scn::/scenes/Bonus": "Bonus Art",
        "dir::/game/assets/loose": "Loose Stuff",
        "rad::/scenes/Gone/scene.radium": "Gone Group",
    }})

    plan = mod_transfer.plan_transfer(src, tgt)
    got = {e["key"]: e["name"] for e in plan["group_tags"]["matched"]}
    assert got == {"rad::/scenes/Title/scene.radium": "Title Anim",
                   "scn::/scenes/Bonus": "Bonus Art",
                   "dir::/game/assets/loose": "Loose Stuff"}
    assert [e["key"] for e in plan["group_tags"]["dropped"]] == [
        "rad::/scenes/Gone/scene.radium"]
    assert plan["totals"]["transfer"] == 3
    assert plan["totals"]["dropped"] == 1

    # A name the user already gave a group on the TARGET wins.
    staged_changes.save(tgt, {"image_group_tags": {
        "rad::/scenes/Title/scene.radium": "Theirs"}})
    res = mod_transfer.apply_transfer(src, tgt, plan)
    assert res["group_tags"] == 2
    tags = staged_changes.load(tgt)["image_group_tags"]
    assert tags["rad::/scenes/Title/scene.radium"] == "Theirs"
    assert tags["scn::/scenes/Bonus"] == "Bonus Art"
    assert tags["dir::/game/assets/loose"] == "Loose Stuff"
    assert "rad::/scenes/Gone/scene.radium" not in tags


def test_plan_transfer_remaps_glyph_folder_tag(tmp_path):
    # A renamed GLYPH group's key embeds the atlas content hash — it follows
    # the atlas identity onto the new version's stem.
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _glyph_fixture(src, "aaaaaaaa", b"OLD")
    _glyph_fixture(tgt, "cccccccc", b"NEW")
    staged_changes.save(src, {"image_group_tags": {
        "dir::images/scene_textures/glyphs/radimg_Font_64x64_aaaaaaaa":
            "Score Font"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert [e["key"] for e in plan["group_tags"]["matched"]] == [
        "dir::images/scene_textures/glyphs/radimg_Font_64x64_cccccccc"]

    mod_transfer.apply_transfer(src, tgt, plan)
    assert staged_changes.load(tgt)["image_group_tags"] == {
        "dir::images/scene_textures/glyphs/radimg_Font_64x64_cccccccc":
            "Score Font"}


def test_staged_defaults_transfer_and_target_edits_win(tmp_path):
    """The Defaults tab's staged settings and high-score slots ride along —
    a tester making a Pro edition of his Prem/LE work should not have to
    re-enter them.  They are keyed by the firmware's own names, so there is
    nothing to reconcile; anything already set on the target stays put."""
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {"audio/idx0001.wav": b"SOUND-A" * 100})
    _mk_extract(tgt, {"audio/idx0001.wav": b"SOUND-A" * 100})
    staged_changes.save(src, {
        "audio": {"audio/idx0001.wav": r"C:\r\a.mp3"},
        "settings": {"AD_SOUND_MASTER_VOLUME_SETTING": 24, "AD_FREE_PLAY": 1},
        "high_scores": {"GRAND CHAMPION": {"initials": "CFB",
                                           "name": "MONKEYBUG"}},
        "menu_expose_through": "AD_SOME_HIDDEN_SETTING",
    })
    staged_changes.save(tgt, {"settings": {"AD_FREE_PLAY": 0}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert plan["defaults"]["settings"]["AD_SOUND_MASTER_VOLUME_SETTING"] == 24
    assert "GRAND CHAMPION" in plan["defaults"]["high_scores"]
    # 1 audio + 2 settings + 1 high-score slot.
    assert plan["totals"]["transfer"] == 4

    res = mod_transfer.apply_transfer(src, tgt, plan)
    saved = staged_changes.load(tgt)
    assert saved["settings"]["AD_SOUND_MASTER_VOLUME_SETTING"] == 24
    assert saved["high_scores"]["GRAND CHAMPION"]["initials"] == "CFB"
    assert saved["menu_expose_through"] == "AD_SOME_HIDDEN_SETTING"
    # The value the user had already set on the NEW extract is not overwritten.
    assert saved["settings"]["AD_FREE_PLAY"] == 0
    assert res["defaults"] == 2


def test_no_staged_defaults_leaves_the_plan_alone(tmp_path):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {"audio/idx0001.wav": b"SOUND-A" * 100})
    _mk_extract(tgt, {"audio/idx0001.wav": b"SOUND-A" * 100})
    staged_changes.save(src, {"audio": {"audio/idx0001.wav": r"C:\r\a.mp3"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert plan["defaults"] == {}
    assert plan["totals"]["transfer"] == 1
    assert mod_transfer.apply_transfer(src, tgt, plan)["defaults"] == 0


# ----------------------------------------------------------------------
# Cross-MODEL transfer (PAD-75): Stern ships the other half of a title as a
# separate build whose only difference in every on-card path is the leading
# game folder - "godzilla_pro" vs "godzilla_le".  Verified on David's vendor
# images: 0 of 658 Godzilla videos pair on the raw card path, all 658 pair
# once that component is swapped (and every pair is the same byte size); the
# same holds for all 163 on the Led Zeppelin Pro/LE 1.22 pair.
# ----------------------------------------------------------------------
_PRO_SCENE = "/godzilla_pro/assets/lcd/auto_loaded/4e0bf266/scene.assets"
_LE_SCENE = "/godzilla_le/assets/lcd/auto_loaded/4e0bf266/scene.assets"
_PRO_RADIUM = "/godzilla_pro/assets/lcd/auto_loaded/4e0bf266/scene.radium"
_LE_RADIUM = "/godzilla_le/assets/lcd/auto_loaded/4e0bf266/scene.radium"


def _write_image_manifest(root, rows):
    """rows: list of (out_rel under images/, on-card path)."""
    d = os.path.join(root, "images")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "manifest.txt"), "w", encoding="utf-8") as f:
        f.write("# output\tcard path\tbytes\n")
        for out, card in rows:
            f.write("%s\t%s\t0\n" % (out, card))


def test_cross_model_video_pairs_when_only_the_game_folder_differs(tmp_path):
    # The exact report: a Pro project's mods moved onto the Premium code, and
    # "none of the videos match and will be skipped".
    src, tgt = str(tmp_path / "pro_mods"), str(tmp_path / "prem_stock")
    _mk_extract(src, {}, images={"video/godzilla_roar.mp4": b"STOCK-CLIP"})
    _mk_extract(tgt, {}, images={"video/godzilla_roar_2.mp4": b"STOCK-CLIP"})
    _write_manifest(src, [("godzilla_roar.mp4",
                           _PRO_SCENE + "/35.asset/0.asset")])
    _write_manifest(tgt, [("godzilla_roar_2.mp4",
                           _LE_SCENE + "/35.asset/0.asset")])
    staged_changes.save(src, {"video": {"video/godzilla_roar.mp4":
                                        r"C:\mods\my_roar.mp4"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert plan["video"]["dropped"] == []
    assert [e["rel"] for e in plan["video"]["matched"]] == [
        "video/godzilla_roar_2.mp4"]

    mod_transfer.apply_transfer(src, tgt, plan)
    assert staged_changes.load(tgt)["video"] == {
        "video/godzilla_roar_2.mp4": r"C:\mods\my_roar.mp4"}


def test_cross_model_video_still_drops_a_clip_the_other_model_lacks(tmp_path):
    # The Premium build has scenes the Pro doesn't and vice versa: pairing
    # across models must not invent a home for a clip that isn't there.
    src, tgt = str(tmp_path / "pro_mods"), str(tmp_path / "prem_stock")
    _mk_extract(src, {}, images={"video/pro_only.mp4": b"PRO-ONLY"})
    _mk_extract(tgt, {}, images={"video/other.mp4": b"OTHER"})
    _write_manifest(src, [("pro_only.mp4", _PRO_SCENE + "/91.asset/0.asset")])
    _write_manifest(tgt, [("other.mp4", _LE_SCENE + "/12.asset/0.asset")])
    staged_changes.save(src, {"video": {"video/pro_only.mp4":
                                        r"C:\mods\x.mp4"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert plan["video"]["matched"] == []
    assert len(plan["video"]["dropped"]) == 1


def test_cross_model_loose_image_rel_follows_the_game_folder(tmp_path):
    # A loose image's rel IS its card path, so it carries the game folder too.
    src, tgt = str(tmp_path / "pro_mods"), str(tmp_path / "prem_stock")
    pro_rel = "godzilla_pro/assets/lcd/auto_loaded/4e0/GameLogo.png"
    le_rel = "godzilla_le/assets/lcd/auto_loaded/4e0/GameLogo.png"
    _mk_extract(src, {}, images={"images/" + pro_rel: b"STOCK-LOGO"})
    _mk_extract(tgt, {}, images={"images/" + le_rel: b"STOCK-LOGO"})
    _write_image_manifest(src, [(pro_rel, "/" + pro_rel)])
    _write_image_manifest(tgt, [(le_rel, "/" + le_rel)])
    staged_changes.save(src, {"image": {"images/" + pro_rel:
                                        r"C:\mods\my_logo.png"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert plan["image"]["dropped"] == []
    assert [e["rel"] for e in plan["image"]["matched"]] == ["images/" + le_rel]


def test_cross_model_scene_texture_and_radium_images_pair(tmp_path):
    src, tgt = str(tmp_path / "pro_mods"), str(tmp_path / "prem_stock")
    _mk_extract(src, {}, images={
        "images/scene_textures/a1b2_3_512x512.png": b"ATLAS",
        "images/scene_textures/rad_deadbeef.png": b"RADIMG"})
    _mk_extract(tgt, {}, images={
        "images/scene_textures/9f8e_7_512x512.png": b"ATLAS",
        "images/scene_textures/rad_cafef00d.png": b"RADIMG"})
    _write_texture_manifest(src, [("scene_textures/a1b2_3_512x512.png",
                                   _PRO_SCENE + "/7.asset")])
    _write_texture_manifest(tgt, [("scene_textures/9f8e_7_512x512.png",
                                   _LE_SCENE + "/7.asset")])
    _write_radium_manifest(src, [("scene_textures/rad_deadbeef.png",
                                  _PRO_RADIUM)])
    _write_radium_manifest(tgt, [("scene_textures/rad_cafef00d.png",
                                  _LE_RADIUM)])
    staged_changes.save(src, {"image": {
        "images/scene_textures/a1b2_3_512x512.png": r"C:\mods\atlas.png",
        "images/scene_textures/rad_deadbeef.png": r"C:\mods\radimg.png"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert plan["image"]["dropped"] == []
    assert sorted(e["rel"] for e in plan["image"]["matched"]) == [
        "images/scene_textures/9f8e_7_512x512.png",
        "images/scene_textures/rad_cafef00d.png"]


def test_cross_model_group_tag_lands_on_the_targets_own_key(tmp_path):
    # The new extract's own scan keys this group by the PREMIUM card path, so
    # the transferred name has to be written under that key, not the Pro's.
    src, tgt = str(tmp_path / "pro_mods"), str(tmp_path / "prem_stock")
    _mk_extract(src, {}, images={"images/scene_textures/rad_a.png": b"R"})
    _mk_extract(tgt, {}, images={"images/scene_textures/rad_b.png": b"R"})
    _write_radium_manifest(src, [("scene_textures/rad_a.png", _PRO_RADIUM)])
    _write_radium_manifest(tgt, [("scene_textures/rad_b.png", _LE_RADIUM)])
    staged_changes.save(src, {"image_group_tags": {"rad::" + _PRO_RADIUM:
                                                   "Attract art"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert plan["group_tags"]["dropped"] == []
    assert plan["group_tags"]["matched"] == [{"key": "rad::" + _LE_RADIUM,
                                              "name": "Attract art"}]

    mod_transfer.apply_transfer(src, tgt, plan)
    assert staged_changes.load(tgt)["image_group_tags"] == {
        "rad::" + _LE_RADIUM: "Attract art"}


def test_cross_model_direct_diff_pairs_videos_without_a_baseline(tmp_path):
    # The no-baseline route (field 3 left empty) needs the same pairing.
    mod, tgt = str(tmp_path / "pro_mods"), str(tmp_path / "prem_stock")
    _mk_extract(mod, {}, images={"video/roar.mp4": b"MY-OWN-CLIP"})
    _mk_extract(tgt, {}, images={"video/roar_2.mp4": b"STOCK-CLIP"})
    _write_manifest(mod, [("roar.mp4", _PRO_SCENE + "/35.asset/0.asset")])
    _write_manifest(tgt, [("roar_2.mp4", _LE_SCENE + "/35.asset/0.asset")])

    plan = mod_transfer.plan_direct_diff(mod, tgt)
    assert plan["notes"]["video_old_only"] == 0
    assert [e["rel"] for e in plan["video"]["matched"]] == ["video/roar_2.mp4"]


def test_same_model_transfer_never_rewrites_a_card_path(tmp_path):
    # The ordinary new-version transfer must be untouched: the same game
    # folder on both sides means the rewrite is the identity function.
    src, tgt = str(tmp_path / "v115"), str(tmp_path / "v116")
    _write_manifest(src, [("a.mp4", _PRO_SCENE + "/1.asset/0.asset")])
    _write_manifest(tgt, [("b.mp4", _PRO_SCENE + "/1.asset/0.asset")])
    assert mod_transfer._game_folder(src) == "godzilla_pro"
    assert mod_transfer._model_remap(src, tgt)(_PRO_SCENE) == _PRO_SCENE


def test_model_remap_needs_every_manifest_row_to_agree(tmp_path):
    # A manifest whose rows share no leading component can't identify a game
    # folder, so nothing is rewritten - fail safe, never mangle a path.
    src, tgt = str(tmp_path / "odd"), str(tmp_path / "prem")
    _write_manifest(src, [("a.mp4", "/godzilla_pro/assets/1.asset"),
                          ("b.mp4", "/something_else/assets/2.asset")])
    _write_manifest(tgt, [("c.mp4", "/godzilla_le/assets/1.asset")])
    assert mod_transfer._game_folder(src) is None
    remap = mod_transfer._model_remap(src, tgt)
    assert remap("/godzilla_pro/assets/1.asset") == "/godzilla_pro/assets/1.asset"


def test_model_remap_swaps_only_the_leading_component(tmp_path):
    src, tgt = str(tmp_path / "pro"), str(tmp_path / "prem")
    _write_manifest(src, [("a.mp4",
                           "/godzilla_pro/assets/godzilla_pro/1.asset")])
    _write_manifest(tgt, [("b.mp4",
                           "/godzilla_le/assets/godzilla_pro/1.asset")])
    remap = mod_transfer._model_remap(src, tgt)
    assert (remap("/godzilla_pro/assets/godzilla_pro/1.asset")
            == "/godzilla_le/assets/godzilla_pro/1.asset")


def test_detail_lines_name_every_mod_that_cannot_transfer(tmp_path):
    # The confirm dialog only has room for counts, so a tester who saw "it
    # missed a couple" had to diff the two folders by hand to find out which.
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {"audio/idx0001.wav": b"MOVED" * 100,
                      "audio/idx0002.wav": b"GONE" * 100,
                      "audio/idx0003.wav": b"REUSED-OLD" * 100},
                images={"images/logo.png": b"art"})
    _mk_extract(tgt, {"audio/idx0009.wav": b"MOVED" * 100,
                      "audio/idx0003.wav": b"REUSED-NEW" * 100})
    staged_changes.save(src, {"audio": {"audio/idx0001.wav": r"C:\r\a.mp3",
                                        "audio/idx0002.wav": r"C:\r\b.mp3",
                                        "audio/idx0003.wav": r"C:\r\c.mp3"},
                              "image": {"images/logo.png": r"C:\r\logo.png"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    text = "\n".join(t for _lvl, t in mod_transfer.plan_detail_lines(plan))

    # the sound that moved index, named with BOTH ends of the move
    assert "audio/idx0001.wav  ->  audio/idx0009.wav" in text
    # the one with no counterpart, and the one whose index was reused
    assert "audio/idx0002.wav" in text
    assert "audio/idx0003.wav" in text
    # and the image slot the new version doesn't have
    assert "images/logo.png" in text
    # dropped/flagged read as errors, the move as ordinary progress
    levels = dict((t, lvl) for lvl, t in mod_transfer.plan_detail_lines(plan))
    dropped_line = next(t for t in levels if t.startswith("    audio/idx0002"))
    assert levels[dropped_line] == "error"
    assert levels["    audio/idx0001.wav  ->  audio/idx0009.wav"] == "info"


def test_detail_lines_are_empty_when_everything_transfers(tmp_path):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {"audio/idx0001.wav": b"SAME" * 100})
    _mk_extract(tgt, {"audio/idx0001.wav": b"SAME" * 100})
    staged_changes.save(src, {"audio": {"audio/idx0001.wav": r"C:\r\a.mp3"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert plan["audio"]["matched"] and not plan["audio"]["remapped"]
    assert mod_transfer.plan_detail_lines(plan) == []


def test_detail_lines_cap_a_folder_wide_transfer(tmp_path):
    # The log pane is a viewport (MainWindow._trim_log_pane): 500 dropped
    # slots must not push the rest of the run out of it.
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    sounds = {"audio/idx%04d.wav" % i: b"S%d" % i * 50 for i in range(60)}
    _mk_extract(src, sounds)
    _mk_extract(tgt, {"audio/idx9999.wav": b"unrelated" * 50})
    staged_changes.save(src, {"audio": {rel: r"C:\r\x.mp3" for rel in sounds}})

    lines = mod_transfer.plan_detail_lines(mod_transfer.plan_transfer(src, tgt),
                                           cap=40)
    named = [t for _lvl, t in lines if t.startswith("    audio/")]
    assert len(named) == 40
    assert any("...and 20 more" in t for _lvl, t in lines)


# ---------------------------------------------------------------------------
# The same sound, one sample apart (PAD-77).  A Spike 2 decode could reach the
# codec through its alias entry, which emits the layout predecessor's body word
# as sample 0 and pushes the rest along a frame -- 29 of Godzilla LE 1.13's
# 2523 sounds came out that way in one run and not the next.  The decode is
# deterministic now, but extracts made before that are on disk, so pairing has
# to see through it instead of dropping the mod.
# ---------------------------------------------------------------------------

def _pcm_wav(path, samples, chan=1):
    import wave
    import struct
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(chan)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(b"".join(struct.pack("<h", v) for v in samples))


def _sound(n=2000, seed=7):
    return [((i * seed) % 3000) - 1500 for i in range(n)]


def test_sound_one_sample_apart_still_pairs(tmp_path):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    clean = _sound()
    # what the alias entry emits: a stray head sample, everything else shifted
    shifted = [5978] + clean[:-1]
    _pcm_wav(os.path.join(src, "audio", "idx0417.wav"), clean)
    _pcm_wav(os.path.join(tgt, "audio", "idx0525.wav"), shifted)
    _pcm_wav(os.path.join(tgt, "audio", "idx0526.wav"), _sound(seed=11))
    staged_changes.save(src, {"audio": {"audio/idx0417.wav": r"C:\r\a.wav"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert not plan["audio"]["dropped"] and not plan["audio"]["flagged"]
    assert [e["tgt_rel"] for e in plan["audio"]["remapped"]] == \
        ["audio/idx0525.wav"]


def test_the_shift_is_seen_from_either_side(tmp_path):
    # the wobble can just as well be in the OLD folder's extract
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    clean = _sound()
    _pcm_wav(os.path.join(src, "audio", "idx0417.wav"), [5978] + clean[:-1])
    _pcm_wav(os.path.join(tgt, "audio", "idx0525.wav"), clean)
    staged_changes.save(src, {"audio": {"audio/idx0417.wav": r"C:\r\a.wav"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert [e["tgt_rel"] for e in plan["audio"]["remapped"]] == \
        ["audio/idx0525.wav"]


def test_a_genuinely_different_sound_of_the_same_size_still_drops(tmp_path):
    # Same byte size is the only thing the fallback screens on before the
    # sample-for-sample check, so a different sound of that size must not pair.
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _pcm_wav(os.path.join(src, "audio", "idx0417.wav"), _sound(seed=7))
    _pcm_wav(os.path.join(tgt, "audio", "idx0525.wav"), _sound(seed=13))
    staged_changes.save(src, {"audio": {"audio/idx0417.wav": r"C:\r\a.wav"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert len(plan["audio"]["dropped"]) == 1
    assert not plan["audio"]["remapped"]


def test_stereo_shift_is_a_whole_frame_not_a_sample(tmp_path):
    # A stereo frame is two samples; shifting by one SAMPLE would swap the
    # channels over, which is not what the alias entry does.
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    clean = _sound(2000)
    _pcm_wav(os.path.join(src, "audio", "idx0417.wav"), clean, chan=2)
    _pcm_wav(os.path.join(tgt, "audio", "idx0525.wav"),
             [5978, -410] + clean[:-2], chan=2)
    _pcm_wav(os.path.join(tgt, "audio", "idx0526.wav"),
             [5978] + clean[:-1], chan=2)        # half a frame: not a match
    staged_changes.save(src, {"audio": {"audio/idx0417.wav": r"C:\r\a.wav"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert [e["tgt_rel"] for e in plan["audio"]["remapped"]] == \
        ["audio/idx0525.wav"]


def test_exact_match_always_wins_over_a_shifted_one(tmp_path):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    clean = _sound()
    _pcm_wav(os.path.join(src, "audio", "idx0417.wav"), clean)
    _pcm_wav(os.path.join(tgt, "audio", "idx0100.wav"), [5978] + clean[:-1])
    _pcm_wav(os.path.join(tgt, "audio", "idx0525.wav"), clean)
    staged_changes.save(src, {"audio": {"audio/idx0417.wav": r"C:\r\a.wav"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert [e["tgt_rel"] for e in plan["audio"]["remapped"]] == \
        ["audio/idx0525.wav"]


def test_a_repacked_new_version_still_carries_its_mods(tmp_path):
    """PAD-86.  A Spike 2 sound decodes its first frame out of whatever
    image.bin packs in front of its body, so a build that repacks changes
    that one sample on every sound and nothing else (Jaws LE 1.01 -> 1.02:
    all 1,733 of them).  Without the fallback not one mod transfers to the
    new version, which is the whole feature.
    """
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    clean = _sound()
    _pcm_wav(os.path.join(src, "audio", "idx0417.wav"), clean)
    # same sound, one neighbour's word in front of it
    _pcm_wav(os.path.join(tgt, "audio", "idx0525.wav"), [-9] + clean[1:])
    _pcm_wav(os.path.join(tgt, "audio", "idx0526.wav"), _sound(seed=11))
    staged_changes.save(src, {"audio": {"audio/idx0417.wav": r"C:\r\a.wav"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert not plan["audio"]["dropped"] and not plan["audio"]["flagged"]
    assert [e["tgt_rel"] for e in plan["audio"]["remapped"]] == \
        ["audio/idx0525.wav"]


def test_a_stereo_lead_in_is_a_whole_frame(tmp_path):
    """Two samples on a stereo sound — the codec reads a word, not a byte.
    A file that agrees from sample 1 but not sample 2 is a different sound."""
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    clean = _sound(2000)
    _pcm_wav(os.path.join(src, "audio", "idx0417.wav"), clean, chan=2)
    _pcm_wav(os.path.join(tgt, "audio", "idx0525.wav"),
             [-9, 12] + clean[2:], chan=2)
    _pcm_wav(os.path.join(tgt, "audio", "idx0526.wav"),
             [-9, 12, 77] + clean[3:], chan=2)
    staged_changes.save(src, {"audio": {"audio/idx0417.wav": r"C:\r\a.wav"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert [e["tgt_rel"] for e in plan["audio"]["remapped"]] == \
        ["audio/idx0525.wav"]


def test_the_lead_in_fallback_does_not_pair_a_different_sound(tmp_path):
    """One frame of tolerance, not a fuzzy match."""
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _pcm_wav(os.path.join(src, "audio", "idx0417.wav"), _sound(seed=7))
    _pcm_wav(os.path.join(tgt, "audio", "idx0525.wav"), _sound(seed=13))
    staged_changes.save(src, {"audio": {"audio/idx0417.wav": r"C:\r\a.wav"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert len(plan["audio"]["dropped"]) == 1 and not plan["audio"]["remapped"]


# ---- PAD-108: text pairing survives a manifest whose row list moved ---------

def test_text_mod_survives_a_dedup_split_in_the_modded_manifest(tmp_path):
    # The extractor dedups an asset's rows by text, so patching ONE of two
    # identical stock strings turns one stock row into two modded ones.  The
    # count no longer matches; the mod must still be found.
    mod, stk = str(tmp_path / "modded"), str(tmp_path / "stock")
    _mk_extract(mod, {}, strings=[
        ("game_real", "ATTRACT", ""),
        ("game_real", "NORWEGIAN WOOD", ""),
        ("game_real", "HIGH SCORE", ""),
        ("game_real", "TICKET TO RIDE", ""),
    ])
    _mk_extract(stk, {}, strings=[
        ("game_real", "ATTRACT", ""),
        ("game_real", "TICKET TO RIDE", ""),
        ("game_real", "HIGH SCORE", ""),
    ])
    diff = mod_transfer.diff_baked_mods(mod, stk)
    assert diff["text_rows"] == [{"path": "game_real",
                                  "original": "TICKET TO RIDE",
                                  "replacement": "NORWEGIAN WOOD"}]
    assert diff["notes"]["unpaired_text"] == 1


def test_text_pairing_never_invents_a_lopsided_edit(tmp_path):
    # A block where the two sides have different lengths is a real add/remove:
    # guessing which new string replaced which old one would stage an edit the
    # user never made, so it is counted instead.
    mod, stk = str(tmp_path / "modded"), str(tmp_path / "stock")
    _mk_extract(mod, {}, strings=[("a.radium", "KEEP", ""),
                                  ("a.radium", "NEW ONE", ""),
                                  ("a.radium", "NEW TWO", ""),
                                  ("a.radium", "TAIL", "")])
    _mk_extract(stk, {}, strings=[("a.radium", "KEEP", ""),
                                  ("a.radium", "OLD ONE", ""),
                                  ("a.radium", "TAIL", "")])
    diff = mod_transfer.diff_baked_mods(mod, stk)
    assert diff["text_rows"] == []
    # All THREE strings of the lopsided run are unpaired: the old one nothing
    # replaced, and the two new ones that replaced nothing (PAD-118 — the
    # count has to match the list the log now prints).
    assert diff["notes"]["unpaired_text"] == 3
    assert diff["notes"]["unpaired_text_rows"] == [
        {"path": "a.radium", "side": "stock", "text": "OLD ONE"},
        {"path": "a.radium", "side": "modded", "text": "NEW ONE"},
        {"path": "a.radium", "side": "modded", "text": "NEW TWO"}]


def test_text_asset_missing_from_the_modded_extract_is_counted(tmp_path):
    mod, stk = str(tmp_path / "modded"), str(tmp_path / "stock")
    _mk_extract(mod, {}, strings=[("a.radium", "KEEP", "")])
    _mk_extract(stk, {}, strings=[("a.radium", "KEEP", ""),
                                  ("gone.radium", "ANYTHING", "")])
    diff = mod_transfer.diff_baked_mods(mod, stk)
    assert diff["notes"]["skipped_text_assets"] == 1
    assert diff["notes"]["skipped_text_paths"] == ["gone.radium"]


# ---- PAD-118: name the text a compare could not line up --------------------

def test_unmatched_text_is_quoted_in_the_log(tmp_path):
    # The tester's ask: a bare "1 string(s) couldn't be paired" doesn't say
    # whether the skipped line was one of his mods or a vendor change.
    mod, stk = str(tmp_path / "modded"), str(tmp_path / "stock")
    _mk_extract(mod, {}, strings=[("game_real", "ATTRACT", ""),
                                  ("game_real", "RUBBER SOUL BONUS", ""),
                                  ("game_real", "GAME OVER", "")])
    _mk_extract(stk, {}, strings=[("game_real", "ATTRACT", ""),
                                  ("game_real", "PRESS START TO PLAY", ""),
                                  ("game_real", "TILT", ""),
                                  ("game_real", "GAME OVER", ""),
                                  ("gone.radium", "YELLOW SUBMARINE", "")])
    lines = []
    diff = mod_transfer.diff_baked_mods(
        mod, stk, log_cb=lambda t, lvl="info": lines.append((lvl, t)))

    text = "\n".join(t for _lvl, t in lines)
    assert '"PRESS START TO PLAY"' in text and '"TILT"' in text
    assert '"RUBBER SOUL BONUS"' in text
    assert "only in the stock old-version extract" in text
    assert "only in your modded extract" in text
    assert "gone.radium" in text
    # The summary count and the quoted list have to agree.
    assert diff["notes"]["unpaired_text"] == 3
    assert len(diff["notes"]["unpaired_text_rows"]) == 3
    assert all(lvl == "warning"
               for lvl, t in lines if "couldn't be lined up" in t)


def test_unmatched_text_lines_flatten_and_cap_a_long_string(tmp_path):
    long_s = "I READ THE NEWS TODAY OH BOY " * 4
    notes = {"unpaired_text_rows": [
        {"path": "game_real", "side": "modded", "text": long_s},
        {"path": "game_real", "side": "stock", "text": "TWO\nLINES"}],
        "skipped_text_paths": []}
    text = "\n".join(t for _lvl, t in mod_transfer.unmatched_text_lines(notes))
    assert len(text.splitlines()) == 3          # header + one line each
    assert "…" in text and long_s not in text
    assert '"TWO\\nLINES"' in text


# ---- PAD-124: the whole unpaired list, not just the first 40 ---------------

def test_full_unmatched_text_report_is_written_and_named_in_the_log(tmp_path):
    # The tester's run couldn't pair 195 strings; the log showed 40 and
    # "...and 155 more", and he mailed in "I can only see the first section".
    mod, stk = str(tmp_path / "modded"), str(tmp_path / "stock")
    target = str(tmp_path / "new")
    os.makedirs(target)
    junk = ["frag%03d" % i for i in range(60)]
    _mk_extract(mod, {}, strings=([("game_real", "ATTRACT", "")]
                                  + [("game_real", j, "") for j in junk]
                                  + [("game_real", "GAME OVER", "")]))
    _mk_extract(stk, {}, strings=[("game_real", "ATTRACT", ""),
                                  ("game_real", "GAME OVER", ""),
                                  ("gone.radium", "YELLOW SUBMARINE", "")])
    lines = []
    diff = mod_transfer.diff_baked_mods(
        mod, stk, log_cb=lambda t, lvl="info": lines.append((lvl, t)),
        report_dir=target)

    log = "\n".join(t for _lvl, t in lines)
    assert "...and 20 more" in log            # the pane block is still capped
    report = os.path.join(target, "logs", mod_transfer.UNMATCHED_TEXT_REPORT)
    assert report in log                      # ...and the log says where
    with open(report, encoding="utf-8") as f:
        body = f.read()
    # Every one of the 60, including the ones the capped block never printed.
    assert all(('"%s"' % j) in body for j in junk)
    assert diff["notes"]["unpaired_text"] == 60
    # Grouped by asset + side, and the asset the modded extract doesn't carry
    # is named too.
    assert "60 string(s) only in your modded extract" in body
    assert "gone.radium" in body


def test_unmatched_text_report_keeps_a_long_string_whole(tmp_path):
    long_s = "I READ THE NEWS TODAY OH BOY " * 4
    notes = {"unpaired_text_rows": [
        {"path": "game_real", "side": "modded", "text": long_s},
        {"path": "game_real", "side": "stock", "text": "TWO\nLINES"}],
        "skipped_text_paths": []}
    dest = mod_transfer.write_unmatched_text_report(notes, str(tmp_path))
    with open(dest, encoding="utf-8") as f:
        body = f.read()
    assert long_s in body and "…" not in body   # not snippet-capped
    assert '"TWO\\nLINES"' in body               # still one row per line


def test_no_unmatched_text_report_when_everything_paired(tmp_path):
    assert mod_transfer.write_unmatched_text_report(
        {"unpaired_text_rows": [], "skipped_text_paths": []},
        str(tmp_path)) is None
    assert not os.path.exists(os.path.join(str(tmp_path), "logs"))
    # No folder to write to is not an error either (the direct-diff route).
    assert mod_transfer.write_unmatched_text_report(
        {"unpaired_text_rows": [{"path": "a", "side": "stock", "text": "X"}]},
        None) is None


def test_one_sided_sound_slots_are_named(tmp_path):
    mod, stk = str(tmp_path / "modded"), str(tmp_path / "stock")
    _mk_extract(mod, {"audio/idx0001.wav": b"SAME" * 100,
                      "audio/idx0900.wav": b"HAND-ADDED" * 100})
    _mk_extract(stk, {"audio/idx0001.wav": b"SAME" * 100,
                      "audio/idx0554.wav": b"ONLY-STOCK" * 100})
    lines = []
    diff = mod_transfer.diff_baked_mods(
        mod, stk, log_cb=lambda t, lvl="info": lines.append((lvl, t)))

    text = "\n".join(t for _lvl, t in lines)
    assert diff["notes"]["unpaired_audio"] == 2
    assert "idx0900.wav" in text and "idx0554.wav" in text
    assert "only in your modded extract" in text
    assert "only in the stock extract" in text


# ---- PAD-108: a second transfer of the same mods replaces the first ---------

def _transfer(src, tgt, origin=None):
    plan = mod_transfer.plan_transfer(src, tgt)
    return mod_transfer.apply_transfer(src, tgt, plan, origin=origin)


def test_second_transfer_supersedes_the_first_runs_picks(tmp_path):
    # The ticket's sequence: a first, over-broad run stages two slots; the
    # user re-runs the accurate route, which finds only one.  The other must
    # not be left staged.
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {}, images={"images/a.png": b"A", "images/b.png": b"B"})
    _mk_extract(tgt, {}, images={"images/a.png": b"A", "images/b.png": b"B"})
    staged_changes.save(src, {"image": {"images/a.png": r"C:\r\a.png",
                                        "images/b.png": r"C:\r\b.png"}})
    _transfer(src, tgt)
    assert len(staged_changes.load(tgt)["image"]) == 2

    staged_changes.save(src, {"image": {"images/a.png": r"C:\r\a.png"}})
    res = _transfer(src, tgt)
    assert res["superseded"] == 1
    assert staged_changes.load(tgt)["image"] == {"images/a.png": r"C:\r\a.png"}


def test_supersede_keeps_a_pick_the_user_repointed_himself(tmp_path):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {}, images={"images/a.png": b"A", "images/b.png": b"B"})
    _mk_extract(tgt, {}, images={"images/a.png": b"A", "images/b.png": b"B"})
    staged_changes.save(src, {"image": {"images/a.png": r"C:\r\a.png",
                                        "images/b.png": r"C:\r\b.png"}})
    _transfer(src, tgt)
    # The user re-points b himself, then re-runs a transfer that no longer
    # claims it: his own choice must survive.
    keep = staged_changes.load(tgt)
    keep["image"]["images/b.png"] = r"C:\mine\b.png"
    staged_changes.save(tgt, keep)
    staged_changes.save(src, {"image": {"images/a.png": r"C:\r\a.png"}})

    res = _transfer(src, tgt)
    assert res["superseded"] == 0
    assert (staged_changes.load(tgt)["image"]["images/b.png"]
            == r"C:\mine\b.png")


def test_a_transfer_from_another_folder_is_left_alone(tmp_path):
    src_a, src_b = str(tmp_path / "olda"), str(tmp_path / "oldb")
    tgt = str(tmp_path / "new")
    for d in (src_a, src_b, tgt):
        _mk_extract(d, {}, images={"images/a.png": b"A", "images/b.png": b"B"})
    staged_changes.save(src_a, {"image": {"images/a.png": r"C:\r\a.png"}})
    staged_changes.save(src_b, {"image": {"images/b.png": r"C:\r\b.png"}})
    _transfer(src_a, tgt)
    _transfer(src_b, tgt)
    # Re-running A's transfer must not touch what B's transfer staged.
    res = _transfer(src_a, tgt)
    assert res["superseded"] == 0
    assert staged_changes.load(tgt)["image"] == {
        "images/a.png": r"C:\r\a.png", "images/b.png": r"C:\r\b.png"}


def test_supersede_restores_a_slot_the_first_run_had_built(tmp_path):
    # A built folder holds the replacement in the slot file and the pristine
    # bytes in .orig/ — dropping the assignment has to put the file back too,
    # or the folder keeps content nothing records.
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {}, images={"images/b.png": b"B"})
    _mk_extract(tgt, {}, images={"images/b.png": b"B"})
    staged_changes.save(src, {"image": {"images/b.png": r"C:\r\b.png"}})
    _transfer(src, tgt)
    # Simulate the build: snapshot the original, write the replacement over it.
    assert staged_originals.snapshot(tgt, "images/b.png", None)
    _wav(os.path.join(tgt, "images", "b.png"), b"REPLACEMENT")

    staged_changes.save(src, {"image": {}})
    res = _transfer(src, tgt)
    assert res["superseded"] == 1
    with open(os.path.join(tgt, "images", "b.png"), "rb") as f:
        assert f.read() == b"B"
    assert not staged_originals.has_snapshot(tgt, "images/b.png")


def test_second_transfer_clears_the_first_runs_text_edit(tmp_path):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {}, strings=[("a.radium", "ONE", "UNO"),
                                  ("a.radium", "TWO", "DOS")])
    _mk_extract(tgt, {}, strings=[("a.radium", "ONE", ""),
                                  ("a.radium", "TWO", "")])
    _transfer(src, tgt)
    assert {r["original"]: r["replacement"]
            for r in text_manifest.load(tgt)} == {"ONE": "UNO", "TWO": "DOS"}

    _mk_extract(src, {}, strings=[("a.radium", "ONE", "UNO"),
                                  ("a.radium", "TWO", "")])
    res = _transfer(src, tgt)
    assert res["superseded"] == 1
    assert {r["original"]: r["replacement"]
            for r in text_manifest.load(tgt)} == {"ONE": "UNO", "TWO": ""}


def test_prior_transfer_size_counts_what_is_still_staged(tmp_path):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {}, images={"images/a.png": b"A"})
    _mk_extract(tgt, {}, images={"images/a.png": b"A"})
    staged_changes.save(src, {"image": {"images/a.png": r"C:\r\a.png"}})
    assert mod_transfer.prior_transfer_size(tgt, src) == 0
    _transfer(src, tgt)
    assert mod_transfer.prior_transfer_size(tgt, src) == 1
    assert mod_transfer.prior_transfer_size(tgt, str(tmp_path / "other")) == 0


def test_the_baked_route_records_the_modded_folder_as_the_origin(tmp_path):
    # The baked route's plan source is the STOCK baseline, but what the user
    # picked in field 1 — and re-picks when he runs it again — is the modded
    # extract, so that is the folder the record has to be keyed on.
    mod, stk, tgt = (str(tmp_path / "modded"), str(tmp_path / "stock"),
                     str(tmp_path / "new"))
    _mk_extract(mod, {}, images={"images/a.png": b"MODDED"})
    _mk_extract(stk, {}, images={"images/a.png": b"STOCK"})
    _mk_extract(tgt, {}, images={"images/a.png": b"STOCK"})
    diff = mod_transfer.diff_baked_mods(mod, stk)
    plan = mod_transfer.plan_transfer(stk, tgt, saved=diff["saved"],
                                      src_text_rows=diff["text_rows"])
    mod_transfer.apply_transfer(stk, tgt, plan, src_saved=diff["saved"],
                                origin=mod)
    assert mod_transfer.prior_transfer_size(tgt, mod) == 1
    assert mod_transfer.prior_transfer_size(tgt, stk) == 0


# ---- PAD-446: a slot's random clips ------------------------------------------------------
_BANK = "/godzilla_%s/assets/lcd/auto_loaded/60ed7e50/scene.assets/2.asset/"


def test_random_clips_follow_their_slot_across_models(tmp_path):
    """A field report: "Can we make the randomized substitutions come through on a transfer to
    another project folder?" A Pro project's slot with random clips (and a replacement) lands on
    the Premium/LE slot, list and all, beside the replacement."""
    src, tgt = str(tmp_path / "pro_mods"), str(tmp_path / "prem_stock")
    _mk_extract(src, {}, images={"video/EndOfBallBonus.mov": b"BONUS-CLIP",
                                 "video/Intro.mp4": b"INTRO"})
    _mk_extract(tgt, {}, images={"video/EndOfBallBonus.mov": b"BONUS-CLIP",
                                 "video/Intro_2.mp4": b"INTRO"})
    _write_manifest(src, [("EndOfBallBonus.mov", _BANK % "pro" + "55.asset"),
                          ("Intro.mp4", _BANK % "pro" + "7.asset")])
    _write_manifest(tgt, [("EndOfBallBonus.mov", _BANK % "le" + "55.asset"),
                          ("Intro_2.mp4", _BANK % "le" + "7.asset")])
    takes = [r"C:\mods\take2.mp4", r"C:\mods\take3.mp4"]
    staged_changes.save(src, {
        "video": {"video/Intro.mp4": r"C:\mods\intro.mp4"},
        "video_variants": {"video/Intro.mp4": takes,
                           "video/EndOfBallBonus.mov": [r"C:\mods\bonus2.mp4"]}})

    plan = mod_transfer.plan_transfer(src, tgt)
    got = {e["rel"]: e["repl"] for e in plan["video_variants"]["matched"]}
    assert got == {"video/Intro_2.mp4": takes,
                   "video/EndOfBallBonus.mov": [r"C:\mods\bonus2.mp4"]}
    assert plan["video_variants"]["dropped"] == []
    assert plan["totals"]["transfer"] == 3            # one replacement, two slots of random clips

    res = mod_transfer.apply_transfer(src, tgt, plan)
    assert res["video_variants"] == 2
    saved = staged_changes.load(tgt)
    assert saved["video"] == {"video/Intro_2.mp4": r"C:\mods\intro.mp4"}
    assert saved["video_variants"] == got
    assert mod_transfer.prior_transfer_size(tgt, src) == 3


def test_random_clips_a_new_version_lacks_are_named(tmp_path):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {}, images={"video/gone.mp4": b"GONE"})
    _mk_extract(tgt, {}, images={"video/other.mp4": b"OTHER"})
    _write_manifest(src, [("gone.mp4", _BANK % "pro" + "91.asset")])
    _write_manifest(tgt, [("other.mp4", _BANK % "pro" + "12.asset")])
    staged_changes.save(src, {"video_variants": {"video/gone.mp4": [r"C:\m\a.mp4"]}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert plan["video_variants"]["matched"] == []
    assert [e["rel"] for e in plan["video_variants"]["dropped"]] == ["video/gone.mp4"]
    assert plan["totals"]["dropped"] == 1
    lines = [t for _lvl, t in mod_transfer.plan_detail_lines(plan)]
    assert any("1 slot(s) with random clips can NOT be carried" in t for t in lines)
    assert any(t.strip() == "video/gone.mp4" for t in lines)


def test_a_second_transfer_of_the_same_mods_replaces_its_random_clips(tmp_path):
    """Re-transferring the same project replaces what the last transfer wrote; random clips the
    person set on the new folder by hand are kept."""
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    for root in (src, tgt):
        _mk_extract(root, {}, images={"video/a.mp4": b"A", "video/b.mp4": b"B"})
        _write_manifest(root, [("a.mp4", _BANK % "pro" + "1.asset"),
                               ("b.mp4", _BANK % "pro" + "2.asset")])
    staged_changes.save(src, {"video_variants": {"video/a.mp4": [r"C:\m\a2.mp4"],
                                                 "video/b.mp4": [r"C:\m\b2.mp4"]}})
    mod_transfer.apply_transfer(src, tgt, mod_transfer.plan_transfer(src, tgt))
    # by hand on the new folder: b's list changed
    side = staged_changes.load(tgt)
    side["video_variants"]["video/b.mp4"] = [r"C:\m\mine.mp4"]
    staged_changes.save(tgt, side)
    # the old project drops a's random clips and is transferred again
    staged_changes.save(src, {"video_variants": {"video/b.mp4": [r"C:\m\b2.mp4"]}})
    res = mod_transfer.apply_transfer(src, tgt, mod_transfer.plan_transfer(src, tgt))
    assert res["superseded"] == 1
    assert staged_changes.load(tgt)["video_variants"] == {"video/b.mp4": [r"C:\m\b2.mp4"]}


def test_a_built_cards_random_clips_come_back_from_its_extract(tmp_path):
    """The baked-mods route: a card built with random clips carries each one in the video bank as
    <slot name>__PadVar<k>, so its extract has them as videos of their own. They go back to their
    slot, in order, and on to the target like any other mod."""
    mod, stk, tgt = (str(tmp_path / n) for n in ("built", "stock", "new"))
    _mk_extract(mod, {}, images={
        "video/EndOfBallBonus.mov": b"BONUS-CLIP",
        "video/EndOfBallBonus__PadVar3.mov": b"MY-TAKE-3",
        "video/EndOfBallBonus__PadVar2.mov": b"MY-TAKE-2",
        "video/Lonely__PadVar2.mov": b"NO-SLOT"})
    _mk_extract(stk, {}, images={"video/EndOfBallBonus.mov": b"BONUS-CLIP"})
    _mk_extract(tgt, {}, images={"video/EndOfBallBonus_2.mov": b"BONUS-CLIP"})
    _write_manifest(mod, [("EndOfBallBonus.mov", _BANK % "pro" + "55.asset"),
                          ("EndOfBallBonus__PadVar2.mov", _BANK % "pro" + "598.asset"),
                          ("EndOfBallBonus__PadVar3.mov", _BANK % "pro" + "599.asset")])
    _write_manifest(stk, [("EndOfBallBonus.mov", _BANK % "pro" + "55.asset")])
    _write_manifest(tgt, [("EndOfBallBonus_2.mov", _BANK % "le" + "55.asset")])

    diff = mod_transfer.diff_baked_mods(mod, stk)
    takes = [os.path.abspath(os.path.join(mod, "video", n)) for n in
             ("EndOfBallBonus__PadVar2.mov", "EndOfBallBonus__PadVar3.mov")]
    assert diff["saved"]["video_variants"] == {"video/EndOfBallBonus.mov": takes}
    assert diff["saved"]["video"] == {}                  # the slot's own clip is stock

    plan = mod_transfer.plan_transfer(stk, tgt, saved=diff["saved"])
    mod_transfer.apply_transfer(stk, tgt, plan, src_saved=diff["saved"], origin=mod)
    assert staged_changes.load(tgt)["video_variants"] == {"video/EndOfBallBonus_2.mov": takes}


def test_the_no_baseline_route_carries_a_built_cards_random_clips(tmp_path):
    mod, tgt = str(tmp_path / "built"), str(tmp_path / "new")
    _mk_extract(mod, {}, images={"video/Bonus.mov": b"BONUS",
                                 "video/Bonus__PadVar2.mov": b"MY-TAKE"})
    _mk_extract(tgt, {}, images={"video/Bonus_2.mov": b"BONUS"})
    _write_manifest(mod, [("Bonus.mov", _BANK % "pro" + "55.asset"),
                          ("Bonus__PadVar2.mov", _BANK % "pro" + "598.asset")])
    _write_manifest(tgt, [("Bonus_2.mov", _BANK % "pro" + "55.asset")])

    plan = mod_transfer.plan_direct_diff(mod, tgt)
    assert plan["video_variants"]["matched"] == [
        {"rel": "video/Bonus_2.mov", "src_rel": "video/Bonus.mov",
         "repl": [os.path.abspath(os.path.join(mod, "video", "Bonus__PadVar2.mov"))]}]
    # the random clip is not counted as a clip the new version lacks
    assert plan["notes"]["video_old_only"] == 0
    assert plan["totals"]["transfer"] == 1
    mod_transfer.apply_transfer(mod, tgt, plan, src_saved={})
    assert list(staged_changes.load(tgt)["video_variants"]) == ["video/Bonus_2.mov"]


def test_the_confirm_dialog_counts_random_clips():
    from pinball_decryptor.app import App
    plan = {"audio": {"matched": [], "remapped": [], "flagged": [], "dropped": []},
            "video": {"matched": [], "dropped": []},
            "video_variants": {"matched": [{"rel": "video/a.mp4", "repl": ["x"]}],
                               "dropped": [{"rel": "video/b.mp4", "repl": ["y"]}]},
            "image": {"matched": [], "dropped": []},
            "text": {"matched": [], "dropped": []},
            "totals": {"transfer": 1, "flagged": 0, "dropped": 1}}
    assert "Random clips:  1 slot(s) matched, 1 dropped" in App._format_transfer_summary(plan)
    plan["video_variants"] = {"matched": [], "dropped": []}
    assert "Random clips" not in App._format_transfer_summary(plan)


# ---- PAD-2395: several slots holding one stock clip, each with a mod of its own ----
_S1 = "/kk/assets/lcd/auto_loaded/3270fd/scene.assets/"
_S2 = "/kk/assets/lcd/auto_loaded/60ed7e/scene.assets/"


def _clips(root, rows):
    """An extract whose videos are *rows*: ``[(name, card path, bytes), ...]``."""
    _mk_extract(root, {}, images={"video/" + n: data for n, _c, data in rows})
    _write_manifest(root, [(n, c) for n, c, _d in rows])


def _moved(plan, kind="video"):
    return {e["src_rel"]: e.get("rel") or e["tgt_rel"]
            for part in ("matched", "remapped") for e in plan[kind].get(part, ())}


def _twin_plan(tmp_path, old, new, modded, **more):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _clips(src, old)
    _clips(tgt, new)
    staged_changes.save(src, dict({"video": {"video/" + n: "C:/m/" + n for n in modded}}, **more))
    plan = mod_transfer.plan_transfer(src, tgt)
    return src, tgt, plan


def _applied(src, tgt, plan):
    res = mod_transfer.apply_transfer(src, tgt, plan)
    return res, staged_changes.load(tgt)


def test_twin_clips_of_a_renumbered_group_pair_one_to_one(tmp_path):
    # King Kong 1.00 to 1.03: list 780 became 794, the other scene stayed. Slots 2 and 10 catch text order.
    old = [("a.mov", _S1 + "780.asset/2.asset", b"ONE"), ("b.mov", _S1 + "780.asset/10.asset", b"ONE"),
           ("c.mov", _S2 + "2.asset/18.asset", b"ONE")]
    new = [("p.mov", _S1 + "794.asset/2.asset", b"ONE"), ("q.mov", _S1 + "794.asset/10.asset", b"ONE"),
           ("b.mov", _S2 + "2.asset/18.asset", b"ONE")]
    src, tgt, plan = _twin_plan(tmp_path, old, new, ["a.mov", "b.mov", "c.mov"])
    assert _moved(plan) == {"video/a.mov": "video/p.mov", "video/b.mov": "video/q.mov",
                            "video/c.mov": "video/b.mov"}
    res, saved = _applied(src, tgt, plan)
    assert res["video"] == len(saved["video"]) == plan["totals"]["transfer"] == 3
    assert saved["video"]["video/q.mov"] == "C:/m/b.mov"


def test_a_lone_modded_twin_keeps_its_own_place(tmp_path):
    old = [("a.mov", _S1 + "780.asset/0.asset", b"ONE"), ("b.mov", _S1 + "780.asset/1.asset", b"ONE")]
    new = [("x.mov", _S1 + "794.asset/0.asset", b"ONE"), ("y.mov", _S1 + "794.asset/1.asset", b"ONE")]
    _s, _t, plan = _twin_plan(tmp_path, old, new, ["b.mov"])
    assert _moved(plan) == {"video/b.mov": "video/y.mov"}


def test_neighbour_twins_dont_cross_when_their_list_shifts(tmp_path):
    old = [("a.mov", _S1 + "7.asset/1.asset", b"ONE"), ("b.mov", _S1 + "7.asset/2.asset", b"ONE")]
    new = [("n.mov", _S1 + "7.asset/1.asset", b"NEW"), ("x.mov", _S1 + "7.asset/2.asset", b"ONE"),
           ("y.mov", _S1 + "7.asset/3.asset", b"ONE")]
    _s, _t, plan = _twin_plan(tmp_path, old, new, ["a.mov", "b.mov"])
    assert _moved(plan) == {"video/a.mov": "video/x.mov", "video/b.mov": "video/y.mov"}


def test_twins_without_a_manifest_pair_by_name_then_order(tmp_path):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {}, images={"video/a.mov": b"ONE", "video/b.mov": b"ONE", "video/c.mov": b"ONE"})
    _mk_extract(tgt, {}, images={"video/b.mov": b"ONE", "video/x.mov": b"ONE", "video/y.mov": b"ONE"})
    staged_changes.save(src, {"video": {"video/%s.mov" % n: n for n in "abc"}})
    assert _moved(mod_transfer.plan_transfer(src, tgt)) == {
        "video/a.mov": "video/x.mov", "video/b.mov": "video/b.mov", "video/c.mov": "video/y.mov"}


def test_twins_with_too_few_places_are_reported_not_lost(tmp_path):
    old = [("a.mov", _S1 + "7.asset/1.asset", b"ONE"), ("b.mov", _S1 + "7.asset/2.asset", b"ONE")]
    src, tgt, plan = _twin_plan(tmp_path, old, [("x.mov", _S1 + "7.asset/2.asset", b"ONE")],
                                ["a.mov", "b.mov"])
    assert _moved(plan) == {"video/b.mov": "video/x.mov"}            # the one in the same place
    gone, = plan["video"]["dropped"]
    assert (gone["rel"], gone["taken_by"]) == ("video/a.mov", "video/b.mov")
    assert plan["totals"] == {"transfer": 1, "flagged": 0, "dropped": 1}
    res, saved = _applied(src, tgt, plan)
    assert res["video"] == len(saved["video"]) == 1
    lines = [t for lvl, t in mod_transfer.plan_detail_lines(plan) if lvl == "error"]
    assert "1 video replacement(s) can NOT be carried — another of your replacements" in lines[0]
    assert "video/a.mov  (its place went to video/b.mov)" in lines[1]
    assert not any("has no matching clip" in t for t in lines)


def test_a_mod_outranks_an_unmodded_twin_for_the_last_place(tmp_path):
    old = [("a.mov", _S1 + "7.asset/1.asset", b"ONE"), ("b.mov", _S1 + "7.asset/2.asset", b"ONE")]
    _s, _t, plan = _twin_plan(tmp_path, old, [("x.mov", _S1 + "7.asset/2.asset", b"ONE")], ["a.mov"])
    assert _moved(plan) == {"video/a.mov": "video/x.mov"}


def test_a_changed_clip_doesnt_take_the_place_of_a_paired_one(tmp_path):
    # b is re-made in the new version, and the place it had now holds a's clip
    old = [("a.mov", _S1 + "7.asset/1.asset", b"ONE"), ("b.mov", _S1 + "7.asset/2.asset", b"TWO")]
    new = [("x.mov", _S1 + "7.asset/2.asset", b"ONE")]
    _s, _t, plan = _twin_plan(tmp_path, old, new, ["b.mov", "a.mov"])
    assert _moved(plan) == {"video/a.mov": "video/x.mov"}
    assert plan["video"]["dropped"][0]["taken_by"] == "video/a.mov"


def test_random_clips_stay_with_their_twins_replacement(tmp_path):
    old = [("a.mov", _S1 + "780.asset/0.asset", b"ONE"), ("b.mov", _S1 + "780.asset/1.asset", b"ONE")]
    new = [("x.mov", _S1 + "794.asset/0.asset", b"ONE")]
    # one place for two: a's replacement and a's random clips go together, b's random clips are reported
    _s, _t, plan = _twin_plan(tmp_path, old, new, ["a.mov"],
                              video_variants={"video/b.mov": ["C:/r/1.mov"], "video/a.mov": ["C:/r/2.mov"]})
    assert _moved(plan) == _moved(plan, "video_variants") == {"video/a.mov": "video/x.mov"}
    assert [e["rel"] for e in plan["video_variants"]["dropped"]] == ["video/b.mov"]


def test_a_modes_own_copy_is_no_twin(tmp_path):
    old = [("a.mov", _S1 + "780.asset/0.asset", b"ONE"), ("b.mov", _S1 + "780.asset/1.asset", b"ONE")]
    new = [("x.mov", _S1 + "794.asset/0.asset", b"ONE"), ("y.mov", _S1 + "794.asset/1.asset", b"ONE")]
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _clips(src, old)
    _clips(tgt, new)
    os.remove(os.path.join(tgt, "video", "manifest.txt"))
    with open(os.path.join(tgt, "video", "own__m.mov"), "wb") as f:
        f.write(b"ONE")
    rec = {"name": "own__m", "clip": "x", "mode": "m", "rel": "video/own__m.mov", "of": "video/x.mov",
           "state": "own"}
    staged_changes.save(tgt, {"own_clips": [rec]})
    staged_changes.save(src, {"video": {"video/a.mov": "A", "video/b.mov": "B"}})
    assert _moved(mod_transfer.plan_transfer(src, tgt)) == {"video/a.mov": "video/x.mov",
                                                            "video/b.mov": "video/y.mov"}


def test_twin_sounds_pair_one_to_one(tmp_path):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {"audio/idx0002.wav": b"S", "audio/idx0010.wav": b"S", "audio/idx0030.wav": b"S"})
    _mk_extract(tgt, {"audio/idx0010.wav": b"S", "audio/idx0044.wav": b"S", "audio/idx0101.wav": b"S"})
    staged_changes.save(src, {"audio": {"audio/idx0002.wav": "A", "audio/idx0010.wav": "B",
                                        "audio/idx0030.wav": "C"}})
    plan = mod_transfer.plan_transfer(src, tgt)
    assert _moved(plan, "audio") == {"audio/idx0002.wav": "audio/idx0044.wav",
                                     "audio/idx0010.wav": "audio/idx0010.wav",
                                     "audio/idx0030.wav": "audio/idx0101.wav"}
    res, saved = _applied(src, tgt, plan)
    assert res["audio"] == len(saved["audio"]) == 3


def test_twin_sounds_follow_the_games_requests(tmp_path):
    # the numbers of twins say nothing across versions; the request that plays each one does
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {"audio/idx0001.wav": b"S", "audio/idx0002.wav": b"S", "audio/idx0003.wav": b"T"})
    _mk_extract(tgt, {"audio/idx0001.wav": b"T", "audio/idx0002.wav": b"S", "audio/idx0003.wav": b"S"})
    for root, idx in ((src, (1, 2, 3)), (tgt, (3, 2, 1))):
        with open(os.path.join(root, mod_transfer.REQUESTS_TSV), "w", encoding="utf-8") as f:
            f.write("".join("%d\t%d\t\t\n" % (100 + n, i) for n, i in enumerate(idx)))
    assert mod_transfer.request_sound_pairs(src, tgt) == {1: 3, 2: 2, 3: 1}
    staged_changes.save(src, {"audio": {"audio/idx0001.wav": "A"}})
    assert _moved(mod_transfer.plan_transfer(src, tgt), "audio") == {"audio/idx0001.wav": "audio/idx0003.wav"}


def test_a_changed_sound_isnt_flagged_onto_a_taken_slot(tmp_path):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {"audio/idx0001.wav": b"GONE", "audio/idx0002.wav": b"S"})
    _mk_extract(tgt, {"audio/idx0001.wav": b"S"})
    staged_changes.save(src, {"audio": {"audio/idx0001.wav": "A", "audio/idx0002.wav": "B"}})
    plan = mod_transfer.plan_transfer(src, tgt)
    assert _moved(plan, "audio") == {"audio/idx0002.wav": "audio/idx0001.wav"}
    assert not plan["audio"]["flagged"]
    assert plan["audio"]["dropped"][0]["taken_by"] == "audio/idx0002.wav"
    res = mod_transfer.apply_transfer(src, tgt, plan, include_flagged=True)
    assert res["audio"] == 1 and staged_changes.load(tgt)["audio"] == {"audio/idx0001.wav": "B"}


def test_a_sounds_mode_files_and_settings_share_its_place(tmp_path):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _mk_extract(src, {"audio/idx0001.wav": b"S", "audio/idx0002.wav": b"S"})
    _mk_extract(tgt, {"audio/idx0009.wav": b"S"})
    # idx0001 only has a loudness: the replacement on its twin goes first
    staged_changes.save(src, {"audio": {"audio/idx0002.wav": "B"}, "audio_levels": {"audio/idx0001.wav": 3.0}})
    plan = mod_transfer.plan_transfer(src, tgt)
    assert _moved(plan, "audio") == {"audio/idx0002.wav": "audio/idx0009.wav"}
    assert plan["sound_settings"]["matched"] == []


def test_two_images_that_became_one_file_are_reported(tmp_path):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    st = "images/scene_textures/"
    _mk_extract(src, {}, images={st + "a.png": b"A", st + "b.png": b"B"})
    _mk_extract(tgt, {}, images={st + "z.png": b"B"})
    _write_radium_manifest(src, [("scene_textures/a.png", "/r/one.radium"),
                                 ("scene_textures/b.png", "/r/one.radium")])
    _write_radium_manifest(tgt, [("scene_textures/z.png", "/r/one.radium"),
                                 ("scene_textures/z.png", "/r/one.radium")])
    staged_changes.save(src, {"image": {st + "a.png": "A", st + "b.png": "B"}})
    plan = mod_transfer.plan_transfer(src, tgt)
    assert [(e["rel"], e["repl"], e["content_changed"]) for e in plan["image"]["matched"]] == [
        (st + "z.png", "B", False)]
    assert plan["image"]["dropped"][0]["taken_by"] == st + "b.png"
    res, saved = _applied(src, tgt, plan)
    assert res["image"] == len(saved["image"]) == 1


def test_files_saved_over_in_the_project_are_carried_or_said(tmp_path):
    """PAD-2553: a build includes a sound or a picture saved over in the project folder itself, with no pick for it."""
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    sounds = {"audio/idx0001.wav": b"one" * 40, "audio/idx0002.wav": b"second" * 40}
    _mk_extract(src, sounds, {"images/g/logo.png": b"logo", "images/g/gone.png": b"gone", "images/g/same.png": b"same"})
    _mk_extract(tgt, {"audio/idx0001.wav": b"new one" * 40, "audio/idx0002.wav": b"one" * 40, "audio/idx0003.wav": b"second" * 40},
                {"images/g/logo.png": b"logo", "images/g/same.png": b"same"})
    for d in (src, tgt):
        checksums.generate_checksums(d)
    mine = {"audio/idx0002.wav": b"mine!" * 50, "images/g/logo.png": b"my logo", "images/g/gone.png": b"my gone"}
    for rel, data in mine.items():
        _wav(os.path.join(src, rel.replace("/", os.sep)), data)
    said = []
    plan = mod_transfer.plan_transfer(src, tgt, log_cb=lambda t, *_a: said.append(t))
    assert [(e["src_rel"], e["tgt_rel"]) for e in plan["audio"]["matched"] + plan["audio"]["remapped"]] == [
        ("audio/idx0002.wav", "audio/idx0003.wav")]
    assert [e["rel"] for e in plan["image"]["matched"]] == ["images/g/logo.png"]
    assert [e["rel"] for e in plan["image"]["dropped"]] == ["images/g/gone.png"]
    assert any(t.startswith("3 file(s) were changed in the project folder itself") for t in said)
    mod_transfer.apply_transfer(src, tgt, plan)
    got = staged_changes.load(tgt)
    with open(got["image"]["images/g/logo.png"], "rb") as f:
        assert f.read() == mine["images/g/logo.png"]
    assert os.path.samefile(got["audio"]["audio/idx0003.wav"], os.path.join(src, "audio", "idx0002.wav"))
