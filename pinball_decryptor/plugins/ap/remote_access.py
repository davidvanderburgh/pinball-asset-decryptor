"""Remote access in an American Pinball game update, and the update's Send record (PAD-2157).

The machine's updater unpacks the update over the game folder, and the game's launcher runs from there as root.
So the project's Remote access choice (core/card_extras.py, the Network tab) rides the update itself: a
``padssh/`` folder and a few lines in the launcher that run it (core/ssh_ap.py says how they work).

Beside the built update goes its Send record (core/remote_send_jjp.py, ``maker='ap'``): the files this build
changes from the update it was extracted from, and PAD's own files, each where the machine keeps it.  The game
folder differs by title and the machine names it only once PAD's files are on it, so a game folder path starts
``@GAME@`` (core/ssh_ap.py GAME), which a Send fills in from the machine.
"""
import hashlib
import os
import shutil

from ...core import remote_send_jjp, ssh_ap
from ...core.card_extras import ExtrasError
from ...core.checksums import CHECKSUMS_FILE
from ..pb.remote_access import RemoteAccessError, config_for  # noqa: F401 - the same project setting


def extras(folder, config, game_key, log):
    """The files remote access adds to the update (formats.create_zip's *extras*), or None."""
    if config is None:
        return None
    try:
        out = ssh_ap.extras(folder, config, game_key or '')
    except ExtrasError as e:
        raise RemoteAccessError(str(e)) from None
    if config['enabled']:
        log("Remote access on (key-only, port 22): this computer can reach the machine and Send to it. Any SSH "
            "server of the machine's own stays off while it is on.", 'success')
    else:
        log("Remote access off: the update takes PAD's SSH server off and gives the machine its own back.",
            'success')
    return out


def _sha1_file(path):
    h = hashlib.sha1()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def write_send_record(out, folder, game_key, changed, config, source, log, put=None):
    """The Send record beside the built update *out*, from the extract at *folder*: its *changed* files (rels,
    ``/``-separated) and PAD's own files.  *put*: {rel: (bytes, mode)} the build added to the package itself (the
    custom modes and the launcher that loads them, PAD-2359).  Only with remote access on: a Send needs it."""
    d = remote_send_jjp.set_dir(out)
    shutil.rmtree(d, ignore_errors=True)
    if not (config and config.get('enabled')):
        return None
    os.makedirs(d)
    files = []
    seen = set()

    def add(path, name, sha1, size, mode):
        # the updater unpacks every file 644 (it keeps no file's mode), owned by root
        files.append(dict(path=path, file=name, sha1=sha1, size=size, mode=mode & 0o7777, uid=0, gid=0,
                          owner='folder'))

    # PAD's own first: they take the place of the extract's launcher.  The launcher with the modes' loader is the
    # one with remote access's already in it, so it goes before that one
    own = [(ssh_ap.machine_path(rel), data, mode) for rel, (data, mode) in (put or {}).items()]
    for path, data, mode in own + list(ssh_ap.installed(config, game_key or '', folder)):
        if path in seen:
            continue
        seen.add(path)
        name = 'f%05d' % len(files)
        with open(os.path.join(d, name), 'wb') as fh:
            fh.write(data)
        add(path, name, hashlib.sha1(data).hexdigest(), len(data), mode)
    for rel in sorted(set(changed)):
        full = os.path.join(folder, *rel.split('/'))
        path = ssh_ap.machine_path(rel)
        if os.path.basename(rel) == CHECKSUMS_FILE or path in seen or not os.path.isfile(full):
            continue
        seen.add(path)
        name = 'f%05d' % len(files)
        shutil.copyfile(full, os.path.join(d, name))
        add(path, name, _sha1_file(full), os.path.getsize(full), 0o644)
    # the machine runs the version this was built from: the game's own module, as the update has it
    identity = {}
    rel = ssh_ap.identity_file(folder)
    if rel and ssh_ap.machine_path(rel) not in seen:
        identity[ssh_ap.machine_path(rel)] = _sha1_file(os.path.join(folder, *rel.split('/')))
    remote = dict(enabled=True, public_keys=config.get('public_keys', ''))
    manifest = dict(maker='ap', game=game_key or '', source=os.path.basename(source or ''), files=files,
                    identity=identity, remote=remote)
    remote_send_jjp.write_set(out, manifest)
    log('Send record written beside the update: %d file%s a Send to the machine puts on it.'
        % (len(files), '' if len(files) == 1 else 's'), 'info')
    return manifest
