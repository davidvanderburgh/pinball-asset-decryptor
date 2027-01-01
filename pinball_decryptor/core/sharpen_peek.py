"""What a clip looks like while "Sharpen with AI" works on it (PAD-2766).

The sharpening tool leaves each enlarged frame in a folder for a moment.  :class:`Peek` keeps small JPEGs of some of
them for the page: the newest frame, as it was and sharpened, and ``CELLS`` frames spread over the clip for the row under
the preview.  :class:`Film` is the same for the emulator's job over a whole card: the clip being made and the ones done.

:meth:`Peek.frame` is called from the loop that waits for the tool, so it only reads the file; a thread of its own does
the pictures.  Nothing here may stop a job: what goes wrong is logged and the page shows less.
"""

import io
import logging
import os
import shutil
import threading
import time

from . import pad_temp

log = logging.getLogger(__name__)

CELLS = 12
EVERY = 0.3             # seconds between two newest frames
WIDE, CELL = 960, 168   # the longest side of a shown frame, and of one in a row
KEEP = 24               # the clips done that Film keeps a picture of
GRACE = 2.0             # seconds the pictures outlive their job: the page may still be loading one
_WHOLE = b"IEND\xaeB`\x82"      # how a finished PNG ends


class Peek:
    """One clip's frames.  :attr:`pair` is the newest one's pictures, as it
    was and sharpened ("" until there is one), :attr:`cells` the row's.
    *wide*: the longest side of the pair; *on_change()* is called on a thread
    of its own."""

    def __init__(self, cells=CELLS, wide=WIDE, on_change=None):
        self.folder = pad_temp.mkdtemp(prefix="pad-sharpen-")
        self.pair = ("", "")
        self.cells = [""] * cells
        self._wide, self._tell = wide, on_change or (lambda: None)
        self._taken = [False] * cells
        self._next = 0.0
        self._n = 0
        self._old = []
        self._todo = []                 # [(cells, was, now)]
        self._cv = threading.Condition()
        self._busy = self._closed = False
        self._thread = None

    # -- called by the job ---------------------------------------------------
    def first(self, png):
        """The clip's first frame as it is, before any is enlarged."""
        self._put([], png, None)

    def frame(self, i, total, was, now):
        """Frame *i* of about *total*: its file before and after.  False when
        the tool is still writing it."""
        mine = [k for k, got in enumerate(self._taken) if not got
                and i >= round(k * (total - 1) / max(1, len(self._taken) - 1))]
        clock = time.monotonic()
        if self._closed or not (mine or clock >= self._next):
            return True
        try:
            with open(now, "rb") as f:
                new = f.read()
            if not new.endswith(_WHOLE):
                return False
            with open(was, "rb") as f:
                old = f.read()
        except OSError:
            return False
        for k in mine:
            self._taken[k] = True
        self._next = clock + EVERY
        self._put(mine, old, new)
        return True

    def close(self):
        """The job is over: the pictures go, once the page has moved on."""
        with self._cv:
            if self._closed:
                return
            self._closed = True
            self._todo.clear()
            self._cv.notify_all()
        _later(self.folder, self._thread)

    def settle(self, seconds=5.0):
        """Wait for the pictures already given."""
        with self._cv:
            self._cv.wait_for(lambda: self._closed or not (self._todo or self._busy), seconds)

    # -- its own thread --------------------------------------------------------
    def _put(self, mine, old, new):
        with self._cv:
            if self._closed:
                return
            # behind: only the last of the frames that fill no cell is worth drawing
            self._todo = [t for t in self._todo if t[0]] + [(mine, old, new)]
            if self._thread is None:
                self._thread = threading.Thread(target=self._work, name="sharpen-peek", daemon=True)
                self._thread.start()
            self._cv.notify_all()

    def _work(self):
        while True:
            with self._cv:
                self._busy = False
                self._cv.notify_all()
                self._cv.wait_for(lambda: self._todo or self._closed)
                if self._closed:
                    return
                todo = self._todo.pop(0)
                self._busy = True
            try:
                self._draw(*todo)
                self._tell()
            except Exception:                           # noqa: BLE001
                log.warning("sharpen: no preview of a frame", exc_info=True)

    def _draw(self, mine, old, new):
        from PIL import Image
        with Image.open(io.BytesIO(old)) as im:
            old = _flat(im)
        if new is None:
            self.pair = (self._save(old, self._wide), "")
            return
        with Image.open(io.BytesIO(new)) as im:
            new = _flat(im)
        # the same size as the sharp one, as it would be made bigger plainly
        self.pair = (self._save(old.resize(_fit(new.size, self._wide), Image.BICUBIC), self._wide),
                     self._save(new, self._wide))
        self._old.append(self.pair)
        while len(self._old) > 4:                       # the page may still be loading the last few
            for p in self._old.pop(0):
                _drop(p)
        if mine:
            cell = self._save(new, CELL)
            for k in mine:
                self.cells[k] = cell

    def _save(self, im, side):
        from PIL import Image
        size = _fit(im.size, side)
        if im.size != size:
            im = im.resize(size, Image.LANCZOS)
        self._n += 1                                    # a name of its own: the page keeps what it loaded
        path = os.path.join(self.folder, "%05d.jpg" % self._n)
        im.save(path, "JPEG", quality=90, subsampling=0)
        return path


def _flat(im):
    """Without its see-through parts, on black as the player shows them."""
    from PIL import Image
    if im.mode != "RGBA":
        return im.convert("RGB")
    flat = Image.new("RGB", im.size)
    flat.paste(im, mask=im.getchannel("A"))
    return flat


def _fit(size, side):
    k = min(1.0, side / float(max(size)))
    return tuple(max(1, int(round(n * k))) for n in size)


def _later(folder, drawing=None):
    def work():
        if drawing is not None:
            drawing.join(30)
        time.sleep(GRACE)
        shutil.rmtree(folder, ignore_errors=True)
    threading.Thread(target=work, name="sharpen-peek-end", daemon=True).start()


def _drop(path):
    try:
        os.remove(path)
    except OSError:
        pass


class Film:
    """The emulator's job over a card: :attr:`name`, :attr:`now` (the
    :class:`Peek` of the clip being made) and :attr:`done`, the pictures of
    the last ``KEEP`` clips made."""

    def __init__(self, on_change=None):
        self.folder = pad_temp.mkdtemp(prefix="pad-sharpen-")
        self.name, self.now, self.done = "", None, []
        self._tell = on_change or (lambda: None)
        self._n = 0

    def begin(self, clip):
        self._end()
        self.name = os.path.basename(str(clip.where).replace("\\", "/"))
        try:
            self.now = Peek(cells=1, wide=480, on_change=self._tell)
        except OSError:
            self.now = None
        self._tell()
        return self.now

    def made(self):
        """The clip begun is finished: its picture joins the row."""
        from PIL import Image
        if self.now is None:
            return
        if not self.now.pair[1]:                        # a very short clip
            self.now.settle()
        src = self.now.pair[1] or self.now.pair[0]
        try:
            self._n += 1
            path = os.path.join(self.folder, "%05d.jpg" % self._n)
            with Image.open(src) as im:
                im.resize(_fit(im.size, CELL), Image.LANCZOS).save(path, "JPEG", quality=88)
        except (OSError, ValueError):
            return
        self.done = self.done + [path]
        if len(self.done) > KEEP + 4:                   # the page shows the last KEEP; a few more may be loading
            _drop(self.done[0])
            self.done = self.done[1:]
        self._tell()

    def _end(self):
        if self.now is not None:
            self.now.close()
            self.now = None

    def close(self):
        self._end()
        _later(self.folder)
