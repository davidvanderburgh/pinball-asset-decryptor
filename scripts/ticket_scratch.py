"""Ticket scratch on every disk: list it, and remove a done ticket's (PAD-1704).

David, 2026-11-29, after C: hit 3 GB free: "our tickets shuold NEVER be
filling up either."  A ticket's sessions leave scratch in four places -
C:\\tmp, %TEMP%, and /tmp + /var/tmp in each WSL distro (Ubuntu and
PAD-Runtime) - and every GB inside a distro grows its .vhdx on C: for good.

pad-triage's own sweep (padtriage/scratch.py) removed a done ticket's
scratch after a day, but it only knew ``PAD-<n>`` on C:\\tmp and
``pad<n>`` / ``PAD-<n>`` followed by the end or one of ``-_.`` in WSL and
%TEMP%, so ``pad1072`` / ``pad680`` / ``pad-1657`` on C:\\tmp and
``pad1585bofsim`` / ``pad1660rig-x`` in WSL were never removed (the
2026-11-29 audit: 13.5 GB, 1.4 GB, 11 GB...).  Since PAD-1720 that sweep
uses this script's rule (its own copy of ticket_of: keep the two alike) for
folders and files everywhere, and removes a CLOSED / REJECTED / SPAM
ticket's scratch an hour after it closes (RELEASED / AWAITING_USER: a day).
This script knows every form a ticket's number takes in a name, so it is
both a sweep of what is there now and the check that scratch is named for
its ticket:

    python scripts/ticket_scratch.py              list (nothing is removed)
    python scripts/ticket_scratch.py --apply      remove the done tickets' scratch
    python scripts/ticket_scratch.py --apply --ticket PAD-1686   just that one

A name carries ticket n when it starts ``PAD-<n>`` / ``pad<n>`` (then
anything but a digit: ``pad1677_card``, ``pad1585bofsim``) or ``pad-<n>`` /
``pad_<n>`` (then the end or one of ``-_.``: a random mkdtemp suffix after
``pad_`` must not read as a ticket).  Case does not matter.

Removed only when ALL hold: pad-triage answers and says the ticket is done
(RELEASED, AWAITING_USER, CLOSED, REJECTED, SPAM - its sweep's own rule);
no rig slot is held in the ticket's name; nothing has its cwd or an open
file under the folder; the place is C:\\tmp, %TEMP%, /tmp or /var/tmp (never
D:, never /mnt); the distro is already running (one is never started for
this).  Every removal is a line in C:\\tmp\\ticket_scratch_removed.tsv
(when, ticket, where, path, bytes).

Also listed, never removed here: scratch with NO ticket number (the rule is
C:\\tmp\\PAD-<n>\\ on Windows and /var/tmp/pad<n>_* in WSL, so each is a
rule broken), and the emulators' shared caches (/var/tmp/pad_ap, pad_spooky,
...), which the app's space keeper ages and caps (core/space_keeper.py).
"""
import argparse
import json
import ntpath
import os
import re
import shutil
import stat
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from pinball_decryptor.core import wsl_disk  # noqa: E402

DONE = ("RELEASED", "AWAITING_USER", "CLOSED", "REJECTED", "SPAM")
API = os.environ.get("PAD_TRIAGE_API", "http://127.0.0.1:8802")
DISTROS = ("Ubuntu", "PAD-Runtime")
LOG = r"C:\tmp\ticket_scratch_removed.tsv"

_NOSEP = re.compile(r"^pad(\d{2,})(?!\d)", re.I)
_SEP = re.compile(r"^pad[-_](\d{2,})(?:$|[-_.])", re.I)
#: the emulators' own roots in /var/tmp: shared, not a ticket's
SHARED = set(wsl_disk.RIG_MAKERS) | {wsl_disk.BOFMULTI_ROOT}


def ticket_of(name):
    """The ticket number a scratch name carries, or None."""
    m = _SEP.match(name) or _NOSEP.match(name)
    return int(m.group(1)) if m else None


def kind_of(name):
    """'ticket', 'shared' (an emulator's cache root) or 'unnumbered'."""
    if ticket_of(name) is not None:
        return "ticket"
    base = name.lower()
    if base in SHARED or any(base.startswith(s + "_") for s in SHARED):
        return "shared"
    return "unnumbered"


# ---------------------------------------------------------------------------
# Windows: C:\tmp and %TEMP%
# ---------------------------------------------------------------------------

def _size(path):
    if not os.path.isdir(path):
        try:
            return os.lstat(path).st_size
        except OSError:
            return 0
    total = 0
    for base, _dirs, files in os.walk(path, onerror=lambda e: None):
        for f in files:
            try:
                total += os.lstat(os.path.join(base, f)).st_size
            except OSError:
                pass
    return total


def windows_roots():
    out = [r"C:\tmp"]
    t = os.environ.get("TEMP") or os.environ.get("TMP")
    if t:
        out.append(t)
    return [r for r in out if ntpath.splitdrive(r)[0].upper() == "C:"]


def scan_windows():
    """[(where, path, bytes, held, name)] of every pad-named entry."""
    out = []
    for root in windows_roots():
        try:
            names = os.listdir(root)
        except OSError:
            continue
        for n in sorted(names):
            if not n.lower().startswith("pad"):
                continue
            # pad-triage's own markers: a resumed session is told from them
            if n.lower().endswith(".removed"):
                continue
            k = kind_of(n)
            # %TEMP% is full of the app's own pad_* folders: the space keeper's
            if k != "ticket" and root != r"C:\tmp":
                continue
            p = os.path.join(root, n)
            if os.path.islink(p):
                continue
            out.append((root, p, _size(p), False, n))
    return out


# ---------------------------------------------------------------------------
# WSL: /tmp and /var/tmp of each running distro
# ---------------------------------------------------------------------------

_SCAN = r"""
open=$(for q in /proc/[0-9]*; do readlink "$q/cwd" "$q"/fd/* 2>/dev/null; done | sort -u)
for p in /tmp/[pP][aA][dD]* /var/tmp/[pP][aA][dD]*; do
  [ -e "$p" ] && [ ! -L "$p" ] || continue
  h=0
  printf '%s\n' "$open" | grep -qxF "$p" && h=1
  printf '%s\n' "$open" | grep -qF "$p/" && h=1
  printf '%s\t%s\t%s\n' "$(( $(du -sxk "$p" 2>/dev/null | cut -f1) * 1024 ))" "$h" "$p"
done
# the Spooky multi-boot proof's installs left in a slot's settings before it
# tidied up after itself (PAD-1704): the stock game whole, per slot and title.
# Held while anything on that slot's settings runs, reads or is mounted.
for p in /var/tmp/pad_spooky/nv[0-9]*/*/game/pad /var/tmp/pad_spooky/nv[0-9]*/*/game/backup; do
  [ -d "$p" ] && [ ! -L "$p" ] || continue
  s=${p#/var/tmp/pad_spooky/}; s=${s%%/*}
  h=0
  printf '%s\n' "$open" | grep -qF "/var/tmp/pad_spooky/$s/" && h=1
  grep -qF "/var/tmp/pad_spooky/$s/" /proc/mounts && h=1
  cat /proc/[0-9]*/cmdline 2>/dev/null | tr '\0' ' ' | grep -qF "/var/tmp/pad_spooky/$s/" && h=1
  printf '%s\t%s\t%s\tproof\n' "$(( $(du -sxk "$p" 2>/dev/null | cut -f1) * 1024 ))" "$h" "$p"
done
true
"""
_RM = r"""
p=$1
case "$p" in /tmp/?*|/var/tmp/?*) ;; *) exit 0 ;; esac
for q in /proc/[0-9]*; do
  readlink "$q/cwd" "$q"/fd/* 2>/dev/null | grep -qF "$p/" && exit 0
done
rm -rf --one-file-system -- "$p" && [ ! -e "$p" ] && echo gone
true
"""
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _wsl(args, timeout=600):
    env = dict(os.environ, MSYS_NO_PATHCONV="1")
    r = subprocess.run(["wsl"] + args, capture_output=True, timeout=timeout,
                       creationflags=_NOWIN, env=env)
    return r.stdout.decode(errors="replace")


def running_distros():
    try:
        raw = subprocess.run(["wsl", "-l", "--running", "-q"],
                             capture_output=True, timeout=30,
                             creationflags=_NOWIN).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    text = raw.decode("utf-16-le", errors="replace") if b"\0" in raw \
        else raw.decode(errors="replace")
    up = {d.strip() for d in text.replace("\0", "").splitlines() if d.strip()}
    return [d for d in DISTROS if d in up]


def scan_wsl(distros):
    out = []
    for d in distros:
        try:
            text = _wsl(["-d", d, "-u", "root", "-e", "sh", "-c", _SCAN])
        except (OSError, subprocess.SubprocessError) as e:
            print("scan of %s failed: %s" % (d, e), file=sys.stderr)
            continue
        for line in text.splitlines():
            bits = line.rstrip("\r").split("\t")
            if len(bits) not in (3, 4) or not bits[0].lstrip("-").isdigit():
                continue
            p = bits[2]
            e = (d, p, int(bits[0]), bits[1] == "1", p.rsplit("/", 1)[-1])
            out.append(e + (bits[3],) if len(bits) == 4 else e)
    return out


def held_tickets(distros):
    """Tickets holding a rig slot now (riglock.sh list), as numbers."""
    rl = "/mnt/c" + HERE.replace("\\", "/")[2:].rsplit("/scripts", 1)[0] \
        + "/tools/spike2_emu/riglock.sh"
    held = set()
    for d in distros:
        try:
            text = _wsl(["-d", d, "-e", "bash", "-c",
                         "HOME=/home/david bash '%s' list 2>/dev/null" % rl],
                        timeout=60)
        except (OSError, subprocess.SubprocessError):
            continue
        for line in text.splitlines():
            m = re.match(r"^\s*\d+\s+PAD-(\d+)\b", line)
            if m:
                held.add(int(m.group(1)))
    return held


# ---------------------------------------------------------------------------
# The tickets' states, from pad-triage
# ---------------------------------------------------------------------------

def ticket_status(tid, cache):
    if tid not in cache:
        try:
            with urllib.request.urlopen("%s/api/ticket/%d" % (API, tid),
                                        timeout=10) as r:
                cache[tid] = (json.load(r).get("ticket") or {}).get("status")
        except Exception:                               # noqa: BLE001
            cache[tid] = None
    return cache[tid]


# ---------------------------------------------------------------------------

def plan(entries, statuses, held, only=None):
    """Each entry -> dict(where, path, size, held, name, kind, ticket,
    status, go, why)."""
    rows = []
    for e in entries:
        where, path, size, busy, name = e[:5]
        k = e[5] if len(e) > 5 else kind_of(name)
        tid = ticket_of(name) if k == "ticket" else None
        st = statuses.get(tid) if tid is not None else None
        go, why = False, ""
        if k == "proof":
            if busy:
                why = "something runs on that Spooky slot"
            elif only is not None:
                why = "not the ticket asked for"
            else:
                go, why = True, ("left by an older Spooky multi-boot proof "
                                 "(the stock game whole)")
        elif k != "ticket":
            why = "shared emulator cache (the space keeper's)" if k == "shared" \
                else "no ticket number in the name"
        elif st is None:
            why = "pad-triage does not know PAD-%d (or did not answer)" % tid
        elif st not in DONE:
            why = "PAD-%d is %s" % (tid, st)
        elif tid in held:
            why = "PAD-%d holds a rig slot" % tid
        elif busy:
            why = "a process works in it"
        elif only is not None and tid != only:
            why = "not the ticket asked for"
        else:
            go, why = True, "PAD-%d is %s" % (tid, st)
        rows.append(dict(where=where, path=path, size=size, held=busy,
                         name=name, kind=k, ticket=tid, status=st, go=go,
                         why=why))
    return rows


def remove(row):
    if row["where"] in DISTROS:
        return "gone" in _wsl(["-d", row["where"], "-u", "root", "-e", "sh",
                               "-c", _RM, "sh", row["path"]])
    p = row["path"]
    if os.path.splitdrive(p)[0].upper() != "C:":
        return False                                    # never D:
    if os.path.isdir(p):
        shutil.rmtree(p, onerror=lambda f, x, _e: (os.chmod(x, stat.S_IWRITE), f(x)))
    elif os.path.exists(p):
        os.remove(p)
    if os.path.exists(p):
        return False
    if row.get("ticket") and row["name"].upper() == "PAD-%d" % row["ticket"]:
        # the marker pad-triage's own sweep leaves: its scratch.note tells a
        # session that resumes the ticket the old files are gone
        mk = os.path.join(os.path.dirname(p), "PAD-%d.removed" % row["ticket"])
        try:
            with open(mk, "a", encoding="utf-8") as fh:
                fh.write("%s: removed %s, the ticket was done "
                         "(scripts/ticket_scratch.py); %s freed.\n"
                         % (time.strftime("%Y-%m-%d %H:%M:%S"), p,
                            _gb(row["size"])))
        except OSError:
            pass
    return True


def _gb(n):
    return "%.1f GB" % (n / 1e9) if n >= 1e8 else "%d MB" % (n // 1_000_000)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true",
                    help="remove the done tickets' scratch (default: list)")
    ap.add_argument("--ticket", default="", help="only this ticket (PAD-n)")
    ap.add_argument("--json", default="", help="also write the rows here")
    a = ap.parse_args(argv)
    only = int(re.sub(r"\D", "", a.ticket)) if a.ticket else None

    distros = running_distros()
    entries = scan_windows() + scan_wsl(distros)
    cache = {}
    for e in entries:
        t = ticket_of(e[4]) if len(e) == 5 else None
        if t is not None:
            ticket_status(t, cache)
    held = held_tickets(distros)
    rows = plan(entries, cache, held, only)
    rows.sort(key=lambda r: (not r["go"], r["kind"], -r["size"]))

    print("Distros scanned: %s" % (", ".join(distros) or "none running"))
    for title, pick in (("Removed by --apply: done tickets' scratch, old proof installs",
                         lambda r: r["go"]),
                        ("Ticket scratch that stays", lambda r: not r["go"]
                         and r["kind"] == "ticket"),
                        ("No ticket number in the name (breaks the rule)",
                         lambda r: r["kind"] == "unnumbered"),
                        ("Emulators' shared caches (the space keeper's)",
                         lambda r: r["kind"] == "shared")):
        sel = [r for r in rows if pick(r)]
        print("\n== %s: %d, %s" % (title, len(sel), _gb(sum(r["size"] for r in sel))))
        for r in sel:
            print("  %-11s %9s  %-48s %s" % (r["where"] if r["where"] in DISTROS
                                             else "Windows", _gb(r["size"]),
                                             r["path"], r["why"]))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(rows, fh, indent=1)

    if not a.apply:
        print("\nNothing removed (list only). --apply removes the first group.")
        return 0
    freed = 0
    new_log = not os.path.exists(LOG)
    with open(LOG, "a", encoding="utf-8") as log:
        if new_log:
            log.write("when\tticket\twhere\tpath\tbytes\n")
        for r in rows:
            if not r["go"]:
                continue
            ok = remove(r)
            print("%s %s (%s)" % ("removed" if ok else "KEPT (could not remove)",
                                  r["path"], _gb(r["size"])))
            if ok:
                freed += r["size"]
                log.write("%s\t%s\t%s\t%s\t%d\n" % (
                    time.strftime("%Y-%m-%d %H:%M:%S"),
                    "PAD-%d" % r["ticket"] if r["ticket"] else r["kind"],
                    r["where"], r["path"], r["size"]))
    print("freed %s; logged in %s" % (_gb(freed), LOG))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
