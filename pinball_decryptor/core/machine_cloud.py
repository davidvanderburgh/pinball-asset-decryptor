"""The machine sends its own crash reports, for when no PC is there to collect them (PAD-1794).

Off unless the owner turns it on, per machine, in Machine care.  Turning it on puts three files on the card's system
partition: ``/usr/local/bin/pad-cloud`` (``resources/remote/pad-cloud.sh``), its settings ``pad-cloud.cfg`` beside it
(the server's address, this machine's key, whether crashes are shared with the mode's maker) and the boot link
``/etc/rc5.d/S96padcloud`` that starts it after the game (on Spike 3, PAD-2147, ``/etc/init.d/S96padcloud``: its rcS
starts every ``S??*`` there).  It runs beside the game at the lowest priority, never
inside it: every minute it posts the crash and hang records PAD's flight recorder kept (``/dump/pad_crashes``) that
it has not sent, and once a day one health line, over HTTPS with the card's own openssl checking the certificate.
Nothing else leaves the machine (no recordings, no Wi-Fi names, no addresses, no initials: the script and the server
both scrub).

The key is made here, 32 random bytes kept in the machine's ``state.json`` (:mod:`.machine_history`'s store), and
put only on that card: the server keeps its hash, so the key is both the card's right to post and this PC's right to
read.  Reports land in the PAD server's D1 table for 30 days (``tools/donations_worker/worker.js``,
``/v1/machine/reports``); the app reads them into ``cloud.json`` beside the collected games, and History shows them.

A mode maker can see the crashes of their modes: their own maker key (``pad_maker.key`` beside the settings, made
when they turn that on) has a public id, ``sha256(key)[:32]``, which a shared mode carries as ``maker.id`` in its
folder.  A card's build lists each mode's maker in ``/usr/local/padmode/makers``; when the owner ticked "Share
crashes with the mode's maker", a crash in such a mode is posted with that id, and the maker reads it with no sign of
which machine it came from.
"""
import hashlib
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.request

from . import config, machine_care, machine_history
from .atomic_file import write_json_atomic

#: the uploader as the app ships it, and where it goes on the card
SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'resources', 'remote',
                      'pad-cloud.sh')
BIN = '/usr/local/bin/pad-cloud'
CFG = '/usr/local/bin/pad-cloud.cfg'
LINK = '/etc/rc5.d/S96padcloud'
#: Spike 3 has no rc5.d: its rcS starts /etc/init.d/S??* in order, the game at S95
LINK_S3 = '/etc/init.d/S96padcloud'
STATE_DIR = '/dump/pad_cloud'
#: beside the mode runtime: ``<slug> <maker id>`` a line
MAKERS = 'makers'
MAKER_FILE = 'maker.id'
CLOUD = 'cloud.json'
KEEP_DAYS = 30
#: the most reports the PC keeps of one machine
KEEP_ROWS = 300
TIMEOUT = 20

_HEX64 = re.compile(r'^[0-9a-f]{64}$')
_HEX32 = re.compile(r'^[0-9a-f]{32}$')


class CloudError(machine_care.CareError):
    """Something the owner should read: no server, the card can't, the server said no."""


def url():
    return (config.REPORTS_URL or '').rstrip('/')


def _hash_id(key):
    return hashlib.sha256(key.encode('ascii')).hexdigest()[:32]


# ---- this machine's key --------------------------------------------------------------------------------------------
def key_of(mid, create=False):
    """The machine's key (64 hex), made on first use when *create*; "" when there is none."""
    k = machine_history.state(mid).get('cloud_key') or ''
    if not _HEX64.match(k) and create:
        k = secrets.token_hex(32)
        machine_history._note(mid, cloud_key=k)
    return k if _HEX64.match(k) else ''


def cfg_text(key, share, server=None, ca=None):
    """``pad-cloud.cfg``: one ``name value`` a line, read by the script."""
    lines = ['url %s/v1/machine/reports' % (server or url()), 'key %s' % key, 'app %s' % config.REPORTS_APP_KEY,
             'share %d' % (1 if share else 0)]
    if ca:
        lines.append('ca %s' % ca)
    return '\n'.join(lines) + '\n'


def _script_bytes():
    with open(SCRIPT, 'rb') as f:
        return f.read().replace(b'\r\n', b'\n')


# ---- on the card ---------------------------------------------------------------------------------------------------
#: what the card needs: its openssl, sysvinit's run level 5, and the recorder's crash folder's partition
CAN = ('command -v openssl >/dev/null && [ -d /dump ] && [ -f /etc/ssl/certs/ca-certificates.crt ] && {'
       ' if [ -d /etc/rc5.d ]; then echo PAD_CAN;'
       ' elif grep -q "Spike 3" /etc/issue 2>/dev/null && [ -d /etc/init.d ]; then echo PAD_CAN /etc/init.d; fi; }')


def _sh(machine, script, timeout=60):
    from . import machine_care
    return machine_care._sh(machine, script, timeout)


def _q(s):
    return "'" + str(s).replace("'", "'\\''") + "'"


def card_state(machine):
    """``{'on', 'share', 'last': {'at', 'ok', 'count', 'why'} or None, 'can'}`` read from the card."""
    out = _sh(machine, '%s; [ -f %s ] && echo "PAD_ON $(sed -n "s/^share //p" %s)"; '
                       'echo "PAD_LAST $(cat %s/last 2>/dev/null)"' % (CAN, CFG, CFG, STATE_DIR), 30)
    st = {'on': False, 'share': False, 'last': None, 'can': 'PAD_CAN' in out}
    for line in out.splitlines():
        if line.startswith('PAD_ON'):
            st['on'] = True
            st['share'] = line.split()[-1:] == ['1']
        elif line.startswith('PAD_LAST '):
            st['last'] = parse_last(line[9:])
    return st


def parse_last(text):
    """The script's ``last`` line, ``<unix> sent|failed <records> <code or why>``."""
    p = (text or '').split()
    if len(p) < 4 or not p[0].isdigit() or p[1] not in ('sent', 'failed'):
        return None
    return {'at': int(p[0]), 'ok': p[1] == 'sent', 'count': int(p[2]) if p[2].isdigit() else 0, 'why': p[3]}


def last_words(last):
    """The owner's line for the card's last try."""
    if not last:
        return 'The machine has not sent anything yet.'
    when = time.strftime('%Y-%m-%d %H:%M', time.localtime(last['at']))
    if last['ok']:
        return 'The machine last sent %d report%s at %s (machine clock).' % (
            last['count'], '' if last['count'] == 1 else 's', when)
    why = {'no-network': "it couldn't reach the server", 'certificate': "the server's certificate didn't check out",
           '429': 'the server asked it to wait', '401': 'the server refused its key',
           '403': 'the server refused the app key'}.get(last['why'], 'the server said %s' % last['why'])
    return 'The machine last tried to send at %s (machine clock), but %s. It tries again by itself.' % (when, why)


def _put_files(machine, files, removes=()):
    """Write ``{path: (bytes, mode)}`` on the card's system partition, checked, and remove *removes*."""
    import hashlib as _h
    import posixpath
    out = _sh(machine, 'mount -o remount,rw / 2>&1 && echo PAD_RW', 60)
    if 'PAD_RW' not in out:
        raise CloudError("The machine's system partition could not be opened for writing: %s" % out.strip()[-160:])
    try:
        staged = []
        for path, (data, mode) in files.items():
            tmp = path + '.pad-new'
            _sh(machine, 'mkdir -p %s' % _q(posixpath.dirname(path)), 30)
            with machine.sftp.open(tmp, 'wb') as f:
                f.write(data)
            staged.append((tmp, path, mode, _h.sha1(data).hexdigest()))
        if staged:
            out = _sh(machine, 'sha1sum %s' % ' '.join(_q(t) for t, _p, _m, _s in staged), 60)
            got = {a.split()[1]: a.split()[0] for a in out.splitlines() if len(a.split()) == 2}
            bad = [p for t, p, _m, s in staged if got.get(t) != s]
            if bad:
                _sh(machine, 'rm -f %s' % ' '.join(_q(t) for t, _p, _m, _s in staged), 30)
                raise CloudError('%s did not arrive on the machine as sent; nothing was changed.' % bad[0])
        steps = ['chmod %o %s && chown 0:0 %s && mv -f %s %s' % (m, _q(t), _q(t), _q(t), _q(p))
                 for t, p, m, _s in staged]
        steps += ['rm -f %s' % _q(p) for p in removes]
        steps.append('true')
        out = _sh(machine, ' && '.join(steps) + ' && sync && echo PAD_PUT', 60)
        if 'PAD_PUT' not in out:
            raise CloudError('The machine did not take the change: %s' % out.strip()[-200:])
    finally:
        _sh(machine, 'sync; mount -o remount,ro / 2>/dev/null; true', 60)


def turn_on(machine, share=False, mid=None, server=None, ca=None):
    """Put the uploader on the card and start it.  Returns the machine's id."""
    from . import machine_care
    if machine_care.kind(machine) != 'stern':   # parity: only Stern's game has the report uploader
        # PAD-2157: only Stern (Spike 2 or Spike 3) has the uploader; the newer makers' machines don't
        raise CloudError('Only a Stern Spike 2 or Spike 3 machine can send its own reports for now.')
    if not (server or url()):
        raise CloudError('This copy of the app has no report server set.')
    can = _sh(machine, CAN, 30)
    if 'PAD_CAN' not in can:
        raise CloudError("This machine's card can't send its own reports (it has no openssl or no start-up "
                         'scripts where PAD looks). Only a Stern Spike 2 or Spike 3 machine can, for now.')
    link = LINK_S3 if 'PAD_CAN /etc/init.d' in can else LINK
    mid = mid or machine_history.id_of(machine)
    key = key_of(mid, create=True)
    _put_files(machine, {BIN: (_script_bytes(), 0o755),
                         CFG: (cfg_text(key, share, server, ca).encode('ascii'), 0o600)})
    # the boot link, then the loop started now (it waits a minute and a half, then looks every minute)
    out = _sh(machine, 'mount -o remount,rw / && ln -sfn %s %s && sync; mount -o remount,ro / 2>/dev/null; '
                       '%s stop; %s start; echo PAD_STARTED' % (BIN, link, BIN, BIN), 60)
    if 'PAD_STARTED' not in out:
        raise CloudError('The machine did not start sending: %s' % out.strip()[-200:])
    machine_history._note(mid, cloud_on=True, cloud_share=bool(share))
    return mid


def turn_off(machine, mid=None, forget=True):
    """Stop the uploader and take it off the card; with *forget*, the server's copy goes too.  The machine's id."""
    mid = mid or machine_history.id_of(machine)
    _sh(machine, '[ -x %s ] && %s stop; true' % (BIN, BIN), 30)
    _put_files(machine, {}, removes=(LINK, LINK_S3, CFG, BIN))
    _sh(machine, 'rm -rf %s /run/pad-cloud.*; true' % STATE_DIR, 30)
    machine_history._note(mid, cloud_on=False)
    if forget:
        try:
            delete(mid)
        except (CloudError, OSError):
            pass                                    # the server drops them after 30 days anyway
    return mid


def send_now(machine):
    """One pass on the card now; its ``last`` line, parsed."""
    out = _sh(machine, '[ -x %s ] && %s once' % (BIN, BIN), 60)
    return parse_last(out.strip().splitlines()[-1] if out.strip() else '')


# ---- the server ----------------------------------------------------------------------------------------------------
def _call(method, path, key, server=None, timeout=TIMEOUT):
    from .net import urlopen
    base = (server or url()).rstrip('/')
    if not base:
        raise CloudError('This copy of the app has no report server set.')
    req = urllib.request.Request(base + path, method=method, headers={
        'Authorization': 'Bearer ' + key, 'X-PAD-Key': config.REPORTS_APP_KEY, 'User-Agent': 'PAD'})
    try:
        with urlopen(req, timeout) as resp:
            return json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode('utf-8')).get('error')
        except Exception:                           # noqa: BLE001
            msg = None
        raise CloudError(msg or 'The report server said %s.' % e.code) from None


def _cloud_path(mid):
    return os.path.join(machine_history.folder(mid), CLOUD)


def kept(mid):
    """The reports this PC holds of the machine, newest first: ``[{'id', 'kind', 'at', 'name', 'game', 'mode', 'body',
    'received', 'shared'}]``."""
    data = machine_history._json(_cloud_path(mid))
    rows = data.get('rows') if isinstance(data.get('rows'), list) else []
    return sorted((r for r in rows if isinstance(r, dict)), key=lambda r: (r.get('at') or 0), reverse=True)


def fetch(mid, server=None, now=None):
    """Read what the machine sent since the last fetch into ``cloud.json``.  How many were new; 0 with no key."""
    key = key_of(mid)
    if not key:
        return 0
    data = machine_history._json(_cloud_path(mid))
    since = int(data.get('since') or 0)
    got = _call('GET', '/v1/machine/reports' + ('?since=%d' % since if since else ''), key, server)
    have = {r.get('id'): r for r in kept(mid)}
    new = 0
    for r in got.get('rows') or ():
        if isinstance(r, dict) and r.get('id') not in have:
            have[r.get('id')] = r
            new += 1
    rows = sorted(have.values(), key=lambda r: (r.get('at') or 0), reverse=True)[:KEEP_ROWS]
    os.makedirs(machine_history.folder(mid), exist_ok=True)
    write_json_atomic(_cloud_path(mid), {'rows': rows, 'since': int(got.get('now') or since),
                                         'fetched': int(now or time.time())})
    machine_history._note(mid, cloud_fetched=int(now or time.time()))
    return new


def delete(mid, server=None):
    """Delete the machine's reports on the server and on this PC."""
    key = key_of(mid)
    n = 0
    if key:
        n = int(_call('DELETE', '/v1/machine/reports', key, server).get('deleted') or 0)
    try:
        os.remove(_cloud_path(mid))
    except OSError:
        pass
    return n


def fetch_all(server=None):
    """Every machine with uploads on: fetch.  ``{mid: new}``; a machine the server can't be reached for is left out."""
    out = {}
    for mid in _machines_on():
        try:
            out[mid] = fetch(mid, server)
        except (CloudError, OSError, ValueError):
            pass
    return out


def _machines_on():
    try:
        names = os.listdir(machine_history.root())
    except OSError:
        return []
    return [m for m in sorted(names) if machine_history.state(m).get('cloud_on')]


# ---- a mode's maker ------------------------------------------------------------------------------------------------
def _maker_path():
    return os.path.join(os.path.dirname(config.SETTINGS_FILE), 'pad_maker.key')


def maker_key(create=False):
    """This PC's maker key (64 hex), made when *create*; "" when there is none."""
    try:
        with open(_maker_path(), encoding='ascii') as f:
            k = f.read().strip()
    except (OSError, UnicodeDecodeError):
        k = ''
    if not _HEX64.match(k) and create:
        k = secrets.token_hex(32)
        os.makedirs(os.path.dirname(_maker_path()), exist_ok=True)
        with open(_maker_path(), 'w', encoding='ascii') as f:
            f.write(k + '\n')
    return k if _HEX64.match(k) else ''


def maker_id(create=False):
    """The public id a shared mode of this maker carries (``maker.id``); "" with no maker key."""
    k = maker_key(create)
    return _hash_id(k) if k else ''


def read_maker_id(folder):
    try:
        with open(os.path.join(folder, MAKER_FILE), encoding='ascii') as f:
            m = f.read().strip()
    except (OSError, UnicodeDecodeError):
        return ''
    return m if _HEX32.match(m) else ''


def makers_text(folders, own=None):
    """``makers`` for the card: ``<slug> <maker id>`` for each ``{slug: folder}`` whose mode carries a maker id, else
    this PC's own (*own*, :func:`maker_id`) when it has one.  "" when no mode has a maker."""
    own = maker_id() if own is None else own
    lines = []
    for slug in sorted(folders):
        m = read_maker_id(folders[slug]) or own
        if m and re.match(r'^[A-Za-z0-9_-]+$', slug):
            lines.append('%s %s' % (slug, m))
    return '\n'.join(lines) + '\n' if lines else ''


def maker_reports(server=None):
    """The crashes of this maker's modes, from every machine that shares them (no sign of which machine)."""
    k = maker_key()
    if not k:
        return []
    return _call('GET', '/v1/maker/reports', k, server).get('rows') or []
