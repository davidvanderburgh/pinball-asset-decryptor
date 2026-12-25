"""How a Barrels of Fun extract pairs with another version's (PAD-2364).

Apart from source_converter.py, which the Mac's Multi-boot container runs with only a few of PAD's files beside it.
"""

import os

from ...core.version_pairing import Layout
from .source_converter import EDITABLE_DIR_NAME, LEGACY_DIR_NAMES, _parse_imported_name


class EditableLayout(Layout):
    """PAD-2364: a changed editable copy is what the user edited; the imported file behind it is made from it."""

    def rebuilt(self, rel, changed):
        base, hash6 = _parse_imported_name(rel.rpartition("/")[2])
        if base is None:
            return False
        want = "%s-%s." % (os.path.splitext(base)[0], hash6)
        dirs = {EDITABLE_DIR_NAME, *LEGACY_DIR_NAMES}
        return any(dirs & set(r.split("/")[:-1]) and r.rpartition("/")[2].startswith(want) for r in changed)
