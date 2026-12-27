"""The app's server for scripts/shot_pad2557_motion.py: a pretend translator that knows the film's lines and does as many of them
as the film asks for, so a batch comes when the film wants it.  Nothing here ships in the app."""
import sys
import threading

import shot_pad2471_host  # noqa: F401 - shot_state
from pinball_decryptor.core import translate_model, voice_world
from pinball_decryptor.webui import host, translate, window
from pinball_decryptor.webui.rpc import rpc
from shot_pad2557_lines import LINES

SAID = {en.upper(): de for en, de in LINES}
_more = threading.Condition()
_asked = [0]
_done = [0]


class Translator:
    def __init__(self, lang):
        pass

    def __call__(self, text):
        return SAID.get(text.strip().upper(), text), -0.1

    def close(self):
        pass


class Proposer(translate.T.Proposer):
    def propose(self, text):
        with _more:
            while _done[0] >= _asked[0]:
                _more.wait()
            _done[0] += 1
        end = "." if text.endswith(".") else ""
        return {"text": SAID[text.rstrip(".").upper()] + end, "short": [], "source": "model", "look": ""}


@rpc
def shot_lines(self, n):
    with _more:
        _asked[0] += n
        _more.notify_all()
    return True


translate_model.Translator = Translator
translate_model.missing = lambda lang: []
voice_world.missing = lambda: []
voice_world.why_not = lambda: ""
translate.T.Proposer = Proposer
translate._SHOW_EVERY = -1
window.WebWindow.shot_lines = shot_lines
_tick = translate.TranslateMixin._tr_tick
translate.TranslateMixin._tr_tick = lambda self, tr, done, total: _tick(self, tr, done, total) if done == _asked[0] else None

if __name__ == "__main__":
    sys.exit(host.main())
