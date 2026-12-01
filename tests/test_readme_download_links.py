"""The README's download links point at the version being released (PAD-1760).

The release assets carry the version in their names, so GitHub's
/releases/latest/download/<name> cannot reach them: the README's Download
section names the version instead, and the release bump rewrites it along with
__version__. This keeps the two in step, so a bump that forgets the README
fails here rather than sending users to an old build.
"""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = "https://github.com/davidvanderburgh/pinball-asset-decryptor/releases"
ASSETS = ("Windows.exe", "macOS_AppleSilicon.dmg", "macOS_Intel.dmg",
          "Linux_x86_64.AppImage")


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def _version():
    m = re.search(r'^__version__ = "([^"]+)"', _read("pinball_decryptor", "__init__.py"), re.M)
    return m.group(1)


class ReadmeDownloadLinks(unittest.TestCase):
    def test_every_asset_linked_at_the_current_version(self):
        readme, v = _read("README.md"), _version()
        for asset in ASSETS:
            url = "%s/download/v%s/Pinball_Asset_Decryptor_v%s_%s" % (REPO, v, v, asset)
            self.assertIn(url, readme, "README Download section lacks " + asset)
        self.assertIn("%s/tag/v%s" % (REPO, v), readme)

    def test_no_link_left_at_another_version(self):
        readme, v = _read("README.md"), _version()
        stale = {m for m in re.findall(r"releases/(?:download|tag)/v([\d.]+)", readme) if m != v}
        self.assertFalse(stale, "README links an old version: %s (bump it to %s)" % (sorted(stale), v))

    def test_download_section_comes_first(self):
        readme = _read("README.md")
        self.assertEqual(re.findall(r"^## (.+)$", readme, re.M)[0], "Download")


if __name__ == "__main__":
    unittest.main()
