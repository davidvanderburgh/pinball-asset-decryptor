"""Game detection from PB `.upd` filenames, tar contents, and Clonezilla ISOs."""

import os
import tarfile

from .games import GAME_DB

GZIP_MAGIC = b"\x1f\x8b"
ISO9660_MAGIC = b"CD001"


def is_upd_file(path):
    if not os.path.isfile(path):
        return False
    try:
        with open(path, "rb") as f:
            return f.read(2) == GZIP_MAGIC
    except OSError:
        return False


def is_iso_file(path):
    if not os.path.isfile(path):
        return False
    if not path.lower().endswith(".iso"):
        return False
    try:
        with open(path, "rb") as f:
            f.seek(0x8001)
            return f.read(5) == ISO9660_MAGIC
    except OSError:
        return False


def detect_iso_game(iso_path):
    """Return the game key for a Clonezilla `.iso`, or None if unknown."""
    name = os.path.basename(iso_path).lower()
    for key, info in GAME_DB.items():
        iso = info.get("iso")
        if not iso:
            continue
        for hint in iso.get("filename_hints", []):
            if hint.lower() in name:
                return key
    return None


def detect_assets_game(assets_dir):
    """The game key whose game folder (``game/queen``...) an extracted
    assets folder holds, or None.  A Clonezilla .iso extract is named for
    the game by its folder, whatever the .iso file is called (PAD-1731)."""
    if not assets_dir or not os.path.isdir(assets_dir):
        return None
    for key, info in GAME_DB.items():
        if os.path.isdir(os.path.join(assets_dir, *info["internal_dir"].split("/"))):
            return key
    return None


def update_name_for(name, game_key):
    """*name* as a ``.upd`` the machine's GAME UPDATE installs (PAD-1731).

    The machine's updater (``/etc/init.d/S12zupdate.sh`` on the Queen restore
    image) takes every ``pb*.upd`` at the root of the USB drive, so a build
    from a Clonezilla .iso extract ends ``.upd`` and starts with the game's
    update prefix (``pbq`` for Queen): ``clonezilla-live-queen20d.iso`` ->
    ``pbq-clonezilla-live-queen20d-modified.upd``.  A name already in that
    form is kept."""
    if not name:
        return name
    stem, ext = os.path.splitext(name)
    if ext.lower() != ".upd":
        if not stem.lower().endswith("-modified"):
            stem += "-modified"
        name = stem + ".upd"
    if not name.lower().startswith("pb"):
        prefixes = (GAME_DB.get(game_key) or {}).get("filename_prefixes") or ["pb"]
        name = "%s-%s" % (prefixes[0], name)
    return name


def detect_game(upd_path):
    """Return the game key for a `.upd` file, or None if unknown."""
    key = _detect_from_contents(upd_path)
    if key:
        return key
    return _detect_from_filename(upd_path)


def _detect_from_filename(upd_path):
    name = os.path.basename(upd_path).lower()
    if name.startswith("pbpp"):
        return "predator"
    if name.startswith("pbq"):
        return "queen"
    return None


def _detect_from_contents(upd_path):
    if not is_upd_file(upd_path):
        return None
    try:
        with tarfile.open(upd_path, "r:gz") as tar:
            count = 0
            for member in tar:
                count += 1
                if count > 200:
                    break
                norm = member.name.lstrip("./").replace("\\", "/")
                for key, info in GAME_DB.items():
                    needle = info["internal_dir"]
                    if norm.startswith(needle + "/") or norm == needle:
                        return key
    except (tarfile.TarError, OSError, EOFError):
        return None
    return None
