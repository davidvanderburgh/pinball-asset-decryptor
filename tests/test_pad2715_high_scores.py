"""PAD-2715: a machine's high score tables, read and corrected over remote access.  Every store here is made up."""
import hashlib
import io
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import zlib

import pytest

from pinball_decryptor.core import machine_backups, machine_care, machine_scores as H, machine_screen
from pinball_decryptor.plugins.stern import machine_scores as M, machine_settings, saved_settings, score_store as S

LADDER = ["GRAND CHAMPION", "HIGH SCORE #1", "HIGH SCORE #2", "HIGH SCORE #3"]
TITLES = LADDER + ["LOOP CHAMPION", "TEAM HIGH SCORE #1", " TEAM HIGH SCORE #1", "TEAM HIGH SCORE #2", " TEAM HIGH SCORE #2"]
LINES = [("AAA", 900), ("BBB", 800), ("CCC", 700), ("DDD", 600), ("EEE", 12), ("FFF", 50), ("GGG", 50), ("HHH", 40), ("III", 40)]
OWN = [("OWA", 500), ("OWB", 400), ("OWC", 300), ("OWD", 200), ("OWE", 5), ("OWF", 9), ("OWG", 9), ("OWH", 8), ("OWI", 8)]


def key(title):
    return hashlib.sha1(title.encode()).digest()


def row(size, initials, score, leftovers=b""):
    at, word, check = S._ROWS[size]
    r = bytearray(size)
    r[32:36] = initials.encode() + b"\0"
    r[36:36 + len(leftovers)] = leftovers
    struct.pack_into(word, r, at, score)
    struct.pack_into("<H", r, check, ~sum(r[:check]) & 0xFFFF)
    return bytes(r)


def store(size=96, titles=TITLES, lines=LINES):
    rows = [row(size, *line) for line in lines]
    block = b"NMEM" + struct.pack("<IIII", 12 + size * (len(rows) + 1), S.SCORE_ID, size, len(rows) + 1) + bytes(size) + b"".join(rows)
    other = b"NMEM" + struct.pack("<II", 12, 7) + b"audits.."
    body = other + block + other
    sec = b"NSEC" + struct.pack("<IIIi", 12 + len(body), 1, zlib.crc32(body), 0)
    live = b"NFI2" + bytes(40) + sec + body
    kept = b"".join(key(t) + struct.pack("<I", i + 1) + r for i, (t, r) in enumerate(zip(titles, rows)))
    head = bytearray(0x8C)
    head[:4] = b"MAP0"
    struct.pack_into("<H", head, 0x40, len(rows))
    struct.pack_into("<II", head, 0x84, len(head), len(head) + len(kept))
    return live, bytes(head) + kept


def names(titles=TITLES):
    return {key(t): t for t in titles}


def said(titles=TITLES, own=OWN):
    return {key(t).hex(): [t, who, "", score, 1] for t, (who, score) in zip(titles, own)}


def seen(table):
    return [(r.initials, r.score) for r in table.lines()]


@pytest.mark.parametrize("size", [96, 88])
def test_an_untouched_store_goes_back_byte_for_byte(size):
    live, copy = store(size)
    t = S.Table(live, copy)
    assert t.files() == (live, copy)
    assert seen(t) == LINES


@pytest.mark.parametrize("size", [96, 88])
def test_a_rename_changes_that_row_in_both_files_and_nothing_else(size):
    live, copy = store(size)
    t = S.Table(live, copy)
    t.rename(3, "Z9")
    again = S.Table(*t.files())
    assert seen(again) == LINES[:2] + [("Z9", 700)] + LINES[3:]
    a, b = again.files()
    assert (len(a), len(b)) == (len(live), len(copy))
    at = again.at + 3 * size
    assert a[:S._SEC + 12] == live[:S._SEC + 12] and a[S._BLOCKS:at] == live[S._BLOCKS:at] and a[at + size:] == live[at + size:]
    assert again.raw(3) in b


def test_the_ladders_are_put_together_from_the_titles():
    t = S.Table(*store())
    assert S.ladders(t.lines(names())) == [("HIGH SCORE", [(1,), (2,), (3,), (4,)]), ("LOOP CHAMPION", [(5,)]),
                                           ("TEAM HIGH SCORE", [(6, 7), (8, 9)])]


def test_a_removed_line_lets_the_ones_below_move_up():
    t = S.Table(*store())
    ladder = S.ladders(t.lines(names()))[0][1]
    t.remove(ladder, 1, [("OWD", 200)])
    assert seen(S.Table(*t.files())) == [LINES[0], LINES[2], LINES[3], ("OWD", 200)] + LINES[4:]


def test_the_games_own_line_never_beats_the_one_above_it():
    t = S.Table(*store())
    t.remove([(1,), (2,), (3,), (4,)], 0, [("OWD", 5000)])
    assert seen(t)[:4] == LINES[1:4] + [("OWD", 600)]


def test_a_table_of_times_keeps_the_shortest_first():
    t = S.Table(*store(titles=LADDER, lines=[("AAA", 10), ("BBB", 20), ("CCC", 30), ("DDD", 40)]))
    t.remove([(1,), (2,), (3,), (4,)], 0, [("OWD", 1)])
    assert seen(t) == [("BBB", 20), ("CCC", 30), ("DDD", 40), ("OWD", 40)]


@pytest.mark.parametrize("break_it", ["live crc", "row check", "cut", "not one", "copy row"])
def test_a_damaged_store_is_refused(break_it):
    live, copy = map(bytearray, store())
    if break_it == "live crc":
        live[-1] ^= 1
    elif break_it == "row check":
        at = live.index(b"BBB")
        live[at] ^= 3
        struct.pack_into("<I", live, S._SEC + 12, zlib.crc32(live[S._BLOCKS:]))
    elif break_it == "cut":
        live = live[:-4]
    elif break_it == "not one":
        live[:4] = b"XXXX"
    else:
        struct.pack_into("<I", copy, 0x8C + 20, 99)
    with pytest.raises(S.StoreError):
        S.Table(live, copy)


def spike3(score_at=72, lines=LINES, blank=False):
    """The same scores as a Spike 3 game keeps them."""
    def wide(initials, score):
        r = bytearray(row(96, initials, score))
        r[72:88] = bytes(score_at - 72) + struct.pack("<Q", score) + bytes(80 - score_at)
        struct.pack_into("<H", r, 88, ~sum(r[:88]) & 0xFFFF)
        return bytes(r)
    live, _copy = store()
    live = bytearray(live)
    at = live.index(struct.pack("<I", S.SCORE_ID))
    struct.pack_into("<I", live, at, S.SPIKE3_ID)
    rows = [wide(*line) for line in lines]
    live[at + 12 + 96:at + 12 + 96 * (len(rows) + 1)] = b"".join(rows)
    kept = b"".join(key(t) + struct.pack("<I", i + 1) + (bytes(96) if blank else r) for i, (t, r) in enumerate(zip(TITLES, rows)))
    head = bytearray(0xC8)
    head[:4] = b"MAP0"
    struct.pack_into("<H", head, 0x40, len(rows))
    struct.pack_into("<QQ", head, 0xB8, len(head), len(head) + (len(kept) + 15) // 16 * 16)
    return S.seal(live), bytes(head) + kept + bytes(-len(kept) % 16) + b"what follows"


@pytest.mark.parametrize("score_at", [72, 80])
def test_a_spike_3_store_is_read_and_changed(score_at):
    live, copy = spike3(score_at)
    t = S.Table(live, copy)
    assert t.files() == (live, copy) and seen(t) == LINES
    t.rename(1, "ZED")
    new_live, new_copy = t.files()
    again = S.Table(new_live, new_copy)
    assert seen(again) == [("ZED", 900)] + LINES[1:]
    assert len(new_live) == len(live) and new_copy.endswith(b"what follows")
    assert new_copy[0xC8 + 24:0xC8 + 24 + 96] == again.raw(1), "the copy an update reads has it too"


def test_a_young_spike_3_store_keeps_its_blank_copy():
    live, copy = spike3(blank=True)
    t = S.Table(live, copy)
    t.rename(1, "ZED")
    assert seen(t)[0] == ("ZED", 900) and t.files()[1] == copy


def test_a_setting_over_255_is_read():
    """Its check is the inverted sum of all four bytes; one byte of it left every score setting out."""
    head = bytearray(0x40)
    head[:4] = b"MAP0"
    struct.pack_into("<HH", head, 0x3C, 0, 1)
    rec = bytearray(machine_settings._ADJ_LEN)
    rec[:20] = key("HIGH SCORE 1")
    struct.pack_into("<6I", rec, 20, 1000, 0, 10 ** 9, 5, 0x01020304, ~(1 + 2 + 3 + 4) & 0xFFFFFFFF)
    d = bytes(head) + bytes(0x200)
    at = machine_settings.sections(d, 0, 1)[1]
    d = d[:at] + bytes(rec) + d[at + len(rec):]
    assert machine_settings.parse_store(d)[key("HIGH SCORE 1")]["live"] == 0x01020304


# ------------------------------------------------------------------ the machine
class Machine:
    """A folder of files that knows the few scripts the module sends."""
    host, port, identity = "127.0.0.1", 22, None

    def __init__(self, size=96, gens=(4, 5)):
        self.files, self.up, self.held, self.starts, self.garble = {}, {}, 0, 0, False
        for name, data in zip(("LKRAM", "NVM"), store(size)):
            for g in gens:
                self.files["%s/%08d" % (name, g)] = data
                self.files["%s/%08d.crc32" % (name, g)] = S.crc_of(data)
        self.sftp = self

    def open(self, path, mode):
        m, buf = self, io.BytesIO()

        class F:
            def __enter__(self):
                return buf

            def __exit__(self, *a):
                m.up[path] = buf.getvalue()
        return F()

    def tar(self):
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w") as t:
            for n, d in self.files.items():
                i = tarfile.TarInfo(n)
                i.size = len(d)
                t.addfile(i, io.BytesIO(d))
        return out.getvalue()

    def sh(self, script, timeout=60, check=True):
        if script.startswith("ls -di "):
            return 0, "1:2\n"
        if "put()" in script:
            assert self.held == 1, "written while the game runs"
            self.order = re.findall(r"^put (\w+) (\d+) (\d+)$", script, re.M)
            for st, old, new in self.order:
                assert "%s/%s" % (st, old) in self.files and "%s/%s" % (st, new) not in self.files
                for tail in ("", ".crc32"):
                    self.files["%s/%s%s" % (st, new, tail)] = self.up["/data/pad-scores-%s%s" % (st, tail)]
            if self.garble:
                self.files["%s/%s" % (st, new)] = b"garbled"
            return 0, "".join("%s  %s\n" % (hashlib.sha1(self.files[n]).hexdigest(), n)
                              for n in re.search(r"^sha1sum (.*)$", script, re.M).group(1).split())
        if "rm -f" in script:
            for n in re.search(r"rm -f ([^;]*);", script).group(1).split():
                self.files.pop(n, None)
            return 0, ""
        raise AssertionError(script)

    def pause_game(self):
        self.held += 1

    def resume_game(self, text=None):
        self.held -= 1
        self.starts += 1


@pytest.fixture
def machine(monkeypatch):
    m = Machine()
    monkeypatch.setattr(machine_screen, "_bytes_of", lambda machine, command, timeout, **kw: machine.tar())
    monkeypatch.setattr(M, "board", lambda machine, title, say=None: said())
    monkeypatch.setattr(machine_care, "kind", lambda machine: "stern")
    monkeypatch.setattr(machine_care, "game_on", lambda machine: "godzilla_le")
    monkeypatch.setattr(machine_care, "playing_now", lambda machine: False)
    monkeypatch.setattr(machine_backups, "_who", lambda machine: ("id", "127.0.0.1"))
    m.backups = []

    def take(machine, mid, keep, force=False, why="", address=""):
        assert machine.held == 1, "backed up while the game runs"
        m.backups.append(dict(machine.files))
        return {"path": "backup.zip"}
    monkeypatch.setattr(machine_backups, "take", take)
    return m


def lines(view, table=0):
    return [("/".join(x["initials"]), x["score"]) for x in view["tables"][table]["lines"]]


def test_read_says_which_lines_are_the_games_own(machine):
    machine.files.update(zip(("LKRAM/00000005", "NVM/00000005"), store(lines=[LINES[0]] + OWN[1:])))
    for n in ("LKRAM/00000005", "NVM/00000005"):
        machine.files[n + ".crc32"] = S.crc_of(machine.files[n])
    got = H.read(machine)
    assert [t["name"] for t in got["tables"]] == ["HIGH SCORE", "LOOP CHAMPION", "TEAM HIGH SCORE"]
    assert [x["own"] for x in got["tables"][0]["lines"]] == [False, True, True, True]


def test_a_generation_with_a_wrong_crc_is_passed_over_like_the_game_does(machine):
    machine.files["LKRAM/00000005"] = b"half written"
    assert lines(H.read(machine)) == LINES[:4]


def test_remove_backs_up_writes_a_new_generation_and_starts_the_game(machine):
    before = dict(machine.files)
    got = H.read(machine)
    now, back = H.change(machine, got["stamp"], 0, 0)
    assert lines(now) == LINES[1:4] + [("OWD", 200)]
    assert machine.backups == [before] and back["path"] == "backup.zip"
    assert machine.held == 0 and machine.starts == 1
    assert [o[0] for o in machine.order] == ["NVM", "LKRAM"], "the live table is written last"
    assert {n for n in machine.files} == {"%s/%08d%s" % (s, g, t) for s in ("LKRAM", "NVM") for g in (4, 5, 6)
                                          for t in ("", ".crc32")}
    assert all(machine.files[n] == d for n, d in before.items())
    H.change(machine, now["stamp"], 2, 1, ["ABC", "D"])
    assert not [n for n in machine.files if "00000004" in n], "the game keeps three"
    assert lines(H.read(machine), 2) == [("FFF/GGG", 50), ("ABC/D", 40)]


def test_scores_that_changed_since_they_were_shown_are_left_alone(machine):
    got = H.read(machine)
    H.change(machine, got["stamp"], 0, 0)
    before = dict(machine.files)
    with pytest.raises(machine_care.CareError, match="have changed"):
        H.change(machine, got["stamp"], 0, 0)
    assert machine.files == before and machine.held == 0


def test_a_game_in_play_is_not_stopped(machine, monkeypatch):
    got = H.read(machine)
    monkeypatch.setattr(machine_care, "playing_now", lambda machine: True)
    for do in (lambda: H.change(machine, got["stamp"], 0, 0),
               lambda: H.undo(machine, {"path": "x", "game": "godzilla_le", "where": "1:2"})):
        with pytest.raises(machine_care.CareError, match="being played"):
            do()
    assert machine.starts == 0


def test_a_write_that_reads_back_wrong_leaves_nothing(machine):
    before = dict(machine.files)
    machine.garble = True
    with pytest.raises(machine_care.CareError, match="as they were"):
        H.change(machine, H.read(machine)["stamp"], 0, 0)
    assert machine.files == before and machine.starts == 1


def test_a_place_whose_own_line_is_unknown_is_not_removed(machine, monkeypatch):
    known = said()
    del known[key(TITLES[4]).hex()]
    monkeypatch.setattr(M, "board", lambda *a, **k: known)
    before = dict(machine.files)
    got = H.read(machine)
    at = next(i for i, t in enumerate(got["tables"]) if t["name"].startswith("Score table"))
    with pytest.raises(machine_care.CareError, match="Change its initials"):
        H.change(machine, got["stamp"], at, 0)
    assert machine.files == before


def test_undo_puts_the_backup_back_only_on_the_same_game_and_image(machine, monkeypatch):
    done = []
    monkeypatch.setattr(machine_care, "restore_settings", lambda m, path: done.append(path))
    monkeypatch.setattr(machine_backups, "restored", lambda m, path: done.append("noted"))
    _now, back = H.change(machine, H.read(machine)["stamp"], 0, 0)
    for other in ({"game": "jaws_le"}, {"where": "1:3"}):
        with pytest.raises(machine_care.CareError, match="another game or image"):
            H.undo(machine, dict(back, **other))
    assert not done
    H.undo(machine, back)
    assert done == ["backup.zip", "noted"]


@pytest.mark.parametrize("text,players,got", [
    ("abc", 1, ["ABC"]), ("A B", 1, ["A B"]), ("Z9", 1, ["Z9"]), ("", 1, None), ("   ", 1, None), ("ABCD", 1, None),
    ("É", 1, None), ("A/B", 1, None), ("aaa/b", 2, ["AAA", "B"]), ("AAA / BBB", 2, ["AAA", "BBB"]), ("AAA", 2, None),
    (None, 1, None)])
def test_what_can_be_typed(text, players, got):
    assert H.typed(text, players) == got


def test_the_program_is_read_once_a_build(monkeypatch, tmp_path):
    program = b"the game program" * 100
    asked = []
    monkeypatch.setattr(machine_backups, "root", lambda: str(tmp_path / "machine_backups"))
    monkeypatch.setattr(machine_care, "_sh", lambda *a, **k: hashlib.sha1(program).hexdigest() + "  /games/x/game\n")
    packed = zlib.compressobj(9, zlib.DEFLATED, 31)
    sent = packed.compress(program) + packed.flush()
    monkeypatch.setattr(M, "_raw", lambda *a, **k: asked.append(1) or sent)
    monkeypatch.setattr(S, "program_board", lambda data, title: {"k": [title, "A", "", len(data), 1]})
    assert M.board(None, "x") == M.board(None, "x") == {"k": ["x", "A", "", len(program), 1]}
    assert len(asked) == 1


# ------------------------------------------------------------------ the scripts, in a real shell
def _shell(script, tmp_path):
    text = script.replace("/data", str(tmp_path / "data")).replace("/dump", str(tmp_path / "dump")).replace(
        "/proc/mounts", str(tmp_path / "mounts"))
    return subprocess.run(["sh", "-c", text], capture_output=True, text=True, timeout=60)


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("sh"), reason="needs a POSIX shell")
@pytest.mark.parametrize("mounted", [False, True])
def test_restore_and_roll_back_keep_every_image_its_own_settings(tmp_path, mounted):
    """``mounted``: the folder an image with its own settings has mounted over its game's is changed in place."""
    nv = tmp_path / "data" / "nv" / "gz" / "NVM"
    nv.mkdir(parents=True)
    (nv / "1").write_text("now")
    (tmp_path / "dump").mkdir()
    (tmp_path / "mounts").write_text("dev %s ext4 rw 0 0\n" % (tmp_path / "data" / "nv" / "gz") if mounted else "dev / ext4\n")
    folder = (tmp_path / "data" / "nv" / "gz").stat().st_ino
    with tarfile.open(tmp_path / "dump" / "pad-settings-restore.tar", "w") as t:
        i = tarfile.TarInfo("nv/gz/NVM/1")
        i.size = 4
        t.addfile(i, io.BytesIO(b"kept"))
    r = _shell(machine_care.RESTORE, tmp_path)
    assert r.returncode == 0, r.stderr
    assert (nv / "1").read_text() == "kept"
    assert (tmp_path / "data" / "nv.pad-old" / "gz" / "NVM" / "1").read_text() == "now"
    assert hashlib.sha1(b"kept").hexdigest() + " nv/gz/NVM/1" in r.stdout
    assert ((tmp_path / "data" / "nv" / "gz").stat().st_ino == folder) == mounted
    r = _shell(machine_care.ROLL_BACK, tmp_path)
    assert r.returncode == 0, r.stderr
    assert (nv / "1").read_text() == "now" and not (tmp_path / "data" / "nv.pad-old").exists()


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("sh"), reason="needs a POSIX shell")
def test_the_write_script_makes_the_new_generation(tmp_path):
    d = tmp_path / "data" / "nv" / "gz" / "NVM"
    d.mkdir(parents=True)
    for n in ("00000004", "00000004.crc32"):
        (d / n).write_text("old, and longer than the new one")
        (d / n).chmod(0o640)
    (tmp_path / "data" / "pad-scores-NVM").write_text("new")
    (tmp_path / "data" / "pad-scores-NVM.crc32").write_text("sum")
    r = _shell(saved_settings._WRITE.replace("@T@", "gz").replace("@PUT@", "put NVM 00000004 00000005")
               .replace("@FILES@", "NVM/00000005 NVM/00000005.crc32"), tmp_path)
    assert r.returncode == 0, r.stderr
    assert (d / "00000005").read_text() == "new" and (d / "00000005.crc32").read_text() == "sum"
    assert (d / "00000005").stat().st_mode & 0o777 == 0o640
    assert hashlib.sha1(b"new").hexdigest() in r.stdout
