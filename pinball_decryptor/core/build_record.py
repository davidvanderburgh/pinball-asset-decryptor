"""The record a Build leaves beside the card image it wrote, and the question
it answers: may the next Build update that image in place?

Shared by the makers that can update a build (Stern Spike 2, PAD-1765, and
Chicago Gaming, PAD-2332).  A maker adds its own keys to the record (what it
put where) and its own rules number; the parts here are the ones that mean the
same thing everywhere: which original, which project folder, whether the build
finished, and whether anything has touched the file since.
"""

import json
import os

from .longpath import ext as _lp

#: Beside every card image a Build writes: what that build put on the card.
BUILD_MANIFEST_SUFFIX = ".pad-build.json"

#: What a Spike 3 multi-boot build wrote, for its check (tools/spike3_emu/mks3multi.py CHECK_SUFFIX).
CHECK_RECORD_SUFFIX = ".pad-check.json"
#: Bumped when the record's shape changes; an older record is not trusted.
BUILD_MANIFEST_VERSION = 1


def path_for(output_path):
    """Where the record of the build at *output_path* is kept."""
    return str(output_path) + BUILD_MANIFEST_SUFFIX


def read(output_path):
    """The record of the build at *output_path*, or ``{}``: a missing,
    half-written or unreadable record means "there is no build here to
    update", which every caller treats as "build whole", never as an error."""
    try:
        with open(_lp(path_for(output_path)), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write(output_path, data):
    path = path_for(output_path)
    tmp = path + ".tmp"
    with open(_lp(tmp), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(_lp(tmp), _lp(path))


def remove(output_path):
    try:
        os.remove(_lp(path_for(output_path)))
    except OSError:
        pass


def note_project(output_path, project):
    """Name the project a finished Write built *output_path* from (PAD-2500), for the makers whose Write keeps no record
    of its own: a multi-boot's Update finds a game's project by it. No "version" in it, so nothing takes it for a build
    to update in place. Best-effort."""
    if not (output_path and project and os.path.isfile(_lp(output_path))):
        return
    try:
        write(output_path, {"assets": os.path.abspath(project), "output": file_stamp(output_path)})
    except OSError:
        pass


def project_of(output_path):
    """The project folder :func:`note_project` (or a maker's own record) names for *output_path*, or "": none, a build
    that never finished, or another file has taken its name since."""
    rec = read(output_path)
    size = (rec.get("output") or {}).get("size") if isinstance(rec.get("output"), dict) else None
    try:
        if rec.get("building") or (size is not None and size != os.path.getsize(_lp(output_path))):
            return ""
    except OSError:
        return ""
    return str(rec.get("assets") or "")


def mark_building(output_path):
    """Lay the stub record down before the first byte is written, so a build
    that dies half way leaves a record that refuses to be updated over.
    ``False`` when it couldn't be written: any old record is removed too, so
    nothing stale can vouch for the file about to be modified."""
    try:
        write(output_path, {"version": BUILD_MANIFEST_VERSION,
                            "building": True})
        return True
    except OSError:
        remove(output_path)
        return False


def file_stamp(path):
    """A file's identity for the record: path, size and mtime.  Size+mtime is
    the identity every other cache in this app keys on (the emulator's card
    cache, the override set's card stamp)."""
    st = os.stat(_lp(path))
    return {"path": os.path.abspath(str(path)), "size": st.st_size,
            "mtime_ns": st.st_mtime_ns}


def stamp_matches(stamp, path, file_stamp=file_stamp):
    try:
        cur = file_stamp(path)
    except OSError:
        return False
    stamp = stamp or {}
    return (stamp.get("size") == cur["size"]
            and int(stamp.get("mtime_ns") or -1) == cur["mtime_ns"])


def update_reason(prev, original_path, output_path, assets_dir, rules,
                  matches=stamp_matches):
    """``None`` when nothing the makers share stops the build recorded by
    *prev* from being updated in place with this project's edits; otherwise
    one sentence saying why it has to be built whole instead.

    All-or-nothing on purpose: a build is only worth patching because nothing
    has touched it since it was written, and the moment anything disagrees
    (the original, the project, the file, the rules the record was written
    by, a copy that never landed) the honest answer is to start from the
    stock card again."""
    from .. import __version__
    if not prev:
        return "there is no record of a build here"
    if prev.get("building"):
        return "the last build here did not finish"
    # PAD-1765: a record that carries the maker's rules number is updated by
    # any version of the app that still goes by those rules, so an app update
    # does not cost every build a start from the original.  A record from
    # before it names no rules: only the version that wrote it updates it.
    if (int(prev.get("version") or 0) != BUILD_MANIFEST_VERSION
            or (prev.get("rules") != rules
                and prev.get("app") != __version__)):
        return ("it was built by a different version of this app (%s)"
                % (prev.get("app") or "unknown"))
    if not prev.get("complete"):
        return "the last build did not land every file"
    stock = prev.get("stock") or {}
    if (os.path.normcase(str(stock.get("path") or ""))
            != os.path.normcase(os.path.abspath(str(original_path)))
            or not matches(stock, original_path)):
        return ("it was built from a different original, or the original "
                "has changed since")
    if (os.path.normcase(os.path.abspath(str(prev.get("assets") or "")))
            != os.path.normcase(os.path.abspath(str(assets_dir)))):
        return "it was built from a different project folder"
    if not matches(prev.get("output") or {}, output_path):
        return "the file has changed since it was built"
    return None


def copy_build(src_path, dst_path, progress=None, cancel=None, sidecars=()):
    """PAD-2008: the build at *src_path* copied to *dst_path*, a new name, so
    the next build can UPDATE the copy instead of starting from the original,
    and the build at *src_path* stays as it is.

    The copy is sparse (core.sparse_card), and its record comes along with the
    copy's own stamp: the record names the original, the project and what the
    build put where, none of which a copy changes, and its ``output`` stamp
    (size and mtime) is what says the file is still that build.  *sidecars*
    are the endings of other files beside the build that come too.

    *dst_path* must not exist: this never replaces a file.  Anything that stops
    the copy (*cancel* raising, a full drive) takes the half-made copy and its
    record away again and raises."""
    import shutil

    from . import sparse_card
    if os.path.exists(_lp(dst_path)):
        raise FileExistsError("%s already exists" % dst_path)
    rec = read(src_path)
    if not rec or rec.get("building"):
        raise ValueError("%s has no finished build record" % src_path)
    made = [dst_path]
    try:
        sparse_card.sparse_copy(_lp(src_path), _lp(dst_path),
                                progress=progress, cancel=cancel)
        for suffix in sidecars:
            side = str(src_path) + suffix
            if os.path.isfile(_lp(side)):
                made.append(str(dst_path) + suffix)
                shutil.copyfile(_lp(side), _lp(made[-1]))
        rec = dict(rec, output=file_stamp(dst_path))
        made.append(path_for(dst_path))
        write(dst_path, rec)
    except BaseException:
        for path in made:
            try:
                os.remove(_lp(path))
            except OSError:
                pass
        raise
    return rec
