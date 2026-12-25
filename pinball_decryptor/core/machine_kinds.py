"""The shared half of a manufacturer joining My machines (PAD-2128).

Stern, JJP and BoF each wrote their own printer and release words
(PAD-783/787).  The makers that followed (Spooky, American Pinball, Dutch
Pinball, Chicago Gaming, Pinball Brothers, Pedretti) all ship a machine as
one file whose game the plugin already detects and whose build is spelled in
its name (or, for some, inside it), so they share this:

* :func:`printer` builds the :func:`.lineage.register_printer` function from
  the plugin's *identify(path)* -> ``(game key, version tuple)``;
* :func:`release` builds :func:`.machines.register_kind`'s *release(sidx)*;
* :func:`register` does both registrations, and the code source when the
  maker has a page the app can read.

A release key (lineage's ``sidx``) is ``<game>-<v1.v2...>``; a build that
can't be read is ``<game>-`` (listed, never compared).  *stock* maps the
print of the maker's own download to its release key: a file printed like
one is ``official`` (and gets its build even when its name carries none).
"""

import os
import re

from . import lineage

_INTS = re.compile(r"\d+")


def vtuple(text):
    """``"1.19"`` -> ``(1, 19)``; ``""`` -> ``()``."""
    return tuple(int(x) for x in _INTS.findall(text or ""))


def is_date(v):
    return bool(v) and v[0] >= 1900


def newer(newest, have):
    """True when the page's *newest* build is later than the machine's
    *have*.  Only like is compared with like: a dated build (2026.10.30) and
    a numbered one (1.21) are different series of one game (a base image
    and its code updates), and a build the card doesn't say is never
    "behind"."""
    newest, have = tuple(newest or ()), tuple(have or ())
    if not newest or not have or is_date(newest) != is_date(have):
        return False
    return newest > have


def sidx_of(key, version):
    return "%s-%s" % (key, ".".join(str(int(x)) for x in version or ()))


def parse_sidx(sidx):
    """``("tbl", (1, 15))`` for ``tbl-1.15``; ``("x", ())`` for ``x-``."""
    key, dash, ver = (sidx or "").strip().rpartition("-")
    if not dash or not key:
        return None
    if ver and not re.fullmatch(r"\d+(\.\d+)*", ver):
        return None
    return key, vtuple(ver)


def release(titles, words):
    """*release(sidx)* for :func:`.machines.register_kind`; *titles* maps a
    game key to its name."""
    def info(sidx):
        got = parse_sidx(sidx)
        if got is None:
            return None
        key, version = got
        return {"key": key, "version": list(version),
                "build": words(version) if version else "",
                "title": titles.get(key) or key.replace("_", " ").title(),
                "edition": ""}
    return info


def printer(mfr_key, tag, exts, identify, titles, words, stock=None):
    """The lineage printer for files ending in *exts* that *identify(path)*
    names (``(key, version)`` or ``None``).  A plugin that learned to read
    more names gives a third item: the version the file's print was made with
    before, so a print made then still matches (PAD-2449)."""
    exts = tuple(e.lower() for e in exts)
    stock = stock or {}
    rel = release(titles, words)

    def fn(path):
        if not str(path).lower().endswith(exts) or not os.path.isfile(path):
            return None
        got = identify(path)
        if not got or not got[0]:
            return None
        key, version = got[0], tuple(got[1] or ())
        sidx = sidx_of(key, version)
        seed = sidx_of(key, got[2]) if len(got) > 2 else sidx
        pr = lineage.file_print(path, tag, seed.encode())
        known = stock.get(pr)
        if known:
            sidx = known
        r = rel(sidx)
        label = " ".join(x for x in (r["title"], r["build"]) if x)
        return {"print": pr, "sidx": sidx,
                "label": label if known else "",
                "official": bool(known), "manufacturer": mfr_key}
    return fn


def register(mfr_key, maker, identify, titles, words, noun, file_types,
             what, tag, stock=None, page=None, parse=None, pages=None,
             page_words="", build_of=None):
    """Join My machines (and, with *page* and *parse*, the daily code
    check).  *build_of(key, file name)* gives the build of a file that was
    printed before its name could be read."""
    from . import code_watch, machines
    exts = sorted({p.lstrip("*").lower() for _l, pats in file_types
                   for p in pats.split()})
    lineage.register_printer(printer(mfr_key, tag, exts, identify, titles,
                                     words, stock))
    machines.register_kind(mfr_key, maker, release(titles, words), words,
                           noun, file_types, what)
    if build_of:
        def named(sidx, path):
            version = build_of(sidx[:-1], os.path.basename(path))
            return sidx_of(sidx[:-1], version)
        lineage.register_named(mfr_key, named)
    if page and parse:
        code_watch.register_source(mfr_key, page, parse, pages=pages,
                                   page_words=page_words)
