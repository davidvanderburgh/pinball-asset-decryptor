"""Remote access and the network in a Chicago Gaming build, and the build's Send record (PAD-2383).

The CGC Write (``pipeline.WritePipeline``) edits the game's own Linux partition with debugfs.  This joins it after
the changed files are written:

- :func:`plan`, before anything is copied: what the project asks for (the Network tab's Remote access,
  core/card_extras.py, and the score feed, which needs the network), or None for a project that asks for nothing;
- :func:`apply`: PAD's files put on the partition, or taken off it (core/ssh_cgc.py), then read back and checked;
- :func:`collect_record` and :func:`finish_record`: every file the build changed on the machine's system, with its
  mode and owner, in ``<image>.pad-send/`` (core/remote_send_jjp.py), so a Send needs nothing of the image.
"""
import hashlib
import os
import re
import shlex
import shutil

from ...core import card_extras, pad_temp, remote_send_jjp, ssh_cgc
from ...core.card_extras import ExtrasError
from . import room_lights, score_feed

#: Room left on the game's partition after PAD's files are on, for the scores and settings the game saves.
SPARE = 8 << 20
#: Package indexes the system rebuilds from its own lists when its package tool next runs, which the game never does.
#: Attack from Mars has 3 MB free without them and 61 MB with them gone; a card that has the room keeps them.
CACHES = ('/var/cache/apt/pkgcache.bin', '/var/cache/apt/srcpkgcache.bin')


class RemoteAccessError(Exception):
    pass


def plan(assets_dir):
    """``dict(config, network, feed, buttons)`` of what this project asks for, or None when it asks for nothing (the system then
    stays exactly as the card has it).  *config* is None when remote access was never set, *feed* when the score feed
    never was; a feed turned off is ``""``, one that is on is its ``scorefeed.cfg``
    (PAD-2529: the room lights are in that file too, and are enough to want it).
    *buttons* (PAD-2513) is the remote buttons' tick, None when it was never set."""
    try:
        config = card_extras.configuration(assets_dir)
        buttons = card_extras.load_buttons(assets_dir)
    except Exception as e:                              # noqa: BLE001 - a broken record is the user's to fix
        raise RemoteAccessError('The project\'s remote access setting could not be read: %s' % e) from None
    if config is not None:
        if type(config.get('enabled')) is not bool:
            raise RemoteAccessError('Invalid remote access setting.')
        config = dict(config)
        if config['enabled']:
            try:
                config['public_keys'] = card_extras.validate_keys(config.get('public_keys', ''))
            except ExtrasError as e:
                raise RemoteAccessError(str(e)) from None
    lights = bool(room_lights.wanted(assets_dir))           # PAD-2529: the same library tells the lights
    network = lights or bool(score_feed.wanted(assets_dir))
    feed = '' if score_feed.is_set(assets_dir) else None
    if network:
        key = score_feed.project_title(assets_dir)
        if score_feed.title_refusal(key):
            what = 'room lights' if lights else 'score feed'
            raise RemoteAccessError('The %s %s on, but this folder has no Chicago Gaming game PAD knows. Turn the %s off '
                                    'on the Network tab, or extract the card again.'
                                    % (what, 'are' if lights else 'is', what))
        feed = score_feed.cfg_text(assets_dir, key)
    if config is None and feed is None and buttons is None:
        return None
    return dict(config=config, network=network, feed=feed, buttons=None if buttons is None else bool(buttons['enabled']))


def asks_for_network(want):
    return bool(want and (want['network'] or (want['config'] and want['config']['enabled'])))


def check_root(want, root):
    """Refuse, before anything is written, a game whose system PAD can't start on."""
    if root and asks_for_network(want) and ssh_cgc.system_of(root) is None:
        raise RemoteAccessError(ssh_cgc.REFUSED + ' To build this card, turn Remote access off on the Network tab '
                                'and the score feed and the room lights off too.')
    if root and want and want.get('buttons') and ssh_cgc.buttons_refusal(root):
        raise RemoteAccessError(ssh_cgc.buttons_refusal(root) + ' To build this card, turn Remote buttons off on the '
                                'Network tab.')


def buttons_library():
    """The bytes of the prebuilt remote-buttons library (tools/cgc_emu/build_buttons.py)."""
    with open(os.path.join(score_feed.tools_dir(), 'cgc_buttons.so'), 'rb') as f:
        return f.read()


def house_library():
    """The bytes of the prebuilt house rules' library (tools/cgc_emu/build_house.py)."""
    with open(os.path.join(score_feed.tools_dir(), 'cgc_house.so'), 'rb') as f:
        return f.read()


# --------------------------------------------------------------------------------------------- debugfs
class _Fs:
    """The staged game partition, a whole list of debugfs commands at a time."""

    def __init__(self, pipeline, image):
        self.pipe, self.image, self.ex = pipeline, image, pipeline.executor
        self.dir = pad_temp.mkdtemp(prefix='pad_cgc_ra_')

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def host(self, name):
        return os.path.join(self.dir, name)

    def stage(self, name, data):
        with open(self.host(name), 'wb') as f:
            f.write(data)
        return self.ex.to_exec_path(self.host(name))

    def run(self, lines, write=False):
        script = self.stage('commands', ('\n'.join(lines) + '\n').encode('utf-8'))
        return self.ex.run('debugfs %s-f %s %s 2>&1' % ('-w ' if write else '', shlex.quote(script),
                                                        shlex.quote(self.image)), timeout=600)

    def stats(self, paths):
        """``{path: debugfs stat text}``, '' for one that is not there."""
        out, found, now = self.run(['stat %s' % p for p in paths]), {p: '' for p in paths}, None
        for line in out.splitlines(True):
            m = re.match(r'debugfs: *stat (\S+)\s*$', line)
            if m:
                now = m.group(1)
            elif now in found:
                found[now] += line
        return {p: (t if re.search(r'\bInode:\s*\d+', t) else '') for p, t in found.items()}

    def read(self, path):
        """The bytes of a file this build wrote on the partition."""
        host = self.host('back')
        if os.path.exists(host):
            os.unlink(host)
        self.run(['dump %s "%s"' % (path, self.ex.to_exec_path(host))])
        if not os.path.isfile(host):
            return None
        with open(host, 'rb') as f:
            return f.read()


def _meta(stat_out):
    """``(kind, mode, uid, gid)`` of a debugfs stat."""
    from .pipeline import _parse_inode_meta
    kind = re.search(r'\bType:\s*(\w+)', stat_out or '')
    return (kind.group(1) if kind else '',) + tuple(_parse_inode_meta(stat_out) or (-1, -1, -1))


def _note_inode(pipeline, stat_out):
    m = re.search(r'\bInode:\s*(\d+)', stat_out)
    if m and pipeline._written_inodes is not None:
        pipeline._written_inodes.add(int(m.group(1)))


def _script_text(pipeline, fs, inner_exec, changed, root, path):
    """A start-up script of the game as this build has it: the project's edited one, else the card's."""
    rel = os.path.basename(path) if os.path.dirname(path) == root.rstrip('/') else None
    if rel in changed:
        with open(changed[rel], 'rb') as f:
            return f.read()
    host = fs.host('script')
    if os.path.exists(host):
        os.unlink(host)
    pipeline._card_file(inner_exec, path, host)
    if not os.path.isfile(host):
        raise RemoteAccessError("This game's start-up script (%s) could not be read." % path)
    with open(host, 'rb') as f:
        return f.read()


def _free(fs):
    out = fs.run(['stats -h'])
    free, block = (re.search(r'^%s:\s*(\d+)' % w, out, re.M) for w in ('Free blocks', 'Block size'))
    if not free or not block:
        raise RemoteAccessError('The free space of the game partition could not be read.')
    return int(free.group(1)) * int(block.group(1))


def _make_room(pipeline, fs, need):
    """Room for *need* bytes and SPARE on the partition: a tight one gives up its :data:`CACHES`."""
    room = _free(fs)
    if room < need + SPARE:
        there = [p for p, stat in fs.stats(CACHES).items() if _meta(stat)[0] == 'regular']
        if there:
            fs.run(['rm %s' % p for p in there], write=True)
            before, room = room, _free(fs)
            pipeline._log("Made %d MB of room: the system's package index, which it can make again, is off the card."
                          % ((room - before) >> 20), 'info')
    if room < need + SPARE:
        raise RemoteAccessError("There isn't enough room on the machine's storage for remote access: it needs %d MB "
                                'and %d MB is free. Take some of your changed files out and build again.'
                                % ((need + SPARE) >> 20, room >> 20))


def modes_wanted(game_key, changed):
    """Whether the start-up script loads this build's custom modes: None when PAD leaves that script alone for them.

    Pulp Fiction only (PAD-2516): its script is outside the game folder, so no project holds it.  The other titles' is in
    the project, and mkcgcmodes.py puts the line in there."""
    return ssh_cgc.MODES_LIB in changed if game_key == 'pulp_fiction' else None


def apply(pipeline, inner_exec, want, game_key, changed, root, modes=None):
    """Put what the project asks for on the partition (or take it off), check it, and return the paths written.

    *want* None: no network settings.  *modes*: :func:`modes_wanted`."""
    want = want or {'config': None, 'network': None, 'feed': None}
    config, network, feed, buttons = want['config'], want['network'], want['feed'], want.get('buttons')
    check_root(want, root)                              # the build's early check may not know the folder (PAD-2513)
    system = ssh_cgc.system_of(root)
    if system is None:
        return []                                       # off, on a system PAD never puts anything on
    files = ssh_cgc.wanted(config, network, system)
    fs = _Fs(pipeline, inner_exec)
    try:
        data = {name: ssh_cgc.payload_bytes(name, config, game_key, root) for name in files}
        # a system that never had remote access set keeps the server it has: only the network's files are PAD's here
        gone = dict(files) if config is None else ssh_cgc.every_file(system)
        scripts = {}                                    # path -> its new text, for the ones this build changes
        if system == ssh_cgc.INIT and (files or config is not None):
            init = ssh_cgc.init_path(root)
            had = _script_text(pipeline, fs, inner_exec, changed, root, init)
            now = ssh_cgc.hook_init(had, bool(files))
            if now != had:
                scripts[init] = now
        if feed is not None:
            gone.update(ssh_cgc.feed_files(root))
            start = ssh_cgc.start_path(root)
            had = _script_text(pipeline, fs, inner_exec, changed, root, start)
            now = ssh_cgc.hook_start(had, bool(feed), root)
            if now != had:
                scripts[start] = now
            if feed:
                files = dict(files, **ssh_cgc.feed_files(root))
                data['feed-lib'], data['feed-cfg'] = score_feed.library(), feed.encode('utf-8')
        if buttons is not None and not ssh_cgc.buttons_refusal(root):
            gone.update(ssh_cgc.buttons_files(root))
            start = ssh_cgc.start_path(root)
            had = scripts.get(start) or _script_text(pipeline, fs, inner_exec, changed, root, start)
            now = ssh_cgc.hook_buttons(had, buttons, root)
            if now != had:
                scripts[start] = now
            if buttons:
                files = dict(files, **ssh_cgc.buttons_files(root))
                data['buttons-lib'] = buttons_library()
        if config is not None:                          # PAD-2815: with remote access on, house rules can switch its settings
            server = 'sshd' in files
            gone.update(ssh_cgc.house_files(root))
            start = ssh_cgc.start_path(root)
            had = scripts.get(start) or _script_text(pipeline, fs, inner_exec, changed, root, start)
            now = ssh_cgc.hook_house(had, server, root)
            if now != had:
                scripts[start] = now
            if server:
                files = dict(files, **ssh_cgc.house_files(root))
                data['house-lib'] = house_library()
        if modes is not None:
            start = ssh_cgc.start_path(root)
            had = scripts.get(start) or _script_text(pipeline, fs, inner_exec, changed, root, start)
            now = ssh_cgc.hook_modes(had, modes, root)
            if now != had:
                scripts[start] = now
        if files:
            _make_room(pipeline, fs, sum(len(b) + 8192 for b in data.values()))
        staged = {name: fs.stage('f-' + name, b) for name, b in data.items()}
        lines = ssh_cgc.debugfs_commands(files, staged, gone)
        metas = fs.stats(sorted(scripts)) if scripts else {}
        scripts = {path: _meta(metas[path])[1:] + (text,) for path, text in scripts.items()
                   if _plain(path, metas[path])}
        for i, (path, (mode, uid, gid, text)) in enumerate(sorted(scripts.items())):
            lines += ssh_cgc.write_commands(fs.stage('script-%d' % i, text), path, mode, uid, gid)
        if not lines:
            return []
        # rm of what is not there and mkdir of what is complain; _verify decides
        fs.run(lines, write=True)
        _verify(pipeline, fs, files, data, gone, scripts)
    except ExtrasError as e:
        raise RemoteAccessError(str(e)) from None
    finally:
        fs.close()
    if 'sshd' in files:
        pipeline._log('Remote access on (key-only, port 22): this computer can reach the machine and Send to it.',
                      'success')
    elif config is not None:
        pipeline._log("Remote access off: PAD's server and trusted keys are not on the system.", 'success')
    if feed:
        pipeline._log('Score feed on: after each game the machine posts the scores to %s.'
                      % feed.split('\n')[0].partition(' ')[2], 'success')
    if 'buttons-lib' in files:
        pipeline._log('Remote buttons on: Back, Minus, Plus and Enter can be pressed from this computer while the coin '
                      'door is open.' + ('' if 'sshd' in files else ' They need Remote access on too.'), 'success')
    if modes:
        pipeline._log('Custom modes on: the game loads them each time it starts.', 'success')
    return sorted(files.values()) + sorted(scripts)


def _plain(path, stat_out):
    if _meta(stat_out)[0] != 'regular':
        raise RemoteAccessError("This game's start-up script (%s) is not a plain file." % path)
    return True


def _verify(pipeline, fs, files, data, gone, scripts):
    want = {dest: (ssh_cgc.mode_of(name), 0, 0, data[name]) for name, dest in files.items()}
    want.update(scripts)
    left = [p for p in gone.values() if p not in want]
    server = 'sshd' in files
    stats = fs.stats(sorted(want) + left + ([ssh_cgc.SSH_DIR] if server else []))
    for path in left:
        if stats[path]:
            raise RemoteAccessError('Remote access could not be taken off the system completely (%s).' % path)
    for path, (mode, uid, gid, body) in sorted(want.items()):
        back = fs.read(path)
        if (_meta(stats[path]) != ('regular', mode, uid, gid) or back is None
                or hashlib.sha256(back).digest() != hashlib.sha256(body).digest()):
            raise RemoteAccessError('The network files did not read back as written (%s).' % path)
        _note_inode(pipeline, stats[path])
    if server and _meta(stats[ssh_cgc.SSH_DIR]) != ('directory', 0o700, 0, 0):
        raise RemoteAccessError('The trusted keys folder (%s) did not get its private permissions.' % ssh_cgc.SSH_DIR)


# --------------------------------------------------------------------------------------------- the Send record
def collect_record(pipeline, inner_exec, want, game_key, changed, root, written):
    """The build's files, read while the edited partition is still there; :func:`finish_record` stamps them.

    A build with remote access off gets an empty record that says so: a Send then names the real reason."""
    drop_record(pipeline.output_img)
    config = (want or {}).get('config')
    on = bool(config and config['enabled'])
    manifest = dict(maker=ssh_cgc.PLATFORM, game=game_key, source=os.path.basename(pipeline.original_img), files=[],
                    identity={}, remote=dict(enabled=on, public_keys=config['public_keys'] if on else ''))
    folder = remote_send_jjp.set_dir(pipeline.output_img)
    os.makedirs(folder)
    if not on:
        return manifest
    sources = {'%s/%s' % (root.rstrip('/'), rel): host for rel, host in changed.items()}
    fs = _Fs(pipeline, inner_exec)
    try:
        # the script that starts the game always goes along: a Send then takes a feed or the remote buttons off that an
        # earlier one put on
        start = ssh_cgc.start_path(root)
        written = set(written)
        paths = sorted(set(sources) | written | {start})
        for i, path in enumerate(paths):
            stat = pipeline._inner_stat(inner_exec, path)
            kind, mode, uid, gid = _meta(stat)
            if kind != 'regular':
                raise RemoteAccessError('%s in the build is not a plain file, so it cannot be sent.' % path)
            name = 'f%05d' % i
            if path in written:
                body = fs.read(path)
                with open(os.path.join(folder, name), 'wb') as f:
                    f.write(body)
            elif path == start and path not in sources:
                # not a file of this build, and a mapped edit's stage has no data for those: the card's own
                body = _script_text(pipeline, fs, inner_exec, changed, root, path)
                if not body.startswith(b'#!'):
                    raise RemoteAccessError("This game's start-up script (%s) could not be read." % path)
                with open(os.path.join(folder, name), 'wb') as f:
                    f.write(body)
            else:
                shutil.copyfile(sources[path], os.path.join(folder, name))
                with open(os.path.join(folder, name), 'rb') as f:
                    body = f.read()
            manifest['files'].append(remote_send_jjp.manifest_entry(path, name, body, mode, uid, gid))
        for program in ssh_cgc.GAME_PROGRAMS:
            path = '%s/%s' % (root.rstrip('/'), program)
            if path in paths or _meta(pipeline._inner_stat(inner_exec, path))[0] != 'regular':
                continue
            host = fs.host('program')
            pipeline._card_file(inner_exec, path, host)
            with open(host, 'rb') as f:
                manifest['identity'][path] = hashlib.sha1(f.read()).hexdigest()
    finally:
        fs.close()
    return manifest


def finish_record(pipeline, manifest):
    """Once the image is whole: its Send record is stamped with it."""
    if manifest is None:
        drop_record(pipeline.output_img)
        return
    remote_send_jjp.write_set(pipeline.output_img, manifest)
    n = len(manifest['files'])
    if n:
        pipeline._log('Send record written beside the build: a Send to the machine compares %d file%s.'
                      % (n, '' if n == 1 else 's'), 'info')


def drop_record(image):
    """Take away the record of an earlier build at *image* (a folder only PAD writes)."""
    folder = remote_send_jjp.set_dir(image)
    if os.path.isdir(folder):
        shutil.rmtree(folder, ignore_errors=True)
