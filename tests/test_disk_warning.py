"""DragonRR (2026-12-05): "when PAD is using 50Gb or more then it should pop up a warning which the user can dismiss or
take them to manage disk space. In the settings panel - let the user turn this warning off. If the user dismisses the
warning, warn them again in 50gb steps. In the settings panel - let the user choose the warning steps via a text input
box 3 characters max in GB"."""
import threading

import pytest

from pinball_decryptor.core import disk_warning as DW
from pinball_decryptor.webui import shellx_disk as SD

GB = DW.GB


@pytest.fixture(autouse=True)
def _state(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_DISK_WARNING_STATE", str(tmp_path / "disk_warning.json"))


def test_on_by_default_at_50_gb():
    assert DW.enabled() and DW.step_gb() == 50
    assert DW.due(49 * GB) == 0
    assert DW.due(50 * GB) == 50
    assert DW.due(137 * GB) == 100


def test_a_dismissal_waits_for_the_next_step():
    DW.dismiss(DW.due(62 * GB))
    assert DW.due(62 * GB) == 0 and DW.due(99 * GB) == 0
    assert DW.due(100 * GB) == 100
    DW.dismiss(100)
    assert DW.due(149 * GB) == 0 and DW.due(150 * GB) == 150


def test_space_given_back_lets_it_warn_again():
    DW.dismiss(100)
    DW.settle(70 * GB)                  # cleaned up to 70 GB
    assert DW.due(70 * GB) == 0         # 50 was passed before: not again
    assert DW.due(100 * GB) == 100      # passing 100 again warns again
    DW.settle(20 * GB)
    assert DW.due(50 * GB) == 50


def test_turned_off():
    DW.set_enabled(False)
    assert DW.due(500 * GB) == 0
    DW.set_enabled(True)
    assert DW.due(500 * GB) == 500


@pytest.mark.parametrize("text, kept", [
    ("25", 25), (" 100 ", 100), ("999", 999), ("1", 1),
    ("0", None), ("1000", None), ("", None), ("5o", None), ("-5", None), ("2.5", None), (None, None)])
def test_the_step_box(text, kept):
    assert DW.set_step(text) == kept
    assert DW.step_gb() == (kept or 50)


def test_a_new_step_counts_from_scratch():
    DW.dismiss(100)
    DW.set_step("20")
    assert DW.due(45 * GB) == 40


def test_used_counts_the_disk_files_and_temp(monkeypatch):
    from pinball_decryptor.core import disk_giveback
    monkeypatch.setattr(disk_giveback, "disks", lambda: [{"size": 40 * GB}, {"size": 8 * GB}])
    assert DW.used_bytes(3 * GB) == 51 * GB


class _Dialogs:
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def message(self, icon, title, message, buttons, default=None, detail=None):
        self.asked.append((title, message, [b["id"] for b in buttons], detail))
        return self.answer


class _Loop:
    def __init__(self):
        self.posted = []

    def post(self, fn, *a):
        self.posted.append(fn)


class _Ctx:
    def __init__(self, answer):
        self.dialogs, self.loop = _Dialogs(answer), _Loop()


class _Svc(SD.DiskMixin):
    def __init__(self, answer):
        self.ctx = _Ctx(answer)
        self.opened = []
        self._disk = None

    def _open_dialog(self, name, **props):
        self.opened.append(name)

    def publish_settings_items(self):
        pass

    def set(self, **kw):
        pass


def _run(svc, used):
    started = []
    real = threading.Thread

    def thread(target, args=(), **kw):
        started.append(1)
        target(*args)
        return real(target=lambda: None)
    try:
        threading.Thread = thread
        svc.disk_warn_check(used)
    finally:
        threading.Thread = real
    return bool(started)


@pytest.mark.parametrize("answer", ["dismiss", "manage", None])
def test_the_question_and_its_answers(answer):
    svc = _Svc(answer)
    assert _run(svc, 63 * GB)
    title, message, buttons, detail = svc.ctx.dialogs.asked[0]
    assert buttons == ["manage", "dismiss"]
    assert message == "PAD is using 63 GiB of this PC's disk space."
    assert "100 GiB" in detail
    # any answer (closing the box too) counts as seen: no second question until 100 GB
    assert not _run(svc, 70 * GB)
    assert _run(svc, 101 * GB)
    for fn in svc.ctx.loop.posted:
        fn()
    assert svc.opened == (["disk_space"] * 2 if answer == "manage" else [])


def test_no_question_when_off():
    DW.set_enabled(False)
    svc = _Svc("dismiss")
    assert not _run(svc, 300 * GB)


def test_the_settings_rpc():
    svc = _Svc("dismiss")
    assert svc.disk_warn_set(on=False)["warn_on"] is False
    assert svc.disk_warn_set(step="75")["warn_step"] == 75
    assert svc.disk_warn_set(step="abc")["warn_step"] == 75
    assert svc.disk_warn_set(on=True)["warn_on"] is True


@pytest.mark.parametrize("code", ("de", "es", "fr"))
def test_the_warning_reads_in_every_language(code):
    """Manage disk space reads in German, Spanish and French (PAD-1756);
    the warning's words, the row and the gear submenu do too."""
    from pinball_decryptor.webui import i18n
    from pinball_decryptor.webui.tabs import shell_extras
    cat = i18n.catalog(code)
    texts = [
        "PAD is using a lot of disk space",
        "PAD is using %s of this PC's disk space." % DW.gb_text(176 * GB),
        SD.disk_warn_detail(150, 50),
        SD.WARN_NOTE,
        "Warn when PAD uses a lot of disk space", "Warn every", "GiB",
        "Disk space warning", shell_extras.DISK_WARNING_TIP % 50,
        "Warn every %d GiB…" % 50, "Change the step in Manage disk space.",
        "Manage disk space…", "Dismiss",
    ]
    left = [t for t in texts if cat.lookup(t) is None]
    assert not left, left
    got = cat.lookup(SD.disk_warn_detail(150, 50))
    assert "150" in got and "200" in got
