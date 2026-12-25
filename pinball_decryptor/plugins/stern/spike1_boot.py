"""The boot menu of a Spike 1 multi-boot card (PAD-2514): the menu host, a copy of the title's own stock program grown
by tools/padvm/s1/s1_boot.c. tools/spike1_emu/mks1multi.py puts it on a card beside the versions."""
import os

from . import spike1_video_modes as S1

HOOKS = ("_Z42sys_node_board_device_switch_update_inputshPKh=pad_update_inputs",
         "_ZL23sys_display_exec_threadPv:__libc_write=pad_panel_write", S1.TRANSFER + "=pad_transfer")


def build_host(title, game_elf, out, work, chain=None):
    """``out``: the title's stock program ``game_elf`` with the menu in it. ``title``: its switch map's name
    ("GOT_LE"). Returns s1grow's summary."""
    import sys
    sys.path.insert(0, os.path.join(S1._REPO, "tools", "padvm"))
    import s1grow
    wire = S1.wiring(title)
    os.makedirs(work, exist_ok=True)
    with open(os.path.join(work, "s1_boot_data.h"), "w", encoding="utf-8", newline="\n") as f:
        f.write("/* s1_boot_data.h - written by plugins/stern/spike1_boot.py for %s */\n#define PB_SW {%s}\n"
                % (title, ", ".join("{%d, %d}" % wire[k] for k in ("left", "right", "action"))))
    chain = chain or S1._Chain()
    obj, elf = os.path.join(work, "s1_boot.o"), os.path.join(work, "s1_boot.elf")
    chain.cc(os.path.join(S1.S1_DIR, "s1_boot.c"), obj, [S1.ENGINE, work])
    base = s1grow.base_for(game_elf, S1.BASE)
    s1grow.link([obj], game_elf, base, elf, run=chain.ld, gnu=chain.kind == "gcc", x=chain.x)
    return s1grow.grow(game_elf, elf, HOOKS, out, entry="pad_start")
