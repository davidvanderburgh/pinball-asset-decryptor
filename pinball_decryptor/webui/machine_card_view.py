"""What My machines' slide-out shows of a machine's SD card (Simon, 2026-12-12/13).

Simon: "show a mockup of the boot screen of the machine along with details about what each item is and the space
it takes. Show the capacity of the SD card, what the machine is and so on" - first a tab of its own, then (Simon,
2026-12-13, after David pointed at My machines): "use the existing top tab ... slide out panels like we do in
scenes ... the boot screen replaces the details panel".  :func:`view` turns :func:`core.machine_survey.survey`'s
facts into the words and shares the page draws.
"""

import os
import re
import tempfile
import time


#: the machine's platform as the page says it
PLATFORM_WORDS = {"spike2": "Stern Spike 2", "spike3": "Stern Spike 3"}


def _game_name(game):
    """``deadpool_le`` -> ``Deadpool LE`` (the Network tab's own spelling, a fallback)."""
    if not game:
        return ""
    words = game.replace("-", "_").split("_")
    return " ".join(w.upper() if w.lower() in ("le", "pro", "prem", "se", "ce") else w.capitalize()
                    for w in words if w)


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
        from . import multiboot_core as mt
        name, over = mt.theme_from_card(menu.get("theme"), menu.get("colors"))
        out = dict(mt.theme_colors(mt.DEFAULT_THEME) or {})
        out.update(mt.theme_colors(name) or {})
        out.update(over or {})
        return out
    except Exception:                                   # noqa: BLE001 - the sketch falls back to its own colours
        return {}


def game_title(game):
    """``godzilla_le`` -> ``Godzilla (LE / Premium)``, ``deadpool_pro`` -> ``Deadpool (Pro)``: the card's game
    folder, said as Stern sells it (plugins/stern/machine_info's edition words)."""
    if not game:
        return ""
    try:
        from ..plugins.stern import machine_info as mi
        for suffix, words in mi._EDITIONS:
            if game.endswith(suffix):
                return "%s (%s)" % (mi._title(game[:-len(suffix)]), words)
        return mi._title(game)
    except Exception:                                   # noqa: BLE001
        return _game_name(game)


def _unused(card, laid, facts):
    """The card's space no partition uses, said only when it is worth saying (over 100 MB)."""
    from ..core import machine_survey as ms
    first = facts["parts"][0]["start"] if facts.get("parts") else 0
    left = card - laid - first if card and laid else 0
    return ms.size_words(left) if left > 100e6 else ""


def update_words(u):
    """Simon (2026-12-17): what My machines says about a Stern update the machine downloaded -> ``{short, lines}``
    or None. *u* is :func:`machine_survey.stern_update`'s."""
    if not u:
        return None
    name = "Stern's update %s" % u["version"] if u.get("version") else "A Stern update"
    lines = []
    if u.get("waiting"):
        lines.append("%s is downloaded and waiting on the machine." % name)
        if u.get("guarded"):
            lines.append("It is not installed, because this card is updated with PAD. Installing it replaces the "
                         "card's PAD changes with Stern's files.")
            # PAD-2198 (eyeamred2u: "Is PAD able to add this update?"): the way that keeps the changes comes first
            lines.append("To get %s and keep your PAD changes, download Stern's %s card image, then use Update to "
                         "on this machine's row in My machines." % ((u["version"], u["version"]) if u.get("version")
                                                                    else ("the update", "new")))
            if u.get("auto_off"):
                lines.append("To install it anyway, press INSTALL twice in Stern's service menu.")
            else:
                lines.append("This game can restart the machine every few minutes to ask for it. To stop that, set "
                             "UPDATE AUTO/MANUAL to manual in Stern's service menu, or write the card again with "
                             "this version of PAD.")
                lines.append("To install it anyway, start the machine with a USB stick holding a file named "
                             "stern-update-ok.")
    if u.get("last"):
        lines.append("PAD's update guard, last: %s" % u["last"])
    short = ("Stern %s waiting" % u["version"] if u.get("version") else "Stern update waiting") \
        if u.get("waiting") else ""
    # PAD-2208: what is waiting, for the row's Update to (shellx_machines.machine_waiting)
    return dict(short=short, lines=lines, build=list(u.get("build") or []) if u.get("waiting") else [],
                game=u.get("game") or "")


def view(facts, address):
    """:func:`machine_survey.survey`'s facts -> what the page shows (sizes said, shares of the card worked out)."""
    from ..core import machine_survey as ms
    W = ms.size_words
    card = facts.get("card_bytes") or 0
    game = game_title(facts.get("game"))
    parts = []
    for p in facts.get("parts") or []:
        used = p.get("used")
        parts.append(dict(
            n=p["n"], start=p["start"], role=p["role"], what=p["what"], size=W(p["bytes"]), pct=_pct(p["bytes"], card),
            used=W(used) if used is not None else "", free=W(p.get("free")) if p.get("free") is not None else "",
            used_pct=_pct(used, p.get("fs_size") or p["bytes"]) if used is not None else None,
            mount=p.get("mount") or "", game=_game_name(p.get("game")),
            folders=[dict(name=f["name"], size=W(f["bytes"]), what=f.get("what", "")) for f in p.get("folders") or []]))
    from ..core import machine_build
    from ..plugins.stern.machine_info import short_version
    build = machine_build.split(facts.get("build"))
    laid = sum(p["bytes"] for p in facts.get("parts") or [] if p["n"] != 4)
    out = dict(
        address=address, game=game or "Not known", game_dir=facts.get("game") or "",
        platform=PLATFORM_WORDS.get(facts.get("platform") or ("spike2" if facts.get("spike2") else ""),
                                    "Not a Stern Spike 2 or Spike 3 machine"),
        build=short_version(build[1]) if build else "",            # PAD-2443: the game code it runs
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
    # the line under the machine's name on My machines once its card has been read
    free = sum(p.get("free") or 0 for p in facts.get("parts") or [] if p["n"] in (facts.get("game_parts") or (3, 7)))
    kind = {"menu": "PAD multi-boot", "testcard": "PAD test card", "game": "One game"}.get(facts.get("kind"), "")
    n_items = len((facts.get("menu") or {}).get("items") or [])
    out["stern_update"] = update_words(facts.get("stern_update"))
    out["summary"] = " · ".join(x for x in (
        kind + (" (%d items)" % n_items if n_items else ""),
        "%s card, %s free for games" % (W(card), W(free)) if card else "",
        (out["stern_update"] or {}).get("short", "")) if x)
    out["bar"] = [dict(n=p["n"], pct=_pct(p["bytes"], card), used_pct=_pct(p.get("used"), p.get("fs_size") or p["bytes"]))
                  for p in sorted(facts.get("parts") or [], key=lambda p: p["start"]) if p["n"] != 4]
    menu = facts.get("menu")
    if menu:
        hl = facts.get("last") if facts.get("last") is not None else menu.get("default", 0)
        items = []
        for it in menu["items"]:
            words = it.get("what", "")
            if it["kind"] == "game":
                words = "A game: %s" % (game_title(it.get("game")) or "game files")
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
