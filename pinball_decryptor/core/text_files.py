"""Put the Text tab's edits into a game's own files at Write (PAD-2159).

For makers whose text sits in files Write packs as they are (Spooky's Unity
titles, American Pinball's code and scene files): every file with an edit,
and every file an earlier Write edited, is first put back from the copy of
its original kept under ``.orig/`` (core.staged_originals), then edited.  So
an edit taken back on the Text tab leaves the file as the game shipped it.
"""

import os
import shutil


def rebuild(project, rels, edits, edit_fn, rebuilt=(), log_cb=None,
            shown=lambda t: t):
    """Rebuild *rels* (``/``-separated paths under *project*) and edit them.

    *edits* maps rel -> {original: new}.  *edit_fn(rel, live_path, want)*
    edits one file and returns ``(done, refused)``: the originals it wrote,
    and ``(original, why)`` for those it would not.  *rebuilt* names files
    an earlier step of this Write has already put back.  Returns the number
    of lines written."""
    from . import staged_originals
    from .checksums import read_checksums

    def log(msg, level="info"):
        if log_cb:
            log_cb(msg, level)

    baseline = None
    written = 0
    for rel in sorted(set(rels)):
        want = edits.get(rel) or {}
        live = os.path.join(project, *rel.split("/"))
        pristine = staged_originals.snapshot_path(project, rel)
        if rel in rebuilt:
            pass
        elif pristine is not None:
            shutil.copy2(pristine, live)
        elif not want:
            continue
        else:
            if baseline is None:
                baseline = read_checksums(project)
            staged_originals.snapshot(project, rel, baseline.get(rel))
            if staged_originals.snapshot_path(project, rel) is None:
                raise ValueError("%s has changed since the extract and no "
                                 "copy of the original is kept" % rel)
        name = rel.rsplit("/", 1)[-1]
        if not want:
            if rel not in rebuilt:
                log("  %s: back to the original" % name)
            continue
        done, refused = edit_fn(rel, live, want)
        no = set()
        for orig, why in refused:
            no.add(orig)
            log('  ! text "%s" left as it was: the new text %s'
                % (shown(orig), why), "warning")
        for orig in want:
            if orig in done:
                log('  text "%s" -> "%s"' % (shown(orig), shown(want[orig])))
            elif orig not in no:
                log('  ! text "%s": not found in %s - skipped'
                    % (shown(orig), name), "warning")
        written += len(done)
    return written


def pending(project, rels):
    """The rels among *rels* an earlier Write edited (kept originals)."""
    from . import staged_originals
    return set(rels) & staged_originals.snapshot_rels(project)
