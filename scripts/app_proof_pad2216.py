"""PAD-2216 end-to-end proof: the Emulate JJP tab's Find the key's game on
the REAL rig (rig 0, labelled by PAD_LABEL), over the images given.

    python scripts/app_proof_pad2216.py <picked.iso> <history.iso>...

The folder scan is off so a proof does not restore every image in the
folder; everything else is the tab's own code.
"""
import functools
import os
import sys
import tempfile
import time
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.webui_harness import web_app                  # noqa: E402
from pinball_decryptor.webui import emulate_jjp_core as jjp  # noqa: E402
from pinball_decryptor.webui import emulate_jjp_common as common  # noqa: E402
import pinball_decryptor.webui.tabs.emulate_jjp as mod   # noqa: E402

picked, history = sys.argv[1], sys.argv[2:]
jjp.probe_candidates = functools.partial(jjp.probe_candidates,
                                         scan_dirs=False)
common.rig_off = lambda: False
mod.rig_off = lambda: False
with web_app(pathlib.Path(tempfile.mkdtemp(prefix="pad2216_")), mfr="jjp",
             settings={"path_history": {"jjp": {
                 "jjp_emulate_iso": history}}}) as w:
    svc = w.window.service("emulate_jjp")
    svc._refuse_off = lambda: False
    svc._poll_now = lambda: None
    w.call("ui.set", "emulate_jjp", "iso", picked)
    t0 = time.time()
    print("find_key_game ->", svc.find_key_game(), flush=True)
    while True:
        time.sleep(1)
        w.drain()
        if not svc._finding and not w.state("emulate_jjp")["find_busy"]:
            break
    s = w.state("emulate_jjp")
    for e in w.window.log_history():
        if e["text"].startswith("JJP: "):
            print(e["text"])
    print("SECS %d" % (time.time() - t0))
    print("KEY_MSG", s["key_msg"])
    print("ISO", svc.iso_path())
    print("SAVED", w.app._settings.get("jjp_key_title"))
print("ALL DONE")
