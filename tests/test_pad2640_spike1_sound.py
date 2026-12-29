"""PAD-2640: Spike 1 games on Windows were silent.

The Spike 1 tab starts the Windows player itself and asked playaudio.sh for its
`relay` sink, whose listener that player dials. PAD-1109 took the listener out
of that sink for the Mac, so the player dialled a port nobody held. The tab now
asks for a sink of its own, and this plays bytes through it.
"""
import os
import re
import signal
import socket
import subprocess
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLAY = os.path.join(ROOT, "tools", "spike2_emu", "playaudio.sh")
TAB = os.path.join(ROOT, "pinball_decryptor", "webui", "tabs",
                   "emulate_spike1.py")


def _tab_sink():
    with open(TAB, encoding="utf-8") as f:
        return re.search(r'"PAD_AUDIO_SINK=(\w+)"', f.read()).group(1)


def test_the_sink_the_tab_asks_for_is_one_that_listens():
    with open(PLAY, encoding="utf-8") as f:
        play = f.read()
    body = play[play.index('if [ "$SINK" = %s ]; then' % _tab_sink()):]
    body = body[:body.index("\nfi\n")]
    assert 'padrelay.py" "$FIFO" "$PORT"' in body


@pytest.mark.skipif(not sys.platform.startswith("linux"),
                    reason="needs a FIFO and the rig's Linux shell")
def test_a_player_that_connects_hears_the_game(tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    fifo = str(tmp_path / "audio.fifo")
    # playaudio.sh wants an ffmpeg before it picks a sink; this one never runs it, and CI's Linux has none
    ffmpeg = tmp_path / "bin" / "ffmpeg"
    ffmpeg.parent.mkdir()
    ffmpeg.write_text("#!/bin/sh\nexit 1\n")
    ffmpeg.chmod(0o755)
    env = dict(os.environ, PATH="%s:%s" % (ffmpeg.parent, os.environ["PATH"]), PAD_AUDIO_SINK=_tab_sink(), PAD_AUDIO_FMT_FIXED="1",
               PAD_AUDIO_PORT=str(port))
    with open(tmp_path / "log", "w") as log:
        p = subprocess.Popen(
            ["bash", PLAY, fifo, "44100", "2", str(tmp_path / "audio.fmt")],
            env=env, stdout=log, stderr=log, start_new_session=True)
    try:
        conn, end = None, time.monotonic() + 30
        while conn is None and time.monotonic() < end:
            try:
                conn = socket.create_connection(("127.0.0.1", port), 1)
            except OSError:
                time.sleep(0.1)
        assert conn, (tmp_path / "log").read_text()
        pcm = bytes(range(1, 201)) * 40
        with conn, open(fifo, "wb", buffering=0) as game:
            conn.settimeout(10)
            game.write(pcm)
            got = b""
            while len(got) < len(pcm):
                chunk = conn.recv(65536)
                assert chunk, "the relay hung up"
                got += chunk
        assert got == pcm
    finally:
        os.killpg(p.pid, signal.SIGTERM)
        p.wait(10)
