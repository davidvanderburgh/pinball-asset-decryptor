"""PAD-2167: every file the Write puts beside mode.so must be one the card installer accepts.

PAD-2004 (practice.padgfx) and PAD-2078 (battleidle.cfg) each added a file to the Write's mode payload without
listing it in tools/spike2_emu/mode_install.py EXTRA_FILES. The installer then refused the whole payload, and every
card written with that feature carried no mode runtime at all. This reads the names the Write copies straight out of
mode_write.py, so a new one that is not listed fails here instead of on an owner's card."""
import importlib
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "spike2_emu"))
sys.path.insert(0, ROOT)

# beside mode.so but not an "extra": the installer takes these by their own arguments (--so, --port, --bundle)
NOT_EXTRAS = {"mode.so", "game.port", "pad_modes.zip"}


def _copied_names():
    src = open(os.path.join(ROOT, "pinball_decryptor", "plugins", "stern", "mode_write.py"), encoding="utf-8").read()
    aliases = dict((a, "pinball_decryptor.plugins.stern." + m) for m, a in re.findall(r"from \. import (\w+) as (\w+)", src))
    aliases.update((a, "pinball_decryptor.core." + m) for m, a in re.findall(r"from \.\.\.core import (\w+) as (\w+)", src))
    names = set()
    for alias, const in re.findall(r"os\.path\.join\(out_dir, (\w+)\.(\w+)\)", src):
        mod = importlib.import_module(aliases[alias])
        names.add(getattr(mod, const))
    names |= set(re.findall(r"os\.path\.join\(out_dir, \"([^\"]+)\"\)", src))
    return names - NOT_EXTRAS


def test_every_file_the_write_copies_is_one_the_installer_takes():
    import mode_install as mi
    names = _copied_names()
    assert {"battleidle.cfg", "modeselect.cfg", "makers"} <= names   # the scan finds them at all
    missing = sorted(n for n in names if mi._extra_mode(n) is None)
    assert not missing, "the Write sends files the card installer refuses: %s" % missing
