"""Extract / Write pipelines for American Pinball `.pkg` game-code files.

AP `.pkg` files are AES-256-CBC encrypted ZIPs (see :mod:`.crypto`).  Extract
= Detect -> Decrypt -> Checksums -> Done; Write = Detect -> Scan -> Repack ->
Done: one pass over the original package, its unchanged files copied compressed
as they are, the changed ones and PAD's own packed in, encrypted with the same
key as it is written (PAD-2768).
"""

import os
import struct
import zipfile

from ...core import project_carrier, zip_patch
from ...core.checksums import NON_ASSET_DIRS, generate_checksums, modified_files, read_checksums
from ...core.pipeline_base import BasePipeline, PipelineError
from ...core.progress_plan import WRITE_STEPS
from ...core.tar_utils import format_size
from .crypto import AesPkgReader, AesPkgWriter, decrypt_aes_pkg
from .formats import detect_game, extract_zip, plan_tree


# ---------------------------------------------------------------------------
# Extract pipeline (.pkg → folder)
# ---------------------------------------------------------------------------

class ExtractPipeline(BasePipeline):
    """Decrypt + unzip an American Pinball `.pkg` into the output directory."""

    PLAN_KIND = "ap-extract"
    PLAN_PHASES = (
        ("Checking the game file", 2),
        ("Decrypting the game", 60),
        ("Taking checksums", 15),
        ("Finishing", 2),
    )

    def __init__(self, pkg_path, output_dir,
                 log_cb, phase_cb, progress_cb, done_cb):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.pkg_path = pkg_path
        self.output_dir = output_dir

    def _run(self):
        self._set_phase(0)
        self._log("Detecting game...", "info")
        gf = detect_game(self.pkg_path)
        if gf is None:
            raise PipelineError("Detect",
                f"Cannot identify an American Pinball package from: "
                f"{os.path.basename(self.pkg_path)}\n\n"
                f"Expected an AES-encrypted '*-gamecode_*.pkg' update file.")
        self._log(f"Game detected: {gf.game_name}", "success")
        if gf.notes:
            self._log(f"  ({gf.notes})", "info")
        try:
            self._log(f"  Package size: {format_size(os.path.getsize(self.pkg_path))}",
                      "info")
        except OSError:
            pass
        self._check_cancel()

        os.makedirs(self.output_dir, exist_ok=True)
        self.feed.begin()

        self._set_phase(1)
        self._log("Decrypting AES-256-CBC package...", "info")
        temp_zip = os.path.join(self.output_dir, "_ap_decrypted.zip")
        try:
            decrypt_aes_pkg(
                self.pkg_path, temp_zip,
                progress_cb=lambda d, t: self._progress(d, t, "Decrypting..."))
            self._log("Decryption OK — valid ZIP archive.", "success")
        except ValueError as e:
            if os.path.exists(temp_zip):
                os.remove(temp_zip)
            raise PipelineError("Decrypt", str(e))
        except Exception:
            if os.path.exists(temp_zip):
                os.remove(temp_zip)
            raise

        self._check_cancel()

        self._log("Extracting ZIP contents...", "info")
        try:
            files = extract_zip(
                temp_zip, self.output_dir,
                progress_cb=lambda d, t, n: self._progress(d, t, n),
                feed=self.feed)
            with zipfile.ZipFile(temp_zip) as z:
                infos = z.infolist()
        finally:
            if os.path.exists(temp_zip):
                os.remove(temp_zip)
        self._log(f"  {len(files)} files extracted.", "success")
        self._check_cancel()

        self._set_phase(2)
        self._log("Generating baseline checksums...", "info")
        n = generate_checksums(
            self.output_dir, log_cb=self._log, progress_cb=self._progress)
        # PAD-2768: a Write then knows which files it can copy as they are
        zip_patch.note(self.output_dir, read_checksums(self.output_dir), infos)
        # PAD-2159: the Text tab's lines (after the baseline, which must
        # list only the game's own files)
        from . import ap_text
        ap_text.extract_text(self.output_dir, self._log)

        self._set_phase(3)
        self._log("Done.", "success")
        self._done(True,
            f"{gf.game_name} extracted successfully.\n\n"
            f"Output: {self.output_dir}\n"
            f"Files:  {n}")


# ---------------------------------------------------------------------------
# Write pipeline (assets folder → .pkg)
# ---------------------------------------------------------------------------

class WritePipeline(BasePipeline):
    """Re-zip a modified asset tree and re-encrypt it into a new `.pkg`."""

    PLAN_KIND = "ap-write"
    PLAN_BEFORE = WRITE_STEPS
    PLAN_PHASES = (
        ("Checking the game file", 2),
        ("Finding what you changed", 10),
        ("Building the update", 60),
        ("Finishing", 2),
    )

    def __init__(self, original_pkg, assets_dir, output_pkg,
                 log_cb, phase_cb, progress_cb, done_cb):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.original_pkg = original_pkg
        self.assets_dir = assets_dir
        self.output_pkg = output_pkg
        # PAD-2140: {"settings": {...}, "high_scores": {...}} to bake, set by
        # the app from the Default Settings tab before the run starts
        self.default_settings = None

    def _baked_defaults(self):
        """``{relative path: bytes}`` of the settings templates with the
        Default Settings tab's values written in ({} when none)."""
        want = self.default_settings
        from ...core import default_settings as DS
        if DS.is_empty(want):
            return {}
        from . import settings
        try:
            _n, files = settings.bake(self.assets_dir, want.get("settings"),
                                      want.get("high_scores"), log=self._log)
        except Exception as e:                          # noqa: BLE001
            self._log("  Couldn't write the default settings (%s); the "
                      "package keeps the game's own." % e, "warning")
            self.default_settings = None    # not in this build (app._on_done)
            return {}
        return files

    def _title_modes(self, nothing_else):
        """PAD-2359: (the module, the title, its mode files as the update holds them) of the custom modes that go in
        with this build, or None.  Modes with problems stay out; with nothing else to write that stops the build."""
        import shutil
        from .. import mode_extras, proc_modes
        from ...core import pad_temp, staged_modes
        mod = proc_modes.maker("ap")
        label = mod.label_for_card(self.original_pkg)
        mode_extras.sync("ap", label, self.assets_dir, log=self._log)
        if not label or not staged_modes.anything(mod, label):
            return None
        scratch = pad_temp.mkdtemp(prefix="pad_ap_modes_")
        try:
            files = [(rel, src if isinstance(src, bytes) else open(src, "rb").read(), mode) for rel, src, mode in
                     mod.mk().pad_files(staged_modes.pack_folder(mod, label, scratch, log=self._log, project=self.assets_dir, **staged_modes.word_timing(self)), mod.load_port(label))]
        except Exception as e:                          # noqa: BLE001 - the rest still goes
            said = "Your custom modes are not in this build. Open the Modes tab and fix this first: %s" % e
            if nothing_else:
                raise PipelineError("Scan", said) from None
            self._modes_left_out = said
            self._log(said, "warning")
            return None
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        return mod, label, files, staged_modes.carries(mod, label)

    def _original_zip(self):
        """(the original package's file, its zip), decrypted as it is read; (None, None) when it cannot be."""
        plain = None
        try:
            plain = AesPkgReader(self.original_pkg)
            return plain, zipfile.ZipFile(plain)
        except (OSError, ValueError, struct.error, zipfile.BadZipFile, NotImplementedError) as e:
            if plain is not None:
                plain.close()
            self._log(f"The original update could not be read ({e}), so every "
                      f"file is packed from the project folder.", "warning")
            return None, None

    def _package(self, use_original, baseline, changed, baked, extras, modes, bundle):
        """Write the package in one pass.  Returns what the custom modes put in it: {rel: (bytes, mode)}."""
        put = {}
        try:
            with AesPkgWriter(self.output_pkg) as out:
                plain, src = self._original_zip() if use_original else (None, None)
                try:
                    same = zip_patch.unchanged(
                        self.assets_dir, baseline, changed, src, lambda: self._cancelled,
                        lambda n: self._log(f"  Comparing {n} file(s) with the original update. The next Write "
                                            f"skips this.", "info")) if src else ()
                    self._check_cancel()
                    plan = plan_tree(self.assets_dir, src, same, baked, extras)
                    if modes:
                        mod, label, files, _said = modes
                        put = mod.mk().plan_modes(plan, files, mod.load_port(label),
                                                  lambda m: self._log("  " + m, "info"), self.original_pkg)
                    if bundle:
                        plan.put_file(project_carrier.NAME, bundle, 0o644, (2020, 1, 1, 0, 0, 0), stored=True)
                    self._log(f"  {plan.copied()} unchanged file(s) copied as they are, {plan.packed()} packed.",
                              "info")
                    plan.write(out, self._progress, lambda: self._cancelled,
                               spool_dir=os.path.dirname(os.path.abspath(self.output_pkg)), check=True)
                finally:
                    if plain is not None:           # before the new one may take its place
                        src.close()
                        plain.close()
        except zip_patch.Cancelled:
            self._check_cancel()
            raise
        return put

    def _run(self):
        self._set_phase(0)
        self._log("Detecting game...", "info")
        gf = detect_game(self.original_pkg)
        game_name = gf.game_name if gf else "American Pinball"
        self._log(f"Game: {game_name}", "success")

        if not os.path.isdir(self.assets_dir):
            raise PipelineError("Detect",
                f"Assets folder not found: {self.assets_dir}")

        self._set_phase(1)
        # PAD-2159: the Text tab's edits go into the game's files first, so
        # the scan below lists them
        from . import ap_text
        try:
            n = ap_text.apply_text_edits(self.assets_dir, log_cb=self._log)
        except (OSError, ValueError, SyntaxError) as e:
            raise PipelineError("Text", f"The text could not go into the "
                                        f"game: {e}")
        if n:
            self._log(f"Text: {n} line(s) put into the game", "success")
        self._log("Scanning for modified files...", "info")
        baseline = read_checksums(self.assets_dir)
        if not baseline:
            raise PipelineError("Scan",
                f"No baseline checksums found in:\n  {self.assets_dir}\n\n"
                f"Run the Extract tab first to create them.")

        changed = {rel: os.path.join(self.assets_dir, rel)
                   for rel in modified_files(self.assets_dir, baseline)}

        if changed:
            self._log(f"  {len(changed)} modified file(s):", "info")
            for rel in sorted(changed)[:25]:
                self._log(f"    {rel}", "info")
            if len(changed) > 25:
                self._log(f"    ... and {len(changed) - 25} more", "info")
        elif self.lay_over is None:
            self._log("  No modified files found — output will be a faithful "
                      "rebuild of the original package.", "info")
        # PAD-2157: the project's remote access setting rides the update (plugins/ap/remote_access.py)
        from . import remote_access as ap_remote
        game_key = gf.game_key if gf else None
        try:
            # (PAD-2770: remote access is for the machine, so a project played on this PC goes without)
            remote = ap_remote.config_for(self.assets_dir) if self.lay_over is None else None
            extras = ap_remote.extras(self.assets_dir, remote, game_key, self._log)
        except ap_remote.RemoteAccessError as e:
            raise PipelineError("Scan", str(e)) from None
        self._check_cancel()
        baked = self._baked_defaults()
        if self.lay_over is not None:           # PAD-2770: the Emulate tab plays the project, no package is built
            from . import play_project
            play_project.hand_over(self, baseline, changed, baked)
            self._done(True, "")
            return
        self._modes_left_out = ""
        modes = self._title_modes(not changed and not baked and remote is None)

        self._set_phase(2)
        self._log(f"Building {os.path.basename(self.output_pkg)}...", "info")
        os.makedirs(os.path.dirname(self.output_pkg) or ".", exist_ok=True)
        bundle = self.carry.packed() if self.carry is not None else None
        self._check_cancel()
        try:
            put = self._package(True, baseline, changed, baked, extras, modes, bundle)
        except zip_patch.SourceError as e:
            self._log(f"The original update is damaged ({e}), so every file "
                      "is packed from the project folder.", "warning")
            put = self._package(False, baseline, changed, baked, extras, modes, bundle)

        if remote is not None:
            added = []
            for root, dirs, names in os.walk(self.assets_dir):
                if root == self.assets_dir:
                    # the user's own files, never sent (PAD-2286)
                    dirs[:] = [d for d in dirs if d not in NON_ASSET_DIRS]
                for name in names:
                    rel = os.path.relpath(os.path.join(root, name), self.assets_dir).replace("\\", "/")
                    # (a dot-entry at the root the game never had is the project's own: .staged_changes.json)
                    if rel not in baseline and not rel.split("/")[0].startswith("."):
                        added.append(rel)
            ap_remote.write_send_record(self.output_pkg, self.assets_dir, game_key,
                                        list(changed) + added, remote,
                                        self.original_pkg, self._log, put=put)

        self._set_phase(3)
        self._log(f"  Output size: {format_size(os.path.getsize(self.output_pkg))}",
                  "info")
        self._log("Done.", "success")
        self._done(True,
            f"{game_name} package built successfully.\n\n"
            f"Output: {self.output_pkg}\n"
            f"Modified files: {len(changed)}\n"
            + (f"Also in it: {modes[3]}\n" if modes else "")
            + (f"\n{self._modes_left_out}\n" if self._modes_left_out else "") +
            f"\nCopy to a FAT32 USB drive named like "
            f"'<game>-gamecode_YY.MM.DD.pkg' and run the in-game "
            f"code update from the coin-door menu.")
