"""Keep the README's download links always working (PAD-1760).

The release assets carry their version in their names
(Pinball_Asset_Decryptor_v1.692.0_Windows.exe), so a link to one goes stale
with the next release, and GitHub's /releases/latest/download/<name> cannot
reach them. A link to a versioned file would also break for minutes on every
release: a release goes live at its FIRST asset (/release step 9b), and the
other platforms' files land minutes later, or never when a build fails (some
releases have no Apple Silicon DMG).

So the README links into one fixed PRERELEASE, tag `installers`, which holds
one copy of each installer under a name with no version:

    Pinball_Asset_Decryptor_Windows.exe
    Pinball_Asset_Decryptor_macOS_AppleSilicon.dmg
    Pinball_Asset_Decryptor_macOS_Intel.dmg
    Pinball_Asset_Decryptor_Linux_x86_64.AppImage

Each build job runs this right after attaching its file to the real release,
and the file is swapped in: uploaded beside the old copy as next_<name>, then
the old copy deleted and the new one renamed in its place, so the name is
missing only for the one API call between the two. A file older than the one
already there (a late Intel Mac build of the previous release, a rerun of an
old job) is left out, and a build that fails leaves the previous good copy.
Each copy's label says the version it came from, which is how "older" is told.

It is a PRERELEASE because it must never be "Latest": every installed app asks
for the latest release and compares that tag with its own version
(payloads.yml says why --latest=false is not enough). The updaters skip
prereleases.

    mirror_latest_installers.py TAG FILE...   after a build: swap FILE in
    mirror_latest_installers.py --resync      re-pick every copy from the
        published releases (the newest one carrying each platform's file):
        the first time, and after a yanked release
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

RELEASE = os.environ.get("MIRROR_RELEASE", "installers")
REPO = os.environ.get("GITHUB_REPOSITORY") or "davidvanderburgh/pinball-asset-decryptor"
HERE = os.path.dirname(os.path.abspath(__file__))
STAGING = "next_"

#: a release's installer file: name, version, platform part
VERSIONED = re.compile(
    r"^(Pinball_Asset_Decryptor)_v(\d+(?:\.\d+)*)_"
    r"(Windows\.exe|macOS_AppleSilicon\.dmg|macOS_Intel\.dmg|Linux_x86_64\.AppImage)$")
LABEL_VERSION = re.compile(r"\(v(\d+(?:\.\d+)*)\)\s*$")

NOTES = ("The newest installer for each platform, under a fixed name, so the "
         "README's download links always work. Every file here is a copy of one "
         "attached to a numbered release; its label says which. Use the numbered "
         "releases for release notes.")


def fixed_name(name):
    """The version-free name of a release's installer file, or None."""
    m = VERSIONED.match(name)
    return m and "%s_%s" % (m.group(1), m.group(3))


def version_of(name):
    m = VERSIONED.match(name)
    return m and m.group(2)


def vkey(v):
    return tuple(int(x) for x in v.split("."))


def label_version(asset):
    m = LABEL_VERSION.search(asset.get("label") or "")
    return m and m.group(1)


def _asset(release, name):
    for a in (release or {}).get("assets", []):
        if a["name"] == name:
            return a
    return None


def bash_exe(environ=None, isfile=os.path.isfile, windows=None):
    """The bash to run attach_release_asset.sh with.

    PAD-2026: on Windows a bare "bash" is found by CreateProcess, which looks
    in System32 BEFORE the PATH, so it ran C:\\Windows\\System32\\bash.exe, the
    WSL launcher, which fails at once on a runner with no Linux installed.
    Every Windows mirror since PAD-1760 failed that way in about a second,
    and the README's Windows link went dead. So on Windows this is Git Bash:
    the first bash.exe on the PATH outside the Windows folder, else the one
    beside git, else Git's usual install folder.
    """
    env = os.environ if environ is None else environ
    if env.get("ATTACH_BASH"):
        return env["ATTACH_BASH"]
    if not (os.name == "nt" if windows is None else windows):
        return "bash"
    windir = (env.get("SystemRoot") or env.get("WINDIR") or r"C:\Windows").lower().rstrip("\\")
    candidates = []
    for d in (env.get("PATH") or "").split(";"):          # a Windows PATH
        d = d.strip().strip('"')
        low = d.lower()
        if not d or low == windir or low.startswith(windir + "\\") or "windowsapps" in low:
            continue
        candidates.append(d.rstrip("\\/") + "\\bash.exe")
    for root in (env.get("ProgramFiles"), env.get("ProgramW6432"), r"C:\Program Files"):
        if root:
            candidates.append(root.rstrip("\\/") + "\\Git\\bin\\bash.exe")
    for c in candidates:
        if isfile(c):
            return c
    raise RuntimeError("no Git Bash found to run attach_release_asset.sh "
                       "(System32's bash.exe is WSL, not Git Bash)")


class GH:
    """The GitHub calls, through the gh CLI (tests swap in a fake)."""

    def __init__(self, repo=REPO):
        self.repo = repo
        self.env = dict(os.environ, GH_REPO=repo)

    def _run(self, args, check=True):
        p = subprocess.run(args, env=self.env, capture_output=True, text=True,
                           errors="replace")
        if check and p.returncode:
            # the attach script reports on stdout (::warning:: lines), so a
            # failure with only stderr said nothing (PAD-2026)
            said = "\n".join(s.strip() for s in (p.stdout or "", p.stderr or "") if s.strip())
            raise RuntimeError("%s failed (%d): %s" % (" ".join(args[:3]), p.returncode,
                                                         said[-1500:] or "no output"))
        return p

    def release(self, tag):
        p = self._run(["gh", "api", "repos/%s/releases/tags/%s" % (self.repo, tag)], check=False)
        return json.loads(p.stdout) if p.returncode == 0 else None

    def releases(self):
        return json.loads(self._run(
            ["gh", "api", "repos/%s/releases?per_page=100" % self.repo]).stdout)

    def create_prerelease(self, tag, title, notes):
        self._run(["gh", "release", "create", tag, "--prerelease", "--target", "main",
                   "--title", title, "--notes", notes], check=False)

    def upload(self, tag, path):
        # bounded, retried, and keeps a fully uploaded copy (see that script)
        # forward slashes: the script's `basename` must see the file's name
        script = os.path.join(HERE, "attach_release_asset.sh").replace("\\", "/")
        self._run([bash_exe(), script, tag, path.replace("\\", "/")])

    def download(self, tag, name, dest):
        self._run(["gh", "release", "download", tag, "--pattern", name, "--dir", dest,
                   "--clobber"])
        return os.path.join(dest, name)

    def delete_asset(self, asset_id):
        self._run(["gh", "api", "-X", "DELETE",
                   "repos/%s/releases/assets/%s" % (self.repo, asset_id)])

    def rename_asset(self, asset_id, name, label):
        self._run(["gh", "api", "-X", "PATCH", "repos/%s/releases/assets/%s" % (self.repo, asset_id),
                   "-f", "name=" + name, "-f", "label=" + label])


def ensure_release(gh):
    rel = gh.release(RELEASE)
    if rel is None:
        # two jobs may race to make it; whichever loses finds the other's
        gh.create_prerelease(RELEASE, "Latest installers", NOTES)
        rel = gh.release(RELEASE)
    if rel is None:
        raise RuntimeError("could not make the %r release" % RELEASE)
    return rel


def _newer_there(asset, version):
    have = asset and label_version(asset)
    return bool(have) and vkey(have) >= vkey(version)


def mirror(gh, path, force=False, log=print):
    """Swap the installer at PATH into the fixed release. Returns what it did."""
    base = os.path.basename(path)
    fixed, version = fixed_name(base), version_of(base)
    if not fixed:
        log("%s: not an installer file, left out" % base)
        return "ignored"
    rel = ensure_release(gh)
    if not force and _newer_there(_asset(rel, fixed), version):
        log("%s: v%s already there, newer than or same as v%s - left as is"
            % (fixed, label_version(_asset(rel, fixed)), version))
        return "skipped"
    staged_name = STAGING + fixed
    tmp = tempfile.mkdtemp(prefix="mirror_")
    try:
        staged = os.path.join(tmp, staged_name)
        shutil.copyfile(path, staged)
        gh.upload(RELEASE, staged)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    rel = gh.release(RELEASE)
    new = _asset(rel, staged_name)
    if not new or new.get("state") != "uploaded":
        raise RuntimeError("%s did not finish uploading" % staged_name)
    old = _asset(rel, fixed)
    if not force and _newer_there(old, version):
        # a newer build swapped itself in while this one uploaded
        gh.delete_asset(new["id"])
        log("%s: a newer copy landed meanwhile - left as is" % fixed)
        return "skipped"
    label = "%s (v%s)" % (fixed, version)
    if old:
        gh.delete_asset(old["id"])
    err = None
    for _ in range(3):
        try:
            gh.rename_asset(new["id"], fixed, label)
            break
        except RuntimeError as e:
            err = e
    else:
        raise err
    log("%s: now v%s" % (fixed, version))
    return "mirrored"


def resync(gh, log=print):
    """Point every fixed copy at the newest PUBLISHED release that carries it."""
    best = {}
    for r in gh.releases():
        if r.get("draft") or r.get("prerelease"):
            continue
        for a in r.get("assets", []):
            fixed = fixed_name(a["name"])
            if not fixed or a.get("state") != "uploaded":
                continue
            v = version_of(a["name"])
            if fixed not in best or vkey(v) > vkey(best[fixed][0]):
                best[fixed] = (v, r["tag_name"], a["name"])
    rel = ensure_release(gh)
    for a in rel.get("assets", []):
        if a["name"].startswith(STAGING):
            gh.delete_asset(a["id"])           # a swap that died half way
    done = {}
    for fixed, (v, tag, name) in sorted(best.items()):
        cur = _asset(rel, fixed)
        if cur and label_version(cur) == v:
            log("%s: already v%s" % (fixed, v))
            done[fixed] = "kept"
            continue
        tmp = tempfile.mkdtemp(prefix="resync_")
        try:
            done[fixed] = mirror(gh, gh.download(tag, name, tmp), force=True, log=log)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return done


def main(argv):
    gh = GH()
    if argv[:1] == ["--resync"]:
        resync(gh)
        return 0
    if len(argv) < 2:
        print(__doc__)
        return 2
    status = 0
    if gh.release(RELEASE) is None:
        # never made (or deleted): fill every platform from the published
        # releases first, so the links work before the other builds land
        try:
            resync(gh)
        except Exception as e:
            print("::warning::resync failed: %s" % e)
            status = 1
    for path in argv[1:]:                       # argv[0] is the tag, for the log
        try:
            mirror(gh, path)
        except Exception as e:                  # one platform never blocks another
            print("::warning::%s: not mirrored: %s" % (os.path.basename(path), e))
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
