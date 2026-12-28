"""Search PAD's written help (PAD-2632): the guide pages (``docs/guide/*.md``, shipped with the app) and whatever
other sections the caller has (the tips of each tab).

No AI and no network. Three places use the one search, so that they agree: the Tips window's search box, Find anything
(Ctrl+K), and the ``pad_help`` tool an AI agent answers questions from.

A section is ``{"key", "kind" ("guide" | "tip"), "title", "place", "text"}``: *text* is its light markdown (a guide) or
plain words (a tip), *place* the page or the tab it is on.
"""

import functools
import math
import os
import re
import unicodedata

#: pages that explain nothing about using the app
NOT_HELP = {"parity.md"}

_HEAD = re.compile(r"^(#{1,6}) +(.*?)\s*#*\s*$")
_WORD = re.compile(r"[^\W_]+")
_STOP = set("a an and are as at be but by can cannot could did do does for from get gets got had has have how i if in into "
            "is it its me my no not of on or our should so some that the their them then there these they this to use "
            "want was we what when where which who why will with would you your pad app please help".split())
#: what people call things -> what the help calls them
_SAME = {"song": ("sound", "music"), "songs": ("sound", "music"), "audio": ("sound",), "photo": ("image", "picture"),
         "picture": ("image",), "image": ("picture",), "movie": ("video",), "film": ("video",), "clip": ("video",),
         "colour": ("color",), "colours": ("color",), "failed": ("problem", "error"), "fail": ("problem", "error"),
         "broken": ("problem",), "phone": ("remote",), "flash": ("write",), "burn": ("write",), "mods": ("mod",),
         "undo": ("revert", "restore"), "sdcard": ("card",)}


def fold(s):
    s = unicodedata.normalize("NFKD", str(s or ""))
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def stem(w):
    """*w* without the ending that makes it another form of the same word (extracting, extracted, extracts)."""
    for end in ("ing", "ed", "es", "s"):
        if w.endswith(end) and len(w) - len(end) >= 3 and not w.endswith("ss"):
            w = w[:-len(end)]
            break
    return w[:-1] if len(w) > 4 and w.endswith("e") else w


def terms(query):
    """The words of *query* that say what it is about, each as the set of stems that would answer it."""
    words = _WORD.findall(fold(query))
    keep = [w for w in words if w not in _STOP] or words
    out = []
    for w in keep:
        t = {stem(w)} | {stem(s) for s in _SAME.get(w, ()) + _SAME.get(stem(w), ())}
        if t not in out:
            out.append(t)
    return out


def anchor(words):
    """The anchor GitHub gives a heading."""
    return re.sub(r"[^\w\- ]", "", str(words).lower().strip()).replace(" ", "-")


def guide_dir():
    """The folder of the guide pages: beside the package in the repo and in every installed app."""
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(here, "docs", "guide")


def split_page(name, text):
    """The sections of one guide page, a heading each."""
    page, out, seen, fence = "", [], {}, False
    title, lines = "", []

    def close():
        body = "\n".join(lines).strip()
        if title and body:
            a = anchor(title)
            n = seen[a] = seen.get(a, -1) + 1
            a = "%s-%d" % (a, n) if n else a
            out.append({"key": "guide:%s#%s" % (name, a), "kind": "guide", "title": title, "place": page, "text": body})

    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)|</?(?:p|br|img|a|div|details|summary|kbd|sub|b)\b[^>]*>", "", text)
    for line in text.splitlines():
        if line.startswith("```"):
            fence = not fence
            continue
        h = None if fence else _HEAD.match(line)
        if h:
            close()
            title, lines = re.sub(r"[*`]", "", h.group(2)), []
            if not page:
                page = title
        elif not line.startswith("[←"):
            lines.append(line)
    close()
    return out


@functools.lru_cache(maxsize=4)
def _guide(folder):
    out = []
    try:
        names = sorted(n for n in os.listdir(folder) if n.endswith(".md") and n not in NOT_HELP)
    except OSError:
        return ()
    for name in names:
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as fh:
                out += split_page(name, fh.read())
        except (OSError, UnicodeDecodeError):
            continue
    return tuple(out)


def guide_sections(folder=None):
    return _guide(folder or guide_dir())


@functools.lru_cache(maxsize=6000)
def _index(title, place, text):
    def count(s):
        got = {}
        for w in _WORD.findall(fold(s)):
            w = stem(w)
            got[w] = got.get(w, 0) + 1
        return got
    body = count(text)
    return count(title), count(place), body, sum(body.values())


def _has(words, term, open_end):
    """How often *words* has *term*; the word still being typed also counts for the words it begins."""
    n = sum(words.get(t, 0) for t in term)
    if not n and open_end:
        n = 0.6 * sum(c for w, c in words.items() if any(len(t) >= 3 and w.startswith(t) for t in term))
    return n


def search(sections, query, limit=8):
    """The *limit* sections that answer *query* best, best first. A section that lacks most of what was asked about is
    left out, so an empty answer means the help does not cover it."""
    want = terms(query)
    if not want or not sections:
        return []
    typing = bool(re.search(r"\w$", str(query)))
    rows = [(s, _index(s["title"], s["place"], s["text"])) for s in sections]
    hits = []
    for s, (head, place, body, size) in rows:
        got = []
        for i, term in enumerate(want):
            open_end = typing and i == len(want) - 1
            h, p, b = (_has(x, term, open_end) for x in (head, place, body))
            got.append((h, p, b / (b + 1.2 * (0.4 + 0.6 * size / 150.0)) if b else 0))
        hits.append((s, got))
    n = float(len(rows))
    worth = []
    for i in range(len(want)):
        df = sum(1 for _s, got in hits if any(got[i]))
        worth.append(math.log(1 + (n - df + 0.5) / (df + 0.5)))
    whole = sum(worth)
    out = []
    for at, (s, got) in enumerate(hits):
        there = sum(w for w, g in zip(worth, got) if any(g))
        if there < 0.55 * whole:
            continue
        score = sum(w * (1.5 * min(g[0], 1) + 0.4 * min(g[1], 1) + g[2]) for w, g in zip(worth, got))
        out.append((-score * there / whole, at, s))
    out.sort(key=lambda x: x[:2])
    return [s for _n, _at, s in out[:limit]]


def snippet(text, query, limit=170):
    """The one line of *text* that answers *query* best, without its marks, for a list of results."""
    want, best = terms(query), (-1, "")
    for part in re.split(r"\n\s*\n|\n(?=\||[-*] |\d+\. |#)", str(text or "")):
        if re.match(r"^\s*(#|\|[\s:|-]+$)", part):
            continue
        line = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", part)
        line = re.sub(r"^\s*(?:[-*>]|\d+\.) ", "", line.strip().strip("|").replace(" | ", ": "))
        line = re.sub(r"\s+", " ", re.sub(r"[*`]", "", line)).strip()
        if len(line) < 12:
            continue
        words = _index("", "", line)[2]
        n = sum(1 for t in want if _has(words, t, False))
        if n > best[0]:
            best = (n, line)
    line = best[1]
    if len(line) <= limit:
        return line
    return line[:limit].rsplit(" ", 1)[0].rstrip(",.;: ") + "…"


def excerpt(text, query, limit=1800):
    """*text*, or when it is longer than *limit* the parts of it that answer *query*, in their own order."""
    text = str(text or "").strip()
    if len(text) <= limit:
        return text
    want = terms(query)
    parts = [p for p in re.split(r"\n\s*\n|\n(?=\||[-*] |\d+\. )", text) if p.strip()]

    def score(p):
        words = _index("", "", p)[2]
        return sum(1 for t in want if _has(words, t, False))
    keep, used = set(), 0
    for i in sorted(range(len(parts)), key=lambda i: (-score(parts[i]), i)):
        if used + len(parts[i]) + 1 > limit:
            continue
        keep.add(i)
        used += len(parts[i]) + 1
    if not keep:
        return text[:limit].rstrip() + "…"
    out, last = [], -1
    for i in sorted(keep):
        if i != last + 1:
            out.append("…")
        out.append(parts[i])
        last = i
    return "\n".join(out + (["…"] if last != len(parts) - 1 else []))
