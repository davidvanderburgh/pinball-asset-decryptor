"""Source control for a project folder (PAD-2108).

An extract leaves the project folder ready for a team to keep in source
control: an ignore file that leaves out what the app rebuilds by itself or
what only means something on this PC (the build output, the logs, the caches,
the anchor with this PC's paths), so a repository holds the assets, the edits
and the records the edits are measured against (``.checksums.md5``,
``.staged_changes.json``, ``.orig``), and nothing that churns on every open.

The project's ``vcs`` extract option picks the tool (:data:`CHOICES`):

* ``git`` (the default): a ``.gitignore``.
* ``git_repo``: the ``.gitignore``, then ``git init`` when the folder is not
  in a working copy yet, and with Git LFS installed a ``.gitattributes`` that
  sends the media through LFS (:data:`.team_git.LFS_PATTERNS`).  Nothing is
  committed: a first commit of a whole extract is the team's call.
* ``hg``: a ``.hgignore`` (Mercurial).
* ``p4``: a ``.p4ignore`` (Perforce reads it once ``P4IGNORE`` names it).
* ``none``: nothing.

The app's lines sit in a marked block (:data:`BEGIN` / :data:`END`) it
rewrites in place; lines a user adds outside the block are kept as they are.
Every ignore file is a dot-file and every repository folder is listed in
:data:`.checksums.NON_ASSET_DIRS`, so neither is ever taken for an asset.
"""

import os

from . import team_git
from .extract_source import SIDE_CAR as EXTRACT_SOURCE
from .hashcache import CACHE_FILE as HASH_CACHE
from .zip_patch import CRC_FILE
from .history_log import FILE_NAME as HISTORY_LOG
from .project_file import ANCHOR_NAME, project_build_dir
from .checksums import TIME_MACHINE_DIR
from .project_ops import BUILD_DIR_NAME, HYDRATE_DIR
from .session_log import PROJECT_LOG_DIR

DEFAULT = "git"
#: ``(value, label)`` for the Extract tab's pick
CHOICES = (("git", "Git: .gitignore only"),
           ("git_repo", "Git: .gitignore + git init"),
           ("hg", "Mercurial: .hgignore"),
           ("p4", "Perforce: .p4ignore"),
           ("none", "None"))
KINDS = frozenset(v for v, _l in CHOICES)

IGNORE_FILE = {"git": ".gitignore", "git_repo": ".gitignore",
               "hg": ".hgignore", "p4": ".p4ignore"}

BEGIN = "# >>> Pinball Asset Decryptor: the app keeps this block up to date. Add your own lines outside it."
END = "# <<< Pinball Asset Decryptor"

# core.video.PROBE_CACHE_FILE, core.team_sync.STATE_NAME (heavy modules; a test pins them equal)
PROBE_CACHE = ".probecache.json"
TEAM_SYNC_STATE = ".team_sync.json"
WRITE_CACHE = ".write_cache"     # core.audio_slots / core.image_slots


def normalise(kind):
    return kind if kind in KINDS else DEFAULT


def _build_dirs(project):
    """The project's build folder(s) inside it, relative with ``/``."""
    out = [BUILD_DIR_NAME]
    try:
        b = os.path.abspath(project_build_dir(project))
        rel = os.path.relpath(b, os.path.abspath(project))
    except (OSError, ValueError):     # another drive
        rel = ""
    rel = rel.replace("\\", "/")
    if rel and rel != "." and not rel.startswith("../") and rel != ".." and rel not in out:
        out.append(rel)
    return out


def groups(project):
    """``[(comment, rooted dirs, rooted files, anywhere patterns)]``: what the
    ignore files leave out, in the order they list it."""
    return [
        ("What the app builds and logs", _build_dirs(project) + [PROJECT_LOG_DIR], [], []),
        ("The app's own caches, and the time machine's copies", [WRITE_CACHE, HYDRATE_DIR, TIME_MACHINE_DIR],
         [HASH_CACHE, PROBE_CACHE, CRC_FILE, HISTORY_LOG], []),
        ("This PC's paths and settings", [], [ANCHOR_NAME, EXTRACT_SOURCE, TEAM_SYNC_STATE], []),
        ("Whole card images and half-written files", [], ["*.img", "*.raw"], ["*.part", "*.tmp", "*.stage"]),
        ("System clutter", [], [], ["Thumbs.db", "desktop.ini", ".DS_Store", "__pycache__/"]),
    ]


def _git_style(project):
    lines = []
    for comment, dirs, files, anywhere in groups(project):
        lines.append("# " + comment)
        lines += ["/%s/" % d for d in dirs] + ["/" + f for f in files] + list(anywhere)
    return lines


def _hg_style(project):
    rooted, anywhere = [], []
    for _c, dirs, files, any_ in groups(project):
        rooted += ["%s/**" % d for d in dirs] + list(files)
        anywhere += [p.rstrip("/") for p in any_]
    # the block ends back on Mercurial's own default syntax, so a user's lines
    # after it mean what they meant before
    return (["syntax: rootglob"] + rooted + ["syntax: glob"] + anywhere
            + ["syntax: regexp"])


def block(kind, project):
    """The app's block of the ignore file for *kind* (no trailing newline)."""
    lines = _hg_style(project) if kind == "hg" else _git_style(project)
    return "\n".join([BEGIN] + lines + [END])


def merge(text, new_block):
    """*text* with its app block replaced by *new_block* (or the block added
    on top when it has none); every other line is kept."""
    lines = (text or "").splitlines()
    try:
        a = lines.index(BEGIN)
        b = lines.index(END, a)
    except ValueError:
        rest = "\n".join(lines).strip("\n")
        return new_block + "\n" + ("\n" + rest + "\n" if rest else "")
    out = lines[:a] + new_block.split("\n") + lines[b + 1:]
    return "\n".join(out) + "\n"


def _write_block(path, new_block):
    """Put *new_block* into the file at *path*; True when the file changed."""
    try:
        with open(path, encoding="utf-8", newline="") as f:
            old = f.read()
    except FileNotFoundError:
        old = None
    want = merge((old or "").replace("\r\n", "\n"), new_block)
    if old is not None and old.replace("\r\n", "\n") == want:
        return False
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(want)
    return True


def lfs_block():
    return "\n".join([BEGIN] + ["%s filter=lfs diff=lfs merge=lfs -text" % p
                                for p in team_git.LFS_PATTERNS] + [END])


def apply(project, kind, log=None):
    """Set *project* up for *kind*.  *log(text, level)* hears what was done;
    nothing raises (an unwritable folder is a line in the log)."""
    log = log or (lambda _t, _l: None)
    kind = normalise(kind)
    if kind == "none" or not project or not os.path.isdir(project):
        return
    name = IGNORE_FILE[kind]
    try:
        changed = _write_block(os.path.join(project, name), block(kind, project))
    except OSError as e:
        log("Couldn't write %s in the project folder: %s" % (name, e), "error")
        return
    if changed:
        log("Wrote %s: source control leaves out the build output, logs and caches." % name, "info")
        if kind == "p4":
            log("Perforce uses .p4ignore once P4IGNORE is set to it.", "info")
    if kind == "git_repo":
        _make_repo(project, log)


def _make_repo(project, log):
    if not team_git.git_exe():
        log("Git isn't installed on this PC, so no repository was made. The .gitignore is in place for later.",
            "warning")
        return
    root = team_git.repo_root(project)
    if root is None:
        rc, out = team_git._run(["init", "-q"], project, timeout=60)
        if rc != 0:
            log("Git couldn't make a repository here: %s" % out, "error")
            return
        root = project
        log("Made a Git repository in the project folder. Nothing is committed yet.", "success")
    elif os.path.normcase(os.path.normpath(root)) != os.path.normcase(os.path.normpath(project)):
        log("The project folder is already inside the Git repository at %s, so no new one was made." % root, "info")
    if not team_git.has_lfs(root):
        return
    if team_git._run(["config", "--get", "filter.lfs.clean"], root, timeout=30)[0] != 0:
        team_git._run(["lfs", "install", "--local"], root, timeout=60)
    try:
        if _write_block(os.path.join(project, team_git.ATTRIBUTES), lfs_block()):
            log("Wrote .gitattributes: videos, sounds and pictures go through Git LFS.", "info")
    except OSError as e:
        log("Couldn't write .gitattributes: %s" % e, "error")
