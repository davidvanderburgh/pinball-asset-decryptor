"""The Multi-boot tab's in-place UPDATE (item 93) - the pure layer and the decision.

The tool's contract is pinned in tools/spike2_emu/mkmulticard.py (`update --dry-run` rows,
`plan`'s `image-size free` row, inspect's `trees` block); these tests hold the tab to it: the
argv it builds (a root step is a callable resolved on the worker), what it parses and what
the size strip draws.  Everything runs without WSL; the helpers are test_multiboot_tab.py's.
"""
import pytest

from pinball_decryptor.webui import multiboot_core
from pinball_decryptor.webui.multiboot_core import (
    DRY_RUN, INSPECT_JSON, build_commands, card_size_view, measure_commands, parse_plan,
    parse_update, root_command, trees_from_inspect, update_args, update_commands,
    wsl_shell_root)

from tests.test_multiboot_tab import (  # noqa: E402
    _form, _line, _tool_words, _win)


@pytest.fixture(autouse=True)
def _no_wsl_home_probe(monkeypatch):
    monkeypatch.setattr(multiboot_core, "wsl_home", lambda: "/home/x")
    monkeypatch.setattr(multiboot_core, "wsl_account", lambda: ("x", "/home/x"))
    # an earlier test's real app may have asked this PC for the runtime, which puts "-d <name>" in every argv
    from pinball_decryptor.core import runtime
    monkeypatch.setattr(runtime, "_STATUS_CACHE", {"when": 0.0, "value": None})


# ------------------------------------------------------------------ argv
def test_update_argv_is_the_menu_flags_on_the_loaded_card(monkeypatch, tmp_path):
    _win(monkeypatch)
    form = _form(tmp_path, 2)
    card = str(tmp_path / "card.raw")
    words = _tool_words(root_command(update_args(form, card), cwd="/mnt/c/repo"))
    assert words[:4] == ["tools/spike2_emu/mkmulticard.py", "update", "--card", multiboot_core.wsl(card)]
    assert "--primary" in words and "--extra" in words
    for flag in ("--selector-dir", "--titles", "--subtitles", "--timeout", "--default", "--volume",
                 "--cache-dir", "--bypass-validation"):
        assert flag in words, flag
    assert "--dry-run" not in words and "--expect-bytes" not in words
    assert "--out" not in words and "--layout" not in words and "--force" not in words
    words = _tool_words(multiboot_core.wsl_command(update_args(form, card, dry_run=True, expect_bytes=123),
                                                  cwd="/mnt/c/repo"))
    assert "--dry-run" in words and words[words.index("--expect-bytes") + 1] == "123"
    cache = words[words.index("--cache-dir") + 1]
    assert cache.endswith("/pinball_spike2_multiboot") and not cache.startswith("~")


def test_build_and_update_run_as_root_with_the_desktop_home(monkeypatch, tmp_path):
    _win(monkeypatch)
    form = _form(tmp_path, 2)
    step = dict(build_commands(form, cwd="/mnt/c/repo"))["build"]
    assert callable(step)
    argv = step({})
    assert argv[:8] == ["wsl.exe", "-u", "root", "-e", "env", "HOME=/home/x", "bash", "-lc"]
    assert _line(argv).startswith("cd /mnt/c/repo && python3 tools/spike2_emu/mkmulticard.py build")
    cmds = update_commands(form, str(tmp_path / "c.raw"), cwd="/mnt/c/repo")
    # the selector first: update re-injects the menu program (PAD-105)
    assert [label for label, _ in cmds] == ["selector", "update", "inspect", INSPECT_JSON]
    assert callable(dict(cmds)["update"]) and not callable(dict(cmds)["inspect"])
    cmds = update_commands(form, str(tmp_path / "c.raw"), media_dir=str(tmp_path), prepare=True, cwd="/mnt/c/repo")
    assert [label for label, _ in cmds] == ["selector", "prepare", "update", "inspect", INSPECT_JSON]
    assert wsl_shell_root("echo hi") == ["wsl.exe", "-u", "root", "-e", "bash", "-lc", "echo hi"]
    monkeypatch.setattr(multiboot_core.sys, "platform", "linux")
    # a Linux desktop: the root route's argv, the desktop HOME carried (PAD-1188)
    monkeypatch.setattr(multiboot_core._root.root_session, "route", lambda: "sudo")
    assert wsl_shell_root("echo hi", "/home/x") == [
        "sudo", "-n", "env", "HOME=/home/x", "bash", "-lc", "echo hi"]


def test_a_root_step_without_a_home_fails_with_a_sentence(monkeypatch, tmp_path):
    """Only when WSL would not say WHO it logs in as - see the test below for
    the machine that has no desktop home and does not need one."""
    _win(monkeypatch)
    monkeypatch.setattr(multiboot_core, "wsl_home", lambda: None)
    monkeypatch.setattr(multiboot_core, "wsl_account", lambda: ("", ""))
    step = root_command(["x.py", "build"], cwd="/mnt/c/repo")
    with pytest.raises(RuntimeError) as e:
        step({})
    assert "WSL home" in str(e.value)


def test_a_root_default_distro_builds_with_roots_own_home(monkeypatch, tmp_path):
    """PAD-114.  A distro whose default account IS root has no desktop home
    to carry, and needs none: every other step of the run has already been
    root, so ~/spike2root means /root/spike2root here too and the build goes
    ahead.  It used to be refused with "check that WSL starts" - on a WSL
    that had just built the menu program and planned the card."""
    _win(monkeypatch)
    monkeypatch.setattr(multiboot_core, "wsl_home", lambda: None)
    monkeypatch.setattr(multiboot_core, "wsl_account", lambda: ("root", "/root"))
    argv = root_command(["x.py", "build"], cwd="/mnt/c/repo")({})
    assert argv[:8] == ["wsl.exe", "-u", "root", "-e", "env", "HOME=/root",
                        "bash", "-lc"]
    assert _line(argv) == "cd /mnt/c/repo && python3 x.py build"
    # ...and with no readable passwd row for root, no override at all:
    # `wsl -u root` sets HOME itself, to the same account's home.
    monkeypatch.setattr(multiboot_core, "wsl_account", lambda: ("root", ""))
    argv = root_command(["x.py", "build"], cwd="/mnt/c/repo")({})
    assert argv[:6] == ["wsl.exe", "-u", "root", "-e", "bash", "-lc"]


def test_measure_commands_add_the_dry_run_only_for_a_loaded_card(monkeypatch, tmp_path):
    _win(monkeypatch)
    form = _form(tmp_path, 2)
    assert [label for label, _ in measure_commands(form, None, cwd="/mnt/c/repo")] == ["plan"]
    cmds = measure_commands(form, str(tmp_path / "c.raw"), cwd="/mnt/c/repo")
    assert [label for label, _ in cmds] == ["plan", DRY_RUN]
    assert not callable(cmds[1][1]) and "--dry-run" in _tool_words(cmds[1][1])


def test_dry_run_is_not_handed_a_media_set_the_update_renders_again(monkeypatch, tmp_path):
    """PAD-202 round 2: a game added to a loaded card.  The real update
    prepares the media again first, so the media set on disk is the old
    6-image one; handing it to the dry-run made the tool refuse ("media.json
    lists 6 images; the card holds 7") and the dialog greyed the update out."""
    _win(monkeypatch)
    form = _form(tmp_path, 2, media_dir=str(tmp_path / "media"))
    card = str(tmp_path / "c.raw")
    fresh = _tool_words(measure_commands(form, card, cwd="/mnt/c/repo")[1][1])
    assert "--media-dir" in fresh                  # nothing to re-render: it is the card's
    stale = _tool_words(measure_commands(form, card, cwd="/mnt/c/repo", media_stale=True)[1][1])
    assert "--dry-run" in stale and "--media-dir" not in stale
    # the plan step is untouched either way
    assert measure_commands(form, card, cwd="/mnt/c/repo", media_stale=True)[0] ==         measure_commands(form, card, cwd="/mnt/c/repo")[0]
    # ...and what decides it: an added game is a media change
    bigger = _form(tmp_path, 3, media_dir=form.media_dir)
    assert multiboot_core.media_specs_changed(form, bigger)
    assert not multiboot_core.media_specs_changed(form, form)


# ------------------------------------------------------------------ parsing
PLAN_TEXT = (
    "image-size 0 /dev/mmcblk0p3 3490000000 turtles_pro-1_59_0.Release\n"
    "image-size 1 /dev/mmcblk0p7 4250000000 turtles_pro-1_59_0.1987\n"
    "image-size free 5500000000 room for updates in the games partitions\n"
    "image-size overhead 2254807552 boot + rootfs + data + dump + metadata\n"
    "image: 30263296 sectors = 15494807552 bytes (15.49 GB)\n"
    "  fits Stern 8G  image size 7861174272: NO (spare -7633633280)\n"
    "  fits Stern 16G image size 15494807552: YES (spare 0)\n"
    "  fits Stern 32G image size 30359420928: YES (spare 14864613376)\n")


def test_plan_output_carries_the_free_row_and_the_bands_sum_to_the_image():
    info = parse_plan(PLAN_TEXT)
    assert info["free"] == 5500000000 and len(info["sizes"]) == 2
    assert sum(s[2] for s in info["sizes"]) + info["free"] + info["overhead"] == info["bytes"]
    view = card_size_view(info)
    assert [k for _l, _b, k in view["bands"]] == ["image", "image", "free", "overhead"]
    assert sum(b for _l, b, _k in view["bands"]) == view["total"]
    assert view["head"] == "16 GB"
    assert view["detail"] == "7.74 GB of games, 5.50 GB free for updates."
    assert len(view["detail"]) <= 50
    old = parse_plan(PLAN_TEXT.replace("image-size free 5500000000 room for updates in the games partitions\n", ""))
    assert old["free"] is None
    assert card_size_view(old)["detail"].endswith("on a 16 GB card.")


def test_parse_update_reads_the_dry_run_rows():
    text = ("update-card /mnt/d/x.raw layout multi\n"
            "update-source 0 /dev/mmcblk0p3 unchanged a.raw\n"
            "update-source 1 /dev/mmcblk0p7:img1 hashed b.raw\n"
            "update-source 2 /dev/mmcblk0p7:img2 missing c.raw\n"
            "update-files 0 /dev/mmcblk0p3 0 0 keep a.raw\n"
            "update-files 1 /dev/mmcblk0p7:img1 1 65011712 sync b.raw\n"
            "update-inject yes\nupdate-size 65011712\nupdate-peak 132000000\n"
            "update-free 4100000000\nupdate-grow p7 1073741824\nupdate-fits YES\n")
    u = parse_update(text)
    assert u["bytes"] == 65011712 and u["peak"] == 132000000 and u["fits"] and u["inject"]
    assert u["files"] == {0: (0, 0, "keep"), 1: (1, 65011712, "sync")}
    assert u["grow"] == ("p7", 1073741824) and u["missing"] == [2]
    assert parse_update("")["bytes"] is None
    assert parse_update("update-grow none\nupdate-fits NO\n")["grow"] is None
    assert parse_update("update-fits NO\n")["fits"] is False


def test_trees_from_inspect_needs_a_record():
    assert trees_from_inspect({}) is None
    assert trees_from_inspect({"trees": None}) is None
    info = {"trees": {"recorded": True, "free_bytes": 5, "dirty": [], "synced": [7],
                      "images": [{"index": 0, "source_changed": False}, {"index": 1, "source_changed": True}]}}
    t = trees_from_inspect(info)
    assert t == {"free": 5, "dirty": [], "synced": [7], "changed": {0: False, 1: True}}


def test_the_footer_walks_copy_for_an_update():
    assert multiboot_core.MultibootPanel.PHASE_OF["update"] == 1
    assert multiboot_core.MultibootPanel.PHASE_OF[DRY_RUN] == 0
    assert "changed" in multiboot_core.MultibootPanel.PHASE_STATUS["update"]



def test_update_and_inject_titles_are_one_per_game_not_per_row(monkeypatch, tmp_path):
    """PAD-202: a random card over games already on the card is a ROW that
    adds no GAME.  Update and inject sent one title per row, so six games and
    one such card said 7 titles for 6 images and the tool refused the update
    ("images.conf: 7 titles / 7 subtitles / 6 media rows for 6 images") -
    'Build a fresh card' was then the only way to change anything."""
    from pinball_decryptor.webui.multiboot_core import (
        MemberRow, build_args, inject_args)
    from pinball_decryptor.webui.multiboot_core import ImageRow
    _win(monkeypatch)
    form = _form(tmp_path, 4)              # four games, five rows
    paths = [r.path for r in form.images]
    # the random card sits FIRST, so a per-row --default would name the
    # wrong image too
    form.images.insert(0, ImageRow(path="", title="RANDOM", subtitle="surprise me", keep=True,
                                   members=[MemberRow(path=p) for p in paths[1:4]]))
    card = str(tmp_path / "card.raw")

    def flag(words, name):
        return words[words.index(name) + 1]

    want = ";".join("IMG %d" % i for i in range(4))
    for argv in (update_args(form, card), inject_args(form, card), build_args(form)):
        words = _tool_words(root_command(argv, cwd="/mnt/c/repo"))
        assert flag(words, "--titles") == want, words[1]
        if "--subtitles" in words:
            assert flag(words, "--subtitles").split(";") == [""] * 4, words[1]
    # row 1 (IMG 0) highlighted: that is IMAGE 0, not 1
    form.default = 1
    for argv in (update_args(form, card), inject_args(form, card), build_args(form)):
        words = _tool_words(root_command(argv, cwd="/mnt/c/repo"))
        assert flag(words, "--default") == "0", words[1]
        assert "--default-card" not in words, words[1]
    # the random card highlighted: its CARD index goes, as build's always did
    form.default = 0
    for argv in (update_args(form, card), inject_args(form, card), build_args(form)):
        words = _tool_words(root_command(argv, cwd="/mnt/c/repo"))
        assert flag(words, "--default-card") == "0", words[1]


def test_a_random_card_on_top_sends_each_game_once_and_sits_first(monkeypatch, tmp_path):
    """PAD-202 round 3: Ben moved his random card (over the six games, which
    keep their own cards) to the top.  The primary is then row 1, but the
    image flags skipped row 0 - so the first game went as --primary AND as
    --extra, the tool counted 7 images for 6 and the update refused
    ("media.json lists 6 images; the card holds 7").  And the card's own
    place has to be said ('@0'): no flag's position is before the primary."""
    from pinball_decryptor.webui.multiboot_core import ImageRow, MemberRow, build_args
    _win(monkeypatch)
    form = _form(tmp_path, 4)
    paths = [r.path for r in form.images]
    form.images.insert(0, ImageRow(path="", title="RANDOM", keep=True,
                                   members=[MemberRow(path=p) for p in paths]))
    card = str(tmp_path / "card.raw")
    for argv in (update_args(form, card), build_args(form)):
        words = _tool_words(root_command(argv, cwd="/mnt/c/repo"))
        games = [words[i + 1] for i, w in enumerate(words) if w in ("--primary", "--extra")]
        assert games == [multiboot_core.wsl(p) for p in paths], words[1]
        assert words[words.index("--group-over") + 1] == "0-3@0|RANDOM|", words[1]
    # lower down, the flag's own place still says it, as it always did
    form.images.append(form.images.pop(0))
    words = _tool_words(root_command(update_args(form, card), cwd="/mnt/c/repo"))
    games = [words[i + 1] for i, w in enumerate(words) if w in ("--primary", "--extra")]
    assert games == [multiboot_core.wsl(p) for p in paths]
    assert words[words.index("--group-over") + 1] == "0-3|RANDOM|"


# ------------------------------------------------------------------ PAD-1386: a swapped image
def test_a_swapped_image_on_an_updatable_card_is_not_sent_to_a_fresh_build():
    """The line under the path said 'only a fresh card can carry that' for every image-list
    change - over the very card the dialog offers to update in place.  On a card with a
    record it names the update and says only the files that differ are written."""
    card = "D:/Pinball/multi/godzilla.multi.raw"
    old = multiboot_core.edit_status_text(card, [], ["an image was replaced"])
    assert "only a fresh card" in old
    new = multiboot_core.edit_status_text(card, ["title"], ["an image was replaced"], updatable=True)
    assert new.startswith("The image list changed (an image was replaced)")
    assert multiboot_core.APPLY_TICK in new and "godzilla.multi.raw" in new
    assert "fresh card" not in new and "files that differ" in new
    assert "1 menu change rides along: title." in new
    kind, text, tone, _r = multiboot_core.card_path_state(
        card, {"kind": "file"}, (), card, [], ["an image was replaced"], updatable=True)
    assert kind == "loaded" and tone == "fg" and "files that differ" in text
    kind, text, tone, _r = multiboot_core.card_path_state(
        card, {"kind": "file"}, (), card, [], ["an image was replaced"])
    assert tone == "error" and "only a fresh card" in text


def _tab(**kw):
    import types
    t = types.SimpleNamespace(_backend=types.SimpleNamespace(key="stern", update=True), _loaded_card="c.raw",
                              _card_device=None, _loaded_trees={"free": 1}, _update_info=None,
                              _busy=False, errors=[], updated=[])
    t.__dict__.update(kw)
    t._error = t.errors.append
    t._on_loaded_path = lambda: True
    t.form = lambda: "FORM"
    t._loaded_diff = lambda form: ([], ["an image was replaced"])
    t.update_card = lambda after=None: t.updated.append(after) or True
    t._updatable_in_place = lambda: multiboot_core.MultibootPanel._updatable_in_place(t)
    return t


def test_updatable_in_place_is_a_stern_file_card_with_a_record_the_tool_did_not_refuse():
    upd = multiboot_core.MultibootPanel._updatable_in_place
    assert upd(_tab())
    assert not upd(_tab(_loaded_trees=None))                    # built before the record
    assert not upd(_tab(_card_device="PhysicalDrive3"))  # read off the reader
    assert not upd(_tab(_update_info={"refused": "no room"}))
    assert not upd(_tab(_loaded_card=""))
    assert not upd(_tab(_backend=__import__("types").SimpleNamespace(key="bof", update=False)))
    # PAD-2148: a Spike 3 card built with the record updates in place too
    assert upd(_tab(_backend=__import__("types").SimpleNamespace(key="s3", update=True)))


def test_apply_hands_a_swapped_image_to_the_in_place_update():
    t = _tab()
    assert multiboot_core.MultibootPanel.apply_to_card(t, after="AFTER") is True
    assert t.updated == ["AFTER"] and t.errors == []
    t = _tab(_loaded_trees=None)
    assert multiboot_core.MultibootPanel.apply_to_card(t) is False
    assert t.updated == [] and "build a fresh card" in t.errors[0]


def test_an_update_that_first_mixes_game_versions_asks_and_then_goes_ahead(monkeypatch, tmp_path):
    """The tool refuses the mix before it writes. A yes runs the same update with the override; a no leaves the card."""
    refusal = "[card] error: the images do not all run the same GAME CODE VERSION. pass --allow-version-mismatch."
    monkeypatch.setattr(multiboot_core, "media_specs_changed", lambda a, b: False)
    monkeypatch.setattr(multiboot_core, "validate_form", lambda form: [])
    monkeypatch.setattr(multiboot_core, "update_commands", lambda form, *a, **k: form.allow_version_mismatch)
    for answer in (True, False):
        t, runs, said, asked, after = _tab(), [], [], [], []
        t.form = multiboot_core.MultibootForm
        t._loaded_form, t._run_kind = None, ""
        t._rows, t._kept_menu = [], None
        t._on_loaded_path = lambda: True
        t._apply_blockers = lambda form, prepare: []
        t.media_dir = lambda: str(tmp_path)
        t._updated_card = lambda form: t._loaded_card
        t.run_cancelled = lambda: False
        t._ok = t._write = said.append
        t._update_edit_status = lambda: None
        t._confirm_version_mismatch = lambda why, update=False: asked.append(update) or answer

        def run(allow, on_step=None, on_done=None, **_k):
            runs.append(allow)
            on_done(0, None, {}) if allow else on_done(2, "update", {"update": refusal})
            return True
        t._run_commands = run
        t.update_card = lambda **k: multiboot_core.MultibootPanel.update_card(t, **k)
        t.update_card(after=lambda: after.append(1))
        assert asked == [True] and t.errors == [] and t._update_info is None
        assert runs == ([False, True] if answer else [False]) and after == ([1] if answer else [])
        assert answer or "as it was" in said[-1]
