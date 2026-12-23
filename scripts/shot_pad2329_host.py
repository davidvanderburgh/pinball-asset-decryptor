"""Runs the app of the repo in argv[1] and, once the file argv[2] exists, asks its real multi-boot update question.
The card and the new release are the partition tables argv[3] and argv[4]; the Multi-boot tab is a stand-in."""
import os
import runpy
import sys
import threading
import time
from types import SimpleNamespace

repo, flag, card, new, *rest = sys.argv[1:]
sys.path.insert(0, repo)
sys.argv = [os.path.join(repo, "Pinball Asset Decryptor.pyw")] + rest
from pinball_decryptor import app as A                                       # noqa: E402
from pinball_decryptor.core import game_update as G                          # noqa: E402

first_init = A.App.__init__
rows = [SimpleNamespace(path="kk100_mod.raw", title="KING KONG"), SimpleNamespace(path="kk100.raw", title="KK LE")]
panel = SimpleNamespace(_loaded_card=card, _loaded_info={"layout": "parts"}, _rows=rows, _busy=False,
                        load_card=lambda c: True)


def ask(app):
    while not os.path.isfile(flag):
        time.sleep(0.2)
    G.multiboot_plan = lambda r, raw: ("King Kong LE 1.01", [(0, "stock", ""), (1, "keep", "Stern's own 1.00")])

    from pinball_decryptor.webui import multiboot_core
    multiboot_core.is_group = lambda r: False

    class Window:
        _multiboot_panel = panel

        def select_tab(self, _tab):
            pass
    stand_in = SimpleNamespace(window=Window(), msg_queue=app.msg_queue)
    stand_in._ask_on_ui = lambda t, m: A.App._ask_on_ui(app, t, m)
    A.App._start_multiboot_update(stand_in, card, new, None)


def init(self, *a, **k):
    threading.Thread(target=ask, args=(self,), daemon=True).start()
    first_init(self, *a, **k)


A.App.__init__ = init
runpy.run_path(sys.argv[0], run_name="__main__")
