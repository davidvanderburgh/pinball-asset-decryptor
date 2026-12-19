"""PAD-2209: an update carries a mode's own clips (made again from the new
version's clip), can make the new project without building it, and plans
music-mode sounds the same on a fresh and a reused target."""

import os

from pinball_decryptor.core import (game_update, mod_port, mod_transfer,
                                    project_carry, staged_changes)


def _put(root, rel, data):
    p = os.path.join(root, rel.replace("/", os.sep))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)


def _manifest(root, rows):
    d = os.path.join(root, "video")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "manifest.txt"), "w", encoding="utf-8") as f:
        f.write("# output\tcard path\tbytes\n")
        for out, card in rows:
            f.write("%s\t%s\t0\n" % (out, card))


def _own(clip, mode, of, name=None):
    name = name or "%s_%s" % (clip, mode)
    return {"name": name, "clip": clip, "mode": mode, "state": "own",
            "rel": "video/%s.mp4" % name, "of": of}


def _old_and_new(tmp_path, new_name="battle"):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _put(src, "video/battle.mp4", b"STOCK-BATTLE")
    _put(src, "video/battle_kaiju.mp4", b"STOCK-BATTLE")     # the own copy
    _put(tgt, "video/%s.mp4" % new_name, b"STOCK-BATTLE")
    _manifest(src, [("battle.mp4", "/videos/battle.mp4")])
    _manifest(tgt, [("%s.mp4" % new_name, "/videos/battle.mp4")])
    return src, tgt


def test_own_clip_is_made_again_on_the_new_version(tmp_path):
    src, tgt = _old_and_new(tmp_path)
    staged_changes.save(src, {
        "own_clips": [_own("battle", "kaiju", "video/battle.mp4")],
        "video": {"video/battle_kaiju.mp4": r"C:\m\kaiju.mp4",
                  "video/battle.mp4": r"C:\m\shared.mp4"}})

    plan = mod_transfer.plan_transfer(src, tgt)
    assert [m["rec"]["rel"] for m in plan["own_clips"]["matched"]] == ["video/battle_kaiju.mp4"]
    assert not plan["own_clips"]["dropped"]
    # the copy is not also planned as a plain video (it has no stock twin on the new version)
    assert [e["rel"] for e in plan["video"]["matched"]] == ["video/battle.mp4"]
    assert not plan["video"]["dropped"]
    assert not any(f.endswith("battle_kaiju.mp4") for f in plan.get("files") or ())

    res = mod_transfer.apply_transfer(src, tgt, plan)
    assert res["own_clips"] == 1
    with open(os.path.join(tgt, "video", "battle_kaiju.mp4"), "rb") as f:
        assert f.read() == b"STOCK-BATTLE"      # copied from the NEW version's clip
    saved = staged_changes.load(tgt)
    assert saved["own_clips"] == [_own("battle", "kaiju", "video/battle.mp4")]
    assert saved["video"]["video/battle_kaiju.mp4"] == r"C:\m\kaiju.mp4"
    assert saved["video"]["video/battle.mp4"] == r"C:\m\shared.mp4"
    assert "1 clip of a mode's own" in game_update.carry_report(
        plan, mod_transfer.plan_detail_lines(plan))["carried"]

    # applied twice (a reused target): still one record, one assignment
    plan2 = mod_transfer.plan_transfer(src, tgt)
    mod_transfer.apply_transfer(src, tgt, plan2)
    assert len(staged_changes.load(tgt)["own_clips"]) == 1


def test_own_clip_follows_a_renamed_clip(tmp_path):
    src, tgt = _old_and_new(tmp_path, new_name="battle_2")
    staged_changes.save(src, {
        "own_clips": [_own("battle", "kaiju", "video/battle.mp4")],
        "video": {"video/battle_kaiju.mp4": r"C:\m\kaiju.mp4"}})
    plan = mod_transfer.plan_transfer(src, tgt)
    rec = plan["own_clips"]["matched"][0]["rec"]
    assert (rec["clip"], rec["of"], rec["rel"]) == (
        "battle_2", "video/battle_2.mp4", "video/battle_2_kaiju.mp4")
    mod_transfer.apply_transfer(src, tgt, plan)
    assert os.path.isfile(os.path.join(tgt, "video", "battle_2_kaiju.mp4"))
    assert staged_changes.load(tgt)["video"]["video/battle_2_kaiju.mp4"] == r"C:\m\kaiju.mp4"


def test_own_clip_whose_clip_is_gone_is_named(tmp_path):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _put(src, "video/battle.mp4", b"STOCK-BATTLE")
    _put(src, "video/battle_kaiju.mp4", b"STOCK-BATTLE")
    _put(tgt, "video/other.mp4", b"SOMETHING-ELSE")
    _manifest(src, [("battle.mp4", "/videos/battle.mp4")])
    _manifest(tgt, [("other.mp4", "/videos/other.mp4")])
    staged_changes.save(src, {
        "own_clips": [_own("battle", "kaiju", "video/battle.mp4")],
        "video": {"video/battle_kaiju.mp4": r"C:\m\kaiju.mp4"}})
    plan = mod_transfer.plan_transfer(src, tgt)
    assert not plan["own_clips"]["matched"]
    assert [d["rel"] for d in plan["own_clips"]["dropped"]] == ["video/battle_kaiju.mp4"]
    errs = [t for lvl, t in mod_transfer.plan_detail_lines(plan) if lvl == "error"]
    assert any("of a mode's own" in t for t in errs)
    mod_transfer.apply_transfer(src, tgt, plan)
    assert not os.path.exists(os.path.join(tgt, "video", "battle_kaiju.mp4"))
    assert not staged_changes.load(tgt).get("own_clips")


def test_project_carry_leaves_own_clips_to_the_transfer():
    assert "own_clips" in project_carry.TRANSFER_KEYS


def _job(tmp_path, build):
    ws = str(tmp_path / "ws")
    os.makedirs(ws)
    open(os.path.join(ws, mod_port.CHECKSUMS_FILE), "w").close()
    return {"raw": str(tmp_path / "new.raw"), "workspace": ws,
            "output": str(tmp_path / "out.raw"), "build": build}


def test_run_ports_can_make_the_project_without_building(tmp_path):
    calls = []
    job = _job(tmp_path, build=False)
    logs = []
    res = mod_port.run_ports(
        [job], lambda r, w: calls.append("extract"), lambda w: calls.append("transfer") or "3 carried",
        lambda w: calls.append("stage"), lambda r, w, o: calls.append("write"),
        lambda t, lvl="info": logs.append(t), lambda: False)
    assert calls == ["transfer"]
    assert [(s, d) for _j, s, d in res] == [("ok", "3 carried")]
    assert any("Write tab" in t for t in logs)
    text = mod_port.summarize(res)
    assert "not built yet" in text and job["workspace"] in text and job["output"] not in text


def test_run_ports_builds_by_default(tmp_path):
    calls = []
    job = _job(tmp_path, build=True)
    del job["build"]
    mod_port.run_ports(
        [job], lambda r, w: None, lambda w: calls.append("transfer"),
        lambda w: calls.append("stage"), lambda r, w, o: calls.append("write"),
        lambda t, lvl="info": None, lambda: False)
    assert calls == ["transfer", "stage", "write"]


def test_question_says_what_yes_does_when_only_the_project_is_made():
    left = {"carried": ["2 sounds"], "left_out": ["a sound"], "modes": "", "clean": False,
            "new_label": "1.17"}
    clean = dict(left, left_out=[], clean=True)
    assert "Yes builds the update" in game_update.question(left)[1]
    assert "Yes makes the project without these" in game_update.question(left, build=False)[1]
    assert "Build the update now?" in game_update.question(clean)[1]
    assert "Make the new project now?" in game_update.question(clean, build=False)[1]


def test_a_dropped_text_edit_is_named_once():
    plan = {"text": {"matched": [], "dropped": [{"original": "D ANGUIRIS VS GHIDORAH AND GIGAN COMPLETED",
                                                  "replacement": "x"}]}}
    rep = game_update.carry_report(plan, mod_transfer.plan_detail_lines(plan))
    assert sum("text edit" in t.lower() for t in rep["left_out"]) == 1


# ---------------------------------------------------------------------------------------------- music mode sounds
def _wav(tag, n=4000):
    """A WAV-shaped file of *n* bytes whose content is *tag*'s (head and tail both differ per tag)."""
    body = (tag.encode() * (n // len(tag) + 1))[:n - 8]
    return b"RIFF" + body + tag.encode()[:4].ljust(4, b"_")


def _modes(slot_rel, mode_file):
    return {staged_changes.SOUND_MODES_KEY: {"names": ["Std", "Orch"],
                                             "slots": {slot_rel: {"Orch": mode_file}}}}


def _reporters_story(tmp_path):
    """The old project's music slot sits under a name its baseline lost (renamed by an older app), with
    bytes no sound of the new version has (an older decode); the new version renumbered its sounds."""
    from pinball_decryptor.core import checksums
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _put(src, "audio/idx0165.wav", _wav("old-decode-roar"))
    _put(src, "audio/idx0002.wav", _wav("other"))
    checksums.generate_checksums(src)
    os.replace(os.path.join(src, "audio", "idx0165.wav"),
               os.path.join(src, "audio", "idx0165 - Roar.wav"))       # the baseline still says idx0165.wav
    _put(src, "Music mode files/roar_orch.wav", _wav("orchestral roar"))
    staged_changes.save(src, _modes("audio/idx0165 - Roar.wav",
                                    os.path.join(src, "Music mode files", "roar_orch.wav")))
    _put(tgt, "audio/idx0165 - SE GZ VO GAMERESTART.wav", _wav("a different callout"))
    _put(tgt, "audio/idx0569.wav", _wav("new-decode-roar"))
    checksums.generate_checksums(tgt)
    return src, tgt


def _modes_plan(plan):
    sm = plan["sound_modes"]
    return {k: sorted((e["src_rel"], e.get("tgt_rel")) for e in sm[k])
            for k in ("matched", "remapped", "flagged", "dropped")}


def test_music_slot_plans_the_same_on_a_fresh_and_a_reused_target(tmp_path):
    src, tgt = _reporters_story(tmp_path)
    first = mod_transfer.plan_transfer(src, tgt)
    # the new version has that slot under another name: the index holds another sound (flagged), not "gone"
    assert _modes_plan(first)["flagged"] == [("audio/idx0165 - Roar.wav",
                                              "audio/idx0165 - SE GZ VO GAMERESTART.wav")]
    assert not _modes_plan(first)["dropped"]
    # the old version's slot file is not carried into the new folder as a file of the project's own
    assert not [r for r, _size in first.get("files") or () if r.startswith("audio/")]
    mod_transfer.apply_transfer(src, tgt, first, include_flagged=True)
    assert not os.path.exists(os.path.join(tgt, "audio", "idx0165 - Roar.wav"))
    # carried anyway, the files go on the new version's own file for that slot
    slots = staged_changes.sound_modes_of(staged_changes.load(tgt))["slots"]
    assert list(slots) == ["audio/idx0165 - SE GZ VO GAMERESTART.wav"]

    second = mod_transfer.plan_transfer(src, tgt)
    assert _modes_plan(second) == _modes_plan(first)


def test_a_copy_an_older_update_left_in_the_new_audio_folder_is_no_new_sound(tmp_path):
    src, tgt = _reporters_story(tmp_path)
    fresh = _modes_plan(mod_transfer.plan_transfer(src, tgt))
    # what the older app's first run left behind: the old slot file, copied in beside the new version's own
    _put(tgt, "audio/idx0165 - Roar.wav", _wav("old-decode-roar"))
    assert _modes_plan(mod_transfer.plan_transfer(src, tgt)) == fresh


def test_a_sound_named_in_one_extract_only_is_the_same_slot(tmp_path):
    from pinball_decryptor.core import checksums
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _put(src, "audio/idx0007 - Fighter advance.wav", _wav("fighter"))
    _put(tgt, "audio/idx0007.wav", _wav("fighter"))
    _put(tgt, "audio/idx0008.wav", _wav("fighter"))        # the same sound twice: the slot's own name wins
    checksums.generate_checksums(src)
    checksums.generate_checksums(tgt)
    staged_changes.save(src, _modes("audio/idx0007 - Fighter advance.wav", r"C:\m\f.wav"))
    got = _modes_plan(mod_transfer.plan_transfer(src, tgt))
    assert got["matched"] == [("audio/idx0007 - Fighter advance.wav", "audio/idx0007.wav")]
    assert not got["flagged"] and not got["dropped"] and not got["remapped"]
