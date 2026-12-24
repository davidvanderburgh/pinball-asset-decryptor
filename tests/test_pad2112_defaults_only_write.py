"""PAD-2112: a Write with only the Defaults tab's changes staged (a reporter wanted the topper treated as installed,
plus Free Play and a few volumes) failed with "Nothing to write", and the Write tab's change scan said 0 changes.
The app bakes those changes into the card after the build, so the build itself must go on with nothing else.
Proven end to end on Venom LE 1.07 (the reporter's card): the build is made, the topper unlock and the settings land."""
from types import SimpleNamespace

from pinball_decryptor.core import staged_changes
from pinball_decryptor.plugins.stern import engine
from pinball_decryptor.plugins.stern import pipeline as P
from pinball_decryptor.plugins.stern import spike3_write as S3
from pinball_decryptor.webui import write_scan
from pinball_decryptor.webui.tabs import defaults as D

STERN = SimpleNamespace(key="stern", capabilities=SimpleNamespace(settings_editor=True))


def test_the_keys_match_the_defaults_tab():
    keys = {k: on for k, on, _w in staged_changes.DEFAULTS_STAGED}
    assert keys[D.COIN_KEY] == D.COIN_FITTED
    assert keys[D.WIZARD_KEY] == D.WIZARD_ON
    assert keys[D.TOPPER_KEY] == D.TOPPER_ON


def test_defaults_staged_names_each_change(tmp_path):
    project = str(tmp_path)
    assert staged_changes.defaults_staged(project) == []
    assert staged_changes.defaults_staged("") == []
    staged_changes.save(project, {"settings": {"AD_FREE_PLAY": 1, "AD_KNOCKER_VOLUME": 0}, "topper": "unlocked"})
    assert staged_changes.defaults_staged(project) == [("default settings", 2), ("topper treated as installed", 1)]
    # an off value or an empty record is nothing staged
    assert staged_changes.defaults_staged(None, {"topper": "", "coin_door": "no", "settings": {}}) == []
    assert staged_changes.defaults_staged(None, {"menu_expose_through": "AD_X", "final_wizard": "plays_on"}) == [
        ("more operator menu settings shown", 1), ("final wizard plays on", 1)]


def test_the_write_tab_lists_them(tmp_path):
    project = str(tmp_path)
    assert write_scan.defaults_rows(STERN, project) == []
    staged_changes.save(project, {"settings": {"AD_FREE_PLAY": 1}, "topper": "unlocked"})
    rows = write_scan.defaults_rows(STERN, project)
    assert [r[0] for r in rows] == ["Defaults: default settings (1)", "Defaults: topper treated as installed"]
    assert {r[2] for r in rows} == {write_scan.PENDING_DEFAULTS}
    without = SimpleNamespace(key="x", capabilities=SimpleNamespace(settings_editor=False))
    assert write_scan.defaults_rows(without, project) == []
    assert write_scan.defaults_rows(None, project) == []


def test_an_empty_build_for_defaults_says_so():
    said = []

    def empty(*a, **k):
        raise engine._NothingToWrite("nothing")

    real = engine._compute_patches
    engine._compute_patches = empty
    try:
        writes, counts, *_rest = engine._compute_patches_or_restore(
            False, lambda m, lv="info": said.append(m), allow_empty="defaults")
    finally:
        engine._compute_patches = real
    assert writes == [] and tuple(counts) == (0, 0, 0, 0)
    assert said == ["No game files to change: building the card as it is, then setting its defaults."]


def _pipeline(tmp_path, monkeypatch, staged):
    source = tmp_path / "source.raw"
    source.write_bytes(b"original")
    out = tmp_path / "out.raw"
    project = tmp_path / "project"
    project.mkdir()
    if staged:
        staged_changes.save(str(project), staged)
    seen, events = {}, []
    monkeypatch.setattr(P, "detect_game", lambda *a: "spike2")
    monkeypatch.setattr(P, "_require_engine", lambda: None)
    monkeypatch.setattr(P, "_log_multi_image", lambda *a: None)
    monkeypatch.setattr(P, "_note_build_lineage", lambda *a: None)
    monkeypatch.setattr(P, "_guard_updater_on", lambda *a: "", raising=False)

    def write(*a, **kw):
        seen.update(kw)
        if not kw.get("allow_empty"):
            raise engine.NothingToWrite("Nothing to write")
        out.write_bytes(b"built")
        return (0, 0, 0, 0), "", ""

    monkeypatch.setattr(P, "engine", SimpleNamespace(write_image=write, read_build_manifest=lambda *a: {},
                                                     CardSizeError=RuntimeError, NothingToWrite=engine.NothingToWrite))
    pipe = P.SternWritePipeline(str(source), str(project), str(out), lambda *a, **k: None, lambda *a: None,
                                lambda *a: None, lambda ok, msg: events.append((ok, msg)))
    return pipe, seen, events


def test_the_write_builds_for_the_topper_alone(tmp_path, monkeypatch):
    pipe, seen, events = _pipeline(tmp_path, monkeypatch, {"topper": "unlocked"})
    pipe.run()
    assert seen["allow_empty"] == "defaults"
    ok, msg = events[-1]
    assert ok, msg
    assert msg.startswith("Wrote the card as it was to ")
    assert "The settings staged on the Defaults tab go in next." in msg


def test_nothing_staged_is_still_nothing_to_write(tmp_path, monkeypatch):
    pipe, seen, events = _pipeline(tmp_path, monkeypatch, None)
    pipe.run()
    assert "allow_empty" not in seen
    assert events[-1][0] is False


def test_spike3_sees_the_same_defaults(tmp_path):
    project = str(tmp_path)
    assert S3._defaults_staged(project) is False
    staged_changes.save(project, {"settings": {"AD_FREE_PLAY": 1}})
    assert S3._defaults_staged(project) is True and P._defaults_staged(project) is True
