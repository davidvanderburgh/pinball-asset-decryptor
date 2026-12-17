"""Remote access in a Pinball Brothers game update, and the update's Send record (PAD-2157).

The machine's GAME UPDATE (``/etc/init.d/S12zupdate.sh``) unpacks a ``pb*.upd`` over ``/`` as root and then runs
``/tmp/<usb path>.install.sh``.  So the project's Remote access choice (core/card_extras.py, the Network tab) rides
the update itself: core/ssh_pb.py says which files go in, and its install hook starts the server in the same boot.

Beside the built ``.upd`` goes its Send record (core/remote_send_jjp.py, ``maker='pb'``): every file the update
puts on the machine, so a Send over the network needs nothing of the ``.upd``.
"""
import hashlib
import os
import shutil

from ...core import card_extras, maker_machines, remote_send_jjp, ssh_pb


class RemoteAccessError(Exception):
    pass


def config_for(assets_dir):
    """The project's Remote access choice, or None when the project never set one (the machine keeps what it
    has)."""
    try:
        config = card_extras.configuration(assets_dir)
    except Exception as e:                              # noqa: BLE001 - a broken record is the user's to fix
        raise RemoteAccessError("The project's remote access setting could not be read: %s" % e) from None
    if config is None:
        return None
    if type(config.get('enabled')) is not bool:
        raise RemoteAccessError('Invalid remote access setting.')
    config = dict(config)
    if config['enabled']:
        config['public_keys'] = card_extras.validate_keys(config.get('public_keys', ''))
    return config


def usable(game_key, config, log):
    """*config*, or None when this game can't take remote access (said in the log)."""
    if config is None:
        return None
    if game_key == 'predator':
        log('Remote access is left out of this update: %s' % maker_machines.CANNOT['pb-predator'], 'warning')
        return None
    return config


def add(tar, config, update_name, log):
    """Add the remote access members to *tar* (an open ``w:gz`` tarfile) and say what they do."""
    if config is None:
        return
    ssh_pb.add_to_tar(tar, config, update_name)
    if config['enabled']:
        log('Remote access on (key-only, port 22): this computer can reach the machine and Send to it. The '
            "machine's own SSH server, which takes root passwords, stays off while it is on.", 'success')
    else:
        log("Remote access off: the update takes PAD's SSH server off and gives the machine its own back.",
            'success')


def write_send_record(upd, game_key, internal_dir, sent, config, assets_dir, source, log):
    """The Send record beside the built *upd*.  *sent* is ``{rel: (host path, mode)}`` of the game files the update
    carries; the remote access members are added from *config*."""
    d = remote_send_jjp.set_dir(upd)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    files = []
    n = 0

    def put(path, data, mode):
        nonlocal n
        name = 'f%05d' % n
        n += 1
        with open(os.path.join(d, name), 'wb') as fh:
            fh.write(data)
        files.append(remote_send_jjp.manifest_entry(path, name, data, mode & 0o7777, 0, 0))

    for rel, (host, mode) in sorted(sent.items()):
        with open(host, 'rb') as fh:
            put('/' + rel.replace('\\', '/').lstrip('./'), fh.read(), mode)
    if config is not None and config.get('enabled'):
        for path, data, mode in ssh_pb.members(config, os.path.basename(upd)):
            if data is not None and not path.startswith('/tmp/'):
                put(path, data, mode)
    # the unchanged game programs say which install this build was made from
    ident = {}
    for prog in ('pinprog', 'vidprog'):
        rel = '%s/%s' % (internal_dir.strip('/'), prog)
        host = os.path.join(assets_dir, *rel.split('/'))
        if rel in sent or not os.path.isfile(host):
            continue
        with open(host, 'rb') as fh:
            ident['/' + rel] = hashlib.sha1(fh.read()).hexdigest()
    remote = {}
    if config is not None:
        remote = dict(enabled=bool(config.get('enabled')),
                      public_keys=config.get('public_keys', '') if config.get('enabled') else '')
    manifest = dict(maker='pb', game=internal_dir.strip('/').split('/')[-1], source=os.path.basename(source),
                    files=files, identity=ident, remote=remote)
    remote_send_jjp.write_set(upd, manifest)
    log('Send record written beside the update: %d file%s a Send to the machine puts on it.'
        % (len(files), '' if len(files) == 1 else 's'), 'info')
    return manifest
