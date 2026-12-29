"""What a Barrels of Fun machine has counted: its audits, as its service menu shows them (PAD-2628).

The Godot games keep them in ``user_audits.cfg`` of their user folder, names and all, in the menu's order; the reader is
:mod:`...core.audit_files`, shared with Spooky's Looney Tunes.
"""
from ...core import audit_files as A
from .games import GAME_DB

#: the program's user folder -> the game
_APPS = {"GDCraze": "labyrinth", "GDHarvest": "dune", "Winchester": "winchester"}
_FOLDER = r"app_userdata/([^/]+)"

HEADLINE = [("TOTAL GAMES/PLAYERS STARTED - SINCE DATA RESET", "Games played"), ("TOTAL GAMES STARTED", "Games played"),
            ("TOTAL COINS INSERTED", "Coins"),
            ("AVERAGE BALL TIME", "Average ball time"), ("AVERAGE GAME TIME", "Average game time")]


def _saves(raw):
    return {_APPS.get(app, app): got for app, got in A.godot_saves(raw, _FOLDER).items()}


def read_tar(raw, game=""):
    return {title: A.godot_figures(got) for title, got in _saves(raw).items()}


def tar_tables(raw, game=""):
    return {title: A.godot_table(got) for title, got in _saves(raw).items()}


def label(title):
    return GAME_DB.get(title, {}).get("display", "")


def report(figures, table=None):
    return A.report(figures, table or [], "games_started")
