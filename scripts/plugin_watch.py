"""PAD-2205: tell PAD's maintainers when a plugin's author publishes a release the app has not been tested with.

A plugin (core/card_plugins.py) names the release this version of the app was tested with (``Plugin.tested``).
Its author keeps publishing new ones, and David wants each tested as it comes out. This reads every plugin's
published releases and lists the ones newer than the tested one.

    python scripts/plugin_watch.py           # print what is new; exit 1 when a plugin has an untested release
    python scripts/plugin_watch.py --issue   # and open a GitHub issue for it (the plugin-watch workflow, daily)

With ``--issue`` each new release is told once: a plugin with no open watch issue gets a new one, an open one gets
a comment naming the newer release, and a release already told (in an open or a closed issue, or a comment) is
left alone. PAD Triage turns the issue into a ticket, and the ticket's reply closes it when the tested release
ships. Only the release's version, date and address go into the issue, never its author's own text.
"""
import argparse
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from pinball_decryptor.core import bluetooth_card  # noqa: E402,F401  (registers the plugin)
from pinball_decryptor.core import card_plugins as P  # noqa: E402

LABEL = 'plugin-release'
LABEL_COLOR = '5319e7'
LABEL_TEXT = 'A plugin author published a release PAD has not been tested with'
MARK = re.compile(r'<!-- plugin-watch: ([a-z0-9_-]+) (v[0-9.]+) -->')


def untested(plugin, rows):
    """The releases in *rows* (:func:`card_plugins.releases`' answer) newer than the tested one, newest first."""
    floor = P.tag_key(plugin.tested)
    return [r for r in rows if P.tag_key(r['tag']) > floor and not r.get('tested')]


def mark(plugin, tag):
    return '<!-- plugin-watch: %s %s -->' % (plugin.key, tag)


def release_url(plugin, tag):
    return '%s/-/releases/%s' % (plugin.project, tag)


def _lines(plugin, new):
    return ''.join('- [%s](%s)%s\n' % (r['tag'], release_url(plugin, r['tag']),
                                       ', published %s' % r['date'] if r.get('date') else '') for r in new)


def issue_title(plugin, new):
    return '%s %s is out: test it with PAD' % (plugin.name, new[0]['tag'])


def issue_body(plugin, new):
    return ('%s has published a release of [%s](%s) that this app has not been tested with. PAD is tested with '
            '%s.\n\n%s\nTest the newest one with the app, then pin its archive hashes and make it the tested '
            'release (`tested` and `pinned` in `pinball_decryptor/core/bluetooth_card.py`). The last run of that '
            'is under `docs/validation/` (the newest `*-bluetooth-*` folder).\n\n%s\n'
            % (plugin.author, plugin.project.rsplit('/', 1)[-1], plugin.project, plugin.tested,
               _lines(plugin, new), mark(plugin, new[0]['tag'])))


def comment_body(plugin, new):
    return ('%s is out as well:\n\n%s\nTest that one instead: it is the newest.\n\n%s\n'
            % (new[0]['tag'], _lines(plugin, new), mark(plugin, new[0]['tag'])))


def told(issues):
    """``{(plugin key, tag)}`` every watch issue and comment has named, and ``{plugin key: open issue number}``."""
    seen, open_ = set(), {}
    for it in issues:
        texts = [it.get('body') or ''] + [c.get('body') or '' for c in it.get('comments') or []]
        keys = set()
        for text in texts:
            for key, tag in MARK.findall(text):
                seen.add((key, tag))
                keys.add(key)
        if (it.get('state') or '').upper() == 'OPEN':
            for key in keys:
                open_.setdefault(key, int(it['number']))
    return seen, open_


def gh_runner(repo):
    def gh(args, stdin=None):
        cmd = ['gh'] + args + (['-R', repo] if repo else [])
        return subprocess.run(cmd, input=stdin, capture_output=True, text=True, check=True).stdout
    return gh


def tell(plugin, new, gh):
    """Open or comment on the plugin's watch issue for *new*, unless its newest release was told already.
    Returns what was done: ``'told before'``, ``'commented on #n'`` or ``'opened'``."""
    issues = json.loads(gh(['issue', 'list', '--label', LABEL, '--state', 'all', '--limit', '200',
                            '--json', 'number,state,body,comments']) or '[]')
    seen, open_ = told(issues)
    if (plugin.key, new[0]['tag']) in seen:
        return 'told before'
    if plugin.key in open_:
        n = open_[plugin.key]
        gh(['issue', 'comment', str(n), '--body-file', '-'], stdin=comment_body(plugin, new))
        return 'commented on #%d' % n
    gh(['issue', 'create', '--title', issue_title(plugin, new), '--label', LABEL, '--body-file', '-'],
       stdin=issue_body(plugin, new))
    return 'opened'


def main(argv=None, releases=P.releases, gh=None, out=sys.stdout):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--issue', action='store_true', help='open (or comment on) a GitHub issue for each new release')
    ap.add_argument('--repo', default=os.environ.get('GITHUB_REPOSITORY', ''), help='owner/name for gh')
    a = ap.parse_args(argv)
    if a.issue and gh is None:
        gh = gh_runner(a.repo)
        gh(['label', 'create', LABEL, '--force', '--color', LABEL_COLOR, '--description', LABEL_TEXT])
    found = False
    for plugin in P.PLUGINS.values():
        new = untested(plugin, releases(plugin))
        if not new:
            print('%s: tested with %s, the newest release' % (plugin.name, plugin.tested), file=out)
            continue
        found = True
        print('%s: tested with %s; not tested yet: %s' % (plugin.name, plugin.tested,
                                                           ', '.join(r['tag'] for r in new)), file=out)
        if a.issue:
            print('  issue: %s' % tell(plugin, new, gh), file=out)
    return 0 if a.issue or not found else 1


if __name__ == '__main__':
    sys.exit(main())
