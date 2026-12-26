#!/usr/bin/env python3
"""s3swap.py - put changed pictures into a Spike 3 save state (PAD-2381).

A picture is in the renderer's journal (glstate.bin), in the game's memory
(pages-*.img), in both, or in neither when its scene has not been loaded yet.
The search and the writing are pinball_decryptor/core/criu_swap.py, shared with
the other rigs (PAD-2502).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from pinball_decryptor.core.criu_swap import (PAGE, PROBE, Refused, _freed,  # noqa: E402,F401
                                              _links, find, probe, put)
