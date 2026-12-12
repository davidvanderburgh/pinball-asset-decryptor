# PAD-2074: Pokemon's Pikachu post, Meowth balloon, shaker and Action button in custom modes (Spike 3)

GitHub issue #86 (pillyliu): on Stern Pokemon LE 0.88 (Spike 3, shaker fitted) a custom mode should be able to
1. hold the ball on the Pikachu ramp post for an Action button challenge, then let it go on completion or timeout;
2. lower the Meowth balloon for a multiball jackpot and raise it again to open the centre shot for a Super Jackpot;
3. shake the cabinet on jackpots (harder on a Super Jackpot), honouring the operator's shaker setting;
and hand each back to the game on drain, tilt and the mode's end.

## What the programs have (0.88, LE and Pro alike)

Device table (s3port.device_records): PIKACHU UP POST coil 8:6, MEOWTH BALLOON MOTOR coil 8:7, SHAKER MOTOR 6:0;
switches MEOWTH UP 8:24, MEOWTH DOWN 8:25, MEOWTH HIT OPTO 8:23 (port switch 61, a shot already), RIGHT RAMP HOLD
(port switch 72, where the post stops the ball), ACTION BUTTON 6:2 (switch id LE 77, Pro 75). Classes
`cpikachu_up_post_device`, `MeowthMotor`, `MenuMoveMeowth` (the test page's move), adjustments
AD_PIKACHU_UP_POST_DISABLED, AD_MEOWTH_MOTOR_DISABLED, AD_SHAKER_MOTOR, the error "Shaker motor shake duration out
of range".

Before this ticket the Pokemon ports had none of it: coil_take / coil_give not placed, no held coils, no shaker
lines, no toys, and `cabinet_buttons.with_button_shots` offers no button shot on any 64-bit port (the runtime's
64-bit edge point already feeds btn_edge; buttons.cfg is already written on Spike 3 for the buttons as levels).

## Work

| part | port lines | runtime / app | proof |
|---|---|---|---|
| Pikachu post | held coil `pikachu_post` (`text held_coils`, `_drive`, object + take/give or the board-address route) | HELD_COILS_PROVEN `pokemon_*-0.88/spike3` | rig: `coil_hold pikachu_post` on the right ramp: one command on 8:6, let go at its time / the mode's end / a drain / a tilt |
| Meowth balloon | toy `meowth_balloon` (`text toys`, `_actions down up`, `site meowth_balloon_down/up`, object, class) | pm_toy for any running mode (not only the whole game), 64-bit class check; mode file `toy <name> <move> [start / end / mask]`; the form's toy rows; put back at the mode's end | rig: down on the mode's start, up on a shot; MEOWTH DOWN / UP closed; put back |
| shaker | shaker_lines.py on 64-bit programs | SHAKER_PROVEN | rig: `shake start/shot/end` -> `[coildrive]` on the cabinet board at the game's power, cut by the operator's setting |
| Action button | `with_button_shots` for proven 64-bit builds | BUTTON_SHOTS_PROVEN | rig: Action press counted once per press in a game, none in attract |

Scope: the newest builds, Pokemon LE 0.88 and Pro 0.88 (both have the post, the balloon and a shaker row).

## Findings

Rig proofs on 2026-12-12 (s3proof.sh PROOF=coil, hidden and muted, LE and Pro 0.88):

- Pikachu up post: the device table's group 8 index 6 is bus node 9 coil 6 (group N = node N+1), the game's device
  15 on LE and 12 on Pro. Driving node 8 hit device 8 instead. Held 3000 ms at 255 for 32 ms, then 56, and let go.
- Meowth balloon: the motor object refuses a move from anything but the game process that holds it (holder pid at
  +0x68), and our bus call runs outside any process (pid 0), so it answered 0. Moving it from a process of ours
  (proc_create) worked, but the game's move routine gives the motor straight back and the game drove it home 30 ms
  later. Now a process of ours takes the motor (take, 0x4e2ca0), makes each move with the game's own target call and
  keeps it until the mode ends, the ball drains or the game tilts; then the game's own release drives it back.
- Shaker: the a64 reader finds the game's shake and its Shaker Motor setting (adj 275 LE, 267 Pro); each shot hit
  shook once through the game's own medium shake.
- Buttons: each Action press counted as one hit and its release as another, none in attract; the button shots are
  now offered on Spike 3 builds that are proven.
