"""PAD-2407: the share reel for every maker with Replace Video, each with its own folders and clip format.

The paths are those of real extracts (Barry O's BBQ, Labyrinth, The Big Lebowski, Wonka, Funhouse 2.0, Predator,
Halloween, Pokemon).  Stern's are in ``images/``, ``audio/`` and ``video/``; nobody else's are.
"""

import json
import shutil
import subprocess

import pytest

from pinball_decryptor.core import asset_origin, checksums, retheme_map as RM, share_reel as S, staged_changes
from pinball_decryptor.core.audio import find_ffmpeg
from pinball_decryptor.plugins.dp.cdmd import video_to_cdmd
from tests.test_pad2342_share_reel import _asset, _mfr, _plan, _sound, clips  # noqa: F401 - clips is a fixture

pytestmark = pytest.mark.skipif(not find_ffmpeg(), reason="needs ffmpeg")

#: maker: (its manufacturer, a clip, a song, a voice line or None where nothing in the path says it is one)
MAKERS = {
    "ap": ("ap", "bbq/assets/screen/carModes/times_up.webm", "bbq/assets/sounds/mu/muMain_loop.wav",
           "bbq/assets/sounds/vo/VO_ANN_You_Might.wav"),
    "bof": ("bof", "pck/assets/videos/ball_save/wiseman.ogv", "pck/_EDITABLE ASSETS/audio/main_theme-249935.wav",
            "pck/_EDITABLE ASSETS/audio/hoggle_no-7b90f4.wav"),
    "dp": ("dp", "1.10/assets/sequences/rug_mode3_end/rug_mode3_end.cdmd",
           "1.10/assets/music/rug_mode5_mainloop/rug_mode5_mainloop.wav",
           "1.10/assets/sound/dialog_04_010 DUDE the toilet seat/dialog_04_010 DUDE the toilet seat.wav"),
    "jjp": ("jjp", "graphics/movies/factory_tour.mp4", "sound/music/BG_wonka_super_3X.wav",
            "sound/speech/narrator/VO_wonka_NARRATOR_12.wav"),
    "pb": ("pb", "video/OOM/oom_intro.mp4", "audio/Setting_Traps/ST_Mode_BG.wav",
           "audio/OOM/OOM Callouts/Raven_OOM_Ammo.wav"),
    "pedretti": ("pedretti", "update/pinball/assets/fh2/videos/rudyhit/rudy_gulp.mp4",
                 "sound packs/fh2/music/01_main/main.ogg", "sound packs/fh2/voice/07_rudy/rudy.ogg"),
    "spike3": ("stern", "godot_project/videos/capture/intro.ogv", "sound/games/pokemon_le/audio/idx2077.wav", None),
    "spooky": ("spooky", "assets/video/attract/intro.webm", "assets/sound/music/tombstone_mb.wav",
               "assets/sound/voice/combo/triple.wav"),
}


#: Labyrinth's sounds are copies in one flat folder; only their sidecars say which are voices
SIDECARS = {"bof": ("pck/assets/sounds/music/main_theme.wav", "pck/assets/sounds/voice/hoggle/hoggle_no.wav")}


def _convert(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    codec = {".webm": ["-c:v", "libvpx", "-c:a", "libvorbis"], ".ogv": ["-c:v", "libtheora", "-c:a", "libvorbis"],
             ".ogg": ["-c:a", "libvorbis"]}[dst.suffix]
    subprocess.run([find_ffmpeg(), "-y", "-v", "error", "-i", str(src), *codec, str(dst)], check=True,
                   stdin=subprocess.DEVNULL)


def _put_clip(clip, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.suffix in (".webm", ".ogv"):
        _convert(clip, dst)
    elif dst.suffix == ".cdmd":
        ok, why = video_to_cdmd(str(clip), str(dst), 160, 90, 60)
        assert ok, why
    else:
        shutil.copyfile(clip, dst)


def _put_sound(dst, seconds, freq):
    wav = dst.with_suffix(".wav")
    _sound(wav, seconds, freq)
    if dst.suffix == ".ogg":
        _convert(wav, dst)
        wav.unlink()


def _official(root, sidx="rel-1", status="official"):
    (root / ".extract_source.json").write_text(json.dumps({"stock": {"sidx": sidx, "status": status}}))
    asset_origin._CACHE.clear()


@pytest.fixture(params=sorted(MAKERS))
def game(request, tmp_path, clips):  # noqa: F811
    key, clip, song, line = MAKERS[request.param]
    root = tmp_path / "game"
    _put_clip(clips["red"], root / clip)
    _put_sound(root / song, 24, 300)
    if line:
        _put_sound(root / line, 1.5, 500)
    for path in SIDECARS.get(key, ()):
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / (path + ".import")).write_text("[remap]")
    checksums.generate_checksums(str(root))
    return root, key, clip, song, line


def _pick(tmp_path, clips, clip, song, line):  # noqa: F811
    mine = tmp_path / "mine"
    return {"video": {clip: str(clips["blue"])},
            "audio": {song: _sound(mine / "song.wav", 25, 440), **(
                {line: _sound(mine / "line.wav", 1.5, 800)} if line else {})}}


def test_a_new_clip_song_and_voice_line_are_all_in_the_reel(game, tmp_path, clips):  # noqa: F811
    root, key, clip, song, line = game
    staged_changes.save(str(root), _pick(tmp_path, clips, clip, song, line))
    reel = _plan(root, key)
    try:
        assert [c.rel for c in reel.clips] == [clip]
        assert [(s.rel, s.path) for s in reel.songs] == [(song, str(tmp_path / "mine" / "song.wav"))]
        assert [c.rel for c in reel.callouts] == ([line] if line else [])
        if key == "bof":
            assert reel.callouts[0].words == "In place of: Hoggle no"
        assert reel.counts == ["1 clip", "1 music track"] + (["1 callout"] if line else [])
    finally:
        reel.close()


def test_the_games_own_clip_is_the_original_only_when_known(game, clips):  # noqa: F811
    root, key, clip, *_ = game
    staged_changes.save(str(root), {"video": {clip: str(clips["blue"])}})
    for official, label in ((False, S.BEFORE), (True, S.ORIGINAL)):
        if official:
            _official(root)
        reel = _plan(root, key)
        assert [c.old_label for c in reel.clips] == [label]
        reel.close()


def test_a_modified_game_beside_the_official_one_is_custom(game, tmp_path, clips):  # noqa: F811
    root, key, clip, song, line = game
    mod = tmp_path / "mod"
    shutil.copytree(root, mod)
    _put_clip(clips["blue"], mod / clip)
    _put_sound(mod / song, 24, 440)
    checksums.generate_checksums(str(mod))
    _official(root)
    _official(mod, status="modified")
    info = asset_origin.origins(str(mod))
    assert info["custom"] == {clip, song}
    assert asset_origin.origin_of(info, song) == asset_origin.CUSTOM
    if line:
        assert asset_origin.origin_of(info, line) == asset_origin.ORIGINAL
    assert "text" not in info["known"]                  # neither project has a list of its text
    reel = _plan(mod, key)
    try:
        c, = reel.clips
        assert (c.rel, c.old_label) == (clip, S.ORIGINAL)
        assert c.old.startswith(str(root)) and c.new.startswith(str(mod))
        assert [s.rel for s in reel.songs] == [song] and not reel.callouts
    finally:
        reel.close()


def test_an_untouched_game_shows_nothing(game):
    root, key, *_ = game
    _official(root)
    with pytest.raises(S.ReelError, match="replaced yet"):
        _plan(root, key)


@pytest.mark.parametrize("key", ["pedretti", "spooky"])
def test_a_game_with_no_clips_says_so(tmp_path, key):
    _put_sound(tmp_path / "sounds" / "a.wav", 1, 300)   # The TOTAN Remake and Looney Tunes ship no clips
    with pytest.raises(S.ReelError, match="no clips that can be replaced"):
        _plan(tmp_path, key)


def test_a_clips_own_soundtrack_and_a_long_speech_are_not_the_music(tmp_path, clips):  # noqa: F811
    seq = "assets/sequences/rug_mode3_end/rug_mode3_end"
    for name in (seq + ".wav", seq + ".family.wav", "assets/sound/voice_poem/poem.wav", "assets/music/theme/theme.wav"):
        _put_sound(tmp_path / name, 24, 300)
    _put_clip(clips["red"], tmp_path / (seq + ".cdmd"))
    checksums.generate_checksums(str(tmp_path))
    songs = {n: _sound(tmp_path.parent / "mine" / ("%d.wav" % i), 25, 400 + 50 * i) for i, n in enumerate(
        (seq + ".wav", seq + ".family.wav", "assets/sound/voice_poem/poem.wav", "assets/music/theme/theme.wav"))}
    staged_changes.save(str(tmp_path), {"video": {seq + ".cdmd": str(clips["blue"])}, "audio": songs})
    reel = _plan(tmp_path, "dp")
    assert [s.rel for s in reel.songs] == ["assets/music/theme/theme.wav"]
    reel.close()


@pytest.mark.parametrize("rel,kind", [
    ("audio/idx0001 - ROAR.wav", RM.SOUNDS), ("assets/sounds/sfx/revoice.wav", RM.SOUNDS),
    ("assets/sounds/vocal_hits/a.wav", RM.SOUNDS), ("assets/sounds/vo/a.wav", RM.CALLOUTS),
    ("sound/speech/a.wav", RM.CALLOUTS), ("vo/a.wav", RM.CALLOUTS), ("a/dialog_1 WALTER/a.wav", RM.CALLOUTS)])
def test_a_voice_line_is_known_by_its_folder(rel, kind):
    assert S._kind(_asset(rel, RM.SOUNDS)) == kind


def test_labyrinths_flat_sounds_are_found_in_the_games_own_folders(tmp_path):
    audio = tmp_path / "pck" / "_EDITABLE ASSETS" / "audio"
    audio.mkdir(parents=True)
    for name in ("hoggle_no-7b90f4.wav", "hoggle_no-000000.wav", "mine.wav"):
        (audio / name).write_bytes(b"")
    side = tmp_path / "pck" / "assets" / "sounds" / "voice" / "hoggle" / "hoggle_no.wav.import"
    assert _mfr("bof").game_paths(str(tmp_path)) == {}
    side.parent.mkdir(parents=True)
    side.write_text("[remap]")
    rel = "pck/_EDITABLE ASSETS/audio/hoggle_no-7b90f4.wav"
    assert _mfr("bof").game_paths(str(tmp_path)) == {rel: "assets/sounds/voice/hoggle/hoggle_no.wav"}
    assert _mfr("ap").game_paths(str(tmp_path)) == {}


def test_the_kind_of_a_file_outside_sterns_folders():
    known = {"official": True, "custom": {"a/b.cdmd"}, "known": {"images": True, "audio": True, "video": True}}
    for rel, want in (("a/b.cdmd", asset_origin.CUSTOM), ("a/c.ogv", asset_origin.ORIGINAL),
                      ("a/b.ogg", asset_origin.ORIGINAL), ("a/b.dds", asset_origin.ORIGINAL),
                      ("images/fonts/x.json", asset_origin.ORIGINAL), ("a/b.json", None)):
        assert asset_origin.origin_of(known, rel) == want
