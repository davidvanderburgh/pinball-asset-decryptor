"""Remote access in a Spooky game update, and the update's Send record (PAD-2157).

The machine copies the game's update whole into ``/game/code/uptest`` (and ``/game/code/assets``,
``/game/code/config`` for the titles whose update holds them), and starts ``/game/code/uptest/main.x86_64``.  So
the project's Remote access choice (core/card_extras.py, the Network tab) rides the update itself: PAD's launcher in
the game program's place, the program beside it, and a ``padssh/`` folder (core/ssh_spooky.py says how they work).

Beside the built update goes its Send record (core/remote_send_jjp.py, ``maker='spooky'``): the files this build
changes from the update it was extracted from, PAD's custom modes as the update carries them, and PAD's own files,
each where the machine keeps it, so a Send over the network needs nothing of the update.
"""
import hashlib
import os
import shutil

from ...core import remote_send_jjp, ssh_spooky
from ...core.card_extras import ExtrasError
from ..pb.remote_access import RemoteAccessError, config_for  # noqa: F401 - the same project setting
from .formats import generated_at_root


def usable(game_key, config, log):
    """*config*, or None when this title can't take remote access (said in the log)."""
    if config is None:
        return None
    if game_key not in ssh_spooky.TAKES:
        if game_key in ssh_spooky.CANNOT:
            log('Remote access is left out of this update: %s' % ssh_spooky.cannot_reason(game_key), 'warning')
        return None
    return config


def extras(folder, config, game_key, log):
    """The files remote access adds to the update (formats.create_tar_gz's *extras*), or None."""
    if config is None:
        return None
    try:
        out = ssh_spooky.extras(folder, config, game_key)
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


def write_send_record(out, folder, game_key, changed, config, pad_modes, source, log, package_modes=None):
    """The Send record beside the built update *out*, from the extract at *folder*: its *changed* files (rels,
    ``/``-separated), what *pad_modes* (formats' custom modes) put in the update, and PAD's own files.  Only with
    remote access on: a Send needs it.  *package_modes*: {name: file mode} in a zip update."""
    d = remote_send_jjp.set_dir(out)
    shutil.rmtree(d, ignore_errors=True)
    if not (config and config.get('enabled')) or game_key not in ssh_spooky.TAKES:
        return None
    prefix = ssh_spooky.program_dir(folder)
    if prefix is None and game_key not in ssh_spooky.PROC:
        return None
    os.makedirs(d)
    files = []
    seen = set()
    rm = ssh_spooky.PROC['rick_and_morty'] + '/'

    def machine_mode(path, mode, full=None):
        # PAD-2157: Rick and Morty's own update leaves every file of its game folder 750 (config/ 770)
        if game_key == 'rick_and_morty' and path.startswith(rm):
            return 0o770 if path.startswith(rm + 'config/') else 0o750
        # Alice Cooper's sets none: a file keeps the mode it has in PAD's package, the maker's own (666) for a file
        # of the game and this computer's for a new one (formats.plan_tree)
        if game_key == 'alice_cooper' and full is not None:
            rel = os.path.relpath(full, folder).replace('\\', '/')
            return (package_modes or {}).get(rel) or os.stat(full).st_mode & 0o777
        return mode

    def put(path, data, mode):
        if path is None or path in seen:
            return
        seen.add(path)
        name = 'f%05d' % len(files)
        with open(os.path.join(d, name), 'wb') as fh:
            fh.write(data)
        entry = remote_send_jjp.manifest_entry(path, name, data, machine_mode(path, mode) & 0o7777, 0, 0)
        entry['owner'] = 'folder'
        files.append(entry)

    def put_file(path, full):
        if path is None or path in seen:
            return
        seen.add(path)
        name = 'f%05d' % len(files)
        shutil.copyfile(full, os.path.join(d, name))
        files.append(dict(path=path, file=name, sha1=_sha1_file(full), size=os.path.getsize(full),
                          mode=machine_mode(path, 0o755 if path.endswith(('.x86_64', '.so')) else 0o644, full), uid=0, gid=0,
                          owner='folder'))

    # PAD's own first: they take the place of the extract's main.x86_64
    for path, data, mode in ssh_spooky.installed(config, game_key):
        put(path, data, mode)
    skips = generated_at_root(folder)
    rewrite = pad_modes[1] if pad_modes else None
    names = set(getattr(rewrite, 'names', ()) or ())
    for rel in sorted(set(changed)):
        if rel.split('/')[0] in skips:
            continue
        full = os.path.join(folder, *rel.split('/'))
        if not os.path.isfile(full):
            continue
        path = ssh_spooky.machine_path(rel, prefix, game_key)
        if names and os.path.basename(rel) in names:
            with open(full, 'rb') as fh:
                put(path, rewrite(rel, fh.read()), machine_mode(path, 0o644, full))
        else:
            put_file(path, full)
    if pad_modes and pad_modes[2]:
        # the modes' own folder and the files the rewrite changes, as the update carries them
        files_m, _rw, pad = pad_modes[:3]
        for rel, src, fmode in files_m:
            data = src if isinstance(src, bytes) else open(src, 'rb').read()
            put(ssh_spooky.machine_path(pad + '/' + rel, prefix, game_key), data, fmode)
        for rel, data, fmode in (pad_modes[3] if len(pad_modes) > 3 else ()):
            put(ssh_spooky.machine_path(rel, prefix, game_key), data, fmode)
        for root, _dirs, fnames in os.walk(folder):
            for fn in fnames:
                if fn not in names:
                    continue
                full = os.path.join(root, fn)
                rel = os.path.relpath(full, folder).replace('\\', '/')
                if rel.split('/')[0] in skips:
                    continue
                with open(full, 'rb') as fh:
                    data = fh.read()
                new = rewrite(rel, data)
                if new != data:
                    put(ssh_spooky.machine_path(rel, prefix, game_key), new, 0o644)
    # the machine runs the version this was built from: its version file, as the update has it
    identity = {}
    up = os.path.join(folder, 'uptest')
    # (a P-ROC title has none: its game program, RMGame.pyc or ACGame.py, says the version as well)
    for rel in ['version.txt', 'uptest/version.txt'] + (
            ['uptest/' + f for f in sorted(os.listdir(up)) if f.startswith('version_') and f.endswith('.txt')]
            if os.path.isdir(up) else []) + ['RMGame.pyc', 'ACGame.py']:
        path = ssh_spooky.machine_path(rel, prefix, game_key)
        full = os.path.join(folder, *rel.split('/'))
        if path and path not in seen and os.path.isfile(full):
            identity[path] = _sha1_file(full)
            break
    remote = dict(enabled=True, public_keys=config.get('public_keys', ''))
    manifest = dict(maker='spooky', game=game_key, source=os.path.basename(source or ''), files=files,
                    identity=identity, remote=remote)
    remote_send_jjp.write_set(out, manifest)
    log('Send record written beside the update: %d file%s a Send to the machine puts on it.'
        % (len(files), '' if len(files) == 1 else 's'), 'info')
    return manifest
