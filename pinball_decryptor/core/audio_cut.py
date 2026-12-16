"""What a project asks the Write to cut to the original's length (PAD-1741, PAD-2161).

Where a maker's Write plays a longer replacement at its own length
(``Manufacturer.audio_grows``), the Audio tab's "Cut to the original's length"
asks for the old behaviour back: the box for every replacement
(``"audio_cut"`` in ``.staged_changes.json``) or a right-click tick for one
(``"audio_cut_rels"``, the replacements' paths in the project).  The Write
reads them from the project folder, so a headless build agrees with the app.
"""


def cut_all(assets_dir):
    """Does the project ask for every longer replacement to be cut?  False for
    a project that never ticked the box, and for an unreadable one."""
    if not assets_dir:
        return False
    try:
        from . import staged_changes as _sc
        return bool((_sc.load(assets_dir) or {}).get("audio_cut"))
    except Exception:  # noqa: BLE001 - an unreadable file asks for nothing
        return False


def cut_rels(assets_dir):
    """The replacements the project asks to cut one at a time: their paths in
    the project, with forward slashes."""
    if not assets_dir:
        return set()
    try:
        from . import staged_changes as _sc
        rels = (_sc.load(assets_dir) or {}).get("audio_cut_rels") or ()
        return {str(r).replace("\\", "/") for r in rels if r}
    except Exception:  # noqa: BLE001 - an unreadable file asks for nothing
        return set()


def cut_check(assets_dir):
    """A ``rel -> bool`` test: is this replacement (its path in the project,
    either slash) cut to the original's length on this Write?"""
    if cut_all(assets_dir):
        return lambda rel: True
    rels = cut_rels(assets_dir)
    return lambda rel: str(rel or "").replace("\\", "/") in rels
