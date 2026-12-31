"""PAD-1827: Grab logs waits for a game being played to end, so the whole game is in the logs (PAD-1803 grabbed
mid-game and the replay had only ball 1: the runtime writes a ball's switches when the ball ends)."""
import time
import zipfile
from pathlib import Path

from pinball_decryptor.core import machine_care as C
from tests.test_machine_care import Machine, _wait
from tests.webui_harness import web_app

ROOT = Path(__file__).resolve().parent.parent
NOW = 1_800_000_000
START = '[trace] 1234 ms game 7 start at %d - godzilla_le 1.16.0, switches 1..120'
OVER = '[trace] 99999 ms game 7 over scores 1 0 0 0'


class Playing(Machine):
    """A machine whose trace answers come from *answers*, one a look (the last one kept)."""

    def __init__(self, answers, jjp=False):
        super().__init__()
        self.answers, self.jjp, self.looks = list(answers), jjp, []

    def sh(self, script, timeout=60, check=True):
        if script == C.maker_machines.kind_script():
            return 0, 'jjp\n' if self.jjp else 'stern\n'
        if 'ms game [0-9]+ (start|over)' in script:
            self.looks.append(script)
            return 0, self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return super().sh(script, timeout, check)


def clock(up=600):
    return 'now %d up %d.25\n' % (NOW, up)


def test_a_game_in_play_is_seen_and_one_over_or_never_started_is_not():
    assert C.game_in_play(Playing([START % (NOW - 125) + '\n' + clock()])) == (7, 125)
    assert C.game_in_play(Playing([OVER + '\n' + clock()])) is None
    assert C.game_in_play(Playing([clock()])) is None                     # no game recorded yet
    assert C.game_in_play(Playing([''])) is None                          # modes that do not record games
    # started before the machine last started: a power-off cut it, no over line will ever come
    assert C.game_in_play(Playing([START % (NOW - 4000) + '\n' + clock(up=600)])) is None
    # PAD-2715: the game program itself started after it, so a restart of the game cut it off
    assert C.game_in_play(Playing([START % (NOW - 125) + '\n' + clock() + 'game up 55000\n'])) is None
    assert C.game_in_play(Playing([START % (NOW - 125) + '\n' + clock() + 'game up 3000\ngame up 55000\n'])) == (7, 125)
    # no uptime (no /proc): the start line is all there is to go by
    assert C.game_in_play(Playing([START % (NOW - 30) + '\nnow %d up \n' % NOW])) == (7, 0)


def test_it_reads_the_trace_of_the_machine_it_is():
    m = Playing([clock()])
    C.game_in_play(m)
    assert C.INPUT_TRACE in m.looks[0].splitlines()[0] and 'jjpe' not in m.looks[0].splitlines()[0]
    m = Playing([clock()], jjp=True)
    C.game_in_play(m)
    assert '/jjpe/temp/pad_input_trace.log ' in m.looks[0]


def _fake_time():
    t = [0.0]
    return t, (lambda s: t.__setitem__(0, t[0] + s)), (lambda: t[0])


def test_the_wait_ends_when_the_game_does():
    t, sleep, mono = _fake_time()
    playing = START % (NOW - 60) + '\n' + clock()
    m = Playing([playing, playing, OVER + '\n' + clock()])
    heard = []
    got = C.wait_for_game_over(m, lambda g, s: heard.append((g, s)), sleep=sleep, clock=mono, poll=10)
    assert got == 'over' and heard == [(7, 60), (7, 60)] and len(m.looks) == 3 and t[0] >= 20
    # no game in play: no wait at all
    t, sleep, mono = _fake_time()
    assert C.wait_for_game_over(Playing([OVER + '\n' + clock()]), sleep=sleep, clock=mono) == 'none' and t[0] == 0
    # the next game already started when it looked: the one waited for is over
    nxt = START.replace('game 7', 'game 8') % NOW + '\n' + clock()
    assert C.wait_for_game_over(Playing([playing, nxt]), sleep=_fake_time()[1], clock=mono) == 'over'


def test_grab_now_and_the_cap_stop_the_wait():
    playing = START % (NOW - 60) + '\n' + clock()
    t, sleep, mono = _fake_time()
    asked = []
    got = C.wait_for_game_over(Playing([playing]), skip=lambda: asked.append(1) or len(asked) > 3, sleep=sleep,
                               clock=mono)
    assert got == 'skipped' and t[0] < 5
    t, sleep, mono = _fake_time()
    assert C.wait_for_game_over(Playing([playing]), sleep=sleep, clock=mono, cap=60, poll=10) == 'timeout'
    assert 60 <= t[0] < 80


def test_the_network_tab_waits_says_so_and_grab_now_grabs(tmp_path, monkeypatch):
    from pinball_decryptor.core import remote_send
    monkeypatch.setattr(C, 'GAME_POLL', 0.5)
    with web_app(tmp_path, mfr='stern') as w:
        svc = w.window.service('network')
        w.run(svc.on_show)
        w.call('network.set_address', '192.168.1.40')
        playing = START % (int(time.time()) - 200) + '\nnow %d up 9000\n' % int(time.time())
        made = []

        def connect(address):
            made.append(Playing([playing]))
            return made[-1]
        monkeypatch.setattr(remote_send, 'connect', connect)
        logs = tmp_path / 'logs.zip'
        monkeypatch.setattr(w.window, 'ask_save', lambda *a, **k: str(logs))
        assert w.call('network.grab_now') is False                       # nothing to stop
        assert w.call('network.grab_logs')
        _wait(w, lambda s: s.get('care_wait'))
        assert w.state('network')['care_wait'].startswith('A game is being played (for 3 min).')
        assert w.state('network')['care_busy'] == 'Waiting for the game to end'
        assert not logs.exists()
        made[-1].answers = [OVER + '\n' + clock()]                       # the game ends
        _wait(w, lambda s: not s.get('care_busy'))
        st = w.state('network')
        assert st['care_note'].startswith('The game ended. Saved ') and not st['care_wait'] and zipfile.is_zipfile(logs)

        logs.unlink()
        assert w.call('network.grab_logs')
        _wait(w, lambda s: s.get('care_wait'))
        made[-1].answers = [playing]
        assert w.call('network.grab_now')
        _wait(w, lambda s: not s.get('care_busy'))
        st = w.state('network')
        assert st['care_note'].endswith('The game was still being played, so its ball in play is not in the logs.')
        assert zipfile.is_zipfile(logs)


def test_both_machine_panels_show_the_wait_and_grab_now():
    for name in ('shell.js', 'tabs/network.js'):
        js = (ROOT / 'pinball_decryptor/webui/static/js' / name).read_text(encoding='utf-8')
        assert 'n.care_wait' in js and 'call("network.grab_now")' in js and '>Grab now<' in js
        assert 'it waits for the game to end, so the whole game is in the logs' in js
