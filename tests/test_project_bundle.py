"""Simon (2026-12-04): a card carries the project it was built from (core/project_bundle), and "It is important that
the authors file locations, name, personal info is NOT included". The bundle carries the settings and every file
they use, under neutral names, and comes back as the project; nothing in it names the author's folders, user name,
computer or e-mail, and a bundle that would is refused."""
import json
import os
import shutil
import subprocess

import pytest
from PIL import Image

from pinball_decryptor.core import audio, checksums, project_bundle as PB

needs_ffmpeg = pytest.mark.skipif(not (audio.find_ffmpeg() and audio.find_ffprobe()), reason="ffmpeg not installed")


def _extraction(folder):
    (folder / "images").mkdir(parents=True)
    (folder / "text").mkdir()
    Image.new("RGB", (8, 8), (1, 2, 3)).save(folder / "images" / "a.png")
    Image.new("RGB", (8, 8), (4, 5, 6)).save(folder / "images" / "b.png")
    (folder / "text" / "strings.tsv").write_text("idx\ttext\n1\tHELLO\n", encoding="utf-8")
    checksums.generate_checksums(str(folder))


def _later(path, ref):
    t = os.path.getmtime(ref) + 5
    os.utime(path, (t, t))


@pytest.fixture
def project(tmp_path):
    proj = tmp_path / "proj"
    _extraction(proj)
    picked = tmp_path / "My Pictures" / "kaiju.png"
    picked.parent.mkdir()
    Image.new("RGB", (8, 8), (9, 9, 9)).save(picked)
    # a replaced picture (staged from the pick: not carried) and a text edit made in place (carried)
    Image.new("RGB", (8, 8), (9, 9, 9)).save(proj / "images" / "a.png")
    (proj / "text" / "strings.tsv").write_text("idx\ttext\n1\tHEISEI\n", encoding="utf-8")
    for rel in ("images/a.png", "text/strings.tsv"):
        _later(proj / rel, proj / ".checksums.md5")
    side = {"image": {"images/a.png": str(picked)},
            "extras": {"ssh": {"keys": ["ssh-ed25519 AAAA secret"]}},
            "online_coop": {"on": True, "url": "https://example.org/coop", "key": "JOIN-1234", "design": "classic"},
            "own": str(proj / "modes" / "m1" / "mode.json"),
            "gone": "C:\\Users\\nobody\\Desktop\\old.png",
            "coop_play": {"on": True}}
    (proj / ".staged_changes.json").write_text(json.dumps(side), encoding="utf-8")
    (proj / "modes" / "m1").mkdir(parents=True)
    (proj / "modes" / "m1" / "mode.json").write_text(json.dumps({"title": "My Mode"}), encoding="utf-8")
    (proj / ".pad-lineage.json").write_text(json.dumps({"revs": [{"rev": 1, "host": "DESKTOP-NATHAN"}]}),
                                            encoding="utf-8")
    (proj / ".history.log").write_text("built at C:\\Users\\nathan\\x\n", encoding="utf-8")
    (proj / "logs").mkdir()
    (proj / "logs" / "a.log").write_text("x", encoding="utf-8")
    return proj, picked


def test_the_bundle_carries_the_project_and_nothing_personal(tmp_path, project):
    proj, picked = project
    out = tmp_path / "bundle"
    man = PB.assemble(str(proj), str(out), replaced={"images/a.png"})
    rels = {e["rel"] for e in man["files"]}
    assert ".staged_changes.json" in rels and "modes/m1/mode.json" in rels and "text/strings.tsv" in rels
    assert ".pad-lineage.json" in rels
    assert "images/a.png" not in rels and "images/b.png" not in rels           # staged again / the extraction
    assert not any(r.startswith("logs/") or r == ".history.log" for r in rels)
    assert len(man["outside"]) == 1 and man["outside"][0]["name"].startswith("file-")
    side = json.loads((out / next(e["piece"] for e in man["files"] if e["rel"] == ".staged_changes.json"))
                      .read_text(encoding="utf-8"))
    assert "extras" not in side
    assert side["online_coop"] == {"on": True, "design": "classic"}
    assert side["image"]["images/a.png"] == "@outside/" + man["outside"][0]["name"]
    assert side["own"] == "@project/modes/m1/mode.json" and side["gone"] == "@missing"
    every = b"".join(p.read_bytes() for p in out.iterdir())
    for word in (b"My Pictures", b"kaiju", str(tmp_path).encode(), b"DESKTOP-NATHAN", b"JOIN-1234", b"secret"):
        assert word not in every, word
    assert PB.privacy_problems(str(out)) == ""


def test_a_personal_detail_stops_the_bundle(tmp_path, project):
    proj, _ = project
    (proj / "modes" / "m1" / "notes.bin").write_bytes(b"\x00made on " + os.path.expanduser("~").encode() + b"\x00")
    with pytest.raises(PB.BundleError) as e:
        PB.assemble(str(proj), str(tmp_path / "bundle"), replaced={"images/a.png"})
    assert "home folder" in str(e.value) and "modes/m1/notes.bin" in str(e.value)


def test_the_computer_name_and_utf16_are_found(tmp_path):
    d = tmp_path / "b"
    d.mkdir()
    (d / PB.MANIFEST).write_text(json.dumps({"files": [{"rel": "x.dat", "piece": "p1"}]}), encoding="utf-8")
    (d / "p1").write_bytes("built on DESKTOP-NATHAN".encode("utf-16-le"))
    assert "computer" in PB.privacy_problems(str(d), [("this computer's name", "desktop-nathan")])


@needs_ffmpeg
def test_a_24_bit_wav_travels_as_flac_and_comes_back_the_same(tmp_path, project):
    proj, _ = project
    song = proj / "Music mode files" / "theme.wav"
    song.parent.mkdir()
    subprocess.run([audio.find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=440:d=2", "-ar", "48000",
                    "-c:a", "pcm_s24le", str(song)], check=True)
    out = tmp_path / "bundle"
    man = PB.assemble(str(proj), str(out), replaced={"images/a.png"})
    e = next(e for e in man["files"] if e["rel"] == "Music mode files/theme.wav")
    assert e["flac"] == "pcm_s24le" and os.path.getsize(out / e["piece"]) < os.path.getsize(song)
    fresh = tmp_path / "fresh"
    _extraction(fresh)
    PB.restore_files(str(out), str(fresh))
    back = fresh / "Music mode files" / "theme.wav"
    assert PB._pcm_codec(str(back)) == "pcm_s24le"

    def samples(p):
        return subprocess.run([audio.find_ffmpeg(), "-v", "error", "-i", str(p), "-f", "s32le", "-"],
                              capture_output=True, check=True).stdout
    assert samples(back) == samples(song)


def test_restore_puts_the_project_back_with_the_settings_pointed_at_this_computer(tmp_path, project):
    proj, picked = project
    out = tmp_path / "bundle"
    PB.assemble(str(proj), str(out), replaced={"images/a.png"})
    fresh = tmp_path / "fresh"
    _extraction(fresh)
    n = PB.restore_files(str(out), str(fresh))
    assert n >= 4
    side = json.loads((fresh / ".staged_changes.json").read_text(encoding="utf-8"))
    restored = side["image"]["images/a.png"]
    assert os.path.dirname(restored) == str(fresh / "Restored files")
    assert open(restored, "rb").read() == picked.read_bytes()
    assert side["own"] == str(fresh / "modes" / "m1" / "mode.json") and side["gone"] == ""
    assert (fresh / "text" / "strings.tsv").read_text(encoding="utf-8").endswith("HEISEI\n")
    assert json.loads((fresh / "modes" / "m1" / "mode.json").read_text(encoding="utf-8")) == {"title": "My Mode"}
    assert "host" not in (fresh / ".pad-lineage.json").read_text(encoding="utf-8")


# PAD-1905 review: a card can come from anyone, so a restore never writes outside the project folder
@pytest.mark.parametrize("files, outside", [
    ([{"rel": "../escaped.txt", "piece": "a" * 64, "size": 1}], []),
    ([{"rel": "sub/../../escaped.txt", "piece": "a" * 64, "size": 1}], []),
    ([{"rel": "C:/escaped.txt", "piece": "a" * 64, "size": 1}], []),
    ([{"rel": "/escaped.txt", "piece": "a" * 64, "size": 1}], []),
    ([{"rel": "..\\escaped.txt", "piece": "a" * 64, "size": 1}], []),
    ([{"rel": "fine.txt", "piece": "../../escaped.txt", "size": 1}], []),
    ([], [{"name": "../escaped.txt", "piece": "a" * 64, "size": 1}]),
    ([{"rel": "s.wav", "piece": "a" * 64, "size": 1, "flac": "-f;rm"}], []),
])
def test_a_crafted_card_never_writes_outside_the_project(tmp_path, files, outside):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / ("a" * 64)).write_bytes(b"x")
    (bundle / PB.MANIFEST).write_text(json.dumps({"format": 1, "files": files, "outside": outside}))
    project = tmp_path / "deep" / "project"
    project.mkdir(parents=True)
    with pytest.raises(PB.BundleError):
        PB.restore_files(str(bundle), str(project))
    assert not list((tmp_path / "deep").rglob("escaped.txt")) and not (tmp_path / "escaped.txt").exists()
    assert not os.listdir(project)


def test_display_text_that_only_looks_like_a_path_comes_back_unchanged(tmp_path):
    # PAD-1905 review: Godzilla's strings.tsv escapes line ends, and "response:\n" was read as drive e: and lost
    # the picked file sits under the home folder: on Linux / macOS only paths under /home, /Users, /mnt, /media and
    # /Volumes count as a path in text, and the CI runner's tmp_path (/tmp, /private/var) is none of them
    import tempfile
    home_dir = tempfile.mkdtemp(prefix="pad_bundle_test_", dir=os.path.expanduser("~"))
    try:
        _display_text_round_trip(tmp_path, os.path.join(home_dir, "pic.png"))
    finally:
        shutil.rmtree(home_dir, ignore_errors=True)


def _display_text_round_trip(tmp_path, picked):
    proj = tmp_path / "proj"
    _extraction(proj)
    Image.new("RGB", (8, 8), (7, 7, 7)).save(picked)
    text = ("idx\ttext\n1\tSoftware version info response:\\n\n2\tReset to current values:\\n\n"
            "3\tsee https://example.org/home/x and file:///C:/y\n4\tplan\t%s\n" % picked)
    (proj / "text" / "strings.tsv").write_text(text, encoding="utf-8")
    man = PB.assemble(str(proj), str(tmp_path / "b"))
    assert len(man["outside"]) == 1                                         # the real path is still carried
    out = tmp_path / "restored"
    _extraction(out)
    PB.restore_files(str(tmp_path / "b"), str(out))
    back = (out / "text" / "strings.tsv").read_text(encoding="utf-8")
    assert back == text.replace(str(picked), str(out / "Restored files" / man["outside"][0]["name"]))


def test_an_edit_made_in_the_same_second_as_the_extract_still_goes(tmp_path):
    # PAD-1905 review: a real Write + restore lost a display-text edit made right after the extract (the quick
    # check's whole-second mtime shortcut took it for untouched); the bundle uses the exact check
    proj = tmp_path / "proj"
    _extraction(proj)
    (proj / "text" / "strings.tsv").write_text("idx\ttext\n1\tOLLEH\n", encoding="utf-8")
    t = int(os.path.getmtime(proj / ".checksums.md5"))     # that second, never the original file's own tick
    os.utime(proj / "text" / "strings.tsv", (t, t))
    man = PB.assemble(str(proj), str(tmp_path / "b"))
    assert "text/strings.tsv" in [e["rel"] for e in man["files"]]
    out = tmp_path / "restored"
    _extraction(out)
    PB.restore_files(str(tmp_path / "b"), str(out))
    assert "OLLEH" in (out / "text" / "strings.tsv").read_text(encoding="utf-8")
