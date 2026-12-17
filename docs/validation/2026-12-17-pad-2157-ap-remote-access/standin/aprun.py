"""PAD-2157 American proof: runs a game launcher's lines before its first "if __name__ == '__main__':" (the game's
own imports, and PAD's start line when its update put one there), then logs the game's start and runs until stopped.
"""
import hashlib, os, re, sys, time
path = os.path.abspath(sys.argv[1])
src = open(path, 'rb').read().decode('utf-8', 'replace')
m = re.search(r"^if __name__ == '__main__':", src, re.M)
head = src[:m.start()] if m else src
sys.path.insert(0, os.path.dirname(path))
err = ''
try:
    exec(compile(head, path, 'exec'), {'__name__': '__main__', '__file__': path})
except Exception as e:                      # noqa: BLE001 - logged
    err = ' (its top lines failed: %s: %s)' % (type(e).__name__, e)
with open('/standin/game.log', 'a') as f:
    f.write('%s game started: pid %d %s in %s as %s, sha1 %s, PAD line %s%s\n' % (
        time.strftime('%H:%M:%S'), os.getpid(), os.path.basename(path), os.getcwd(),
        'root' if os.getuid() == 0 else os.getuid(), hashlib.sha1(src.encode('utf-8', 'replace')).hexdigest()[:12],
        'yes' if 'pad-install' in head else 'no', err))
while True:
    time.sleep(1)
