"""What a machine on the network has on its SD card, read over remote access (the Networked machines tab).

Simon (2026-12-12): "add a tab below Write: Networked Machines. In that tab's panel show a list of available
compatible machines on the user's network, let them choose a machine and then show a mockup of the boot screen of
the machine along with details about what each item is and the space it takes. Show the capacity of the SD card,
what the machine is and so on."

:func:`survey` logs in with this computer's key (the login Send to machine uses) and READS: nothing on the machine is
changed.  A partition that is not mounted (a multi-boot card's partition 7 while the game on partition 3 runs) is
mounted read-only with ``noload`` (no journal replay, so not one block is written) for as long as ``du`` takes, then
unmounted.  :func:`parse` turns the machine's answer into the tab's facts; it needs no machine, so the tests feed it
text.

The boot menu is the one PAD's multi-boot and test cards carry: ``/usr/local/codeselect/images.conf`` (written by
``mkmulticard.py``).  A one-game card has none: it starts straight into its game.

Spike 3 (PAD-2147): every partition but the boot one is locked (LUKS), so the machine mounts them through
device-mapper; ``@@dm`` ties each ``dm-N`` back to its partition.  A PAD multi-boot card keeps every game's tree in
the games partition (``/games/pad/imgN``, the menu's list ``/games/pad/images.conf``; ``mks3multi.py``) and binds the
chosen one over ``/games``, which hides ``/games/pad``.  The games volume is then mounted a second time, read-only,
at ``/run/pad-look-games`` for as long as the reading takes, and unmounted: nothing on it is written.
"""

import os
import posixpath
import re

#: the boot menu's list on the card's system partition (``remote_send.TESTCARD_CONF``)
MENU_CONF = "/usr/local/codeselect/images.conf"
MENU_MEDIA = "/usr/local/codeselect/media"
#: where a test card's files sit when the conf names no test_dir
TEST_DIR = "/games/padtest"
#: a picture bigger than this is not copied for the mockup (the menu's own art is a few hundred KB)
ART_MAX = 8 * 1024 * 1024

#: what each partition of a Stern Spike 2 card is for (a PAD multi-boot card adds 7)
ROLES = {
    1: ("Boot", "the start-up loader and Linux kernel"),
    2: ("System", "Linux, Stern's own programs and, on a PAD card, the boot menu"),
    3: ("Games", "the game's code, pictures, videos and sounds (/games)"),
    4: ("Extended", "a container for partitions 5 to 7; it holds no files itself"),
    5: ("Data", "the game's settings, audits and high scores (/data)"),
    6: ("Dump", "logs and crash reports (/dump)"),
    7: ("Multi-boot", "the other games of a PAD multi-boot card"),
}

#: what each partition of a Stern Spike 3 card is for; all but the first are locked with the machine's key
ROLES_S3 = {
    1: ("Boot", "the signed start-up loader and Linux kernel"),
    2: ("System", "Linux and Stern's own programs (locked)"),
    3: ("Data", "the game's settings, audits and high scores (/data, locked)"),
    4: ("Extended", "a container for partitions 5 and 6; it holds no files itself"),
    5: ("Connectivity", "Insider Connected, Wi-Fi, logs and crash reports (/connectivity, locked)"),
    6: ("Games", "the game's code, pictures, videos and sounds (/games, locked); a PAD multi-boot card keeps "
                 "every game here"),
}

#: partitions whose folders are listed one by one (the ones that hold games); the others are only totalled
GAME_PARTS = (3, 7)
GAME_PARTS_S3 = (6,)
#: where a Spike 3 multi-boot card's menu pictures are copied for the survey when its folder is hidden
S3_LOOK_MEDIA = "/tmp/pad-look-media"

# Spike 3: the top of the games volume in $G (the hidden one mounted read-only at /run/pad-look-games when the
# chosen game is bound over /games; $t set when it is ours to unmount).
S3_TOP = r"""
G=/games; t=
if [ ! -f /games/pad/images.conf ] && [ "$(awk '$2 == "/games"' /proc/mounts | wc -l)" -gt 1 ]; then
  dev=$(awk '$2 == "/games" {print $1; exit}' /proc/mounts); G=/run/pad-look-games; mkdir -p $G
  if mount -o ro $dev $G 2>/dev/null || { mount $dev $G 2>/dev/null && { mount -o remount,bind,ro $G 2>/dev/null || { umount $G; false; }; }; }; then
    t=1
  else
    rmdir $G 2>/dev/null; G=
  fi
fi
"""

_SECTION = re.compile(r"^@@(\w+)(?: (.*))?$")

SURVEY_SCRIPT = r"""
echo "@@game"; readlink /games/game 2>/dev/null
echo "@@host"; cat /etc/hostname 2>/dev/null
echo "@@sidx"; ls /games/spk/index 2>/dev/null
echo "@@spike"
if grep -q "Spike 3" /etc/issue 2>/dev/null || [ -d /games/spike3 ]; then echo spike3; elif [ -d /usr/local/spike ]; then echo spike2; fi
echo "@@card"; cat /sys/block/mmcblk0/size 2>/dev/null
for k in name manfid oemid date type; do echo "$k=$(cat /sys/block/mmcblk0/device/$k 2>/dev/null)"; done
echo "@@parts"
for d in /sys/block/mmcblk0/mmcblk0p*; do [ -e "$d/start" ] && echo "${d##*mmcblk0p} $(cat $d/start) $(cat $d/size)"; done
echo "@@disks"
for d in /sys/block/mmcblk[1-9] /sys/block/sd[a-z]; do
  [ -e "$d/size" ] && echo "${d##*/} $(cat $d/size) $(cat $d/device/name 2>/dev/null)"
done
echo "@@mounts"; cat /proc/mounts
echo "@@df"; df -k 2>/dev/null
echo "@@conf"; cat %(conf)s 2>/dev/null
echo "@@media"; ls -l %(media)s 2>/dev/null
echo "@@last"; cat /data/codeselect.last 2>/dev/null
echo "@@sternupd"; ls /connectivity/update 2>/dev/null
echo "@@guarded"; grep -q "PAD update guard" /etc/init.d/update 2>/dev/null && echo yes
echo "@@guardlog"; tail -n 3 %(glog)s 2>/dev/null
echo "@@autooff"
if [ -f %(progs)s ]; then
  while read -r p s o w; do
    [ -f "$p" ] && [ "$(stat -L -c %%s "$p" 2>/dev/null)" = "$s" ] && \
      [ "$(hexdump -v -s "$o" -n 4 -e '4/1 "%%02x"' "$p" 2>/dev/null)" = "$w" ] && echo yes
  done < %(progs)s
fi
echo "@@dm"
for d in /sys/block/dm-*; do [ -e "$d/dm/name" ] && echo "${d##*/} $(cat $d/dm/name) $(ls $d/slaves 2>/dev/null | head -n 1)"; done
if grep -q "Spike 3" /etc/issue 2>/dev/null || [ -d /games/spike3 ]; then
%(top)s
  if [ -n "$G" ] && [ -f $G/pad/images.conf ]; then
    echo "@@conf"; cat $G/pad/images.conf
    echo "@@media"; ls -l $G/pad/media 2>/dev/null
    echo "@@mediadir"
    if [ -n "$t" ]; then
      rm -rf %(look)s; mkdir -p %(look)s
      for a in $(awk -F'|' '/^[ \t]*image[ \t]*=/ {print $4}' $G/pad/images.conf); do
        f=$G/pad/media/${a##*/}
        [ -f "$f" ] && [ "$(wc -c < "$f")" -le %(max)d ] && cp "$f" %(look)s/
      done
      echo %(look)s
    else
      echo $G/pad/media
    fi
    echo "@@last"; cat /tmp/padselect.choice 2>/dev/null
    echo "@@imgs"; for d in $G/pad/img*; do [ -d "$d" ] && echo "${d##*/} $(readlink $d/game)"; done
  fi
  [ -n "$t" ] && { umount $G; rmdir $G; }
fi
""" % {"conf": MENU_CONF, "media": MENU_MEDIA, "top": S3_TOP, "look": S3_LOOK_MEDIA, "max": 8 * 1024 * 1024,
       "glog": "/dump/pad-update-guard.log", "progs": "/etc/pad-update-guard.programs"}

# One partition: its file system's own counts, then (games partitions) each top-level folder's size.  Mounted
# read-only and noload when it is not mounted already, and unmounted again.
PART_SCRIPT = r"""
n=%(n)d; dev=%(dev)s
echo "@@part $n"
dumpe2fs -h $dev 2>/dev/null | grep -E '^(Block count|Free blocks|Block size|Filesystem volume name):'
if [ %(list)d = 1 ]; then
  mp=$(awk -v d=$dev '$1 == d {print $2; exit}' /proc/mounts); tmp=
  if [ -z "$mp" ]; then
    mp=/run/pad-look-p$n
    if mkdir -p $mp && mount -t ext4 -o ro,noload $dev $mp 2>/dev/null; then tmp=1; else rmdir $mp 2>/dev/null; mp=; fi
  fi
  if [ -n "$mp" ]; then
    echo "mount=$mp"
    echo "game=$(readlink $mp/game 2>/dev/null)"
    for e in "$mp"/* "$mp"/.[!.]*; do
      [ -d "$e" ] && [ ! -L "$e" ] && [ "${e##*/}" != lost+found ] && du -sk "$e" 2>/dev/null
    done
    [ -n "$tmp" ] && { umount $mp; rmdir $mp; }
  fi
fi
"""

# Spike 3: the games volume's top-level folders, and each multi-boot image's tree, as ``part 6`` lines.
S3_GAMES_SCRIPT = r"""
%(top)s
if [ -n "$G" ]; then
  echo "@@part 6"
  echo "mount=/games"
  echo "game=$(readlink $G/game 2>/dev/null)"
  for e in "$G"/* "$G"/.[!.]*; do
    [ -d "$e" ] && [ ! -L "$e" ] && [ "${e##*/}" != lost+found ] && du -sk "$e" 2>/dev/null
  done
  echo "@@imgsize"
  for d in $G/pad/img*; do [ -d "$d" ] && du -sk "$d" 2>/dev/null; done
  [ -n "$t" ] && { umount $G; rmdir $G; }
fi
""" % {"top": S3_TOP}

TEST_SCRIPT = r"""
echo "@@test"; du -sk %(dir)s 2>/dev/null
"""


def _q(s):
    return "'" + str(s).replace("'", "'\\''") + "'"


def sections(text):
    """``{name: [lines]}`` (``part`` sections keyed ``part 3``)."""
    out, cur = {}, None
    for line in (text or "").splitlines():
        m = _SECTION.match(line.strip())
        if m:
            cur = m.group(1) + ((" " + m.group(2)) if m.group(2) else "")
            out.setdefault(cur, [])
        elif cur is not None:
            out[cur].append(line.rstrip("\r"))
    return out


def _kv(lines):
    out = {}
    for line in lines:
        if "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def parse_conf(text):
    """images.conf -> ``{'images': [{device, title, sub, art, ...}], 'tests': [...], 'settings': {key: value}}``.
    The ``|`` splits the title from its subtitle exactly as the machine does."""
    images, tests, settings, scores = [], [], {}, []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        if k == "image":
            f = v.split("|")
            f += [""] * (7 - len(f))
            images.append(dict(device=f[0].strip(), title=f[1].strip(), sub=f[2].strip(), art=f[3].strip(),
                               anim=f[4].strip(), music=f[5].strip()))
        elif k.startswith("test_") and k not in ("test_dir",):
            name, _sep, label = v.partition("|")
            tests.append(dict(kind=k[len("test_"):], file=name.strip(), label=label.strip()))
        elif k == "scores":
            scores.append(v)
        else:
            settings[k] = v.strip()
    return dict(images=images, tests=tests, settings=settings)


def _df(lines):
    """``{mount point: (device, size KiB, used KiB, free KiB)}``."""
    out = {}
    for line in lines[1:]:
        p = line.split()
        if len(p) >= 6 and p[1].isdigit():
            out[p[5]] = (p[0], int(p[1]), int(p[2]), int(p[3]))
    return out


def _mounts(lines):
    """``{device: mount point}`` (the first of each)."""
    out = {}
    for line in lines:
        p = line.split()
        if len(p) >= 2 and p[0].startswith("/dev/") and p[0] not in out:
            out[p[0]] = p[1]
    return out


def _part_fs(lines):
    """A ``part N`` section -> ``{'size', 'used', 'free', 'label', 'mount', 'game', 'folders'}`` (bytes)."""
    kv, folders = {}, []
    for line in lines:
        if ":" in line and not line.startswith(("mount=", "game=")) and not line[:1].isdigit():
            k, v = line.split(":", 1)
            kv[k.strip()] = v.strip()
        elif line.startswith(("mount=", "game=")):
            k, v = line.split("=", 1)
            kv[k] = v.strip()
        else:
            m = re.match(r"^(\d+)\s+(.+)$", line.strip())
            if m:
                folders.append(dict(name=posixpath.basename(m.group(2).rstrip("/")),
                                    bytes=int(m.group(1)) * 1024))
    label = kv.get("Filesystem volume name", "")
    out = dict(label="" if label == "<none>" else label, mount=kv.get("mount", ""),
               game=_game_dir(kv.get("game", "")), folders=sorted(folders, key=lambda f: -f["bytes"]))
    try:
        bs = int(kv["Block size"])
        out["size"] = int(kv["Block count"]) * bs
        out["free"] = int(kv["Free blocks"]) * bs
        out["used"] = out["size"] - out["free"]
    except (KeyError, ValueError):
        pass
    return out


def _game_dir(link):
    """``godzilla_le/game`` or ``/games/godzilla_le/game`` -> ``godzilla_le``."""
    parts = (link or "").strip().strip("/").split("/")
    # a Spike 3 multi-boot card's /games/game is its menu's hook (pad/padselect.sh), not a game
    return parts[-2] if len(parts) >= 2 and parts[-1] == "game" else ""


def _part_no(device):
    m = re.match(r"^/dev/mmcblk0p(\d+)$", (device or "").strip())
    return int(m.group(1)) if m else None


#: what a top-level folder of a games partition is
FOLDER_WORDS = {
    "spk": "Stern's sound package",
    ".pad_project": "the PAD project this card was built from, kept on the card",
    "padtest": "the TEST CARD's pictures, videos, scenes and sounds",
    "testcard": "the test card's own files",
    "conagent": "Stern's Insider Connected agent",
    "pad": "the games of a PAD multi-boot card, one folder each, and its menu",
    "spike3": "Stern's boot screen and service menu",
}


def folder_words(name, game=""):
    if name == game:
        return "the game: its code, pictures, videos and sounds"
    return FOLDER_WORDS.get(name, "")


def dm_parts(lines):
    """``@@dm`` lines (``dm-0 <name> mmcblk0p2``) -> ``{partition number: [the devices it is mounted as]}``."""
    out = {}
    for line in lines or []:
        p = line.split()
        if len(p) == 3:
            m = re.match(r"^mmcblk0p(\d+)$", p[2])
            if m:
                out.setdefault(int(m.group(1)), []).extend(["/dev/" + p[0], "/dev/mapper/" + p[1]])
    return out


def platform_of(sec):
    """``'spike3'``, ``'spike2'`` or ``''`` from a survey's ``@@spike`` section."""
    words = " ".join(sec.get("spike") or [])
    return "spike3" if "spike3" in words else "spike2" if "spike2" in words else ""


def parse(text, test_text=""):
    """The machine's answer (:data:`SURVEY_SCRIPT` + a :data:`PART_SCRIPT` per partition, and the test folder's
    size) -> the tab's facts.  Sizes in bytes."""
    sec = sections(text + "\n" + (test_text or ""))
    platform = platform_of(sec)
    # parity: dispatch, each era has its own card layout
    s3 = platform == "spike3"
    dm = dm_parts(sec.get("dm"))
    game = _game_dir((sec.get("game") or [""])[0])
    host = ((sec.get("host") or [""])[0]).strip()
    card_lines = sec.get("card") or []
    card = _kv(card_lines[1:])
    try:
        card_bytes = int(card_lines[0].strip()) * 512
    except (IndexError, ValueError):
        card_bytes = 0
    mounts = _mounts(sec.get("mounts") or [])
    df = _df(sec.get("df") or [])
    parts = []
    for line in sec.get("parts") or []:
        p = line.split()
        if len(p) != 3 or not all(x.isdigit() for x in p):
            continue
        n, start, size = int(p[0]), int(p[1]), int(p[2])
        role, what = (ROLES_S3 if s3 else ROLES).get(n, ("Partition %d" % n, ""))  # parity: dispatch, each era has its own partition roles
        dev = "/dev/mmcblk0p%d" % n
        mount = next((mounts[d] for d in [dev] + dm.get(n, []) if d in mounts), "") or (
            "/" if n == 2 and "/dev/root" in mounts else "")
        rec = dict(n=n, role=role, what=what, start=start * 512, bytes=size * 512, mount=mount,
                   used=None, free=None, fs_size=None, label="", game="", folders=[])
        fs = _part_fs(sec.get("part %d" % n) or [])
        rec.update(label=fs.get("label", ""), game=fs.get("game", ""), folders=fs.get("folders", []))
        if "size" in fs:
            rec.update(fs_size=fs["size"], used=fs["used"], free=fs["free"])
        m = rec["mount"]
        if m and m in df and rec["used"] is None:
            _d, size_k, used_k, free_k = df[m]
            rec.update(fs_size=size_k * 1024, used=used_k * 1024, free=free_k * 1024)
        for f in rec["folders"]:
            f["what"] = folder_words(f["name"], rec["game"])
        parts.append(rec)
    parts.sort(key=lambda r: r["n"])
    disks = []
    for line in sec.get("disks") or []:
        p = line.split(None, 2)
        if len(p) >= 2 and p[1].isdigit():
            dev = "/dev/%s" % p[0]
            mp = mounts.get(dev + "p1", "") or mounts.get(dev + "1", "") or mounts.get(dev, "")
            use = df.get(mp)
            disks.append(dict(name=p[0], bytes=int(p[1]) * 512, model=(p[2] if len(p) > 2 else "").strip(),
                              mount=mp, used=use[2] * 1024 if use else None))
    conf_text = "\n".join(sec.get("conf") or [])
    menu = parse_conf(conf_text) if conf_text.strip() else None
    test_k = None
    for line in sec.get("test") or []:
        m = re.match(r"^(\d+)\s", line.strip())
        if m:
            test_k = int(m.group(1))
    running = next((r["n"] for r in parts if r["mount"] == "/games"), None)
    last = ((sec.get("last") or [""])[0]).strip()
    media = {}
    for line in sec.get("media") or []:
        p = line.split()
        if len(p) >= 9 and p[4].isdigit():
            media[p[-1]] = int(p[4])
    imgs = {}
    for line in sec.get("imgs") or []:
        name, _sep, link = line.strip().partition(" ")
        if name:
            imgs[name] = dict(game=_game_dir(link), bytes=None)
    for line in sec.get("imgsize") or []:
        m = re.match(r"^(\d+)\s+(.+)$", line.strip())
        if m and posixpath.basename(m.group(2).rstrip("/")) in imgs:
            # parity: dispatch, each era has its own card layout
            imgs[posixpath.basename(m.group(2).rstrip("/"))]["bytes"] = int(m.group(1)) * 1024
    out = dict(game=game, host=host, spike2=platform == "spike2", platform=platform, card_bytes=card_bytes,
               card=dict(name=card.get("name", "").strip(), maker=card.get("manfid", ""),
                         oem=card.get("oemid", ""), date=card.get("date", ""), type=card.get("type", "")),
               parts=parts, disks=disks, running=running, media=media,
               last=int(last) if last.isdigit() else None, imgs=imgs,
               game_parts=GAME_PARTS_S3 if s3 else GAME_PARTS,  # parity: dispatch, each era has its own game partitions
               media_dir=((sec.get("mediadir") or [""])[0]).strip() or MENU_MEDIA)
    from . import machine_build
    # PAD-2443: the build it runs, by its own index of the release
    # parity: Stern numbers its two boards' releases apart
    out["build"] = machine_build.pick(sec.get("sidx") or [], game, platform == "spike3")
    out["stern_update"] = stern_update(sec)
    out["kind"] = ("testcard" if menu and menu["settings"].get("testcard", "").lower() == "on"
                   else "menu" if menu is not None else "game")
    out["menu"] = _menu(menu, parts, test_k, running, out) if menu is not None else None
    return out


def stern_update(sec):
    """Simon (2026-12-17): a Stern update Insider Connected downloaded, and what PAD's update guard did with it ->
    ``{version, build, game, waiting, asked, guarded, auto_off, last}`` or None when there is nothing to say. *auto_off*: the
    running game's automatic install was turned off by a Write (the guard's programs list matches the program)."""
    names = [l.strip() for l in sec.get("sternupd") or [] if l.strip()]
    spks = [n for n in names if ".spk" in n.lower()]
    log = [l.strip() for l in sec.get("guardlog") or [] if l.strip()]
    if not spks and not log:
        return None
    m = re.search(r"-(\d+)_(\d+)_(\d+)_spike", spks[0]) if spks else None
    version = "%s.%s" % (m.group(1), m.group(2)) + ("" if m.group(3) == "0" else "." + m.group(3)) if m else ""
    # PAD-2208: its numbers too, so My machines can offer Update to it without the daily code check
    build = [int(m.group(1)), int(m.group(2)), int(m.group(3))] if m else []
    game = spks[0][:m.start()].rsplit("/", 1)[-1].lower() if m else ""     # godzilla_le-1_17_0_spike2.spk
    return dict(version=version, build=build, game=game, waiting=bool(spks), asked="UPDATE_REQUESTED" in names,
                guarded=any(l.strip() == "yes" for l in sec.get("guarded") or []),
                auto_off=any(l.strip() == "yes" for l in sec.get("autooff") or []),
                last=log[-1] if log else "")


def _menu(conf, parts, test_k, running, facts):
    """The boot menu's items, each with what it is, where it is kept and the space it takes."""
    st = conf["settings"]
    by_n = {r["n"]: r for r in parts}
    test_dir = st.get("test_dir") or TEST_DIR
    test_name = posixpath.basename(test_dir.rstrip("/"))
    items = []
    for i, im in enumerate(conf["images"]):
        dev = im["device"]
        n = _part_no(dev)
        rec = dict(i=i, title=im["title"], sub=im["sub"], art=im["art"], device=dev, part=n, kind="game",
                   bytes=None, parts=[], game="", running=False, where="")
        if dev == "testcard":
            rec.update(kind="testcard", where=test_dir, bytes=test_k * 1024 if test_k is not None else None,
                       what="Test pictures, videos, scenes and sounds: %d item%s" % (
                           len(conf["tests"]), "" if len(conf["tests"]) == 1 else "s"))
            rec["tests"] = conf["tests"]
        elif re.match(r"^img\d+$", dev) and dev in facts.get("imgs", {}):
            im_f = facts["imgs"][dev]
            rec.update(game=im_f["game"], where="the games partition (/games/pad/%s)" % dev, bytes=im_f["bytes"],
                       running=facts.get("last") == i,
                       what="A game card: %s" % (im_f["game"] or "game files"))
        elif n in by_n:
            p = by_n[n]
            keep = [f for f in p["folders"] if f["name"] != test_name]
            rec.update(game=p["game"], where="partition %d (%s)" % (n, p["role"].lower()), parts=keep,
                       running=running == n,
                       bytes=(sum(f["bytes"] for f in keep) if keep else p["used"]),
                       what="A game card: %s" % (p["game"] or "game files"))
        else:
            rec.update(where=dev, what="A game card on %s" % dev)
        items.append(rec)
    try:
        default = int(st.get("default", "0"))
    except ValueError:
        default = 0
    return dict(items=items, settings=st, heading=st.get("heading", ""), default=default,
                theme=st.get("theme", ""), colors={k[len("color_"):]: v for k, v in st.items()
                                                   if k.startswith("color_")},
                tests=conf["tests"])


def survey(machine, art_dir=None, log=None):
    """Read *machine* (a :class:`remote_send.SshMachine`): :func:`parse`'s facts, with each menu picture copied to
    *art_dir* (``item['art_file']``).  Read only."""
    _rc, first = machine.sh(SURVEY_SCRIPT, check=False, timeout=60)
    sec = sections(first)
    # parity: dispatch, each era has its own card layout
    s3 = platform_of(sec) == "spike3"
    dm = dm_parts(sec.get("dm"))
    nums = []
    for line in sec.get("parts") or []:
        p = line.split()
        if p and p[0].isdigit() and int(p[0]) != 4:
            nums.append(int(p[0]))
    # parity: dispatch, each era has its own partition script
    script = "".join(PART_SCRIPT % dict(n=n, dev=(dm[n][0] if s3 and n in dm else "/dev/mmcblk0p%d" % n),
                                        # parity: dispatch, each era has its own partition script
                                        list=1 if n in GAME_PARTS and not s3 else 0) for n in nums)
    if s3:  # parity: dispatch, each era has its own extra games script
        script += S3_GAMES_SCRIPT
    _rc, more = machine.sh(script, check=False, timeout=600) if script else (0, "")
    conf = parse_conf("\n".join(sec.get("conf") or []))
    test_text = ""
    if sec.get("conf") and any(im["device"] == "testcard" for im in conf["images"]):
        _rc, test_text = machine.sh(TEST_SCRIPT % dict(dir=_q(conf["settings"].get("test_dir") or TEST_DIR)),
                                    check=False, timeout=300)
    facts = parse(first + "\n" + (more or ""), test_text)
    if art_dir and facts.get("menu"):
        os.makedirs(art_dir, exist_ok=True)
        for it in facts["menu"]["items"]:
            name = posixpath.basename(it.get("art") or "")
            if not name or facts["media"].get(name, 0) > ART_MAX:
                continue
            local = os.path.join(art_dir, name)
            try:
                machine.sftp.get(posixpath.join(facts["media_dir"], name), local)
                it["art_file"] = local
            except (OSError, IOError) as e:
                if log:
                    log("Couldn't copy the menu picture %s: %s" % (name, e))
    if facts.get("media_dir") == S3_LOOK_MEDIA:
        machine.sh("rm -rf %s" % S3_LOOK_MEDIA, check=False, timeout=30)
    return facts


# ---- words -----------------------------------------------------------------------------------------------------
#: SD card makers by their registered id (the card's own CID; the common ones)
CARD_MAKERS = {
    0x01: "Panasonic", 0x02: "Toshiba / Kioxia", 0x03: "SanDisk", 0x1b: "Samsung", 0x1d: "ADATA",
    0x27: "Phison", 0x28: "Lexar", 0x31: "Silicon Power", 0x41: "Kingston", 0x74: "Transcend",
    0x82: "Sony", 0x9c: "Sony / Angelbird", 0x9f: "Kingston",
}


def card_maker(manfid):
    """``0x000003`` -> ``SanDisk``; ``""`` when the id is not a known one."""
    try:
        return CARD_MAKERS.get(int(manfid, 16), "")
    except (TypeError, ValueError):
        return ""


def size_words(n):
    """Bytes as a person reads them: ``"250 GB"``, ``"1.4 GB"``, ``"52 MB"`` (decimal, as on the card's label)."""
    if n is None:
        return ""
    n = float(n)
    for unit, step in (("TB", 1e12), ("GB", 1e9), ("MB", 1e6), ("KB", 1e3)):
        if n >= step:
            v = n / step
            return ("%.0f %s" if v >= 100 or v == int(v) else "%.1f %s") % (v, unit)
    return "%d bytes" % n


def label_size(n):
    """The size printed on the card: its capacity rounded to the sizes cards are sold in (a "256 GB" card holds
    about 250 GB)."""
    if not n:
        return ""
    for gb in (1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024, 2048):
        if n <= gb * 1e9 * 1.0001 and n >= gb * 1e9 * 0.85:
            return "%d GB" % gb if gb < 1024 else "%d TB" % (gb // 1024)
    return ""


def _secs(v, default):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def menu_words(settings):
    """The boot menu's own settings, said plainly: ``[(name, words)]`` (the card's images.conf)."""
    st = settings or {}
    out = []
    how = (st.get("boot_menu") or "menu").lower()
    out.append(("Shown", {
        "menu": "At every power-up.",
        "flipper": "At every power-up, and when the right flipper is held 5 s with no game on.",
        "hidden": "Only when the right flipper is held: at power-up, or for 5 s with no game on. "
                  "Otherwise the last game played starts.",
    }.get(how, how)))
    t = _secs(st.get("timeout"), 15)
    out.append(("Timeout", "None: the menu waits for a pick." if t == 0 else
                "%d s, then the highlighted game starts by itself." % t))
    if how in ("flipper", "hidden"):
        g = _secs(st.get("flip_guard"), 60)
        out.append(("Flipper hold", "Counts once the flippers have been off for %d s after a game." % g))
    b = _secs(st.get("back_hold"), 3)
    out.append(("Coin door hold", "Off." if b == 0 else
                "Holding the coin door button %d s in a game restarts into the menu." % b))
    if (st.get("menu_rows") or "").lower() == "on":
        out.append(("Service menu", "Each game's BOOT MENU and BOOT MENU TIMER rows can change it."))
    if st.get("theme"):
        out.append(("Theme", st["theme"].capitalize()))
    return out
