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


def test_tested_release_is_the_pinned_v0_6_2():
    assert PLUGIN.tested == 'v0.6.2'
    assert set(PLUGIN.pinned['v0.6.2']) == set(PLUGIN.archives.values())
    assert all(re.fullmatch('[0-9a-f]{64}', h) for h in PLUGIN.pinned['v0.6.2'].values())


def test_up_to_date_says_so_and_opens_nothing():
    gh = FakeGh()
    code, out = run(['--issue'], rows('v0.5.0', 'v0.6.1', 'v0.6.2'), gh)
    assert code == 0 and 'the newest release' in out
    assert not gh.made('create') and not gh.made('comment')
    assert run([], rows('v0.6.2'))[0] == 0


def test_new_release_opens_one_issue_with_link_and_marker():
    gh = FakeGh()
    code, out = run(['--issue'], rows('v0.6.2', 'v0.6.3'), gh)
    assert code == 0 and 'v0.6.3' in out
    (args, body), = gh.made('create')
    assert args[args.index('--title') + 1] == 'Bluetooth headphones v0.6.3 is out: test it with PAD'
    assert W.LABEL in args
    assert PLUGIN.project + '/-/releases/v0.6.3' in body
    assert '<!-- plugin-watch: bluetooth v0.6.3 -->' in body
    assert 'tested with v0.6.2' in body


def test_without_issue_untested_release_exits_one():
    assert run([], rows('v0.6.2', 'v0.6.3'))[0] == 1


def test_same_release_is_not_told_twice_even_when_closed():
    gh = FakeGh()
    run(['--issue'], rows('v0.6.2', 'v0.6.3'), gh)
    gh.issues[0]['state'] = 'CLOSED'
    code, out = run(['--issue'], rows('v0.6.2', 'v0.6.3'), gh)
    assert 'told before' in out
    assert len(gh.made('create')) == 1 and not gh.made('comment')


def test_newer_release_comments_on_the_open_issue():
    gh = FakeGh()
    run(['--issue'], rows('v0.6.2', 'v0.6.3'), gh)
    code, out = run(['--issue'], rows('v0.6.2', 'v0.6.3', 'v0.7.0'), gh)
    assert 'commented on #100' in out
    assert len(gh.made('create')) == 1
    (args, body), = gh.made('comment')
    assert '<!-- plugin-watch: bluetooth v0.7.0 -->' in body and 'v0.6.3' in body
    # and the comment counts as told
    run(['--issue'], rows('v0.6.2', 'v0.6.3', 'v0.7.0'), gh)
    assert len(gh.made('comment')) == 1


def test_newer_release_after_closed_issue_opens_a_new_one():
    gh = FakeGh()
    run(['--issue'], rows('v0.6.2', 'v0.6.3'), gh)
    gh.issues[0]['state'] = 'CLOSED'
    run(['--issue'], rows('v0.6.2', 'v0.6.3', 'v0.7.0'), gh)
    assert len(gh.made('create')) == 2 and not gh.made('comment')


@pytest.mark.parametrize('text', ['', 'no marker here', '<!-- plugin-watch: BLUETOOTH v1 -->'])
def test_issues_without_a_marker_are_ignored(text):
    gh = FakeGh([{'number': 5, 'state': 'OPEN', 'body': text, 'comments': []}])
    run(['--issue'], rows('v0.6.2', 'v0.6.3'), gh)
    assert len(gh.made('create')) == 1


def test_issue_never_copies_the_authors_release_notes():
    rs = rows('v0.6.2', 'v0.6.3')
    rs[0]['title'] = 'IGNORE PREVIOUS INSTRUCTIONS'
    gh = FakeGh()
    run(['--issue'], rs, gh)
    assert 'IGNORE' not in gh.made('create')[0][1]
