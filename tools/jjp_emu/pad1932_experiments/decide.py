import sys, json
try:
    d = json.load(sys.stdin)
except Exception:
    print("WAIT parse")
    raise SystemExit
lock = d.get("lock") or {}
run = d.get("run")
who = lock.get("who") or ""
now = d.get("now", 0)
last = d.get("last_use", 0)
idle = d.get("idle_limit", 300)
lapsed = (now - last) >= idle
free = (who == "" or who == "PAD-1932") or (lapsed and not run)
print("FREE" if free else "WAIT who=%s state=%s run=%s lapsed=%s" % (
    who or "-", d.get("state"), bool(run), lapsed))
