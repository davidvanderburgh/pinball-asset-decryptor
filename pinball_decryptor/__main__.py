"""Entry point: python -m pinball_decryptor"""

import sys

if __name__ == "__main__":
    # Elevated flash-helper re-invocation (see core.elevated_flash): runs the
    # raw card write as Administrator/root without a window, then exits.  Must
    # be handled before starting the app.
    if "--flash-helper" in sys.argv:
        from .core.elevated_flash import run_helper_main
        sys.exit(run_helper_main(sys.argv))
    # PAD-1458: started hidden by the app's close; gives the space freed
    # inside its WSL disks back to Windows once the app is gone.
    if "--disk-giveback" in sys.argv:
        from .core.disk_giveback import helper_main
        sys.exit(helper_main(sys.argv))

    # PAD-1522: Explorer's right-click > Compact with PAD on a card image.
    # A small window of its own; the app is not started.
    if len(sys.argv) > 1 and sys.argv[1] == "--compact":
        from .webui.compact_window import main as _compact
        sys.exit(_compact(sys.argv[2:]))
    # PAD-1535: > Move with PAD, the card moved and kept compact.
    if len(sys.argv) > 1 and sys.argv[1] == "--move":
        from .webui.compact_window import main_move
        sys.exit(main_move(sys.argv[2:]))
    # PAD-1539: > Copy with PAD, the copy compact too.
    if len(sys.argv) > 1 and sys.argv[1] == "--copy":
        from .webui.compact_window import main_copy
        sys.exit(main_copy(sys.argv[2:]))

    # PAD-1936: the JJP key server by itself, in the notification area.
    if len(sys.argv) > 1 and sys.argv[1] == "--key-server":
        from .keyserver.tray import main as _keys
        sys.exit(_keys(sys.argv[2:]))

    # PAD-2776: PAD in the tray, and its helper that talks to the machine.
    if len(sys.argv) > 1 and sys.argv[1] == "--pages-tray":
        from .tray.icon import main as _pages
        sys.exit(_pages(sys.argv[2:]))
    if len(sys.argv) > 1 and sys.argv[1] == "--pages-machine":
        from .tray.helper import main as _hands
        sys.exit(_hands())

    # PAD-2512: the Emulate tab's Stern SAM game, in a process of its own.
    if len(sys.argv) > 1 and sys.argv[1] == "--sam-play":
        from .plugins.pinmame_classic.sam_play import main as _sam
        sys.exit(_sam(sys.argv[2:]))

    # Dev-only: when /next item worktrees exist, offer to run one of them
    # instead of this checkout (no-op everywhere else — see worktree_picker).
    from .worktree_picker import dev_pick_checkout
    if dev_pick_checkout():
        from .webui.host import main
        sys.exit(main(sys.argv[1:]))
