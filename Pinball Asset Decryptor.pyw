"""Double-click launcher (no console window)."""

import multiprocessing
import os
import sys

# Guarded so worker processes spawned via multiprocessing (the Stern Spike 2
# parallel audio decode) re-import this module without re-launching the GUI.
if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    # PAD-1522: Explorer's right-click > Compact with PAD on a card image.
    # A small window of its own; the app is not started.
    if len(sys.argv) > 1 and sys.argv[1] == "--compact":
        from pinball_decryptor.webui.compact_window import main as _compact
        sys.exit(_compact(sys.argv[2:]))
    # PAD-1535: > Move with PAD, the card moved and kept compact.
    if len(sys.argv) > 1 and sys.argv[1] == "--move":
        from pinball_decryptor.webui.compact_window import main_move
        sys.exit(main_move(sys.argv[2:]))
    # PAD-1539: > Copy with PAD, the copy compact too.
    if len(sys.argv) > 1 and sys.argv[1] == "--copy":
        from pinball_decryptor.webui.compact_window import main_copy
        sys.exit(main_copy(sys.argv[2:]))
    # PAD-1936: the JJP key server by itself, in the notification area.
    if len(sys.argv) > 1 and sys.argv[1] == "--key-server":
        from pinball_decryptor.keyserver.tray import main as _keys
        sys.exit(_keys(sys.argv[2:]))
    # PAD-2776: PAD in the tray, and its helper that talks to the machine.
    if len(sys.argv) > 1 and sys.argv[1] == "--pages-tray":
        from pinball_decryptor.tray.icon import main as _pages
        sys.exit(_pages(sys.argv[2:]))
    if len(sys.argv) > 1 and sys.argv[1] == "--pages-machine":
        from pinball_decryptor.tray.helper import main as _hands
        sys.exit(_hands())
    # Dev-only: when /next item worktrees exist, offer to run one of them
    # instead of this checkout (no-op everywhere else — see worktree_picker).
    from pinball_decryptor.worktree_picker import dev_pick_checkout
    if dev_pick_checkout():
        # The web UI is the app; PAD_UI=tk starts the old Tk window until the
        # cut-over release removes it.
        if os.environ.get("PAD_UI", "").lower() == "tk":
            from pinball_decryptor.app import App
            App().run()
        else:
            from pinball_decryptor.webui.host import main
            sys.exit(main(sys.argv[1:]))
