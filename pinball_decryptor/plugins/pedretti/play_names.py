"""Which project file a sound the game played is, for the Emulate tab's Sound and video log (PAD-2754).

Tales of the Arabian Nights keeps its recordings in one library, as Cactus Canyon does, and the project has each as
``sounds/<number>_<name>.wav``: the log has the number."""
from ..cgc import play_names


class Names(play_names.Names):
    NUMBERED = "sounds"
