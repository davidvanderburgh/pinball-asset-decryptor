"""The Replay a machine game card of American Pinball, Barrels of Fun, Dutch Pinball and Pinball Brothers (PAD-2376).

emulate_replay.py's card, with the logs zip Grab logs brings from these machines, on the rig's own runner
(tools/replay/replayrun.sh, which boots the maker's rig on the replay's clock and hands its feeder the record). What
differs by maker is in :data:`MAKERS`.
"""
import importlib
import os
import shutil

from ..core import machine_replay as MRP
from ..core import play_stats
from .emulate_replay import UpdateReplayMixin, _wsl

#: by maker key: the core module with its rig command, the tab's method that names the picked update, the module of
#: its modes, the Modes tab's method that names its Try it folder and the stage in there, and the stage's file that
#: says whether that runtime records games
MAKERS = {
    "ap": dict(core="emulate_ap_core", card="pkg_path", tried=("_apm_try_base", "pad"), cfg="modes/title.cfg"),
    "bof": dict(core="emulate_bof_core", card="fun_path", tried=("_bof_try_base", "pad"), cfg="modes/title.cfg"),
    "dp": dict(core="emulate_dp_core", card="zip_path", tried=("_dpm_try_base", "pad"), cfg="modes/title.cfg"),
    "pb": dict(core="emulate_pb_core", card="file_path", tried=("_pb_try_base", "vm"), cfg="padmodes.cfg"),
}


def modes_of(maker):
    """The maker's modes module."""
    if maker in ("bof", "pb"):
        return importlib.import_module("..plugins.%s.custom_modes" % maker, __package__)
    from ..plugins import proc_modes
    return proc_modes.maker(maker)


WITH_MODES = "Runs the modes from your last Try it on the Modes tab."
NO_MODES = "Runs PAD's mode runtime without your modes. Use Try it on the Modes tab first to compare the modes too."


def _no_modes(game):
    return MRP.ReplayError("this PAD has no modes for %s %s, so it cannot play its games again. A newer PAD may."
                           % (play_stats.title_name(game.title), game.version))


def _records(cfg):
    """Whether the staged runtime with the title file *cfg* writes the games down (one of an older PAD does not)."""
    try:
        with open(cfg, encoding="utf-8", errors="replace") as f:
            return any(line.split("=")[0].split()[:1] in (["trace_game"], ["tracegame"]) for line in f)
    except OSError:
        return False


def _alice_stage(game, dest, try_base):
    """:func:`modes_stage` for Alice's Adventures in Wonderland (PAD-2543): its rig makes the library itself, from the
    modes' folder (``dest/modes``), and Try it's is that folder. An empty one still records the game."""
    from ..plugins import padrules_modes
    mk = padrules_modes.maker("aaiw").mk()
    port = mk.load_port()
    if not port or port["version"] != game.version:
        raise _no_modes(game)
    if os.path.isdir(dest):
        shutil.rmtree(dest)
    into = os.path.join(dest, "modes")
    if try_base and mk.has_modes(try_base):
        try:
            mk.data(try_base, port)
            shutil.copytree(try_base, into)
            return dest, WITH_MODES
        except mk.Refused:
            pass
    os.makedirs(into)
    return dest, NO_MODES


def modes_stage(maker, game, dest, try_base=""):
    """The modes a replay of *game* boots with, in *dest*: ``(dest, what)``. The Modes tab's last Try it of this
    title and version when there is one (its modes, so their lines can be compared), else PAD's runtime alone, which
    still records the replay's own game to compare."""
    if game.title == "aaiw":
        return _alice_stage(game, dest, try_base)
    M, spec = modes_of(maker), MAKERS[maker]
    label = "%s-%s" % (game.title, game.version)
    if not M.load_port(label):
        raise _no_modes(game)
    if os.path.isdir(dest):
        shutil.rmtree(dest)
    tried = os.path.join(try_base, label, spec["tried"][1]) if try_base else ""
    if tried and _records(os.path.join(tried, *spec["cfg"].split("/"))):
        shutil.copytree(tried, dest)
        return dest, WITH_MODES
    none = os.path.join(os.path.dirname(dest), "no_modes")
    os.makedirs(none, exist_ok=True)
    with open(os.path.join(none, "clips.cfg"), "w", encoding="utf-8") as f:       # a folder with nothing is refused
        f.write("# none\n")
    if maker in ("bof", "pb"):
        M.stage(label, dest, folder=none)
    else:
        M.mk().stage(none, dest, M.load_port(label))
    return dest, NO_MODES


class MakerReplayMixin(UpdateReplayMixin):
    """The card on one of these makers' Emulate tabs, which sets ``_MR_MAKER``."""

    _MR_KIND = "update"

    def _card(self):
        return (getattr(self, MAKERS[self._MR_MAKER]["card"])() or "").strip().strip('"')

    def _mr_stage(self, g, dest):
        modes = self.window.service("modes") if hasattr(self.window, "service") else None
        base = getattr(modes, MAKERS[self._MR_MAKER]["tried"][0], None)
        return modes_stage(self._MR_MAKER, g, dest, base() if base else "")

    def _mr_env(self):
        return []

    def _mr_command(self, rec, out, ctl, state, g):
        core = importlib.import_module("." + MAKERS[self._MR_MAKER]["core"], __package__)
        return core.rig_cmd_root("../replay/replayrun.sh", _wsl(rec), *self._mr_mode(), "--after", "8",
                                 "--out", _wsl(out), "--who", "PAD-replay", "--", "--ctl", _wsl(ctl),
                                 "--state", _wsl(state), env=self._mr_env())


class APMachineReplayMixin(MakerReplayMixin):
    _MR_MAKER = "ap"


class PBMachineReplayMixin(MakerReplayMixin):
    _MR_MAKER = "pb"


class BoFMachineReplayMixin(MakerReplayMixin):
    _MR_MAKER = "bof"

    def _mr_env(self):
        from . import emulate_bof_core as bof
        return ["BOF_KEYS=" + bof.title_keys()]          # the updates' passphrases, as for an ordinary start


class DPMachineReplayMixin(MakerReplayMixin):
    """The Big Lebowski is the machine's disk image with an update on it, so a replay boots both, and its logs come from
    Grab logs. Alice's Adventures in Wonderland is an image of its own, and its logs come on a USB stick (PAD-2543)."""

    _MR_MAKER, _MR_KIND = "dp", "either"

    def _mr_ask(self):
        return self.window.ask_open("emulate_machine_logs", "Pick the logs from the machine",
                                    [("Logs zip or USB stick logs", "*.zip info.txt pad_input_trace"),
                                     ("All files", "*.*")])

    def _mr_also(self, g):
        also = super()._mr_also(g)
        image = (self.img_path() or "").strip().strip('"')
        return also + [image] if image and image not in also else also

    def _mr_no_card(self, g):
        if g.title == "aaiw":
            return ("Pick the disk image of %s %s above first: the replay needs the version the machine ran."
                    % (play_stats.title_name(g.title), g.version))
        return super()._mr_no_card(g)

    def _card(self):
        return (self.zip_path() or self.img_path() or "").strip().strip('"')

    def _mr_boots(self, card):
        from . import emulate_dp_core as dp
        if dp.is_image(card):
            return _wsl(card)
        image = self.img_path()
        if not dp.is_image(image) or not os.path.isfile(image):
            raise MRP.ReplayError("pick the machine's disk image above first. The update goes on top of it.")
        return [_wsl(image), _wsl(card)]
