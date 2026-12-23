"""Simon (2026-12-22): a theme from an older scene file changes 191 of Godzilla's scenes, 440 MB, and the card's
system partition has 200 MB free - the Write put everything else on the card, said "do not use this card" in its log
and still ended as finished. The scenes now go in the game's own folder when they do not fit, and a Write whose
program could not go on ends as a failure. Two more faults of the same file: two different scenes with one id shared
one file, and a line set to No change went gray in a theme."""
import os
import subprocess

import pytest

from pinball_decryptor.core import colour_profile as cp
from pinball_decryptor.core import staged_changes
from pinball_decryptor.plugins.stern import mode_write as MW
from pinball_decryptor.plugins.stern import scene_edit as SE
from pinball_decryptor.plugins.stern import scene_variants as SV
from pinball_decryptor.plugins.stern import text_colour as TC
from pinball_decryptor.plugins.stern import theme_readback as TR

ID, OUTER = "74d01d8281ea5def484df958c0ae5c8065875cbf", "bc0792d8dc81e8aa30b987246a5ce97c40cd6833"
ALONE = "/godzilla_le/assets/lcd/demand_loaded/%s/scene.radium" % ID
INSIDE = "/godzilla_le/assets/lcd/demand_loaded/%s/%s/scene.radium" % (OUTER, ID)
SDK = os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk")


def test_two_scenes_with_one_id_have_a_file_each():
    a, b = SV.file_name(ALONE, 2), SV.file_name(INSIDE, 2)
    assert a == "scn_74d01d8281ea_2.radium" and b != a
    assert SV.FILE_NAME_RE.match(a) and SV.FILE_NAME_RE.match(b)
    assert ALONE.endswith("/" + SV.tail(ALONE)) and not INSIDE.endswith("/" + SV.tail(ALONE))
    assert INSIDE.endswith("/" + SV.tail(INSIDE)) and not ALONE.endswith("/" + SV.tail(INSIDE))


def _stage(tmp_path, monkeypatch, room):
    monkeypatch.setattr(SV, "import_slots", lambda _elf: dict.fromkeys(SV.SYMBOLS, 0x1000))
    said = []
    sets = {"names": ["One", "Two"], "scenes": {ALONE: {2: "card"}, INSIDE: {2: "card"}}}
    monkeypatch.setattr(SV, "variant_source", lambda _p, _s: ("card", ""))
    cfg, files = SV.stage(str(tmp_path), sets, b"", lambda _c: b"x" * 1000, str(tmp_path / "w"), live=0x2000,
                          log=lambda m, *_a: said.append(m), room=room)
    return cfg, files, said


@pytest.mark.parametrize("room, games", [(None, False), (2000, False), (1999, True)])
def test_the_scenes_go_where_they_fit(tmp_path, monkeypatch, room, games):
    cfg, files, said = _stage(tmp_path, monkeypatch, room)
    assert len(files) == 2 and SV.in_game_folder(cfg) is games
    names = {name for _t, _n, name in TR.read_cfg(open(cfg, encoding="ascii").read())}
    assert names == {("@" if games else "") + os.path.basename(f) for f in files}
    assert any("games partition" in s for s in said) is games


def test_no_scenes_cfg_is_not_in_the_game_folder():
    assert SV.in_game_folder("") is False


def test_a_payload_too_big_for_the_system_partition_is_refused(tmp_path, monkeypatch):
    so, port = tmp_path / "m.so", tmp_path / "p.port"
    so.write_bytes(b"x" * (3 << 20))
    port.write_bytes(b"x")
    monkeypatch.setattr(MW, "p2_offset", lambda _f: 0)
    monkeypatch.setattr(MW, "lookup", lambda _r, _p: None)
    monkeypatch.setattr("pinball_decryptor.plugins.stern.ext4.Ext4Reader", lambda *_a: None)
    payload = {"so": str(so), "port": str(port), "cfgs": []}
    monkeypatch.setattr(MW, "p2_free", lambda _f: MW.P2_FREE_MARGIN + (4 << 20))
    MW.check_p2_room(None, payload)
    monkeypatch.setattr(MW, "p2_free", lambda _f: MW.P2_FREE_MARGIN + (2 << 20))
    with pytest.raises(MW.ModeWriteError, match="room for 2 MB and this project puts 4 MB"):
        MW.check_p2_room(None, payload)


def test_a_theme_s_own_font_switches_decide_its_lines(tmp_path):
    a = str(tmp_path)
    (tmp_path / "images").mkdir()
    rel = "images/scene_textures/f_0.png"
    sw = {"font_pictures": ["scene_textures/f_0.png"]}
    staged_changes.save(a, {"scene_variants": {"names": ["One", "Two"]}, cp.IMAGE_SLOTS_KEY: {"@2:" + rel: True}})
    data = staged_changes.peek(a)
    assert TC.font_on(sw, data, SE.theme_dir(a, 2)) is True
    assert TC.font_on(sw, data, a) is False and TC.font_on(sw, data) is False
    assert TC.font_on({"font_pictures": []}, data, SE.theme_dir(a, 2)) is False
    looks = TC.font_looks(sw, data, None, SE.theme_dir(a, 2), identity=True)
    assert len(looks) == 1


def test_a_write_whose_program_is_lost_ends_as_a_failure():
    import inspect
    from pinball_decryptor.plugins.stern import engine
    src = inspect.getsource(engine.write_image)
    assert src.count("runtime_lost = True") == 2 and "if runtime_lost:" in src


def test_the_runtime_finds_a_scene_beside_the_game(tmp_path):
    """The runtime's own function, compiled here: a machine, a multi-boot card and a path from the game's folder on."""
    import shutil
    cc = shutil.which("gcc") or shutil.which("cc")
    if not cc:
        pytest.skip("no C compiler")
    src = open(os.path.join(SDK, "pad_mode_runtime.c"), encoding="utf-8").read()
    at = src.index("static const char *scnv_beside_game(")
    fn = src[at:src.index("\n}\n", at) + 3]
    c = tmp_path / "t.c"
    c.write_text("""#include <stdio.h>
static unsigned scnv_strlen(const char *s) { unsigned n = 0; while (s[n]) n++; return n; }
%s
int main(void) {
    static const char *p[] = {"/games/g/assets/lcd/a/scene.radium", "/p7/assets/x/g/assets/lcd/scene.radium",
                              "assets/lcd/scene.radium", "/games/g/myassets/scene.radium"};
    char o[40]; unsigned i;
    for (i = 0; i < 4; i++) { const char *r = scnv_beside_game(p[i], "@n.radium", o, sizeof o); puts(r ? r : "-"); }
    puts(scnv_beside_game(p[0], "@n.radium", o, 17) ? "fits" : "-");
    return 0; }
""" % fn, encoding="ascii")
    exe = tmp_path / "t"
    subprocess.run([cc, "-Wall", "-Werror", "-o", str(exe), str(c)], check=True)
    out = subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout.split()
    assert out == ["/games/g/n.radium", "/p7/assets/x/g/n.radium", "n.radium", "-", "-"]


def test_pictures_outside_scenes_are_said_in_one_line(tmp_path, monkeypatch):
    monkeypatch.setattr(SV, "picture_rows", lambda _p: {})
    pic = tmp_path / "a.png"
    pic.write_bytes(b"x")
    said = []
    picks = {"images/anim/%d.png" % i: str(pic) for i in range(5)}
    picks["images/scene_textures/glyphs/f/A.png"] = str(pic)
    assert SV.theme_places(str(tmp_path), 2, "Two", picks, lambda m, *_a: said.append(m)) == {}
    assert len(said) == 1 and "5 picture(s)" in said[0]
