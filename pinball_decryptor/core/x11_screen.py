"""The picture on a machine whose game draws through an X server, read over remote access (PAD-2503).

Jersey Jack, Spooky, Pinball Brothers, American Pinball and Dutch Pinball machines are PCs: the game is a window of
an X server on the machine.  X is a protocol over a socket, so nothing needs to go on the card: this computer opens
the X server's own socket (``/tmp/.X11-unix/X0``) through the remote access connection and asks for the picture
itself.  Both servers a machine may have (PAD's dropbear, the maker's OpenSSH) can open a socket for a login;
paramiko has no call for it, hence :func:`open_socket`.

A 1920x1080 screen is 8 MB.  :meth:`Screen.shrunk` has the X server draw a small copy first (the RENDER
extension) and only that is sent: 1 MB, or 2 MB from Xwayland.  Everything here only reads: the copy is drawn in memory of this
connection's own, which the server frees when the connection closes.
"""
import struct
import threading

#: an X server that may draw no root window: each window has a picture of its own (sway runs one for X games)
ROOTLESS = 'Xwayland'
MIT = b'MIT-MAGIC-COOKIE-1'
#: the longest side of a shrunk picture
LIVE_SIDE = 960
_GET_ATTRIBUTES, _GET_GEOMETRY, _QUERY_TREE, _GET_FOCUS, _CREATE_PIXMAP, _FREE_PIXMAP, _GET_IMAGE, _QUERY_EXT = (
    3, 14, 15, 43, 53, 54, 73, 98)
_INCLUDE_INFERIORS = 1


class X11Error(Exception):
    """The X server gave no picture; the text says why."""


class X11Closed(X11Error):
    """The connection to the X server is over."""


class NoWindow(X11Error):
    """Nothing is on show just now (the game is starting, or between two of its windows)."""


# ------------------------------------------------------------------------------------------------ the connection
def open_socket(t, path, timeout=10):
    """A channel of the paramiko transport *t* joined to the unix socket *path* on the machine
    (``direct-streamlocal@openssh.com``).  :class:`X11Error` when the machine can't open it."""
    from paramiko import Message
    from paramiko.channel import Channel
    from paramiko.common import cMSG_CHANNEL_OPEN
    window, packet = 1 << 21, 1 << 15
    # as Transport.open_channel does it, which can only send the bodies of the kinds it knows
    with t.lock:
        chanid = t._next_channel()
        m = Message()
        m.add_byte(cMSG_CHANNEL_OPEN)
        m.add_string('direct-streamlocal@openssh.com')
        m.add_int(chanid)
        m.add_int(window)
        m.add_int(packet)
        m.add_string(path)
        m.add_string('')
        m.add_int(0)
        chan = Channel(chanid)
        t._channels.put(chanid, chan)
        t.channel_events[chanid] = event = threading.Event()
        t.channels_seen[chanid] = True
        chan._set_transport(t)
        chan._set_window(window, packet)
    t._send_user_message(m)
    event.wait(timeout)
    if not event.is_set() or not t.is_active() or t._channels.get(chanid) is None:
        raise X11Error('the machine did not open %s' % path)
    chan.settimeout(timeout)
    return chan


def cookies(data):
    """The MIT cookies in the bytes of an ``.Xauthority`` file, in its order."""
    out, at = [], 0

    def field():
        nonlocal at
        n, = struct.unpack_from('>H', data, at)
        at += 2 + n
        if at > len(data):
            raise struct.error
        return data[at - n:at]
    try:
        while at + 2 <= len(data):
            at += 2                                             # the family
            field(), field()                                    # the address, the display's number
            name, value = field(), field()
            if name == MIT and value and value not in out:
                out.append(value)
    except struct.error:
        pass                                                    # cut short: what was whole counts
    return out


def _pad(b):
    return b + b'\0' * (-len(b) % 4)


class Screen:
    """An X server's screen over *chan* (anything with ``sendall``, ``recv`` and ``close``).  *rootless*: whether
    each window has a picture of its own and the root has none; None when that is not known."""

    def __init__(self, chan, cookie=b'', rootless=False):
        self.chan, self.rootless = chan, rootless
        self._seq = self._ids = 0
        self._small = None                                      # the small copy: _make_small's dict
        self._formats_read, self._render_is = False, None
        name = MIT if cookie else b''
        chan.sendall(struct.pack('<BxHHHHxx', 0x6c, 11, 0, len(name), len(cookie)) + _pad(name) + _pad(cookie))
        head = self._read(8)
        body = self._read(struct.unpack('<H', head[6:8])[0] * 4)
        if head[0] != 1:
            why = body[:head[1]].decode('latin-1').strip() if head[0] == 0 else ''
            raise X11Error('the X server let nobody in%s' % (' (%s)' % why if why else ''))
        self._setup(body)

    def _setup(self, b):
        self._id_base, self._id_mask = struct.unpack_from('<II', b, 4)
        vendor, = struct.unpack_from('<H', b, 16)
        nformats = b[21]
        if b[22] != 0:
            raise X11Error('the X server is big-endian')
        at = 32 + ((vendor + 3) & ~3)
        #: depth -> (bits a pixel, bits a line is padded to)
        self.formats = {b[at + 8 * i]: (b[at + 8 * i + 1], b[at + 8 * i + 2]) for i in range(nformats)}
        at += 8 * nformats
        self.root, = struct.unpack_from('<I', b, at)
        self.visual, = struct.unpack_from('<I', b, at + 32)
        self.depth, ndepths = b[at + 38], b[at + 39]
        at += 40
        self.depths, self._masks = set(), {}
        for _ in range(ndepths):
            depth, nvisuals = b[at], struct.unpack_from('<H', b, at + 2)[0]
            self.depths.add(depth)
            at += 8
            for _ in range(nvisuals):
                vid, = struct.unpack_from('<I', b, at)
                self._masks[vid] = struct.unpack_from('<III', b, at + 8)
                at += 24

    # ---- the wire
    def _read(self, n):
        buf = bytearray()
        while len(buf) < n:
            got = self.chan.recv(min(n - len(buf), 1 << 18))
            if not got:
                raise X11Closed('the X server closed the connection')
            buf += got
        return bytes(buf)

    def _send(self, op, data, body=b''):
        self.chan.sendall(struct.pack('<BBH', op, data, 1 + len(body) // 4) + body)
        self._seq = (self._seq + 1) & 0xffff

    def _ask(self, op, data, body=b''):
        """Send a request that has an answer; ``(head, extra)`` of it.  An error of an earlier request sent since
        the last answer is raised here too, once this one's own answer is out of the way."""
        self._send(op, data, body)
        want, error = self._seq, None
        while True:
            head = self._read(32)
            mine = struct.unpack('<H', head[2:4])[0] == want
            if head[0] == 0:
                error = error or X11Error('X error %d on request %d.%d'
                                          % (head[1], head[10], struct.unpack('<H', head[8:10])[0]))
            elif head[0] == 1 or head[0] & 0x7f == 35:          # an answer; a generic event carries more as well
                extra = self._read(struct.unpack('<I', head[4:8])[0] * 4)
                if head[0] == 1 and mine and error is None:
                    return head, extra
            if mine and head[0] <= 1:
                raise error or X11Error('no answer')

    def _new_id(self):
        self._ids += 1
        return self._id_base | (self._ids & self._id_mask)

    # ---- what to read
    def window(self):
        """``(id, width, height, depth, visual)`` of what holds the picture: the root window, which shows
        everything on it, or under a rootless server the biggest window on show."""
        if self.rootless is False:
            return self._root()
        _, tree = self._ask(_QUERY_TREE, 0, struct.pack('<I', self.root))
        best = None
        for wid in struct.unpack('<%dI' % (len(tree) // 4), tree):
            try:
                attr, _ = self._ask(_GET_ATTRIBUTES, 0, struct.pack('<I', wid))
                if attr[26] != 2 or struct.unpack_from('<H', attr, 12)[0] != 1:     # not on show, or input only
                    continue
                geom, _ = self._ask(_GET_GEOMETRY, 0, struct.pack('<I', wid))
            except X11Closed:
                raise
            except X11Error:
                continue                                        # it closed meanwhile
            w, h = struct.unpack_from('<HH', geom, 16)
            if best is None or w * h > best[1] * best[2]:
                best = wid, w, h, geom[1], struct.unpack_from('<I', attr, 8)[0]
        if best is None or best[1] * best[2] < 320 * 200:
            if self.rootless is None:
                return self._root()
            raise NoWindow('no window is on show')
        return best

    def _root(self):
        head, _ = self._ask(_GET_GEOMETRY, 0, struct.pack('<I', self.root))         # its size now: modes change
        return (self.root,) + struct.unpack_from('<HH', head, 16) + (self.depth, self.visual)

    def _image(self, drawable, w, h):
        return self._ask(_GET_IMAGE, 2, struct.pack('<IhhHHI', drawable, 0, 0, w, h, 0xffffffff))[1]

    def _geo(self, w, h, depth, visual=None):
        bpp, pad = self.formats.get(depth, (0, 32))
        usual = {16: (0xf800, 0x7e0, 0x1f), 24: (0xff0000, 0xff00, 0xff), 32: (0xff0000, 0xff00, 0xff)}
        masks = self._masks.get(visual)
        if depth not in usual or bpp not in usual or (masks and masks != usual[bpp]):
            raise X11Error('its colours are in a form this app does not read (%d bits)' % depth)
        return dict(width=w, height=h, bpp=bpp, stride=(w * bpp + pad - 1) // pad * pad // 8, pan_y=0)

    def full(self):
        """``(raw, geo)``: the whole picture, a pixel for a pixel."""
        wid, w, h, depth, visual = self.window()
        geo = self._geo(w, h, depth, visual)
        return self._image(wid, w, h), geo

    # ---- the small copy (RENDER)
    def _render(self):
        """``(major opcode, {depth: picture format}, {visual: picture format})``, or None without RENDER."""
        if self._formats_read:
            return self._render_is
        self._formats_read = True
        name = b'RENDER'
        head, _ = self._ask(_QUERY_EXT, 0, struct.pack('<Hxx', len(name)) + _pad(name))
        if not head[8]:
            return None
        major = head[9]
        self._ask(major, 0, struct.pack('<II', 0, 11))          # QueryVersion, which the server wants first
        head, b = self._ask(major, 1)                           # QueryPictFormats
        nformats, nscreens = struct.unpack_from('<II', head, 8)
        direct, visuals = {}, {}
        for i in range(nformats):
            fid, kind, depth, rs, rm, gs, gm, bs, bm, _as, am = struct.unpack_from('<IBBxxHHHHHHHH', b, 28 * i)
            if kind == 1 and not am and (rs, rm, gs, gm, bs, bm) in ((11, 31, 5, 63, 0, 31),
                                                                     (16, 255, 8, 255, 0, 255)):
                direct.setdefault(depth, fid)
        at = 28 * nformats
        for _ in range(nscreens):
            ndepths, = struct.unpack_from('<I', b, at)
            at += 8
            for _ in range(ndepths):
                n, = struct.unpack_from('<H', b, at + 2)
                at += 8
                for _ in range(n):
                    vid, fid = struct.unpack_from('<II', b, at)
                    visuals[vid] = fid
                    at += 8
        self._render_is = major, direct, visuals
        return self._render_is

    def _make_small(self, wid, w, h, visual):
        major, direct, visuals = self._render()
        # never a 16-bit pixmap on Xwayland: without a graphics card behind it, it hands the desktop every pixmap as a
        # 32-bit buffer, sway ends the connection over the line length, and the server dies with the game on it
        depth = 16 if (self.rootless is False and 16 in direct and 16 in self.depths
                       and self.formats.get(16, (0,))[0] == 16) else 24
        if depth not in direct or visual not in visuals:
            return None
        k = LIVE_SIDE / max(w, h)
        ow, oh = max(1, round(w * k)), max(1, round(h * k))
        pixmap, source, dest = self._new_id(), self._new_id(), self._new_id()
        self._send(_CREATE_PIXMAP, depth, struct.pack('<IIHH', pixmap, self.root, ow, oh))
        self._send(major, 4, struct.pack('<IIIII', source, wid, visuals[visual], 1 << 8, _INCLUDE_INFERIORS))
        self._send(major, 4, struct.pack('<IIII', dest, pixmap, direct[depth], 0))
        self._send(major, 28, struct.pack('<I9i', source, w * 65536 // ow, 0, 0, 0, h * 65536 // oh, 0, 0, 0, 65536))
        name = b'bilinear'
        self._send(major, 30, struct.pack('<IHxx', source, len(name)) + _pad(name))
        return dict(of=(wid, w, h), pixmap=pixmap, w=ow, h=oh, source=source, dest=dest, depth=depth)

    def _drop_small(self):
        small, self._small = self._small, None
        if small:
            major = self._render()[0]
            self._send(major, 7, struct.pack('<I', small['source']))
            self._send(major, 7, struct.pack('<I', small['dest']))
            self._send(_FREE_PIXMAP, 0, struct.pack('<I', small['pixmap']))
            try:
                self._ask(_GET_FOCUS, 0)                        # what those had to say, out of the way
            except X11Closed:
                raise
            except X11Error:
                pass

    def shrunk(self):
        """``(raw, geo)``: the picture at :data:`LIVE_SIDE` on its longest side, made on the machine; the whole one
        when it is no bigger than that, or the server can't shrink."""
        wid, w, h, depth, visual = self.window()
        if self._small and self._small['of'] != (wid, w, h):
            self._drop_small()
        if not self._small and max(w, h) > LIVE_SIDE and self._render():
            self._small = self._make_small(wid, w, h, visual)
        s = self._small
        if not s:
            geo = self._geo(w, h, depth, visual)
            return self._image(wid, w, h), geo
        # Composite: Src, the scaled window onto the pixmap
        self._send(self._render()[0], 8, struct.pack('<BxxxIIIhhhhhhHH', 1, s['source'], 0, s['dest'],
                                                     0, 0, 0, 0, 0, 0, s['w'], s['h']))
        try:
            return self._image(s['pixmap'], s['w'], s['h']), self._geo(s['w'], s['h'], s['depth'])
        except X11Closed:
            raise
        except X11Error:
            self._drop_small()                                  # the window went: found again next time
            raise

    def close(self):
        try:
            self.chan.close()
        except Exception:                                       # noqa: BLE001 - closing, nothing to report
            pass


# ------------------------------------------------------------------------------------------------ finding it
#: Shell words that print what :func:`parse_probe` reads when an X server's socket is there.
#: They write nothing; a cookie is only ever held in this computer's memory.
PROBE = r'''if ls /tmp/.X11-unix/X* >/dev/null 2>&1; then
  echo x11
  for s in /tmp/.X11-unix/X*; do echo "socket $s"; done
  a=$(cat /proc/[0-9]*/environ 2>/dev/null | tr '\000' '\n' | sed -n 's/^XAUTHORITY=//p' | sort -u)
  for p in /proc/[0-9]*; do
    n=; read -r n 2>/dev/null < $p/comm
    case "$n" in X|Xorg|Xorg.*|Xwayland|Xvfb|Xephyr) ;; *) continue ;; esac
    echo "server $n $(tr '\000' ' ' < $p/cmdline)"
    a="$a
$(tr '\000' '\n' < $p/cmdline | sed -n '/^-auth$/{n;p;}')"
  done 2>/dev/null
  { echo "$a"; ls -d /.Xauthority /root/.Xauthority /home/*/.Xauthority 2>/dev/null; } | sort -u | while read -r f; do
    [ -f "$f" ] && [ -r "$f" ] && echo "auth $(head -c 4096 "$f" | od -An -v -tx1 | tr -d ' \n')"
  done
fi
'''


def parse_probe(text):
    """``dict(displays=[(socket path, rootless)], cookies=[bytes])`` of :data:`PROBE`'s answer."""
    sockets, servers, found = [], [], []
    for line in (text or '').splitlines():
        kind, _, rest = line.strip().partition(' ')
        if kind == 'socket' and rest.rpartition('/X')[2].isdigit():
            sockets.append(rest)
        elif kind == 'server' and rest:
            servers.append(rest.split())
        elif kind == 'auth':
            try:
                found += [c for c in cookies(bytes.fromhex(rest)) if c not in found]
            except ValueError:
                pass
    sockets.sort(key=lambda p: int(p.rpartition('/X')[2]))

    def rootless(path):
        # a server started without a display number is :0.  A socket no server is seen behind is probably a desktop's
        # own (sway starts Xwayland when somebody connects), but that is not known
        name = ':' + path.rpartition('/X')[2]
        mine = [s for s in servers if name in s] or [s for s in servers if not any(w[:1] == ':' for w in s)]
        return any(s[0] == ROOTLESS and '-rootless' in s for s in mine) if mine else None
    return dict(displays=[(p, rootless(p)) for p in sockets], cookies=found)


def connect(open_path, found):
    """A :class:`Screen` on the first X server of *found* (:func:`parse_probe`) that lets this computer in.
    *open_path* opens a socket path on the machine."""
    why = 'no X server is running'
    for path, rootless in found['displays']:
        for cookie in list(found['cookies']) + [b'']:
            chan = None
            try:
                chan = open_path(path)
                return Screen(chan, cookie, rootless)
            except (X11Error, OSError) as e:
                why = str(e) or type(e).__name__
                if chan is None:
                    break                                       # nothing listens at that socket
                chan.close()
    raise X11Error(why)
