"""Remote access in a Barrels of Fun game update, and the update's Send record (PAD-2157).

The machine unpacks the game's ``.fun`` into ``/home/pinball/extracted/decrypt`` and installs the login profile the
update carries (core/ssh_bof.py says how, per game).  So the project's Remote access choice (core/card_extras.py,
the Network tab) rides the update itself: a ``padssh/`` folder beside the game program, and the profile changed to
start PAD's server and to let a Send hold the game.

Beside the built ``.fun`` goes its Send record (core/remote_send_jjp.py, ``maker='bof'``): the game program as the
machine runs it (``~/craze``), the profile and the server's files, so a Send over the network needs nothing of the
``.fun``.  The program is copied into the record as it is (a few GB), never read into memory.
"""
import os
import shutil

from ...core import maker_machines, pad_temp, remote_send_jjp, ssh_bof
from ...core.card_extras import ExtrasError
from ..pb.remote_access import RemoteAccessError, config_for  # noqa: F401 - the same project setting
from .executor import CommandError

#: where the machine runs each game's program from, as its updater names it, and Labyrinth's size record (its
#: profile copies the unpacked program back over one whose size differs from it)
PROGRAM = {'labyrinth': '/home/pinball/craze/GDCraze.x86_64', 'dune': '/home/pinball/craze/game.x86_64'}
SIZE_FILE = {'labyrinth': '/home/pinball/craze/GAMEFILESIZE'}
CANNOT = {'bonjovi': 'bof-bonjovi', 'winchester': 'bof-winchester'}


def usable(game_key, config, log):
    """*config*, or None when this game can't take remote access (said in the log)."""
    if config is None:
        return None
    if game_key in CANNOT:
        log('Remote access is left out of this update: %s' % maker_machines.CANNOT[CANNOT[game_key]], 'warning')
        return None
    return config


def _profile(executor, tree):
    """The update's login profile: its path in *tree* (the unpacked update, on the executor), or None."""
    for rel in ssh_bof.PROFILES:
        path = '%s/%s' % (tree, rel)
        try:
            executor.run('test -f %r' % path, timeout=15)
        except CommandError:
            continue
        return path
    return None


def add(executor, tree, config, log):
    """Put the project's remote access into the unpacked update at *tree* (a folder on *executor*): the
    ``padssh/`` folder, and the profile changed to run it.  Raises RemoteAccessError when the update's profile
    isn't one PAD knows."""
    if config is None:
        return
    profile = _profile(executor, tree)
    if profile is None:
        raise RemoteAccessError("This update carries no start-up profile, so remote access can't be added to it.")
    local = pad_temp.mkdtemp(prefix='pad_bof_ssh_')
    try:
        there = executor.to_exec_path(local)
        executor.run('cp %r %r/profile' % (profile, there), timeout=60)
        with open(os.path.join(local, 'profile'), 'rb') as fh:
            text = fh.read().decode('utf-8', 'surrogateescape')
        try:
            text = ssh_bof.patch_profile(text)
        except ExtrasError as e:
            raise RemoteAccessError(str(e)) from None
        with open(os.path.join(local, 'profile'), 'wb') as fh:
            fh.write(text.encode('utf-8', 'surrogateescape'))
        os.makedirs(os.path.join(local, ssh_bof.FOLDER))
        modes = []
        for name, data, mode in ssh_bof.members(config):
            os.makedirs(os.path.dirname(os.path.join(local, ssh_bof.FOLDER, name)), exist_ok=True)
            with open(os.path.join(local, ssh_bof.FOLDER, name), 'wb') as fh:
                fh.write(data)
            modes.append('chmod %o %r/%s/%s' % (mode, tree, ssh_bof.FOLDER, name))
        executor.run('cp %r/profile %r && rm -rf %r/%s && cp -r %r/%s %r/ && chmod 755 %r/%s && %s'
                     % (there, profile, tree, ssh_bof.FOLDER, there, ssh_bof.FOLDER, tree, tree, ssh_bof.FOLDER,
                        ' && '.join(modes)), timeout=120)
    finally:
        shutil.rmtree(local, ignore_errors=True)
    if config['enabled']:
        log("Remote access on (key-only, port 22): this computer can reach the machine and Send to it. Any SSH "
            "server of the machine's own stays off while it is on.", 'success')
    else:
        log("Remote access off: the update takes PAD's SSH server off and gives the machine its own back.",
            'success')


def write_send_record(executor, fun, game_key, tree, program, config, source, log):
    """The Send record beside the built *fun*, from the unpacked update at *tree* (on *executor*) whose game
    program is *program* (its path there).  Only with remote access on: a Send needs it."""
    d = remote_send_jjp.set_dir(fun)
    shutil.rmtree(d, ignore_errors=True)
    if not (config and config.get('enabled')) or game_key not in PROGRAM:
        return None
    os.makedirs(d)
    files = []

    def put(path, data, mode, folder_owner):
        name = 'f%05d' % len(files)
        with open(os.path.join(d, name), 'wb') as fh:
            fh.write(data)
        entry = remote_send_jjp.manifest_entry(path, name, data, mode & 0o7777, 0, 0)
        if folder_owner:
            entry['owner'] = 'folder'
        files.append(entry)

    # the program (a few GB): read once, its sha1 taken on the way to the copy, which dd writes in big blocks
    # (PAD-2730: small ones crawl on a Windows drive).  A Mac has shasum, and no GNU stat
    name = 'f%05d' % len(files)
    out = executor.run('set -o pipefail; { tee /dev/fd/3 < %r | dd ibs=65536 obs=8388608 of=%r; } 3>&1 | '
                       '{ if command -v sha1sum >/dev/null; then sha1sum; else shasum; fi; } && wc -c < %r'
                       % (program, executor.to_exec_path(os.path.join(d, name)), program), timeout=3600)
    sha1, size = out.split()[0], int(out.split()[-1])
    files.append(dict(path=PROGRAM[game_key], file=name, sha1=sha1, size=size, mode=0o755, uid=0, gid=0,
                      owner='folder'))
    if game_key in SIZE_FILE:
        put(SIZE_FILE[game_key], b'%d\n' % size, 0o644, True)
    profile = _profile(executor, tree)
    there = executor.to_exec_path(os.path.join(d, 'profile.tmp'))
    executor.run('cp %r %r' % (profile, there), timeout=60)
    with open(os.path.join(d, 'profile.tmp'), 'rb') as fh:
        data = fh.read()
    os.remove(os.path.join(d, 'profile.tmp'))
    put(ssh_bof.HOME + '/.bash_profile', data, 0o644, True)
    for path, data, mode in ssh_bof.installed(config):
        put(path, data, mode, path.startswith(ssh_bof.HOME + '/'))
    remote = dict(enabled=True, public_keys=config.get('public_keys', ''))
    from .games import GAME_DB
    manifest = dict(maker='bof', game=GAME_DB[game_key]['fun_file'].rsplit('.', 1)[0],
                    source=os.path.basename(source), files=files, identity={}, remote=remote)
    remote_send_jjp.write_set(fun, manifest)
    log('Send record written beside the update: %d file%s a Send to the machine puts on it.'
        % (len(files), '' if len(files) == 1 else 's'), 'info')
    return manifest
