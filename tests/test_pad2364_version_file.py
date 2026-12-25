"""PAD-2364: which update file may a project move onto: a newer whole build of the same game, nothing else."""
import io
import tarfile
import types
import zipfile

import pytest

from pinball_decryptor.core import registry, version_file as VF
from pinball_decryptor.core.game_update import UpdateRefused


@pytest.fixture
def files(tmp_path, monkeypatch):
    """Files whose title and version is what their name says: ``game@1.2.bin``."""
    def identify(_mfr, path, project=""):
        game, _at, rest = path.replace("\\", "/").rsplit("/", 1)[-1].partition("@")
        ver = rest.rsplit(".", 1)[0]
        return {"game": "" if game == "junk" else game, "title": game.title(), "version": ver, "order": VF._numbers(ver)}
    monkeypatch.setattr(VF, "identify", identify)

    def make(name):
        (tmp_path / name).write_bytes(name.encode())
        return str(tmp_path / name)
    return make


def _mfr(patch="", delta=True):
    return types.SimpleNamespace(key="x", display="Maker", patch_only=lambda path, assets_dir="": patch,
                                 capabilities=types.SimpleNamespace(apply_delta=delta))


def test_a_newer_build_of_the_same_game_is_taken(files):
    assert VF.check(_mfr(), "", files("sonic@1.9.bin"), files("sonic@1.10.bin")) == ("Sonic 1.9", "Sonic 1.10", "1.10")


def test_a_version_nothing_names_is_let_through(files):
    assert VF.check(_mfr(), "", files("sonic@1.9.bin"), files("sonic@.bin")) == ("Sonic 1.9", "Sonic", "")


@pytest.mark.parametrize("old,new,says", [
    ("sonic@1.10.bin", "sonic@1.9.bin", "newer version"), ("sonic@1.1.bin", "sonic@1.1.0.bin", "newer version"),
    ("sonic@1.1.bin", "sonic@1.1.bin", "already has"), ("sonic@1.1.bin", "tron@2.0.bin", "its own game"),
    ("sonic@1.1.bin", "junk@2.0.bin", "can read")])
def test_every_other_file_is_refused(files, old, new, says):
    with pytest.raises(UpdateRefused, match=says):
        VF.check(_mfr(), "", files(old), files(new))


def test_a_patch_is_sent_to_apply_delta(files):
    with pytest.raises(UpdateRefused, match="version 1.10.*Apply Delta"):
        VF.check(_mfr("version 1.10"), "", files("sonic@1.10.bin"), files("sonic@1.15.bin"))


def test_a_patch_names_apply_delta_only_where_the_maker_has_it(files):
    with pytest.raises(UpdateRefused) as e:
        VF.check(_mfr("version 1.10", delta=False), "", files("sonic@1.10.bin"), files("sonic@1.15.bin"))
    assert "Apply Delta" not in str(e.value) and "Pick the full update" in str(e.value)


def test_a_funhouse_update_without_sound_packs_is_a_patch(tmp_path):
    def kit(name, *members):
        with tarfile.open(tmp_path / name, "w:gz") as tar:
            for m in members:
                info = tarfile.TarInfo(m)
                info.size = 1
                tar.addfile(info, io.BytesIO(b"x"))
        return str(tmp_path / name)
    mfr = registry.get_manufacturer("pedretti")
    picture = "update/pinball/assets/fh2/emulation/6.png"
    assert mfr.patch_only(kit("pinball-fh2-1010_1.code", picture))
    assert not mfr.patch_only(kit("pinball-fh2-10.code", picture, "update/music.pspack"))
    assert not mfr.patch_only(__file__)


def test_which_files_are_patches(tmp_path):
    def upd(name, n):
        with tarfile.open(tmp_path / name, "w:gz") as tar:
            for i in range(n):
                info = tarfile.TarInfo("f%d" % i)
                info.size = 1
                tar.addfile(info, io.BytesIO(b"x"))
        return str(tmp_path / name)
    pb = registry.get_manufacturer("pb")
    assert pb.patch_only(upd("small.upd", 30)) and not pb.patch_only(upd("whole.upd", 450))
    assert not pb.patch_only(__file__)
    plain = tmp_path / "plain.zip"
    with zipfile.ZipFile(plain, "w") as zf:
        zf.writestr("a", "x")
    dp = registry.get_manufacturer("dp")
    assert dp.patch_only(str(plain)) == "" and dp.patch_only(str(tmp_path / "gone.zip")) == ""
    assert registry.get_manufacturer("jjp").patch_only(str(plain)) == ""


@pytest.mark.parametrize("text,ver", [("Metallica (V1.64)", "1.64"), ("GOT_LE-1_37", "1.37"), ("TBL-v1.15", "1.15"),
                                      ("winchester", ""), ("lov-gamecode_25.08.27", "25.08.27")])
def test_the_version_in_a_name(text, ver):
    assert VF.said_in(text) == ver
