"""PAD-2204: where a library card is now.

The card library keeps only the newest build of each game in its platform
folder (``D:\\Pinball\\images\\Stern\\spike3``); a replaced build moves to
that folder's ``older versions`` (``scripts/stern_library.py archive``).
A test that names a real card goes through :func:`card`, so it still
finds the build it was written for after a newer one arrives."""
import os

ARCHIVE = "older versions"


def card(path):
    """*path* if it is there, else the same card in its folder's
    ``older versions``, else *path* unchanged (the test skips as before)."""
    if os.path.exists(path):
        return path
    folder, name = os.path.split(path)
    old = os.path.join(folder, ARCHIVE, name)
    return old if os.path.exists(old) else path


def in_library(folder, name):
    """``card(os.path.join(folder, name))``."""
    return card(os.path.join(folder, name))
