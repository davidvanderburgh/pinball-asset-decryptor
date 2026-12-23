"""PR #107 review: the map's own boxes and lines can be seen on the light theme (Start menu and Service menu)."""
import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "pinball_decryptor" / "webui" / "static"


def test_the_map_root_colour_has_a_dark_value_on_the_light_theme():
    for tab in ("practice_map.js", "svcmenu.js"):
        js = (STATIC / "js" / "tabs" / tab).read_text(encoding="utf-8")
        assert 'ROOT_COLOUR = "var(--map-root, #f0f0f0)"' in js, tab
    css = (STATIC / "css" / "app.css").read_text(encoding="utf-8")
    m = re.search(r":root\.light \{[^}]*--map-root: #([0-9a-f]{6});", css)
    assert m
    assert max(int(m[1][i:i + 2], 16) for i in (0, 2, 4)) < 0x90
