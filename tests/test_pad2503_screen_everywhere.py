"""PAD-2503: the Machine screen on machines without a framebuffer to read: an X server's picture
(core/x11_screen.py), a KMS display's (core/drm_screen.py), and the Network tab's live view of either."""
import io
import json
import shutil
import socket
import struct
import subprocess
import threading
import time

import pytest

from pinball_decryptor.core import drm_screen as DS, machine_screen as MS, x11_screen as XS
from tests.webui_harness import web_app

COOKIE = bytes(range(16))
ROOT, WINDOW, VISUAL = 0x100, 0x200, 0x21
RED, BLUE = b'\0\0\xff\0', b'\xff\0\0\0'


class XServer:
    """Enough of an X server for the reader: a root window of *size*, a game window on it, RENDER."""

    def __init__(self, size=(1920, 1080), cookie=COOKIE, window=(1280, 720), render=True, depths=(24, 16)):
        self.size, self.cookie, self.window, self.render, self.depths = size, cookie, window, render, depths
        self.pixmaps, self.asked, self.opened, self.composites = {}, [], 0, 0

    def open_socket(self, path):
        self.opened += 1
        ours, theirs = socket.socketpair()
        ours.settimeout(10)
        threading.Thread(target=self._serve, args=(theirs,), daemon=True).start()
        return ours

    def _serve(self, s):
        try:
            with s:
                self._talk(s)
        except (OSError, EOFError):
            pass

    def picture(self, wid, w, h):
        if wid in self.pixmaps and self.pixmaps[wid][2] == 16:
            return b'\x00\xf8' * (w * h)
        return (BLUE if wid == WINDOW else RED) * (w * h)

    @staticmethod
    def _read(s, n):
        b = b''
        while len(b) < n:
            got = s.recv(n - len(b))
            if not got:
                raise EOFError
            b += got
        return b

    def _talk(self, s):
        nlen, dlen = struct.unpack('<4x2x2H2x', self._read(s, 12))[-2:]
        self._read(s, (nlen + 3) & ~3)
        if self._read(s, (dlen + 3) & ~3)[:dlen] != self.cookie:
            why = b'No protocol specified\n\0\0'
            s.sendall(struct.pack('<BBHHH', 0, 22, 11, 0, len(why) // 4) + why)
            return
        w, h = self.size
        formats = b''.join(struct.pack('<BBB5x', d, 16 if d == 16 else 32, 32) for d in self.depths)
        depths = struct.pack('<BxH4x', 24, 1) + struct.pack('<IBBHIII4x', VISUAL, 4, 8, 256, 0xff0000, 0xff00, 0xff)
        depths += struct.pack('<BxH4x', 16, 0) if 16 in self.depths else b''
        screen = struct.pack('<IIIII6HIBBBB', ROOT, 0, 0, 0, 0, w, h, 0, 0, 0, 0, VISUAL, 0, 0, 24,
                             len(self.depths))
        body = struct.pack('<IIIIHHBBBBBBBB4x', 1, 0x400000, 0x1fffff, 0, 4, 0xffff, 1, len(self.depths), 0, 0, 32, 32,
                           8, 255) + b'fake' + formats + screen + depths
        s.sendall(struct.pack('<BxHHH', 1, 11, 0, len(body) // 4) + body)
        seq = 0
        while True:
            op, data, n = struct.unpack('<BBH', self._read(s, 4))
            body = self._read(s, 4 * n - 4)
            seq += 1
            self.asked.append((op, data))

            def answer(head=b'', extra=b'', d=0):
                extra += b'\0' * (-len(extra) % 4)
                s.sendall(struct.pack('<BBHI', 1, d, seq, len(extra) // 4) + head.ljust(24, b'\0') + extra)

            def error(code):
                s.sendall(struct.pack('<BBHIHB21x', 0, code, seq, 0, data, op))
            if op == 15:
                kids = [WINDOW] if self.window else []
                answer(extra=struct.pack('<%dI' % len(kids), *kids))
            elif op == 3:
                answer(struct.pack('<IHxxxxxxxxxxxxB', VISUAL, 1, 2))
            elif op == 14:
                wid, = struct.unpack('<I', body)
                size = self.size if wid == ROOT else self.window
                if not size:
                    error(9)
                else:
                    answer(struct.pack('<IhhHH', ROOT, 0, 0, *size), d=24)
            elif op == 53:
                pid, _root, pw, ph = struct.unpack('<IIHH', body)
                self.pixmaps[pid] = (pw, ph, data)
            elif op == 98:
                answer(struct.pack('<BB', self.render, 139))
            elif op == 73:
                wid, _x, _y, iw, ih, _mask = struct.unpack('<IhhHHI', body)
                answer(extra=self.picture(wid, iw, ih))
            elif op == 139 and data == 0:
                answer(struct.pack('<II', 0, 11))
            elif op == 139 and data == 1:
                fs = struct.pack('<IBBxxHHHHHHHHI', 71, 1, 24, 16, 255, 8, 255, 0, 255, 0, 0, 0)
                fs += struct.pack('<IBBxxHHHHHHHHI', 72, 1, 16, 11, 31, 5, 63, 0, 31, 0, 0, 0)
                answer(struct.pack('<IIIII', 2, 1, 1, 1, 0),
                       fs + struct.pack('<II', 1, 71) + struct.pack('<BxHxxxx', 24, 1) + struct.pack('<II', VISUAL, 71))
            elif op == 139 and data == 8:
                self.composites += 1
            elif op == 43:
                answer()


def _entry(name, value):
    f = lambda b: struct.pack('>H', len(b)) + b                              # noqa: E731
    return b'\1\0' + f(b'host') + f(b'0') + f(name) + f(value)


def _probe(server='Xorg :0', path='/tmp/.X11-unix/X0'):
    lines = ['x11', 'socket ' + path]
    if server:
        lines.append('server %s %s' % (server.split()[0], '/usr/bin/' + server))
    return '\n'.join(lines + ['auth ' + _entry(XS.MIT, COOKIE).hex(), 'none']) + '\n'


class PC:
    """A connected machine that is a PC with an X server."""

    def __init__(self, x=None, server='Xorg :0'):
        self.x, self.server, self.closed = x or XServer(), server, False

    def sh(self, script, timeout=30, check=True):
        return _probe(self.server)

    def open_socket(self, path):
        return self.x.open_socket(path)

    def close(self):
        self.closed = True


def _colour(raw, geo):
    return MS.to_image(raw, geo).getpixel((geo['width'] // 2, geo['height'] // 2))


# ------------------------------------------------------------------------------------------------ the X server
def test_the_cookies_of_an_xauthority_file():
    other = bytes(16)
    data = _entry(XS.MIT, COOKIE) + _entry(b'XDM-AUTHORIZATION-1', b'x' * 8) + _entry(XS.MIT, other)
    assert XS.cookies(data) == [COOKIE, other]
    assert XS.cookies(data[:-3]) == [COOKIE] and XS.cookies(b'') == []        # one cut short is left out


def test_what_the_machine_says_it_runs():
    got = XS.parse_probe(_probe())
    assert got == dict(displays=[('/tmp/.X11-unix/X0', False)], cookies=[COOKIE])
    assert XS.parse_probe(_probe('Xwayland :0 -rootless'))['displays'][0][1] is True
    assert XS.parse_probe(_probe(None))['displays'][0][1] is None             # no server seen: not known
    assert XS.parse_probe(_probe('Xorg -nolisten tcp'))['displays'][0][1] is False


def test_the_first_cookie_that_is_let_in_is_used():
    x = XServer()
    found = dict(displays=[('/tmp/.X11-unix/X0', False)], cookies=[bytes(16), COOKIE])
    XS.connect(x.open_socket, found).close()
    assert x.opened == 2
    with pytest.raises(XS.X11Error, match='No protocol specified'):
        XS.connect(x.open_socket, dict(found, cookies=[b'\1' * 16]))


def test_a_picture_is_whole_and_a_live_one_small():
    m = PC()
    png, w, h = MS.capture(m)
    assert (w, h) == (1920, 1080) and png[:4] == b'\x89PNG' and not m.x.pixmaps
    view = MS.LiveView(m)
    raw = view.read()
    assert view.small and (view.geo['width'], view.geo['height'], view.geo['bpp']) == (960, 540, 16)
    assert len(raw) == view.size == MS.frame_bytes(view.geo) and _colour(raw, view.geo) == (255, 0, 0)
    assert view.read() and len(m.x.pixmaps) == 1 and m.x.composites == 2      # the copy is made once, drawn each time
    raw, geo = view.full()
    assert (geo['width'], geo['height']) == (1920, 1080) and view.geo['width'] == 960
    view.close()


@pytest.mark.parametrize('server', ['Xwayland :0 -rootless', None])
def test_only_a_plain_server_is_given_a_16_bit_copy(server):
    """A 16-bit pixmap takes a software Xwayland down, and the game with it."""
    m = PC(server=server)
    view = MS.LiveView(m)
    view.read()
    view.close()
    assert [p[2] for p in m.x.pixmaps.values()] == [24]
    assert view.geo['bpp'] == 32 and view.geo['width'] == 960


def test_a_rootless_server_is_read_by_its_window():
    m = PC(server='Xwayland :0 -rootless')
    raw, geo = MS.LiveView(m).full()
    assert (geo['width'], geo['height']) == (1280, 720) and _colour(raw, geo) == (0, 0, 255)


def test_no_window_is_the_root_only_where_the_server_may_have_one(monkeypatch):
    monkeypatch.setattr(MS, 'WINDOW_WAIT', 0.1)
    assert MS.capture(PC(XServer(window=None), server=None))[1:] == (1920, 1080)
    with pytest.raises(MS.ScreenError, match='no window is on show'):
        MS.capture(PC(XServer(window=None), server='Xwayland :0 -rootless'))


def test_a_server_that_cannot_shrink_sends_the_picture_whole():
    view = MS.LiveView(PC(XServer(render=False)))
    view.read()
    assert (view.geo['width'], view.geo['bpp']) == (1920, 32)


def test_live_pictures_keep_to_the_rate(monkeypatch):
    monkeypatch.setattr(MS, 'X11_RATE', 20)
    view = MS.LiveView(PC(XServer(size=(320, 240))))
    t = time.monotonic()
    for _ in range(9):
        view.read()
    assert time.monotonic() - t >= 0.35


def test_the_probe_is_a_shell_script_that_runs():
    sh = shutil.which('sh')
    if not sh:
        pytest.skip('no sh')
    got = subprocess.run([sh, '-n'], input=MS.GEOMETRY.encode(), capture_output=True)
    assert got.returncode == 0, got.stderr


def test_a_channel_to_a_socket_is_opened_as_openssh_names_it():
    paramiko = pytest.importorskip('paramiko')
    kinds = []

    class Server(paramiko.ServerInterface):
        allow = True

        def check_auth_none(self, username):
            return paramiko.AUTH_SUCCESSFUL

        def check_channel_request(self, kind, chanid):
            kinds.append(kind)
            return paramiko.OPEN_SUCCEEDED if self.allow else paramiko.OPEN_FAILED_CONNECT_FAILED
    a, b = socket.socketpair()
    far, near = paramiko.Transport(b), paramiko.Transport(a)
    try:
        far.add_server_key(paramiko.ECDSAKey.generate())
        srv = Server()
        far.start_server(threading.Event(), srv)
        near.start_client(timeout=20)
        near.auth_none('root')
        chan = XS.open_socket(near, '/tmp/.X11-unix/X0')
        other = far.accept(10)
        chan.sendall(b'l' * 100000)
        got = b''
        while len(got) < 100000:
            got += other.recv(1 << 16)
        other.sendall(b'back')
        assert chan.recv(10) == b'back' and kinds == ['direct-streamlocal@openssh.com']
        srv.allow = False
        with pytest.raises(XS.X11Error, match='did not open /tmp/.X11-unix/X1'):
            XS.open_socket(near, '/tmp/.X11-unix/X1')
    finally:
        near.close()
        far.close()


# ------------------------------------------------------------------------------------------------ the KMS display
def test_the_kms_programs_pictures():
    raw = RED * 6
    s = io.BytesIO(b'frame 3 2 32 12 bgr\n' + raw + b'frame 3 2 32 12 rgb\n' + raw)
    one, geo = DS.read_frame(s.read)
    assert one == raw and _colour(one, geo) == (255, 0, 0)
    assert _colour(*DS.read_frame(s.read)) == (0, 0, 255)                     # the other order of colours
    assert DS.read_frame(s.read) is None
    with pytest.raises(DS.DrmError, match='nothing is on its display'):
        DS.read_frame(io.BytesIO(b'none nothing is on its display\n').read)
    with pytest.raises(DS.DrmError, match='no Python'):
        DS.read_frame(io.BytesIO(b'none no-python\n').read)
    with pytest.raises(DS.DrmError, match='something else'):
        DS.read_frame(io.BytesIO(b'Welcome\n').read)


def test_the_kms_program_is_python_and_one_shell_word():
    compile(DS.READER, 'reader', 'exec')
    sh = shutil.which('sh')
    if not sh:
        pytest.skip('no sh')
    got = subprocess.run([sh, '-n'], input=DS.command(960, 10, 60).encode(), capture_output=True)
    assert got.returncode == 0, got.stderr


# ------------------------------------------------------------------------------------------------ in the app
def test_who_is_offered_the_screen(monkeypatch):
    from pinball_decryptor.core import registry
    registry.load_plugins()
    stern = next(m for m in registry.all_manufacturers() if m.key == 'stern')
    monkeypatch.setattr(stern, '_era', 'spike2')         # whatever era the test before this one left it on
    offered = {m.key: MS.offered(m) for m in registry.all_manufacturers()}
    assert all(offered[k] for k in ('stern', 'jjp', 'spooky', 'pb', 'bof', 'ap', 'dp')), offered
    assert not offered['cgc'] and not offered['williams']


def test_a_picture_saved_from_a_small_live_view_is_whole(tmp_path, monkeypatch):
    from PIL import Image
    from pinball_decryptor.core import remote_send
    with web_app(tmp_path, mfr='jjp') as w:
        svc = w.window.service('network')
        w.run(svc.on_show)
        w.call('network.set_address', '192.168.1.40')
        monkeypatch.setattr(remote_send, 'connect', lambda address: PC())

        def wait(done):
            for _ in range(500):
                w.drain()
                if done(w.state('network')):
                    return w.state('network')
                time.sleep(0.02)
            raise AssertionError(json.dumps({k: str(v) for k, v in w.state('network').items() if 'screen' in k}))
        assert w.state('network')['screen_small'] == 15
        assert w.call('network.start_live')
        got = svc.live_frame(0, 5.0)
        assert Image.open(io.BytesIO(got[1])).size == (960, 540)
        out = tmp_path / 'kept.png'
        monkeypatch.setattr(w.window, 'ask_save', lambda *a, **k: str(out))
        assert w.call('network.save_screen')
        assert Image.open(out).size == (1920, 1080)
        w.call('network.stop_live')
        st = wait(lambda s: not s.get('screen_live'))
        assert Image.open(st['screen_path']).size == (1920, 1080)
