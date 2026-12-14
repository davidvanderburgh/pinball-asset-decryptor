"""PAD-2091: Offline Insider (core/offline_insider.py): padagent and the Home Team put on a Spike 2 card, started
by Stern's conagent_monitor in place of conagent, and taken off again."""
import hashlib
import uuid

import pytest

from pinball_decryptor.core import offline_insider as OI, staged_changes
from pinball_decryptor.core.card_extras import ExtrasError
from pinball_decryptor.plugins.stern.ext4 import Ext4Reader
from tests.test_wifi_card import build

# /etc/init.d/conagent_monitor as Stern ships it (D&D LE 1.11, Venom, John Wick: the same few lines)
STOCK = '#!/bin/sh\n\nif [ -x $1 ]; then\n\twhile [ true ] ;\n\tdo\n\t\t$1\n\t\tsleep 1\n\tdone\nfi\n\nexit 5\n'


def test_the_start_up_script_runs_padagent_in_place_of_conagent_and_gives_the_stock_one_back():
    on = OI.monitor_text(STOCK, True)
    assert on.index(OI.HOOK_BEGIN) < on.index('if [ -x $1 ]') and 'set -- ' + OI.BIN in on
    assert OI.monitor_text(on, True) == on and OI.monitor_text(on, False) == STOCK
    assert OI.monitor_text(STOCK, False) == STOCK
    with pytest.raises(ExtrasError, match='not one this app knows'):
        OI.monitor_text('#!/bin/sh\nexec /games/conagent\n', True)


def test_the_bundled_agent_is_the_one_committed_and_needs_no_library():
    data = OI.agent_bytes()
    assert hashlib.sha256(data).hexdigest() == OI.AGENT_SHA256 and data[:4] == b'\x7fELF'
    assert data[18:20] == b'\x28\x00' and b'/lib/ld-linux' not in data           # a static ARM program
    assert b'/usr/local/spike/agent.uds' in data and b'padinsider.cfg' in data


def test_the_home_team_is_cleaned_and_a_player_keeps_their_id(tmp_path):
    team = OI.clean_team([{'name': '  Ann   Lee ', 'initials': 'a.l'}, {'name': ''}, 'junk',
                          {'name': 'Bo\x01b', 'initials': ''}] + [{'name': 'P%d' % i} for i in range(20)])
    assert len(team) == OI.MAX_TEAM and team[0]['name'] == 'Ann Lee' and team[0]['initials'] == 'AL'
    assert team[1] == dict(team[1], name='Bob', initials='BOB')
    assert all(uuid.UUID(p['uuid']).version == 4 for p in team)
    assert OI.load(tmp_path) == {'on': False, 'team': []}
    OI.set_team(tmp_path, [{'name': 'Ann', 'initials': 'ANN'}])
    ann = OI.load(tmp_path)['team'][0]['uuid']
    OI.set_on(tmp_path, True)
    OI.set_team(tmp_path, [{'name': 'Cy'}, {'name': 'ann', 'initials': 'AN'}])  # same name, other case
    c = OI.load(tmp_path)
    assert c['on'] and c['team'][1]['uuid'] == ann and c['team'][0]['uuid'] != ann
    assert staged_changes.load(tmp_path)[OI.STAGED_KEY]['on'] is True
    cfg = OI.cfg_text(c['team'])
    assert 'user %s AN ann\n' % ann in cfg and cfg.count('\nuser ') == 2


def _card(tmp_path):
    return build(tmp_path, extra={'etc/init.d/conagent_monitor': STOCK.encode()})


def _root(path):
    with open(path, 'rb') as f:
        info = OI.inspect_image(path)
        f.seek(0)
        p2 = info['partition']
        r = Ext4Reader(f, p2[2], p2[3])
        return info, OI._read(r, OI.MONITOR).decode(), OI._read(r, OI.BIN, 4 << 20)


def test_on_puts_the_agent_and_team_on_the_card_and_off_takes_them_away(tmp_path):
    image = _card(tmp_path)
    out = tmp_path / 'out.raw'
    out.write_bytes(image.read_bytes())
    assert OI.inspect_image(str(image))['enabled'] is False
    team = OI.clean_team([{'name': 'David', 'initials': 'DAV'}])
    text = OI.apply_to_build(str(image), str(out), {'on': True, 'team': team})
    assert text == OI.note({'on': True, 'team': team}) and '1 Home Team player)' in text
    info, script, agent = _root(str(out))
    assert info['enabled'] and info['cfg'] == OI.cfg_text(team, OI.FALLBACK_MODEL) and script == OI.monitor_text(STOCK, True)
    assert hashlib.sha256(agent).hexdigest() == OI.AGENT_SHA256
    assert _root(str(image))[1] == STOCK                                          # the original is never written
    OI.apply_to_build(str(image), str(out), {'on': False, 'team': team})
    info, script, agent = _root(str(out))
    assert not info['enabled'] and not info['file'] and script == STOCK and not agent


def test_the_choice_only_reaches_a_build_that_needs_it(tmp_path):
    image = _card(tmp_path)
    proj = tmp_path / 'proj'
    proj.mkdir()
    assert OI.validate_request(str(image), str(proj)) is None                     # never chosen
    OI.set_on(proj, True)
    assert OI.validate_request(str(image), str(proj))['on'] is True
    other = build(tmp_path / 'b', extra={'etc/init.d/conagent_monitor': b'#!/bin/sh\nexec /games/conagent\n'})
    with pytest.raises(ExtrasError, match='not one this app knows'):
        OI.validate_request(str(other), str(proj))
    OI.set_on(proj, False)
    assert OI.validate_request(str(other), str(proj)) is None                     # off and nothing to take away


def test_the_tick_help_is_plain_and_says_its_default():
    assert OI.TICK_HELP.endswith('Off by default.') and 'see ' not in OI.TICK_HELP.lower()


class _FakeTable:
    def __init__(self, entries):
        self.entries = entries
        self.by_name = {n: i for i, n in enumerate(entries)}

    def get(self, name):
        return dict(self.entries[name], name=name, id=self.by_name[name], step=1)


class _FakeCard:
    """A card whose game has *entries* as its adjustments; records what the build writes."""
    writes = []

    def __init__(self, entries):
        self.table = _FakeTable(entries)

    def __call__(self, _path):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def adjustment_table(self):
        if not self.table.entries:
            raise ValueError("no game")
        return self.table, 1, '/game/spk'

    def write_adjustment_defaults(self, part, path, table, overrides, log=None, ranges=None):
        self.writes.append(dict(overrides))
        return len(overrides), None


@pytest.mark.parametrize('entries, wrote', [
    ({OI.HOME_TEAM_SETTING: {'default': 0, 'min': 0, 'max': 2}}, [{OI.HOME_TEAM_SETTING: 2}]),
    ({OI.HOME_TEAM_SETTING: {'default': 2, 'min': 0, 'max': 2}}, []),
    ({'AD_FREE_PLAY': {'default': 0, 'min': 0, 'max': 1}}, []),
    ({}, []),
])
def test_the_tick_turns_the_games_home_team_on_by_default(monkeypatch, entries, wrote):
    from pinball_decryptor.plugins.stern import explorer
    card = _FakeCard(entries)
    card.writes = []
    monkeypatch.setattr(explorer, 'CardImage', card)
    assert OI.home_team_default('out.raw') is bool(wrote)
    assert card.writes == wrote


def test_the_team_fits_the_games_home_team():
    assert OI.MAX_TEAM == 8 and 'up to 8' in OI.TEAM_HELP and 'see ' not in OI.TEAM_HELP.lower()


@pytest.mark.parametrize('block, game, codes, pick', [
    # D&D LE 1.11: date, then the codes, then the folder name
    (b'LE\0\0DECEMBER 14, 2023\0\0\0X9\0\0X8\0\0X7\0\0dungeons_and_dragons_le\0', 'dungeons_and_dragons_le',
     ['X9', 'X8', 'X7'], 'X8'),
    # newer builds: the build date between the codes and the name
    (b'\0GODZILLA LE\0T8\0\0Aug 25 2026\0godzilla_le\0', 'godzilla_le', ['T8'], 'T8'),
    (b'JOHN WICK LE\0\0\0\0W8\0\0W7\0\0W6\0\0W5\0\0Jun 29 2026\0john_wick_le\0', 'john_wick_le',
     ['W8', 'W7', 'W6', 'W5'], 'W6'),
    # codes up among the title names, and stray capital pairs before them
    (b'README.TXT\0\0AK\0\0BD\0\0BE\0\0L9\0\0L8\0\0Star Wars Home\0\0FEBRUARY 7, 2025\0\0\0\0star_wars_elg\0',
     'star_wars_elg', ['AK', 'BD', 'BE', 'L9', 'L8'], 'L8'),
    # "2024", "PRO" and "LE" end in two capitals or digits too, but no zero byte comes before them
    (b'BOND 60TH LE\0\0September 30, 2024\0\0BLACK KNIGHT PRO\0\0x\0', 'x', [], ''),
    (b'X9\0\0X8\0\0', 'not_there', [], ''),
    # no folder name after the block (Batman, Guardians): it ends at the build date instead
    (b'README.TXT\0\0I4\0\0I3\0\0I9\0\0BATMAN PRE\0\0JUL. 5, 2019\0\0\0\0ManAndDog\0', 'batman',
     ['I4', 'I3', 'I9'], 'I3'),
    (b'GUARDIANS PRO\0\0\0L7\0\0L6\0\0L5\0\0July 29, 2022\0\0\0guardians_pro\0', 'guardians',
     ['L7', 'L6', 'L5'], 'L6'),
])
def test_the_model_code_is_read_from_the_game(block, game, codes, pick):
    program = b'\x7fELF' + b'\x11' * 300 + block + b'\x22' * 40
    assert OI.model_codes(program, game) == codes
    assert OI.pick_model(codes) == pick


def test_the_settings_name_the_games_model_only_when_known():
    team = [{'name': 'Ann', 'initials': 'ANN'}]
    assert 'model' not in OI.cfg_text(team)
    assert OI.cfg_text(team, 'U2').splitlines()[1] == 'model U2'
    assert OI.card_model('no-such-card.raw') == OI.FALLBACK_MODEL == '0B'
