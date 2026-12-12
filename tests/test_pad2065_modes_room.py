"""PAD-2065: the Modes tab on a small screen gives its room to the mode editor.

BEN's laptop (a window under 900 px tall) showed a three-line Insider Connected note, a two-row
Try it footer and five rows of buttons under the mode list, and the editor got what was left.
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
STATIC = ROOT / "pinball_decryptor" / "webui" / "static"
TAB = (STATIC / "js" / "tabs" / "modes.js").read_text(encoding="utf-8")
CSS = (STATIC / "css" / "tabs" / "modes.css").read_text(encoding="utf-8")
SHELL = (STATIC / "js" / "shell.js").read_text(encoding="utf-8")


def _list_footer():
    a = TAB.index('<div class="ft modes-list-ft">')
    return TAB[a:TAB.index("</section>`;", a)]


def test_a_900_px_height_breakpoint():
    assert re.search(r"for \(const n of \[700, 760, 900\]\) cl\.toggle\(\"bph-\" \+ n, h < n\)", SHELL)


def test_compact_notes_and_try_it_footer_under_900_px():
    for rule in ("html.bph-900 .modes-tryon { display: none; }",
                 "html.bph-900 .modes-tryon-chip { display: inline-flex; }",
                 "html.bph-900 .modes-tryhint, html.bph-900 .modes-long { display: none; }",
                 "html.bph-900 .modes-tryrow { flex-wrap: nowrap; }",
                 "html.bph-900 .modes-note-more { display: inline; }"):
        assert rule in CSS, rule
    assert re.search(r"html\.bph-900 \.modes-note:not\(\.open\) \.body-text \{[^}]*-webkit-line-clamp: 1", CSS)
    # the page only starts to scroll on a really short window, as before
    assert "html.bph-760 .modes-body { flex: 0 0 auto; }" in CSS


def test_insider_note_takes_no_room():
    # David: no banner at all; a chip on the head's line, the note's words in its tooltip
    assert "InsiderNote" not in TAB and "modes-note-fold" not in CSS
    head = TAB[TAB.index("function Head"):TAB.index("// ---", TAB.index("function Head"))]
    assert 'class="modes-insider small" tabindex="0" ...${tip(s.insider_note)}' in head and ">Insider Connected</span>" in head
    assert ".modes-insider {" in CSS


def test_list_footer_is_two_short_rows():
    ft = _list_footer()
    # co-op is one button, not a line and a button
    assert "Co-op play: ${s.coop_on" in ft and "modes-coop-style" not in ft
    acts = ft[ft.index('<div class="row modes-list-acts">'):]
    buttons = re.findall(r"<\$\{Button\}", acts)
    assert len(buttons) == 3, buttons                     # Duplicate, More, the trash icon
    assert ">Duplicate<//>" in acts and ">More<//>" in acts
    assert 'icon="trash" disabled=${!s.del_ok} title="Delete the open mode."' in acts
    for label in ("High scores…", "Rules sheet…", "Copy to…", "Save / load", "Save this mode to a file…",
                  "Save every mode to a file…", "Load modes from a file…", "Load modes from a card image…",
                  "Save a card image's modes to a file…", "Crashes of the modes you share…", "Another project…"):
        assert label in acts, label
    for rpc in ("modes.copy_to", "modes.port_to", "modes.save_file", "modes.load_file", "modes.load_card",
                "modes.save_card", "modes.maker_crashes", "modes.duplicate", "modes.delete"):
        assert 'call("%s"' % rpc in acts, rpc


def test_no_card_said_once():
    # the empty Try it on box says there is no card; the hint at the right no longer repeats it
    assert 'html`<span class="small warn-ink modes-tryhint">${NO_CARD}</span>`' not in TAB
