"""PAD-2494: the game's own modes on the Modes page of every maker that keeps its modes in a title's folder.

:func:`own` makes the page mixin a maker's Modes page adds: ``<ns>_own_set`` and ``<ns>_own_reset`` for the page to
call, and ``_<ns>_own`` for its state (``own``: core/stock_files.py ``state``, or None where the maker's runtime
changes no mode of the game's).
"""
from ..core import stock_files as SF
from .rpc import rpc


def own(ns, api):
    """The mixin for the page whose calls start ``ns``; *api*() is the maker's custom_modes."""
    def attr(self, name):
        return getattr(self, "_%s_%s" % (ns, name))

    def _own(self):
        label = attr(self, "label")
        if not label or not SF.offered(ns):
            return None
        return SF.state(api().title_dir(label), api().load_port(label) or {})

    def _do(self, what, *args):
        label = attr(self, "need")()
        if not SF.offered(ns):
            raise ValueError("This game's own modes can't be changed")
        what(api().title_dir(label), api().load_port(label) or {}, *args)
        attr(self, "publish")(own=_own(self), check=attr(self, "check_state")())
        return True

    def own_set(self, name, key, value):
        """One thing about one of the game's own modes, saved at once; "" is as the game has it."""
        return _do(self, SF.set_key, name, key, value)

    def own_reset(self, name):
        """One of the game's own modes, as it came."""
        return _do(self, SF.reset, name)

    return type("OwnMixin_" + ns, (), {"_%s_own" % ns: _own, ns + "_own_set": rpc(own_set),
                                       ns + "_own_reset": rpc(own_reset)})
