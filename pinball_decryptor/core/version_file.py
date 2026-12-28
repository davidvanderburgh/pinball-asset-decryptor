"""PAD-2364: which game and which version of it a maker's update file is, for every maker but Stern Spike 2 / 3 (whose
card says both: :func:`.game_update.read_build`).

:func:`identify` asks what the app already knows about the file, cheapest and surest first: the record of releases
(:mod:`.lineage`, :mod:`.machines`), the custom modes' own knowledge of the title, then what the file is called.
:func:`check` is the question before an update, :func:`refuse` the shorter one before a port."""

import os
import re

from .game_update import UpdateRefused


def _numbers(version):
    """``"26.07.27"`` as (26, 7, 27), trailing zeros off, to compare two versions; () when it names none."""
    nums = [int(n) for n in re.findall(r"\d+", version or "")]
    while nums and not nums[-1]:
        nums.pop()
    return tuple(nums)


def said_in(text):
    """The version a file's name or note says: "Metallica (V1.64)", "GOT_LE-1_37", "TBL-v1.15"."""
    m = re.search(r"(?:\bv|[-_ (]v?)(\d+(?:[._]\d+)+)(?![\d]*\w)", text or "", re.I)
    return m.group(1).replace("_", ".") if m else ""


def identify(mfr, path, project=""):
    """``{"game", "title", "version", "order"}`` of the update file *path*: *game* the maker's key of the title ("" not
    recognised), *version* in words ("" when nothing says it), *order* a tuple to compare two of them. Reads the file:
    off the window's thread when it can be."""
    from . import lineage, machines, registry
    out = {"game": "", "title": "", "version": "", "order": ()}
    if not path or not os.path.isfile(path):
        return out
    try:
        found, game = registry.detect_manufacturer(path) or (None, None)
    except Exception:                                   # noqa: BLE001 - unreadable is "not recognised"
        found, game = None, None
    if found is None or game is None or found.key != mfr.key:
        return out
    out["game"], out["title"] = game.key, game.display
    era = game.era
    if era in ("sam", "spike1"):    # parity: dispatch, no release record is kept for these two eras
        note = said_in(getattr(game, "notes", "") or "") or said_in(os.path.basename(path))
        major, _dot, minor = note.partition(".")
        # Stern writes 1.70 as "1.7" in places: the second number counts hundredths
        if era == "sam" and len(minor) == 1:            # parity: only SAM code is numbered in hundredths
            note = "%s.%s0" % (major, minor)
        out["version"], out["order"] = note, _numbers(note)
        return out
    try:
        rec = machines.release_info(lineage.card_print(path, measure=True) or {}) or {}
    except Exception:                                   # noqa: BLE001
        rec = {}
    if rec.get("version"):
        out["order"] = _numbers(".".join(str(n) for n in rec["version"]))
        out["version"] = str(rec.get("build") or "") or ".".join(str(n) for n in rec["version"])
        return out
    from . import staged_modes, version_modes
    said, cap = "", staged_modes.capability(mfr)
    try:
        mod = staged_modes.module(cap) if cap else None
        said = version_modes.port_version(mod, staged_modes.label_for(mod, path, project)) if mod else ""
    except Exception:                                   # noqa: BLE001
        said = ""
    named = said_in(os.path.splitext(os.path.basename(path))[0])
    # the name is the file's own word; the modes' is the version they were made for, which may be all there is
    out["version"] = named or said
    out["order"] = _numbers(out["version"])
    return out


def label(info):
    return (info["title"] + (" " + info["version"] if info["version"] else "")).strip()


def refuse(mfr, path, project=""):
    """Why no project can move onto the file *path*, or "": it is not this maker's, or it holds only what changed."""
    name, info = os.path.basename(path), identify(mfr, path, project)
    if not info["game"]:
        return "%s is not a %s file the app can read." % (name, mfr.display)
    onto = mfr.patch_only(path, project)
    if onto:
        why = ("%s holds only the files that changed since %s, not the whole game, so a new project can't be made from "
               "it. Pick the full update." % (name, onto))
        if mfr.capabilities.apply_delta:
            why += " To put this one on your project, use Apply Delta on the Write tab."
        return why
    return ""


def check(mfr, project, old_file, new_file):
    """``(old_label, new_label, new_version)`` when *new_file* is the same game as *old_file* (the machine's) and not
    an older or the same version; :class:`.game_update.UpdateRefused` otherwise. A version nothing says is let
    through: the words then name only the game."""
    why = refuse(mfr, new_file)
    if why:
        raise UpdateRefused(why)
    new, old = identify(mfr, new_file), identify(mfr, old_file, project)
    name = os.path.basename(new_file)
    if old_file and os.path.isfile(old_file) and os.path.samefile(old_file, new_file):
        raise UpdateRefused("%s is the file this machine already has: pick the newer one." % name)
    if old["game"] and old["game"] != new["game"]:
        raise UpdateRefused("%s is %s, but this machine is %s: pick the update of its own game."
                            % (name, label(new), label(old)))
    if old["order"] and new["order"] and new["order"] <= old["order"]:
        raise UpdateRefused("%s is %s, and this machine already runs %s: pick the newer version."
                            % (name, label(new), label(old)))
    return (label(old) if old["game"] else ""), label(new), new["version"]


def _stock_status(path):
    """"official" when *path* is the maker's own release, "modified" when the app has a record of that release and the
    file is not it, "" when there is no record to tell by."""
    from . import lineage
    try:
        info = lineage.card_print(path, measure=True) or {}
    except Exception:                                   # noqa: BLE001
        return ""
    return "official" if info.get("official") else "modified" if info.get("label") else ""


def multiboot_plan(mfr, rows, new_file, project_of=None, repeats=True, first_installed=False, one_version=False):
    """:func:`.game_update.multiboot_plan` for these makers (PAD-2500): what the new version *new_file* does to each
    ``(index, path, is_group)`` of a multi-boot file. The same answer: ``(new_label, [(index, kind, what)])``, kind
    "project" (its project moves onto the new version), "stock" (becomes *new_file*; what "unchecked" when nothing
    says it was the maker's own) or "keep" (what = why). *repeats*: the maker's file can hold one update twice; where
    it can't, one plain game at most becomes *new_file*. *first_installed*: the first game is the version installed on
    the machine (Dutch Pinball), so it is what the row names, never a project's build. *one_version*: every game has
    to be the same version (Jersey Jack), so one that has to stay behind stops them all."""
    if project_of is None:
        from .build_record import project_of
    name, new = os.path.basename(new_file), identify(mfr, new_file)
    if not new["game"]:
        raise UpdateRefused("%s is not a %s file the app can read." % (name, mfr.display))
    if not new["order"]:
        raise UpdateRefused("Nothing in %s says which version it is, so the app can't tell which games it is newer "
                            "than. Swap a game by hand with Replace image on the Multi-boot tab." % name)
    changes_only, label_new = mfr.patch_only(new_file), label(new)

    def same_path(p):
        return os.path.normcase(os.path.abspath(p))
    same_file = same_path(new_file)
    out, same, projects, plain = {}, 0, {}, []
    primary = next((i for i, _p, group in rows if not group), None)
    there = any(p and same_path(p) == same_file for _i, p, group in rows if not group)
    for index, path, group in rows:
        if group:
            out[index] = ("keep", "a random card: it picks between games")
            continue
        if not path or not os.path.isfile(path):
            out[index] = ("keep", "its file (%s) is not on this computer" % (path or "not recorded"))
            continue
        project = project_of(path)
        old = identify(mfr, path, project if project and os.path.isdir(project) else "")
        if not old["game"]:
            out[index] = ("keep", "its file (%s) could not be read" % os.path.basename(path))
            continue
        if old["game"] != new["game"]:
            out[index] = ("keep", "another game (%s)" % label(old))
            continue
        same += 1
        if not old["order"]:
            out[index] = ("keep", "nothing in its file says which version it is")
        elif old["order"] >= new["order"]:
            out[index] = ("keep", "already %s" % label(old))
        elif first_installed and index == primary:
            plain.append((True, old["order"], -index, path))
        elif project and not os.path.isdir(project):
            out[index] = ("keep", "made from a project whose folder (%s) is gone" % project)
        elif project and changes_only:
            out[index] = ("keep", "%s holds only the files that changed, and its project needs the full update" % name)
        elif project and projects.get(os.path.normcase(project), same_path(path)) != same_path(path):
            out[index] = ("keep", "made from the same project as a game above")
        elif project and os.path.normcase(project) in projects and not repeats:
            out[index] = ("keep", "the same file as a game above, and it can be in it once")
        elif project:                                   # the same build twice moves twice, from one new build
            projects[os.path.normcase(project)] = same_path(path)
            out[index] = ("project", project)
        elif _stock_status(path) == "modified":
            out[index] = ("keep", "a modded build made elsewhere: its changes would be lost")
        elif changes_only and index == primary and not mfr.patch_only(path):
            out[index] = ("keep", "the full game that %s goes on top of" % label_new)
        else:
            plain.append((False, old["order"], -index, path))
    if not same:
        raise UpdateRefused("No game in this multi-boot is %s: pick the update of one of its games." % label_new)
    # one file twice: only where the maker's multi-boot can hold it, and the newest of the plain games takes it
    plain.sort(reverse=True)
    for n, (_first, _order, minus, path) in enumerate(plain):
        if not repeats and (there or n):
            out[-minus] = ("keep", "%s is in this multi-boot already, and can be in it once" % label_new if there else
                           "only one game can become %s" % label_new)
        else:
            out[-minus] = ("stock", "" if _stock_status(path) else "unchecked")
    behind = [what for kind, what in out.values() if kind == "keep" and what != "already %s" % label_new]
    if one_version and behind and any(kind != "keep" for kind, _what in out.values()):
        raise UpdateRefused("Every game on it has to be the same version, and one can't become %s: %s."
                            % (label_new, behind[0]))
    return label_new, [(index,) + out[index] for index, _p, _g in rows]


def noun(mfr):
    """What this maker calls the file a new version comes as: "install ISO", "update file"..."""
    from . import machines
    if getattr(mfr, "_era", "") == "sam":       # parity: dispatch, a SAM game's update is a code file and no card
        return "code file"
    return machines.noun(mfr.key)


def file_types(mfr):
    """The Browse filter for a new version's file."""
    from ..webui.extract_helpers import input_filetypes
    return input_filetypes(mfr)


def other_games(mfr, project, own_file, picked):
    """The first of the *picked* files that no project of *own_file*'s game can move onto, in words, or ""."""
    own = identify(mfr, own_file, project)
    for path in picked:
        why = refuse(mfr, path, project)
        if why:
            return why
        new = identify(mfr, path)
        if own["game"] and new["game"] != own["game"]:
            return "%s is %s, and this project is %s: pick a file of the same game." % (
                os.path.basename(path), label(new), own["title"])
    return ""


def _free_folder(folder, path):
    """*folder*, or the next "folder 2" when it holds the finished extract of another file: Barrels of Fun names every
    version of a game the same, and an old extract must not stand in for the new version's."""
    from . import extract_source, mod_port
    out, n = folder, 1
    while mod_port.has_baseline(out) and extract_source.other_card_recorded(out, path):
        n += 1
        out = "%s %d" % (folder, n)
    return out


def port_jobs(mfr, project, paths, out_dir, workspace=""):
    """:func:`.mod_port.plan_ports` for these makers: each folder says its version, and each build has the name the
    Write tab gives it, in a folder of its own: a machine's updater can take one name only (Barrels of Fun's looks for
    ``dune.fun``), so version and project go on the folder, not on the file. *workspace*: the new project's folder, for an update."""
    from . import mod_port
    jobs = mod_port.plan_ports(project, paths, out_dir)
    taken = set()
    for job in jobs:
        raw = job["raw"]
        stem, ext = os.path.splitext(os.path.basename(raw))
        version = identify(mfr, raw, project)["version"]
        named = stem
        if version and version not in stem.replace("_", "."):
            named = "%s %s" % (stem, version)
        if workspace:
            job["workspace"] = workspace
        elif named != stem:
            job["workspace"] = os.path.join(out_dir, named + mod_port.EXTRACT_SUFFIX)
        job["workspace"] = _free_folder(job["workspace"], raw)
        name = mfr.write_name_for(raw, mfr.force_write_ext(stem + (mfr.write_output_suffix or "") + ext))
        folder = "%s - %s" % (named, os.path.basename(os.path.normpath(project)) or "mods")
        if os.path.normcase(folder) in taken:
            folder = "%s (%d)" % (folder, len(taken) + 1)
        taken.add(os.path.normcase(folder))
        job["output"] = os.path.join(out_dir, folder, name)
        job["own_folder"] = True        # the file's name has to stay, so another build gets another folder
    return jobs
