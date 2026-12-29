"""Mode boards on Stern games (PAD-2293): the project's modes as :mod:`..mode_boards` reads them, the boards it joined
(the sidecar's ``mode_boards``) and the lines they add to the card's ``scorefeed.cfg``.

A mode written in C has a board when it hands its points over itself (``pm_board_result``, MODE_SDK.md)."""
import dataclasses
import os

from .. import mode_boards as MB

VIDEO_WHY = "A video mode has no board of its own. Play it from a mode made of blocks, and that mode can have one."
WIZARD_WHY = "It hands the player the game's own mode, which has no points of its own to compare."
CODE_WHY = ("It is written in C and does not hand its points over. Call pm_board_result when it ends "
            "(the mode SDK has the details).")
WEEK_FORM_WHY = "It has to start as a challenge. In its editor, pick a challenge game of, then A new challenge of its own."
WEEK_BLOCKS_WHY = ("It has to start as a challenge. Add When the player picks the challenge, set to A new challenge of its "
                   "own, first.")
WEEK_CODE_WHY = "It has to be a challenge of its own on the start menu. Call pm_challenge_add first."
WEEK_GAME_WHY = "This game has no challenges on its start menu."


def load(project):
    """The project's joined boards (:func:`..mode_boards.normal`); none for an unreadable or missing sidecar."""
    if not project or not os.path.isdir(project):
        return MB.normal(None)
    from ...core import staged_changes
    try:
        return MB.normal(staged_changes.load(project).get(MB.STAGED_KEY))
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: none
        return MB.normal(None)


def save(project, settings):
    from ...core import staged_changes
    data = staged_changes.load(project)
    new = MB.normal(settings)
    if new["boards"]:
        data[MB.STAGED_KEY] = new
    else:
        data.pop(MB.STAGED_KEY, None)
    staged_changes.save(project, data)
    if new["boards"]:
        freshen(project)
    return new


def freshen(project):
    """The C of blocks modes made by an app older than the boards, written again: it hands no points over as it is."""
    from . import block_modes as BM, code_modes as CM
    for slug in CM.code_slugs(project):
        try:
            if BM.is_blocks(project, slug):
                with open(CM.source_path(project, slug), encoding="utf-8", errors="replace") as f:
                    old = "pm_board_result" not in f.read()
                if old:
                    BM.regenerate(project, slug)
        except (OSError, ValueError):                   # its row says it could not be read
            continue


def _defaults():
    from . import mode_project as MP
    out = {}
    for f in dataclasses.fields(MP.ModeSpec):
        if f.default is not dataclasses.MISSING:
            out[f.name] = f.default
        elif f.default_factory is not dataclasses.MISSING:
            out[f.name] = f.default_factory()
    return out


def _family(key):
    from . import mode_project as MP
    return "stern " + (MP.family_of_key(key) if key else "")


def weekly_on(prof):
    """Whether a card of *prof*'s title can have a challenge of the week. An unknown title is taken as Spike 2."""
    from .accessibility import is_spike3
    if prof is None or not is_spike3(prof):             # parity: dispatch, a Spike 2 mode says why itself
        return True
    # parity: AC/DC Remastered's start menu has no challenges to take turns on
    return bool(getattr(prof, "challenge_menu", 0) or getattr(prof, "challenges", ()))


def weekly_here(project):
    from . import mode_project as MP
    try:
        return weekly_on(MP.project_profile(project)[1])
    except (OSError, ValueError):
        return True


def _week_why(p, own, any_challenge, how):
    """Why a mode cannot take turns in a challenge of the week, or ``""``: the start menu has to offer it. *own*: it adds
    a challenge of its own; *any_challenge*: it is one, in place of the game's own too, which is all it can be on a
    title whose menu takes no new ones (*p*, the title's profile, None when it is not known)."""
    if p is None or getattr(p, "challenge_menu", 0):
        return "" if own else how
    if not getattr(p, "challenges", ()):
        return WEEK_GAME_WHY
    return "" if any_challenge else "It has to start as a challenge. Give it the place of one of the game's own first."


def modes(project):
    """The project's modes as :func:`..mode_boards.mode` rows, in slot order."""
    from . import block_modes as BM
    from . import code_modes as CM
    from . import mode_project as MP
    from . import video_mode_build as VB
    if not project or not os.path.isdir(project):
        return []
    out, blank = [], _defaults()
    found, broken = MP.list_modes(project)
    try:
        menu = MP.project_profile(project)[1]
    except (OSError, ValueError):
        menu = None
    for slug, spec in found:
        values = {f.name: getattr(spec, f.name) for f in dataclasses.fields(spec)}
        rules = MB.fingerprint(_family(spec.title), form=MB.form_rules(values, blank))
        pick = spec.challenge if isinstance(spec.challenge, int) else -1
        out.append(MB.mode(slug, spec.name, rules, WIZARD_WHY if spec.game_wizard else "",
                           _week_why(menu, pick == MP.CHALLENGE_NEW, pick >= 0, WEEK_FORM_WHY)))
    out += [MB.mode(slug, slug, "", "It could not be read (%s)." % why) for slug, why in broken]
    code = CM.code_slugs(project)
    folder = MP.modes_dir(project)
    game = None
    for slug in code:
        if VB.is_video(project, slug):
            continue
        name = slug
        try:
            spec = CM.load(project, slug)
            name = spec.name
            if game is None:
                prof = CM.profile_for(project, [(slug, spec)])
                game = _family(getattr(prof, "key", "") or (spec.extra or {}).get("title") or "")
            if BM.is_blocks(project, slug):
                program = BM.load(project, slug)
                parts = {"blocks": MB.block_rules(program), "videos": MB._videos(folder, BM.uses_videos(program))}
                name, why = program["name"] or slug.upper(), ""
                picks = [str(h.get("challenge") or "") for h in (s.get("hat") or {} for s in program.get("scripts") or ())
                         if h.get("kind") == "challenge"]
                week = _week_why(menu, BM.CHALLENGE_NEW in picks, any(picks), WEEK_BLOCKS_WHY)
            else:
                with open(CM.source_path(project, slug), encoding="utf-8", errors="replace") as f:
                    text = f.read()
                parts, why = {"source": MB.source_rules(text)}, "" if "pm_board_result" in text else CODE_WHY
                name = CM._name_from_source(CM.source_path(project, slug)) or name
                week = _week_why(menu, "pm_challenge_add" in text, "pm_challenge_" in text, WEEK_CODE_WHY)
            out.append(MB.mode(slug, name, MB.fingerprint(game, **parts), why, week))
        except (OSError, ValueError) as e:
            out.append(MB.mode(slug, name, "", "It could not be read (%s)." % (getattr(e, "strerror", None) or e)))
    for slug in VB.video_slugs(project):
        out.append(MB.mode(slug, slug, "", VIDEO_WHY))
    return MB.one_name_each(out)


def into_plan(result, game_elf, scratch):
    """The project's boards onto a planned card that carries its modes: their lines after the score feed's, or a
    ``scorefeed.cfg`` of their own when the feed is off. Says in ``result.lines`` what counts and what is left out."""
    from . import score_feed as SF
    project = getattr(result, "project", "")
    settings = load(project)
    if not settings["boards"]:
        return
    why = SF.title_refusal(result.profile)
    if why:
        result.lines.append("mode boards: left out: %s" % why)
        return
    rows, weekly = modes(project), weekly_on(result.profile)
    for b, name, why in MB.matched(settings, rows, weekly):
        if why or not b.get("weekly"):
            result.lines.append("mode boards: %s" % (
                "left out: %s" % why if why else "%s's best run of each game goes to %s" % (name, b["url"])))
            continue
        turn = MB.week_rows(b, rows)
        result.lines.append("mode boards: %s: a challenge of the week, %d modes in turn. Its scores go to %s" % (
            b["title"], len(turn), b["url"]))
        result.lines += ["mode boards: %s: no challenge in one of its weeks. %s" % (b["title"], w)
                         for _name, m, w in turn if not m]
    lines = MB.cfg_lines(settings, rows, weekly)
    if not lines:
        return
    path = getattr(result, "scorefeed_file", "")
    if path:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    else:
        text = SF.cfg_text("", getattr(result.profile, "label", ""), game_elf, False)
        os.makedirs(scratch, exist_ok=True)
        path = os.path.join(scratch, SF.CFG_NAME)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text + "".join(ln + "\n" for ln in lines))
    result.scorefeed_file = path
