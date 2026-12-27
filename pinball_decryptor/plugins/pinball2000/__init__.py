"""Williams Pinball 2000 plugin entry point (PAD-2571: Revenge From Mars and
Star Wars Episode I)."""


def register():
    # Imported in here, not at module level: a leaf module of this
    # package must not cost the whole app.  See plugins/__init__.py.
    from ...core.registry import register_manufacturer
    from .manufacturer import Pinball2000Manufacturer

    register_manufacturer(Pinball2000Manufacturer())
