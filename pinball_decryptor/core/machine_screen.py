"""What a machine's own screen shows, read over remote access: one picture, or a live view (PAD-1467).

David, on seeing the capture that proved the end-to-end Send: "the remote screenshot feature is actually really
useful. can we build that into the network tab too?" and then "or even if we can do a 'screen share' live feed
that would be killer".

A Spike 2 machine draws its screen into the Linux framebuffer ``/dev/fb0``.  Its shape is in
``/sys/class/graphics/fb0``: ``virtual_size`` (on a Godzilla ``1360,1536``: two pages of 768 lines, the game flips
between them), ``bits_per_pixel`` (16: RGB565), ``stride`` (bytes a line), ``pan`` (where the page being shown
starts) and ``modes`` (the size the screen really is).  :func:`capture` reads those and then only the page being
shown; :class:`LiveView` has the machine send that page over and over.  Both only read: nothing on the machine is
changed and the game keeps running.  A frame caught while the game is drawing can show a tear.

PAD-2503: the other machines have no framebuffer to read.  A Jersey Jack, Spooky, Pinball Brothers, Barrels of Fun,
American Pinball or Dutch Pinball game is a window of an X server on the machine, which is asked for the picture
(``x11_screen``); a Spike 3 game draws straight to the display (KMS), and a small program sent as a command reads the
buffer on show (``drm_screen``).  :func:`find` looks at what the machine runs, never at whose machine it is.  Their
live view is a small copy made on the machine, so a picture to keep is read whole (:meth:`LiveView.full`).

On Spike 2 a page is 2 MB.  Measured on a Godzilla LE on 5 GHz with a game running: 1.6 frames a second over the encrypted
connection (the machine's processor is the limit, as for Send to machine), 5 to 6.6 over a plain connection on the
home network.  So the live view uses the plain one, the way Send does for big files (``remote_send.plain_allowed``),
and the encrypted one when that cannot be made.  What crosses in the plain is the picture on the machine's screen.
"""
import io
import re
import time

from . import drm_screen, ssh_card, x11_screen

FB = '/dev/fb0'
SYS = '/sys/class/graphics/fb0'
#: what a machine draws its screen with: the X server's lines (``x11_screen.PROBE``), ``drm`` (``drm_screen.PROBE``),
#: then the framebuffer's five facts, one a line, or ``none``.  PAD-2147: a machine that draws by KMS may have a
#: /dev/fb0 too, but that is the boot console's, never the game's picture
GEOMETRY = (x11_screen.PROBE + drm_screen.PROBE +
            '[ -e %s ] || { echo none; exit 0; }\n'
            'for f in virtual_size bits_per_pixel stride pan; do cat %s/$f 2>/dev/null || echo; done\n'
            'cat %s/modes 2>/dev/null | sed -n 1p\n' % (FB, SYS, SYS))
NO_SCREEN = ("This machine's screen could not be read. Check that the machine is on and its game is running, then "
             'try again.')
UNREADABLE = "This machine's screen could not be read (%s). Check that its game is running, then try again."
#: pictures a second at most from an X server and from a KMS display: enough to follow a game, light on the machine
X11_RATE, DRM_RATE = 15, 10
#: how long a live view waits for a window to come back (the game restarts, or changes its window)
WINDOW_WAIT = 10.0
MAX_BYTES = 64 << 20
#: the live view's own listener on the machine: ports beside Send's, its own pid file, and how long it may run
LIVE_PORTS = (42314, 42315, 42316)
LIVE_PIDFILE = '/var/run/pad-screen.pid'
LIVE_SECONDS = 30 * 60
LIVE_STOP = ("p=$(cat {f} 2>/dev/null); if [ -n \"$p\" ] && tr '\\000' ' ' < /proc/$p/cmdline 2>/dev/null "
             "| grep -q '^nc '; then kill \"$p\" 2>/dev/null; fi; rm -f {f}").format(f=LIVE_PIDFILE)


class ScreenError(Exception):
    """Why there is no picture, in words for the user."""


def offered(mfr):
    """Whether *mfr*'s machines can show their screen here: every one with remote access but Chicago Gaming's."""
    # parity: a Chicago Gaming kernel (3.8) tells only the game itself which buffer the display shows
    return ssh_card.offered(mfr) and getattr(mfr, 'key', '') != 'cgc'


def small_live(mfr):
    """The most pictures a second of *mfr*'s live view where it is half size (:attr:`LiveView.small`), else 0: for
    the page's note."""
    if getattr(mfr, 'key', '') != 'stern':  # parity: dispatch, the other makers' games draw through an X server
        return X11_RATE
    # parity: dispatch, a Spike 2 sends its framebuffer whole and a Spike 3 a small copy
    return DRM_RATE if getattr(mfr, '_era', 'spike2') == 'spike3' else 0


def _pair(text):
    nums = [int(n) for n in re.findall(r'\d+', text or '')]
    return (nums + [0, 0])[:2]


def parse_geometry(text):
    """``dict(width, height, bpp, stride, pan_y)`` from :data:`GEOMETRY`'s answer.  *height* is the screen's own
    (from ``modes``, ``U:1360x768p-60``), not the taller virtual one; without a usable mode line it is the
    virtual height, halved when that is two pages."""
    lines = [l.strip() for l in (text or '').splitlines()]
    if not lines or lines[0] == 'none':
        raise ScreenError(NO_SCREEN)
    lines += [''] * 5
    vw, vh = _pair(lines[0])
    bpp = _pair(lines[1])[0]
    stride = _pair(lines[2])[0]
    pan_y = _pair(lines[3])[1]
    mode = re.search(r'(\d+)x(\d+)', lines[4])
    if not vw or not vh or bpp not in (16, 24, 32):
        raise ScreenError("This machine's screen is in a form this app does not read (%s, %s bits a pixel)."
                          % (lines[0] or 'no size', lines[1] or '?'))
    width, height = vw, vh
    if mode and int(mode.group(1)) == vw and 0 < int(mode.group(2)) <= vh:
        height = int(mode.group(2))
    elif vh % 2 == 0 and pan_y == vh // 2:
        height = vh // 2
    stride = stride or vw * bpp // 8
    if pan_y + height > vh:
        pan_y = 0
    return dict(width=width, height=height, bpp=bpp, stride=stride, pan_y=pan_y)


def frame_bytes(geo):
    return geo['stride'] * geo['height']


def to_image(raw, geo):
    """One page of framebuffer *raw* (``height`` lines of ``stride`` bytes) as a PIL RGB image."""
    import numpy as np
    from PIL import Image
    w, h, bpp, stride = geo['width'], geo['height'], geo['bpp'], geo['stride']
    need = stride * h
    if len(raw) < need:
        raise ScreenError('The machine sent %d of the %d bytes of its screen; try again.' % (len(raw), need))
    lines = np.frombuffer(raw[:need], dtype=np.uint8).reshape(h, stride)[:, :w * bpp // 8]
    if bpp == 16:
        px = lines.reshape(h, w, 2)
        v = px[:, :, 0].astype(np.uint16) | (px[:, :, 1].astype(np.uint16) << 8)
        rgb = np.dstack([((v >> 11) & 31).astype(np.uint16) * 255 // 31, ((v >> 5) & 63).astype(np.uint16) * 255 // 63,
                         (v & 31).astype(np.uint16) * 255 // 31])
    else:
        px = lines.reshape(h, w, bpp // 8)
        # stored blue, green, red; a KMS buffer may be the other way round
        rgb = px[:, :, :3] if geo.get('order') == 'rgb' else px[:, :, 2::-1]
    return Image.fromarray(np.ascontiguousarray(rgb).astype(np.uint8), 'RGB')


def encode(raw, geo, kind='PNG', quality=80):
    """The picture's file bytes: a PNG to keep, or a JPEG (a live frame: a tenth of the size, made in a moment)."""
    out = io.BytesIO()
    if kind == 'JPEG':
        to_image(raw, geo).save(out, 'JPEG', quality=quality)
    else:
        to_image(raw, geo).save(out, 'PNG')
    return out.getvalue()


def _text(answer):
    return answer[1] if isinstance(answer, tuple) else answer


def _bytes_of(machine, command, timeout=60, most=MAX_BYTES):
    """A command's output as bytes (``SshMachine.sh`` answers text): its own session on the machine's connection."""
    if hasattr(machine, 'raw'):                                 # a stand-in machine (tests)
        return machine.raw(command)
    chan = machine.t.open_session()
    try:
        chan.settimeout(timeout)
        chan.exec_command(command)
        chan.shutdown_write()
        out = io.BytesIO()
        while out.tell() < most:
            got = chan.recv(1 << 16)
            if not got:
                break
            out.write(got)
        return out.getvalue()
    finally:
        chan.close()


def find(machine):
    """What *machine* draws its screen with: ``dict(x11=..., drm=bool, fb=its answer's framebuffer lines)``."""
    lines = (_text(machine.sh(GEOMETRY, timeout=30)) or '').splitlines()
    ours = ('x11', 'drm', 'socket', 'server', 'auth')
    kinds = [l.split(' ', 1)[0].strip() for l in lines]
    return dict(x11=x11_screen.parse_probe('\n'.join(lines)) if 'x11' in kinds else None, drm='drm' in kinds,
                fb='\n'.join(l for l, k in zip(lines, kinds) if k not in ours))


def geometry(machine):
    return parse_geometry(find(machine)['fb'])


class _X11:
    """Pictures from the machine's X server, over a channel of the remote access connection."""

    def __init__(self, machine, found):
        opens = getattr(machine, 'open_socket', None) or (lambda path: x11_screen.open_socket(machine.t, path))
        self.screen = x11_screen.connect(opens, found['x11'])
        self._next = 0.0

    def full(self):
        return self._wait(self.screen.full)

    def frame(self):
        """The next small picture, no sooner than :data:`X11_RATE` allows; None when the server has gone."""
        time.sleep(max(0.0, self._next - time.monotonic()))
        self._next = time.monotonic() + 1.0 / X11_RATE
        try:
            return self._wait(self.screen.shrunk)
        except (x11_screen.X11Closed, OSError):
            return None

    def _wait(self, read):
        until = time.monotonic() + WINDOW_WAIT
        while True:
            try:
                return read()
            except (x11_screen.X11Closed, OSError):
                raise
            except x11_screen.X11Error:                         # a window closed under it, or none is up yet
                if time.monotonic() > until:
                    raise
                time.sleep(0.25)

    def close(self):
        self.screen.close()


class _Drm:
    """Pictures from a display drawn by KMS: ``drm_screen``'s program, run on the machine as one command."""

    def __init__(self, machine, live=True):
        self._machine, self._chan = machine, None
        if live:
            self._open(drm_screen.command(x11_screen.LIVE_SIDE, DRM_RATE, LIVE_SECONDS))

    def _open(self, command):
        self._chan = self._machine.t.open_session()
        self._chan.settimeout(30)
        self._chan.exec_command(command)
        self._chan.shutdown_write()

    def _read(self, n):
        buf = bytearray()
        while len(buf) < n:
            got = self._chan.recv(min(1 << 18, n - len(buf)))
            if not got:
                break
            buf += got
        return bytes(buf)

    def frame(self):
        return drm_screen.read_frame(self._read)

    def full(self):
        one = _Drm(self._machine, live=False)                   # beside the live one, which goes on
        try:
            one._open(drm_screen.command(WHOLE))
            got = one.frame()
        finally:
            one.close()
        if got is None:
            raise drm_screen.DrmError('it stopped sending')
        return got

    def close(self):
        if self._chan is not None:
            self._chan.close()


#: a longest side no display has: the picture is sent as it is
WHOLE = 1 << 15
_READ_ERRORS = (x11_screen.X11Error, drm_screen.DrmError, OSError)


def _source(machine, found, live=True):
    """What to read pictures from (:class:`_X11` or :class:`_Drm`), with its first picture (small when *live*);
    None when the machine has only a framebuffer."""
    why = None
    for kind in ('x11', 'drm'):
        if not found[kind]:
            continue
        feed = None
        try:
            feed = _X11(machine, found) if kind == 'x11' else _Drm(machine, live)
            first = feed.frame() if live else feed.full()
            if first is not None:
                return feed, first
            why = why or 'it stopped sending'
        except _READ_ERRORS as e:
            why = why or str(e) or type(e).__name__
        if feed is not None:
            feed.close()
    if why:
        raise ScreenError(UNREADABLE % why)
    return None


def _page_command(geo):
    """The shell words that write the page being shown, read where ``pan`` says it is at that moment."""
    return ('p=$(cat %s/pan 2>/dev/null); p=${p#*,}; case "$p" in ""|*[!0-9]*) p=0 ;; esac; '
            'dd if=%s bs=%d skip=$p count=%d 2>/dev/null' % (SYS, FB, geo['stride'], geo['height']))


def capture(machine):
    """``(png bytes, width, height)`` of what *machine* (a connected ``remote_send`` machine) shows now."""
    found = find(machine)
    got = _source(machine, found, live=False)
    if got:
        feed, (raw, geo) = got
        feed.close()
    else:
        geo = parse_geometry(found['fb'])
        raw = _bytes_of(machine, _page_command(geo))
    return encode(raw, geo), geo['width'], geo['height']


class LiveView:
    """The machine's screen, page after page, until :meth:`close`.

    ``LiveView(machine).frames()`` yields each page's raw bytes (:func:`encode` makes the picture).  The machine
    runs one small shell loop that writes the shown page again and again; when the reader stops reading, the loop
    waits, so the reader sets the pace and a slow page never piles frames up.  It ends when this side closes, and
    by itself after :data:`LIVE_SECONDS` if this side went away without saying so.

    ``geo`` is the shape of the page :meth:`read` gave last.  On a machine read through its X server or its KMS
    display the pages are small copies, and :meth:`full` reads a whole one."""

    def __init__(self, machine, plain=None, log=None):
        from . import remote_send
        self.machine = machine
        self.plain = False
        self._sock = self._chan = self._feed = self._first = None
        self._ends = time.monotonic() + LIVE_SECONDS
        found = find(machine)
        got = _source(machine, found)
        if got:
            self._feed, self._first = got
            self.geo = self._first[1]
            self.size = frame_bytes(self.geo)
            return
        self.geo = parse_geometry(found['fb'])
        self.size = frame_bytes(self.geo)
        self._log = log or (lambda *a, **k: None)
        loop = 'while :; do %s || break; done' % _page_command(self.geo)
        # PAD-1465's rule for a Send's plain lanes holds here too: only on this computer's own network
        want_plain = ((remote_send.plain_allowed() and remote_send._home_network(getattr(machine, 'host', '')))
                      if plain is None else plain)
        if want_plain and not hasattr(machine, 'raw'):
            try:
                self._open_plain(loop)
                self.plain = True
            except (OSError, ScreenError) as e:
                self._log('The live view uses the encrypted connection (slower): the plain one could not be made '
                          '(%s).' % (str(e) or type(e).__name__), 'info')
        if not self.plain:
            self._open_encrypted(loop)

    def _open_plain(self, loop):
        import socket
        port = None
        for cand in LIVE_PORTS:
            rc, out = self.machine.sh(
                # the timer stops only the listener it was started for: a later live view has another pid
                '%s; ( %s ) 2>/dev/null </dev/null | nc -l -p %d >/dev/null 2>&1 & p0=$!; echo $p0 > %s; '
                '( sleep %d; [ "$(cat %s 2>/dev/null)" = "$p0" ] && { %s; } ) >/dev/null 2>&1 </dev/null & sleep 1; '
                'kill -0 "$p0" 2>/dev/null && echo listening'
                % (LIVE_STOP, loop, cand, LIVE_PIDFILE, LIVE_SECONDS, LIVE_PIDFILE, LIVE_STOP),
                timeout=30, check=False)
            if rc == 0 and 'listening' in out:
                port = cand
                break
        if port is None:
            self.machine.sh(LIVE_STOP, timeout=20, check=False)
            raise ScreenError('the machine could not listen')
        try:
            self._sock = socket.create_connection((self.machine.host, port), timeout=8)
            self._sock.settimeout(20)
        except OSError:
            self.machine.sh(LIVE_STOP, timeout=20, check=False)
            raise

    def _open_encrypted(self, loop):
        if hasattr(self.machine, 'raw'):                        # a stand-in machine (tests): one page at a time
            return
        self._chan = self.machine.t.open_session()
        self._chan.settimeout(30)
        self._chan.exec_command(loop)
        self._chan.shutdown_write()

    def _recv(self, n):
        if self._sock is not None:
            return self._sock.recv(n)
        if self._chan is not None:
            return self._chan.recv(n)
        return b''

    def read(self):
        """The next page's raw bytes, or ``None`` when the machine's side has ended."""
        if self._feed is not None:
            got, self._first = self._first, None
            if got is None:
                if time.monotonic() > self._ends:
                    return None
                try:
                    got = self._feed.frame()
                except _READ_ERRORS as e:
                    raise ScreenError(UNREADABLE % (str(e) or type(e).__name__))
            if got is None:
                return None
            raw, self.geo = got
            self.size = frame_bytes(self.geo)
            return raw
        if self._sock is None and self._chan is None:
            if hasattr(self.machine, 'raw'):
                return self.machine.raw(_page_command(self.geo)) or None
            return None
        buf = bytearray()
        while len(buf) < self.size:
            got = self._recv(min(1 << 18, self.size - len(buf)))
            if not got:
                return None
            buf += got
        return bytes(buf)

    @property
    def small(self):
        """Whether the pages are small copies of the screen."""
        return self._feed is not None

    def full(self):
        """``(raw, geo)`` of the whole screen now, for a picture to keep; None when the pages are whole already."""
        if self._feed is None:
            return None
        try:
            return self._feed.full()
        except _READ_ERRORS as e:
            raise ScreenError(UNREADABLE % (str(e) or type(e).__name__))

    def frames(self):
        while True:
            raw = self.read()
            if raw is None:
                return
            yield raw

    def close(self):
        for thing in (self._sock, self._chan, self._feed):
            if thing is not None:
                try:
                    thing.close()
                except Exception:                               # noqa: BLE001 - closing, nothing to report
                    pass
        was_plain, self._sock, self._chan = self._sock is not None, None, None
        if was_plain:
            try:
                self.machine.sh(LIVE_STOP, timeout=20, check=False)
            except Exception:                                   # noqa: BLE001 - the connection may be gone already
                pass


def frame_rate(times, now=None):
    """Frames a second over the last few seconds of *times* (monotonic stamps of frames shown)."""
    now = time.monotonic() if now is None else now
    recent = [t for t in times if now - t <= 4.0]
    if len(recent) < 2:
        return 0.0
    return (len(recent) - 1) / max(recent[-1] - recent[0], 1e-6)


def save_recording(frames, fps, path):
    """Save live-view *frames* (JPEG bytes, in order) as a video at *path*: an MP4 through ffmpeg when the app has
    one, else (or for a ``.gif`` name) an animated GIF at half size.  Returns 'MP4 video' or 'animated GIF'."""
    import subprocess
    from PIL import Image
    if not frames:
        raise ScreenError('There is nothing recorded.')
    fps = max(1.0, min(float(fps), 30.0))
    ffmpeg = None
    if not str(path).lower().endswith('.gif'):
        try:
            from .audio import find_ffmpeg
            ffmpeg = find_ffmpeg()
        except Exception:                                   # noqa: BLE001 - no ffmpeg: the GIF it is
            ffmpeg = None
    if ffmpeg:
        proc = subprocess.run(
            [ffmpeg, '-y', '-loglevel', 'error', '-f', 'image2pipe', '-framerate', '%.3f' % fps, '-c:v', 'mjpeg',
             '-i', '-', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-vf', 'scale=trunc(iw/2)*2:trunc(ih/2)*2',
             str(path)], input=b''.join(frames), capture_output=True)
        if proc.returncode == 0:
            return 'MP4 video'
        if not str(path).lower().endswith('.mp4'):
            raise ScreenError('The video could not be made: %s' % proc.stderr.decode(errors='replace')[-200:])
        path = str(path)[:-4] + '.gif'
    images = []
    for data in frames:
        im = Image.open(io.BytesIO(data)).convert('RGB')
        images.append(im.resize((im.width // 2, im.height // 2)).quantize(128))
    images[0].save(str(path), save_all=True, append_images=images[1:], duration=int(1000 / fps), loop=0)
    return 'animated GIF'
