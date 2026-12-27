"""PAD-2146: a Stern Spike 3 card carries the project it was built from, as a Spike 2 card does
(plugins/stern/project_on_card.py): the Spike 3 Write puts it on last, the Spike 3 Extract gives it back, and the Write
tab offers Minimum / Standard / Full for Spike 3 projects. The real card round trip is scripts/e2e_pad2146.py."""
import json
import os
from types import SimpleNamespace

import pytest

from pinball_decryptor.core import project_bundle as PB
from pinball_decryptor.plugins.stern import project_on_card as POC
from pinball_decryptor.plugins.stern import spike3, spike3_extract as X, spike3_write as W


def _project(tmp_path, level=None):
    proj = tmp_path / "project"
    proj.mkdir()
    if level:
        POC.set_level(str(proj), level)
    return proj


def _write_pipe(tmp_path, monkeypatch, level):
    proj = _project(tmp_path, level)
    src, out = tmp_path / "card.raw", tmp_path / "built.raw"
    src.write_bytes(b"original")
    monkeypatch.setattr(spike3, "is_spike3_card", lambda *a: True)
    from pinball_decryptor.core import bluetooth_card, offline_insider, ssh_card
    for mod in (ssh_card, bluetooth_card, offline_insider):
        monkeypatch.setattr(mod, "validate_request", lambda *a, **k: None)
    monkeypatch.setattr(ssh_card, "say_who_gets_in", lambda *a, **k: None)

    def write(original, assets, output, **k):
        out.write_bytes(b"built")
        W._write_record(output, original, complete=True, counts=(1, 0, 0, 0), send_ranges={})
        return (1, 0, 0, 0)
    monkeypatch.setattr(W, "write_card", write)
    monkeypatch.setattr(W.Spike3WritePipeline, "_guard_updater", lambda self, marker: "")
    done, logs = {}, []
    p = W.Spike3WritePipeline(str(src), str(proj), str(out), lambda m, lvl="info": logs.append((lvl, m)),
                              lambda *a: None, lambda *a: None, lambda ok, msg: done.update(ok=ok, msg=msg))
    return p, out, done, logs


def test_the_spike3_write_puts_the_project_on_last_and_says_so(tmp_path, monkeypatch):
    p, out, done, _logs = _write_pipe(tmp_path, monkeypatch, "standard")
    calls = []
    monkeypatch.setattr(POC, "put_on_card", lambda output, assets, **k: calls.append((output, assets)) or
                        "its settings (2 KB)")
    monkeypatch.setattr(POC, "clear_from_card", lambda *a, **k: pytest.fail("a Standard Write clears nothing"))
    p.run()
    assert done["ok"] is True and calls == [(str(out), p.assets_dir)]
    assert "The card carries its settings (2 KB)." in done["msg"]
    rec = json.load(open(str(out) + ".build.json", encoding="utf-8")) if os.path.exists(str(out) + ".build.json") \
        else __import__("pinball_decryptor.plugins.stern.engine", fromlist=["x"]).read_build_manifest(str(out))
    assert rec["original_size"] == len(b"original")         # names the original a whole-project restore asks for


def test_a_minimum_spike3_write_takes_an_earlier_project_off(tmp_path, monkeypatch):
    p, out, done, _logs = _write_pipe(tmp_path, monkeypatch, "minimum")
    cleared = []
    monkeypatch.setattr(POC, "put_on_card", lambda *a, **k: pytest.fail("Minimum puts nothing on"))
    monkeypatch.setattr(POC, "clear_from_card", lambda output, **k: cleared.append(output) or True)
    p.run()
    assert done["ok"] is True and cleared == [str(out)] and "carries" not in done["msg"]


def test_a_project_that_cannot_go_on_never_fails_the_spike3_write(tmp_path, monkeypatch):
    p, _out, done, logs = _write_pipe(tmp_path, monkeypatch, "full")

    def boom(*a, **k):
        raise OSError("no dm-crypt")
    monkeypatch.setattr(POC, "put_on_card", boom)
    p.run()
    assert done["ok"] is True
    assert any(lvl == "warning" and "written without it" in m for lvl, m in logs)


def test_the_spike3_write_hands_its_key_to_the_project_step(tmp_path, monkeypatch):
    p, out, _done, _logs = _write_pipe(tmp_path, monkeypatch, "standard")
    p.key_source = key = object()
    seen = []
    monkeypatch.setattr(POC, "put_on_card", lambda output, assets, **k: seen.append(POC._spike3_keys(output)) or "")
    p.run()
    assert seen == [key]
    POC._S3_KEYS.clear()


def _extract_pipe(tmp_path, monkeypatch, restore):
    built = tmp_path / "built.raw"
    built.write_bytes(b"built")
    done = {}
    p = X.Spike3ExtractPipeline(str(built), str(tmp_path / "out"), lambda *a, **k: None, lambda *a: None,
                                lambda *a: None, lambda ok, msg: done.update(ok=ok, msg=msg))
    p.restore_project = dict(restore, built=str(built)) if restore is not None else None
    seen = {}

    def extract_card(self):
        seen["input"] = self.input_path
        os.makedirs(self.output_dir, exist_ok=True)
        return "Extracted."
    monkeypatch.setattr(X.Spike3ExtractPipeline, "_extract_card", extract_card)

    def read(image, dst):
        seen["read"] = image
        os.makedirs(dst, exist_ok=True)
        return {}
    monkeypatch.setattr(POC, "read_from_card", read)
    return p, done, seen


def test_the_spike3_extract_restores_the_card_settings(tmp_path, monkeypatch):
    p, done, seen = _extract_pipe(tmp_path, monkeypatch, {"settings": True})
    put = []
    monkeypatch.setattr(PB, "restore_settings", lambda bundle, project, log=None: put.append(project) or 1)
    from pinball_decryptor.plugins.stern import pipeline as SP
    monkeypatch.setattr(SP, "_restore_card_modes", lambda card, project, log: put.append(("modes", card)) or 0)
    p.run()
    assert done["ok"] is True and "settings are restored" in done["msg"]
    assert seen["input"] == seen["read"] == p.input_path          # the card itself is extracted
    assert put == [p.output_dir, ("modes", p.input_path)]


def test_the_spike3_extract_restores_the_whole_project_over_the_original(tmp_path, monkeypatch):
    stock = tmp_path / "stock.raw"
    stock.write_bytes(b"stock")
    p, done, seen = _extract_pipe(tmp_path, monkeypatch, {"stock": str(stock)})
    put = []
    monkeypatch.setattr(PB, "restore_files", lambda bundle, project, log=None: put.append(project))
    p.run()
    assert done["ok"] is True and "project the card was built from is restored" in done["msg"]
    assert seen["read"].endswith("built.raw") and seen["input"] == str(stock)
    assert put == [p.output_dir]


def test_a_whole_project_restore_without_the_original_stops_before_extracting(tmp_path, monkeypatch):
    p, done, seen = _extract_pipe(tmp_path, monkeypatch, {})
    p.restore_project = {"built": p.input_path, "original_out": str(tmp_path / "o.raw")}
    p.run()
    assert done.get("ok") is False and "input" not in seen


def test_a_plain_spike3_extract_reads_no_project(tmp_path, monkeypatch):
    p, done, seen = _extract_pipe(tmp_path, monkeypatch, None)
    p.run()
    assert done["ok"] is True and "read" not in seen and done["msg"] == "Extracted."


def test_the_spike3_record_names_the_original(tmp_path):
    rec = {"spike3": True, "original": "pokemon_le-0_88_0.raw", "source_path": r"D:\x\pokemon_le-0_88_0.raw",
           "original_size": 61924705792, "complete": True}
    assert POC._original_id(rec) == {"name": "pokemon_le-0_88_0.raw", "size": 61924705792, "print": None}


def _publish(era, level, tmp_path):
    from pinball_decryptor.webui.tabs.write import WriteTab, PROJECT_FULL_SPIKE3
    proj = _project(tmp_path, level)
    state = {}
    tab = SimpleNamespace(mfr=SimpleNamespace(key="stern", current_era=era), cap=lambda c: True, _write_game=None,
                          _is_direct=lambda: False, _info_assets_dir=lambda: str(proj), set=state.update)
    WriteTab._publish_project_card(tab)
    return state, PROJECT_FULL_SPIKE3


@pytest.mark.parametrize("era", ["spike2", "spike3"])
def test_the_write_tab_offers_the_levels_on_spike2_and_spike3(era, tmp_path):
    state, s3_full = _publish(era, "full", tmp_path)
    assert state["project_card_cap"] is True and state["project_card_level"] == "full"
    full = [o for o in state["project_card_levels"] if o["value"] == "full"][0]["title"]
    assert (full == s3_full) is (era == "spike3")
    assert ("original card's bytes" in full) is (era == "spike2")


def test_the_write_tab_offers_the_one_file_levels_on_spike1(tmp_path):
    """PAD-2533: a Spike 1 card carries it as the other makers' cards do."""
    from pinball_decryptor.webui.tabs.write import PROJECT_OTHER_CARD_LEVELS
    state, _ = _publish("spike1", "standard", tmp_path)
    assert state["project_card_cap"] is True and state["project_card_media"] is False
    assert [o["title"] for o in state["project_card_levels"]] == [tip for _v, _l, tip in PROJECT_OTHER_CARD_LEVELS]
