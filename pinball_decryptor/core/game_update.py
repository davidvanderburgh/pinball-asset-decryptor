"""PAD-1585: "Update to 1.0.1" - a machine's project carried onto Stern's newer build, by PAD instead of Stern's
updater (which a card PAD built now refuses: core/update_guard.py).

The steps are the one-click port's (core/mod_port.py: extract the new stock image, transfer the project's work onto
it, stage, build); what this module adds is what an UPDATE needs on top:

* :func:`check_new_card`: the image the owner gives is the same game as the machine's and a newer build, before
  minutes go into extracting it;
* :func:`carry_report`: what cannot be carried, said BEFORE anything is built (a sound whose slot is gone or now
  holds another sound, a clip the new build lacks, modes the app has no port for yet), so the owner chooses
  between updating without those and waiting.

The app downloads nothing: the owner fetches the new image from Stern and points at it.
"""
from __future__ import annotations

import os
import struct


class UpdateRefused(Exception):
    """The image cannot update this machine (another game, an older or the same build): the words say why."""


def _label(game, version):
    try:
        from ..plugins.stern.mode_project import title_label
        return title_label(game, version)
    except Exception:                                   # noqa: BLE001
        return "%s %s" % (game, version)


def _key(version):
    """*version* ("0.88.0", "1_16_0") as a tuple of numbers to compare, or ``None`` when it is not one (a card
    that does not say its build)."""
    try:
        return tuple(int(p) for p in str(version or "").replace("_", ".").split("."))
    except ValueError:
        return None


def read_build(card, reader=None):
    """``(game, version)`` of the Stern card image *card* (its game program's and index's own words)."""
    if reader is None:
        from ..plugins.stern import spike1_video_modes
        s1 = spike1_video_modes.card_build(card)
        # parity: dispatch, a Spike 1 card's folders are the same on every game: its index says which it is (PAD-2578)
        if s1:
            return s1
        from ..plugins.stern import title_reader
        reader = title_reader.game_program
    game, version = reader(card)[:2]
    return game, version


def spike3_multiboot(card):
    """True when *card* is a Stern Spike 3 card whose game is PAD's multi-boot menu (tools/spike3_emu/mks3multi.py:
    every image's games tree in /games/pad/imgN). False for any other card, and when it cannot be read (no key)."""
    try:
        from ..plugins.stern import spike3
        # parity: only a Spike 3 card can carry PAD's multi-boot menu
        if not spike3.is_spike3_card(card):
            return False
        from ..plugins.stern import spike3_card, spike3_modes
        from ..plugins.stern.ext4 import Ext4Reader
        vol = spike3_card.open_games(card)
    except Exception:                                   # noqa: BLE001 - not Spike 3, no key, unreadable
        return False
    try:
        return spike3_modes.card_state(Ext4Reader(vol, 0, vol.size))[0] == "multiboot"
    except Exception:                                   # noqa: BLE001
        return False
    finally:
        vol.close()


def check_new_card(machine_card, new_card, reader=None):
    """``(old_label, new_label)`` when *new_card* is the same game as *machine_card* and a newer build of it;
    raises :class:`UpdateRefused` otherwise, in words for the owner."""
    try:
        new_game, new_ver = read_build(new_card, reader)
    except Exception as e:                              # noqa: BLE001
        raise UpdateRefused("%s is not a Stern card image the app can read (%s)."
                            % (os.path.basename(new_card), e)) from None
    try:
        old_game, old_ver = read_build(machine_card, reader)
    except Exception:                                   # noqa: BLE001
        old_game, old_ver = None, None
    new_label = _label(new_game, new_ver)
    if old_game is None:
        return "", new_label
    old_label = _label(old_game, old_ver)
    if old_game != new_game:
        raise UpdateRefused("%s is %s, but this machine is %s: pick the new card image of its own game."
                            % (os.path.basename(new_card), new_label, old_label))
    if _key(new_ver) is None:
        raise UpdateRefused("%s does not say which build of %s it is: pick the new card image as it came from "
                            "Stern." % (os.path.basename(new_card), new_label))
    if _key(old_ver) is not None and _key(new_ver) <= _key(old_ver):
        raise UpdateRefused("%s is %s, and this machine already runs %s: pick the newer build."
                            % (os.path.basename(new_card), new_label, old_label))
    return old_label, new_label


#: the plan's categories as the report counts them
_CATS = (("audio", "sound"), ("video", "video"), ("image", "picture"), ("text", "text edit"),
         ("edited", "edited file"))


def _n(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def carry_report(plan, detail_lines, modes_line="", modes_blocked=False, new_label="", modes_left=(),
                 modes=0):
    """What the update carries and what it cannot, for the question asked before the build.

    *plan* is :func:`core.mod_transfer.plan_transfer`'s; *detail_lines* its
    :func:`~core.mod_transfer.plan_detail_lines` (``[(level, text)]``: the error and warning ones name what is
    left out); *modes_line* the manufacturer's ``mode_news`` sentence and *modes_blocked* whether it says the
    modes can't run on the new build. -> ``{"carried": [...], "left_out": [...], "modes": str, "clean": bool}``."""
    carried = []
    for key, word in _CATS:
        got = plan.get(key) or {}
        n = len(got.get("matched") or ()) + len(got.get("remapped") or ())
        if n:
            carried.append(_n(n, word))
    own = len((plan.get("own_clips") or {}).get("matched") or ())
    if own:     # PAD-2209: made again from the new build's clip
        carried.append("%d clip%s of a mode's own" % (own, "" if own == 1 else "s"))
    if modes:   # PAD-2364: the custom modes that go along (every maker but Stern Spike 2 / 3)
        carried.append(_n(modes, "custom mode"))
    left = [text for level, text in detail_lines if level in ("error", "warning")] + list(modes_left)
    text_drop = len((plan.get("text") or {}).get("dropped") or ())
    # (the transfer's own line starts "Transfer: N text edit(s)": PAD-2209 had it twice)
    if text_drop and not any("text edit" in t.lower() for t in left):
        left.append("%s cannot be carried: the new build has no matching line." % _n(text_drop, "text edit"))
    stuck = modes_line if modes_blocked else ""
    return {"carried": carried, "left_out": left, "modes": stuck,
            "clean": not left and not stuck, "new_label": new_label}


def question(report, cap=12, build=True):
    """``(title, message)`` of the question asked before the build: yes builds without what is left out.
    With *build* False (PAD-2209) the update makes the new project only, and the question says so."""
    new = report.get("new_label") or "the new build"
    carried = ", ".join(report["carried"]) or "nothing"
    lines = ["Carried onto %s: %s." % (new, carried)]
    if report["clean"]:
        lines += ["", "Everything in the project carries over.", "",
                  "Build the update now? Nothing has been written yet." if build else
                  "Make the new project now? Nothing has been written yet."]
        return "Update to %s" % new, "\n".join(lines)
    lines += ["", "These can NOT be carried:"]
    left = report["left_out"]
    for t in left[:cap]:        # an indented line names a file of the line above it
        lines.append("      " + t.strip() if t.startswith(" ") else "  - " + t.replace("Transfer: ", "", 1))
    if len(left) > cap:
        lines.append("  - and %d more (all of them are in the log)" % (len(left) - cap))
    if report["modes"]:
        lines.append("  - " + report["modes"])
        lines.append("    The modes go on again once the app can run them on this build: update without them "
                     "now, or wait.")
    lines += ["", "Yes builds the update without these. No stops here: nothing has been written." if build else
              "Yes makes the project without these. No stops here: nothing has been written."]
    return "Update to %s without these?" % new, "\n".join(lines)


# ---- modes (Stern Spike 2): carried by shot name onto the new build --------------------------------------
def modes_check(project, workspace):
    """``(carry, left_out)`` for the modes of *project* on the build extracted into *workspace*, checked the way
    ``mode_project.copy_modes`` matches them (shots by NAME, :func:`retarget`) without copying anything:
    *carry* the slugs that run there as they are (and code modes, which a build checks), *left_out* a sentence
    per mode that names a shot the new build lacks or does not load. Those stay in the old project (nothing
    is lost): an update without them never puts a mode on the card that a build would refuse.
    ``([], [])`` when the project has no modes or the new build has no port (``mode_news`` says that)."""
    from ..plugins.stern import mode_project as MP
    from ..plugins.stern import code_modes as CM
    try:
        found, broken = MP.list_modes(project)
        codes = CM.code_slugs(project)
    except Exception:                                   # noqa: BLE001
        return [], []
    if not found and not broken and not codes:
        return [], []
    try:
        _card, p = MP.project_profile(workspace)
    except Exception:                                   # noqa: BLE001
        p = None
    if p is None:
        return [], []
    carry, left = [], []
    for slug, spec in found:
        new, dropped = MP.retarget(spec, p)
        problems = []
        if not dropped:
            try:
                problems = MP.validate(new, MP.mode_folder(project, slug))
            except Exception:                           # noqa: BLE001
                problems = []
        if dropped or problems:
            why = ("%s has no %s" % (p.label, ", ".join(dropped))) if dropped else " ".join(problems)
            left.append("Mode %s: %s. It stays in the old project: pick its shots again there, then Copy to... "
                        "on the Modes tab carries it over." % (spec.name, why))
        else:
            carry.append(slug)
    for slug, why in broken:
        left.append("Mode %s: its file does not load (%s)." % (slug, why))
    return carry + list(codes), left


def carry_modes(project, workspace, slugs, log=None, told=None):
    """Copy the modes *slugs* (:func:`modes_check`'s *carry*) of *project* into the new build's *workspace*
    (``mode_project.copy_modes``: whole folders, saved for the new title). -> the report's summary ('' when
    there is nothing to carry). *told* is given copy_modes' whole report."""
    if not slugs:
        return ""
    from ..plugins.stern import mode_project as MP
    report = MP.copy_modes(project, workspace, slugs=slugs)
    if told:
        told(report)
    if log:
        for line in report.lines():
            log("Modes: " + line, "info")
    return report.summary().split("\n\n", 1)[0]


# ---- a multi-boot card: every image of the game, the rest left alone ------------------------------------
def _table(path):
    """{number: (start, sectors)} of an image's partitions, 5 and up the logical ones in chain order."""
    out = {}
    with open(path, "rb") as f:
        def entries(sector):
            f.seek(sector * 512)
            raw = f.read(512)
            if len(raw) != 512 or raw[510:] != b"\x55\xaa":
                raise ValueError("no partition table at sector %d" % sector)
            return [(raw[446 + i * 16 + 4],) + struct.unpack_from("<II", raw, 446 + i * 16 + 8) for i in range(4)]
        extended = 0
        for i, (kind, start, count) in enumerate(entries(0)):
            if kind in (0x05, 0x0F, 0x85):
                extended = start
            elif count:
                out[i + 1] = (start, count)
        at, n = extended, 5
        while at and n < 64:
            (_k, start, count), (_k2, following, more) = entries(at)[:2]
            if count:
                out[n] = (at + start, count)
                n += 1
            at = extended + following if more else 0
    return out


def release_fits_in_place(card, new_card, layout):
    """Can *card*'s first image become the release *new_card* is without building the card again?  Its system
    goes into the partitions the card has, so they must be the new release's sizes; a *layout* other than the
    compact one ("store") also holds each image's games partition as the release laid it out. On a "spike3" card
    every image is a folder of the one games partition, so that one may be of another size."""
    try:
        have, want = _table(card), _table(new_card)
    except (OSError, ValueError, struct.error):
        return False
    if layout == "spike3":  # parity: dispatch, each era has its own card layout
        # what tools/spike3_emu/mks3multi.py (other_system) asks: the same places, the same boot and system sizes
        return ({n: at for n, (at, _c) in have.items()} == {n: at for n, (at, _c) in want.items()}
                and {1, 2, 6} <= set(have) and all(have[n] == want[n] for n in (1, 2)))
    if any(n not in have or n not in want or have[n][1] != want[n][1] for n in (1, 2, 5, 6)):
        return False
    return layout == "store" or all(have.get(n) == want.get(n) for n in (1, 2, 3, 5, 6))


def multiboot_plan(rows, new_card, reader=None, project_of=None):
    """What an update does to each image of a multi-boot card, before anything runs.

    *rows* are ``(index, path, is_group)`` of the Multi-boot tab's rows; *new_card* the new stock image. A row is
    ``("project", folder)`` when its image is a build of the same game the app made from a project that is still
    there (the project goes onto the new build, as a one-game update), ``("stock", "")`` when it is Stern's own
    image of that game (it becomes the new image as it is), or ``("keep", why)`` - another game, a random card, a
    build of this game the app has no project of, an image not older than the new one. -> ``(new_label, [(index,
    kind, what)])``; raises :class:`UpdateRefused` when no row is that game at all."""
    if reader is None:
        from ..plugins.stern import title_reader
        reader = title_reader.game_program
    if project_of is None:
        from .extract_source import _build_project
        project_of = _build_project
    try:
        new_game, new_ver = read_build(new_card, reader)
    except Exception as e:                              # noqa: BLE001
        raise UpdateRefused("%s is not a Stern card image the app can read (%s)."
                            % (os.path.basename(new_card), e)) from None
    new_label = _label(new_game, new_ver)
    out, same = [], 0
    for index, path, group in rows:
        if group:
            out.append((index, "keep", "a random card: it rolls between the images it names"))
            continue
        try:
            game, ver = read_build(path, reader)
        except Exception:                               # noqa: BLE001
            out.append((index, "keep", "its image (%s) could not be read" % os.path.basename(path or "?")))
            continue
        if game != new_game:
            out.append((index, "keep", "another game (%s)" % _label(game, ver)))
            continue
        same += 1
        if _key(ver) is None or _key(new_ver) is None:
            out.append((index, "keep", "its build of %s could not be read" % _label(game, "").strip()))
            continue
        if _key(ver) >= _key(new_ver):
            out.append((index, "keep", "already %s" % _label(game, ver)))
            continue
        project = project_of(path)
        if project and os.path.isdir(project):
            out.append((index, "project", project))
        elif project:
            out.append((index, "keep", "a build of %s whose project folder (%s) is gone"
                        % (_label(game, ver), project)))
        else:
            stock = _stock_status(path)
            if stock == "official":
                out.append((index, "stock", ""))
            elif stock in ("", "unknown"):
                # the stock records cover current releases only, and an update starts from an older one: an
                # image the app did not build and cannot check is taken as Stern's, and the question says so
                out.append((index, "stock", "unchecked"))
            else:
                out.append((index, "keep", "a build of %s made elsewhere: the app has no project of it to carry"
                            % _label(game, ver)))
    if not same:
        raise UpdateRefused("No image on this card is %s's game: pick the new card image of one of its games."
                            % new_label)
    return new_label, out


def _stock_status(path):
    """The stock check's word for *path*: "official" (Stern's own release, byte for byte), "modified" (a release
    with files changed), "unknown" (a release the app has no record of - every older build) or ""."""
    try:
        from ..plugins.stern import stock_prints
        got = stock_prints.check_card(path)
        return (got or {}).get("status") or ""
    except Exception:                                   # noqa: BLE001
        return ""


def workspace_for(project, new_label):
    """Where an update's extract of the new build goes: beside *project*, named for it and the new build, so two
    projects in one folder never share one."""
    parent = os.path.dirname(os.path.abspath(project))
    new_label = "".join("-" if c in '<>:"/\\|?*' else c for c in new_label)
    return os.path.join(parent, "%s (%s)" % (os.path.basename(os.path.normpath(project)), new_label))
