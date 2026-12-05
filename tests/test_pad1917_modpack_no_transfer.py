"""PAD-1917: importing a mod pack made on another game version, on a maker with no
"Transfer Mods to New Version" panel (JJP: a Harry Potter 1.26 pack into a 1.27 extract).

The warning used to send every maker to that panel, which only Stern Spike 2's Mod Pack tab
has.  Now a maker without it is told what the import does: each file goes back to its place,
and the ones the new version moved or dropped are skipped.
"""
import hashlib
import json
import os
import re
import zipfile

from pinball_decryptor.core import modpack

TRANSFER = "Transfer Mods to New Version"


def _project(folder, version, files):
    os.makedirs(folder)
    lines = []
    for rel, data in files.items():
        p = os.path.join(folder, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        lines.append("%s *./%s" % (hashlib.md5(data).hexdigest(), rel))
    # JJP's baseline is md5sum-style
    with open(os.path.join(folder, ".checksums.md5"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    pr = hashlib.sha1(version.encode()).hexdigest()
    label = "Harry Potter %s" % version
    with open(os.path.join(folder, ".pad-lineage.json"), "w", encoding="utf-8") as f:
        json.dump({"format": 1, "id": pr[:32], "stock": {"sidx": "hp", "label": label, "print": pr},
                   "source": {"print": pr, "name": "hp.iso", "status": "official", "label": label,
                              "rev": 0}, "revs": []}, f)


FILES = {"video/intro.mp4": b"stock intro", "video/dragon.mp4": b"stock dragon",
         "audio/theme.ogg": b"stock theme"}


def _pack_126_and_extract_127(tmp_path):
    old, new = str(tmp_path / "hp126"), str(tmp_path / "hp127")
    _project(old, "1.26", FILES)
    _project(new, "1.27", {k: v for k, v in FILES.items() if k != "video/dragon.mp4"})
    for rel in FILES:
        with open(os.path.join(old, *rel.split("/")), "wb") as f:
            f.write(b"mine " + rel.encode())
    pack = str(tmp_path / "mods.zip")
    modpack.export_mod_pack(old, pack)
    return pack, new


def _warnings(plan):
    return [t for lvl, t in modpack.mismatch_lines(plan) if lvl == "warning"]


def test_jjp_pack_from_the_last_version_says_what_happens_not_a_missing_panel(tmp_path):
    pack, new = _pack_126_and_extract_127(tmp_path)
    plan = modpack.inspect_mod_pack(pack, new, transfer=False)
    warn = _warnings(plan)
    assert not any(TRANSFER in w for w in warn), warn
    assert ("This pack was made from official Harry Potter 1.26, and this extract is official "
            "Harry Potter 1.27. Each file goes back to the same place it had in the pack, so any "
            "file this version moved or dropped is skipped.") in warn
    # the file 1.27 dropped is skipped and named; the rest land
    assert plan["foreign"] == ["video/dragon.mp4"]
    res = modpack.import_mod_pack(pack, new, plan=plan)
    assert sorted(res["applied"]) == ["audio/theme.ogg", "video/intro.mp4"]
    with open(os.path.join(new, "video", "intro.mp4"), "rb") as f:
        assert f.read() == b"mine video/intro.mp4"
    # JJP's file list and baseline never ride along to overwrite the new version's
    with zipfile.ZipFile(pack) as zf:
        assert not {"fl_decrypted.dat", ".checksums.md5"} & set(zf.namelist())


def test_stern_spike2_keeps_its_pointer_to_the_transfer_panel(tmp_path):
    pack, new = _pack_126_and_extract_127(tmp_path)
    warn = _warnings(modpack.inspect_mod_pack(pack, new))
    assert any(TRANSFER in w for w in warn), warn


def _bare_plan(**kw):
    plan = {"pack_lineage": None, "here_lineage": None, "names": [], "foreign": [],
            "judged": True, "manifest": {}, "pack_card": "", "here_card": ""}
    plan.update(kw)
    return plan


def test_version_and_card_name_warnings_without_the_panel():
    by_ver = _bare_plan(manifest={"version_hint": "1.58.1"},
                        here_card="turtles_pro-1_59_0.Release.8G.sdcard.raw")
    assert any(TRANSFER in w for w in _warnings(by_ver))
    by_ver["transfer"] = False
    warn = _warnings(by_ver)
    assert warn == ["This extract is 1.59.0 (Release), and the pack was made on 1.58.1. Each "
                    "file goes back to the same place it had in the pack, so any file this "
                    "version moved or dropped is skipped."]
    by_card = _bare_plan(pack_card="hp-le.iso", here_card="hp-ce.iso", transfer=False)
    warn = _warnings(by_card)
    assert warn == ["This pack was made from hp-le.iso, and this extract is hp-ce.iso. Each file "
                    "goes back to the same place it had in the pack, so only the files this "
                    "extract also has are imported."]


def test_new_warnings_are_translated():
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "pinball_decryptor", "webui", "static", "i18n")
    src = open(modpack.__file__, encoding="utf-8").read()
    keys = [re.sub(r"%s", "{}", k) for k in (
        "This pack was made from %s, and this extract is %s. Each file goes back to the same "
        "place it had in the pack, so any file this version moved or dropped is skipped.",
        "This extract is %s, and the pack was made on %s. Each file goes back to the same place "
        "it had in the pack, so any file this version moved or dropped is skipped.",
        "This pack was made from %s, and this extract is %s. Each file goes back to the same "
        "place it had in the pack, so only the files this extract also has are imported.")]
    keys.append("Files go back to the place they had in the pack, and none of those places "
                "are in this extract.")
    assert "Each file goes back" in src
    for lang in ("de", "es", "fr"):
        with open(os.path.join(root, lang + ".json"), encoding="utf-8") as f:
            cat = json.load(f)
        for k in keys:
            assert cat.get(k), (lang, k)
