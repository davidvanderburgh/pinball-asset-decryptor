"""PAD-2580 proof: how bright a Jersey Jack game's lamp boards are, twice a second: the sum of the last frame of every LED
page as the game wrote it. python3 proof_pad2580_jjp_lamps.py <tools/jjp_emu> <out>, as root beside the running game."""
import sys
import time

sys.path.insert(0, sys.argv[1])
import jjpsw  # noqa: E402

shm = None
with open(sys.argv[2], "w") as out:
    while True:
        try:
            shm = shm or jjpsw.SwitchShm()
            pages = shm.led_pages()
            out.write("%.1f %d\n" % (time.monotonic(), sum(sum(v) for v in pages.values())))
            out.flush()
        except Exception as e:      # the game is still starting
            shm = None
            out.write("# %s\n" % e)
        time.sleep(0.5)
