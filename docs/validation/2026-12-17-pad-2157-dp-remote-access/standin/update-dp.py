"""PAD-2157 stand-in: The Big Lebowski's own USB update, its steps (game.modes.menu.menuitem_usbupdate_download,
the game's own code), run as dp from the running version's folder, as the game runs it.

    python3 update-dp.py <the update's zip>

The update (not encrypted) is unzipped into the game's temp folder; for a delta update the running version's
assets the update lacks are copied into the new version's; the new version's folder goes beside the others.  Then
the operator picks the new version in the version menu: it is written to ~/game/version.  An update of a version
already there: the operator deletes that version in the version menu first (the updater's rename would fail).
"""
import glob
import os
import shutil
import sys
import zipfile

game = os.path.expanduser('~/game')
os.chdir(os.path.join(game, open(os.path.join(game, 'version')).read().strip()))   # the game runs here
src = sys.argv[1]
TEMP = os.path.join(game, 'temp')
with zipfile.ZipFile(src) as z:
    tops = sorted({n.split('/')[0] for n in z.namelist() if '/' in n})
    version = tops[0]
    print('update: version %s, %d files' % (version, len(z.namelist())))
    shutil.rmtree(TEMP, ignore_errors=True)
    z.extractall(TEMP)
for m in zipfile.ZipFile(src).infolist():          # zipfile drops the modes; unzip keeps them
    mode = (m.external_attr >> 16) & 0o777
    if mode:
        os.chmod(os.path.join(TEMP, m.filename), mode)
new_dir = os.path.join(TEMP, version)
dest = os.path.join('..', version)
if os.path.isdir(dest):
    print('the operator deletes version %s in the version menu first' % version)
    shutil.rmtree(dest)
new_assets = os.path.join(new_dir, 'assets')
have = {p[len(new_dir) + 1:] for p in glob.glob(new_assets + '/**', recursive=True)}
copied = 0
for p in glob.glob('assets/**', recursive=True):
    if p not in have and os.path.isfile(p):
        os.makedirs(os.path.dirname(os.path.join(new_dir, p)), exist_ok=True)
        shutil.copy2(p, os.path.join(new_dir, p))
        copied += 1
print('delta: %d of the running version\'s assets copied in' % copied)
os.rename(new_dir, dest)
with open(os.path.join(game, 'version'), 'w') as fh:                   # the version menu: the new version picked
    fh.write(version)
print('installed; version picked: %s' % version)
