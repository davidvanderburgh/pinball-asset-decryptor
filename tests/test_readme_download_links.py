"""The README's download links always reach a real installer (PAD-1760).

The README links fixed, version-free names in the `installers` prerelease,
which every release build keeps on its newest file
(.github/scripts/mirror_latest_installers.py). These check that the README
links exactly the names that script makes, never a versioned file, and that
the script keeps a working file behind every name: a late build of an older
release never replaces a newer one, a missing platform keeps its last copy,
the swap deletes the old copy only once the new one is fully up, and a resync
after a yanked release goes back to the newest published file per platform.
"""
import importlib.util
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, ".github", "scripts", "mirror_latest_installers.py")
FIXED = "https://github.com/davidvanderburgh/pinball-asset-decryptor/releases/download/installers/"
PLATFORMS = ("Windows.exe", "macOS_AppleSilicon.dmg", "macOS_Intel.dmg", "Linux_x86_64.AppImage")

_spec = importlib.util.spec_from_file_location("mirror_latest_installers", SCRIPT)
mli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mli)


def _readme():
    with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
        return f.read()


def _file(v, platform):
    return "Pinball_Asset_Decryptor_v%s_%s" % (v, platform)


class FakeGH:
    """GitHub releases in memory, logging every write in order."""

    def __init__(self, releases=None):
        self.rels = {}
        self.next_id = 1
        self.calls = []
        self.uploaded_bytes = {}
        for tag, names, extra in releases or []:
            self.add(tag, names, **extra)

    def add(self, tag, names, draft=False, prerelease=False):
        self.rels[tag] = {"tag_name": tag, "draft": draft, "prerelease": prerelease, "assets": []}
        for n in names:
            self._put(tag, n, n.encode())

    def _put(self, tag, name, data, label=""):
        a = {"id": self.next_id, "name": name, "label": label, "state": "uploaded"}
        self.next_id += 1
        self.rels[tag]["assets"] = [x for x in self.rels[tag]["assets"] if x["name"] != name] + [a]
        self.uploaded_bytes[a["id"]] = data
        return a

    def release(self, tag):
        return self.rels.get(tag)

    def releases(self):
        return list(self.rels.values())

    def create_prerelease(self, tag, title, notes):
        self.calls.append(("create", tag))
        self.add(tag, [], prerelease=True)

    def upload(self, tag, path):
        with open(path, "rb") as f:
            self._put(tag, os.path.basename(path), f.read())
        self.calls.append(("upload", os.path.basename(path)))

    def download(self, tag, name, dest):
        a = next(x for x in self.rels[tag]["assets"] if x["name"] == name)
        p = os.path.join(dest, name)
        with open(p, "wb") as f:
            f.write(self.uploaded_bytes[a["id"]])
        return p

    def delete_asset(self, asset_id):
        for r in self.rels.values():
            for a in r["assets"]:
                if a["id"] == asset_id:
                    self.calls.append(("delete", a["name"]))
            r["assets"] = [a for a in r["assets"] if a["id"] != asset_id]

    def rename_asset(self, asset_id, name, label):
        for r in self.rels.values():
            for a in r["assets"]:
                if a["id"] == asset_id:
                    self.calls.append(("rename", a["name"], name))
                    a.update(name=name, label=label)

    def served(self, fixed):
        """What a click on the README link downloads: (version, bytes) or None."""
        for a in self.rels.get("installers", {}).get("assets", []):
            if a["name"] == fixed:
                return mli.label_version(a), self.uploaded_bytes[a["id"]]
        return None


class ReadmeLinks(unittest.TestCase):
    def test_download_section_comes_first(self):
        self.assertEqual(re.findall(r"^## (.+)$", _readme(), re.M)[0], "Download")

    def test_every_platform_linked_by_its_fixed_name(self):
        readme = _readme()
        for p in PLATFORMS:
            fixed = mli.fixed_name(_file("1.2.3", p))
            self.assertEqual(fixed, "Pinball_Asset_Decryptor_" + p)
            self.assertIn(FIXED + fixed, readme)

    def test_no_link_names_a_version(self):
        readme = _readme()
        self.assertFalse(re.findall(r"releases/(?:download|tag)/v\d", readme))
        self.assertFalse(re.findall(r"Pinball_Asset_Decryptor_v\d", readme))
        self.assertIn("releases/latest)", readme)


class Mirror(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp()
        self.log = []

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _local(self, v, platform, data=None):
        p = os.path.join(self.tmp, _file(v, platform))
        with open(p, "wb") as f:
            f.write(data or ("%s %s" % (v, platform)).encode())
        return p

    def test_only_installer_files_have_fixed_names(self):
        self.assertIsNone(mli.fixed_name("Pinball_Asset_Decryptor_v1.2.3_Windows.delta.pack"))
        self.assertIsNone(mli.fixed_name("Pinball_Asset_Decryptor_v1.2.3_Windows.delta.json.gz"))
        self.assertIsNone(mli.fixed_name("Pinball_Asset_Decryptor_Windows.exe"))

    def test_first_copy_makes_the_prerelease(self):
        gh = FakeGH()
        self.assertEqual(mli.mirror(gh, self._local("1.2.3", "Windows.exe"), log=self.log.append), "mirrored")
        self.assertEqual(gh.calls[0], ("create", "installers"))
        self.assertTrue(gh.rels["installers"]["prerelease"])
        self.assertEqual(gh.served("Pinball_Asset_Decryptor_Windows.exe"),
                         ("1.2.3", b"1.2.3 Windows.exe"))

    def test_newer_build_swaps_in_old_deleted_only_after_upload(self):
        gh = FakeGH()
        mli.mirror(gh, self._local("1.2.3", "Windows.exe"), log=self.log.append)
        gh.calls.clear()
        mli.mirror(gh, self._local("1.2.4", "Windows.exe"), log=self.log.append)
        fixed = "Pinball_Asset_Decryptor_Windows.exe"
        self.assertEqual(gh.calls, [("upload", "next_" + fixed), ("delete", fixed),
                                    ("rename", "next_" + fixed, fixed)])
        self.assertEqual(gh.served(fixed)[0], "1.2.4")
        self.assertEqual([a["name"] for a in gh.rels["installers"]["assets"]], [fixed])

    def test_late_build_of_an_older_release_is_left_out(self):
        gh = FakeGH()
        mli.mirror(gh, self._local("1.3.0", "macOS_Intel.dmg"), log=self.log.append)
        self.assertEqual(mli.mirror(gh, self._local("1.2.9", "macOS_Intel.dmg"), log=self.log.append),
                         "skipped")
        self.assertEqual(gh.served("Pinball_Asset_Decryptor_macOS_Intel.dmg")[0], "1.3.0")

    def test_platform_with_no_new_build_keeps_its_last_copy(self):
        gh = FakeGH()
        for p in PLATFORMS:
            mli.mirror(gh, self._local("1.2.3", p), log=self.log.append)
        for p in ("Windows.exe", "Linux_x86_64.AppImage", "macOS_Intel.dmg"):   # no Apple Silicon
            mli.mirror(gh, self._local("1.2.4", p), log=self.log.append)
        self.assertEqual(gh.served("Pinball_Asset_Decryptor_macOS_AppleSilicon.dmg")[0], "1.2.3")
        self.assertEqual(gh.served("Pinball_Asset_Decryptor_Windows.exe")[0], "1.2.4")

    def test_resync_after_a_yank_goes_back_to_the_newest_published(self):
        win, arm = "Windows.exe", "macOS_AppleSilicon.dmg"
        gh = FakeGH([
            ("v1.2.2", [_file("1.2.2", win), _file("1.2.2", arm)], {}),
            ("v1.2.3", [_file("1.2.3", win)], {}),                     # its Apple build failed
            ("v1.2.5", [_file("1.2.5", win), _file("1.2.5", arm)], {"draft": True}),
            ("payloads-9", ["qemu-arm"], {"prerelease": True}),
        ])
        mli.mirror(gh, self._local("1.2.4", win), log=self.log.append)   # v1.2.4 then yanked
        mli.resync(gh, log=self.log.append)
        self.assertEqual(gh.served("Pinball_Asset_Decryptor_Windows.exe"),
                         ("1.2.3", _file("1.2.3", win).encode()))
        self.assertEqual(gh.served("Pinball_Asset_Decryptor_macOS_AppleSilicon.dmg")[0], "1.2.2")
        names = sorted(a["name"] for a in gh.rels["installers"]["assets"])
        self.assertEqual(names, ["Pinball_Asset_Decryptor_Windows.exe",
                                 "Pinball_Asset_Decryptor_macOS_AppleSilicon.dmg"])

    def test_resync_leaves_current_copies_and_clears_a_half_swap(self):
        win = "Windows.exe"
        gh = FakeGH([("v1.2.3", [_file("1.2.3", win)], {})])
        mli.resync(gh, log=self.log.append)
        gh._put("installers", "next_Pinball_Asset_Decryptor_Windows.exe", b"junk")
        gh.calls.clear()
        self.assertEqual(mli.resync(gh, log=self.log.append),
                         {"Pinball_Asset_Decryptor_Windows.exe": "kept"})
        self.assertEqual(gh.calls, [("delete", "next_Pinball_Asset_Decryptor_Windows.exe")])


class FirstRun(unittest.TestCase):
    def test_first_build_after_this_lands_fills_every_platform(self):
        import tempfile, shutil
        gh = FakeGH([("v1.2.3", [_file("1.2.3", p) for p in PLATFORMS], {})])
        tmp = tempfile.mkdtemp()
        try:
            local = os.path.join(tmp, _file("1.2.4", "Linux_x86_64.AppImage"))
            with open(local, "wb") as f:
                f.write(b"new")
            orig, mli.GH = mli.GH, lambda: gh
            try:
                self.assertEqual(mli.main(["v1.2.4", local]), 0)
            finally:
                mli.GH = orig
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self.assertEqual(gh.served("Pinball_Asset_Decryptor_Linux_x86_64.AppImage"), ("1.2.4", b"new"))
        for p in ("Windows.exe", "macOS_AppleSilicon.dmg", "macOS_Intel.dmg"):
            self.assertEqual(gh.served("Pinball_Asset_Decryptor_" + p)[0], "1.2.3")


class WindowsBash(unittest.TestCase):
    """PAD-2026: the Windows build ran WSL's bash.exe, so its copy never landed."""

    ENV = {"SystemRoot": r"C:\Windows", "ProgramFiles": r"C:\Program Files",
           "PATH": r"C:\Windows\system32;C:\Windows;"
                   r"C:\Users\r\AppData\Local\Microsoft\WindowsApps;"
                   r"C:\Program Files\Git\bin;C:\tools"}

    def test_skips_the_wsl_launcher_for_git_bash(self):
        found = {r"C:\Windows\system32\bash.exe", r"C:\Program Files\Git\bin\bash.exe",
                 r"C:\Users\r\AppData\Local\Microsoft\WindowsApps\bash.exe"}
        self.assertEqual(mli.bash_exe(self.ENV, found.__contains__, windows=True),
                         r"C:\Program Files\Git\bin\bash.exe")

    def test_git_install_folder_when_not_on_path(self):
        env = dict(self.ENV, PATH=r"C:\Windows\system32")
        found = {r"C:\Windows\system32\bash.exe", r"C:\Program Files\Git\bin\bash.exe"}
        self.assertEqual(mli.bash_exe(env, found.__contains__, windows=True),
                         r"C:\Program Files\Git\bin\bash.exe")

    def test_no_git_bash_is_an_error_not_wsl(self):
        with self.assertRaises(RuntimeError):
            mli.bash_exe(self.ENV, {r"C:\Windows\system32\bash.exe"}.__contains__, windows=True)

    def test_elsewhere_and_override(self):
        self.assertEqual(mli.bash_exe({}, lambda p: False, windows=False), "bash")
        self.assertEqual(mli.bash_exe({"ATTACH_BASH": "/x/bash"}, lambda p: False, windows=True),
                         "/x/bash")

    def test_upload_failure_says_what_the_script_said(self):
        import subprocess
        gh = mli.GH()
        orig = subprocess.run
        subprocess.run = lambda *a, **k: subprocess.CompletedProcess(
            a[0], 1, "::error::x.exe: not attached after 5 attempts\n", "")
        try:
            with self.assertRaisesRegex(RuntimeError, "not attached after 5 attempts"):
                gh._run(["bash", "attach_release_asset.sh", "installers", "x.exe"])
        finally:
            subprocess.run = orig


class Workflows(unittest.TestCase):
    def test_every_release_build_copies_its_installer(self):
        for fn, globs in (("release.yml", ("*.exe", "*.dmg", "*.AppImage")),
                          ("release-intel-mac.yml", ("*.dmg",))):
            with open(os.path.join(ROOT, ".github", "workflows", fn), encoding="utf-8") as f:
                text = f.read()
            for g in globs:
                self.assertIn('python .github/scripts/mirror_latest_installers.py '
                              '"$GITHUB_REF_NAME" installer/Output/' + g, text, fn)
            self.assertEqual(text.count("mirror_latest_installers.py"),
                             text.count("continue-on-error: true\n        timeout-minutes: 10\n"
                                        "        shell: bash\n        env:\n"
                                        "          GH_TOKEN: ${{ github.token }}\n"
                                        "        run: python .github/scripts/mirror_latest"),
                             "%s: a copy step may fail the build" % fn)


if __name__ == "__main__":
    unittest.main()
