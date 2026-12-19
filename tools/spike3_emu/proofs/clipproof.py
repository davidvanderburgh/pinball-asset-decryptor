"""clipproof.py - the Spike 3 clip proof's two halves (PAD-2204; clipproof.sh runs both, as root in WSL):

  python3 -I clipproof.py stage <card> <out dir> [--bank MD5] [--start-shot NAME] [--shots "NAME|NAME"]
  python3 -I clipproof.py measure <before.png> <after.png>...

`stage` builds the Try it set (spike3_modes.plan, as the Modes tab's Try it on a Spike 3 card) of one mode, CLIP TEST:
a magenta title-card clip at its start, started by the port's example start shot x3. <card> is a Spike 3 card image
(its key known to the app) or a card in the shared store (/mnt/wsl/cards/spike3/cards/<id>: the files, no key). The
proof comes before the proven flag, so for this build only, in this process, its TITLE_SCENES entry is taken as
clip_proven, its bank md5 being --bank or the card's own bank file, and the mode maker's preview switch as on. Prints
shell lines for clipproof.sh: SO, FILES, KEY, BANK, TRIGGER_SW, SHOT_SWS.

`measure` prints each frame's magenta share (R>=200, G<=60, B>=200 on the frame at 320x180, as the Spike 2 media
proof's mediacheck.py) and PASS when some frame after the start is at least 10% magenta and the frame before it is
under 0.5%, else FAIL (exit 1)."""
import hashlib
import json
import os
import shlex
import shutil
import stat
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))

MAGENTA = "#ff00ff"
MODE_NAME = "CLIP TEST"
PASS_AT = 10.0          # % of the glass a frame after the start must reach
BEFORE_MAX = 0.5        # % the frame before the start may show (the game's own magenta, if any)


# ---- measure ---------------------------------------------------------------------------------------------------
def magenta(path):
    """The % of a frame that is magenta (mediacheck.py's rule)."""
    from PIL import Image
    img = Image.open(path).convert("RGB").resize((320, 180))
    raw = img.tobytes()
    n = len(raw) // 3
    return 100.0 * sum(1 for i in range(0, 3 * n, 3)
                       if raw[i] >= 200 and raw[i + 1] <= 60 and raw[i + 2] >= 200) / n


def verdict(before, after):
    """``(ok, line)`` from the before share and the after shares (percentages)."""
    best = max(after) if after else 0.0
    ok = before < BEFORE_MAX and best >= PASS_AT
    why = ("the clip covered %.1f%% of the glass after the start, %.1f%% before" % (best, before) if ok else
           "no frame after the start reached %.0f%% magenta (best %.1f%%)" % (PASS_AT, best) if best < PASS_AT else
           "the frame before the start was already %.1f%% magenta" % before)
    return ok, "%s: %s" % ("PASS" if ok else "FAIL", why)


def measure(before, afters):
    b = magenta(before)
    print("%-28s %5.1f%%  (before)" % (os.path.basename(before), b))
    shares = []
    for p in afters:
        try:
            shares.append(magenta(p))
        except OSError as e:                  # a frame cut short as the run's cap stopped the game
            print("%-28s  unreadable (%s)" % (os.path.basename(p), e))
            continue
        print("%-28s %5.1f%%" % (os.path.basename(p), shares[-1]))
    ok, line = verdict(b, shares)
    print(line)
    return 0 if ok else 1


# ---- a card in the shared store, read as Ext4Reader reads a card's games volume ---------------------------------
class TreeReader:
    """The calls spike3_modes.plan makes of an Ext4Reader, over a folder holding the games volume's files (the
    card store's <card>/games). Inode numbers are handed out as paths are met; 2 is the root."""

    block_size = 4096

    def __init__(self, root):
        self._paths = {2: os.path.abspath(root)}
        self._inos = {self._paths[2]: 2}

    def _ino(self, path):
        if path not in self._inos:
            self._inos[path] = len(self._paths) + 3
            self._paths[self._inos[path]] = path
        return self._inos[path]

    def read_inode(self, ino):
        path = self._paths[ino]
        st = os.lstat(path)
        return dict(mode=st.st_mode, size=st.st_size, mtime=int(st.st_mtime), flags=0, i_block=b"",
                    uid=st.st_uid, gid=st.st_gid, links=st.st_nlink, blocks_lo=0, file_acl=0, _path=path)

    def _iter_dir(self, node):
        for name in sorted(os.listdir(node["_path"])):
            p = os.path.join(node["_path"], name)
            m = os.lstat(p).st_mode
            yield name, self._ino(p), (2 if stat.S_ISDIR(m) else 7 if stat.S_ISLNK(m) else 1)

    def read_symlink(self, node):
        return os.readlink(node["_path"])

    def read_range(self, node, file_off, length):
        with open(node["_path"], "rb") as f:
            f.seek(file_off)
            return f.read(max(0, length))

    def read_file_bytes(self, node, chunk=1 << 20):
        with open(node["_path"], "rb") as f:
            return f.read()

    def read_file_chunks(self, node, chunk=1 << 20):
        with open(node["_path"], "rb") as f:
            off = 0
            while True:
                b = f.read(chunk)
                if not b:
                    return
                yield off, b
                off += len(b)

    def close(self):
        pass


def open_card(card):
    """``(reader, image path, closer)`` of a card image or a store card."""
    if os.path.isdir(card):
        with open(os.path.join(card, "manifest.json"), encoding="utf-8") as f:
            image = json.load(f).get("image") or card
        r = TreeReader(os.path.join(card, "games"))
        return r, image, r.close
    from pinball_decryptor.plugins.stern import spike3_card
    from pinball_decryptor.plugins.stern.ext4 import Ext4Reader
    vol = spike3_card.open_games(card)
    return Ext4Reader(vol, 0, vol.size), card, vol.close


def _file_md5(reader, rel):
    node = reader.read_inode(2)
    for name in rel.strip("/").split("/"):
        child = next((c for n, c, _t in reader._iter_dir(node) if n == name), None)
        if child is None:
            return ""
        node = reader.read_inode(child)
    h = hashlib.md5()
    for _off, b in reader.read_file_chunks(node):
        h.update(b)
    return h.hexdigest()


def switch_name(shot):
    """The game's switch name play.sh presses for a port's shot name (``Tower target`` -> ``TOWER TARGET``)."""
    return shot.upper()


def pick_shots(prof, start, wanted=""):
    """The mode's two scoring shots: *wanted* (``|``-separated), else the first two loops, ramps, orbits or
    spinners that are not the start shot, else the first two shots."""
    names = [n for n, _m in prof.shots if n != start]
    if wanted:
        return [n for n in wanted.split("|") if n][:2]
    good = [n for n in names if any(w in n.lower() for w in ("loop", "ramp", "orbit", "spinner"))]
    return (good or names)[:2]


def stage(card, out, bank="", start_shot="", shots=""):
    from pinball_decryptor.core import preview
    from pinball_decryptor.plugins.stern import mode_project as MP
    from pinball_decryptor.plugins.stern import mode_write as MW
    from pinball_decryptor.plugins.stern import spike3_modes as S3M
    from pinball_decryptor.plugins.stern.spike3_music import PROGRAM_NAME
    real = preview.enabled
    preview.enabled = lambda feature: feature == "modes" or real(feature)
    shutil.rmtree(out, ignore_errors=True)
    project, work = os.path.join(out, "proj"), os.path.join(out, "work")
    files = os.path.join(work, "files")
    os.makedirs(project)
    reader, image, close = open_card(card)
    try:
        game, version = MP.card_from_name(image)
        if not game:
            print("REFUSED: %s is not named as a Stern card" % image)
            return 2
        with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump({"input_path": image, "input_name": os.path.basename(image), "size": 1, "mtime": 1,
                       "card_version": version}, f)
        prof = MP.profile_for_card(game, version, arch="a64")
        if prof is None:
            print("REFUSED: no Spike 3 port for %s %s" % (game, version))
            return 2
        tkey = MP.table_key(prof.game_dir, prof.version, "a64")
        rel = "%s/%s/scene.radium" % (prof.game_dir, prof.lcd("bank")) if prof.bank_scene else ""
        bank = bank or MP.TITLE_SCENES.get(tkey, {}).get("bank") or (_file_md5(reader, rel) if rel else "")
        if not bank:
            print("REFUSED: %s names no video bank" % tkey)
            return 2
        MP.TITLE_SCENES[tkey] = dict(MP.TITLE_SCENES.get(tkey, {}), bank=bank, clip_proven=True)
        MP._PROFILES_CACHE.clear()                        # read the port again with the entry above
        prof = MP.profile_for_card(game, version, arch="a64")
        if not prof.can("clip"):
            print("REFUSED: %s" % prof.why_not("clip"))
            return 2
        start = start_shot or prof.example_start_shot
        scoring = pick_shots(prof, start, shots)
        MP.new_mode(project, MODE_NAME, MP.ModeSpec(
            name=MODE_NAME, title=prof.key, start_shot=start, start_count=3, seconds=60,
            scoring_shots=scoring, screen=False, lights=False, countdown=False,
            panel_color=MAGENTA, title_color=MAGENTA, clip="title", clip_seconds=4.0, clip_when="start"))
        say = lambda m, *_a, **_k: print("[stage] " + str(m), file=sys.stderr)
        mplan = S3M.plan(project, reader, work, log=say, real_card=False, sound_ok=(True, ""))
        if mplan is None or MODE_NAME not in (mplan.names or ()):
            print("REFUSED: the Try it set has no %s (the lines above say why)" % MODE_NAME)
            return 2
        S3M.stage_try_it_sounds(reader, mplan, files)
        shown = S3M.stage_try_it_scenes(mplan, files)
    finally:
        close()
    if not shown:
        print("REFUSED: the set rewrites no scene, so no clip would show")
        return 2
    os.makedirs(files, exist_ok=True)
    for name, src, _mode in mplan.files():
        if name not in ("mode.so", PROGRAM_NAME):         # the program goes in games.patch (PAD-1324)
            shutil.copyfile(src, os.path.join(files, name))
    for k, v in (("SO", mplan.payload["so"]), ("FILES", files), ("KEY", tkey), ("BANK", bank),
                 ("TRIGGER_SW", switch_name(start)), ("SHOT_SWS", "|".join(switch_name(s) for s in scoring))):
        print("%s=%s" % (k, shlex.quote(str(v))))
    return 0


def main(argv):
    if len(argv) >= 3 and argv[0] == "measure":
        return measure(argv[1], argv[2:])
    if len(argv) >= 3 and argv[0] == "stage":
        opts, rest, i = {}, [], 1
        while i < len(argv):
            if argv[i] in ("--bank", "--start-shot", "--shots") and i + 1 < len(argv):
                opts[argv[i][2:].replace("-", "_")] = argv[i + 1]
                i += 2
            else:
                rest.append(argv[i])
                i += 1
        if len(rest) == 2:
            return stage(rest[0], rest[1], **opts)
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
