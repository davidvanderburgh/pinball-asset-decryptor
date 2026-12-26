"""The app for shot_pad2373.py, with a stand-in machine whose game can't tell if its coin door is open."""
import json
import os
import runpy
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, json.loads(os.environ["PAD2467"])["repo"])

from pinball_decryptor.core import remote_send          # noqa: E402


class Machine:
    def sh(self, script, timeout=20, check=True):
        return "plat runtime\nup 5000\npad1 4990 none back minus plus enter start left right\n"

    def close(self):
        pass


remote_send.connect = lambda address, **kw: Machine()
sys.argv[0] = os.path.join(HERE, "shot_pad2467_host.py")
runpy.run_path(sys.argv[0], run_name="__main__")
