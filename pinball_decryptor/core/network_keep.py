"""Keep my network settings: a card image flashed as it is still gets the project's network options (PAD-1467).

David: "when a user flashes an sd card again outside of the network page, they'll lose their remote access and wifi
and score feed settings, right? is there a way for PAD to flash an image on the write page and maintain the network
settings?" ... "yes, do a 'keep my network settings' tick".

A build from the project carries the options; an image flashed as it is (a new code version, someone else's card)
does not.  With the tick, the flash first makes a copy of the image with the project's options on it - a build from
a project that holds nothing but them - writes that copy, and removes it.  The options are the ones that are files
on the card's system partition: remote access, the Wi-Fi start-up and adapter driver, and remote buttons.  The
score feed is part of PAD's mode runtime and needs a build of the project itself, so it is not one of them, and
the dialog says so.

PAD-2380: a Spike 3 card.  Its image is 62 GB, so no copy is made: :func:`flash_job` tries the options on the image's
system files in a scratch folder (nothing is changed), the image is flashed and checked, and then the same options go
onto the card (``network_apply.after_flash``), under the flash's one administrator prompt.

PAD-2852: "Only the boot menu" on a Spike 2 card goes the same way.  It replaces the system partition the options are
on, so without them a card that had them would lose them; and a copy of 16 GB for a 350 MB write would be slow.
"""
import json
import os

from . import card_extras, staged_changes

#: the project's ``extras`` records that are carried, and what each is called
CARRIED = (('ssh', 'remote access'), ('wifi', 'Wi-Fi start-up'), ('buttons', 'remote buttons'))
LABEL = 'Keep my network settings on this card'
NOTE = ('This image is written with %s from this project put on it first (a copy is made, written and removed; '
        'the image file itself is not changed). A score feed is not carried: it needs a build of the project.')

SPIKE3 = 'stern-spike3'
#: the options a platform's cards have no place for: the Wi-Fi start-up is Spike 2's alone (core/wifi_card.py)
NOT_ON = {SPIKE3: ('wifi',)}


def options(project, platform='stern-spike2'):
    """``{'ssh': {...}, 'wifi': {...}, 'buttons': {...}}``: the project's network options that are ON, as saved."""
    if not project or not os.path.isdir(project):
        return {}
    try:
        got = {'ssh': card_extras.load(project), 'wifi': card_extras.load_wifi(project),
               'buttons': card_extras.load_buttons(project)}
    except card_extras.ExtrasError:
        return {}
    left_out = NOT_ON.get(platform, ())
    return {key: rec for key, rec in got.items() if rec and rec.get('enabled') and key not in left_out}


def names(project, platform='stern-spike2'):
    """What would be kept, in words: ``['remote access', 'Wi-Fi start-up (5 GHz driver too)', ...]``."""
    on = options(project, platform)
    out = []
    for key, name in CARRIED:
        if key in on:
            out.append(name + (' (and the newer adapter driver for 5 GHz)' if key == 'wifi' and on[key].get('band5') else ''))
    return out


def said(project, platform='stern-spike2'):
    got = names(project, platform)
    return got[0] if len(got) == 1 else ', '.join(got[:-1]) + ' and ' + got[-1] if got else ''


def _wifi_for(image, wifi):
    """PAD-2852: the Wi-Fi record *wifi* as it goes on *image*.  An image that carries the newer adapter driver keeps
    it: with the 5 GHz tick off, the build would want Stern's own driver back, which no flash has at hand, and the
    flash was refused (found on a real multi-boot image, made with the tick on, flashed from another project)."""
    from . import wifi_card
    if wifi and wifi.get('enabled') and not wifi.get('band5'):
        state = wifi_card.inspect_image(image)          # never raises; the flash says what is wrong with it
        if state['band5_supported'] and not state['stern_module']:
            return dict(wifi, band5=True)
    return wifi


def stage_project(project, folder, image=None):
    """Write into the empty *folder* a project that holds nothing but *project*'s network options (as they go on
    *image*, when given); the names."""
    on = options(project)
    if not on:
        raise card_extras.ExtrasError('This project has no network settings to keep.')
    saved = staged_changes.load(project).get('extras') or {}
    extras = {key: saved[key] for key in on if key in saved}
    if image and 'wifi' in extras:
        extras['wifi'] = _wifi_for(image, extras['wifi'])
    with open(os.path.join(folder, '.staged_changes.json'), 'w', encoding='utf-8') as f:
        json.dump({'extras': extras}, f)
    return names(project)


def flash_job(project, image, cancel=None, progress=None, platform=SPIKE3):
    """PAD-2380: what the flash of the Spike 3 *image* puts on the card afterwards: ``{'ssh', 'buttons', 'key_file',
    'key_image_id'}``, or None when the project has nothing on or the image has it all already.  PAD-2852: for a
    menu-only write of a Spike 2 image, ``{'ssh', 'wifi', 'buttons'}``.  Everything is tried
    on a scratch copy of the image's system files first, so what cannot go on is refused (``ExtrasError``) before
    the card is touched.  It holds public keys and the path of the user's key file, no secret."""
    from . import network_apply, ssh_spike3
    on = options(project, platform)
    if not on:
        return None
    keys = ssh_spike3.key_for(image) if platform == SPIKE3 else None    # parity: dispatch, a Spike 2 card has no key
    ssh = on.get('ssh')
    if ssh:
        ssh = {'enabled': True,
               'public_keys': card_extras.validate_keys(card_extras.with_pad_key(ssh['public_keys']))}
    buttons = {'enabled': True} if 'buttons' in on else None
    wifi = _wifi_for(image, {'enabled': True, 'band5': bool(on['wifi'].get('band5'))}) if 'wifi' in on else None
    if network_apply.to_card(image, ssh=ssh, wifi=wifi, buttons=buttons, key_source=keys, check_only=True, cancel=cancel,
                             progress=progress) == 'already':
        return None
    if keys is None:
        return {'ssh': ssh, 'wifi': wifi, 'buttons': buttons}
    return {'ssh': ssh, 'buttons': buttons, 'key_file': keys.path, 'key_image_id': keys._image_id}


def staged_path(image):
    """Where the copy with the options on is made: beside the image (the same drive has the room it needs)."""
    folder, name = os.path.split(os.path.abspath(image))
    stem, ext = os.path.splitext(name)
    return os.path.join(folder, '.%s.pad-network%s' % (stem, ext or '.raw'))


def clean(path):
    """Remove the copy and everything a build left beside it."""
    folder, name = os.path.split(path)
    try:
        listing = os.listdir(folder)
    except OSError:
        return
    for entry in listing:
        if entry == name or entry.startswith(name + '.'):
            try:
                os.remove(os.path.join(folder, entry))
            except OSError:
                pass
