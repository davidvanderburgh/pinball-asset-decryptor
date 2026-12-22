"""PAD-2263: the order the Modes tab lists the person's modes in: by name either way, or an order of their own.

It is the list's order only. A project's modes keep their folders, so the card a build makes is the same whichever
way the list is sorted. That is why it is kept in the app's settings and not in the project: a file under ``modes/``
would read as an edit to build (``mode_write.modes_fingerprint``).

The page (static/js/tabs/modes_order.js) does the sorting. It names each list by a *scope*: a Stern project's folder,
or another maker's page and title.
"""

from .rpc import rpc

SETTINGS_KEY = "modes_list_order"
SORTS = ("name", "name_desc", "mine")
#: how many lists are remembered; the one changed longest ago goes first
MAX_LISTS = 200


def clean(sort, order):
    """``{"sort", "order"}`` as it is kept, or None when *sort* is not one of :data:`SORTS`."""
    if sort not in SORTS:
        return None
    ids = [str(x) for x in order if x] if isinstance(order, (list, tuple)) else []
    return {"sort": sort, "order": list(dict.fromkeys(ids))}


class ModesOrderMixin:
    def _init_order(self):
        self._orders = self._saved_orders()
        self.set(list_orders=self._orders)

    def _saved_orders(self):
        kept = (getattr(self.app, "_settings", None) or {}).get(SETTINGS_KEY)
        out = {}
        for scope, e in (kept.items() if isinstance(kept, dict) else ()):
            got = clean(e.get("sort"), e.get("order")) if isinstance(e, dict) else None
            if got:
                out[scope] = got
        return out

    @rpc
    def order_set(self, scope, sort, order=()):
        """Keep how the list *scope* is sorted, and the person's own order of it (mode ids)."""
        got = clean(sort, order)
        if not scope or got is None:
            return False
        orders = dict(self._orders)
        orders.pop(scope, None)
        orders[str(scope)] = got
        orders = dict(list(orders.items())[-MAX_LISTS:])
        self._orders = orders
        self.set(list_orders=orders)
        settings = getattr(self.app, "_settings", None)
        if isinstance(settings, dict):
            settings[SETTINGS_KEY] = orders
            self.app._save_settings()
        return True
