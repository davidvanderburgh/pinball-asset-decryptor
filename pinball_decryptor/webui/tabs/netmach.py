"""The Networked machines tab (Simon, 2026-12-12).

Simon: "add a tab below Write: Networked Machines. In that tab's panel show a list of available compatible machines
on the user's network, let them choose a machine and then show a mockup of the boot screen of the machine along with
details about what each item is and the space it takes. Show the capacity of the SD card, what the machine is and
so on."

The machines are the ones this computer knows (the Network tab's Find my machine remembers every machine that lets
this computer in, PAD-1427) and the ones a Scan here finds - the same scan.  Picking one reads it over remote access
(:mod:`core.machine_survey`): read only, nothing on the machine changes.
"""

import os
import re
import tempfile
import threading
import time

from ...core import pad_ssh_key
from .base import TabService, rpc
from .network import _careful_note, _found_line, _game_name, _scan_scope

INTRO = ("The Stern Spike 2 machines on your network that let this computer in. Pick one to see what is on its SD "
         "card: its boot menu, each game on it and the space each one takes. Nothing on the machine is changed.")

#: the menu pictures read off a machine, one folder per address (core/pad_temp.py "pad_netmachines")
ART_ROOT = "pad_netmachines"

KIND_WORDS = {
    "menu": "A PAD multi-boot card: a boot menu with several games",
    "testcard": "A PAD test card: test pictures, videos, scenes and sounds",
    "game": "A one-game card: it starts straight into its game",
}


def _art_dir(address):
    return os.path.join(tempfile.gettempdir(), ART_ROOT, re.sub(r"[^0-9A-Za-z.-]+", "_", address or "machine"))


def _pct(part, whole):
    return round(100.0 * part / whole, 2) if part and whole else 0


def _colors(menu):
    """The menu's colours ``{role: rrggbb}``, as the selector draws them (the Multi-boot tab's themes)."""
    try:
        from .. import multiboot_core as mt
        name, over = mt.theme_from_card(menu.get("theme"), menu.get("colors"))
        out = dict(mt.theme_colors(mt.DEFAULT_THEME) or {})
        out.update(mt.theme_colors(name) or {})
        out.update(over or {})
        return out
    except Exception:                                   # noqa: BLE001 - the sketch falls back to its own colours
        return {}


def _unused(card, laid, facts):
    """The card's space no partition uses, said only when it is worth saying (over 100 MB)."""
    from ...core import machine_survey as ms
    first = facts["parts"][0]["start"] if facts.get("parts") else 0
    left = card - laid - first if card and laid else 0
    return ms.size_words(left) if left > 100e6 else ""


def view(facts, address):
    """:func:`machine_survey.survey`'s facts -> what the page shows (sizes said, shares of the card worked out)."""
    from ...core import machine_survey as ms
    W = ms.size_words
    card = facts.get("card_bytes") or 0
    game = _game_name(facts.get("game"))
    parts = []
    for p in facts.get("parts") or []:
        used = p.get("used")
        parts.append(dict(
            n=p["n"], start=p["start"], role=p["role"], what=p["what"], size=W(p["bytes"]), pct=_pct(p["bytes"], card),
            used=W(used) if used is not None else "", free=W(p.get("free")) if p.get("free") is not None else "",
            used_pct=_pct(used, p.get("fs_size") or p["bytes"]) if used is not None else None,
            mount=p.get("mount") or "", game=_game_name(p.get("game")),
            folders=[dict(name=f["name"], size=W(f["bytes"]), what=f.get("what", "")) for f in p.get("folders") or []]))
    laid = sum(p["bytes"] for p in facts.get("parts") or [] if p["n"] != 4)
    out = dict(
        address=address, game=game or "Not known", game_dir=facts.get("game") or "",
        platform="Stern Spike 2" if facts.get("spike2") else "Not a Stern Spike 2 machine",
        host=facts.get("host") or "", kind=facts.get("kind") or "game",
        kind_words=KIND_WORDS.get(facts.get("kind"), ""),
        read_at=time.strftime("%H:%M:%S"),
        card=dict(size=W(card), label=ms.label_size(card), maker=ms.card_maker(facts["card"].get("maker")),
                  maker_id=facts["card"].get("maker", ""), name=facts["card"].get("name", ""),
                  date=facts["card"].get("date", ""),
                  unused=_unused(card, laid, facts)),
        parts=parts,
        disks=[dict(name=d["name"], size=W(d["bytes"]), mount=d.get("mount") or "",
                    used=W(d.get("used")) if d.get("used") is not None else "") for d in facts.get("disks") or []],
        menu=None)
    menu = facts.get("menu")
    if menu:
        hl = facts.get("last") if facts.get("last") is not None else menu.get("default", 0)
        items = []
        for it in menu["items"]:
            words = it.get("what", "")
            if it["kind"] == "game":
                words = "A game: %s" % (_game_name(it.get("game")) or "game files")
            items.append(dict(
                i=it["i"], title=it["title"], sub=it["sub"], kind=it["kind"], what=words, where=it.get("where", ""),
                size=W(it.get("bytes")) if it.get("bytes") is not None else "Not known",
                pct=_pct(it.get("bytes"), card), running=bool(it.get("running")),
                default=it["i"] == menu.get("default", 0), last=it["i"] == facts.get("last"),
                art=it.get("art_file") or "",
                parts=[dict(name=f["name"], size=W(f["bytes"]), what=f.get("what", "")) for f in it.get("parts") or []],
                tests=[dict(kind=t["kind"], label=t["label"] or t["file"]) for t in it.get("tests") or []]))
        out["menu"] = dict(heading=menu.get("heading", ""), items=items, hl=hl, colors=_colors(menu),
                           timeout=menu["settings"].get("timeout", "15"),
                           settings=[list(x) for x in ms.menu_words(menu["settings"])])
    return out


class NetMachinesTab(TabService):
    ns = "netmach"
    key = "Networked Machines"
    label = "Networked machines"
    group = "Build"
    icon = "online"

    def __init__(self, window):
        super().__init__(window)
        self.set(intro=INTRO, machines=[], scanning=False, scan_pct=0, scan_note="", scan_kind="", others=[],
                 picked="", reading=False, read_note="", read_kind="", view=None)
        self._scan_cancel = False
        self._online = {}
        self._seq = 0

    def rail_needs(self):
        # no card or project needed: it reads the machine itself
        return "none"

    def on_show(self):
        self._list()
        self._check_online()

    # ---- the machines ---------------------------------------------------------------------------------------
    def _list(self):
        picked = self.get("picked")
        rows = []
        for m in pad_ssh_key.machines():
            a = m["address"]
            rows.append(dict(address=a, title=_game_name(m.get("game")) or "A machine",
                             online=self._online.get(a), picked=a == picked))
        self.set(machines=rows)

    def _check_online(self):
        """The green light: whether each known machine answers right now (its SSH server's banner only)."""
        addrs = [m["address"] for m in pad_ssh_key.machines()]
        if not addrs:
            return
        loop = self.ctx.loop

        def work():
            from ...core import machine_scan, remote_send
            for a in addrs:
                try:
                    host, port = remote_send.parse_address(a)
                    on = machine_scan.online(host, port)
                except Exception:                       # noqa: BLE001
                    on = False
                self._online[a] = on
                loop.post(self._list)
        threading.Thread(target=work, daemon=True, name="pad-netmach-online").start()

    @rpc
    def scan(self):
        if self.get("scanning"):
            return False
        self._scan_cancel = False
        self.set(scanning=True, scan_pct=0, scan_note="Looking over your network...", scan_kind="", others=[])
        loop = self.ctx.loop

        def progress(done, total):
            pct = int(done * 100 / total) if total else 0
            loop.post(lambda: self.set(scan_pct=pct))

        def note(count):
            text = _careful_note(count)
            loop.post(lambda: self.set(scan_note=text))

        def work():
            from ...core import machine_scan
            report = {}
            try:
                found, err = machine_scan.scan(progress=progress, cancel=lambda: self._scan_cancel,
                                               report=report, note=note), ""
            except Exception as e:                      # noqa: BLE001
                found, err = [], str(e) or e.__class__.__name__
            loop.post(self._scanned, found, err, report)
        threading.Thread(target=work, daemon=True, name="pad-netmach-scan").start()
        return True

    @rpc
    def stop_scan(self):
        self._scan_cancel = True
        return True

    def _scanned(self, found, err, report):
        from ...core import machine_scan
        ours, _moved = machine_scan.remember(found)       # the Network tab's rule: a machine found is remembered
        for r in ours:
            self._online[r["address"]] = True
        others = [_found_line(r) for r in found if not r.get("lets_in")]
        scope = _scan_scope(report)
        if err:
            note, kind = "Couldn't look over the network: %s" % err, "err"
        elif ours:
            note, kind = ("Found %d machine%s that let%s this computer in." % (
                len(ours), "" if len(ours) == 1 else "s", "s" if len(ours) == 1 else ""), "ok")
        else:
            note, kind = ("Found no machine that lets this computer in.%s Is the machine switched on, on the same "
                          "network as this computer, and was its card set up for remote access from this "
                          "computer (Network tab)?" % ((" Looked at %s." % scope) if scope else "")), "err"
        self.set(scanning=False, scan_pct=100, scan_note=note, scan_kind=kind, others=others)
        self._list()

    # ---- one machine ----------------------------------------------------------------------------------------
    @rpc
    def pick(self, address):
        """Read the machine at *address* (on a worker: a few seconds)."""
        address = (address or "").strip()
        if not address:
            return False
        self._seq += 1
        seq = self._seq
        self.set(picked=address, reading=True, read_note="Reading the machine at %s..." % address, read_kind="",
                 view=None)
        self._list()
        loop = self.ctx.loop

        def work():
            from ...core import machine_survey, remote_send
            try:
                m = remote_send.connect(address)
                try:
                    facts = machine_survey.survey(m, art_dir=_art_dir(address))
                finally:
                    m.close()
                shown, note, kind = view(facts, address), "", "ok"
            except remote_send.Unreachable as e:
                shown, note, kind = None, "%s Is it switched on and finished starting up?" % e, "err"
            except Exception as e:                      # noqa: BLE001 - said, never raised into the UI
                shown, note, kind = None, "Couldn't read the machine: %s" % (str(e) or e.__class__.__name__), "err"
            loop.post(self._read, seq, address, shown, note, kind)
        threading.Thread(target=work, daemon=True, name="pad-netmach-read").start()
        return True

    def _read(self, seq, address, shown, note, kind):
        if seq != self._seq:
            return
        if shown is not None:
            self._online[address] = True
        elif kind == "err":
            self._online[address] = False
        self.set(reading=False, view=shown, read_note=note, read_kind=kind)
        self._list()

    @rpc
    def refresh(self):
        return self.pick(self.get("picked"))


TAB = NetMachinesTab
