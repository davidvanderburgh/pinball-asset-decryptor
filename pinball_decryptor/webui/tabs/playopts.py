"""Play options: what changes how the game plays or reports and keeps Insider Connected (PAD-1204).

David: the Modes tab's banner says a card with modes sends nothing to Insider Connected, so people reading it took
every tick on that tab to cost them Insider Connected, and the ticks had grown too crammed beside the mode list.
Handicap per player (PAD-1033), Prolonged Competition (PAD-1041), inactivity pausing the timers (PAD-1022) and
phone Wi-Fi QR codes (PAD-1894) change no score, so a card carrying only those stays on Insider Connected: they have a tab of
their own that says so. The score feed (PAD-1204) was here until it moved to the Network tab
(webui/tabs/network.py) with remote access: both only matter on the owner's home network.

The options' state and actions stay the Modes service's (``modes.set_handicap``, ``modes.set_prolonged_comp``,
``modes.set_idle_pause``, ``modes.set_wifi_qr``, the handicap levels dialog): this tab asks it to publish them for
the project and its page draws them from the ``modes`` namespace."""

import json
import os
import re
import threading

from ...core.one_look import one_look
from ..battle_bot import BattleBot
from .base import TabService, rpc

#: Flipper Techniques rides Practice Mode's row (service_menu.MSEL_KEY)
FT_PRACTICE_KEY = "mode_select"

#: the battle's recommended healths (PAD-2801) worked out lately, so going back to a setting shows its number at once
HEALTH_KEPT = 32

#: the page's lead and the line that says Insider Connected stays (mode_project.KEEPS_IC_NOTE)
#: (no word of the mode maker: the tab shows on a Spike 2 card whatever the Modes tab's switch says)
INTRO = "Options for how the game itself plays and what it reports. Tick what you want, then Write the card."

#: Simon (2026-12-01): "Use the layout style you mocked up ... Online coop ... would be a sub category of "Play
#: Option"" - the tab's own pages, hung under it in the left column (Mockups/play-options-subtabs.html): key, label,
#: icon. Co-op & Teams holds Nathan Hestley's grid and ALTERNATIVE MODES; the two co-op pages show only with the
#: preview switch that shows co-op play (the Modes tab's)
SUBS = (("handicap", "Handicap", "handicap"), ("coop", "Co-op & Teams", "coop"), ("online", "Online co-op", "online"),
        # PAD-2078 (DoomWalrus666): two players, one flipper each, fight as kaiju - a game with a battle preset only
        ("battle", "Split Flipper Battle", "star"),
        # PAD-2091 (PokeyCat): Insider Connected kept on the machine, no Stern servers (core/offline_insider.py)
        ("insider", "Offline Insider", "globe"),
        # PAD-2177 (PokeyCat): which Pokemon Discover meets in each place, and how often (plugins/stern/pokemon_dex.py)
        ("encounters", "Encounters", "list"),
        ("flipper", "Flipper Techniques", "play"),   # Simon (2026-12-12): under PRACTICE on the start menu
        )   # Simon (2026-12-14): the Practice menu and Start menu pages are the Attract menu tab now (attractmenu.py)
#: ... and the banner, which says Insider Connected keeps working, says what the co-op pages cost (a game played as one
#: of them stays off it; PAD-1443) whenever they are shown
#: PAD-2778: ... as is a timed game, where the game can have one
TIMED_IC_NOTE = "A timed game stays off Insider Connected too, whatever it scores."
COOP_IC_NOTE = ("Co-op & Teams and Online co-op are the exception: a game played as co-op, a team game or an "
                "Enhanced one stays off Insider Connected.")


class PlayOptionsTab(TabService):
    ns = "playopts"
    key = "Play Options"
    label = "Play options"
    group = "Make"
    icon = "gear"

    def __init__(self, window):
        super().__init__(window)
        from ...plugins.stern import mode_project as MP
        self.set(intro=INTRO, keeps_ic=MP.KEEPS_IC_NOTE, keeps_ic_head=MP.KEEPS_IC_HEAD, project="", sub="", subs=[],
                 online={}, battle={"offered": False}, insider={},
                 encounters={"offered": False}, battle_bot=None,
                 none_why="Open or extract a Stern Spike 2 card project first (Extract tab): the options are the "
                          "project's.")

        self.bot = BattleBot(self)
        self._health_known = {}                             # the fight's numbers -> recommend's answer
        self._health_asked = {}                             # "normal"/"tour" -> the numbers asked about last
        self._health_lock = threading.Lock()

    def _modes(self):
        return self.window.service("modes")

    def publish(self):
        """The three options for the project now, from the Modes service (its state, its actions)."""
        with one_look():                                    # PAD-2581
            for _part in self.publish_parts():
                pass

    def publish_parts(self):
        """:meth:`publish` a part at a time (a project's first takes seconds): Find anything lets the app answer between
        two of them (PAD-2546). So each part is a look of its own, never one held across a yield (PAD-2581)."""
        modes = self._modes()
        project = modes.project() if modes is not None else ""
        if modes is not None:
            for name in ("_publish_handicap", "_publish_comp", "_publish_timed", "_publish_idle",
                         "_publish_ask", "_publish_wifi_qr", "_publish_access",
                         "_publish_coop"):
                try:
                    with one_look():
                        getattr(modes, name)(project)
                except Exception:                           # noqa: BLE001 - that option just stays as it was
                    pass
                yield name
        with one_look():
            subs = self._subs(project)
        try:
            sub = self.get("sub") or ""
        except Exception:                                   # noqa: BLE001 - no store yet: the tab itself
            sub = ""
        if sub and sub not in [x["key"] for x in subs]:
            sub = ""
        now = {}                                            # (Practice and the countdown: the Start menu tab reads them)
        for key, read in (("online", self._online), ("battle", self._battle), ("insider", self._insider),
                          ("encounters", self._encounters), ("flipper", self._flipper)):
            with one_look():
                now[key] = read(project)
            yield key
        self.bot.show()
        self.set(project=project, subs=subs, sub=sub, **now,
                 coop_ic=COOP_IC_NOTE if any(x["key"] != "handicap" for x in subs) else "")

    def _coop_shown(self):
        try:
            return bool(self.window.modes_preview_on())
        except Exception:                                   # noqa: BLE001 - no co-op pages then
            return False

    def _subs(self, project):
        """The pages under the tab in the left column, each with whether its option is on (the dot)."""
        if not project:
            return []
        modes = self._modes()
        st = (lambda k: modes.get(k)) if modes is not None and hasattr(modes, "get") else (lambda k: None)
        out = []
        for key, label, icon in SUBS:
            if key == "handicap":
                if not st("hand_shown") and not st("diff_shown"):     # PAD-2061: the game difficulty is here too
                    continue
                on = bool(st("hand_on")) or bool(st("diff_on"))
            elif key == "battle":
                b = self._battle_game(project)
                if not b[0]:
                    continue
                from ...plugins.stern import split_battle as SB
                on = SB.is_on(project)
            elif key == "insider":
                on = bool(self._insider(project).get("on"))
            elif key == "encounters":
                if not self._enc_card(project):
                    continue
                from ...plugins.stern import pokemon_dex as PD
                on = PD.load(project) is not None
            elif key == "flipper":
                if not st("hand_shown") and not st("diff_shown"):     # a Stern card's project, as Handicap
                    continue
                on = bool(self._flipper(project).get("on"))
            elif not self._coop_shown() or not st("coop_shown"):
                continue
            elif key == "coop":
                on = bool(st("coop_on"))
            else:
                on = bool(self._online(project).get("on"))
            out.append({"key": key, "label": label, "icon": icon, "on": on})
        return out

    def _online(self, project):
        """The Online co-op page: whether the project posts to an online co-op server (set up on the Network tab) and
        whether the service menu's ONLINE CO-OP row goes on the card."""
        if not project:
            return {}
        try:
            from ...plugins.stern import online_coop as OC
            from ...plugins.stern import service_menu as SM
            st = OC.load(project)
            why = OC.problems(st) if st["on"] else []
            return {"on": bool(st["on"]), "url": st.get("url", ""), "campaign": st.get("campaign", ""),
                    "team": st.get("team", ""), "problem": why[0] if why else "",
                    "row": "online_coop" in SM.on_keys(project), "ready": bool(OC.wanted(project)),
                    "help": OC.MENU_HELP}
        except Exception:                                   # noqa: BLE001 - shown as not set up
            return {}

    # ---- PAD-2091: the Offline Insider page
    def _insider(self, project):
        """The Offline Insider page: whether it is ticked, and the Home Team as the card will carry it."""
        if not project:
            return {}
        try:
            from ...core import offline_insider as OI
            c = OI.load(project)
            return {"on": c["on"], "team": c["team"], "tick": OI.TICK, "help": OI.TICK_HELP,
                    "team_help": OI.TEAM_HELP, "max": OI.MAX_TEAM, "max_name": OI.MAX_NAME}
        except Exception:                                   # noqa: BLE001 - shown as off
            return {}

    def _insider_done(self, project, words=""):
        if words:
            try:
                self.window.service("modes")._say("offline insider: " + words)
            except Exception:                               # noqa: BLE001 - no log line then
                pass
        self.set(insider=self._insider(project), subs=self._subs(project))
        return True

    @rpc
    def insider_set_on(self, on):
        """Tick or untick Offline Insider for the project (the Home Team stays either way)."""
        from ...core import offline_insider as OI
        project = self._project()
        if not project:
            return False
        OI.set_on(project, bool(on))
        return self._insider_done(project, "on" if on else "off")

    @rpc
    def insider_set_team(self, team):
        """Set the Home Team: a list of ``{"name", "initials"}`` (a player already on it keeps their uuid)."""
        from ...core import offline_insider as OI
        project = self._project()
        if not project or not isinstance(team, list):
            return False
        OI.set_team(project, team)
        return self._insider_done(project)

    # ---- PAD-2078: the Split Flipper Battle page
    def _battle_game(self, project):
        """(the card's game folder, its port's text) when the game has a battle preset, else ("", "")."""
        if not project:
            return "", ""
        try:
            from ...plugins.stern import coop_play as CP
            from ...plugins.stern import mode_project as MP
            from ...plugins.stern import split_battle as SB
            prof = CP.project_title(project)
            game = getattr(prof, "game_dir", "") or ""
            if not prof or not SB.offered(game):
                return "", ""
            path = MP.port_path(prof)
            text = ""
            if path and os.path.isfile(path):
                with open(path, encoding="utf-8") as f:
                    text = f.read()
            return game, text
        except Exception:                                   # noqa: BLE001 - not offered then
            return "", ""

    def _battle(self, project):
        game, port = self._battle_game(project)
        if not game:
            return {"offered": False}
        from ...plugins.stern import split_battle as SB
        try:
            return SB.page_state(project, game, port)
        except Exception as e:                              # noqa: BLE001 - shown on the page
            return {"offered": True, "error": str(e)}

    def _battle_cfg(self):
        from ...plugins.stern import split_battle as SB
        project = self._project()
        game, port = self._battle_game(project)
        return project, (SB.load(project, game, port) if game else None)

    def _project(self):
        modes = self._modes()
        return modes.project() if modes is not None else ""

    def _battle_done(self, project, words=""):
        if words:
            try:
                self.window.service("modes")._say("split flipper battle: " + words)
            except Exception:                               # noqa: BLE001 - no log line then
                pass
        self.set(battle=self._battle(project), subs=self._subs(project))
        self.bot.show()
        return True

    @rpc
    def battle_set_on(self, on):
        """Put the battle on the card's Challenge menu, or take it off (its settings stay)."""
        from ...plugins.stern import split_battle as SB
        project, cfg = self._battle_cfg()
        if cfg is None:
            return False
        if not cfg["on"] and on:                            # the first tick keeps the defaults as they are now
            SB.save(project, dict(cfg, on=True))
        else:
            SB.set_on(project, bool(on))
        return self._battle_done(project, "on" if on else "off")

    @rpc
    def battle_set(self, path, value):
        """Set one of the battle's settings (a dotted path: ``rounds.1.seconds``); None at a list's place removes it."""
        from ...plugins.stern import split_battle as SB
        project, cfg = self._battle_cfg()
        if cfg is None:
            return False
        try:
            SB.save(project, SB.set_path(cfg, path, value))
        except SB.BattleError as e:
            return self._battle_done(project, str(e)) and False
        return self._battle_done(project)

    @rpc
    def battle_bot_start(self, matches=20, version="normal", skills=None, watch=False):
        """Let a bot play it (PAD-2738): that many whole battles in the emulator; ``skills`` = how good each player is."""
        return self.bot.start(matches, version, skills, watch)

    @rpc
    def battle_bot_watch(self, on=True):
        """The bot's game at normal speed, with its window in front. Off: fast again."""
        return self.bot.watch(on)

    @rpc
    def battle_bot_stop(self):
        """Stop: the matches played so far are reported."""
        self.bot.bot_stop()
        return True

    def _battle_fight(self, version):
        from ...plugins.stern import split_battle as SB
        project = self._project()
        game, port = self._battle_game(project)
        if not game:
            return None, ""
        fight = SB.health_fight(SB.load(project, game, port), port, version == "tour")
        self._health_asked[version] = key = json.dumps(fight, sort_keys=True)     # on the loop: the newest is last
        return fight, key

    @rpc(loop=False)
    def battle_health(self, version="normal"):
        """PAD-2801: the health that leaves both players low at the end, of the "normal" battle or of the "tour"nament
        (core/battle_health.recommend's answer). ``{"none": True}``: nothing to work it out from. ``{"stale": True}``:
        the settings changed while it was being worked out, and the page asked again."""
        from ...core import battle_health as BH
        try:
            fight, key = self.ctx.loop.call(lambda: self._battle_fight(version))
            if fight is None:
                return {"none": True}
            with self._health_lock:
                if key in self._health_known:
                    return self._health_known[key] or {"none": True}
            got = BH.recommend(fight, stop=lambda: self._health_asked[version] != key)
            with self._health_lock:
                while len(self._health_known) >= HEALTH_KEPT:
                    self._health_known.pop(next(iter(self._health_known)))
                self._health_known[key] = got
            return got or {"none": True}
        except BH.Stopped:
            return {"stale": True}
        except Exception:                                   # noqa: BLE001 - settings half made: no number to show
            return {"none": True}

    @rpc
    def battle_shot(self, name, side):
        """Give a shot to player 1 (0), player 2 (1) or no one (-1)."""
        from ...plugins.stern import split_battle as SB
        project, cfg = self._battle_cfg()
        if cfg is None:
            return False
        SB.save(project, SB.move_shot(cfg, str(name), int(side)))
        return self._battle_done(project)

    @rpc
    def battle_preview(self, side, index, rival=0, place=0, screen="fight", version="normal"):
        """Round 10: the fight screen with this fighter against a rival, their sizes as the battle shows them, or
        (*screen* "select", round 11: "I need to preview the portrait") the fighter select screen with this fighter
        chosen, its portrait as framed - ``{"png": data URL}``, or ``{"error": why}``. *version* "tour" (round 28): the
        fighters as the tournament plays them."""
        import base64
        from ...plugins.stern import split_battle as SB
        from ...plugins.stern import battle_build as BB
        project, cfg = self._battle_cfg()
        if cfg is None:
            return {"error": "The battle is not offered for this card's game."}
        try:
            side, index = int(side), int(index)
            cfg["fighters"][side][index]
            cfg = dict(cfg, fighters=[[SB.fighter_of(f, version == "tour") for f in s] for s in cfg["fighters"]])
            if screen == "select":
                png = BB.select_preview(project, cfg, side, index)
            else:
                png = BB.preview(project, cfg, side, index, int(rival or 0), int(place or 0))
        except (IndexError, ValueError, TypeError):
            return {"error": "That fighter is gone."}
        except Exception as e:                              # noqa: BLE001 - a picture that does not draw
            return {"error": "The preview could not be drawn: %s" % e}
        return {"png": "data:image/png;base64," + base64.b64encode(png).decode("ascii")}

    @rpc
    def battle_font_preview(self):
        """Round 16 ("a preview of the fonts"): a sample line in each part's font, with the chosen outline -
        ``{"png": data URL}``, or ``{"error": why}``."""
        import base64
        from ...plugins.stern import battle_build as BB
        project, cfg = self._battle_cfg()
        if cfg is None:
            return {"error": "The battle is not offered for this card's game."}
        try:
            png = BB.font_preview(project, cfg)
        except Exception as e:                              # noqa: BLE001 - a font that does not draw
            return {"error": "The preview could not be drawn: %s" % e}
        return {"png": "data:image/png;base64," + base64.b64encode(png).decode("ascii")}

    @rpc
    def battle_tie_preview(self, key):
        """Round 26: the tiebreaker's text *key* (title, how, ready, attack) over its background, as the machine shows
        it - ``{"png": data URL}``, or ``{"error": why}``."""
        import base64
        from ...plugins.stern import battle_end as BE
        from ...plugins.stern import split_battle as SB
        project, cfg = self._battle_cfg()
        if cfg is None or key not in SB.TIE_TEXTS:
            return {"error": "The battle is not offered for this card's game."}
        try:
            png = BE.preview(project, cfg, key)
        except Exception as e:                              # noqa: BLE001 - a font or picture that does not draw
            return {"error": "The preview could not be drawn: %s" % e}
        return {"png": "data:image/png;base64," + base64.b64encode(png).decode("ascii")}

    @rpc
    def battle_sound(self, key):
        """Round 26: the countdown ("tick"), time-up ("timeup") or tiebreaker ("tieready", "tieattack") sound, as loud as it is
        set to play - ``{"wav": data URL}``,
        or ``{"error": why}``."""
        import base64
        from ...plugins.stern import battle_end as BE
        project, cfg = self._battle_cfg()
        if cfg is None or key not in [k for k, _c, _m in BE.SOUNDS]:
            return {"error": "The battle is not offered for this card's game."}
        try:
            wav = BE.louder(BE.sound_bytes(project, cfg, key), cfg[key]["boost"])
        except Exception as e:                              # noqa: BLE001 - a file that does not read
            return {"error": "The sound could not be played: %s" % e}
        return {"wav": "data:audio/wav;base64," + base64.b64encode(wav).decode("ascii")}

    @rpc
    def battle_reset(self):
        """Back to the game's preset and the default rounds (whether it is on stays)."""
        from ...plugins.stern import split_battle as SB
        from ...core import staged_changes
        project, cfg = self._battle_cfg()
        if cfg is None:
            return False
        data = staged_changes.load(project)
        data[SB.STAGED_KEY] = {"on": cfg["on"]}
        staged_changes.save(project, data)
        return self._battle_done(project, "back to the preset")

    @rpc
    def battle_export(self):
        """Save the battle settings, with the pictures, videos and music they use, to one file the owner names."""
        from ...plugins.stern import split_battle as SB
        project, cfg = self._battle_cfg()
        if cfg is None:
            return False
        stem = re.sub(r"[^A-Za-z0-9 _-]+", "", cfg["title"].title()).strip() or "Battle"
        dst = self.window.ask_save("battle_settings_file", "Save the battle settings to a file",
                                   initialfile=stem + SB.FILE_EXT,
                                   filetypes=[("Battle settings", "*" + SB.FILE_EXT)], defaultextension=SB.FILE_EXT)
        if not dst:
            return False
        try:
            n, gone = SB.export_file(project, cfg, dst)
        except OSError as e:
            return self._battle_done(project, "could not save: %s" % e) and False
        words = "saved to %s with %d file%s" % (os.path.basename(dst), n, "" if n == 1 else "s")
        if gone:
            words += " (%d file%s missing from the project: %s)" % (len(gone), "" if len(gone) == 1 else "s",
                                                                    ", ".join(gone))
        return self._battle_done(project, words)

    @rpc
    def battle_import(self):
        """Load battle settings saved from this or another project (they replace these; on or off stays)."""
        from ...plugins.stern import split_battle as SB
        project = self._project()
        game, port = self._battle_game(project)
        if not game:
            return False
        src = self.window.ask_open("battle_settings_file", "Load battle settings from a file",
                                   [("Battle settings", "*" + SB.FILE_EXT)])
        if not src:
            return False
        try:
            got = SB.import_file(project, game, port, src)
        except (SB.BattleError, OSError) as e:
            return self._battle_done(project, str(e)) and False
        words = "loaded %s with %d file%s" % (os.path.basename(src), got["files"], "" if got["files"] == 1 else "s")
        if got["shots_dropped"]:
            words += "; shots this game doesn't have were left out: " + ", ".join(got["shots_dropped"])
        if got["gone"]:
            words += "; files not in it were left unset: " + ", ".join(got["gone"])
        return self._battle_done(project, words)

    @rpc
    def battle_file(self, path, kind, clear=False):
        """Pick the owner's picture (kind "picture"), animation (kind "sprite": a picture, an animated picture or a
        video clip), intro video (kind "video"), music (kind "music"), a fighter's sound (kind "sound", round 16) or font
        (kind "font", PAD-2078 round 15: ``fonts.title``) for the setting at *path* (``fighters.0.2.picture``,
        ``fighters.1.0.sprite.hit``, ``locations.1.picture``, ``music.intro``); *clear* takes it off."""
        from ...plugins.stern import split_battle as SB
        project, cfg = self._battle_cfg()
        if cfg is None:
            return False
        if clear:
            SB.save(project, SB.set_path(cfg, path, ""))
            return self._battle_done(project)
        exts, what, label = {"picture": (SB.PICTURE_EXTS, "picture", "Pictures"),
                             "sprite": (SB.SPRITE_EXTS, "animation", "Pictures, animations and video"),
                             "video": (SB.VIDEO_EXTS, "video", "Videos"),
                             "font": (SB.FONT_EXTS, "font", "Fonts"),
                             "sound": (SB.MUSIC_EXTS, "sound", "Sounds")}.get(
            kind, (SB.MUSIC_EXTS, "music", "Sounds"))
        src = self.window.ask_open("battle_file", "Choose the %s" % what, [(label, " ".join("*" + e for e in exts))])
        if not src:
            return False
        try:
            kept = SB.store_file(project, src, path.replace(".", "_"))
            SB.save(project, SB.set_path(cfg, path, kept))
        except (SB.BattleError, OSError) as e:
            return self._battle_done(project, str(e)) and False
        return self._battle_done(project, "%s now uses %s" % (path, os.path.basename(src)))

    # ---- PAD-2177: the Encounters page (Pokemon on Spike 3)
    def _enc_card(self, project):
        """The project's card image when its game is Pokemon (LE or Pro), else ""."""
        if not project:
            return ""
        try:
            from ...plugins.stern import mode_project as MP
            from ...plugins.stern import pokemon_dex as PD
            c = MP.project_card(project)
            if c is None or getattr(c, "game_dir", "") not in PD.TITLES:
                return ""
            return getattr(c, "image", "") or ""
        except Exception:                                   # noqa: BLE001 - not offered then
            return ""

    def _encounters(self, project):
        """The page's state. The game's species list is read off the card once, on a worker thread."""
        card = self._enc_card(project)
        if not card:
            return {"offered": False}
        from ...plugins.stern import pokemon_dex as PD
        if not os.path.isfile(card):
            return {"offered": True, "error": "The card this project was extracted from is not on this PC, so the "
                                              "app cannot read the game's Pokemon. Point the project at its card "
                                              "on the Extract tab."}
        try:
            st = os.stat(card)
            key = (os.path.abspath(card), st.st_mtime_ns, st.st_size)
        except OSError as e:
            return {"offered": True, "error": str(e)}
        if key in PD._CARD_DEX:
            try:
                return PD.page_state(project, PD.card_dex(card, project))
            except Exception as e:                          # noqa: BLE001 - said on the page
                return {"offered": True, "error": str(e)}
        if getattr(self, "_enc_reading", None) != key:
            self._enc_reading = key

            def work():
                err = ""
                try:
                    PD.card_dex(card)
                except Exception as e:                      # noqa: BLE001 - said on the page
                    err = "The game's Pokemon could not be read from the card: %s" % e
                self.ctx.loop.post(lambda: self._enc_read_done(project, err))
            threading.Thread(target=work, daemon=True, name="pokemon-dex").start()
        return {"offered": True, "reading": True}

    def _enc_read_done(self, project, err):
        self._enc_reading = None
        self.set(encounters={"offered": True, "error": err} if err else self._encounters(project))

    def _enc(self):
        """(project, Dex) when the page is ready, else (project, None)."""
        from ...plugins.stern import pokemon_dex as PD
        project = self._project()
        card = self._enc_card(project)
        try:
            return project, (PD.card_dex(card, project) if card else None)
        except Exception:                                   # noqa: BLE001 - the page says why
            return project, None

    def _enc_done(self, project, words=""):
        if words:
            try:
                self.window.service("modes")._say("encounters: " + words)
            except Exception:                               # noqa: BLE001 - no log line then
                pass
        self.set(encounters=self._encounters(project), subs=self._subs(project))
        return True

    @rpc
    def enc_set_weight(self, biome, dex, weight):
        """Change how often one species turns up in one place (0: never)."""
        from ...plugins.stern import pokemon_dex as PD
        project, d = self._enc()
        if d is None:
            return False
        try:
            PD.set_weight(project, d, biome, dex, weight)
        except (PD.DexError, ValueError) as e:
            return self._enc_done(project, str(e)) and False
        return self._enc_done(project)

    @rpc
    def enc_import(self):
        """Load the four places' species and weights from a CSV or TSV file (they replace the ones here)."""
        from ...plugins.stern import pokemon_dex as PD
        project, d = self._enc()
        if d is None:
            return False
        src = self.window.ask_open("pokemon_pools_file", "Load encounters from a file",
                                   [("CSV or TSV", "*.csv *.tsv *.txt")])
        if not src:
            return False
        try:
            pools = PD.import_file(project, d, src)
        except (PD.DexError, OSError, UnicodeDecodeError) as e:
            return self._enc_done(project, "%s: %s" % (os.path.basename(src), e)) and False
        return self._enc_done(project, "loaded %s (%s)" % (
            os.path.basename(src), ", ".join("%s %d" % (PD.BIOMES[b], len(pools[b])) for b in PD.ORDER)))

    @rpc
    def enc_export(self, what="pools"):
        """Save the encounters ("pools") or the game's whole species list ("species") to a file the owner names."""
        from ...plugins.stern import pokemon_dex as PD
        project, d = self._enc()
        if d is None:
            return False
        species = what == "species"
        dst = self.window.ask_save("pokemon_pools_file",
                                   "Save the species list" if species else "Save the encounters",
                                   initialfile="pokemon_species.csv" if species else "pokemon_encounters.csv",
                                   filetypes=[("CSV", "*.csv"), ("TSV", "*.tsv")], defaultextension=".csv")
        if not dst:
            return False
        try:
            PD.export_species(d, dst) if species else PD.export_pools(project, d, dst)
        except OSError as e:
            return self._enc_done(project, "could not save: %s" % e) and False
        return self._enc_done(project, "saved to %s" % os.path.basename(dst))

    @rpc
    def enc_add(self, biome, who, weight=10):
        """Put one more Pokemon (number or name) in one place."""
        from ...plugins.stern import pokemon_dex as PD
        project, d = self._enc()
        if d is None:
            return False
        try:
            PD.add_row(project, d, biome, who, weight)
        except (PD.DexError, ValueError) as e:
            return self._enc_done(project, str(e)) and False
        return self._enc_done(project)

    @rpc
    def enc_remove(self, biome, dex):
        """Take one Pokemon out of one place."""
        from ...plugins.stern import pokemon_dex as PD
        project, d = self._enc()
        if d is None:
            return False
        try:
            PD.remove_row(project, d, biome, dex)
        except (PD.DexError, ValueError) as e:
            return self._enc_done(project, str(e)) and False
        return self._enc_done(project)

    @rpc
    def enc_reset(self):
        """Put the game's own encounters back."""
        from ...plugins.stern import pokemon_dex as PD
        project = self._project()
        if not self._enc_card(project):
            return False
        PD.save(project, None)
        return self._enc_done(project, "back to the game's own")

    # ---- Simon (2026-12-14): the Start menu page
    def _start_menu(self, project):
        """The Start menu page: the project's countdown and whether the service menu's MENU COUNTDOWN row is ticked."""
        if not project:
            return {}
        try:
            from ...plugins.stern import service_menu as SM
            from ...plugins.stern import start_menu as SMn
            got = SMn.load(project)
            return {"count": got["count"], "count_min": SMn.COUNT_MIN, "count_max": SMn.COUNT_MAX,
                    "count_step": SMn.COUNT_STEP, "game_count": SMn.GAME_COUNT,
                    "count_row": SMn.COUNT_KEY in SM.on_keys(project), "count_help": SMn.COUNT_HELP,
                    "count_known": SMn.countdown_known(project),
                    # Simon (2026-12-17): the custom start menus on or off for the card, and their service menu row
                    "menus": got["menus"], "menus_row": SMn.MENUS_KEY in SM.on_keys(project),
                    "menus_help": SMn.MENUS_HELP}
        except Exception:                                   # noqa: BLE001 - shown as the game's own
            return {}

    @rpc
    def set_start_menu(self, count):
        """The start menu's countdown: seconds, or None for the game's own."""
        modes = self._modes()
        project = modes.project() if modes is not None else ""
        if not project:
            return False
        from ...plugins.stern import start_menu as SMn
        try:
            SMn.save(project, None if count in (None, "") else int(count))
        except (ValueError, TypeError):
            return False
        self.publish()
        svc = self.window.service("svcmenu")
        if svc is not None and hasattr(svc, "publish"):
            try:
                svc.publish()                               # the row starts at this value
            except Exception:                               # noqa: BLE001 - it reads it when it is shown
                pass
        return True

    @rpc
    def set_start_menu_row(self, on, key=None):
        """MENU COUNTDOWN (or *key*, Simon 2026-12-17: CUSTOM START MENUS) on the card or not: the Service menu tab's
        own row switch."""
        from ...plugins.stern import start_menu as SMn
        key = key if key in SMn.ROW_KEYS else SMn.COUNT_KEY
        svc = self.window.service("svcmenu")
        ok = bool(svc is not None and svc.set_row(key, bool(on)))
        self.publish()
        return ok

    @rpc
    def set_start_menus(self, on):
        """Simon (2026-12-17: "This entire system should have an off facility. On by default"): the custom start menus
        on (PAD draws the start menu) or off (the game's own start menu as Stern made it) for the card."""
        modes = self._modes()
        project = modes.project() if modes is not None else ""
        if not project:
            return False
        from ...plugins.stern import start_menu as SMn
        SMn.save_menus(project, bool(on))
        self.publish()
        svc = self.window.service("svcmenu")
        if svc is not None and hasattr(svc, "publish"):
            try:
                svc.publish()
            except Exception:                               # noqa: BLE001 - it reads it when it is shown
                pass
        return True

    def _flipper(self, project):
        """The Flipper Techniques page (Simon, 2026-12-12): its switch, the technique's name, the clip (or the stand-in
        drawing) for the preview, and whether Practice Mode, which it rides, goes on the card."""
        if not project:
            return {}
        try:
            from ...plugins.stern import flipper_techniques as FT
            from ...plugins.stern import service_menu as SM
            st = FT.load(project)
            clip = FT.clip_path(project, st)
            problem = FT.clip_ok(clip) if clip else ""
            shown = clip if clip and not problem else self._stand_in(st["name"])
            return {"on": st["on"], "name": st["name"], "clip": os.path.basename(clip) if clip else "",
                    "problem": problem, "preview": shown, "stand_in": not clip or bool(problem),
                    "practice": FT_PRACTICE_KEY in SM.on_keys(project),
                    "minutes": [FT.entry_words(m) for m in FT.MINUTES], "name_max": 32}
        except Exception:                                   # noqa: BLE001 - shown as off
            return {}

    def _practice(self, project, challenges=None):
        """The Practice menu page (Simon, 2026-12-13): the layout (the project's, else the plain menu) for the map, the
        machine's limits, the game's modes and start menu for the mock-up, and whether Practice Mode and Flipper
        Techniques go on the card."""
        if not project:
            return {}
        try:
            from ...plugins.stern import practice_menu as PMn
            from ...plugins.stern import flipper_techniques as FT
            from ...plugins.stern import service_menu as SM
            tree = PMn.load(project)
            shown = PMn.shown_tree(project, challenges)   # Simon (2026-12-18): with the modes' own challenges
            opts = PMn.options(project)
            return {"folders": tree is not None, "kept": PMn.has_layout(project), "tree": shown, "example": tree is not None and PMn.is_example(project, tree),
                    "unused": PMn.load_unused(project),
                    "options": opts, "root": PMn.ROOT_NAME,
                    "problems": PMn.problems(shown, opts), "screen": PMn.screen(project, opts),
                    "holds": list(PMn.HOLDS), "hold_ms": list(PMn.HOLD_MS), "widths": list(PMn.WIDTHS),
                    "rows_range": [PMn.ROWS_MIN, PMn.rows_fit(opts["text"])], "texts": list(PMn.TEXTS),
                    "colors": [list(c) for c in PMn.COLORS],
                    "schemes": PMn.all_schemes(),       # PAD's, then the user's own (Simon, 2026-12-18)
                    "hold_none_why": PMn.why_not(opts, "hold", "none", shown),
                    "attract_hold": PMn.attract_hold(project, opts.get("hold_ms")),   # Simon (2026-12-20)
                    "step_why": PMn.why_not(opts, "style", "step"),
                    "modes": PMn.game_modes(project),
                    "minutes": [FT.entry_words(m) for m in FT.MINUTES], "flipper": bool(FT.load(project)["on"]),
                    "practice": FT_PRACTICE_KEY in SM.on_keys(project),
                    "limits": {"name": PMn.NAME_MAX, "path": PMn.PATH_MAX, "entries": PMn.ENTRIES_MAX,
                               "help": PMn.HELP_MAX}}
        except Exception:                                   # noqa: BLE001 - shown as the plain menu
            return {}

    @rpc
    def set_practice_layout(self, folders):
        """Simon's example layout on the card (True), or the plain menu (GAME MODES and FLIPPER TECHNIQUES)."""
        from ...plugins.stern import practice_menu as PMn
        project = self._project()
        if not project:
            return False
        if folders:
            PMn.save_example(project)
        else:
            PMn.save(project, None)
        self.publish()
        return True

    @rpc
    def set_practice_options(self, changes):
        """Simon (2026-12-13): the menu style (Step through / Step through with BACK / List), the List's top level, and
        (2026-12-14) the controls and the List's colours. A change that would leave no way back is refused."""
        from ...plugins.stern import practice_menu as PMn
        project = self._project()
        if not project or not isinstance(changes, dict):
            return False
        changes = {k: changes[k] for k in ("style", "top_style", "top", "hold", "hold_ms", "action", "colors", "width", "rows",
                                                "text", "words", "coop_names", "coop_own", "coop_hints", "own_order", "own_hide", "own_text", "step_text", "chal_hide", "style_order", "shape_order", "ours_pos", "pos",
                                                "dim", "see", "timer", "remind", "holdbar", "track", "bar_attract", "bar_menu")
                   if k in changes}
        if any(PMn.why_not(PMn.options(project), k, v, PMn.load(project)) for k, v in changes.items() if k in ("style", "top_style", "hold")):
            self.publish()
            return False
        PMn.save_options(project, **changes)
        self.publish()
        return True

    @rpc
    def set_practice_tree(self, tree, unused=None):
        """The layout as the map left it (folders, placeholders and the two folders PAD fills), and (Simon, 2026-12-14)
        its Not used list when given."""
        from ...plugins.stern import practice_menu as PMn
        project = self._project()
        if not project or not isinstance(tree, list):
            return False
        PMn.save(project, tree, unused if isinstance(unused, list) else None, from_map=True)
        self.publish()
        return True

    def _stand_in(self, name):
        """PAD's stand-in drawing as a GIF for the preview (the app's own folder), its path."""
        from ...plugins.stern import flipper_techniques as FT
        folder = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "pinball_decryptor")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "flipper_stand_in.gif")
        key = path + ".name"
        try:
            with open(key, encoding="utf-8") as f:
                same = f.read() == name and os.path.isfile(path)
        except OSError:
            same = False
        if not same:
            FT.stand_in_gif(path, name)
            with open(key, "w", encoding="utf-8") as f:
                f.write(name)
        return path

    @rpc
    def set_flipper(self, on):
        """Flipper Techniques on the card or not. On also ticks Practice Mode on the Service menu tab, which it needs."""
        from ...plugins.stern import flipper_techniques as FT
        project = self._project()
        if not project:
            return False
        FT.save(project, on=bool(on))
        if on:
            svc = self.window.service("svcmenu")
            if svc is not None and not self._flipper(project).get("practice"):
                try:
                    svc.set_row(FT_PRACTICE_KEY, True)
                except Exception:                           # noqa: BLE001 - the page says Practice Mode is off
                    pass
        self.publish()
        return True

    @rpc
    def set_flipper_name(self, name):
        """The technique's name, shown over the clip."""
        from ...plugins.stern import flipper_techniques as FT
        project = self._project()
        if project:
            FT.save(project, name=name)
        self.publish()
        return True

    @rpc
    def choose_flipper_clip(self):
        """Pick the clip (an animated GIF): it is copied into the project."""
        from .. import compat
        from ...plugins.stern import flipper_techniques as FT
        project = self._project()
        if not project:
            return False
        got = compat.filedialog.askopenfilename(title="Choose the technique's clip", filetypes=list(FT.CLIP_TYPES))
        if not got:
            return False
        try:
            FT.bring_clip(project, got)
        except Exception as e:                              # noqa: BLE001 - said on the page's log
            self.log("Flipper Techniques: %s" % e, "error")
            return False
        self.publish()
        return True

    @rpc
    def clear_flipper_clip(self):
        """Back to PAD's stand-in drawing."""
        from ...plugins.stern import flipper_techniques as FT
        project = self._project()
        if project:
            FT.save(project, clip="")
        self.publish()
        return True

    @rpc
    def open_sub(self, key):
        """Open one of the tab's own pages ("" the tab itself), from the left column or another tab's link."""
        self.set(sub=key if key in [k for k, _l, _i in SUBS] else "")
        try:
            self.window.select_tab(self.ns)                 # its on_show publishes: once is enough (PAD-2581)
        except Exception:                                   # noqa: BLE001 - no window (tests)
            self.publish()
        return True

    @rpc
    def set_online_row(self, on):
        """ONLINE CO-OP on the card or not: the Service menu tab's own row switch."""
        svc = self.window.service("svcmenu")
        ok = bool(svc is not None and svc.set_row("online_coop", bool(on)))
        self.publish()
        return ok

    def on_show(self):
        self.publish()

    def on_close(self):
        self.bot._bot_close()

    # PAD-1546: behind another tab nothing is read, on_show reads it (at start
    # this was 0.3 s of reading the project's port files before the tabs came up)
    def on_project(self, folder):
        if self.shown():
            self.publish()
        else:                                               # the left column's pages, for any tab
            modes = self._modes()
            with one_look():                                # which card it is: a few files, once
                self.set(subs=self._subs(modes.project() if modes is not None else ""))

    def on_manufacturer(self, mfr):
        if self.shown():
            self.publish()


TAB = PlayOptionsTab
