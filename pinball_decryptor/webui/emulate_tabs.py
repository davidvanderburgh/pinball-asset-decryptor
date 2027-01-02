"""Which Emulate tab runs a game file, and the field it goes in (PAD-2484).

Every maker with an emulator has a tab of its own with its own file field.  The Showcase's Emulate button works on
all of them through :func:`place`.  A file the tab would turn down has no place, so it gets no button.
"""

import importlib
import os


def _core(name, *checks):
    """Does the tab's own check (any of them) take the file?"""
    def takes(path):
        core = importlib.import_module("pinball_decryptor.webui.emulate_%s_core" % name)
        return any(getattr(core, c)(path) for c in checks)
    return takes


def _ext(*exts):
    return lambda path: path.lower().endswith(exts)


#: (maker, era) -> (the tab, its file variable on the window, does it take this file)
TABS = {
    ("stern", "spike2"): ("emulate", "emulate_card_var", lambda path: True),
    ("stern", "spike3"): ("emulate", "emulate_card_var", lambda path: True),
    ("stern", "spike1"): ("emulate_spike1", "spike1_emulate_card_var", _ext(".img", ".raw", ".vhd", ".iso")),
    ("stern", "sam"): ("emulate_sam", "sam_emulate_file_var", _core("sam", "supported_file")),
    ("stern", "whitestar"): ("emulate_sam", "sam_emulate_file_var", _core("sam", "supported_file")),
    ("sega", ""): ("emulate_sam", "sam_emulate_file_var", _core("sam", "supported_file")),
    ("data_east", ""): ("emulate_sam", "sam_emulate_file_var", _core("sam", "supported_file")),
    ("jjp", ""): ("emulate_jjp", "jjp_emulate_iso_var", _ext(".iso")),
    ("spooky", ""): ("emulate_spooky", "spooky_emulate_file_var", _core("spooky", "supported_file")),
    ("pb", ""): ("emulate_pb", "pb_emulate_file_var", _core("pb", "supported_file")),
    ("bof", ""): ("emulate_bof", "bof_emulate_fun_var", _ext(".fun")),
    ("ap", ""): ("emulate_ap", "ap_emulate_pkg_var", _core("ap", "is_pkg")),
    ("dp", ""): ("emulate_dp", "dp_emulate_img_var", _core("dp", "is_image", "is_update")),
    ("cgc", ""): ("emulate_cgc", "cgc_emulate_file_var", _core("cgc", "kinds_to_try")),
    ("pedretti", ""): ("emulate_pedretti", "pedretti_emulate_file_var", _core("pedretti", "supported_file")),
    ("pinball2000", ""): ("emulate_pinball2000", "pinball2000_emulate_file_var", _core("pinball2000", "supported_file")),
}


def era_of(maker, era):
    """The era a game's record means: a Stern one that names none is a Spike 2 card."""
    return (era or "spike2") if maker == "stern" else ""    # parity: dispatch, only Stern has eras


def offered(mfr):
    """Has *mfr* (Stern: on its current era) an Emulate tab a game can be opened on?"""
    return (mfr.key, era_of(mfr.key, getattr(mfr, "current_era", ""))) in TABS


def place(maker, era, path):
    """``(tab, era to switch to or "")`` for the game file *path*, or ``None`` when no emulator runs it."""
    era = era_of(maker, era)
    tab = TABS.get((maker, era))
    if tab is None or not path or not os.path.isfile(path) or not tab[2](path):
        return None
    return tab[0], era


def tab_of(mfr):
    """The Emulate tab of *mfr* on its current era, or ""."""
    return TABS[(mfr.key, era_of(mfr.key, getattr(mfr, "current_era", "")))][0] if mfr is not None and offered(mfr) else ""


def extract_card(window):
    """The file on the Extract tab when the current maker's emulator runs it, else "" (PAD-2673: a tab whose own
    box is empty takes it, so a card already picked is not asked for again)."""
    mfr = getattr(window, "current_mfr", None)
    var = getattr(window, "extract_input_var", None)
    path = ((var.get() if var is not None else "") or "").strip().strip('"')
    return path if mfr is not None and place(mfr.key, getattr(mfr, "current_era", ""), path) else ""


def pick(window, maker, era, path):
    """Put *path* in the file field of its Emulate tab.  The maker and era are already on screen."""
    ns, var, _takes = TABS[(maker, era_of(maker, era))]
    svc = window.service(ns)
    path = os.path.normpath(path)
    if hasattr(svc, "use_game"):
        svc.use_game(path)
    else:
        getattr(window, var).set(path)
