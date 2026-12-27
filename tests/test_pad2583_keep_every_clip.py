"""PR #115 review (PAD-2583): "Keep original size" for every clip goes everywhere a clip's own tick goes - the tab's
settings file, a merge of two projects, a pack, a Reset - and a Write really puts the clips on that way."""
import os

from pinball_decryptor.core import project_pack as PK, staged_changes, tab_settings as TS, video_sizes as core
from pinball_decryptor.core.video import detect_video_info
from tests.test_compare_projects import make  # noqa: F401
from tests.test_project_pack import _pack
from tests.test_project_parts import _cmp, _file, _merge, _rows, _set, pair  # noqa: F401
from tests.test_video_keep_original_size import INTRO, project  # noqa: F401
from tests.webui_harness import web_app

ONE = "video/one.mp4"


def test_a_settings_file_brings_it(tmp_path):
    out = str(tmp_path / "s.json")
    assert TS.export_media({core.KEEP_KEY: {core.KEEP_ALL: True, ONE: False}}, "video", out) == 1    # it is no slot
    res = TS.merge_media({}, TS.read(out, "video"), "video", {"video/two.mp4"})
    assert res.data[core.KEEP_KEY] == {core.KEEP_ALL: True}
    assert res.whole and res.missing == {ONE} and not res.slots


def test_a_clip_from_another_project_keeps_its_own_answer(pair, tmp_path):  # noqa: F811
    a, b = pair
    clip = _file(b, "clips/mine.mp4", b"mine")
    for theirs, mine, want in (({core.KEEP_ALL: True}, {}, {ONE: True}),
                               ({}, {core.KEEP_ALL: True}, {core.KEEP_ALL: True, ONE: False}),
                               ({core.KEEP_ALL: True, ONE: False}, {}, {ONE: False}),
                               ({}, {}, {})):
        _set(b, video={ONE: clip}, **{core.KEEP_KEY: theirs})
        _set(a, video={}, **{core.KEEP_KEY: mine})
        c = _cmp(a, b)
        _merge(a, b, c, [_rows(c, "video")["one.mp4"]["id"]])
        assert (staged_changes.load(a).get(core.KEEP_KEY) or {}) == want, (theirs, mine)


def test_a_pack_carries_it_for_its_clips(pair, tmp_path):  # noqa: F811
    a, b = pair
    _set(b, video={ONE: _file(b, "clips/mine.mp4", b"mine")}, **{core.KEEP_KEY: {core.KEEP_ALL: True}})
    c = _cmp(a, b)
    _path, there = _pack(c, [_rows(c, "video")["one.mp4"]["id"]], tmp_path)
    assert staged_changes.load(there)[core.KEEP_KEY] == {ONE: True}
    assert PK.about(_path)["rows"]["video"] == 1


def test_a_write_and_a_reset(tmp_path, project):  # noqa: F811
    """The conversion a Write runs: each larger clip at its own size, one unticked by hand at native, and as-is
    clips left alone only with the tick on.  A Reset of the videos switches it off for good."""
    from pinball_decryptor.core.video_slots import stage_replacements
    from tests.test_webui_video import _row, _scan, _wait
    city = "video/city_attack.mp4"

    def on_card(rel):
        info = detect_video_info(os.path.join(project, *rel.split("/")))
        return info.width, info.height
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, project)
        _wait(w, lambda _st: _row(w.state("video"), city)["rw"])
        w.answers.append("yes")
        assert w.call("video.set_keep_all", True) is True and w.call("video.set_keep", INTRO, False) is True
        w.call("video.set_no_conversion", True)
        job = w.app._video_staging(project)
        assert job["asis_overrides"].get(INTRO) is False and city not in job["asis_overrides"]
        w.call("video.set_no_conversion", False)
        said = _row(w.state("video"), city)["rw"]
        staged, failures = stage_replacements(**w.app._video_staging(project))
        assert staged and not failures
        assert on_card(INTRO) == (1360, 768) and "%d×%d" % on_card(city) == said == "1794×1012"
        tab = w.app.window.service("video")
        tab.forget_reset(project, ("videos",))
        tab._save_staged()
        assert core.KEEP_KEY not in staged_changes.load(project)
