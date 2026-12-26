"""PAD-2359: the Write tab lists every maker's staged default settings, random clips and custom modes, and the Write
carries them even when nothing else changed."""
import os
import shutil
import tarfile
import zipfile
from types import SimpleNamespace

import pytest

from pinball_decryptor.core import staged_changes, staged_modes
from pinball_decryptor.plugins.stern import clip_variants
from pinball_decryptor.webui import write_scan

ENV = {"jjp_modes": "PAD_JJP_MODES_DIR", "spooky_modes": "PAD_SPOOKY_MODES_DIR", "pb_modes": "PAD_PB_MODES_DIR",
       "bof_modes": "PAD_BOF_MODES_DIR", "ap_modes": "PAD_AP_MODES_DIR", "dp_modes": "PAD_DP_MODES_DIR",
       "cgc_modes": "PAD_CGM_MODES_DIR", "spike1_modes": "PAD_S1M_MODES_DIR",
       "pedretti_modes": "PAD_PGM_MODES_DIR"}
MAKERS = {"jjp": "jjp_modes", "spooky": "spooky_modes", "pb": "pb_modes", "bof": "bof_modes", "ap": "ap_modes",
          "dp": "dp_modes"}


def _label(mod):
    """A title of the maker's that comes with example modes, when one does."""
    labels = sorted(n[:-5] for n in os.listdir(mod.ports_dir()) if n.endswith(".json"))
    if hasattr(mod, "titles"):
        labels = [t["label"] for t in mod.titles()] or labels
    ex = mod.examples_dir()
    return next((lb for lb in labels if os.path.isdir(os.path.join(ex, lb)) and any(
        n.endswith(".mode") for n in os.listdir(os.path.join(ex, lb)))), labels[0])


def _status(mfr, mod, label):
    """The row says where the mode ends up: in the update, in a folder for a Multi-boot card, or nowhere yet."""
    if mfr.key == "dp":
        return write_scan.PENDING_MODE_FOLDER
    if mfr.key == "bof":            # PAD-2516: Bon Jovi's signed updates leave no way onto the machine
        return {"update": write_scan.PENDING_MODE, "folder": write_scan.PENDING_MODE_FOLDER,
                "": write_scan.PENDING_MODE_OFF}[mod.route(label)]
    return write_scan.PENDING_MODE


def _own_mode(mod, label, name="My Mode"):
    d = mod.title_dir(label, seed=False)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "90_my_mode.mode"), "w", encoding="utf-8") as f:
        f.write("name = %s\nstart_shot = x\n" % name)
    return d


@pytest.fixture
def maker(request, manufacturers_by_key, monkeypatch, tmp_path):
    """(the maker, its modes module, a title of its, the modes root) with the picked file taken as that title's."""
    key = request.param
    cap = MAKERS[key]
    root = tmp_path / "modes_root"
    monkeypatch.setenv(ENV[cap], str(root))
    mod = staged_modes.module(cap)
    label = _label(mod)
    monkeypatch.setattr(mod, "label_for_card", lambda path: label if path else "")
    return manufacturers_by_key[key], mod, label, root


every_maker = pytest.mark.parametrize("maker", sorted(MAKERS), indirect=True)


@every_maker
def test_a_mode_alone_is_a_row(maker, tmp_path):
    mfr, mod, label, root = maker
    project = str(tmp_path / "project")
    os.makedirs(project)
    assert staged_modes.capability(mfr) == MAKERS[mfr.key]
    before = staged_modes.fingerprint(mfr)
    assert write_scan.title_mode_rows(mfr, project, "x.upd") == []
    assert not root.exists(), "looking at the list made a folder"
    _own_mode(mod, label)
    rows = write_scan.title_mode_rows(mfr, project, "x.upd")
    assert [r for r in rows if r[0].startswith("My Mode")] == [
        ("My Mode  —  90_my_mode.mode", "mode", _status(mfr, mod, label), "pending")]
    assert staged_modes.fingerprint(mfr) != before
    assert staged_modes.anything(mod, label)


@every_maker
def test_default_settings_alone_are_a_row(maker, tmp_path):
    mfr = maker[0]
    project = str(tmp_path)
    assert write_scan.defaults_rows(mfr, project) == []
    staged_changes.save(project, {"settings": {"FREE_PLAY": 1}})
    assert [r[0] for r in write_scan.defaults_rows(mfr, project)] == ["Defaults: default settings (1)"]


@pytest.mark.parametrize("key", ["jjp", "spooky", "pb"])
def test_a_random_clip_alone_is_a_row(manufacturers_by_key, monkeypatch, key, tmp_path):
    monkeypatch.setattr(clip_variants, "load", lambda p: {"video/a.webm": ["b.webm", "c.webm"]})
    assert write_scan.variant_rows(manufacturers_by_key[key], str(tmp_path)) == [
        ("video/a.webm  —  one of 3 clips at random", "webm", write_scan.PENDING_CLIPS
         if hasattr(write_scan, "PENDING_CLIPS") else "Pending (random clips)", "pending")]


@every_maker
def test_untouched_examples_are_not_staged(maker, tmp_path):
    mfr, mod, label, _root = maker
    ex = os.path.join(mod.examples_dir(), label)
    if not os.path.isdir(ex):
        pytest.skip("no examples for this maker's titles")
    d = mod.title_dir(label, seed=False)
    shutil.copytree(ex, d)
    names = [n for n in os.listdir(d) if n.endswith(".mode")]
    if not names:
        pytest.skip("no example modes")
    assert staged_modes.staged(mod, label) == []
    assert len(staged_modes.staged(mod, label, examples=True)) == len(names)
    # a clip staged with them goes without them
    with open(os.path.join(d, "clips.cfg"), "w") as f:
        f.write("clip a b\n")
    packed = staged_modes.pack_folder(mod, label, str(tmp_path / "scratch"))
    assert packed != d and os.path.isfile(os.path.join(packed, "clips.cfg"))
    assert not [n for n in os.listdir(packed) if n.endswith(".mode")]
    assert staged_modes.carries(mod, label) == "random clips"
    # and one mode of the person's takes the folder whole
    _own_mode(mod, label)
    assert len(staged_modes.staged(mod, label)) == len(names) + 1
    assert staged_modes.pack_folder(mod, label, str(tmp_path / "scratch")) == d


@pytest.mark.parametrize("key", ["jjp", "dp"])
def test_write_to_ssd_rows_say_they_are_left_off(manufacturers_by_key, key):
    rows = [("My Mode  —  1.mode", "mode", "Pending (Modes)", "pending")]
    mfr = manufacturers_by_key[key]
    assert write_scan._ssd_left_off(mfr, False, rows) == rows
    assert write_scan._ssd_left_off(mfr, True, rows) == [
        ("My Mode  —  1.mode", "mode", write_scan.PENDING_SSD_OFF, "pending")]
    for whole in ("stern", "cgc"):          # their card writes carry everything (PAD-2504)
        assert write_scan._ssd_left_off(manufacturers_by_key[whole], True, rows) == rows


# ---- American Pinball: the loader and pad/ into the package's zip ---------------------------------------------------
def test_ap_modes_go_into_the_package_zip(tmp_path):
    mk = staged_modes.module("ap_modes").mk()
    src, dst = str(tmp_path / "a.zip"), str(tmp_path / "b.zip")
    names = ["houdini.py", "launcher.py", "launcher2.py"]
    with zipfile.ZipFile(src, "w") as z:
        for n in names:
            z.writestr(n, "import os\n")
        z.writestr("pad/old.txt", "an older build's")
    launcher, launchers = mk.find_launchers(names)
    if not launcher:
        pytest.skip("no launcher by these names")
    put = mk.add_modes(src, dst, [("modes/1.mode", b"name = X\n", 0o644)], {"marker": "houdini.py", "title": "H"},
                       log=lambda m: None)
    with zipfile.ZipFile(dst) as z:
        assert z.read("pad/modes/1.mode") == b"name = X\n"
        assert "pad/old.txt" not in z.namelist()
        for n in launchers:
            assert z.read(n) != b"import os\n" and z.read(n) == put[n][0]
    with pytest.raises(mk.Refused):
        mk.add_modes(src, dst, [], {"marker": "tank.py", "title": "Tank"}, log=lambda m: None)


# ---- Pinball Brothers: the members at the end of the update ---------------------------------------------------------
def _pb_pipe(tmp_path):
    from pinball_decryptor.plugins.pb.pipeline import WritePipeline
    project = tmp_path / "project"
    (project / "etc").mkdir(parents=True)
    pipe = WritePipeline(str(tmp_path / "pbq.upd"), str(project), str(tmp_path / "out.upd"),
                         lambda *a: None, lambda *a: None, lambda *a: None, lambda *a: None)
    cfg = tmp_path / "ours.conf"
    cfg.write_text("ours")
    pipe._overlay = [("etc/pinball.conf", str(cfg), 0o644), ("game/queen/pad", None, 0o755),
                     ("game/queen/pad/padmodes.cfg", str(cfg), 0o666)]
    return pipe


def test_pb_modes_go_in_the_whole_update_once(tmp_path):
    pipe = _pb_pipe(tmp_path)
    stock = tmp_path / "s"
    (stock / "etc").mkdir(parents=True)
    (stock / "etc" / "pinball.conf").write_text("theirs")
    with tarfile.open(pipe.original_upd, "w:gz") as tf:
        tf.add(str(stock / "etc"), "./etc")
    pipe._repack({})
    with tarfile.open(pipe.output_upd) as tf:
        names = tf.getnames()
        assert names.count("./etc/pinball.conf") == 1
        assert tf.extractfile("./etc/pinball.conf").read() == b"ours"
        assert tf.getmember("./game/queen/pad").isdir()
        assert tf.getmember("./game/queen/pad/padmodes.cfg").mode == 0o666
    assert "game/queen/pad/padmodes.cfg" in pipe._sent      # a Send puts them on too


def test_pb_modes_alone_make_an_update_from_a_restore_image(tmp_path):
    pipe = _pb_pipe(tmp_path)
    pipe._pack_delta({})
    with tarfile.open(pipe.output_upd) as tf:
        assert "./game/queen/pad/padmodes.cfg" in tf.getnames()


def test_pb_modes_are_stamped_for_the_program_they_ship_with(monkeypatch, tmp_path):
    CM = staged_modes.module("pb_modes")
    m = CM.mk()
    parts = {b".text": 4, b".rodata": 4, b".data": 4}

    def sections(data):
        return dict(zip(parts, (data[:4], data[4:8], data[8:12])))
    monkeypatch.setattr(m, "_sections", sections)
    cfg = tmp_path / "padmodes.cfg"
    stock = b"CODEtextdata"
    cfg.write_text("# x\nprog 12 0\ntext 12 0\nmode\nname = prog 1\n")
    CM.retarget(str(cfg), stock, stock)
    assert "prog 12 0" in cfg.read_text()
    new = b"CODEmineDATA"
    CM.retarget(str(cfg), stock, new)
    assert cfg.read_text().splitlines()[1:3] == ["prog 12 %016x" % m.fnv64(new), "text %d %016x" % m.text_id(new)]
    with pytest.raises(m.Refused):
        CM.retarget(str(cfg), stock, b"codetextdata")


# ---- the message when a direct write has nothing to do --------------------------------------------------------------
def test_the_ssd_message_names_where_they_go():
    from pinball_decryptor.plugins.dp.pipeline import SSD_ONLY_FILES
    assert "Default settings" in SSD_ONLY_FILES and "Multi-boot" in SSD_ONLY_FILES


@pytest.mark.parametrize("label, goes", [("labyrinth-2026.01.30", "folder"), ("winchester-2026.04.29", "update")])
def test_bof_rows_follow_what_the_machine_can_take(manufacturers_by_key, monkeypatch, label, goes):
    monkeypatch.setattr(staged_modes, "label_for", lambda *_a: label)
    assert staged_modes.goes(manufacturers_by_key["bof"], "x.fun", "p") == goes


def test_a_maker_without_modes_has_no_rows(tmp_path):
    none = SimpleNamespace(key="x", capabilities=SimpleNamespace())
    assert staged_modes.pending(none, "a", str(tmp_path)) == [] and staged_modes.fingerprint(none) == ()


@pytest.mark.parametrize("only", ["clips.cfg", "sounds.cfg", "scorefeed.cfg", "lights.show", "pad_defaults.seed"])
def test_the_jjp_build_takes_a_folder_with_only_one_thing_in_it(tmp_path, only):
    """A project with only a random clip was refused: "no .mode or .stock files"."""
    from pinball_decryptor.plugins.jjp import custom_modes
    check = custom_modes.mk().check_modes
    assert any("no .mode or .stock files" in p for p in check(str(tmp_path), None)[1])
    (tmp_path / only).write_text("", encoding="utf-8")
    assert not any("no .mode or .stock files" in p for p in check(str(tmp_path), None)[1])


# ---- PAD-2438: a title.cfg that does something with no modes ----------------------------------------------------------
TITLE_CFG = ("jjp", "spooky", "pb")


def _attract(mod, label, *more):
    """Two attract items as the Attract tab keeps them, and any other title.cfg lines."""
    from pinball_decryptor.plugins.jjp import maker_attract
    clip = "one." + (maker_attract.exts(mod, label)["video_file"] or ("mp4",))[0].lstrip(".")
    d = mod.title_dir(label, seed=False)
    os.makedirs(d, exist_ok=True)
    for name in (clip, "two.png"):
        with open(os.path.join(d, name), "wb") as f:
            f.write(b"x")
    with open(os.path.join(d, "title.cfg"), "a", encoding="utf-8") as f:
        f.write("attract_every = 30\nattract_item = %s\nattract_item = two.png 8\n" % clip)
        f.writelines(line + "\n" for line in more)
    return clip


@every_maker
def test_attract_items_alone_are_a_row_and_are_written(maker, monkeypatch, tmp_path):
    mfr, mod, label, root = maker
    project = str(tmp_path / "project")
    os.makedirs(project)
    assert write_scan.title_extra_rows(mfr, project, "x.upd") == []
    assert not root.exists(), "looking at the list made a folder"
    if mfr.key not in TITLE_CFG:
        return
    from pinball_decryptor.plugins.jjp import maker_attract
    if maker_attract.why_not(mod, label):               # this title's machine can't: nothing to write
        _attract(mod, label)
        assert staged_modes.title_extras(mod, label) == []
        label = next(t["label"] for t in mod.titles() if not maker_attract.why_not(mod, t["label"]))
        monkeypatch.setattr(mod, "label_for_card", lambda path: label if path else "")
    before = staged_modes.fingerprint(mfr)
    clip = _attract(mod, label)
    assert write_scan.title_extra_rows(mfr, project, "x.upd") == [
        ("Attract: 1 clip, 1 picture", "program", write_scan.PENDING_ATTRACT, "pending")]
    assert staged_modes.anything(mod, label)
    assert staged_modes.carries(mod, label) == "attract mode items (1 clip, 1 picture)"
    assert staged_modes.fingerprint(mfr) != before
    packed = staged_modes.pack_folder(mod, label, str(tmp_path / "scratch"))
    assert os.path.isfile(os.path.join(packed, "title.cfg"))
    assert os.path.isfile(os.path.join(packed, clip))


@pytest.mark.parametrize("maker", TITLE_CFG, indirect=True)
def test_a_plain_title_cfg_is_nothing_to_write(maker):
    _mfr, mod, label, _root = maker
    d = mod.title_dir(label)
    assert os.path.isfile(os.path.join(d, "title.cfg"))
    assert staged_modes.title_extras(mod, label) == []


def test_write_to_ssd_finds_the_title_by_the_projects_sounds(monkeypatch, tmp_path):
    from pinball_decryptor.plugins import mode_sounds
    monkeypatch.setenv(ENV["jjp_modes"], str(tmp_path / "modes"))
    mod = staged_modes.module("jjp_modes")
    label = "ToyStory-v02.04"
    project = tmp_path / "project"
    project.mkdir()
    for name in sorted(mode_sounds.port_sound_names(mod.load_port(label)))[:60]:
        (project / (name + ".wav")).write_bytes(b"x")
    assert staged_modes.label_for(mod, "", str(project)) == ""        # nothing staged: not even looked for
    _attract(mod, label)
    assert staged_modes.label_for(mod, "", str(project)) == label
    assert staged_modes.label_for(mod, "unknown.iso", str(project)) == ""


@every_maker
def test_accessibility_options_alone_are_written(maker, tmp_path):
    """PAD-2438: color blind colors or spoken scores and nothing else, on every maker whose machines have them."""
    mfr, mod, label, _root = maker
    project = str(tmp_path / "project")
    os.makedirs(project)
    d = mod.title_dir(label)
    with open(os.path.join(d, "title.cfg"), "a", encoding="utf-8") as f:
        f.write("\ncolour_blind = red_green\n")
    if not getattr(mod, "has_access", lambda _l: True)(label):
        assert staged_modes.title_extras(mod, label) == []
        return
    assert staged_modes.anything(mod, label)
    assert staged_modes.carries(mod, label) == "color blind colors"
    assert write_scan.title_extra_rows(mfr, project, "x.upd") == [
        ("Accessibility: color blind colors", "program", _status(mfr, mod, label), "pending")]


def test_pinheck_has_no_accessibility_to_write(monkeypatch, tmp_path):
    monkeypatch.setenv(ENV["spooky_modes"], str(tmp_path / "modes"))
    mod = staged_modes.module("spooky_modes")
    label = next(t["label"] for t in mod.titles() if not mod.has_access(t["label"]))
    for name in os.listdir(mod.title_dir(label)):
        if name.endswith((".mode", ".stock")):
            os.remove(os.path.join(mod.title_dir(label), name))
    with open(os.path.join(mod.title_dir(label), "title.cfg"), "a", encoding="utf-8") as f:
        f.write("\ncolour_blind = red_green\n")
    assert mod.write_pad_modes(label) is None
