"""Playing the open project on the Emulate tab (PAD-2770): an American Pinball Write's result as the files that differ
from the original game, for ``core.lay_over``, with no package built."""

import os
import tempfile
import zipfile

from ...core.checksums import CHECKSUMS_FILE


def project_files(source_dir):
    """``[(path, name in the package)]`` of what a Write of the project folder *source_dir* packs: all of it but the
    baseline and what the app keeps there (``core.checksums.pad_entries_at_root``)."""
    from ...core.checksums import pad_entries_at_root
    skip = pad_entries_at_root(source_dir)
    files = []
    for root, dirs, names in os.walk(source_dir):
        if os.path.normcase(os.path.abspath(root)) == \
                os.path.normcase(os.path.abspath(source_dir)):
            dirs[:] = [d for d in dirs if d not in skip]
            names = [n for n in names if n not in skip]
        for name in names:
            if name == CHECKSUMS_FILE:
                continue
            full = os.path.join(root, name)
            files.append((full, os.path.relpath(full, source_dir).replace("\\", "/")))
    return files


def hand_over(pipe, baseline, changed, baked):
    """What the package *pipe* (a WritePipeline) would build has that the original has not, into ``pipe.lay_over``."""
    lay = pipe.lay_over
    pipe._modes_left_out = ""
    modes = pipe._title_modes(False)
    files = {rel: full for full, rel in project_files(pipe.assets_dir)}
    changed = {rel.replace("\\", "/") for rel in changed}
    known = {rel.replace("\\", "/") for rel in baseline}
    for rel in sorted(files):
        # (a Mac's litter is in the package, and left out where it is unpacked)
        if rel in changed or (rel not in known and not rel.split("/")[-1].startswith(("._", ".DS_Store"))
                              and not rel.startswith("__MACOSX/")):
            lay.put(rel, files[rel])
    for rel in sorted(known - set(files)):
        lay.remove(rel)
    for rel, data in baked.items():
        lay.put(rel, data)
    lay.changed = len(changed)
    if modes:
        _hand_over_modes(pipe, files, baked, modes)
    if pipe._modes_left_out:
        lay.notes.append(pipe._modes_left_out)


def _hand_over_modes(pipe, files, baked, modes):
    """The custom modes' part: the packer's own ``add_modes`` on a ZIP with every name of the game in it, but the
    bytes of only those it reads (the launchers, an older build's pad/)."""
    mod, label, mode_files, _said = modes
    lay = pipe.lay_over
    baked = {k.replace("\\", "/"): v for k, v in baked.items()}
    with tempfile.TemporaryDirectory(dir=lay.folder) as tmp:
        bare, out = os.path.join(tmp, "game.zip"), os.path.join(tmp, "modes.zip")
        with zipfile.ZipFile(bare, "w") as zf:
            for rel, full in sorted(files.items()):
                read = rel.endswith("launcher.py") or "pad" in rel.split("/")[:-1]
                info = zipfile.ZipInfo.from_file(full, rel)
                data = baked.get(rel)
                if data is None:
                    data = b""
                    if read:
                        with open(full, "rb") as f:
                            data = f.read()
                zf.writestr(info, data if read else b"")
        put = mod.mk().add_modes(bare, out, mode_files, mod.load_port(label), lambda m: pipe._log("  " + m, "info"),
                                 None, lambda: pipe._cancelled, pipe.original_pkg)
        with zipfile.ZipFile(out) as zf:
            left = set(zf.namelist())
    for rel in set(files) - left:           # an older modes build's files
        lay.remove(rel)
    if "apiav" in put and "apiav.pad" not in files:
        lay.put("apiav.pad", files["apiav"], 0o755)         # the game's own, which PAD's apiav starts
    for rel, (data, mode) in put.items():
        lay.put(rel, data, mode)
