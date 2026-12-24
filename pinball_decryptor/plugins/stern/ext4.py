"""The ext4 reader's old address.  It moved to :mod:`...core.ext4_reader`
(PAD-2426: every maker's disk images are browsed through it now).

This name IS that module, not a copy of its names, so ``from .ext4 import x``
and a test's patch of ``plugins.stern.ext4.Ext4Reader`` both still reach the
one reader."""

import sys

from ...core import ext4_reader

sys.modules[__name__] = ext4_reader
