"""A Barrels of Fun machine's high score tables over remote access (PAD-2798): Labyrinth and Dune."""
from ...core import score_files
from ...core.godot_scores import GodotScores
from ...core.machine_care import BOF_USER

#: the folder each title (as its update is named) keeps its files in
FOLDERS = {"lab": "GDCraze", "dune": "GDHarvest"}


#: a game of a multi-boot card can have a score folder of its own, put over the shared one
WHERE = "cd %s/app_userdata 2>/dev/null && ls -di GD*" % BOF_USER


class Scores(GodotScores):
    def __init__(self, machine, title, say=None):
        if title not in FOLDERS:
            raise score_files.error("This app doesn't know this game's score tables.")
        super().__init__(machine, title, "cd %s/app_userdata/%s" % (BOF_USER, FOLDERS[title]))
