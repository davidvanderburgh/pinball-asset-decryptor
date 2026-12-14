"""Pedretti Gaming plugin entry point (PAD-2105: the Funhouse 2.0 kit)."""


def register():
    # Imported in here, not at module level: a leaf module of this
    # package must not cost the whole app.  See plugins/__init__.py.
    from ...core.registry import register_manufacturer
    from .manufacturer import PedrettiManufacturer

    register_manufacturer(PedrettiManufacturer())
