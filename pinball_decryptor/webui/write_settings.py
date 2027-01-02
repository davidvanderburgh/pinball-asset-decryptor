"""PAD-2684: the settings a Write puts on the card that are no file of the project, for the Write tab's list.

Jim-Beam ticked only the score feed on a Game of Thrones card, and Write warned that nothing was modified and the build
would be a copy of the original - though it puts the feed on. Each row here asks the same question the build asks, and
none opens a card."""
import importlib


def _stern(name):
    return importlib.import_module("..plugins.stern." + name, __package__)


def _feed(p):
    if not _stern("score_feed").wanted(p):
        return ""
    if _stern("online_coop").load(p)["on"]:
        return "Online co-op: every game's scores go to the campaign's server"
    return "Score feed: each game's final scores go to your server" + (
        ", players asked for their initials" if _stern("score_feed")._tick(p, "initials") else "")


def _feed_spike1(p):
    SF = _stern("spike1_score_feed")
    if not SF.wanted(p):
        return ""
    return "Score feed: each game's final scores go to the relay" + (
        ", and its events during the game" if SF.live_on(p) else "") + (
        ", players asked for their initials" + _initials_sounds(p) if SF.initials_on(p) else "")


def _feed_sam(p):
    SF = _stern("sam_score_feed")
    if not SF.wanted(p):
        return ""
    return "Score feed: each game's final scores go to the relay" + (
        ", and its events during the game" if SF.live_on(p) else "") + (
        ", players asked for their initials" if SF.initials_on(p) else "")


def _initials_sounds(p):
    said = [x for x in (_stern("spike1_initials_sounds").said(p),        # PAD-2695
                        _stern("spike1_initials_lights").said(p)) if x]   # PAD-2700
    return " (%s)" % ", ".join(said) if said else ""


def _video_mode(p):
    got = _stern("spike1_video_modes").project_mode(p)
    return "Video mode: %s" % got[0] if got else ""


def _speaker(p):
    from ..core import speaker
    on, name = speaker.load(p)
    return "Speaker: phones can play music through the machine" if on and not speaker.name_problem(name) else ""


def _room_lights(p):
    rec = _stern("room_lights").wanted(p)
    n = len(rec["lights"]) if rec else 0
    return "Room lights: %d light%s" % (n, "" if n == 1 else "s") if n else ""


def _offline_insider(p):
    from ..core import offline_insider
    return "Offline Insider" if offline_insider.is_on(p) else ""


def _count(words, items, one, many):
    return "%s: %d %s" % (words, len(items), one if len(items) == 1 else many) if items else ""


def _records(p):
    return _count("High scores", _stern("mode_records").load(p), "record of your own", "records of your own")


def _shows(p):
    return _count("Expression lights", _stern("cab_shows").load(p), "light show", "light shows")


def _songs(p):
    return _count("Jukebox", _stern("jukebox").load(p).songs, "song", "songs")


def _start_menu(p):
    changed = _stern("start_menu").load(p)["count"] is not None or _stern("engine")._own_menu_changed(p)
    return "Start menu: your changes" if changed else ""


def _on(words, module, load="load"):
    return lambda p: words if getattr(_stern(module), load)(p) else ""


#: (key of the service menu row that lists it already, the tab, its row's words or "" when it is not on)
SPIKE1 = (
    ("", "Network", _feed_spike1),
    ("", "Video modes", _video_mode),
)
SPIKE2 = (
    ("", "Network", _feed),
    ("", "Network", _room_lights),
    ("", "Network", _speaker),
    ("", "Play options", _on("Phone Wi-Fi QR codes", "wifi_qr")),
    ("", "Play options", _offline_insider),
    ("", "Modes", _records),
    ("", "Audio", _songs),
    ("music_mode", "Audio", lambda p: "Music and sound options" if _stern("sound_modes").load(p).any else ""),
    ("audio_profile", "Audio", _on("Audio profiles", "audio_profiles")),
    ("", "Play options", _on("Inactivity pauses the timers", "idle_pause")),
    ("", "Play options", _on("Ask about saved progress", "saved_question", "wanted")),       # PAD-2829
    ("", "Attract", lambda p: "" if _stern("attract_items").load(p).empty() else "Attract mode items"),
    ("handicap", "Play options", _on("Handicap for each player", "handicap")),
    ("difficulty", "Play options", _on("Game difficulty", "handicap", "load_difficulty")),
    ("colour_blind", "Play options", _on("Color-blind insert colors", "accessibility", "load_cvd")),
    ("spoken_scores", "Play options", _on("Spoken scores", "accessibility", "load_spoken")),
    ("captions", "Play options", _on("Captions", "accessibility", "load_captions")),
    ("", "Play options", _on("Co-op play", "coop_play")),
    ("timed_game", "Play options", _on("Timed game", "timed_game", "on_card")),
    ("prolonged_comp", "Play options", _on("Prolonged Competition", "prolonged_comp")),
    ("", "Expression lights", _shows),
    ("", "Start menu", _start_menu),
)


def _cgc_feed(p):
    feed = importlib.import_module("..plugins.cgc.score_feed", __package__)
    return "Score feed: each game's final scores go to your server" if feed.wanted(p) else ""


def _feed_whitestar(p):
    SF = _stern("whitestar_score_feed")
    if not SF.wanted(p):
        return ""
    return "Score feed: each game's final scores go to the relay" + (
        ", and its events during the game" if SF.live_on(p) else "") + (
        ", players asked for their initials" if SF.initials_on(p) else "")


WHITESTAR = (("", "Network", _feed_whitestar),)                 # PAD-2756
SAM = (("", "Network", _feed_sam),)                             # PAD-2756


def _ped_feed(p):                                               # PAD-2736
    feed = importlib.import_module("..plugins.pedretti.score_feed", __package__)
    return ("Score feed: each game's final scores go to your server" + (
        ", and its events during the game" if feed.live_on(p) else "")) if feed.wanted(p) else ""


PEDRETTI = (("", "Network", _ped_feed),)
CGC = (("", "Network", _cgc_feed), ("", "Network", _room_lights))


def _table(mfr):
    """The settings *mfr*'s builds take. The makers whose settings are in a title's own folder are
    core.staged_modes.pending_settings."""
    key = getattr(mfr, "key", "")
    if key == "cgc":
        return CGC
    if key == "pedretti":                                       # parity: dispatch, its own feed module
        return PEDRETTI
    # parity: dispatch, each era's build has its own settings
    return {"whitestar": WHITESTAR, "sam": SAM, "spike1": SPIKE1, "spike2": SPIKE2, "spike3": SPIKE2}.get(
        getattr(mfr, "_era", "spike2"), ()) if key == "stern" else ()


def _menu_keys(project):
    """The settings the list has already, as rows of the operator menu."""
    try:
        return {w[0] for w in _stern("service_menu").wanted(project)}
    except Exception:                                   # noqa: BLE001 - unreadable: none listed
        return set()


def staged(mfr, project):
    """``[(words, tab)]`` of the settings a Write of *project* puts on *mfr*'s card."""
    table = _table(mfr) if project else ()
    listed = _menu_keys(project) if table is SPIKE2 else ()
    out = []
    for menu_key, tab, words in table:
        if menu_key and menu_key in listed:
            continue
        try:
            said = words(project)
        except Exception:                               # noqa: BLE001 - an unreadable setting is not on
            said = ""
        if said:
            out.append((said, tab))
    return out
