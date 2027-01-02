"""One press of a machine's button, and its screen live: what the Network tab and PAD in the tray's helper share
(PAD-1634, PAD-2292, PAD-2776). Both run on a worker and say what went wrong instead of raising it."""

import time

from . import machine_screen, remote_buttons, remote_send


def press(address, name, sure=False, machine=None):
    """``(what is in the way or '', kind, need)``. *machine*: a connection that is open already."""
    try:
        m = machine or remote_send.connect(address)
        try:
            res = remote_buttons.press(m, name, sure=sure)
        finally:
            if machine is None:
                m.close()
        if not res['ok']:
            # PAD-1634: not an error of the user's: what is in the way, and (need) the step that fits
            return res['reason'], '', res.get('need') or ''
    except remote_send.SendError as e:
        return str(e), 'err', ''
    except Exception as e:                              # noqa: BLE001 - said, never raised into the UI
        return 'The button could not be pressed: %s' % e, 'err', ''
    return '', '', ''


def watch(live, note=lambda text: None):
    """Read the screen of ``live['address']`` into *live* until ``live['stop']``: ``(text, kind, the last picture)``."""
    text, kind, last = 'Live view stopped.', 'ok', None
    m = view = None
    try:
        m = remote_send.connect(live['address'])
        live['machine'] = m          # a button pressed during the live view uses its connection
        view = machine_screen.LiveView(m)
        live['small'] = view.small
        how = ('plain connection' if view.plain else
               'encrypted connection' if view.small else 'encrypted connection, slower')
        stamps, said = [], 0.0
        for raw in view.frames():
            if live['stop'] or live.get('want'):
                try:
                    live['whole'] = view.full()
                except machine_screen.ScreenError:
                    live['whole'] = None        # the small one is kept
                with live['cond']:
                    live['want'] = False
                    live['cond'].notify_all()
            if live['stop']:
                break
            jpeg = machine_screen.encode(raw, view.geo, 'JPEG')
            rec = live.get('rec')
            if rec is not None and len(rec) < 1800 and time.monotonic() - live.get('rec_t', 0) < 300:
                rec.append((time.monotonic(), jpeg))
            with live['cond']:
                live['jpeg'], live['raw'], live['geo'] = jpeg, raw, view.geo
                live['seq'] += 1
                live['cond'].notify_all()
            last = raw
            now = time.monotonic()
            stamps = [t for t in stamps if now - t <= 4.0] + [now]
            if now - said > 2.0:
                said = now
                note('Live: %.1f frames a second (%s).' % (machine_screen.frame_rate(stamps, now), how))
        else:
            text = "Live view ended: the machine stopped sending its screen."
    except (machine_screen.ScreenError, remote_send.SendError) as e:
        text, kind = str(e), 'err'
    except Exception as e:                              # noqa: BLE001 - said, never raised into the UI
        text, kind = 'Live view stopped: %s' % e, 'err'
    finally:
        live['machine'] = None
        for thing in (view, m):
            try:
                if thing is not None:
                    thing.close()
            except Exception:                           # noqa: BLE001
                pass
        with live['cond']:
            live['why'] = '' if live['stop'] else text      # what a phone is told
            live['done'] = True
            live['cond'].notify_all()
    return text, kind, last


def playing(address):
    """Whether a game is on at *address*: True, False or None (nothing can say)."""
    try:
        from . import machine_care
        m = remote_send.connect(address, look=False)
        try:
            return machine_care.playing_now(m)
        finally:
            m.close()
    except Exception:                                   # noqa: BLE001 - not reachable: nothing can say
        return None
