"""Expression Lights tab, the light by light patterns (PAD-2683): a game's own show, or a part of one, kept as frames the
owner can change one light at a time, and used again in any show. The files are :mod:`...plugins.stern.cab_rec`'s (kind
"pattern"); the editor is static/js/tabs/lights_frames.js.

A pattern the editor saves is always for THIS cabinet's lights, in their own order: the page works on the frames as the
preview shows them. A game's own show and a recording are never changed, only copied.
"""
import base64
import binascii
import json
import os
import re

from .base import rpc

#: PAD-2688: what another maker's page says to a call for the game's own show
NO_STOCK = "This game's own shows are part of its program, so they can't be opened here."
GONE = "It is not in this project any more."


def _no(why):
    return {"ok": False, "problem": why, "name": "", "show": -1}


class PatternCalls:
    # -- the list ------------------------------------------------------------------------------------------------------
    @staticmethod
    def _rec_ver(path):
        """Something that changes when the file does: the page fetches its frames again then."""
        try:
            st = os.stat(path)
            return "%x-%x" % (st.st_mtime_ns, st.st_size)
        except OSError:
            return ""

    def _rec_map(self, r, ver, lights):
        """The map of a recording onto the cabinet's lights, worked out once a file."""
        from ...plugins.stern import cab_rec as CR
        if getattr(self, "_rec_maps", (None, None))[0] is not lights:
            self._rec_maps = (lights, {})
        have = self._rec_maps[1]
        key = (r["file"], ver)
        if key not in have:
            have[key] = CR.source_map(r["places"], lights)
        return have[key]

    def _played_by(self, name):
        """How many of the project's shows play *name*."""
        from ...plugins.stern import cab_shows as CS
        return sum(1 for s in self._shows if name in CS.recs_of(s))

    def _rec_changed(self, name):
        """Pattern *name*'s file changed or went: the page again, and another maker's ``lights.show`` when a show there
        plays it, because it says which light plays which (PAD-2688)."""
        if self._maker() and self._played_by(name):
            from ...plugins import maker_lights as ML
            ML.save(self._project, self._maker_lights, self._shows)
        self._paint()

    def _bytes_of(self, r):
        with open(r["file"], "rb") as f:
            return f.read()

    def _keep_pattern(self, name, source, data):
        """*data* saved as a new pattern called *name*, or that with a number after it; its name."""
        from ...plugins.stern import cab_rec as CR
        name = CR.free_name(self._project, name or "Pattern")
        CR.save(self._project, name, source, self.get("lights") or [], data, CR.PATTERN)
        self.log("%s: pattern \"%s\" saved." % (self._page(), name), "info")
        return name

    def _refused(self):
        if not self._project or not self.get("lights"):
            return "Open a project of a game with expression lights first."
        return ""

    # -- making one ----------------------------------------------------------------------------------------------------
    @rpc
    def stock_pattern(self, req, which="original", start=0, end=None, name="", show=False):
        """The game's own show of song request *req* (set *which*), from *start* to *end* ms (None: its end), kept as a
        pattern that can be changed light by light. *show*: also add a show for the same song that plays it.
        ``{ok, problem, name, show}``, ``show`` the new show's index or -1."""
        from ...plugins.stern import cab_rec as CR
        from ...plugins.stern import cab_shows as CS
        from ...plugins.stern import cab_stock as ST
        if self._maker():  # parity: only Stern's cards hold their shows as frames; the others' games draw theirs in code
            return _no(NO_STOCK)
        why = self._refused()
        if why:
            return _no(why)
        req = CS._int(req, 0, 1 << 30, -1)
        got = next((x for x in self.get("stock") or [] if x["req"] == req), None)
        if got is None:
            return _no("This game has no show %s of its own." % req)
        if show and len(self._shows) >= self._max():
            return _no("There is room for %d shows and all are used. Delete one first." % self._max())
        meta = self.get("stock_meta") or {}
        which = which if which in got["files"] else next(iter(got["files"]))
        per, size = got["period"], meta["pixels"] * 3
        last = got["frames"] if end is None else min(got["frames"], -(-CS._int(end, 0, 1 << 30, 0) // per))
        first = CS._int(start, 0, 1 << 30, 0) // per
        if last <= first:
            return _no("That part has no lights in it.")
        song = self._song_of("" if got.get("slot") is None else str(got["slot"]))
        title = song["name"].split(" - ")[-1] if song else "Song %d" % req
        prof = self._title_of(self._project)
        try:
            with open(got["files"][which], "rb") as f:
                f.seek(first * size)
                raw = f.read((last - first) * size)
            lights = self.get("lights")
            data = CR.pack(per, len(lights), ST.bake(raw, meta["pixels"], meta.get("speakers"), lights))
            if len(data) > CR.BYTES_MAX:
                return _no("That is too long for one pattern. Take a shorter part.")
            made = self._keep_pattern(name or title, "%s: %s" % (prof.label if prof else "The game", title), data)
        except (OSError, ValueError, CR.RecError) as e:
            return _no("It could not be saved: %s" % e)
        i = -1
        if show:
            ms = max(CS.STEP_MS_MIN, min(CS.STEP_MS_MAX, per * (last - first)))
            st = {"fx": CS.REC, "ms": ms, "rec": made, "from": 0}
            have = {x["lane"] for x in lights}
            s = CS.norm_show({"name": made, "slot": got.get("slot"), "loop": False,
                              "blades": [st] if 0 in have else [], "speakers": [st] if 1 in have else []})
            s["name"] = CS.name_apart(s["name"], {x["name"] for x in self._shows})
            self._shows.append(s)
            i = len(self._shows) - 1
            self._save("show \"%s\" added from the game's own, light by light" % s["name"])
        else:
            self._paint()
        return {"ok": True, "problem": "", "name": made, "show": i}

    @rpc
    def cut_pattern(self, name, start, end, new=""):
        """The part of pattern or recording *name* from *start* to *end* ms, kept as a pattern called *new*."""
        from ...plugins.stern import cab_patterns as CP
        from ...plugins.stern import cab_rec as CR
        from ...plugins.stern import cab_shows as CS
        why = self._refused()
        r = None if why else CR.find(self._project, str(name))
        if r is None:
            return _no(why or GONE)
        try:
            per = r["period"]
            part = CR.cut(self._bytes_of(r), CS._int(start, 0, 1 << 30, 0) // per, -(-CS._int(end, 0, 1 << 30, 0) // per))
            lights = self.get("lights")
            data = CR.pack(per, len(lights), CP.fit(part, CR.source_map(r["places"], lights)))
            made = self._keep_pattern(new or "%s part" % r["name"], r["source"], data)
        except (OSError, ValueError, CR.RecError) as e:
            return _no("It could not be saved: %s" % e)
        self._paint()
        return {"ok": True, "problem": "", "name": made, "show": -1}

    @rpc
    def new_pattern(self, name="", ms=2000):
        """A new pattern with every light dark, *ms* long."""
        from ...plugins.stern import cab_rec as CR
        from ...plugins.stern import cab_shows as CS
        why = self._refused()
        if why:
            return _no(why)
        li = len(self.get("lights"))
        most = min(CS.STEP_MS_MAX // CR.PERIOD, (CR.BYTES_MAX - CR.HEAD) // (li * 3))
        n = max(1, min(most, CS._int(ms, 0, 1 << 30, 2000) // CR.PERIOD))
        try:
            made = self._keep_pattern(name, "", CR.pack(CR.PERIOD, li, [bytes(li * 3)] * n))
        except (OSError, CR.RecError) as e:
            return _no("It could not be saved: %s" % e)
        self._paint()
        return {"ok": True, "problem": "", "name": made, "show": -1}

    @rpc
    def save_pattern(self, name, frames, period=25, over=False, source=""):
        """The editor's frames (base64 of R, G, B for each of this cabinet's lights, frame after frame, *period* ms
        each). *over*: in the place of the pattern called *name*, so every show that plays it changes; else as a new
        one."""
        from ...plugins.stern import cab_rec as CR
        from ...plugins.stern import cab_shows as CS
        why = self._refused()
        if why:
            return _no(why)
        li = len(self.get("lights"))
        try:
            body = base64.b64decode(str(frames or ""), validate=True)
        except (ValueError, binascii.Error):
            return _no("The lights came through damaged. Try again.")
        if not body or len(body) % (li * 3):
            return _no("The lights came through damaged. Try again.")
        if len(body) + CR.HEAD > CR.BYTES_MAX:
            return _no("This pattern is too long to save. Take some time out of it.")
        per = CS._int(period, 5, 1000, CR.PERIOD)
        data = CR.MAGIC + CR.struct.pack("<III", per, len(body) // (li * 3), li) + body
        try:
            if over:
                r = CR.find(self._project, str(name))
                if r is None or r["kind"] != CR.PATTERN:
                    return _no(GONE)
                CR.save(self._project, r["name"], r["source"], self.get("lights"), data, CR.PATTERN)
                made = r["name"]
                self.log("%s: pattern \"%s\" changed." % (self._page(), made), "info")
            else:
                made = self._keep_pattern(str(name or ""), str(source or "")[:200], data)
        except (OSError, CR.RecError) as e:
            return _no("It could not be saved: %s" % e)
        self._rec_changed(made)
        return {"ok": True, "problem": "", "name": made, "show": -1}

    @rpc
    def rename_pattern(self, name, new):
        """Pattern or recording *name* called *new*, in the shows that play it too."""
        from ...plugins.stern import cab_rec as CR
        from ...plugins.stern import cab_shows as CS
        why = self._refused()
        if why:
            return _no(why)
        name, new = str(name), str(new or "").strip()
        try:
            CR.rename(self._project, name, new)
        except CR.RecError as e:
            return _no(str(e)[:1].upper() + str(e)[1:] + ".")
        except OSError as e:
            return _no("It could not be renamed: %s" % e)
        for s in self._shows:
            for lane in CS.lanes_of(s):
                for st in s[lane]:
                    if st["fx"] == CS.REC and st.get("rec") == name:
                        st["rec"] = new
        if new != name:
            self._save("pattern \"%s\" renamed \"%s\"" % (name, new))
        return {"ok": True, "problem": "", "name": new, "show": -1}

    # -- in a file -----------------------------------------------------------------------------------------------------
    @rpc
    def save_pattern_file(self, name):
        """Pattern or recording *name* on its own into a .json the user names, for another project. Its path, or None."""
        from ...plugins.stern import cab_file as CF
        from ...plugins.stern import cab_rec as CR
        from .. import compat
        r = None if self._refused() else CR.find(self._project, str(name))
        if r is None:
            return None
        title = "Save pattern"
        try:
            text = CF.dump([], self._game(), {r["name"]: (r["source"], r["places"], self._bytes_of(r), r["kind"])})
            path = self.window.ask_save("light_shows", title, initialfile="%s.json" % (
                re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", r["name"]).strip(" .") or "Pattern"),
                filetypes=CF.FILE_TYPES, defaultextension=".json")
            if not path:
                return None
            if not os.path.splitext(path)[1]:
                path += ".json"
            CF.write(path, text)
        except (ValueError, OSError) as e:
            compat.messagebox.showinfo(title, str(e))
            return None
        self.log("%s: \"%s\" saved to %s." % (self._page(), r["name"], path), "info")
        self.toast("Saved %s" % os.path.basename(path), "ok")
        return path

    def _patterns_in(self, got, bring, bad, src, title):
        """A file that holds only patterns, loaded: they join this project's (:meth:`.LightsTab.load_file`)."""
        from .. import compat
        names = [n for n in (bring(str(x)) for x in list(got["recordings"])[:64]) if n]
        for n in names:
            self.log("%s: \"%s\" loaded from %s." % (self._page(), n, src), "info")
        if bad:
            compat.messagebox.showinfo(title, "\n\n".join("\"%s\" is damaged, so it was left out." % x[:48] for x in bad[:8]))
        if names:
            self.toast("Loaded 1 pattern" if len(names) == 1 else "Loaded %d patterns" % len(names), "ok")
            self._paint()
        return -1

    # -- with an AI ----------------------------------------------------------------------------------------------------
    def _pattern_texts(self, show):
        """The patterns *show* plays that are short enough to write out for an AI."""
        from ...plugins.stern import cab_patterns as CP
        from ...plugins.stern import cab_rec as CR
        from ...plugins.stern import cab_shows as CS
        lights, out, room = self.get("lights") or [], {}, CP.WORDS_CHARS
        for name in CS.recs_of(show):
            r = CR.find(self._project, name)
            if r is None or r["kind"] != CR.PATTERN or r["period"] * r["frames"] > CP.MS_MAX:
                continue
            try:
                words = CP.to_words(r["period"], CP.fit(self._bytes_of(r), CR.source_map(r["places"], lights)), lights)
            except (OSError, TypeError):
                continue
            size = len(json.dumps(words)) if words else 0
            if words and size <= room:
                out[name] = words
                room -= size
        return out

    def _made_patterns(self, show, made):
        """An AI's own patterns (*made*, ``{name: bytes}``) kept in the project, and *show*'s steps by the names they got
        there: a name another pattern has gets a number, one that is the same is not kept twice."""
        from ...plugins.stern import cab_rec as CR
        from ...plugins.stern import cab_shows as CS
        lights = self.get("lights") or []
        places = [CR.place(p) for p in lights]
        names = {n: CR.bring(self._project, n, "", places, data, CR.PATTERN) for n, data in made.items()}
        for lane in CS.lanes_of(show):
            for st in show[lane]:
                if st["fx"] == CS.REC and st.get("rec") in names:
                    st["rec"] = names[st["rec"]]
