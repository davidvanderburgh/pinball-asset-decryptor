"""PAD-1702: the Video modes tab's Delete - a video mode gone, after asking, and nothing else with it."""

from tests import stern_cards
import json
import os

from pinball_decryptor.core.video_mode import document as D

CARD = stern_cards.card(r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw")
WONKA = "Wonka-v03.03"
SCOOBY = "scooby_doo-2025.12.01.09"


def _project(path):
    os.makedirs(os.path.join(path, "modes"))
    with open(os.path.join(path, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD)}, f)
    return path


def test_stern_delete_asks_then_takes_only_that_mode(tmp_path):
    from tests.webui_harness import web_app
    from pinball_decryptor.plugins.stern import mode_project as MP
    project = _project(str(tmp_path / "proj"))
    form = os.path.join(project, "modes", "kaiju")          # a form mode's folder: never Delete's business
    os.makedirs(form)
    with open(os.path.join(form, MP.MODE_FILE), "w", encoding="utf-8") as f:
        f.write("{}")
    with open(os.path.join(form, D.FILE_NAME), "w", encoding="utf-8") as f:
        f.write("{}")
    with web_app(tmp_path / "app", mfr="stern") as w:
        w.run(lambda: w.window.write_assets_var.set(project))
        w.drain()
        assert w.call("vmodes.refresh") is True
        keep = w.call("vmodes.new_mode", "Kaiju Dodge", None, "night-harbour")
        gone = w.call("vmodes.new_mode", "Test Mode", None, None)
        assert w.state("vmodes")["slug"] == gone
        # No: nothing changes
        w.answers.append("no")
        assert w.call("vmodes.delete_mode", gone) is False
        assert os.path.isdir(os.path.join(project, "modes", gone))
        # Yes: its folder gone, the other video mode opened, the form mode untouched
        w.answers.append("yes")
        assert w.call("vmodes.delete_mode", gone) is True
        assert not os.path.exists(os.path.join(project, "modes", gone))
        assert os.path.isfile(os.path.join(project, "modes", keep, D.FILE_NAME))
        st = w.state("vmodes")
        slugs = [m["slug"] for m in st["modes"]]
        assert gone not in slugs and keep in slugs and st["slug"] in slugs
        # a slug that is not a video mode, or reaches out of the folder, deletes nothing
        assert w.call("vmodes.delete_mode", "kaiju", False) is False
        assert w.call("vmodes.delete_mode", "..", False) is False
        assert w.call("vmodes.delete_mode", "../modes", False) is False
        assert os.path.isfile(os.path.join(form, MP.MODE_FILE))
        # the last one: the tab says none are left
        assert w.call("vmodes.delete_mode", keep, False) is True
        assert [m["slug"] for m in w.state("vmodes")["modes"]] == ["kaiju"]


def test_jjp_delete_takes_the_mode_that_plays_it(tmp_path, monkeypatch):
    from tests.webui_harness import web_app
    from pinball_decryptor.plugins.jjp import custom_modes as CM
    from pinball_decryptor.plugins.jjp import video_modes as JV
    monkeypatch.setenv("PAD_JJP_MODES_DIR", str(tmp_path / "jjp_modes"))
    with web_app(tmp_path / "app") as w:
        vm = w.window.service("vmodes")
        w.run(lambda: vm.use_jjp(WONKA))
        w.drain()
        slug = w.run(lambda: vm.new_mode("Tug of War", "tug"))
        w.drain()
        fn = JV.mode_file_of(WONKA, slug)
        assert fn and os.path.isfile(JV.doc_path(WONKA, slug))
        JV.refresh(WONKA)
        assert JV.machine_files(WONKA, slug)
        assert w.run(lambda: vm.delete_mode(slug, False)) is True
        w.drain()
        assert not os.path.exists(JV.doc_dir(WONKA, slug))
        assert not JV.machine_files(WONKA, slug)
        assert fn not in CM.mode_files(WONKA)
        assert w.state("vmodes")["modes"] == []


def test_spooky_delete_takes_the_mode_that_plays_it(tmp_path, monkeypatch):
    from tests.webui_harness import web_app
    from pinball_decryptor.plugins.spooky import custom_modes as SM
    from pinball_decryptor.plugins.spooky import video_modes as SV
    monkeypatch.setenv("PAD_SPOOKY_MODES_DIR", str(tmp_path / "spooky_modes"))
    with web_app(tmp_path / "app") as w:
        vm = w.window.service("vmodes")
        w.run(lambda: vm.use_spooky(SCOOBY))
        w.drain()
        slug = w.run(lambda: vm.new_mode("Tug of War", "tug"))
        w.drain()
        fns = [f for f in SM.mode_files(SCOOBY) if SM.read_mode(SCOOBY, f).get("video_mode") == slug]
        assert fns and os.path.isfile(SV.doc_path(SCOOBY, slug))
        assert w.run(lambda: vm.delete_mode(slug, False)) is True
        w.drain()
        assert not os.path.exists(SV.doc_dir(SCOOBY, slug))       # Spooky's own mode delete left this behind
        assert not [f for f in SM.mode_files(SCOOBY) if SM.read_mode(SCOOBY, f).get("video_mode") == slug]
        assert w.state("vmodes")["modes"] == []
