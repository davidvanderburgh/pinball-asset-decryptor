"""PAD-2203: a Unity Spooky title's own clips (Scooby-Doo's 458) can be replaced.

They are VideoClip objects whose bytes live in ``resources.resource``.  Write
puts each replaced clip into ``main_Data/pad_videos.resource`` and points its
VideoClip there; the game's 1 GB+ resource file is never touched, and the
.assets file is rebuilt from its stock copy each Write.
"""

import json
import os
from types import SimpleNamespace

import pytest

from pinball_decryptor.plugins.spooky import unity


def _unity_project(root):
    """A Scooby-shaped Unity project with two exported clips."""
    data = root / "main_Data"
    data.mkdir(parents=True)
    (data / "resources.assets").write_bytes(b"stock-assets")
    (data / "resources.resource").write_bytes(b"stock-clips")
    vids = root / "_extracted_assets" / "video" / "attract"
    vids.mkdir(parents=True)
    (vids / "fangclub.webm").write_bytes(b"new-clip-one")
    (vids / "Introduction.webm").write_bytes(b"new-clip-two-longer")
    (root / "_extracted_assets" / "textures").mkdir()
    (root / "_extracted_assets" / "textures" / "Logo.png").write_bytes(b"png")
    unity._save_video_record(str(root / "_extracted_assets"), {
        "attract/fangclub.webm": {"assets": "resources.assets", "path_id": 7},
        "attract/Introduction.webm": {"assets": "resources.assets",
                                      "path_id": 9}})
    return root


class _Clip:
    def __init__(self, path_id, sf):
        self.path_id = path_id
        self.type = SimpleNamespace(name="VideoClip")
        self.assets_file = sf
        self.tree = {"m_Name": str(path_id), "Width": 1, "Height": 1,
                     "m_ProxyWidth": 1, "m_ProxyHeight": 1,
                     "m_FrameRate": 1.0, "m_FrameCount": 1,
                     "m_AudioChannelCount": [], "m_AudioSampleRate": [],
                     "m_AudioLanguage": ["en"],
                     "m_ExternalResources": {"m_Source": "resources.resource",
                                             "m_Offset": 0, "m_Size": 5}}
        self.saved = None

    def read_typetree(self):
        return json.loads(json.dumps(self.tree))

    def save_typetree(self, tree):
        self.saved = tree


class _File:
    """Reads the live file when saved, as UnityPy does for objects it never
    loaded: an emptied file here is the corrupt .assets of the first try."""

    def __init__(self, path):
        self.path = path

    def save(self):
        with open(self.path, "rb") as f:
            data = f.read()
        assert data, "the live .assets was emptied before it was saved"
        return data + b"+edited"


@pytest.fixture
def fake_unitypy(monkeypatch):
    clips = {}

    def load(path):
        sf = _File(path)
        objs = [_Clip(7, sf), _Clip(9, sf)]
        clips.update({o.path_id: o for o in objs})
        return SimpleNamespace(objects=objs)

    monkeypatch.setattr(unity, "UnityPy", SimpleNamespace(load=load),
                        raising=False)
    from pinball_decryptor.core import video
    monkeypatch.setattr(video, "detect_video_info", lambda p: SimpleNamespace(
        width=1280, height=720, fps=24000 / 1001, nframes=288, duration=12.0,
        has_audio=True, audio_channels=2, audio_rate=48000))
    return clips


def test_record_round_trips(tmp_path):
    ex = tmp_path / "_extracted_assets"
    ex.mkdir()
    rec = {"a/b.webm": {"assets": "resources.assets", "path_id": 3}}
    unity._save_video_record(str(ex), rec)
    assert unity.video_record(str(ex), str(tmp_path / "main_Data")) == rec


def test_clips_go_into_the_pad_file_and_point_there(tmp_path, fake_unitypy):
    root = _unity_project(tmp_path / "scooby")
    data = root / "main_Data"
    rebuilt = {"main_Data/resources.assets"}
    n = unity.apply_video_edits(
        str(root), str(data),
        ["attract/fangclub.webm", "attract/Introduction.webm"],
        rebuilt=rebuilt)
    assert n == 2
    pad = (data / unity.PAD_VIDEO_RESOURCE).read_bytes()
    for pid, body in ((7, b"new-clip-one"), (9, b"new-clip-two-longer")):
        er = fake_unitypy[pid].saved["m_ExternalResources"]
        assert er["m_Source"] == unity.PAD_VIDEO_RESOURCE
        assert er["m_Offset"] % 16 == 0
        assert pad[er["m_Offset"]:er["m_Offset"] + er["m_Size"]] == body
    t = fake_unitypy[7].saved
    assert (t["Width"], t["Height"], t["m_FrameCount"]) == (1280, 720, 288)
    assert t["m_AudioChannelCount"] == [2]
    assert t["m_AudioSampleRate"] == [48000]
    assert t["m_AudioLanguage"] == ["en"]
    # the game's own resource file is left as it is
    assert (data / "resources.resource").read_bytes() == b"stock-clips"
    assert (data / "resources.assets").read_bytes() == b"stock-assets+edited"


def test_no_edits_removes_the_pad_file(tmp_path, fake_unitypy):
    root = _unity_project(tmp_path / "scooby")
    pad = root / "main_Data" / unity.PAD_VIDEO_RESOURCE
    pad.write_bytes(b"old")
    assert unity.apply_video_edits(str(root), str(root / "main_Data"),
                                   []) == 0
    assert not pad.exists()


def test_a_clip_the_game_does_not_hold_is_refused(tmp_path, fake_unitypy):
    root = _unity_project(tmp_path / "scooby")
    with pytest.raises(ValueError, match="re-extract"):
        unity.apply_video_edits(str(root), str(root / "main_Data"),
                                ["attract/made_up.webm"],
                                rebuilt={"main_Data/resources.assets"})


def test_unity_clips_are_video_slots_not_pictures(manufacturers_by_key,
                                                  tmp_path):
    sp = manufacturers_by_key["spooky"]
    root = _unity_project(tmp_path / "scooby")
    vid = os.path.join(str(root), "_extracted_assets", "video")
    assert vid in sp.video_slot_dirs(str(root))
    assert vid not in sp.image_slot_dirs(str(root))


def test_godot_clips_stay_off_the_video_tab(manufacturers_by_key, tmp_path):
    """Looney Tunes' clips come out of the .pck; nothing puts them back."""
    sp = manufacturers_by_key["spooky"]
    root = tmp_path / "looney"
    (root / "_extracted_assets" / "video").mkdir(parents=True)
    (root / "_extracted_assets" / "video" / "a.ogv").write_bytes(b"x")
    (root / "game").mkdir()
    (root / "game" / "clip.webm").write_bytes(b"x")
    dirs = sp.video_slot_dirs(str(root))
    assert os.path.join(str(root), "_extracted_assets", "video") not in dirs


def test_random_clips_refused_for_clips_inside_the_game_data():
    from pinball_decryptor.plugins.spooky import manufacturer as M
    assert M._unity_clip_why("_extracted_assets/video/attract/a.webm") == \
        M.UNITY_CLIP_NO_RANDOM
    assert not M._unity_clip_why("assets/dmd/animations/a.webm")


def test_our_clip_file_is_not_listed_as_added(tmp_path):
    from pinball_decryptor.plugins.spooky.pipeline import WritePipeline
    root = _unity_project(tmp_path / "scooby")
    (root / "main_Data" / unity.PAD_VIDEO_RESOURCE).write_bytes(b"clips")
    p = WritePipeline(None, str(root), str(tmp_path / "out.scooby"),
                      *(lambda *a, **k: None,) * 4)
    _, added, _ = p._scan_changes()
    assert "main_Data/" + unity.PAD_VIDEO_RESOURCE not in added
