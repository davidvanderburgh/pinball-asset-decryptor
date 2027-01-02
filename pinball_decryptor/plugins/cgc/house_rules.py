"""The settings house rules switch on a Chicago Gaming machine (PAD-2815): its part of :mod:`...core.house_rules`.

These games keep their settings in a memory chip on the board and write it themselves, so there is no file to change.  The
library that goes on with Remote access (``tools/cgc_emu/cgc_house.c``) has the game change them itself, at once and only
between games.  It says what they are now and how far each goes, and takes no value the game's own menu doesn't have."""
import random
import time

from ...core import live_settings as L, ssh_cgc

#: nothing is held and nothing backed up: the game runs on
AT_ONCE = True
NO_LIBRARY = ("This machine's card was written before house rules worked on Chicago Gaming games. Write it again with this "
              "version, or Send it, and try again. If you just did, wait until the game has started.")
DONE, IN_GAME = 1, 2
PLAYING = "A game is being played. Switch when it is over."
#: how long the game gets to answer, in looks a second apart
LOOKS = 12
_ASK = """p=%(ask)s; printf '%%s\\n' '%(text)s' > "$p.new" && mv -f "$p.new" "$p"
for i in %(looks)s; do
  sleep 1
  read -r a b c d n r < %(state)s 2>/dev/null && [ "$n" = %(number)d ] && [ "$r" != 0 ] && break
done
rm -f "$p" "$p.new"
"""


class Rules:
    def __init__(self, machine, game):
        self.title = game
        self._take(machine, ssh_cgc.HOUSE_LOOK)

    def _take(self, machine, script, timeout=30):
        from ...core.machine_care import _sh
        house = ssh_cgc.read_house(_sh(machine, script, timeout))
        if house is None or not house["values"]:
            raise L.error(NO_LIBRARY)
        steps = {"volume": L.volumes, "free_play": lambda low, high: L.flag(0, 1),
                 "competition": lambda low, high: L.flag(0, 1)}
        self.knobs = {k: L.Knob(steps.get(k, L.numbers)(low, high), now) for k, (now, low, high) in house["values"].items()}
        return house

    def get(self, setting):
        return self.knobs[setting].get() if setting in self.knobs else None

    def limits(self, setting):
        return self.knobs[setting].limits()

    def fit(self, setting, value):
        return self.knobs[setting].fit(value)

    def word(self, setting, value):
        return self.knobs[setting].word(value)

    def put(self, setting, value):
        return self.knobs[setting].put(value) if setting in self.knobs else None

    def scores(self):
        return b""                              # the library changes the seven settings and nothing else

    def _ask(self, machine, values):
        number = random.randrange(1, 10 ** 9)
        text = "%d %s end" % (number, " ".join("%s=%d" % pair for pair in sorted(values.items())))
        house = self._take(machine, _ASK % dict(ask=ssh_cgc.HOUSE_ASK, state=ssh_cgc.HOUSE_STATE, text=text, number=number,
                                                looks=" ".join(map(str, range(LOOKS)))) + ssh_cgc.HOUSE_LOOK, LOOKS + 30)
        now = {k: v[0] for k, v in house["values"].items()}
        return house["result"] if house["number"] == number else 0, now

    def write(self, machine):
        new = {k: knob.at for k, knob in self.knobs.items() if knob.at != knob.was}
        old = {k: self.knobs[k].was for k in new}
        if not new:
            return
        result, now = self._ask(machine, new)
        if result == DONE and all(now.get(k) == v for k, v in new.items()):
            return
        moved = {k: v for k, v in old.items() if now.get(k) != v}
        if moved:
            time.sleep(1)
            _result, now = self._ask(machine, moved)
        if result == IN_GAME:
            raise L.error(PLAYING)
        raise L.error(L.FAILED if all(now.get(k) == v for k, v in old.items())
                      else "Not all of the settings changed. Look at them in the machine's own menu.")
