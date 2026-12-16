"""PAD-2140: factory default settings and high-score names for Spooky's
P-ROC games, Rick and Morty and Alice Cooper's Nightmare Castle.

Both run SkeletonGame, as American Pinball's games do: the defaults are the
YAML templates ``config/game_default_settings.yaml`` and
``config/game_default_data.yaml``, read and written by
:mod:`..ap.settings`.  Their ``.pkg`` is the same AES-256-CBC ZIP, with
Spooky's own keys.

Halloween and Ultraman (Unity) build their settings into the game program
(``machineSettings.cs`` in Assembly-CSharp.dll), but their default high
scores are a plain file, ``config/default_highscores.config``: the game
reads it when the machine has no ``/game/highscores.config`` yet (a fresh
machine) and copies it over that file when the operator resets the scores.
So for those two the tab edits the high-score names only.  The package is a
GPG-encrypted tar.gz with the file near its start, so reading it streams
only the first few entries.

Spooky's other Unity and Godot games (Beetlejuice, Scooby-Doo, Evil Dead,
Texas Chainsaw, Looney Tunes) keep their defaults inside the game program,
so they have no defaults this can change."""

import os
import re
import subprocess
import tarfile
import tempfile

from ..ap import settings as AP

#: what the tab says for a Spooky game it can't change
NOT_THIS_GAME = ("This game keeps its factory settings and high scores "
                 "inside the game program, so they can't be changed here.")

KEYED = ("rm_pkg", "ac_pkg")

#: Halloween and Ultraman: their high-score file, in the package and the
#: project folder alike
UNITY = {"h78_pkg": "Halloween", "um_pkg": "Ultraman"}
HS_REL = "config/default_highscores.config"
HS_MAX = 3
HS_PLACES = ("Grand Champion", "1st Place", "2nd Place", "3rd Place",
             "4th Place", "5th Place")
UNITY_WHERE = ("These are the high scores a fresh machine starts with, and "
               "the ones it goes back to when the scores are reset. The "
               "game's other settings are built into the game program, so "
               "they can't be changed here.")
UNITY_TIP = ("On the package: \"%s\".\nUp to 3 letters, A to Z. The game "
             "shows them on its high-score pages until someone beats the "
             "score.")
_LETTERS = re.compile(r"[A-Z]{1,3}")


# --------------------------------------------- Halloween / Ultraman scores
def parse_scores(text):
    """The ``[CLASSIC]`` entries of a ``default_highscores.config``:
    ``[{"line", "initials", "score"}]``, best first (the game reads six
    initials/score line pairs straight after the heading)."""
    lines = text.splitlines()
    try:
        i = [ln.strip() for ln in lines].index("[CLASSIC]")
    except ValueError:
        return []
    out = []
    for k in range(len(HS_PLACES)):
        a, b = i + 1 + 2 * k, i + 2 + 2 * k
        if b >= len(lines) or not lines[b].strip().isdigit():
            break
        out.append({"line": a, "initials": lines[a].strip(),
                    "score": int(lines[b].strip())})
    return out


def _unity_slots(text):
    return [{"label": "CLASSIC/%d" % (k + 1), "display": HS_PLACES[k],
             "initials": s["initials"], "initials_max": HS_MAX,
             "name": "", "name_max": 0, "adjustment": None,
             "score_text": "{:,}".format(s["score"]),
             "initials_tip": UNITY_TIP % s["initials"]}
            for k, s in enumerate(parse_scores(text))]


def patch_scores(text, names):
    """*text* with each ``{"CLASSIC/n": {"initials": ...}}`` written, and the
    number of slots changed.  Initials the game's name entry couldn't make
    (not 1 to 3 letters A to Z) are left as they were."""
    lines = text.splitlines(True)
    n = 0
    for k, s in enumerate(parse_scores(text)):
        want = (names.get("CLASSIC/%d" % (k + 1)) or {}).get("initials")
        want = str(want or "").strip().upper()
        if not _LETTERS.fullmatch(want) or want == s["initials"]:
            continue
        old = lines[s["line"]]
        lines[s["line"]] = want + old[len(old.rstrip("\r\n")):]
        n += 1
    return "".join(lines), n


def _pkg_scores(path, fmt):
    """The text of the high-score file inside a Halloween or Ultraman
    ``.pkg``: gpg decrypts into a pipe and the tar is read only up to it."""
    from .games import GPG_PASSPHRASES
    from .gpg import _find_gpg
    gpg = _find_gpg()
    if not gpg:
        raise ValueError("GPG (GnuPG) is needed to read this package, and it "
                         "wasn't found.")
    with tempfile.TemporaryDirectory(prefix="pad_spk_hs_",
                                     ignore_cleanup_errors=True) as home:
        p = subprocess.Popen(
            [gpg, "--homedir", home, "--batch", "--passphrase",
             GPG_PASSPHRASES[fmt], "--decrypt", path],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            with tarfile.open(fileobj=p.stdout, mode="r|gz") as tf:
                for m in tf:
                    if m.name.lstrip("./") == HS_REL and m.isfile():
                        return tf.extractfile(m).read().decode(
                            "utf-8", "replace")
        except (tarfile.TarError, OSError, EOFError):
            pass
        finally:
            p.kill()
            p.wait()
    raise ValueError(NOT_THIS_GAME)


def _unity(text, title=""):
    from ...core import default_settings as DS
    slots = _unity_slots(text)
    if not slots:
        raise ValueError(NOT_THIS_GAME)
    return DS.Defaults([], slots, UNITY_WHERE, title)


def read(path):
    """:class:`~core.default_settings.Defaults` of a Rick and Morty or Alice
    Cooper ``.pkg``, or of an extracted project folder of one."""
    if os.path.isdir(path):
        try:
            return AP.read(path)
        except ValueError:
            hs = os.path.join(path, *HS_REL.split("/"))
            if not os.path.isfile(hs):
                raise ValueError(NOT_THIS_GAME)
        with open(hs, encoding="utf-8", errors="replace") as f:
            return _unity(f.read())
    from .crypto import AES_KEYS
    from .formats import detect_game
    gf = detect_game(path)
    fmt = gf.format_type if gf else None
    if fmt in KEYED:
        return AP.read(path, AES_KEYS[fmt])
    if fmt in UNITY:
        return _unity(_pkg_scores(path, fmt), UNITY[fmt])
    if fmt == "aes_pkg":
        # a renamed package: its name no longer says which game's key
        for k in KEYED:
            try:
                return AP.read(path, AES_KEYS[k])
            except Exception:                           # noqa: BLE001
                continue
    raise ValueError(NOT_THIS_GAME)


def bake(source, values, names, log=None):
    """``(n, {relative path: new bytes})`` for an extracted project folder:
    as :func:`..ap.settings.bake`, or for Halloween and Ultraman the
    high-score file with *names* written (their settings can't be)."""
    hs = os.path.join(source, *HS_REL.split("/"))
    if not os.path.isfile(hs):
        return AP.bake(source, values, names, log=log)
    try:
        AP.read(source)
        return AP.bake(source, values, names, log=log)
    except ValueError:
        pass                                # no templates: Halloween/Ultraman
    if values and log:
        log("  This game's settings are built into its game program, so "
            "only the high-score names go into this update.", "warning")
    with open(hs, "rb") as f:
        raw = f.read()
    new, n = patch_scores(raw.decode("utf-8", "replace"), names or {})
    if not n:
        return 0, {}
    if log:
        log("  Default settings: %d high-score name(s) written into %s"
            % (n, HS_REL))
    return n, {HS_REL: new.encode("utf-8")}
