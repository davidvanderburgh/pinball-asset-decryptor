"""A ticked Music Mode / Edition / Image Set row with nothing behind it yet still goes on the card, with placeholder
values (Simon: "I should be able to add service menu items for these things even if they don't work because they
don't yet exist")."""
from pinball_decryptor.plugins.stern import service_menu as SM


def _tick(project, *keys):
    data = SM.load(project)
    data["on"] = list(keys)
    SM.save(project, data)


def test_unticked_rows_stay_off(tmp_path):
    assert [w[0] for w in SM.wanted(str(tmp_path))] == []


def test_ticked_rows_without_content_are_placeholders(tmp_path):
    project = str(tmp_path)
    _tick(project, "music_mode", "image_set")
    got = {w[0]: w for w in SM.wanted(project)}
    assert set(got) == {"music_mode", "image_set"}
    for key in got:
        assert got[key][1] == 1 and list(got[key][2]) == []          # Simon (2026-12-03): one value, 0
        assert got[key][3]["help_text"] == SM.PLACEHOLDER_HELP


def test_placeholder_jobs_skip_settings_the_project_has(tmp_path):
    project = str(tmp_path)
    _tick(project, "music_mode", "image_set")
    jobs = SM.placeholder_jobs(project, {"music_mode"}, lambda *a, **k: None)
    assert [j.KEY for j in jobs] == ["image_set"]
    assert all(j.placeholder for j in jobs)


def test_service_menu_tab_rows_are_always_tickable(tmp_path):
    from pinball_decryptor.webui.tabs.svcmenu import ServiceMenuTab
    project = str(tmp_path)
    _tick(project, "image_set")
    rows = {r["key"]: r for r in ServiceMenuTab._settings(object.__new__(ServiceMenuTab), project)}
    for key in SM.OFF_KEYS:
        assert rows[key]["can"] is True
    assert rows["image_set"]["on"] is True and "it shows 0" in rows["image_set"]["note"]   # Simon (2026-12-02): plain words
    # where it is made: the tick's tooltip (Simon, 2026-12-02: the line under the tick only says where it is)
    assert rows["music_mode"]["on"] is False and "Audio tab" in rows["music_mode"]["where"]


def test_an_unticked_co_op_row_offers_its_own_values(tmp_path):
    """PR #62 review: MODES AVAILABLE, DEFAULT STYLE and STYLE SELECTION left off the card still show their values
    (0 to 3, 0 to 2, 0 and 1) on the map, not the stand-ins NULL1 and NULL2."""
    import json
    import os
    from pinball_decryptor.webui.tabs import svcmenu
    p = str(tmp_path / "proj")
    os.makedirs(p)
    with open(os.path.join(p, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"coop_play": {"on": True}}, f)
    for key, n in (("alt_avail", 4), ("alt_style", 3), ("alt_pick", 2)):
        labels, _d = svcmenu._values_of(key, svcmenu._switched_off(key, p))
        assert labels == [str(i) for i in range(n)], (key, labels)
