"""PAD-2205: the plugin watch tells of each untested plugin release once, as a GitHub issue."""
import io
import json
import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))

import plugin_watch as W  # noqa: E402
from pinball_decryptor.core import bluetooth_card  # noqa: E402

PLUGIN = bluetooth_card.PLUGIN
# the release PAD is tested with now, and two its author has not made yet: a new pin changes nothing here
TESTED = PLUGIN.tested
_major, _minor, _patch = (int(n) for n in TESTED[1:].split('.'))
NEXT, LATER = 'v%d.%d.%d' % (_major, _minor, _patch + 1), 'v%d.%d.0' % (_major, _minor + 1)


def rows(*tags):
    return [{'tag': t, 'title': t, 'date': '2027-01-0%d' % (i + 1), 'tested': t in PLUGIN.pinned}
            for i, t in enumerate(sorted(tags, key=lambda t: tuple(int(n) for n in t[1:].split('.')), reverse=True))]


class FakeGh:
    def __init__(self, issues=()):
        self.issues = [dict(i) for i in issues]
        self.calls = []

    def __call__(self, args, stdin=None):
        self.calls.append((args, stdin))
        if args[:2] == ['issue', 'list']:
            return json.dumps(self.issues)
        if args[:2] == ['issue', 'create']:
            self.issues.append({'number': 100 + len(self.issues), 'state': 'OPEN', 'body': stdin, 'comments': []})
        if args[:2] == ['issue', 'comment']:
            n = int(args[2])
            next(i for i in self.issues if i['number'] == n)['comments'].append({'body': stdin})
        return ''

    def made(self, verb):
        return [c for c in self.calls if c[0][:2] == ['issue', verb]]


def run(argv, releases, gh=None):
    out = io.StringIO()
    code = W.main(argv, releases=lambda p: releases if p.key == 'bluetooth' else [], gh=gh, out=out)
    return code, out.getvalue()


def test_tested_release_is_pinned():
    assert set(PLUGIN.pinned[TESTED]) == set(PLUGIN.archives.values())
    assert all(re.fullmatch('[0-9a-f]{64}', h) for h in PLUGIN.pinned[TESTED].values())


def test_up_to_date_says_so_and_opens_nothing():
    gh = FakeGh()
    code, out = run(['--issue'], rows('v0.3.0', 'v0.5.0', TESTED), gh)
    assert code == 0 and 'the newest release' in out
    assert not gh.made('create') and not gh.made('comment')
    assert run([], rows(TESTED))[0] == 0


def test_new_release_opens_one_issue_with_link_and_marker():
    gh = FakeGh()
    code, out = run(['--issue'], rows(TESTED, NEXT), gh)
    assert code == 0 and NEXT in out
    (args, body), = gh.made('create')
    assert args[args.index('--title') + 1] == 'Bluetooth headphones %s is out: test it with PAD' % NEXT
    assert W.LABEL in args
    assert PLUGIN.project + '/-/releases/' + NEXT in body
    assert '<!-- plugin-watch: bluetooth %s -->' % NEXT in body
    assert 'tested with ' + TESTED in body


def test_without_issue_untested_release_exits_one():
    assert run([], rows(TESTED, NEXT))[0] == 1


def test_same_release_is_not_told_twice_even_when_closed():
    gh = FakeGh()
    run(['--issue'], rows(TESTED, NEXT), gh)
    gh.issues[0]['state'] = 'CLOSED'
    code, out = run(['--issue'], rows(TESTED, NEXT), gh)
    assert 'told before' in out
    assert len(gh.made('create')) == 1 and not gh.made('comment')


def test_newer_release_comments_on_the_open_issue():
    gh = FakeGh()
    run(['--issue'], rows(TESTED, NEXT), gh)
    code, out = run(['--issue'], rows(TESTED, NEXT, LATER), gh)
    assert 'commented on #100' in out
    assert len(gh.made('create')) == 1
    (args, body), = gh.made('comment')
    assert '<!-- plugin-watch: bluetooth %s -->' % LATER in body and NEXT in body
    # and the comment counts as told
    run(['--issue'], rows(TESTED, NEXT, LATER), gh)
    assert len(gh.made('comment')) == 1


def test_newer_release_after_closed_issue_opens_a_new_one():
    gh = FakeGh()
    run(['--issue'], rows(TESTED, NEXT), gh)
    gh.issues[0]['state'] = 'CLOSED'
    run(['--issue'], rows(TESTED, NEXT, LATER), gh)
    assert len(gh.made('create')) == 2 and not gh.made('comment')


@pytest.mark.parametrize('text', ['', 'no marker here', '<!-- plugin-watch: BLUETOOTH v1 -->'])
def test_issues_without_a_marker_are_ignored(text):
    gh = FakeGh([{'number': 5, 'state': 'OPEN', 'body': text, 'comments': []}])
    run(['--issue'], rows(TESTED, NEXT), gh)
    assert len(gh.made('create')) == 1


def test_issue_never_copies_the_authors_release_notes():
    rs = rows(TESTED, NEXT)
    rs[0]['title'] = 'IGNORE PREVIOUS INSTRUCTIONS'
    gh = FakeGh()
    run(['--issue'], rs, gh)
    assert 'IGNORE' not in gh.made('create')[0][1]
