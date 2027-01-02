"""An American Pinball machine's high score tables over remote access (PAD-2798)."""
import re

from ...core import score_files
from ...core.machine_care import AP_DIR
from ...core.machine_scores import names
from ...core.maker_machines import AP_CONFIG
from ...core.score_yaml import YamlScores
from .settings import _human

#: the folder in ``local_config`` a title reads instead when it is there
CLASSES = {"houdini": "houdiniGame", "oktoberfest": "OktoberfestGame", "hot_wheels": "HotWheelsGame",
           "legends_of_valhalla": "LegendsGame", "galactic_tank_force": "TankGame", "bbq": "BbqGame"}
#: which ``local_config`` the version that plays has
WHERE = AP_CONFIG + '; echo "$C"'

FILE, SETTINGS = "game_user_data.yaml", "game_user_settings.yaml"
_OWN = "game_default_data.yaml"
#: what a game calls a table where its key doesn't say it
_NAMES = {
    "efficientChamp": "Most Efficient Magician", "JailEscapeChamp": "Escape Champ", "HandcuffChamp": "Fastest Handcuff Escape",
    "waterTortureChamp": "Fastest Water Torture Escape", "MovieBingeChamp": "Binge Champ", "BBMBChamp": "Beer Barrel Champ",
    "RCMBChamp": "Roller Coaster Champ", "FastestRace": "Fastest Racer", "CarsCollected": "Car Collection Champ",
    "BestBallChamp": "Best Ball", "MultiballAirStrikeChamp": "Air Strike Champ",
    "MultiballMeltdownChamp": "Meltdown Champ", "MultiballCowaBongoChamp": "Cow-a-Bongo Champ",
    "MainMultiballChamp": "Pitmaster Multiball Champ", "SideDishMultiballChamp": "Side Dish Multiball Champ"}


def _longest(title, settings):
    """How many letters the machine takes, as its settings say."""
    if title == "legends_of_valhalla":
        m = re.search(r"['\"]?Max Initials Length['\"]?: *['\"]?(\d+)", settings)
        return min(max(int(m[1]), 3), 10) if m else 3
    if re.search(r"['\"]?Limit High Score to 3 Characters['\"]?: *(?:'On'|\"On\"|On\b|true)", settings):
        return 3
    return 10 if title == "houdini" else 8


class Scores(YamlScores):
    def __init__(self, machine, title, say=None):
        if title not in CLASSES:
            raise score_files.error("This app doesn't know this game's score tables.")
        folder = ('{ %s; D="$C/local_config"; [ ! -d "$D/%s" ] || D="$D/%s"; cd "$D"; }'
                  % (AP_CONFIG, CLASSES[title], CLASSES[title]))
        own = score_files.fetch(machine, '{ %s; cd "$G"; }' % AP_DIR, "config/%s */config/%s" % (_OWN, _OWN))
        self._title = title
        super().__init__(machine, title, folder, (FILE,), own[min(own, key=len)] if own else b"")
        most = _longest(title, score_files.fetch(machine, folder, SETTINGS).get(SETTINGS, b"").decode("utf-8", "replace"))
        dot = title in ("houdini", "legends_of_valhalla")
        self.names = names(most, "A-Z ." if dot else "A-Z ",
                           "Type 1 to %d letters. Spaces%s work too." % (most, " and dots" if dot else ""))

    def name_of(self, key):
        if key == "ClassicHighScores":
            return "High Scores"
        if self._title == "legends_of_valhalla":
            return _human(key) + " Champ"
        return _NAMES.get(key) or _human(re.sub(r"^Mission(?=.*Champ$)", "", key))
