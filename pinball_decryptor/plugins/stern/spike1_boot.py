"""The boot menu of a Spike 1 multi-boot card (PAD-2514): the menu host, a copy of the title's own stock program grown
by tools/padvm/s1/s1_boot.c. tools/spike1_emu/mks1multi.py puts it on a card beside the versions.

The compiled menu fits one stock program only (it is linked against that program's own functions), so it ships ready
made, one per title, in tools/spike1_emu/boot/, and a card is built without a compiler. After a change to s1_boot.c,
pb_menu.h or pb_sound.h: ``python -m pinball_decryptor.plugins.stern.spike1_boot <folder of the stock cards>``."""
import glob
import hashlib
import json
import os
import sys

from . import spike1_video_modes as S1

HOOKS = ("_Z42sys_node_board_device_switch_update_inputshPKh=pad_update_inputs",
         "_ZL23sys_display_exec_threadPv:__libc_write=pad_panel_write", S1.TRANSFER + "=pad_transfer")
AMP = ("_Z9amp_writePvS_i", "_Z9amp_writePvi")      # the sound thread's: WWE's takes one pointer less
READY = os.path.join(S1._REPO, "tools", "spike1_emu", "boot")


def titles():
    """{the stock program's sha256: (game folder, version, title)} of the programs the menu is made for"""
    out = {}
    for path in sorted(glob.glob(os.path.join(S1.S1_DIR, "ports", "*.json"))):
        with open(path, encoding="utf-8") as f:
            port = json.load(f)
        if os.path.isfile(blob(port["game"])):
            for key in ("card_sha256", "program_sha256"):
                out[port[key]] = (port["game"], port["version"], port["title"])
    return out


def known(program):
    """``titles()``'s entry for the program's bytes, or None: a version PAD has no menu for, or a changed program"""
    return titles().get(hashlib.sha256(program).hexdigest())


def blob(title):
    return os.path.join(READY, title + ".elf")


def _s1grow():
    sys.path.insert(0, os.path.join(S1._REPO, "tools", "padvm"))
    import s1grow
    return s1grow


def build_blob(title, game_elf, out, work, chain=None):
    """The menu compiled and linked for the title's stock program ``game_elf``. ``title``: its switch map's name
    ("GOT_LE")."""
    s1grow = _s1grow()
    wire = S1.wiring(title)
    os.makedirs(work, exist_ok=True)
    with open(os.path.join(work, "s1_boot_data.h"), "w", encoding="utf-8", newline="\n") as f:
        f.write("/* s1_boot_data.h - written by plugins/stern/spike1_boot.py for %s */\n#define PB_SW {%s}\n"
                % (title, ", ".join("{%d, %d}" % wire[k] for k in ("left", "right", "action"))))
    chain = chain or S1._Chain()
    obj = os.path.join(work, "s1_boot.o")
    chain.cc(os.path.join(S1.S1_DIR, "s1_boot.c"), obj, [S1.ENGINE, work])
    s1grow.link([obj], game_elf, s1grow.base_for(game_elf, S1.BASE), out, run=chain.ld, gnu=chain.kind == "gcc",
                x=chain.x)


def build_host(title, game_elf, out):
    """``out``: the title's stock program ``game_elf`` with the menu in it. Returns s1grow's summary."""
    s1grow = _s1grow()
    with open(game_elf, "rb") as f:
        has = s1grow.symbols(f.read())
    amp = tuple(name + ":__libc_write=pad_i2s_write" for name in AMP if name in has)
    return s1grow.grow(game_elf, blob(title), HOOKS + amp, out, entry="pad_start")


def main(argv):
    from ...core import pad_temp
    os.makedirs(READY, exist_ok=True)
    for card in sorted(glob.glob(os.path.join(argv[0], "*.iso"))):
        try:
            raw, folder = S1._card_game(card)
        except S1.S1C.Spike1Error:                      # Transformers Pin: the early layout, no menu for it
            continue
        title = S1.title_for(card, folder)
        if not title:
            continue
        work = pad_temp.mkdtemp(prefix="pad_s1_boot_")
        game = os.path.join(work, "game")
        with open(game, "wb") as f:
            f.write(raw)
        build_blob(title, game, blob(title), work)
        print(title, os.path.getsize(blob(title)))


if __name__ == "__main__":
    main(sys.argv[1:])
