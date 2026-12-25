"""PAD-2185 (sandro, Pinside): "I'm guessing PAD can't add score feeds to Godzilla v1.17 because it needs an update".

Godzilla 1.17 was new from Stern and the app shipped no port for it. The Score feed needs one (it sees a game's end
through it), and only the Modes tab's read of a card worked one out, so the Network tab said "The app cannot tell
which game this project is for" and Write left the feed off. Now (the port worked out on this PC for both 1.17 builds passed a full build check on the
stock cards in the emulator, and its score feed posted a game's end there):

* the Network tab starts that read itself for a build with no port, says so, and shows the boxes when it lands;
* Write works a port out itself when the feed is on and the app has none.
"""
import os

from pinball_decryptor.plugins.stern import mode_project as MP, score_feed as SF
from pinball_decryptor.webui.tabs.network import NetworkTab as NS

from tests.test_webui_modes import _card_project


# ---- the Network tab --------------------------------------------------------------------------------------------
class _Modes:
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def title_read_now(self, card):
        self.asked.append(card)
        return self.answer


class _Window:
    def __init__(self, modes):
        self.modes = modes

    def service(self, ns):
        return self.modes if ns == "modes" else None


class _Mfr:
    key, _era = "stern", "spike2"


class _Tab:
    """The Network tab's own methods on a stand-in (the real one needs a window)."""
    _online_missing, _read_new_build = NS._online_missing, NS._read_new_build
    MISSING_NO_PROJECT, MISSING_NOT_MADE, MISSING_TITLE = NS.MISSING_NO_PROJECT, NS.MISSING_NOT_MADE, NS.MISSING_TITLE
    MISSING_READING, MISSING_NO_IMAGE = NS.MISSING_READING, NS.MISSING_NO_IMAGE
    MISSING_READ_FAILED, MISSING_NO_PORT = NS.MISSING_READ_FAILED, NS.MISSING_NO_PORT

    def __init__(self, answer):
        self.mfr = _Mfr()
        self.window = _Window(_Modes(answer))


def _tab(answer):
    return _Tab(answer)


def _new_build_project(tmp_path):
    # a build the app ships no port for (as Godzilla 1.17 was): the record names it, the image is not needed here
    return str(_card_project(tmp_path / "gz", "godzilla_pro-9_99_0_spike2.Release.8G.sdcard.raw"))


def test_a_build_with_no_port_starts_the_card_read_and_says_so(tmp_path):
    t = _tab(("reading", None))
    said = t._online_missing(_new_build_project(tmp_path))
    assert said == NS.MISSING_READING % "Godzilla Pro 9.99"
    assert t._feed_reading is True
    card = t.window.modes.asked[0]
    assert card.game_dir == "godzilla_pro" and card.version.startswith("9.99")


def test_each_way_the_read_can_end_is_said_plainly(tmp_path):
    p = _new_build_project(tmp_path)
    t = _tab(("none", None))
    assert t._online_missing(p) == NS.MISSING_TITLE % (NS.MISSING_NO_IMAGE % "Godzilla Pro 9.99")
    assert t._feed_reading is False
    t = _tab(("failed", "the image is not a Spike 2 card"))
    assert t._online_missing(p) == NS.MISSING_TITLE % (
        NS.MISSING_READ_FAILED % ("Godzilla Pro 9.99", "the image is not a Spike 2 card."))

    class NoPort:
        port_path = ""
    t = _tab(("done", NoPort()))
    assert t._online_missing(p) == NS.MISSING_TITLE % (NS.MISSING_NO_PORT % "Godzilla Pro 9.99")


def test_a_folder_naming_no_card_still_says_the_app_cannot_tell(tmp_path):
    t = _tab(("reading", None))
    assert "cannot tell which game" in t._online_missing(str(tmp_path))
    assert t.window.modes.asked == []                               # nothing to read


def test_a_build_with_a_shipped_port_shows_the_boxes_at_once(tmp_path):
    p = str(_card_project(tmp_path / "gz116", "godzilla_pro-1_16_0_spike2.Release.8G.sdcard.raw"))
    t = _tab(("reading", None))
    assert t._online_missing(p) == "" and t.window.modes.asked == []


def test_the_words_are_plain():
    for text in (NS.MISSING_READING, NS.MISSING_NO_IMAGE, NS.MISSING_READ_FAILED, NS.MISSING_NO_PORT):
        assert " port" not in text                                  # a word a person cannot act on
        assert ";" not in text and "see the" not in text.lower()


# ---- the Modes tab's reader, asked by another tab ----------------------------------------------------------------
def test_title_read_now_starts_a_read_while_the_modes_tab_is_hidden(tmp_path):
    from pinball_decryptor.webui.modes_reading import TitleReadMixin, card_key
    img = tmp_path / "godzilla_pro-9_99_0.raw"
    img.write_bytes(b"x")
    card = MP.ProjectCard(str(img), "godzilla_pro", "9.99.0", "test")

    class Tab(TitleReadMixin):
        _visible = False                                            # hidden: title_read alone reads nothing
        started = []

        def _preview_on(self):
            return False

        def _start_read(self, c, key):
            self.started.append(key)
            self._read_job = {"key": key}

    t = Tab()
    t._reads, t._read_errors, t._read_job = {}, {}, None
    assert t.title_read(card) == ("none", None) and t.started == []
    assert t.title_read_now(card) == ("reading", None) and t.started == [card_key(str(img))]
    assert t.title_read_now(card) == ("reading", None) and len(t.started) == 1     # one read, followed
    t._read_job = None
    t._read_errors[card_key(str(img))] = ("cancelled", "")
    assert t.title_read_now(card) == ("reading", None) and len(t.started) == 2     # a stopped read starts again
    t._read_errors[card_key(str(img))] = ("failed", "bad card")
    assert t.title_read_now(card) == ("failed", "bad card")
    gone = MP.ProjectCard(str(tmp_path / "gone.raw"), "godzilla_pro", "9.99.0", "test")
    assert t.title_read_now(gone) == ("none", None)


# ---- Write ------------------------------------------------------------------------------------------------------
def test_write_works_the_port_out_when_the_app_has_none(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import engine as E
    p = str(tmp_path)
    SF.save(p, True, "http://192.168.1.50:8080/scores")
    monkeypatch.setattr("pinball_decryptor.plugins.stern.mode_write.host_refusal", lambda: "")
    monkeypatch.setattr(SF, "project_title", lambda project, probe=False: None)
    asked = []

    def derive(project, say=None):
        asked.append(project)
        say("Godzilla Pro 1.17")
        return "PROF"
    monkeypatch.setattr(SF, "derive_title", derive)
    monkeypatch.setattr(SF, "title_refusal", lambda prof: "" if prof == "PROF" else SF.NO_TITLE)
    said = []
    got = E._feed_for_build(p, False, lambda text, level="info": said.append((level, text)),
                            ext4_available=lambda: (True, ""))
    assert got == ("PROF", "http://192.168.1.50:8080/scores", None) and asked == [p]
    assert said[0][0] == "info" and "Godzilla Pro 1.17 is new to the app" in said[0][1]


def test_derive_title_works_out_and_remembers_the_build(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import port_derive, title_reader
    img = tmp_path / "godzilla_pro-1_16_0_spike2.Release.8G.sdcard.raw"
    img.write_bytes(b"x")
    proj = _card_project(tmp_path / "proj", img.name)
    os.replace(str(img), str(proj / img.name))
    shipped = os.path.join(MP.PORTS_DIR, "godzilla_pro-1.16.port")
    monkeypatch.setattr(title_reader, "game_program", lambda card: ("godzilla_pro", "1.16.0", b"\x7fELF"))

    class PR:
        path = shipped
    monkeypatch.setattr(port_derive, "ensure_port", lambda elf, game, version, **kw: PR())
    said = []
    prof = SF.derive_title(str(proj), say=said.append)
    assert prof is not None and prof.label == "Godzilla Pro 1.16" and said == ["Godzilla Pro 1.16"]

    PR.path = ""
    assert SF.derive_title(str(proj)) is None                       # no port worked out: the feed stays off
    assert SF.derive_title(str(tmp_path / "bare")) is None          # a folder naming no card
