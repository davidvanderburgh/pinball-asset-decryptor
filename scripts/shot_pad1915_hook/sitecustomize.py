"""PAD-1915 shot stand-in, loaded by the shot server's Python at start-up (PYTHONPATH puts this folder first).

The machine is a one-game Godzilla card on a 32 GB SD card: the real partition table of a stock-layout Godzilla
1.16 card (PAD1915_CARD), its game partition 6.4 GB with 0.8 GB free.  The Send compares nothing: it goes straight
to the app's own game-partition room check with a build that adds 5.8 GB (the V2.3 Kaiju Edition build over the
V1.5 one), so the dialog the user sees is the one the real check gives, before and after the fix."""
import os
import types

if os.environ.get("PAD1915_CARD"):
    from pinball_decryptor.core import remote_send as rs
    from pinball_decryptor.plugins.stern import spike3

    with open(os.environ["PAD1915_CARD"], "rb") as _f:
        _PARTS = spike3.parse_partitions(_f)
        _f.seek(0)
        _MBR = _f.read(512)
    _LAYOUT = {p["index"]: (p["start_lba"], p["sectors"]) for p in _PARTS}
    _CARD_SECTORS = 62333952                    # a 32 GB SD card (31.9 GB)

    class _Machine(object):
        _boot = "boot-1"

        def layout(self):
            return dict(_LAYOUT)

        def free(self, mount):
            return 800 * 10 ** 6 if mount == rs.GAMES else 120 << 20

        def close(self):
            pass

        def pause_game(self):
            pass

        def screen_stopped(self, changed):
            pass

        def screen_changing(self):
            pass

        def sh(self, script, stdin=b"", timeout=600, check=True):
            if script == "cat /sys/block/mmcblk0/size":
                return 0, "%d\n" % _CARD_SECTORS
            if script.startswith("du -sk"):
                return 0, "20000\n"
            if "hexdump" in script:
                return 0, _MBR.hex() + "\n"
            return 0, ""

    rs.connect = lambda address, log=None, look=True: _Machine()

    def _send_image(image, machine, log=None, progress=None, cancel=None, replace_menu_card=False):
        op = types.SimpleNamespace(kind="put", path="/games/godzilla/kaiju_videos.bin", size=5800 * 10 ** 6)
        try:
            rs._check_games_room(machine, {rs.GAMES: [op]}, {}, set())
        except rs.SendError as e:
            if hasattr(e, "platform"):
                e.platform = "stern-spike2"
            raise
        return "sent"

    rs.send_image = _send_image
    from pinball_decryptor.core import machine_backups
    machine_backups.before_send = lambda *a, **k: None
