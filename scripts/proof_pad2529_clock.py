"""PAD-2529: a growing log's lines with the wall clock before each, to set beside the stand-in light's: <log>"""
import sys
import time

with open(sys.argv[1], errors="replace") as f:
    while True:
        ln = f.readline()
        if ln:
            print("%.3f %s" % (time.time(), ln.rstrip()))
        else:
            time.sleep(.004)
