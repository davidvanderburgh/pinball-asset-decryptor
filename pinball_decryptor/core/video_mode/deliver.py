"""The video mode editor's "Make the machine's files" (PAD-1677, epic PAD-1654): a video mode, made in the editor,
turned into what the machine it is for takes, from the game's own file the user brings.

* Pinball Brothers (``pb``): the title's ``pb*.upd`` (full or delta, it must hold the game program) -> a small
  ``pbpad_<slug>.upd`` the machine's own updater installs from a USB stick (``plugins/pb/video_modes.write_update``);
  Predator's (FAST) -> the next delta, its programs behind wrappers (``write_fast_update``).
* American Pinball (``ap``): the title's ``*-gamecode_*.pkg`` -> the same package with the mode in it
  (``plugins/ap/video_modes.write_pkg``).
* Barrels of Fun (``bof``) and The Big Lebowski (``dp``): the mode's folder (what ``--video-mode`` takes), for the
  Multi-boot tab's Video mode row: the multi-boot update carries it.

Everything is written under the mode's own ``build/<machine>/``; nothing is written beside the game's file.
"""

from __future__ import annotations

import importlib
import os
import shutil
import tarfile

#: machine -> (what the user brings, the file dialog's filter)
SOURCES = {
    "bof": ("the Barrels of Fun game's update (.fun)", [("Barrels of Fun update", "*.fun"), ("All files", "*.*")]),
    "pb": ("the Pinball Brothers game's update (pb*.upd)", [("Pinball Brothers update", "*.upd"), ("All files", "*.*")]),
    "dp": ("The Big Lebowski's update (TBL-v*.zip)", [("The Big Lebowski update", "*.zip"), ("All files", "*.*")]),
    "ap": ("the American Pinball game's code package (*-gamecode_*.pkg)",
           [("American Pinball game code", "*.pkg"), ("All files", "*.*")]),
}


class Refused(Exception):
    """Said on the page as it is."""


def _plugin(machine):
    return importlib.import_module("pinball_decryptor.plugins.%s.video_modes" % machine)


def title_of(machine, src):
    """The title ``src`` (the game's own file) is for, in the plugin's words; :class:`Refused` when it cannot say."""
    name = os.path.basename(src).lower()
    if machine == "dp":
        if not name.startswith("tbl"):
            raise Refused("%s is not a Big Lebowski update (TBL-v<version>.zip)." % os.path.basename(src))
        return "tbl"
    if machine == "ap":
        if "-gamecode" not in name or not name.endswith(".pkg"):
            raise Refused("%s is not an American Pinball game-code package (<title>-gamecode_<version>.pkg)."
                          % os.path.basename(src))
        return name.split("-gamecode")[0]
    if machine == "bof":
        for t in _plugin("bof").titles():
            if name.startswith(t[:3]) or t in name:
                return t
        raise Refused("Which Barrels of Fun game %s is for is not in its name (%s)."
                      % (os.path.basename(src), ", ".join(_plugin("bof").titles())))
    if machine == "pb":
        from ...plugins.pb import formats
        key = formats.detect_game(src)
        if key not in _plugin("pb").titles():
            raise Refused("%s is not an update for a Pinball Brothers game PAD knows (%s)."
                          % (os.path.basename(src), ", ".join(_plugin("pb").titles())))
        return key
    raise Refused("Make the machine's files is for Barrels of Fun, Pinball Brothers, The Big Lebowski and "
                  "American Pinball.")


def pinprog_of(upd, title):
    """The game program a Pinball Brothers update carries (``game/<dir>/pinprog``), its bytes."""
    d = _plugin("pb")._titles_module().TITLES[title]["dir"]
    want = "game/%s/pinprog" % d
    with tarfile.open(upd, "r:gz") as tf:
        for m in tf:
            if m.name.lstrip("./") == want and m.isfile():
                return tf.extractfile(m).read()
    raise Refused("%s carries no game program (%s): bring the update that put this machine's game program on it."
                  % (os.path.basename(upd), want))


def make(machine, folder, doc, slug, src, log=None):
    """Make the machine's files for the mode ``slug`` (its ``folder`` and loaded ``doc``) from ``src``. Returns
    ``{"path", "msg"}``: what was written and what to do with it, in the page's words."""
    if machine not in SOURCES:
        title_of(machine, src)                                   # says which machines
    if not os.path.isfile(src):
        raise Refused("%s is not there." % src)
    title = title_of(machine, src)
    mod = _plugin(machine)
    out = os.path.join(folder, "build", machine)
    vm = os.path.join(out, "vm_%s" % title)
    shutil.rmtree(vm, ignore_errors=True)
    os.makedirs(out, exist_ok=True)
    if machine == "pb" and title not in mod.io_titles():          # a FAST title (Predator): its /opt/game
        try:
            progs = mod.programs_of(src)
            name = mod.fast_update_name(src)
        except ValueError as e:
            raise Refused(str(e))
        mod.build(folder, doc, vm, slug, title, log=log, pinprog=progs["pinprog"])
        path = os.path.join(out, name)
        mod.write_fast_update(vm, src, path)
        return {"path": path, "msg": "Made %s, the update after %s: put both on the machine's update stick as it takes "
                                     "%s's own updates. The game's programs start with the video mode."
                                     % (name, os.path.basename(src), mod._titles_module().TITLES[title]["name"])}
    if machine == "pb":
        prog = pinprog_of(src, title)
        mod.build(folder, doc, vm, slug, title, log=log, pinprog=prog)
        path = os.path.join(out, "pbpad_%s.upd" % slug)
        mod.write_update(vm, title, prog, path)
        return {"path": path, "msg": "Made %s. Copy it to the top folder of a USB stick and power the machine up "
                                     "with the stick in: its updater installs it. It plays in the game program "
                                     "%s carries." % (os.path.basename(path), os.path.basename(src))}
    mod.build(folder, doc, vm, slug, title, log=log)
    if machine == "ap":
        stem = os.path.basename(src)[:-4]
        path = os.path.join(out, "%spad.pkg" % stem)
        mod.write_pkg(vm, src, path, log=log)
        return {"path": path, "msg": "Made %s: %s with the video mode in it. Put it on the machine the way its own "
                                     "game-code package goes." % (os.path.basename(path), os.path.basename(src))}
    return {"path": vm, "msg": "Made the video mode's folder for %s. In the Multi-boot tab, Video mode, Choose… "
                               "this folder: the update it builds carries it." % title}
