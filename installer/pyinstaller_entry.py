"""PyInstaller entry point — uses absolute imports instead of relative.

PyInstaller's frozen apps run as `__main__`, not as a package, so the
package-relative imports inside ``pinball_decryptor/__main__.py`` would
fail.  This shim launches the app with the proper absolute import path.
"""

import multiprocessing
import sys


if __name__ == "__main__":
    # Linux: the system's programs (ffmpeg above all) get the system's
    # libraries, not the bundle's older ones (PAD-837).  Before
    # freeze_support, which runs a multiprocessing worker and exits there:
    # workers start system programs too (PAD-875).
    from pinball_decryptor.core.desktop import guard_child_env
    guard_child_env()

    # Required so PyInstaller-frozen child processes spawned by multiprocessing
    # (Stern Spike 2 parallel audio decode) bootstrap instead of re-running the
    # app.  Must come before any app code runs.
    multiprocessing.freeze_support()

    if sys.argv[1:2] == ["--whisper-metal-worker"]:
        from pinball_decryptor.core.transcribe_metal import worker_main
        sys.exit(worker_main(*sys.argv[2:]))

    if sys.argv[1:2] == ["--whisper-cuda-worker"]:
        from pinball_decryptor.core.transcribe_cuda import worker_main
        sys.exit(worker_main())

    # The song splitter's helper (PAD-2286): a process of its own, so the
    # model's memory goes back when it ends and Cancel can end it.
    if sys.argv[1:2] == ["--stem-worker"]:
        from pinball_decryptor.core.stem_split import worker_main
        sys.exit(worker_main(sys.argv[2:]))

    if sys.argv[1:2] == ["--pages-tray"]:               # PAD-2776: PAD in the tray
        from pinball_decryptor.tray.icon import main as tray_main
        sys.exit(tray_main(sys.argv[2:]))

    if sys.argv[1:2] == ["--pages-machine"]:            # its helper, which talks to the machine
        from pinball_decryptor.tray.helper import main as hands_main
        sys.exit(hands_main())

    if sys.argv[1:2] == ["--sam-play"]:                 # PAD-2512: a Stern SAM game, for the Emulate tab
        from pinball_decryptor.plugins.pinmame_classic.sam_play import main as sam_main
        sys.exit(sam_main(sys.argv[2:]))

    if sys.argv[1:2] == ["--picture-worker"]:           # PAD-2285: Search by content's model
        from pinball_decryptor.core.picture_search import worker_main
        sys.exit(worker_main(sys.argv[2:]))

    if sys.argv[1:2] == ["--sound-worker"]:             # PAD-2653: the same for sounds
        from pinball_decryptor.core.sound_search import worker_main
        sys.exit(worker_main(sys.argv[2:]))

    if sys.argv[1:2] == ["--cutout-worker"]:            # PAD-2462: Cut out the subject's model
        from pinball_decryptor.core.cutout import worker_main
        sys.exit(worker_main(sys.argv[2:]))

    if sys.argv[1:2] == ["--word-times-worker"]:        # PAD-2565: when each word of a callout is said
        from pinball_decryptor.core.word_times import worker_main
        sys.exit(worker_main(sys.argv[2:]))

    if sys.argv[1:2] == ["--voice-worker"]:             # PAD-2284: the Voice studio's voice
        from pinball_decryptor.core.voice_tts import worker_main
        sys.exit(worker_main(sys.argv[2:]))

    if sys.argv[1:2] == ["--translate-worker"]:         # PAD-2336: Translate's words
        from pinball_decryptor.core.translate_model import worker_main
        sys.exit(worker_main(sys.argv[2:]))

    if sys.argv[1:2] == ["--voice-world-worker"]:       # PAD-2336: Translate's voice
        from pinball_decryptor.core.voice_world import worker_main
        sys.exit(worker_main(sys.argv[2:]))

    if sys.argv[1:2] == ["--voice-groups-worker"]:      # PAD-2335: Find voices' model
        from pinball_decryptor.core.voice_groups import worker_main
        sys.exit(worker_main(sys.argv[2:]))

    if sys.argv[1:2] == ["--film-music-worker"]:        # PAD-2779: the music finder of Draft from a movie
        from pinball_decryptor.core.film_music import worker_main
        sys.exit(worker_main(sys.argv[2:]))

    # Elevated flash-helper re-invocation (see core.elevated_flash): the frozen
    # binary re-execs itself as root to run the raw card write, with no GUI.
    if "--flash-helper" in sys.argv:
        from pinball_decryptor.core.elevated_flash import run_helper_main
        sys.exit(run_helper_main(sys.argv))

    # The MCP server an AI agent starts (PAD-844): the frozen binary with
    # --mcp, as ``python -m pinball_decryptor.mcp`` is on Windows.
    if "--mcp" in sys.argv:
        from pinball_decryptor.mcp import main as mcp_main
        sys.exit(mcp_main())

    # The Mac emulator's sound cushion (PAD-1109): the frozen binary with
    # --pace runs tools/spike2_emu/padrelay.py's pacer between docker exec and
    # ffplay, so the speaker is never starved by a lumpy transport. The app's
    # own Python, because a Mac has no other for certain; nothing of the GUI
    # is imported for it.
    if "--pace" in sys.argv:
        import importlib.util
        import os
        base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        # a Mac bundle keeps its data under Contents/Resources (PyInstaller 6
        # symlinks it from Contents/Frameworks, where _MEIPASS points); a
        # source tree keeps it beside installer/
        relay = ""
        for d in (base, os.path.join(base, os.pardir, "Resources"),
                  os.path.join(base, os.pardir)):
            cand = os.path.join(d, "tools", "spike2_emu", "padrelay.py")
            if os.path.isfile(cand):
                relay = cand
                break
        if not relay:
            print("[pace] no tools/spike2_emu/padrelay.py near %s" % base,
                  file=sys.stderr)
            sys.exit(2)
        spec = importlib.util.spec_from_file_location("padrelay", relay)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sys.exit(mod.pace_main(sys.argv[sys.argv.index("--pace") + 1:]))

    # A Stern card's modes on a Mac (PAD-2173): the frozen binary with
    # --mode-install runs tools/spike2_emu/mode_install.py, as "python3
    # mode_install.py" does on Windows and Linux; a Mac has no Python of its
    # own for certain. Run from that folder (mode_write.install_command).
    if sys.argv[1:2] == ["--mode-install"]:
        import importlib.util
        import os
        script = os.path.join(os.getcwd(), "mode_install.py")
        if not os.path.isfile(script):
            print("[mode] no mode_install.py in %s" % os.getcwd(), file=sys.stderr)
            sys.exit(2)
        spec = importlib.util.spec_from_file_location("mode_install", script)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sys.exit(mod.main(sys.argv[2:]))

    # Does this packaged app load every tab and every maker's modes (PAD-2259)?
    # The build scripts run it on what they built; no window opens.
    if sys.argv[1:2] == ["--check-bundle"]:
        from pinball_decryptor.webui.bundle_check import main as check_main
        sys.exit(check_main())

    from pinball_decryptor.webui.host import main
    sys.exit(main(sys.argv[1:]))
