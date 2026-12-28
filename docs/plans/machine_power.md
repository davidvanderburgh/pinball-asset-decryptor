# Power on and off (smart plug)

PAD-2601. My machines and the phone page switch a machine that is on a smart plug, by hand or by a schedule. Any maker, any
age: the plug does it, so a machine PAD has no card for can be added by name.

## Where it is
- `core/machine_power.py` talks to the plugs and keeps `power.json` beside settings.json (its own file, because it holds
  a token or a password and problem reports send the settings along).
- `core/power_schedule.py` turns the rules into times. Nothing else in it.
- `webui/power_host.py` holds the states, the one gate for every Off, and the timer. The shell service owns it.
- `webui/static/js/power.js` is the button, the small print, the by-name list and the window.
- The phone: `POST /p/power` in `core/phone_page.py`, `power` in `/p/state`.

## The plugs
| Kind | Read | Switch | Password |
|---|---|---|---|
| Home Assistant | `GET /api/states/<entity>` | `POST /api/services/<domain>/turn_on`, `turn_off` | bearer token |
| Shelly, Gen 2 and up | `GET /rpc/Switch.GetStatus?id=0` | `GET /rpc/Switch.Set?id=0&on=true` | Digest, SHA-256 |
| Shelly, Gen 1 | `GET /relay/0` | `GET /relay/0?turn=on` | Basic |
| Tasmota | `GET /cm?cmnd=Power` | `GET /cm?cmnd=Power On` | in the address, so never log one |

A switch counts only when the plug reads back the new state. Redirects are not followed: the token stays with the address the
owner typed. Room lights' webhook is no use here: it says 200 to anything and can't tell the state.

## When Off is refused
- PAD builds or writes a card, sends to a machine, or changes one over the network. A card or USB write can't be tied to one
  machine, so it holds back every Off. After a Send the machine has two minutes to start again.
- A game is being played: the score feed's posts say so (`ScoreBoard.playing`), else the game's trace over remote access
  (`machine_care.playing_now`). A trace nobody wrote since the machine started says nothing.
- Nothing can say: a press asks, the schedule goes ahead.

The busy flags are read last, on the UI loop, where every run starts; from then until the plug answers, Send won't start on
that machine.

## The schedule
Runs while PAD is open. An Off that has to wait is tried every minute until the game or the write is over, the next time comes
or the owner presses the button. A time PAD was closed for is kept up to 30 minutes late, then skipped with a line in the log.
A plug that does not answer is tried for 30 minutes.

## Tested with
Stand-in web servers (`tests/fake_plugs.py`) built from the makers' documentation. No real plug and no real Home Assistant yet.
