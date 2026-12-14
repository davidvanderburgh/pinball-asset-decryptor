"""Extract / Write for the Funhouse 2.0 kit's ``.code`` updates (PAD-2105).

Extract unpacks the update's tree as it is, except the sound packs: each
``update/<pack>.pspack`` is decoded into ``sound packs/<pack>/`` as plain OGG
files (``voice/``, ``sfx/``, ``jingle/``, ``music/``) for the Audio tab.

Write builds a patch update the way the kit's own 1.1 update is built: a
gzip tar holding only ``update/<pack>.pspack`` for each pack with a changed
sound, which the board unpacks over the installed game.  Each pack is rebuilt
from the original update's copy with the new sounds in it, so everything
else in it stays byte for byte.  The game checks its videos, pictures and
fonts against hashes when it starts, so Write refuses changes to anything but
the sounds.
"""

import io
import os
import tarfile

from ...core.checksums import generate_checksums, md5_file, read_checksums
from ...core.pipeline_base import BasePipeline, PipelineError
from ...core.tar_utils import format_size, safe_member, truncation_hint
from . import pspack
from .formats import GAME_DISPLAY, is_code_update, pack_members

#: where Extract puts the decoded sound packs, one folder per pack
SOUNDS_DIR = "sound packs"


def _pack_stem(member_name):
    return os.path.splitext(os.path.basename(member_name))[0]


class ExtractPipeline(BasePipeline):

    def __init__(self, code_path, output_dir,
                 log_cb, phase_cb, progress_cb, done_cb):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.code_path = code_path
        self.output_dir = output_dir

    def _run(self):
        self._set_phase(0)
        if not is_code_update(self.code_path):
            raise PipelineError("Detect",
                f"{os.path.basename(self.code_path)} is not a Funhouse 2.0 "
                f"update file.")
        self._log(f"Game: {GAME_DISPLAY}", "success")
        os.makedirs(self.output_dir, exist_ok=True)

        self._set_phase(1)
        self._log("Unpacking the update...", "info")
        packs = []
        sounds_root = os.path.join(self.output_dir, SOUNDS_DIR)
        try:
            with tarfile.open(self.code_path, "r|gz") as tar:
                for i, m in enumerate(tar):
                    self._check_cancel()
                    if pack_members([m.name]) and m.isfile():
                        # decoded straight from the stream: the pack file
                        # itself is not kept, Write reads it from the update
                        self._set_phase(2)
                        stem = _pack_stem(m.name)
                        self._log(f"Decoding sound pack {stem}...", "info")
                        try:
                            pack = pspack.parse(tar.extractfile(m).read())
                        except pspack.PackError as e:
                            raise PipelineError("Sounds",
                                f"Sound pack {stem} could not be read: {e}")
                        n = pspack.extract(pack,
                                           os.path.join(sounds_root, stem))
                        packs.append((stem, n))
                        self._log(f"  {len(n)} sounds", "info")
                        self._set_phase(1)
                        continue
                    safe = safe_member(m, self.output_dir)
                    if safe is None:
                        self._log(f"  Skipping unsafe entry: {m.name}",
                                  "error")
                        continue
                    tar.extract(safe, self.output_dir, set_attrs=False)
                    if i % 25 == 0:
                        self._progress(i + 1, 0, safe.name)
        except (tarfile.TarError, EOFError) as e:
            raise PipelineError("Unpack",
                truncation_hint(self.code_path, e,
                    "Download the update again."))
        except OSError as e:
            raise PipelineError("Unpack", f"Filesystem error: {e}")

        self._set_phase(4)          # no pictures to decode: phase 3 skipped
        self._log("Generating baseline checksums...", "info")
        n = generate_checksums(self.output_dir, log_cb=self._log,
                               progress_cb=self._progress)
        self._set_phase(5)
        if packs:
            found = "\n".join(f"  {stem}: {len(rels)} sounds"
                              for stem, rels in packs)
            sounds = (f"Sound packs, in \"{SOUNDS_DIR}\":\n{found}\n\n"
                      f"Swap any of them on the Audio tab, then Write.")
        else:
            sounds = ("This update holds no sounds: it is a patch for the "
                      "full update. To swap sounds, extract the full update "
                      "(pinball-fh2-10.code) instead.")
        self._log("Done.", "success")
        self._done(True,
            f"{GAME_DISPLAY} extracted.\n\nOutput: {self.output_dir}\n"
            f"Files:  {n}\n\n{sounds}")


class WritePipeline(BasePipeline):

    def __init__(self, original_code, assets_dir, output_code,
                 log_cb, phase_cb, progress_cb, done_cb):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.original_code = original_code
        self.assets_dir = assets_dir
        self.output_code = output_code

    def _changed(self):
        baseline = read_checksums(self.assets_dir)
        if not baseline:
            raise PipelineError("Scan",
                f"No baseline checksums found in:\n  {self.assets_dir}\n\n"
                f"Run the Extract tab first to create them.")
        changed = {}
        for rel, md5 in baseline.items():
            path = os.path.join(self.assets_dir, rel)
            if os.path.isfile(path) and md5_file(path) != md5:
                changed[rel.replace("\\", "/")] = path
        return changed

    def _run(self):
        self._set_phase(0)
        if not is_code_update(self.original_code):
            raise PipelineError("Detect",
                f"{os.path.basename(self.original_code)} is not a "
                f"Funhouse 2.0 update file.")
        self._log(f"Game: {GAME_DISPLAY}", "success")

        self._set_phase(1)
        self._log("Scanning for changed sounds...", "info")
        changed = self._changed()
        by_pack, other = {}, []
        prefix = SOUNDS_DIR + "/"
        for rel, path in sorted(changed.items()):
            if rel.startswith(prefix) and rel.count("/") >= 3:
                stem, _, inner = rel[len(prefix):].partition("/")
                by_pack.setdefault(stem, {})[inner] = path
            else:
                other.append(rel)
        if other:
            shown = "\n".join(f"  {r}" for r in other[:10])
            more = (f"\n  ... and {len(other) - 10} more"
                    if len(other) > 10 else "")
            raise PipelineError("Scan",
                "Only sounds can be changed on this kit. Its game checks "
                "its videos, pictures and other files each time it starts, "
                "and a changed one fails that check. Put these files back "
                f"as they were:\n{shown}{more}")
        if not by_pack:
            raise PipelineError("Scan",
                "No sound has been changed, so there is nothing to put in "
                "an update. Swap a sound on the Audio tab first.")
        for stem, sounds in by_pack.items():
            self._log(f"  {stem}: {len(sounds)} changed sound(s)", "info")
            for inner in list(sounds)[:25]:
                self._log(f"    {inner}", "info")

        self._set_phase(2)
        self._log(f"Building {os.path.basename(self.output_code)}...",
                  "info")
        os.makedirs(os.path.dirname(self.output_code) or ".", exist_ok=True)
        tmp = self.output_code + ".part"
        try:
            self._repack(by_pack, tmp)
            os.replace(tmp, self.output_code)
        except (tarfile.TarError, OSError, EOFError) as e:
            raise PipelineError("Repack", f"Repack failed: {e}")
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)

        self._set_phase(3)
        size = os.path.getsize(self.output_code)
        self._log(f"  Output size: {format_size(size)}", "info")
        self._log("Done.", "success")
        n = sum(len(s) for s in by_pack.values())
        self._done(True,
            f"{GAME_DISPLAY} update built.\n\n"
            f"Output: {self.output_code}\n"
            f"Changed sounds: {n}\n\n"
            f"It holds only the changed sound pack, so it goes on top of "
            f"the kit's installed update without undoing it. Copy it to the "
            f"root of the kit's USB stick and turn the machine on.")

    def _repack(self, by_pack, out_path):
        done = set()
        with tarfile.open(self.original_code, "r|gz") as src, \
                tarfile.open(out_path, "w:gz",
                             format=tarfile.GNU_FORMAT) as dst:
            for m in src:
                self._check_cancel()
                name = m.name.lstrip("./")
                if name == "update" and m.isdir():
                    dst.addfile(m)          # the tree's root, as the kit's
                    continue
                if not (pack_members([m.name]) and m.isfile()):
                    continue
                stem = _pack_stem(m.name)
                sounds = by_pack.get(stem)
                if not sounds:
                    continue
                self._log(f"  Rebuilding sound pack {stem}...", "info")
                try:
                    pack = pspack.parse(src.extractfile(m).read())
                    new = {}
                    for inner, path in sounds.items():
                        with open(path, "rb") as f:
                            new[inner] = f.read()
                    blob = pspack.build(
                        pack, pspack.sound_replacements(pack, new))
                except pspack.PackError as e:
                    raise PipelineError("Repack",
                        f"Sound pack {stem} could not be rebuilt: {e}")
                info = tarfile.TarInfo(m.name)
                info.size = len(blob)
                info.mode, info.uid, info.gid = m.mode, m.uid, m.gid
                info.uname, info.gname = m.uname, m.gname
                info.mtime = int(max(os.path.getmtime(p)
                                     for p in sounds.values()))

                dst.addfile(info, io.BytesIO(blob))
                done.add(stem)
        missing = set(by_pack) - done
        if missing:
            raise PipelineError("Repack",
                "The original update has no sound pack named "
                + ", ".join(sorted(missing))
                + ". Write from the same update file you extracted.")
