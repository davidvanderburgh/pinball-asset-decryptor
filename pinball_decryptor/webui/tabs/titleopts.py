"""Play options for the makers whose modes live in the title's mode folder: Jersey Jack, Spooky, Pinball Brothers,
Barrels of Fun, American Pinball, Dutch Pinball, Stern Spike 1, Chicago Gaming and Pedretti (PAD-2370, PAD-2450). Stern's own tab is playopts.py."""

import os

from .base import rpc
from ..caption_timer import CaptionTimerMixin
from ..title_tab import TitleTab

INTRO = "Ways to play that go on the machine with your custom modes. All are off until you tick them."


class TitleOptionsTab(CaptionTimerMixin, TitleTab):
    ns = "titleopts"
    key = "Play Options Title"
    label = "Play options"
    group = "Make"
    icon = "gear"

    def __init__(self, window):
        super().__init__(window)
        self.set(intro=INTRO, label="", options=[], error="", cap_looks=self._cap_looks(), cap_look={})
        self._cap_value = "on"

    # ---------------------------------------------------------------- PAD-2489: the words the captions show
    def project(self):
        """The open project when it is one of the picked title's, else ""."""
        from ...plugins import mode_access
        _maker, SM, label, _card = self.title()
        modes = self._modes()
        found = modes.project() if label and hasattr(modes, "project") else ""
        return mode_access.project_of(SM, label, found)

    def extra(self, maker, SM, label, cfg, engine):
        from ...core import captions
        if not captions.on(cfg):
            return {"words": {}}
        self._cap_value = str(cfg.get("captions") or "on")
        self.set(cap_look=self._cap_picked())
        project = self.project()
        if not project:
            return {"words": {"why": "Open this game's project: the words come from its callouts."}}
        why = captions.refusal(project)
        n = 0 if why else len(captions.rows(project))
        return {"words": {"why": why, "said": "%s callout%s with words." % (format(n, ","), "" if n == 1 else "s")}}

    def _cap_row(self, idx):
        from ...core import captions
        got = captions.rows(self.project()).get(idx)
        return dict(got, rel=idx) if got else None

    def _cap_picked(self):
        from ...plugins import title_store
        MJ = title_store.checker()
        return dict(MJ.parse_captions(self._cap_value)[1] or MJ.parse_captions("on")[1])

    def on_close(self):
        self.caption_close()
        super().on_close()

    @rpc
    def caption_words(self):
        """The callouts and their words, each with its file to listen to. A sound goes by its path in the project."""
        from ...core import captions
        project = self.project()
        out = []
        for r in captions.word_list(project) if project else ():
            path = os.path.join(project, *r["rel"].split("/"))
            out.append(dict(r, idx=r["rel"], path=path if os.path.isfile(path) else ""))
        return out

    @rpc
    def save_caption_words(self, rel, text):
        """Keep the words typed for one callout, or confirm the ones it has; ``True`` when they were saved."""
        from ...core import captions, history_log
        project = self.project()
        was = captions.rows(project).get(rel) if project else None
        if was is None:
            return False
        text = " ".join(str(text or "").split())
        try:
            ok = captions.save_words(project, rel, text)
        except (OSError, ValueError) as e:
            self.publish("The words could not be saved: %s" % e)
            return False
        said = history_log.diff_scalar("caption  %s" % rel, was["text"], text)
        history_log.record(project, [said] if said else [])
        self.publish()
        return ok

    @rpc
    def set_option(self, key, value=""):
        return self.put_option(key, value)

    @rpc
    def set_options(self, values):
        return self.put_options(values)

    @rpc
    def refresh(self):
        self.publish()
        return True


TAB = TitleOptionsTab
