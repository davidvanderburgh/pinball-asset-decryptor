"""The question a user takes from the agent panel to the Discord questions channel (PAD-2632): what was asked, what was
open, what went wrong and what the agent tried. Built here, read and changed by the user, posted by the user.

English, like the channel. File paths, the account name and private links are left out.
"""

import re

from . import problem_report

#: what a Discord message holds is 2,000; the rest is room for the user's own words
MAX_POST = 1800


def _short(text, limit):
    text = re.sub(r"\n\s*\n", "\n", str(text or "").strip())
    if len(text) <= limit:
        return text
    cut = text[:limit - 1]
    return cut[:max(cut.rfind(" "), limit // 2)].rstrip() + "…"


def build(question, facts=(), error="", tried=(), answer="", paths=(), user=None):
    """The post. *facts* are ``(label, value)`` pairs, *tried* short lines, *paths* folders to leave out whole."""
    from ..mcp import without_secrets

    def clean(text, limit):
        text = problem_report.redact(str(text or ""), user=user, known=paths)
        # nobody is to be pinged by a pasted answer or file name
        return _short(re.sub(r"@(?=everyone|here|[&!]?\d)", "@\u200b", without_secrets(text)), limit)

    question, error = clean(question, 700), clean(error, 300)
    out = ["**Question:** " + question]
    known = [clean("%s: %s" % (k, v), 120) for k, v in facts if v]
    if known:
        out.append("**Set-up:** " + ", ".join(known))
    if error and error not in question:
        out.append("**Error:** " + error)
    tried = [clean(t, 100) for t in tried if t]
    if tried:
        out.append("**The AI agent tried:** " + ", ".join(tried[:6]))
    text = "\n".join(out)
    room = MAX_POST - len(text) - 40
    if answer and room > 80:
        text += "\n**The AI agent said:** " + clean(answer, min(room, 600))
    return text
