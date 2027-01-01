# -*- coding: utf-8 -*-
"""The Big Lebowski's start of the Sound and video log (PAD-2754): padvm_py.so runs this file, as the folder's
padvm_proc.py or at the end of the mode runtime's, in the game's own Python before the game loads its sounds.
padplaylog.py is beside it."""
import imp
import os
import sys


def _listen():
    m = sys.modules.get("padplaylog")
    if m is None:
        m = imp.load_source("padplaylog", os.path.join(os.environ["PAD_PLAYLOG_PY"], "padplaylog.py"))

        def log(text):
            sys.stderr.write(text + "\n")
            sys.stderr.flush()
        m.hook_dp(log)


if os.environ.get("PAD_PLAYLOG_PY"):
    _listen()
