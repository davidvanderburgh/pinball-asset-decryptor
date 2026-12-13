"""PAD-2082: the developer's card store keeps only recently booted cards.

The store (pad-cards.vhdx, /mnt/wsl/cards) took every intake card into its
library and every Spike 3 card's tree, and grew to 269 GB on C:.  Now one
cap covers the library, the cache and the Spike 3 trees: least recently
booted out first, the dead (image rebuilt or deleted) before them, and never
one in use or the last copy of a card (``lost``).  `fill` / precache.sh no
longer takes the intake in; a card off the store boots from D: and is copied
in on its first boot.
"""

import json
import os
import re
import subprocess
import sys
import time

import pytest

from tests.conftest import HAS_BASH
from pinball_decryptor.webui import emulate_core

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "tools", "spike2_emu")
S3 = os.path.join(ROOT, "tools", "spike3_emu")
GB = 2 ** 30


def _text(name, d=RIG):
    with open(os.path.join(d, name), encoding="utf-8") as fh:
        return fh.read()


def _funcs(*names):
    cm = _text("cardmount.sh")
    out = []
    for n in names:
        m = re.search(r"^%s\(\) \{.*?^\}\n" % re.escape(n), cm, re.S | re.M)
        assert m, n
        out.append(m.group(0))
    return "".join(out)


# A fake s3store.py: `list` prints the trees from their meta files, `remove` deletes one.
FAKE_S3 = r'''
import json, os, shutil, sys
st = os.environ["PAD_SPIKE3_STORE"]
cd = os.path.join(st, "cards")
if sys.argv[1] == "list":
    for cid in sorted(os.listdir(cd)):
        d = json.load(open(os.path.join(cd, cid, "meta")))
        print("tree\t%s\t%d\t%d\t%s\t%s\t/img/%s.img" % (cid, d["last"], 1024, d["state"], d["use"], cid))
elif sys.argv[1] == "remove":
    shutil.rmtree(os.path.join(cd, sys.argv[2]))
'''

# Each 1 MiB file counts as 1 GB (cache_used_kb is replaced to say so) and the cap is 3 GB.
# Store: 4 library cards + 2 Spike 3 trees + 1 cached card = 7 GB.
DRIVER = r"""
set -u
T=$(mktemp -d); trap 'kill $HOLD 2>/dev/null; rm -rf "$T"' EXIT
STORE_ROOT=$T; CACHE=$T/cardcache; STORE_LIBRARY=$T/library; INTAKE=$T/intake; CARDS=$T/cards
LIBRARY=$STORE_LIBRARY; CACHE_KEEP_GB=8; PAD_CARD_COPY_USED=0; S3STORE=$T/s3store.py
mkdir -p "$CACHE" "$CARDS" "$STORE_LIBRARY/.used" "$INTAKE/older versions" "$T/spike3/cards"
printf '%s' "$FAKE_S3" > "$S3STORE"
df() { echo Avail; echo 1073741824; }
cache_used_kb() { local u=0 f; for f in "$CACHE"/*.raw "$STORE_LIBRARY"/*.raw "$T"/spike3/cards/*/blob; do
                  [ -e "$f" ] && u=$((u + $(stat -c %s "$f"))); done; echo $u; }
lib() {   # <name> <intake place or -> <last boot>
    truncate -s 1M "$STORE_LIBRARY/$1"; touch -d "@1000" "$STORE_LIBRARY/$1"
    [ "$2" = - ] || { cp -p "$STORE_LIBRARY/$1" "$INTAKE/$2"; }
    : > "$STORE_LIBRARY/.used/$1"; touch -d "@$3" "$STORE_LIBRARY/.used/$1"
}
tree() {  # <cid> <last> <state>
    mkdir -p "$T/spike3/cards/$1"; truncate -s 1M "$T/spike3/cards/$1/blob"
    echo "{\"last\": $2, \"state\": \"$3\", \"use\": \"-\"}" > "$T/spike3/cards/$1/meta"
}
lib a.raw a.raw 100
lib b.raw "older versions/b.raw" 900
lib lost.raw - 10                     # booted longest ago, but nowhere to copy it from: the last copy
lib inuse.raw inuse.raw 5             # mounted by a run
tree old_tree 50 ok
tree dead_tree 950 changed            # its image was rebuilt since: never used again
truncate -s 1M "$CACHE/recent.raw"; echo "x 1 1" > "$CACHE/recent.src"; : > "$CACHE/recent.boot"; touch -d @800 "$CACHE/recent.boot"
cache_source_state() { echo ok; }
bash -c 'sleep 60; :' _ "$STORE_LIBRARY/inuse.raw" >/dev/null 2>&1 & HOLD=$!
sleep 0.5
store_capped && echo capped
echo "limit $(cache_limit_gb)"; echo 3 > "$STORE_ROOT/.limit_gb"; echo "limit $(cache_limit_gb)"
echo "file $(cache_limit_file)" | sed "s#$T#T#"
store_items | cut -f1,2,3,5,6 | tr '\t' ' '
cache_make_room "" "" 2>&1; echo "rc=$?"
echo "left: $(cd "$STORE_LIBRARY" && ls *.raw | tr '\n' ' ')| $(ls "$T/spike3/cards" | tr '\n' ' ')| $(cd "$CACHE" && ls *.raw 2>/dev/null)"
PAD_CARD_LIBRARY=/x; store_capped || echo "own library: not capped"
"""


@pytest.mark.skipif(not HAS_BASH, reason="needs bash")
@pytest.mark.skipif(sys.platform == "darwin", reason="cardmount.sh speaks GNU stat/touch")
def test_the_store_keeps_under_its_cap_dead_first_never_in_use_never_the_last_copy():
    script = _funcs("cache_stamp", "stamp_key", "cache_valid", "copier_alive", "cache_pinned", "label_mounted",
                    "cache_readers", "cache_in_use", "src_is_scratch", "src_drive_present",
                    "cache_limit_gb", "cache_limit_file", "cache_need_kb", "host_free_kb", "room_say", "victim_say", "cache_settle",
                    "cache_kind", "store_capped", "lib_touch", "lib_last", "lib_source_state", "store_items",
                    "store_item_drop", "cache_make_room")
    script = "FAKE_S3=%s\n" % _sq(FAKE_S3) + script + DRIVER
    out = subprocess.run(["bash", "-s"], input=script.encode(), stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, timeout=120).stdout.decode("utf-8", "replace")
    lines = out.splitlines()
    assert "capped" in lines, out
    assert "limit 40" in lines and "limit 3" in lines, out          # 40 GB unless set
    assert "file T/.limit_gb" in lines, out                          # the cap is the whole store's
    assert "lib a.raw 100 ok -" in lines, out
    assert "lib b.raw 900 ok -" in lines, out                        # its original is in `older versions`
    assert "lib lost.raw 10 lost -" in lines, out
    assert "lib inuse.raw 5 ok mounted" in lines, out
    assert "s3 dead_tree 950 changed -" in lines, out
    ev = [l for l in lines if "evicting" in l]
    assert len(ev) == 4, out
    # the dead tree first, then by last boot: old tree (50), library a (100), the cached card (800)
    assert "Spike 3 card dead_tree" in ev[0], out
    assert "Spike 3 card old_tree" in ev[1], out
    assert "library card a.raw" in ev[2], out
    assert "cached recent" in ev[3], out
    assert all(l.endswith("to keep the store under its 3 GB limit") for l in ev), out
    assert "rc=0" in lines, out
    left = [l for l in lines if l.startswith("left: ")][0]
    # lost.raw (booted longest ago) and inuse.raw stay; so does b, booted most recently
    assert left.split("|")[0] == "left: b.raw inuse.raw lost.raw ", out
    assert left.split("|")[1].strip() == "", out
    assert "own library: not capped" in lines, out


def _sq(s):
    return "'" + s.replace("'", "'\\''") + "'"


def test_a_boot_stamps_the_library_card_and_the_commands_exist():
    cm = _text("cardmount.sh")
    pick = cm[cm.index("cache_pick() {"):]
    assert 'lib_touch "$lib"' in pick and 'lib_touch "$(readlink -f "$img")"' in pick
    assert 'if [ "${1:-}" = "--cache-fit" ]; then' in cm
    lst = cm[cm.index('if [ "${1:-}" = "--cache-list" ]; then'):cm.index('if [ "${1:-}" = "--cache-drop" ]; then')]
    assert "stored" in lst
    drop = cm[cm.index('if [ "${1:-}" = "--cache-drop" ]; then'):cm.index('if [ "${1:-}" = "--cache-limit" ]; then')]
    assert "store_item_drop" in drop


def test_fill_takes_nothing_by_default_and_fits_the_cap():
    pc = _text("precache.sh")
    assert 'if [ "${1:-}" = --take ]; then TAKE=1' in pc
    assert "--cache-fit" in pc
    assert "copied in on their first boot" in pc
    ps = _text("cardstore.ps1")
    assert "'cap'" in ps and "--cache-limit $CapGB" in ps


# ------------------------------------------------------------------ Spike 3 trees
def _s3():
    sys.path.insert(0, S3)
    try:
        import s3store
    finally:
        sys.path.remove(S3)
    return s3store


def test_spike3_trees_list_least_recently_used_with_their_state(tmp_path, capsys, monkeypatch):
    s3 = _s3()
    store = tmp_path / "spike3"
    img_dir = tmp_path / "cards"
    img_dir.mkdir()
    imgs = {}
    for cid, last in (("new_card", 2000), ("old_card", 1000), ("gone_card", 1500), ("lost_card", 500)):
        tree = store / "cards" / cid
        (tree / "games").mkdir(parents=True)
        (tree / "games" / "f").write_bytes(b"x" * 8192)
        img = img_dir / (cid + ".img")
        img.write_bytes(b"i")
        imgs[cid] = img
        doc = {"image": str(img), "image_bytes": 1, "image_mtime": int(img.stat().st_mtime)}
        (tree / "manifest.json").write_text(json.dumps(doc))
        s3.touch_used(str(tree))
        os.utime(str(tree / s3.USED_STAMP), (last, last))
    # a deleted scratch image is dead; one deleted from a folder of somebody's own may be the last copy
    scratch = tmp_path / "PAD-1234"
    scratch.mkdir()
    gone = scratch / "gone_card.img"
    gone.write_bytes(b"i")
    doc = {"image": str(gone), "image_bytes": 1, "image_mtime": int(gone.stat().st_mtime)}
    (store / "cards" / "gone_card" / "manifest.json").write_text(json.dumps(doc))
    os.utime(str(store / "cards" / "gone_card" / s3.USED_STAMP), (1500, 1500))
    gone.unlink()
    imgs["lost_card"].unlink()
    assert s3.is_scratch("/mnt/c/tmp/PAD-1234/x.img") and s3.is_scratch(r"C:\tmp\PAD-1234\x.img")
    assert not s3.is_scratch("/mnt/d/Pinball/images/Stern/spike3/pokemon_le-0_87_0.img")
    # pytest's own temp folder is scratch too: here only the PAD-1234 folder is
    monkeypatch.setattr(s3, "is_scratch", lambda p: "PAD-1234" in p)
    s3.cmd_list(type("A", (), {"store": str(store)})())
    rows = [l.split("\t") for l in capsys.readouterr().out.splitlines()]
    assert [r[1] for r in rows] == ["lost_card", "old_card", "gone_card", "new_card"]
    state = {r[1]: r[4] for r in rows}
    assert state == {"lost_card": "lost", "old_card": "ok", "gone_card": "gone", "new_card": "ok"}
    assert all(r[0] == "tree" and r[5] == "-" and int(r[3]) > 0 for r in rows)


def test_a_new_tree_fits_the_store_to_its_cap():
    src = _text("s3store.py", S3)
    build = src[src.index("def cmd_build"):src.index("def fit_store")]
    assert "fit_store(store, cid)" in build
    # PAD-2088: after the store lock is let go - the eviction's `s3store.py remove` takes that lock too
    assert build.index("os.close(lockfd)") < build.index("fit_store(store, cid)")
    assert '"--cache-fit", "--keep", "s3:" + keep' in src


# ------------------------------------------------------------------ the app
LIST = (
    "entry\tgz_med\t9437184\t15000000\t%d\t/mnt/d/gz.raw\n"
    "state\tgz_med\tok\t-\t0\n"
    "stored\tlib\tGodzilla_LE_1_16.raw\t7340032\t%d\tok\t-\n"
    "stored\ts3\tpokemon_le-0_87_0\t20971520\t0\tlost\t-\n"
    "stored\tlib\tFoo_LE.raw\t7340032\t%d\tok\tmounted\n"
    "limit\t40\t31457280\t/mnt/wsl/cards/cardcache\tstore\n"
    "disk\t200000000\t419225600\n"
) % (1_800_000_000, 1_799_000_000, 1_799_500_000)


def test_the_stored_lines_parse_and_the_cache_rows_do_not_change():
    stored = emulate_core.parse_cache_stored(LIST)
    assert [(s["kind"], s["id"], s["state"], s["use"]) for s in stored] == [
        ("lib", "Godzilla_LE_1_16.raw", "ok", ""),
        ("s3", "pokemon_le-0_87_0", "lost", ""),
        ("lib", "Foo_LE.raw", "ok", "mounted")]
    rows, _disk = emulate_core.parse_cache_list(LIST)
    assert [r["label"] for r in rows] == ["gz_med"]          # the clean-up never sees store items
    assert emulate_core.parse_cache_stored("entry\tx\t1\t1\t0\t/x\n") == []


def test_manage_disk_space_lists_the_store_and_its_cap(monkeypatch):
    from pinball_decryptor.webui import emu_cache, shellx_disk

    class Out:
        stdout = LIST.encode()
    monkeypatch.setattr(emu_cache, "_emu_rig", lambda: (lambda *a: ["x"], emulate_core.parse_cache_list))
    monkeypatch.setattr(emu_cache.subprocess, "run", lambda *a, **k: Out())
    entries, usage = emu_cache.scan_emu_cache()
    by = {e["path"]: e for e in entries}
    assert set(by) == {"gz_med", "lib:Godzilla_LE_1_16.raw", "s3:pokemon_le-0_87_0", "lib:Foo_LE.raw"}
    assert by["s3:pokemon_le-0_87_0"]["manufacturer"] == "Stern Spike 3 on the card store"
    assert "only copy" in by["s3:pokemon_le-0_87_0"]["detail"]
    assert by["lib:Foo_LE.raw"]["live"] and not by["lib:Godzilla_LE_1_16.raw"]["live"]
    # the last copy cannot be ticked, so Clean all leaves it
    assert by["s3:pokemon_le-0_87_0"]["live"] and by["s3:pokemon_le-0_87_0"]["held"]
    assert usage["cap"] == 40 * GB and usage["cap_used"] == 30 * GB

    mix = shellx_disk.DiskMixin.__new__(shellx_disk.DiskMixin)
    mix._disk = {"usage": {shellx_disk.LOC_WSL: None, shellx_disk.LOC_HOST: None, shellx_disk.LOC_EMU: usage},
                 "entries": [dict(e, location=shellx_disk.LOC_EMU) for e in entries],
                 "wsl_ok": False, "wsl_msg": "", "vhdx": None}
    bars = mix._bar_texts()
    emu = [b for b in bars if b["key"] == shellx_disk.LOC_EMU][0]
    assert emu["extra"] == "30.00 GiB used of its 40.00 GiB cap"


@pytest.mark.parametrize("code", ("de", "es", "fr"))
def test_the_new_rows_and_tile_translate(code):
    from pinball_decryptor.webui import i18n
    cat = i18n.catalog(code)
    for s in ("pokemon_le-0_87_0   last booted 2026-11-30 12:00   "
              "(only copy: its image is gone, so it is never removed for space)",
              "gz-1_16_0   (its image changed or is gone: removed first)",
              "30.00 GiB used of its 40.00 GiB cap",
              "Stern Spike 3 on the card store"):
        out = cat.lookup(i18n.normalize(s))
        assert out, (code, s)
        for word in ("booted", "store", "removed", "used of", "only copy"):
            assert word not in out, (code, out)


def test_a_last_copy_row_says_so_not_in_use():
    from pinball_decryptor.webui import shellx_disk
    src = open(shellx_disk.__file__, encoding="utf-8").read()
    assert '"held": bool(e.get("held"))' in src
    assert 'if e.get("live") and not e.get("held") else ""' in src
    js = open(os.path.join(os.path.dirname(shellx_disk.__file__), "static", "js", "shellx_dialogs.js"),
              encoding="utf-8").read()
    assert "r.held ?" in js and ">last copy</span>" in js
