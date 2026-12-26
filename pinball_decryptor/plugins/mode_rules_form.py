"""The form rows for PAD-2493's rules (what ends a mode, the list to pick a mode from, the lit shots): the words every
maker's Modes tab shows for them. What the keys do is in tools/jjp_emu/MODES.md."""

LABELS = {"ends_on": "Ends on", "starts_on": "Its shot", "select_title": "Heading of the list",
          "light_shots": "Light the shots that score",
          "shot_lamp": "Lamps at a shot (one shot a line: switch, then its lamps)"}

DEFAULTS = {"ends_on": "drain", "starts_on": "shot", "select_title": "CHOOSE A MODE", "light_shots": ""}

#: the rows that are a list of choices: [(value, its words)]
CHOICES = {
    "ends_on": [("drain", "Its clock, or the ball draining"), ("clock", "Its clock only"),
                ("event ball_saved", "A ball saved"), ("event extra_ball", "An extra ball"),
                ("event multiball_end", "A multiball ending"), ("event valid_playfield", "The ball's first playfield hit")],
    "starts_on": [("shot", "Starts the mode"), ("select", "Opens a list to pick a mode from")],
}

HELP = {
    "ends_on": "Picks what ends the mode. With its clock only, the mode goes on into the same player's next ball until "
               "its time runs out. An event ends the mode when it happens, and so do its clock and the ball draining.",
    "starts_on": "Starts the mode, or opens a list on the screen of your modes that share this shot. The flippers move "
                 "through the list, and Start or the Action button picks. With no pick in 10 seconds, the highlighted "
                 "mode starts.",
    "select_title": "The heading at the top of the list. CHOOSE A MODE by default.",
    "light_shots": "Lights the lamp at every shot that scores, in this color and pattern, while the mode runs. The lamps "
                   "go back to the game when it ends. Off by default.",
    "shot_lamp": "Says which lamps sit at a shot, so a mode can light them. PAD knows most of them already. A line here "
                 "replaces PAD's own for that shot.",
}
#: Jetsons, Domino's and Rob Zombie: no lamp of theirs is known by its shot, and their lamps have one color
HELP_PINHECK = {
    "starts_on": "Starts the mode, or opens a list on the display of your modes that share this shot. The flippers move "
                 "through the list, and on Jetsons the launch button picks. With no pick in 10 seconds, the highlighted "
                 "mode starts. The flippers still flip while the list is up.",
    "light_shots": "Lights the lamps you name at every shot that scores, in this pattern, while the mode runs. A darker "
                   "color makes them dimmer. Off by default.",
    "shot_lamp": "Says which lamps sit at a shot, so a mode can light them. PAD doesn't know any in this game, so add a "
                 "line for each shot.",
}


def field(k, meta, pinheck=False):
    """*meta*, a form field as the page gets it, with this module's words and row for one of its keys."""
    if k not in LABELS:
        return meta
    out = dict(meta, label=LABELS[k], default=DEFAULTS.get(k, ""),
               help=(HELP_PINHECK.get(k) if pinheck else None) or HELP[k])
    if k in CHOICES:
        out.update(kind="choice", choices=[v for v, _w in CHOICES[k]], words=dict(CHOICES[k]))
    return out
