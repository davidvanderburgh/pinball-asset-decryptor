"""PAD-2265: names in the order a person looks for them: A to Z, any case, numbers as numbers (drop_targets_2 before
drop_targets_10). The browser's side is ``az`` in ``webui/static/js/tabs/modes_blocks.js``."""
import re


def name_key(name):
    """Sort key for a name. The split alternates words and digits, so two keys always compare."""
    parts = re.split(r"([0-9]+)", str(name or "").strip().casefold())
    return [int(t) if i % 2 else t for i, t in enumerate(parts)]


def by_name(items, name=None):
    """*items* in name order (*name* reads an item's name; the item itself without it). Equal names keep their order."""
    return sorted(items, key=lambda x: name_key(name(x) if name else x))
