"""The games a multi-boot install ISO holds, and what to say before one is extracted (PAD-2698).

``tools/jjp_emu/mkjjpmulti.py`` puts two games on one ISO: the first is the ISO's own root, which Extract and Build
work on, and the second sits beside it.  The boot menu's ``images.conf`` on the ISO names both, so the titles are read
from there: one small file, no mount, no Linux side.
"""
from ...core import iso9660

CONF = "jjp/padselect/images.conf"


def titles(path):
    """The games' titles in menu order; ``[]`` for anything that is not a readable multi-boot ISO."""
    try:
        with open(path, "rb") as f:
            hit = next((x for x in iso9660.list_files(f) if x.path.strip("/") == CONF), None)
            if hit is None:
                return []
            raw = iso9660.SegmentReader(f, hit.segments).read()
    except (OSError, TypeError, ValueError, AttributeError, LookupError, iso9660.IsoError):
        return []
    out = []
    for line in raw.decode("utf-8", "replace").splitlines():
        key, _, value = line.strip().partition("=")
        if key.strip() == "image":
            fields = value.split("|")
            title = fields[1].strip() if len(fields) > 1 else ""
            out.append(title or "Game %d" % (len(out) + 1))
    return out


def note(names):
    """The confirm's text for these games, or ``""`` when there is only one."""
    if len(names) < 2:
        return ""
    lines = ["This ISO holds %d games and a boot menu. Extract and Build only work on the first one, %s."
             % (len(names), names[0]), ""]
    lines += ["    %d. %s" % (i, name) for i, name in enumerate(names, 1)]
    lines += ["", "To work on another one, use that game's own install ISO. If you don't have it, load this ISO on the "
              "Multi-boot tab and click Recover images. That writes each game out as an install ISO of its own."]
    return "\n".join(lines)


def note_for_path(path):
    return note(titles(path))
