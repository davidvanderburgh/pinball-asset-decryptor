"""Remote access in a The Big Lebowski game update, and the update's Send record (PAD-2157).

The machine's USB update unzips the update beside its version folders and runs the new version's ``start`` as
the console user dp.  So the project's Remote access choice (core/card_extras.py, the Network tab) rides the
update itself: PAD's ``start`` in place of the game's (renamed ``start.game``) and a ``padssh/`` folder beside
it (core/ssh_dp.py says how they work).

Beside the built update goes its Send record (core/remote_send_jjp.py, ``maker='dp'``): the files this build
changes in the version folder, and PAD's own.  The machine runs whichever version its ``version`` file names, so
a path starts ``@GAME@`` (core/ssh_dp.py GAME), which a Send fills in from the machine.
"""
import hashlib
import os
import shutil

from ...core import remote_send_jjp, ssh_dp
from ...core.card_extras import ExtrasError
from ...core.checksums import CHECKSUMS_FILE
from ..pb.remote_access import RemoteAccessError, config_for  # noqa: F401 - the same project setting


def extras(original_zip, folder, config, log):
    """The files remote access puts in the update's version folder: ``[(rel, bytes, mode)]``, or None when the
    project never set remote access."""
    if config is None:
        return None
    try:
        out = ssh_dp.extras(original_zip, folder, config)
    except ExtrasError as e:
        raise RemoteAccessError(str(e)) from None
    if config['enabled']:
        log("Remote access on (key-only, port 22): this computer can reach the machine and Send to it, with the "
            "machine's own SSH server.", 'success')
    else:
        log("Remote access off: the update takes this computer's key off the machine.", 'success')
    return out


def _sha1_file(path):
    h = hashlib.sha1()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def write_send_record(out, folder, changed, config, program, source, log):
    """The Send record beside the built update *out*, from the extract at *folder*: its *changed* files (rels in
    the extract, ``<version>/...``) and PAD's own files.  *program* is the game program the update runs (its
    ``start.game``): the machine must run that one.  Only with remote access on: a Send needs it."""
    d = remote_send_jjp.set_dir(out)
    shutil.rmtree(d, ignore_errors=True)
    if not (config and config.get('enabled')):
        return None
    os.makedirs(d)
    files = []
    seen = set()

    def add(path, name, sha1, size, mode, **more):
        # the files are dp's, as the folder they go in is
        files.append(dict(path=path, file=name, sha1=sha1, size=size, mode=mode & 0o7777, uid=1000, gid=1000,
                          owner='folder', **more))

    for path, data, mode in ssh_dp.installed(config):
        seen.add(path)
        name = 'f%05d' % len(files)
        with open(os.path.join(d, name), 'wb') as fh:
            fh.write(data)
        add(path, name, hashlib.sha1(data).hexdigest(), len(data), mode)
    for rel in sorted(set(changed)):
        parts = rel.replace('\\', '/').split('/', 1)
        full = os.path.join(folder, *rel.split('/'))
        if len(parts) != 2 or os.path.basename(rel) == CHECKSUMS_FILE or not os.path.isfile(full):
            continue
        path = ssh_dp.machine_path(parts[1])
        if path in seen:
            continue
        seen.add(path)
        name = 'f%05d' % len(files)
        shutil.copyfile(full, os.path.join(d, name))
        # the game's own files keep the mode the machine gave them; 644 for a file it doesn't have yet
        add(path, name, _sha1_file(full), os.path.getsize(full), 0o644, mode_from='file')
    identity = {ssh_dp.machine_path(ssh_dp.GAME_PROGRAM): hashlib.sha1(program).hexdigest()}
    remote = dict(enabled=True, public_keys=config.get('public_keys', ''))
    manifest = dict(maker='dp', game='tbl', source=os.path.basename(source or ''), files=files,
                    identity=identity, remote=remote)
    remote_send_jjp.write_set(out, manifest)
    log('Send record written beside the update: %d file%s a Send to the machine puts on it.'
        % (len(files), '' if len(files) == 1 else 's'), 'info')
    return manifest
