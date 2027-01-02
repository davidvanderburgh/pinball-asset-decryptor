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


def test_on_puts_the_agent_and_team_on_the_card_and_off_takes_them_away(tmp_path, monkeypatch):
    image = _card(tmp_path)
    out = tmp_path / 'out.raw'
    out.write_bytes(image.read_bytes())
    assert OI.inspect_image(str(image))['enabled'] is False
    team = OI.clean_team([{'name': 'David', 'initials': 'DAV'}])
    ach = '{"achievement_descriptors":[{"property":"dnd_x"},{"property":"dnd_y"}]}'
    monkeypatch.setattr(OI, 'card_game', lambda path, *a: {'model': OI.FALLBACK_MODEL, 'title': 'DED',
                                                          'achievements': ach, 'properties': 'dnd_x 1\ndnd_y 12\n'})
    marks = []
    monkeypatch.setattr(OI, 'mark_achievements', lambda out, want, *a: marks.append(want))
    text = OI.apply_to_build(str(image), str(out), {'on': True, 'team': team})
    assert text == OI.note({'on': True, 'team': team}) and '1 Home Team player)' in text
    info, script, agent = _root(str(out))
    assert info['enabled'] and info['cfg'] == OI.cfg_text(team, OI.FALLBACK_MODEL, 'DED') and script == OI.monitor_text(STOCK, True)
    assert hashlib.sha256(agent).hexdigest() == OI.AGENT_SHA256 and info['ach'] == ach
    assert info['props'] == 'dnd_x 1\ndnd_y 12\n' and info['icons']
    assert marks == [{'dnd_x': True, 'dnd_y': True}]                              # every listed counter marked
    assert _root(str(image))[1] == STOCK                                          # the original is never written
    OI.apply_to_build(str(image), str(out), {'on': False, 'team': team})
    info, script, agent = _root(str(out))
    assert not info['enabled'] and not info['file'] and not info['ach'] and script == STOCK and not agent
    assert not info['icons'] and marks[1:] == [{'dnd_x': True, 'dnd_y': False}]   # back as the game ships them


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


def _program(rows, base=0x10000):
    """A tiny ARM ELF holding a property table: an "invalid" row, then *rows* of (name, flags)."""
    import struct
    names = b"xinvalid\0" + b"".join(n.encode() + b"\0" for n, _f in rows)
    head = 0x34 + 32
    strings = head
    table = (strings + len(names) + 3) & ~3
    addr, offs = {}, strings + 1
    addr["invalid"] = base + offs
    offs += 8
    for n, _f in rows:
        addr[n] = base + offs
        offs += len(n) + 1
    body = struct.pack("<4I", addr["invalid"], 0, 0, 0) + b"".join(struct.pack("<4I", addr[n], f, 0, 0) for n, f in rows)
    size = table + len(body) + 16
    elf = bytearray(size)
    elf[:5] = b"\x7fELF\x01"
    struct.pack_into("<I", elf, 0x1c, 0x34)
    struct.pack_into("<H", elf, 0x2c, 1)
    struct.pack_into("<8I", elf, 0x34, 1, 0, base, base, size, size, 5, 0x1000)
    elf[strings:strings + len(names)] = names
    elf[table:table + len(body)] = body
    return bytes(elf)


def test_each_achievement_counter_gets_four_steps():
    prog = _program([('dnd_lifetime_treasure_chest', 0x99), ('dnd_gold', 0xc), ('dnd_lifetime_kill_mimics', 0x99)])
    assert OI.property_table(prog) == [('dnd_lifetime_treasure_chest', 0x99), ('dnd_gold', 0xc),
                                       ('dnd_lifetime_kill_mimics', 0x99)]
    items = OI.achievement_list(prog)
    assert [i['achievement_title'] for i in items[:4]] == ['Treasure Chest 1', 'Treasure Chest 10',
                                                          'Treasure Chest 100', 'Treasure Chest 1000']
    assert {i['property'] for i in items} == {'dnd_lifetime_treasure_chest', 'dnd_lifetime_kill_mimics'}
    assert [i['code'] for i in items] == [str(n) for n in range(1, 9)] and items[7]['progress_max'] == 1000
    assert items[0]['key'] == 'PAD_DND_LIFETIME_TREASURE_CHEST_1' and items[0]['objective'] == ''


def test_a_game_marking_no_counters_gets_its_plain_ones():
    prog = _program([('wick_points', 0x400c), ('enemies', 0x400c), ('speed_run_ms', 0xc), ('prev_level', 0xc)])
    assert {i['property'] for i in OI.achievement_list(prog)} == {'wick_points', 'enemies'}
    assert OI.achievements_json(b'not a program') == ''


def _program64(rows, base=0x400000):
    """A tiny position-independent aarch64 ELF laid out as Pokemon's is: 24-byte table rows {name, flags, 0}
    whose name slots are filled at load, from a relocation list {where, R_AARCH64_RELATIVE, name}."""
    import struct
    names = b"xinvalid\0" + b"".join(n.encode() + b"\0" for n, _f in rows)
    strings = 0x40 + 56
    addr, offs = {"invalid": base + strings + 1}, strings + 9
    for n, _f in rows:
        addr[n] = base + offs
        offs += len(n) + 1
    table = (strings + len(names) + 7) & ~7
    every = [("invalid", 0)] + list(rows)
    data = b"".join(struct.pack("<QHHIQ", 0, f, 0, 0, 0) for _n, f in every)
    rela = table + len(data)
    relocs = b"".join(struct.pack("<3Q", base + table + 24 * i, 0x403, addr[n]) for i, (n, _f) in enumerate(every))
    size = rela + len(relocs) + 24
    elf = bytearray(size)
    elf[:5] = b"\x7fELF\x02"
    struct.pack_into("<Q", elf, 0x20, 0x40)
    struct.pack_into("<H", elf, 0x38, 1)
    struct.pack_into("<IIQQQQQQ", elf, 0x40, 1, 5, 0, base, base, size, size, 0x1000)
    elf[strings:strings + len(names)] = names
    elf[table:table + len(data)] = data
    elf[rela:rela + len(relocs)] = relocs
    return bytes(elf)


# Pokemon LE 0.87's own flags: only the 0x01 rows award during play, the rest when the player logs in
POK_ROWS = [('pok_pk_0001', 0x17c), ('pok_pk_pokemon_scanned', 0xfd), ('pok_pk_0004', 0x17c),
            ('pok_pk_berries_collected', 0x40fc)]


def test_a_spike3_program_gives_its_counters_and_a_pokedex():
    prog = _program64(POK_ROWS)
    assert OI.property_table(prog) == POK_ROWS
    titles = [i['achievement_title'] for i in OI.achievement_list(prog)]
    assert titles == ['Pokemon Scanned 1', 'Pokemon Scanned 10', 'Pokemon Scanned 100', 'Pokemon Scanned 1000',
                      'No. 0001 found', 'No. 0004 found', 'Berries Collected 1', 'Berries Collected 10',
                      'Berries Collected 100', 'Berries Collected 1000']
    assert [i['property'] for i in OI.achievement_list(prog)][6] == 'pok_pk_berries_collected'


def test_the_property_table_goes_to_the_agent_with_its_flags():
    assert OI.properties_text(_program64(POK_ROWS)) == (
        'pok_pk_0001 380\npok_pk_pokemon_scanned 253\npok_pk_0004 380\npok_pk_berries_collected 16636\n')
    assert OI.properties_text(b'not a program') == ''


# ---------- Spike 3 (Pokemon LE 0.87): the same agent link, a 64-bit agent, the LUKS system partition ----------
# /etc/init.d/conagent_monitor as Pokemon LE 0.87 ships it: it loops over $CONAGENT, set in /etc/init.d/shared
S3_STOCK = ('#!/bin/sh\n\nsource /etc/init.d/shared\n\nif [ -x $CONAGENT ]; then\n\twhile [ true ] ;\n\tdo\n'
            '\t\t# start conagent\n\t\techo "starting ${CONAGENT}..."\n\t\t$CONAGENT\n\n'
            '\t\t# conagent exited, wait 1 second and restart\n\t\tsleep 1\n\tdone\nfi\n')


def test_the_spike3_start_up_script_points_conagent_at_padagent():
    on = OI.monitor_text(S3_STOCK, True)
    assert '\tCONAGENT=%s\n' % OI.BIN in on and on.index(OI.HOOK_BEGIN) < on.index('if [ -x $CONAGENT ]')
    assert on.index('source /etc/init.d/shared') < on.index(OI.HOOK_BEGIN)       # after Stern's own setting
    assert OI.monitor_text(on, True) == on and OI.monitor_text(on, False) == S3_STOCK


def test_the_bundled_64_bit_agent_is_the_one_committed():
    data = OI.agent_bytes(OI.SPIKE3)
    assert data[:5] == b'\x7fELF\x02' and data[18] == 0xB7                      # ELF64, aarch64
    assert hashlib.sha256(data).hexdigest() == OI.AGENT64_SHA256 != OI.AGENT_SHA256


class _Vol:
    """The unlocked volume the Spike 3 card code hands out, here a plain file."""
    def __init__(self, path):
        self.f, self.size = open(path, 'rb'), path.stat().st_size

    def __getattr__(self, name):
        return getattr(self.f, name)


def test_a_spike3_card_gets_the_64_bit_agent_through_its_own_key(tmp_path, monkeypatch):
    import contextlib
    from pinball_decryptor.core import ssh_spike3 as S3
    from pinball_decryptor.plugins.stern import spike3_settings
    image = build(tmp_path, extra={'etc/init.d/conagent_monitor': S3_STOCK.encode(),
                                   'etc/issue': b'Welcome to Stern Pinball Spike 3\n'})
    root = tmp_path / 'rootfs.img'
    root.write_bytes(image.read_bytes()[1 << 20:25 << 20])                       # the decrypted system partition
    raw = bytearray(image.read_bytes())
    raw[1 << 20:(1 << 20) + 6] = b'LUKS\xba\xbe'                                  # a Spike 3 card is LUKS there
    image.write_bytes(bytes(raw))
    out = tmp_path / 'out.raw'
    out.write_bytes(bytes(raw))

    @contextlib.contextmanager
    def open_rootfs(path, writable=False, key_source=None):
        if key_source != 'OWNER':
            raise ExtrasError('It needs your key before configuring SSH on this card.')
        v = _Vol(root)
        try:
            yield v
        finally:
            v.f.close()

    def rewrite(output, prepare, keys, cancel=None, what='', stop=None):
        assert output == str(out) and keys == 'OWNER' and what == 'Offline Insider'
        work = tmp_path / 'work'
        work.mkdir(exist_ok=True)
        prepare(root, work)
    monkeypatch.setattr(S3, 'open_rootfs', open_rootfs)
    monkeypatch.setattr(S3, 'rewrite_rootfs', rewrite)
    monkeypatch.setattr(S3, 'key_for', lambda path, key_source=None: key_source)
    ach = '{"achievement_descriptors":[{"property":"pok_a"}]}'
    monkeypatch.setattr(OI, 'card_game', lambda path, platform, keys, stock: (
        {'model': 'AJ', 'title': 'POK', 'achievements': ach, 'properties': 'pok_a 12\n'}
        if platform == OI.SPIKE3 and keys == 'OWNER' else {}))
    marked = []
    monkeypatch.setattr(spike3_settings, 'mark_achievements', lambda card, want, log=None, key_source=None:
                        marked.append((card, want, key_source)) or {})
    baked = []
    monkeypatch.setattr(spike3_settings, 'bake', lambda card, vals, log=None, key_source=None:
                        baked.append((card, vals, key_source)) or 1)
    assert OI.inspect_image(str(image))['reason'] == OI.NO_KEY                  # no key: said before any build
    team = OI.clean_team([{'name': 'David', 'initials': 'DAV'}])
    text = OI.apply_to_build(str(image), str(out), {'on': True, 'team': team}, key_source='OWNER')
    assert '1 Home Team player)' in text
    info = OI.inspect_image(str(out), key_source='OWNER')
    assert info['platform'] == OI.SPIKE3 and info['enabled'] and info['cfg'] == OI.cfg_text(team, 'AJ', 'POK')
    with open(root, 'rb') as f:
        r = Ext4Reader(f, 0, root.stat().st_size)
        assert hashlib.sha256(OI._read(r, OI.BIN, 4 << 20)).hexdigest() == OI.AGENT64_SHA256
        assert OI._read(r, OI.MONITOR).decode() == OI.monitor_text(S3_STOCK, True)
    assert baked == [(str(out), {OI.HOME_TEAM_SETTING: OI.HOME_TEAM_ON}, 'OWNER')]
    assert marked == [(str(out), {'pok_a': True}, 'OWNER')]
    OI.apply_to_build(str(image), str(out), {'on': False, 'team': team}, key_source='OWNER')
    assert marked[1:] == [(str(out), {'pok_a': False}, 'OWNER')]                  # as the game ships it
    info = OI.inspect_image(str(out), key_source='OWNER')
    assert not info['enabled'] and not info['file'] and not info['hooked']
    with open(root, 'rb') as f:
        assert OI._read(Ext4Reader(f, 0, root.stat().st_size), OI.MONITOR).decode() == S3_STOCK


def test_a_spike3_build_puts_offline_insider_on_with_the_owners_key(tmp_path, monkeypatch):
    from pinball_decryptor.core import bluetooth_card
    from pinball_decryptor.core import ssh_card as SC
    from pinball_decryptor.plugins.stern import spike3, spike3_write as W
    source = tmp_path / 'source.raw'
    source.write_bytes(b'original')
    out = tmp_path / 'out.raw'
    project = tmp_path / 'project'
    project.mkdir()
    events = []
    monkeypatch.setattr(spike3, 'is_spike3_card', lambda path: True)
    for name in ('validate_request', 'validate_output', 'say_who_gets_in'):
        monkeypatch.setattr(SC, name, lambda *a, **k: None)
    monkeypatch.setattr(SC, 'note_build', lambda *a: events.append('noted'))
    monkeypatch.setattr(bluetooth_card, 'validate_request', lambda *a, **k: None)
    monkeypatch.setattr(OI, 'validate_request', lambda original, assets, key_source=None: {'on': True, 'team': []})

    def write(*a, **kw):
        assert kw.get('allow_empty') is True                         # Offline Insider alone is a card to write
        events.append('engine')
        out.write_bytes(b'copied')
        return (0, 0, 0, 0)
    monkeypatch.setattr(W, 'write_card', write)
    monkeypatch.setattr(OI, 'apply_to_build', lambda original, output, config, log=None, cancel=None,
                        key_source=None: events.append(('insider', key_source)) or 'Offline Insider: on.')
    pipe = W.Spike3WritePipeline(str(source), str(project), str(out), lambda *a: None, lambda *a: None,
                                 lambda *a: None, lambda ok, msg: events.append((ok, msg)), key_source='KEYS')
    pipe.run()
    assert events[:3] == ['engine', ('insider', 'KEYS'), 'noted']
    ok, msg = events[-1]
    assert ok is True and msg.startswith('Wrote Offline Insider to ') and msg.endswith('Offline Insider: on.')


def _model_check(codes, base=0x10000, runtime=0):
    """A tiny ARM ELF whose code compares the status's model code with *codes*, each behind a pointer, the way
    the games do (movw/movt r3; ldr r1, [r3]; cmp r1, #0; beq; mov r0, r4; mov r2, #4; bl strncmp), with
    *runtime* more pointers left in bss (filled in only at run time)."""
    import struct
    n = len(codes) + runtime
    strings = 0x34 + 32
    ptrs = strings + 4 * len(codes)
    code = ptrs + 4 * len(codes)
    insns = [0xE92D4038]                                          # push {r3, r4, r5, lr}
    for i in range(n):
        a = base + ptrs + 4 * i if i < len(codes) else base + 0x100000 + 4 * i
        insns += [0xE3003000 | (a & 0xF000) << 4 | (a & 0xFFF),  # movw r3
                  0xE3403000 | (a >> 16 & 0xF000) << 4 | (a >> 16 & 0xFFF),   # movt r3
                  0xE5931000, 0xE3510000, 0x0A000000, 0xE1A00004, 0xE3A02004, 0xEB000000, 0xE3500000]
    insns.append(0xE8BD8038)                                      # pop {r3, r4, r5, pc}
    size = code + 4 * len(insns)
    elf = bytearray(size)
    elf[:5] = b"\x7fELF\x01"
    struct.pack_into("<I", elf, 0x1c, 0x34)
    struct.pack_into("<H", elf, 0x2c, 1)
    struct.pack_into("<8I", elf, 0x34, 1, 0, base, base, size, size, 5, 0x1000)
    for i, c in enumerate(codes):
        elf[strings + 4 * i:strings + 4 * i + 4] = c.encode() + b"\0\0"
        struct.pack_into("<I", elf, ptrs + 4 * i, base + strings + 4 * i)
    struct.pack_into("<%dI" % len(insns), elf, code, *insns)
    return bytes(elf)


def test_the_codes_the_games_status_check_takes_are_read_from_its_code():
    # PAD-2187: Godzilla Pro takes T5 05 08 only; LE also has codes filled in at run time, which are left out
    assert OI.accepted_models(_model_check(['T5', '05', '08'])) == ['T5', '05', '08']
    assert OI.accepted_models(_model_check(['T6', '0B'], runtime=2)) == ['T6', '0B']
    assert OI.accepted_models(_model_check(['T5'])) == []          # one compare is not a list
    assert OI.accepted_models(b'\x7fELF\x02' + b'\0' * 100) == []  # 64-bit (Spike 3): not read
    assert OI.accepted_models(b'not a program') == []


@pytest.mark.parametrize('title, accepted, pick', [
    (['T8'], ['T5', '05', '08'], 'T5'),                 # Godzilla Pro: its title block's T8 is turned away
    (['T8'], ['T6', '0B', '06', '0A', 'T7', 'T8', '09'], 'T8'),   # Godzilla LE takes it
    (['X9', 'X8', 'X7'], [], 'X8'),                     # not found: the title block's pick, as before
    (['X9', 'X8', 'X7'], ['X8', '0B'], 'X8'),
    (['W8'], ['0B', '06'], '0B'),                       # no shared letter: the first one taken
    ([], ['0B'], '0B'),
    ([], [], ''),
])
def test_the_reported_code_is_one_the_game_takes(title, accepted, pick):
    assert OI.choose_model(title, accepted) == pick


@pytest.mark.parametrize('runner', ['tools/spike3_emu/s3run.sh', 'tools/spike2_emu/run_game.sh'])
def test_the_emulator_starts_the_cards_agent(runner):
    # The emulator never runs the card's init scripts, so it starts padagent itself, and only for a card whose
    # conagent_monitor carries the Offline Insider hook (PokeyCat: no Home Team on the emulator).
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / runner).read_text(encoding='utf-8')
    assert OI.HOOK_BEGIN.startswith('# PAD-2091 Offline Insider')
    assert '"# PAD-2091 Offline Insider"' in src and 'conagent_monitor' in src
    assert 'padagent -c ' in src and '/usr/local/padinsider' in src


def test_players_get_an_avatar_link_that_fails_at_once():
    # An empty avatar_url leaves Pokemon showing a loading spinner for each Home Team player
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / 'tools/spike2_emu/insider/padagent.c').read_text(encoding='utf-8')
    assert '"avatar_url\\":\\"\\"' not in src and '#define NO_AVATAR_URL "http://127.0.0.1:9/' in src
    assert OI.agent_bytes(OI.SPIKE3).find(b'http://127.0.0.1:9/pad-no-avatar.png') >= 0
    assert OI.agent_bytes(OI.SPIKE2).find(b'http://127.0.0.1:9/pad-no-avatar.png') >= 0


def _rows_program(names, objectives=()):
    """A 32-bit ELF with one segment: a property table of *names* ``{name: flags}`` and *objectives* strings."""
    import struct
    base, head = 0x10000, 0x34 + 32
    blob, at = bytearray(b'\0' * head), {}
    for n in ['invalid', *names]:
        at[n] = base + len(blob)
        blob += n.encode() + b'\0'
    for o in objectives:
        blob += b'\0' + o.encode() + b'\0'
    blob += b'\0' * (-len(blob) % 4)
    for n, flags in {'invalid': 0, **names}.items():
        blob += struct.pack('<4I', at[n], flags, 0, 0)
    blob += b'\0' * 64
    blob[:5] = b'\x7fELF\x01'
    struct.pack_into('<I', blob, 0x1c, 0x34)
    struct.pack_into('<H', blob, 0x2c, 1)
    struct.pack_into('<5I', blob, 0x34, 1, 0, base, base, len(blob))
    return bytes(blob)


def test_every_listed_counter_is_marked_so_its_award_comes_in_the_game_and_unmarked_again():
    """PAD-2839: Pokemon's awards all came at the next login: a game checks only the counters marked (flag 1)."""
    raw = _rows_program({'ven_hits': 12, 'ven_ramps': 12, 'ven_best_ms': 4})
    ach, props = OI.achievements_json(raw), OI.properties_text(raw)
    new = OI.flagged_program(raw, OI.achievement_marks(ach, props, True))
    assert OI.property_table(new) == [('ven_hits', 13), ('ven_ramps', 13), ('ven_best_ms', 4)]   # only the listed
    # a second build on the marked card keeps the same list, in the same order, and knows the stock marks
    stock = OI.stock_flags(props)
    assert OI.achievements_json(new, stock=stock) == ach and OI.properties_text(new, stock=stock) == props
    assert OI.flagged_program(new, OI.achievement_marks(ach, props, False)) == raw
    assert OI.achievement_marks('not json', props, True) == {}


def test_the_rows_a_modes_card_adds_are_marked_in_place():
    text = 'props 0x1 0x2 266\nprop pok_pk_0002 380\nprop pok_pk_0003 12\nslot 2 266\n'
    want = {'pok_pk_0002': True}
    new = OI.flagged_dex(text, want)
    assert new == text.replace('0002 380', '0002 381')
    assert OI.flagged_dex(new, {'pok_pk_0002': False}) == text


def test_the_title_code_comes_from_the_games_own_objectives():
    p = _rows_program({'ven_hits': 12}, ['OB_VEN_A', 'OB_VEN_B', 'OB_SYS_EXTRA_BALL', 'OB_SYS_X', 'OB_SYS_Y'])
    assert OI.title_code(p) == 'VEN'
    assert OI.title_code(_rows_program({'x_hits': 1}, ['OB_AAA_A', 'OB_BBB_B'])) == ''         # unsure: not guessed
    assert OI.title_code(_rows_program({'x_hits': 1}, ['OB_SYS_A'])) == ''
    # Rush names its objectives after the game, not its code: the framework's own block of text comes first
    assert OI.title_code(_rows_program({'x_hits': 1}, ['OB_RUSH_A', 'OB_RUSH_B', 'SYS\0\0\0RSH\0AD_INVALID'])) == 'RSH'
    assert 'title VEN' in OI.cfg_text([], 'U2', 'VEN').splitlines() and 'title' not in OI.cfg_text([], 'U2')


def test_each_achievement_names_a_picture_that_ships_with_the_app():
    import io
    from PIL import Image
    items = OI.achievement_list(_rows_program({'ven_hits': 12}))
    assert [i['icon']['file_name'] for i in items] == list(OI.ICONS)
    for i in items:
        data = OI.icon_bytes(i['icon']['file_name'])
        assert i['icon']['file_checksum'] == hashlib.sha256(data).hexdigest()
        assert i['icon']['icon_url'] == OI.ICON_URL + i['icon']['file_name']
        assert Image.open(io.BytesIO(data)).size == (256, 256)
    for platform in (OI.SPIKE2, OI.SPIKE3):
        assert OI.ICON_URL.encode() in OI.agent_bytes(platform)                   # padagent knows them by the same


def test_a_huge_list_still_fits_in_one_message_to_the_game():
    import json
    raw = _rows_program({'pok_pk_scanned': 12})
    few = json.loads(OI.achievements_json(raw))['achievement_descriptors']
    for count, all_kept in ((650, True), (1500, False)):
        added = [('pok_pk_%04d' % n, 380) for n in range(1, count + 1)]
        text = OI.achievements_json(raw, added)
        items = json.loads(text)['achievement_descriptors']
        assert OI.MAX_LIST - 1000 < len(text) <= OI.MAX_LIST
        assert items[:len(few)] == few and [i['code'] for i in items] == [str(n + 1) for n in range(len(items))]
        assert (len(items) == count + len(few)) is all_kept and not items[-1]['icon']['file_name']
