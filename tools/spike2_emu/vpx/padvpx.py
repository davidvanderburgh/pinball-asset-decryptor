#!/usr/bin/env python3
"""padvpx.py - the Visual Pinball kit: patch a table, register the controller,
name the card a title boots, start or stop a run by hand.

    padvpx patch "<table.vpx>" [--out DIR] [--card IMAGE] [--title TITLE] [--prefer TITLE]
        Recognise the table (each map carries the words that identify it:
        drhotwing's Rush, JP's Foo Fighters, marty02's Godzilla) and write
        "<name> (PAD).vpx" beside it (or into DIR), re-signed, with the
        Spike 2 emulator behind it. --card records which card image the
        title boots when Visual Pinball opens the table and no run is up.
        A table more than one title's map fits (JP's Foo Fighters: Pro or
        LE) takes --title, else the title of --card, else the first with
        a card known, else its preferred map (the Pro). --prefer is
        --title when that map fits the table, and ignored when it does not
        (the app's row buttons: the row's own title, or the table the
        chosen file turns out to be).
    The app's Visual Pinball tab is the same kit with
    buttons: vpxsetup.py is its half here.
    padvpx setup "<table.vpx>" <image.raw>
        The one step for a shared table: registers the controller if it is
        not, patches the table beside itself, records the card.
    padvpx lcd top | monitor <n> | <x> <y> <w> <h> | off
        Where the game's LCD window goes when the controller starts a run:
        on top of a full-screen Visual Pinball in the upper middle of the
        main screen (the default), filling screen n, or at a rectangle.
        Placed once; drag it anywhere after that.
    padvpx player <x> <y> [<w> <h>] | monitor <n> | off
        Where Visual Pinball's own playfield window goes: it is borderless
        in windowed mode and cannot be dragged, and 10.8 ignores the
        position in its ini, so the controller moves it there once when a
        table opens (Visual Pinball's own size unless w h are given).
    padvpx playfield on | monitor <n> | <x> <y> <w> <h> | off
        The rig's own virtual playfield window as well (off unless asked),
        placed like the LCD.
    padvpx card <title> <image.raw>      record a title's card (or `padvpx card`: list)
    padvpx model <output> [<title>]      which machine a table with maps for more than one plays as
    padvpx library <dir>                  a directory of cards: the newest build of a title is its card
    padvpx register | unregister          PAD.Controller in the registry (this Python, this folder)
    padvpx run <title> [--hidden] [--mute]   start a run the way the controller would
    padvpx stop <title>                   stop a run padvpx or the controller started
    padvpx status                         the kit: controller, runs on the board, cards
    padvpx tables                         the tables this kit can patch
    padvpx checklist <title> [--table "<file.vpx>"] [--out DIR]
        For whoever builds or finishes a table of <title> (PAD-941): a
        Markdown checklist of every switch, coil and insert the game has,
        with its number and what a table does for it; with --table, what
        that table has and every part the kit's map for it leaves out, or a
        starter map when the kit has none. From the title's device tables
        (vpxauthor.py), so the title must have run once on this PC.
    padvpx probe <title> [--for SECS] [--press NAME[=MS]]... [--levels] [--json]
        From the checklist to the running game (PAD-1303): attaches to the
        title's run and prints each change as it happens, by name - every
        LED and unnamed channel that lights (GI too), each coil the game
        fires with its pulse and hold, every switch that moves and who
        moved it (PAD's ball feed and helpers, the keyboard, the probe).
        --press closes a switch by name or id; while it runs, stdin takes
        `press NAME [MS]`, `hold NAME`, `release NAME`, `quit` (vpxprobe.py).
    padvpx match-leds <title> --table "<file.vpx>" [--into MAP.json] [--confirm]
        Proposes the machine's LED for each Light in the table by where it
        stands (device_xy.txt laid over the table), for the author to
        confirm: "<table> - LED matches.json", a `lamps` section with the
        unsure ones marked GUESS; --confirm asks about each, --into adds
        them to a map (vpxstubs.py).
    padvpx stubs <title> --table "<file.vpx>" [--out FILE] [--print]
        Appends a sub to the table's script for every switch, coil and
        insert it has not got (sw_<NAME>_Hit, a default per coil kind -
        magnet, drop bank, kicker, post, gate, trough - and l_<NAME>
        lights), writing "<name> (stubs).vpx": placing an object with the
        stub's name is then enough (vpxstubs.py).
    padvpx titles                         the titles whose device tables are on this PC

Your own maps (PAD-2097): table maps are made and shared by players (the kit's
own are a starting point, no longer updated). A map in
%USERPROFILE%\\.pad-vpx\\maps is read before the one the kit ships, by patch,
the tab and the controller alike (vpxusermaps.py):
    padvpx maps                           every map, and which are your own
    padvpx add-map <map.json|shared.zip>  check a map and put it in your folder
    padvpx share-map <title> [--out FILE.zip]
                                          the map and a note on the table it fits
    padvpx remove-map <title>             the app's map for it plays again

A run started here or by the controller takes a rig slot as PAD-VPX, visible
and with sound; nothing of the app's or a session's is touched.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
RIG = os.path.dirname(HERE)
for p in (HERE, RIG):
    if p not in sys.path:
        sys.path.insert(0, p)

import padisplay   # noqa: E402  where the game window goes (PAD-811)
import padlaunch   # noqa: E402
import vpxfile     # noqa: E402
import vpxusermaps  # noqa: E402  the player's own maps (PAD-2097)

#: PAD-2097: the player's own maps, read before the kit's (as the controller does)
USER_MAPS = padlaunch.USER_MAPS

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


# ------------------------------------------------------------ the tables --

def _map_entry(path, kind, m):
    """One map's entry in maps()."""
    game = m.get("game")                # same rule as padlaunch.game_for
    return {"kind": kind,
            "game": game if isinstance(game, str) and game else None,
            "map": path, "detect": m.get("detect", []),
            "detect_not": m.get("detect_not", []),
            "output": m.get("output", ""), "model": m.get("model", ""),
            "preferred": bool(m.get("preferred")),
            # a ROM table's map names its own patcher
            "patcher": m.get("patcher", "patch_godzilla.py"),
            # one patcher, several maps (TMNT's LE and Pro)
            "patcher_takes_map": bool(m.get("patcher_takes_map")),
            # PAD-943: which rig the title runs on (spike2 unless said)
            "platform": (m.get("platform") or "spike2").lower(),
            # PAD-848: off the tab's Tables list (TMNT's LE: its card
            # starts no game in the emulator, PAD-829; the Pro plays)
            "listed": m.get("listed", True) is not False}


def maps():
    """Every map: {title: {"kind": shadow|mashup, "map": path,
    "detect": [words], "output": name, "model": "Pro"|"LE"|"",
    "preferred": bool, "mine": bool, "replaces": kit map path or ""}}.
    Several maps can fit one download (JP's Foo Fighters is a Pro's
    playfield, and has an LE map too): the preferred one first.

    PAD-2097: table maps are made and shared by players. A map in the
    player's own folder (~/.pad-vpx/maps, USER_MAPS) is read after the kit's
    and takes its title's place, as the controller and launcher already
    read it: Patch, the tab's list and the controller all use the same map.
    A rebuilt table's map of theirs that names no patcher keeps the kit
    map's. A generated table's map (vpxgen.py: no detect words, nothing to
    patch) is off the tab's list unless it says otherwise."""
    out = {}
    for directory, mine in ((HERE, False), (USER_MAPS, True)):
        try:
            names = sorted(os.listdir(directory))
        except OSError:
            continue
        for f in names:
            kind = ("shadow" if f.endswith(".shadow.json") else
                    "mashup" if f.endswith(".vpxmap.json") else None)
            if not kind:
                continue
            path = os.path.join(directory, f)
            try:
                m = json.load(open(path, encoding="utf-8"))
            except (OSError, ValueError):
                if not mine:
                    raise
                continue        # a broken map of the player's: the kit's stays
            if not isinstance(m, dict):
                continue
            title = m.get("title") or f.split(".")[0]
            entry = _map_entry(path, kind, m)
            entry["game"] = entry["game"] or title
            kit = out.get(title)
            entry["mine"] = mine
            entry["replaces"] = kit["map"] if mine and kit and not kit.get("mine") else ""
            if mine:
                if kit and not kit.get("mine") and "patcher" not in m:
                    entry["patcher"] = kit["patcher"]
                if not m.get("detect") and "listed" not in m:
                    entry["listed"] = False
            out[title] = entry
    return dict(sorted(out.items(), key=lambda kv: not kv[1]["preferred"]))


def card_title(card):
    """`foo_fighters_le-1_04_0.Release.16G.sdcard.raw` -> foo_fighters_le."""
    m = re.match(r"^([a-z0-9_]+)-\d+_\d+_\d+", os.path.basename(card or ""), re.I)
    return m.group(1).lower() if m else None


def fitting(table_path):
    """The titles whose map fits this table, preferred first: every `detect`
    word of the map is in the table's script and none of its `detect_not`
    words is (case does not matter). `detect_not` keeps a map off a later
    mod of its table that has a map of its own (PAD-1491: burger's Munsters
    MOD still names Allknowing2012 and mmunsters, so the 1.05 map would take
    it, and a card for munsters_pro picks that map by name)."""
    script = vpxfile.VpxTable(table_path).script().lower()
    out = []
    for title, info in maps().items():
        words = [w.lower() for w in info["detect"]]
        if (words and all(w in script for w in words)
                and not any(w.lower() in script for w in info.get("detect_not", []))):
            out.append((title, info))
    return out


def choose(fits, title=None, card=None):
    """Which of the fitting maps a patch takes: the title asked for, else the
    one the card given is for, else the one picked on the table's row
    (padlaunch.model_for, PAD-1842), else the first with a card known
    (padlaunch.card_for), else the preferred."""
    if not fits:
        return None, None
    by = dict(fits)
    for want in (title, card_title(card)):
        if want in by:
            return want, by[want]
        if want and want != title:
            for t, info in fits:
                if info.get("game") == want:
                    return t, info
    picked = padlaunch.model_for(fits[0][1].get("output"))
    if picked in by:
        return picked, by[picked]
    for t, info in fits:
        if padlaunch.card_for(t, info.get("platform") or "spike2"):
            return t, info
    return fits[0]


def recognise(table_path, title=None, card=None):
    """Which title's map this table is patched with (see choose()). None
    when no map fits."""
    return choose(fitting(table_path), title, card)


def patch(table_path, outdir=None, card=None, title=None, prefer=None):
    fits = fitting(table_path)
    # PAD-2027: a row's Patch (again) on the TMNT LE with Glider row made the
    # Pro table from the shared download; the row's title wins when it fits
    if not title and prefer in dict(fits):
        title = prefer
    if title and title not in dict(fits):
        print("the map for %s does not fit this table; it fits: %s"
              % (title, ", ".join(t for t, _ in fits) or "none"))
        return 2
    title, info = choose(fits, title, card)
    if not title:
        print("this table is not one the kit knows; it can patch: %s" % ", ".join(
            "%s (%s)" % (t, ", ".join(i["detect"])) for t, i in maps().items()))
        return 2
    others = [t for t, _ in fits if t != title]
    if others:
        print("patching for %s%s; it plays as %s too (padvpx patch --title %s)"
              % (title, " (%s)" % info["model"] if info["model"] else "",
                 " or ".join(others), others[0]))
    outdir = outdir or os.path.dirname(os.path.abspath(table_path))
    out = os.path.join(outdir, info["output"] or
                       os.path.splitext(os.path.basename(table_path))[0] + " (PAD).vpx")
    # PAD-1872: patching again over a (PAD) table made from this download
    # patches into a scratch folder first, then keeps the player's own
    # changes to the old one (keep_edits)
    # PAD-2027: or a player's own (PAD) copy of this same table, shared as a
    # file (Msaint30's TMNT with Glider), whose record names another download
    again = os.path.isfile(out) and (same_download(out, table_path) or patch_of_this(out, fits))
    builds_on = maps_json(info).get("builds_on")
    if builds_on and not again:
        # PAD-2027: this title is made on top of someone's own table: without
        # it the patch would be the plain table under another name
        print("%s is made on top of %s. Put that table in your tables folder as \"%s\" (from %s), "
              "then patch again."
              % (title, builds_on.get("what", "the author's own table"), os.path.basename(out),
                 builds_on.get("url", "its author")))
        return 2
    work = tempfile.mkdtemp(prefix=".pad-repatch-", dir=outdir) if again else outdir
    cmd = patch_cmd(info, table_path, work)
    print("recognised %s: %s%s" % (title, " ".join(info["detect"]),
                                   " (your own map: %s)" % info["map"] if info.get("mine") else ""))
    try:
        r = subprocess.run(cmd, env=patch_env(info))
        made = None                     # PAD-1868: the patch's objects as it wrote them
        if r.returncode == 0:
            try:
                import vpxmerge
                made = vpxmerge.fingerprints(os.path.join(work, os.path.basename(out)))
            except Exception:
                made = None
        if r.returncode == 0 and again:
            try:
                keep_edits(table_path, out, os.path.join(work, os.path.basename(out)), work, fits)
            except Exception as e:      # never the player's table lost to it
                print("could not keep your own changes to %s (%s); the table is as it was. "
                      "To patch it afresh from the download, delete it and patch again."
                      % (os.path.basename(out), e))
                return 1
    finally:
        if again:
            shutil.rmtree(work, ignore_errors=True)
    if r.returncode == 0 and card:
        padlaunch.remember_card(title, os.path.abspath(card))
        print("card for %s: %s" % (title, os.path.abspath(card)))
    if r.returncode == 0:
        b2s = copy_backglass(table_path, out)
        if b2s:
            print("backglass: %s" % b2s)
            for line in cabinet_res(out):
                print(line)
        remember_patch(out, table_path, title, made)
        print("open \"%s\" in Visual Pinball; the game starts with it when its card is known" % out)
    return r.returncode


def maps_json(info):
    """The map file itself, {} when it cannot be read."""
    try:
        return json.load(open(info["map"], encoding="utf-8"))
    except (OSError, ValueError, KeyError):
        return {}


def patch_cmd(info, table_path, outdir):
    """The patcher's command line for one map."""
    py = sys.executable
    if info["kind"] == "shadow":
        return [py, os.path.join(HERE, "vpxshadow.py"), info["map"], table_path, outdir]
    cmd = [py, os.path.join(HERE, info["patcher"]), table_path, outdir]
    if info.get("patcher_takes_map"):
        cmd += ["--map", info["map"]]
    return cmd


def patch_env(info):
    """PAD-2097: a rebuilt table's patcher reads its map from the kit's
    folder (its MAP); a map of the player's goes to it in PAD_VPX_MAP."""
    env = dict(os.environ)
    env.pop("PAD_VPX_MAP", None)
    if info.get("mine") and info["kind"] != "shadow":
        env["PAD_VPX_MAP"] = info["map"]
    return env


#: the title a patched script was made for (as vpxsetup.GAMENAME_RES)
_TITLE_RES = (re.compile(r'^\s*Controller\.GameName\s*=\s*"([^"]+)"', re.M),
              re.compile(r'^\s*Const\s+cGameName\s*=\s*"([^"]+)"', re.M | re.I))


def script_title(text):
    """`turtles_pro` from a patched script; "" when it names none."""
    for rx in _TITLE_RES:
        m = rx.search(text or "")
        if m:
            return m.group(1)
    return ""


def _table_script(path):
    try:
        t = vpxfile.VpxTable(path)
    except (OSError, ValueError):
        return ""
    try:
        return t.script()
    finally:
        t.ole.close()


def patch_of_this(out_vpx, fits):
    """PAD-2027: whether the (PAD) table `out_vpx` is PAD's patch of the table
    these maps fit, made for one of them: its script names that title and
    still has the map's detect words. A player who shares a table he improved
    as a (PAD) file (Msaint30's TMNT with Glider: PAD's TMNT Pro patch with
    a glider he built in) has no record of the download it came from."""
    text = _table_script(out_vpx)
    by = dict(fits)
    info = by.get(script_title(text))
    low = text.lower()
    return bool(info and info["detect"] and all(w.lower() in low for w in info["detect"]))


#: PAD-1872: where Patch again keeps a hand-edited (PAD) table as it was,
#: under the tables folder (patched_in() lists only the folder's own files)
BACKUPS = "PAD backups"


def same_download(out_vpx, table_path):
    """Whether the (PAD) table `out_vpx` was patched from `table_path`: the
    patch record names it (remember_patch), or, for a table patched before
    the record, its name and version are the download's and it has most of
    the download's objects. Another download (a newer version of the table)
    is patched afresh, as before."""
    try:
        src = json.load(open(patch_record_path(out_vpx), encoding="utf-8")).get("source") or ""
    except (OSError, ValueError, AttributeError):
        src = ""
    if src:
        return os.path.normcase(os.path.abspath(src)) == os.path.normcase(os.path.abspath(table_path))
    try:
        o, e = vpxfile.VpxTable(table_path), vpxfile.VpxTable(out_vpx)
    except (OSError, ValueError):
        return False
    try:
        info = ("TableName", "TableVersion")
        if any(o.info.get(k) != e.info.get(k) for k in info):
            return False
        names = {o.item_info(d)[1].lower() for d in o.items}
        have = {e.item_info(d)[1].lower() for d in e.items}
        return bool(names) and len(names & have) >= 0.8 * len(names)
    finally:
        o.ole.close()
        e.ole.close()


def keep_edits(table_path, out, fresh, work, fits=None):
    """PAD-1872: put the fresh patch `fresh` (in the scratch folder `work`)
    in place of the (PAD) table `out`, keeping what the player changed in
    `out` by hand (vpxmerge). A table nobody edited is simply replaced, as
    Patch again always did; an edited one is first moved to BACKUPS, then
    rebuilt from it with PAD's new script and fixes. The script written
    beside the table stays the patch's own, the base the next merge tells
    the player's script changes from."""
    import vpxmerge
    side = out[:-4] + ".script.vbs"
    try:
        base = open(side, encoding="utf-8", errors="replace", newline="").read()
    except OSError:
        base = None
    try:
        made = json.load(open(patch_record_path(out), encoding="utf-8")).get("items")
    except (OSError, ValueError, AttributeError):
        made = None
    # PAD-2027: the table was patched for another title than the script and
    # record beside it say (a player's Pro copy at the Glider's name): the
    # base its changes are told from is that title's own patch, made afresh
    made_for = script_title(_table_script(out))
    by = dict(fits or [])
    try:
        rec_title = json.load(open(patch_record_path(out), encoding="utf-8")).get("title") or ""
    except (OSError, ValueError, AttributeError):
        rec_title = ""
    if made_for in by and (script_title(base) != made_for or (rec_title and rec_title != made_for)):
        base, made = rebase(table_path, by[made_for], os.path.dirname(out))
        print("your table was patched as %s: its changes are kept on top of this patch" % made_for)
    p = vpxmerge.plan(table_path, out, fresh, base_script=base,
                      base_items=made if isinstance(made, dict) else None)
    if p["edits"]:
        keep = os.path.join(os.path.dirname(out), BACKUPS)
        os.makedirs(keep, exist_ok=True)
        old = os.path.join(keep, os.path.basename(out))
        os.replace(out, old)
        try:
            t = vpxmerge.write(old, out, p)
            ok = t.verify()
            t.ole.close()
        except Exception:
            if os.path.isfile(out):
                os.remove(out)
            os.replace(old, out)
            raise
        if not ok:
            os.remove(out)
            os.replace(old, out)
            raise RuntimeError("the merged table did not verify; your table is as it was")
        for ln in vpxmerge.report(p):
            print(ln)
        print("your table as it was is in %s" % os.path.join(BACKUPS, os.path.basename(out)))
    else:
        os.replace(fresh, out)
    for f in os.listdir(work):
        if f != os.path.basename(fresh):
            os.replace(os.path.join(work, f), os.path.join(os.path.dirname(out), f))


def rebase(table_path, info, outdir):
    """PAD-2027: (script, item fingerprints) of a fresh patch of
    `table_path` with the map `info`, made in a scratch folder: the base a
    table patched with that map is merged from. Raises when it fails."""
    import vpxmerge
    tmp = tempfile.mkdtemp(prefix=".pad-rebase-", dir=outdir)
    try:
        r = subprocess.run(patch_cmd(info, table_path, tmp), stdout=subprocess.DEVNULL)
        if r.returncode != 0:
            raise RuntimeError("the patch it was made from could not be made again")
        name = [f for f in os.listdir(tmp) if f.lower().endswith(".vpx")][0]
        base = open(os.path.join(tmp, name[:-4] + ".script.vbs"), encoding="utf-8",
                    errors="replace", newline="").read()
        return base, vpxmerge.fingerprints(os.path.join(tmp, name))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def patch_record_path(out_vpx):
    """`<name> (PAD).patch.json` beside the patched table (PAD-939)."""
    return out_vpx[:-4] + ".patch.json"


def remember_patch(out_vpx, table_path, title, items=None):
    """PAD-939: which download a (PAD) table was patched from, so the tab's
    Patch again runs on it without asking for it once more. `items`
    (PAD-1868): the fingerprint of each object the patch wrote, so the next
    Patch again tells PAD's own objects from the player's. Never in the
    patch's way."""
    rec = {"source": os.path.abspath(table_path), "title": title}
    if items:
        rec["items"] = items
    try:
        with open(patch_record_path(out_vpx), "w", encoding="utf-8") as f:
            json.dump(rec, f)
    except OSError:
        pass


def cabinet_res(out_vpx, kit=None, mons=None):
    """PAD-1304: the patched table's <name>.res (the backglass on the screen
    the Visual Pinball tab's Cabinet row picked) and its B2S DMD, as the
    kit's cabinet settings say. Words for the log; never in the patch's way."""
    try:
        import padcabinet
        import padisplay
        kit = padlaunch.kit_load() if kit is None else kit
        mons = padisplay.monitors() if mons is None else mons
        return padcabinet.write_res(out_vpx, kit, mons, game_name=padcabinet.rom_name(out_vpx))
    except Exception as exc:                                # noqa: BLE001
        return ["backglass screen not set: %s" % exc]


def copy_backglass(table_path, out_vpx):
    """B2S finds a table's backglass by the .vpx name, so <name> (PAD).vpx
    never finds <name>.directb2s: copy it beside the patched table under the
    matching name. Looks beside the original, then beside the output; a
    backglass already at the target is the user's and is left alone. Returns
    the target, or None when there is no backglass to copy."""
    want = os.path.splitext(os.path.basename(table_path))[0].lower() + ".directb2s"
    dst = os.path.splitext(out_vpx)[0] + ".directb2s"
    if os.path.exists(dst):
        return dst
    here = os.path.dirname(os.path.abspath(table_path))
    for d in (here, os.path.dirname(os.path.abspath(out_vpx))):
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for n in names:
            if n.lower() == want:   # B2S files ship as .directb2s and .directb2S
                shutil.copy2(os.path.join(d, n), dst)
                return dst
    # a download whose one backglass has a name of its own, in its b2s folder
    # (PAD-926: The Beatles' b2s\The-Beatles-Original-2018) or beside the table
    # when the table is the folder's only one (a tables folder of several
    # would hand one table's backglass to another)
    found = []
    try:
        tables = [n for n in os.listdir(here) if n.lower().endswith(".vpx")]
    except OSError:
        tables = []
    for d in ([here] if len(tables) == 1 else []) + [os.path.join(here, "b2s")]:
        try:
            found += [os.path.join(d, n) for n in os.listdir(d) if n.lower().endswith(".directb2s")]
        except OSError:
            continue
    if len(found) == 1:
        shutil.copy2(found[0], dst)
        return dst
    return None


def vpx_ini_path(version=None, folder=None):
    """Visual Pinball's ini for the player *version* in *folder*. 10.8 keeps
    it in APPDATA/VPinballX. 10.9 (PAD-1964) keeps one per minor version, in
    APPDATA/VPinballX/10.9, or beside its exe when its legacy layout is on
    (an ini there whose [Version] names 10.9). Until 10.9 has run once its
    folder is not there: the shared ini then, which 10.9 copies into its own
    on its first start (making the folder here would stop that copy)."""
    base = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "VPinballX")
    if version and tuple(version[:2]) >= (10, 9):
        if folder:
            beside = os.path.join(folder, "VPinballX.ini")
            said = re.findall(r"\d+", vpx_ini_get("Version", beside).get("vpinball", ""))
            if said[:2] == [str(v) for v in version[:2]]:
                return beside
        own = os.path.join(base, "%d.%d" % tuple(version[:2]))
        if os.path.isdir(own):
            return os.path.join(own, "VPinballX.ini")
    return os.path.join(base, "VPinballX.ini")


def vpx_ini_get(section="Player", path=None):
    """The `Key = Value` lines of one section of Visual Pinball's ini, keys
    lower-cased ({} when there is no ini yet)."""
    path = path or vpx_ini_path()
    out, in_sect = {}, False
    try:
        lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    except OSError:
        return out
    for ln in lines:
        s = ln.strip()
        if s.startswith("[") and s.endswith("]"):
            in_sect = s[1:-1].lower() == section.lower()
        elif in_sect and "=" in s and not s.startswith(";"):
            k, v = s.split("=", 1)
            out[k.strip().lower()] = v.strip()
    return out


def vpx_ini_set(keys, section="Player", path=None):
    """Set `keys` in a section of Visual Pinball's ini (`Key = Value` lines
    under `[Section]`), keeping everything else as it is."""
    path = path or vpx_ini_path()
    try:
        lines = open(path, encoding="utf-8", errors="replace").read().split("\n")
    except OSError:
        lines = []
    out, in_sect, seen, done = [], False, set(), False
    for ln in lines:
        s = ln.strip()
        if s.startswith("[") and s.endswith("]"):
            if in_sect and not done:
                for k, v in keys.items():
                    if k not in seen:
                        out.append("%s = %s" % (k, v))
                done = True
            in_sect = s[1:-1].lower() == section.lower()
            out.append(ln)
            continue
        if in_sect and "=" in s:
            k = s.split("=", 1)[0].strip()
            for want in keys:
                if k.lower() == want.lower():
                    ln = "%s = %s" % (want, keys[want])
                    seen.add(want)
        out.append(ln)
    if not any(ln.strip().lower() == "[%s]" % section.lower() for ln in out):
        out += ["[%s]" % section]
        in_sect = True
    if in_sect and not done:
        for k, v in keys.items():
            if k not in seen:
                out.append("%s = %s" % (k, v))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w", encoding="utf-8", newline="\n").write("\n".join(out))
    return path


# ------------------------------------------------------------- the runs ---

def platform_of(title):
    """What a title's map says it runs on: "spike2" unless it says (PAD-943)."""
    return (maps().get(title) or {}).get("platform") or "spike2"


def run(title, hidden=False, mute=False):
    platform = platform_of(title)
    card = padlaunch.card_for(title, platform)
    if not card:
        print("no card for %s (looked in %s)" % (title, padlaunch.card_places(title, platform)))
        return 2
    if platform == "spike1":
        # PAD-943: one Spike 1 rig, start.sh with the card; its env is
        # padlaunch.Spike1Launch's, hidden / muted as asked
        launch = padlaunch.Spike1Launch(title, card)
        other = launch.other_run()
        if other:
            print("the Spike 1 rig is running %s (%s); stop it first"
                  % (other.get("game"), other.get("label") or "the app"))
            return 1
        env, card_wsl = launch.env()
        if hidden:
            env = [e for e in env if not e.startswith("PAD_HIDDEN=")] + ["PAD_HIDDEN=1"]
        if mute or hidden:
            env = [e for e in env if not e.startswith("PAD_AUDIO=")] + ["PAD_AUDIO=0"]
        cmd = launch.head() + env + ["bash", "%s/start.sh" % launch.rig_wsl, card_wsl]
        out = open(launch.logfile, "ab")
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                         creationflags=_CREATE_NO_WINDOW)
        print("started %s on the Spike 1 rig from %s (log %s)" % (title, card, launch.logfile))
        return 0
    if platform == "spike3":
        # PAD-1560: tools/spike3_emu's s3launch.sh with the title's card, on
        # a Spike 3 rig slot of the kit's; it stays up for the run's life
        launch = padlaunch.Spike3Launch(title, card)
        other = launch.other_run()
        if other:
            print("%s is running on the Spike 3 rig's slot %s (%s); stop it first"
                  % (title, other.get("slot"), other.get("label") or "the app"))
            return 1
        slot = launch.take_slot()
        launch.audio = not (mute or hidden)
        env, card_wsl = launch.env()
        if hidden:
            env = [e for e in env if not e.startswith("PAD_HIDDEN=")] + ["PAD_HIDDEN=1"]
        cmd = launch.head() + env + ["bash", "%s/s3launch.sh" % launch.rig_wsl] + launch.args(card_wsl)
        out = open(launch.logfile, "ab")
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                         creationflags=_CREATE_NO_WINDOW)
        print("started %s on the Spike 3 rig's slot %d from %s (log %s)" % (title, slot, card, launch.logfile))
        return 0
    if platform in ("spooky", "bof"):
        # PAD-952: tools/spooky_emu's watch.sh with the title's update file,
        # on a Spooky rig slot of the kit's; PAD-1305: tools/bof_emu's with
        # the title's .fun, the same way
        launch = padlaunch.launch_for(platform, title, card)
        name = padlaunch.PLATFORM_NAMES[platform]
        other = launch.other_run()
        if other:
            print("%s is running on the %s rig's slot %s (%s); stop it first"
                  % (title, name, other.get("slot"), other.get("label") or "the app"))
            return 1
        slot = launch.take_slot()
        env, card_wsl = launch.env()
        if hidden:
            env = [e for e in env if not e.startswith("PAD_VISIBLE=")] + ["PAD_VISIBLE=0"]
        if mute or hidden:
            env = [e for e in env if not e.startswith("PAD_AUDIO=")] + ["PAD_AUDIO=0"]
        cmd = launch.head() + env + ["bash", "%s/watch.sh" % launch.rig_wsl, card_wsl]
        out = open(launch.logfile, "ab")
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                         creationflags=_CREATE_NO_WINDOW)
        print("started %s on the %s rig's slot %d from %s (log %s)" % (title, name, slot, card, launch.logfile))
        return 0
    launch = padlaunch.Launch(title, card)
    slot = launch.take_slot()
    env = launch.env()
    if hidden:
        env = [e for e in env if not e.startswith("PAD_HIDDEN=")] + ["PAD_HIDDEN=1"]
    if mute or hidden:
        env = [e for e in env if not e.startswith("PAD_AUDIO=")] + ["PAD_AUDIO=0"]
    head, launch.as_root = launch.head()
    cmd = head + env + ["bash", "%s/watch.sh" % launch.rig_wsl, str(launch.minutes)]
    out = open(launch.logfile, "ab")
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                     creationflags=_CREATE_NO_WINDOW)
    print("started %s on rig slot %d from %s (log %s)" % (title, slot, card, launch.logfile))
    return 0


def stop(title):
    from padcontroller import Rig
    platform = platform_of(title)
    title = padlaunch.game_for(title)
    if platform == "spike1":
        import s1bridge
        rec = s1bridge.board_record(title)
        if not rec:
            print("no Spike 1 run of %s on the board" % title)
            return 1
        if rec.get("label") != padlaunch.LABEL:
            print("the Spike 1 run of %s is %s's, not the kit's; leaving it"
                  % (title, rec.get("label") or "somebody"))
            return 1
        launch = padlaunch.Spike1Launch(title, "", dist=rec.get("distro"))
        launch.work = rec.get("root") or ""
        launch.stop()
        print("stopped %s on the Spike 1 rig" % title)
        return 0
    if platform == "spike3":
        rec = padlaunch.spike3_record(title)
        if not rec:
            print("no Spike 3 run of %s on the board" % title)
            return 1
        if rec.get("label") != padlaunch.LABEL:
            print("the Spike 3 run of %s is %s's, not the kit's; leaving it"
                  % (title, rec.get("label") or "somebody"))
            return 1
        launch = padlaunch.Spike3Launch(title, "", dist=rec.get("distro"))
        launch.slot = int(rec.get("slot") or 0)
        launch.stop()
        print("stopped %s on the Spike 3 rig's slot %d" % (title, launch.slot))
        return 0
    if platform in ("spooky", "bof"):
        import importlib
        bridge = importlib.import_module("spkbridge" if platform == "spooky" else "bofbridge")
        name = padlaunch.PLATFORM_NAMES[platform]
        rec = bridge.board_record(title)
        if not rec:
            print("no %s run of %s on the board" % (name, title))
            return 1
        if rec.get("label") != padlaunch.LABEL:
            print("the %s run of %s is %s's, not the kit's; leaving it"
                  % (name, title, rec.get("label") or "somebody"))
            return 1
        cls = padlaunch.SpookyLaunch if platform == "spooky" else padlaunch.BofLaunch
        launch = cls(title, "", dist=rec.get("distro"))
        launch.slot = int(rec.get("slot") or 0)
        launch.stop()
        print("stopped %s on the %s rig's slot %d" % (title, name, launch.slot))
        return 0
    rec = Rig.board_run(title)
    if not rec:
        print("no run of %s on the board" % title)
        return 1
    if rec.get("label") != padlaunch.LABEL:
        print("the run of %s on slot %s is %s's, not the kit's; leaving it"
              % (title, rec.get("slot"), rec.get("label") or "somebody"))
        return 1
    launch = padlaunch.Launch(title, "", dist=rec.get("distro"))
    slot = launch.slot = int(rec.get("slot"))
    launch.stop()
    print("stopped %s on slot %d" % (title, slot))
    return 0


def status():
    kit = padlaunch.kit_load()
    print("kit file: %s" % padlaunch.KIT)
    print("distro: %s" % (padlaunch.distro() or "the default"))
    print("rig: %s" % padlaunch.rig_dir())
    print("library: %s" % (os.environ.get("PAD_VPX_LIBRARY") or kit.get("library") or "(none)"))
    cards = kit.get("cards") or {}
    for t in sorted(set(maps()) | set(cards)):
        c = padlaunch.card_for(t, platform_of(t))
        print("  %-18s %s" % (t, c or "no card"))
    from padcontroller import Rig, BOARD
    try:
        names = sorted(n for n in os.listdir(BOARD) if n.endswith(".run"))
    except OSError:
        names = []
    for n in names:
        try:
            rec = json.load(open(os.path.join(BOARD, n), encoding="utf-8"))
            print("run: slot %s %s (%s)" % (rec.get("slot"), rec.get("game"), rec.get("label")))
        except (OSError, ValueError):
            pass
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "PAD.Controller\\CLSID")
        print("controller: registered (%s)" % winreg.QueryValue(k, None))
    except Exception:                                       # noqa: BLE001
        print("controller: NOT registered (padvpx register)")
    return 0


def _register(cmd):
    import padcontroller
    d = padlaunch.kit_load()
    d["rig"] = RIG
    padlaunch.kit_save(d)
    return padcontroller.main(["--" + cmd])


def user_maps_cmd(cmd, rest):
    """PAD-2097: `maps`, `add-map`, `share-map`, `remove-map`. --json prints
    one object (the app's tab reads it) in place of the words."""
    as_json = "--json" in rest
    rest = [a for a in rest if a != "--json"]

    def say(obj, words):
        print(json.dumps(obj) if as_json else words)

    try:
        if cmd == "maps":
            got = maps()
            rows = [{"title": t, "map": i["map"], "mine": i["mine"], "replaces": bool(i["replaces"]),
                     "detect": i["detect"]} for t, i in got.items()]
            say({"folder": USER_MAPS, "maps": rows},
                "\n".join(["Your maps folder: %s" % USER_MAPS] +
                          ["%-26s %-24s %s" % (r["title"], "yours, replaces the app's" if r["replaces"]
                                               else "yours" if r["mine"] else "came with the app (not updated)",
                                               os.path.basename(r["map"])) for r in rows]))
            return 0
        if cmd == "add-map" and len(rest) == 1:
            got = vpxusermaps.add(rest[0], USER_MAPS)
            say(got, "\n".join(["added %s: %s%s" % (got["title"], got["path"],
                                                     ", in place of the app's map" if got["replaces_app"] else "")]
                               + (["your earlier map is kept as %s" % got["kept_old"]] if got["kept_old"] else [])
                               + got["warnings"] + ["Patch the table again to use it."]))
            return 0
        if cmd == "share-map" and rest:
            title, out = rest[0], None
            if "--out" in rest[1:]:
                i = rest.index("--out")
                out = rest[i + 1] if i + 1 < len(rest) else None
            out = out or os.path.join(os.getcwd(), "%s - PAD table map.zip" % title)
            got = vpxusermaps.share(title, out, maps())
            say(got, "saved %s (%s and a note on the table it fits): post it wherever you share tables"
                % (got["path"], got["map"]))
            return 0
        if cmd == "remove-map" and len(rest) == 1:
            dest = vpxusermaps.remove(rest[0], USER_MAPS)
            back = rest[0] in vpxusermaps.map_files(HERE)
            say({"title": rest[0], "moved_to": dest, "app_map": back},
                "your map for %s is moved to %s; %s" % (rest[0], dest, "the app's map plays again"
                                                         if back else "the app has no map of its own for it"))
            return 0
    except (vpxusermaps.MapError, OSError, ValueError) as e:
        say({"error": str(e)}, str(e))
        return 1
    print(__doc__)
    return 2


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    cmd, rest = argv[0], argv[1:]
    if cmd == "patch":
        outdir = card = title = prefer = None
        args = []
        i = 0
        while i < len(rest):
            if rest[i] == "--out" and i + 1 < len(rest):
                outdir = rest[i + 1]
                i += 2
            elif rest[i] == "--card" and i + 1 < len(rest):
                card = rest[i + 1]
                i += 2
            elif rest[i] == "--title" and i + 1 < len(rest):
                title = rest[i + 1]
                i += 2
            elif rest[i] == "--prefer" and i + 1 < len(rest):
                prefer = rest[i + 1]
                i += 2
            else:
                args.append(rest[i])
                i += 1
        if len(args) != 1:
            print(__doc__)
            return 2
        return patch(args[0], outdir, card, title, prefer)
    if cmd == "card":
        if len(rest) == 2:
            padlaunch.remember_card(rest[0], os.path.abspath(rest[1]))
            print("card for %s: %s" % (rest[0], os.path.abspath(rest[1])))
            return 0
        for t, c in sorted((padlaunch.kit_load().get("cards") or {}).items()):
            print("%-18s %s" % (t, c))
        return 0
    if cmd == "model" and len(rest) in (1, 2):
        # PAD-1842: which machine a table with maps for more than one plays as
        output = rest[0]
        titles = [t for t, i in maps().items() if i.get("output") == output]
        if not titles:
            print("no map makes %s" % output)
            return 1
        if len(rest) == 1:
            print(padlaunch.model_for(output) or titles[0])
            return 0
        if rest[1] not in titles:
            print("%s is not one of %s" % (rest[1], ", ".join(titles)))
            return 1
        padlaunch.remember_model(output, rest[1])
        print("%s plays as %s" % (output, rest[1]))
        return 0
    if cmd == "setup" and len(rest) == 2:
        # one step for a shared table: the controller registered, the table
        # patched beside itself, the title's card recorded
        d = padlaunch.kit_load()
        d["rig"] = RIG
        padlaunch.kit_save(d)
        try:
            import winreg
            winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "PAD.Controller\\CLSID")
        except Exception:                                   # noqa: BLE001
            import padcontroller
            padcontroller.main(["--register"])
        return patch(rest[0], None, rest[1])
    if cmd == "player":
        # Visual Pinball's own playfield window: borderless in windowed
        # mode, so it cannot be dragged, and 10.8 ignores WindowPosX/Y in
        # its ini - the controller moves it once when a table starts
        # (PAD-811, PAD-845: borderless, dragged to move, 16 px from an edge
        # to resize, double-click to fill the screen, in the table's
        # proportions, and remembered where it is left; `player frame on`
        # gives it a title bar instead)
        d = padlaunch.kit_load()
        if len(rest) == 2 and rest[0] == "frame" and rest[1] in ("on", "off"):
            d["player_frame"] = rest[1] == "on"
        elif len(rest) in (2, 3, 4) and all(v.lstrip("-").isdigit() for v in rest):
            vals = [int(v) for v in rest]
            d["player"] = {"x": vals[0], "y": vals[1]}
            if len(vals) >= 3:
                d["player"]["w"] = vals[2]          # the height follows the table's proportions
        elif rest and rest[0] == "monitor" and len(rest) == 2:
            d["player"] = {"monitor": int(rest[1])}
        elif rest and rest[0] == "off":
            d.pop("player", None)
        else:
            print(json.dumps(d.get("player", {}), indent=1) or "off")
            return 0
        padlaunch.kit_save(d)
        print("player window: %s, frame %s (applied when a table is next opened; a width scales"
              " the picture, its height follows the table's proportions)"
              % (json.dumps(d.get("player", "off")), "on" if d.get("player_frame") else "off"))
        return 0
    if cmd == "playfield":
        # the rig's own virtual playfield window beside Visual Pinball:
        # `padvpx playfield on` (upper middle), `monitor 2`, `x y w h`, `off`
        d = padlaunch.kit_load()
        if rest and rest[0] == "monitor" and len(rest) == 2:
            d["playfield"] = {"monitor": int(rest[1])}
        elif len(rest) == 4:
            d["playfield"] = {"x": int(rest[0]), "y": int(rest[1]), "w": int(rest[2]), "h": int(rest[3])}
        elif rest and rest[0] == "on":
            d["playfield"] = {"on": True}
        elif rest and rest[0] == "off":
            d.pop("playfield", None)
        else:
            print(json.dumps(d.get("playfield", {}), indent=1) or "off")
            return 0
        padlaunch.kit_save(d)
        print("playfield: %s" % json.dumps(d.get("playfield", "off")))
        return 0
    if cmd == "cache":
        # PAD-964: `padvpx cache` says whether a game copies its card into
        # the emulator's cache first and what each title's card costs the
        # disk; `cache on|off` sets the first
        import vpxsetup
        if rest and rest[0] in ("on", "off"):
            padlaunch.set_cache_on(rest[0] == "on")
        elif rest:
            print("usage: padvpx cache [on|off]")
            return 2
        got = vpxsetup.card_space()
        print("caching: %s" % ("on" if got["card_cache"] else "off (the game reads the image where it lies)"))
        c = got.get("cache")
        if c:
            print("cache: %s, %s GB free of %s GB (%s)" % (c["dir"], c["free_gb"], c["size_gb"],
                                                        "the shared card store" if c["kind"] == "store"
                                                        else "the emulator's own disk"))
        if got.get("error"):
            print(got["error"])
        for t, s in sorted(got["space"].items()):
            print("%-20s %-8s %s" % (t, s["state"], s["words"]))
        return 0
    if cmd == "display":
        # the game window for every run, desktop and Visual Pinball alike
        # (PAD-811): padisplay.py's commands, applied live by the renderer
        return padisplay.main(rest)
    if cmd == "lcd":
        # where the game's LCD window goes: `padvpx lcd top` (on top, upper
        # middle of the main screen), `padvpx lcd monitor 2` (fills that
        # screen), `padvpx lcd 100 0 960 540`, `padvpx lcd off`. Since PAD-811
        # these are the display setting (padvpx display), borderless, which
        # the renderer applies live; the kit keeps only "on top".
        d = padlaunch.kit_load()
        mons = padisplay.monitors()
        if rest and rest[0] == "monitor" and len(rest) == 2:
            s = {"mode": "fullscreen", "monitor": int(rest[1]), "border": False}
        elif len(rest) == 4:
            x, y, w, h = (int(v) for v in rest)
            mon = next((m for m in mons if m["x"] <= x < m["x"] + m["w"]
                        and m["y"] <= y < m["y"] + m["h"]), mons[0])
            s = {"mode": "window", "monitor": mon["n"], "border": False,
                 "rx": x - mon["x"], "ry": y - mon["y"], "w": w, "h": h}
        elif rest and rest[0] == "top":
            from padcontroller import lcd_rect
            x, y, w, h = lcd_rect({}, [(m["x"], m["y"], m["x"] + m["w"], m["y"] + m["h"]) for m in mons])
            s = {"mode": "window", "monitor": 1, "border": False,
                 "rx": x - mons[0]["x"], "ry": y - mons[0]["y"], "w": w, "h": h}
        elif rest and rest[0] == "off":
            s = {"mode": "free"}
        else:
            print("game window: %s" % padisplay.describe(padisplay.load(), mons))
            return 0
        padisplay.save(s)
        d["lcd"] = {"topmost": s["mode"] != "free"}
        d["layout"] = ""                    # none of the tab's layouts now (PAD-1231)
        padlaunch.kit_save(d)
        print("game window: %s" % padisplay.describe(s, mons))
        return 0
    if cmd == "library" and len(rest) == 1:
        d = padlaunch.kit_load()
        d["library"] = os.path.abspath(rest[0])
        padlaunch.kit_save(d)
        print("library: %s" % d["library"])
        return 0
    if cmd in ("register", "unregister"):
        log = rest[rest.index("--log") + 1] if "--log" in rest[:-1] else None
        if log is None:
            return _register(cmd)
        # PAD-1229: the tab's Register runs this elevated, where its output
        # has nowhere to go; it said "was the administrator prompt declined?"
        # whatever went wrong.  --log keeps what happened for the tab to say.
        import contextlib
        import traceback
        with open(log, "w", encoding="utf-8", errors="replace") as f, \
                contextlib.redirect_stdout(f), contextlib.redirect_stderr(f):
            try:
                rc = _register(cmd)
            except BaseException as exc:                    # noqa: BLE001
                traceback.print_exc()
                rc = exc.code if isinstance(exc, SystemExit) and isinstance(exc.code, int) else 1
            print("exit %s" % rc)
        return rc
    if cmd == "run" and rest:
        return run(rest[0], hidden="--hidden" in rest, mute="--mute" in rest)
    if cmd == "stop" and rest:
        return stop(rest[0])
    if cmd == "status":
        return status()
    if cmd == "checklist" and rest:
        import vpxauthor
        return vpxauthor.main(["checklist"] + rest)
    if cmd == "probe" and rest:
        import vpxprobe
        return vpxprobe.main(rest)
    if cmd in ("match-leds", "stubs") and rest:
        import vpxstubs
        return vpxstubs.main([cmd] + rest)
    if cmd == "titles":
        import vpxauthor
        return vpxauthor.main(["titles"])
    if cmd == "tables":
        for t, i in maps().items():
            print("%-18s %-7s %-40s %s" % (t, i["kind"], i["output"], ", ".join(i["detect"])))
        return 0
    if cmd in ("maps", "add-map", "share-map", "remove-map"):
        return user_maps_cmd(cmd, rest)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
