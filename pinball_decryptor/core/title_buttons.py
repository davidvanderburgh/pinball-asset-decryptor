"""PAD-2373: remote buttons on the makers whose games run PAD's own mode runtime (Jersey Jack, Spooky, Pinball
Brothers, Barrels of Fun, American Pinball, Dutch Pinball).

The runtime does the pressing; this is what tells it to.  A title's mode folder gets a ``buttons.cfg`` when the
project's Remote buttons is ticked: ``remote_buttons = on`` and the game's own switch behind each button.  Without
that file (or with anything else on that line) the runtime never looks at a request, so a game built with the box
unticked can't be pressed from anywhere.  What the app writes to the running machine is in core/remote_buttons.py.

``door = <switch> <0|1>`` names the coin-door switch and what it reads with the door open: a press then needs the
door open.  A game with no known door switch has no such line, and its runtime takes a press only when it carries
the word ``sure``, which the app adds once the person has said nobody's hand is in the machine.
"""
import os
from pathlib import Path

from . import card_extras

CFG = 'buttons.cfg'
NAMES = ('back', 'minus', 'plus', 'enter', 'start', 'left', 'right')
OFF_TEXT = 'remote_buttons = off\n'


def _names(*switches, door=''):
    out = dict(zip(NAMES, switches))
    return dict(out, door=door) if door else out


_BOF = ('exit', 'down', 'up', 'enter', 'start', 'flipper_button_ll', 'flipper_button_lr')
_AP = ('exit', 'down', 'up', 'enter', 'startButton', 'flipperLwL', 'flipperLwR')
_UNITY_NUMBERS = ('94', '93', '92', '91', '87', '86', '80')
_UNITY_NAMES = ('backButton', 'volumeDown', 'volumeUp', 'menuButton', 'startButton', 'leftFlipper', 'rightFlipper')
_PB = ('73', '74', '71', '72', '75', '77', '78')

#: a title's game key (its port's ``game``) -> its switches.  Read off each game on its rig.  A Jersey Jack game
#: needs none: its library knows the cabinet board, the same on every one.
SWITCHES = {
    'queen': _names(*_PB), 'alien': _names(*_PB), 'abba': _names('10', '11', '12', '13', '5', '16', '18'),
    'dune': _names(*_BOF, door='interlock 0'), 'labyrinth': _names(*_BOF, door='interlock 0'),
    'legends_of_tera': _names(*_BOF),
    'bbq': _names(*_AP, door='coinDoor 0'), 'galactic_tank_force': _names(*_AP, door='coinDoor 0'),
    'hot_wheels': _names(*_AP, door='coinDoor 0'), 'legends_of_valhalla': _names(*_AP, door='coinDoor 0'),
    'oktoberfest': _names(*_AP, door='coinDoor 0'), 'houdini': _names(*_AP),
    'alice_cooper': _names(*_AP), 'rick_and_morty': _names(*_AP),
    'big_lebowski': _names('menu1', 'menu2', 'menu3', 'menu4', 'startButton', 'flipperLwL', 'flipperLwR',
                           door='coinDoor 0'),
    'beetlejuice': _names(*_UNITY_NUMBERS), 'scooby_doo': _names(*_UNITY_NUMBERS),
    'evil_dead': _names(*_UNITY_NUMBERS),
    'texas_chainsaw': _names(*_UNITY_NAMES), 'halloween_78': _names(*_UNITY_NAMES),
    'ultraman': _names(*_UNITY_NAMES),
}
#: the two whose normal update takes no custom modes: their buttons ride with the remote access files instead
#: (``padssh/``, core/ssh_dp.py and core/ssh_bof.py), which already start the game
WITH_REMOTE_ACCESS = ('big_lebowski', 'labyrinth')

UNKNOWN = ('Remote buttons are not in this build: the app does not know this version of the game.')
NO_BUTTONS = 'Remote buttons are not in this build: this game has no way to take them.'
NEEDS_REMOTE = ('Remote buttons need remote access. Tick Remote access on the Network tab too, or the machine '
                'cannot be reached to press them.')
ON = 'Remote buttons on: they can be pressed from this computer over remote access.'


def choice(project):
    """The project's Remote buttons box: True, False, or None when it was never touched."""
    rec = card_extras.load_buttons(project)
    return None if rec is None else bool(rec.get('enabled'))


def text(cap, game):
    """``buttons.cfg`` with the option on, or '' for a game that can't take it."""
    where = {} if cap == 'jjp_modes' else SWITCHES.get(game)
    if where is None:
        return ''
    return 'remote_buttons = on\n' + ''.join('%s = %s\n' % kv for kv in where.items())


def _game(mod, label):
    return (mod.load_port(label) or {}).get('game', '') if label else ''


def _remote_on(project):
    try:
        return bool((card_extras.configuration(project) or {}).get('enabled'))
    except card_extras.ExtrasError:
        return False


def _put(path, data):
    old = None
    if os.path.isfile(path):
        with open(path, 'rb') as f:
            old = f.read()
    if old != data:
        with open(path, 'wb') as f:
            f.write(data)


def sync(cap, mod, label, project, log=None):
    """Bring *label*'s mode folder in line with the project's box; every build does it before it packs the folder.
    True when the build carries the buttons.  *cap* is the maker's Modes capability, *mod* its module.

    A folder that had them on once keeps the file, saying off: a machine that got them from an earlier build is
    then told to stop, also by a Send, which takes nothing off."""
    log = log or (lambda *a, **k: None)
    want = bool(choice(project))
    if not label:
        if want:
            log(UNKNOWN, 'warning')
        return False
    game = _game(mod, label)
    if game in WITH_REMOTE_ACCESS:
        return False                                    # remote_files() has them
    said = text(cap, game) if want else ''
    if want and not said:
        log(NO_BUTTONS, 'warning')
    folder = mod.title_dir(label, seed=bool(said))
    path = os.path.join(folder, CFG) if folder else ''
    if said:
        _put(path, said.encode('ascii'))
        log(ON, 'success')
        if not _remote_on(project):
            log(NEEDS_REMOTE, 'warning')
    elif path and os.path.isfile(path):
        _put(path, OFF_TEXT.encode('ascii'))
    return bool(said)


def is_on(path):
    """Whether the ``buttons.cfg`` at *path* turns the option on (the words for what a build carries)."""
    try:
        with open(path, encoding='ascii', errors='replace') as f:
            return any(ln.split('#')[0].replace(' ', '').strip() == 'remote_buttons=on' for ln in f)
    except OSError:
        return False


# ---------------------------------------------------------------- Big Lebowski and Labyrinth: with remote access
TOOLS = Path(__file__).resolve().parents[2] / 'tools'


def remote_files(cap, mod, label, project, scratch, log=None):
    """What goes into the update's ``padssh/`` folder beside the remote access files, ``[(name, bytes, mode)]``:
    the runtime with nothing but the buttons in it.  Empty when the box was never touched."""
    log = log or (lambda *a, **k: None)
    want = choice(project)
    if want is None:
        return []
    if want and not label:
        log(UNKNOWN, 'warning')
        return []
    game = _game(mod, label)
    if label and game not in WITH_REMOTE_ACCESS:
        return []
    python = cap == 'dp_modes'
    at = 'vm/' if python else 'pad/modes/'
    if not want:
        return [(at + CFG, OFF_TEXT.encode('ascii'), 0o644)]
    if not _remote_on(project):
        log(NEEDS_REMOTE, 'warning')
        return []
    said = text(cap, game).encode('ascii')
    if python:
        out = [('vm/padvm_py.so', (TOOLS / 'padvm' / 'padvm_py.so').read_bytes(), 0o755),
               ('vm/padvm_proc.py', (TOOLS / 'padvm' / 'padvm_proc.py').read_bytes().replace(b'\r\n', b'\n'), 0o644),
               (at + CFG, said, 0o644)]
    else:
        folder, pad = os.path.join(scratch, 'buttons'), os.path.join(scratch, 'pad')
        os.makedirs(folder)
        with open(os.path.join(folder, 'title.cfg'), 'w', encoding='ascii', newline='\n') as f:
            f.write('game = %s\n' % game)
        _put(os.path.join(folder, CFG), said)
        mod.stage(label, pad, folder=folder)
        out = []
        for root, _dirs, names in os.walk(pad):
            for n in sorted(names):
                full = os.path.join(root, n)
                rel = os.path.relpath(full, pad).replace(os.sep, '/')
                with open(full, 'rb') as f:
                    out.append(('pad/' + rel, f.read(), 0o644))
    log(ON, 'success')
    return out
