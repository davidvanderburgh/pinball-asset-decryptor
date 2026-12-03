"""Gather the user guides into one folder for the GitHub Pages website.

The website (mkdocs.yml, built by .github/workflows/pages.yml) is the
README as its home page plus every page of docs/guide, with the
screenshots beside them.  The guides link freely into the rest of the
repository (source files, plans, tool READMEs); those pages are not part
of the site, so such a link is pointed at the file on GitHub instead.

    python scripts/build_guide_site.py [OUT_DIR]     (default build/site_src)
"""
from __future__ import annotations

import posixpath
import re
import shutil
import sys
from pathlib import Path

REPO = "davidvanderburgh/pinball-asset-decryptor"
BLOB = "https://github.com/%s/blob/main/" % REPO
TREE = "https://github.com/%s/tree/main/" % REPO

ROOT = Path(__file__).resolve().parent.parent
GUIDE = ROOT / "docs" / "guide"
SHOTS = ROOT / "docs" / "screenshots"

# A markdown link or image target, or an HTML src/href attribute.
_MD_LINK = re.compile(r"(\]\()([^)\s]+)(\))")
_HTML_ATTR = re.compile(r"""((?:src|href)=")([^"]+)(")""")
# "[← Back to the README](../../README.md)" - the site has its own menu.
_BACK_LINE = re.compile(r"^\[←[^\]]*\]\([^)]*README\.md\)\s*\n\n?", re.M)


def _site_target(src_rel: str, target: str) -> str:
    """Where ``target``, written in the repo file ``src_rel``, points on the site."""
    if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I) or target.startswith("#"):
        return target  # a web address, a mailto: or a same-page anchor
    path, sep, frag = target.partition("#")
    if not path:
        return target
    resolved = posixpath.normpath(posixpath.join(posixpath.dirname(src_rel), path))
    if resolved == "README.md":
        site = "index.md"
    elif resolved.startswith("docs/guide/") and resolved.endswith(".md"):
        site = resolved[len("docs/guide/"):]
    elif resolved.startswith("docs/screenshots/"):
        site = "screenshots/" + resolved[len("docs/screenshots/"):]
    else:
        # Outside the site: the file (or folder) on GitHub.
        base = TREE if (ROOT / resolved).is_dir() else BLOB
        return base + resolved + sep + frag
    # Every site page sits at the top of the site folder.
    return site + sep + frag


def rewrite(text: str, src_rel: str) -> str:
    def md(m):
        return m.group(1) + _site_target(src_rel, m.group(2)) + m.group(3)

    def html(m):
        return m.group(1) + _site_target(src_rel, m.group(2)) + m.group(3)

    text = _BACK_LINE.sub("", text)
    text = _MD_LINK.sub(md, text)
    return _HTML_ATTR.sub(html, text)


def build(out: Path) -> None:
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    (out / "index.md").write_text(rewrite(readme, "README.md"), encoding="utf-8")
    for page in sorted(GUIDE.glob("*.md")):
        rel = "docs/guide/" + page.name
        (out / page.name).write_text(
            rewrite(page.read_text(encoding="utf-8"), rel), encoding="utf-8")
    shutil.copytree(SHOTS, out / "screenshots")


if __name__ == "__main__":
    build(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build" / "site_src")
