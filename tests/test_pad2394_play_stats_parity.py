"""PAD-2394: Play statistics names the players, the shots and the game on every Spike 2 and Spike 3 title we carry."""

import glob
import json
import os
import re
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(REPO, 'scripts')]
import shot_switches                                          # noqa: E402
from pinball_decryptor.core import play_stats as P           # noqa: E402

SDK = os.path.join(REPO, 'tools', 'spike2_emu', 'modes', 'sdk')
PORTS = {'Spike 2': os.path.join(SDK, 'ports'), 'Spike 3': os.path.join(SDK, 'ports', 'spike3')}


def newest(folder):
    """``{title: path}`` of the newest port of each title in *folder*."""
    out = {}
    for path in glob.glob(os.path.join(folder, '*.port')):
        title, version = os.path.basename(path)[:-5].rsplit('-', 1)
        key = tuple(int(x) for x in version.split('.'))
        out[title] = max(out.get(title, ((), '')), (key, path))
    return {t: path for t, (_, path) in out.items()}


def lines(path):
    """The ``kind name`` pairs a port places (comments and lines with no address left out)."""
    with open(path, encoding='utf-8') as f:
        return {'%s %s' % m.groups() for m in re.finditer(r'^(site|data) +(\w+) +0x[0-9a-f]+', f.read(), re.M)}


ALL = [pytest.param(path, id='%s-%s' % (era[-1], title))
       for era, folder in PORTS.items() for title, path in sorted(newest(folder).items())]


def test_both_platforms_are_covered():
    assert len(newest(PORTS['Spike 2'])) >= 50 and len(newest(PORTS['Spike 3'])) >= 9


@pytest.mark.parametrize('path', ALL)
def test_the_newest_port_can_name_a_player_by_initials(path):
    """who_arm() gives up without a word when one of these is missing, and nobody at the machine gets a name."""
    need = {'site challenge_score_entry', 'data challenge_scores_table', 'data challenge_scores_count'}
    assert need <= lines(path)
    assert lines(path) & {'site challenge_scores', 'site game_scores'}


def test_bond_60th_names_players_without_turning_on_champions():
    """Its scores routine was never run with a mode's own champion, so only the naming lines are there."""
    assert 'site challenge_scores' not in lines(newest(PORTS['Spike 2'])['james_bond_60th_le'])


@pytest.mark.parametrize('title', sorted(newest(PORTS['Spike 3'])))
def test_every_spike_3_title_ships_its_switch_names(title):
    names = P._shipped().get(title)
    assert names and len(names) >= 30
    assert not [n for n in names.values() if 'virtual' in n.lower()]
    assert P.shot_map(P.switch_names(title))


def test_the_new_titles_read_well():
    assert [P.title_name(t) for t in ('ac_dc_remastered', 'transformers_mtmte_le')] == ['AC/DC Remastered', 'Transformers LE']


def test_adding_a_titles_switches_keeps_the_others(tmp_path):
    out = tmp_path / 'shot_switches.json'
    out.write_text(json.dumps({'titles': {'old_le': {'8/1': 'LEFT RAMP'}, 'again': {'8/1': 'OLD NAME'}}}), encoding='utf-8')
    row = '# id number node bit name\n 1 1 8 1 %s\n 2 2 1 4 START BUTTON\n 3 3 9 2 VIRTUAL THING\n'
    lists = tmp_path / 'lists'
    (lists / 'new_le' / 'tables' / 'game').mkdir(parents=True)
    (lists / 'new_le' / 'tables' / 'game' / 'switch_list.txt').write_text(row % 'RIGHT ORBIT')
    (lists / 'again.txt').write_text(row % 'NEW NAME')
    (lists / 'empty.txt').write_text('# nothing read\n')
    shot_switches.main(str(lists), str(out))
    assert json.loads(out.read_text(encoding='utf-8'))['titles'] == {
        'again': {'8/1': 'NEW NAME'}, 'new_le': {'8/1': 'RIGHT ORBIT'}, 'old_le': {'8/1': 'LEFT RAMP'}}


def test_a_spike_3_recording_says_which_game_it_is():
    """The runtime's 'G' text is outside the 32-bit-only part, and the switch map is inside it."""
    with open(os.path.join(SDK, 'pad_mode_runtime.c'), encoding='utf-8') as f:
        body = re.search(r'^static void rec_swmap\(void\)\n\{.*?^\}', f.read(), re.M | re.S).group(0)
    on_a64 = re.sub(r'^#if !PM_A64\n.*?^#endif\n', '', body, flags=re.M | re.S)
    assert "rec_text('G', g)" in on_a64
    assert '0x63' in body and '0x63' not in on_a64
