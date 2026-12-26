"""Build / flash for the pinHeck games: their whole SD card, made from the update ZIP (PAD-2504).

The board reads every file from its first cluster on and never follows the FAT, so the card is laid out by
:mod:`core.fat32_card` as one image, every file in one piece, and written raw.  A saved card (.img) goes on as it is.
"""
import os
import shutil
import zipfile

from ...core import fat32_card, pad_temp
from ...core.card_map import card_kw
from ...core.elevated_flash import flash_image_with_privileges
from ...core.pipeline_base import BasePipeline, PipelineError
from ...core.rawdevice import (SKIP_VERIFY_LOG, FlashCancelled, FlashError, device_size, format_size,
                               is_device_path)
from .formats import card_update_game, detect_game
from .games import GAME_DB


def card_bytes(path):
    """The smallest card the update or saved card *path* fits, 0 when it can't be read."""
    try:
        if path.lower().endswith(".zip"):
            with zipfile.ZipFile(path) as zf:
                return fat32_card.card_size(fat32_card.zip_entries(zf))
        return fat32_card.volume_end(path)
    except (OSError, zipfile.BadZipFile, NotImplementedError, fat32_card.CardError):
        return 0


class FlashCardPipeline(BasePipeline):
    """Write a pinHeck game's update ZIP, or a saved card, onto an SD card."""

    def __init__(self, image_path, device_path, log_cb, phase_cb, progress_cb, done_cb, verify=True,
                 full_check=False):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.image_path = image_path
        self.device_path = device_path
        self.verify = bool(verify)
        self.full_check = bool(full_check) and self.verify

    def _run(self):
        self._set_phase(0)  # Make card
        if not is_device_path(self.device_path):
            raise PipelineError("Make card", "Pick the SD card from the list: %r is not a drive." % self.device_path)
        if not self.image_path or not os.path.isfile(self.image_path):
            raise PipelineError("Make card", "File not found: %r" % self.image_path)
        saved = self.image_path.lower().endswith(".img")
        game = detect_game(self.image_path) if saved else None
        key = game.game_key if game else None if saved else card_update_game(self.image_path)
        if key is None:
            raise PipelineError(
                "Make card",
                "%s is not a whole update or saved card of Rob Zombie, America's Most Haunted, Domino's or Jetsons. "
                "Only those games run from an SD card. Nothing was written." % os.path.basename(self.image_path))
        need = card_bytes(self.image_path)
        have = device_size(self.device_path)
        if have is not None and need > have:
            raise PipelineError(
                "Make card", "This SD card is too small: %s needs %s and the card holds %s. Nothing was written."
                % (GAME_DB[key]["display"], format_size(need), format_size(have)))
        if saved:
            self._write(self.image_path, key)
            return
        folder = pad_temp.mkdtemp(prefix="pad_spooky_card_")
        try:
            image = os.path.join(folder, "card.img")
            content = os.path.getsize(self.image_path)
            free = shutil.disk_usage(folder).free
            self._log("Making %s's SD card from %s..." % (GAME_DB[key]["display"], os.path.basename(self.image_path)),
                      "info")
            try:
                info = fat32_card.build_from_zip(self.image_path, image, progress=self._progress,
                                                 cancel=lambda: self._cancelled)
            except fat32_card.CardCancelled:
                self._check_cancel()
                return
            except fat32_card.CardError as e:
                raise PipelineError("Make card", "%s Nothing was written to the card." % e)
            except OSError as e:
                if free < 2 * content:
                    raise PipelineError("Make card", "There is not enough free space for the temporary card image in "
                                                     "%s (%s). Nothing was written to the card." % (folder, e))
                raise
            self._log("%d files, %s, each in one piece." % (info.files, format_size(info.content)), "info")
            self._write(image, key)
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def _write(self, image, key):
        self._check_cancel()
        self._set_phase(1)  # Write card
        if not self.verify:
            self._log(SKIP_VERIFY_LOG, "warning")
        try:
            written = flash_image_with_privileges(
                image, self.device_path, log=self._log, progress=self._progress,
                cancel=lambda: self._cancelled, verify=self.verify,
                on_verify_start=lambda: self._set_phase(2),
                **({"full_check": True} if self.full_check else {}), **card_kw(self._card_cb))
        except FlashCancelled:
            self._log("Canceled: the SD card is incomplete. Write it again before you use it.", "error")
            self._check_cancel()
            return
        except FlashError as e:
            raise PipelineError("Write card", str(e))
        self._check_cancel()
        self._set_phase(3)  # Flush
        self._done(True, "%s is on the SD card (%s written).\n\nPut the card in the machine with the power off."
                   % (GAME_DB[key]["display"], format_size(written)))
