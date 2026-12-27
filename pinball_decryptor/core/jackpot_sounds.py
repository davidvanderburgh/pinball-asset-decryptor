"""Which of a game's own sounds say that a jackpot was just scored (PAD-2529).

A game that keeps no count of its jackpots still has a sound for one, and the sound's name says so. Not every sound with
"jackpot" in its name is one, though: "the super jackpot is lit", "shoot the airlock for the jackpot" and a jackpot
round's music all play at other times. The build picks the names here and writes them into the machine's file
(``jackpot sound <name>``), so the machine only compares."""
import re

#: the most names a machine is given (room_lights' hosts keep a table of them)
MAX = 256
#: the longest name a machine compares
NAME_MAX = 95

_WORDS = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")
_JACKPOT = re.compile(r"jackpot")
#: said while a jackpot waits, grows or was missed, and the music under a round of them
_NOT_ONE = re.compile(
    r"\bre ?lit\b|\blit\b|lit$|relit|ready|enabled|qualified|\bheld\b|increas|upgrad|reset|timer|countdown|decision"
    r"|\bvalues?\b|\bworth|bigger|prompt|reveal|continu|keep serving|\bno jackpot|is doubled|\badded\b|jackpot spin"
    r"|\bshoot\b|\baim for\b|\bgo for\b|\bfor (\w+ )*(super ?)?jackpot|\bget (to )?(the|a|that)\b|\btake the\b"
    r"|\b(collect|light) (\w+ )*(super ?)?jackpot|jackpots collected|jackpot up\b"
    r"|^se bg\b|\bmu\b|\bmusic\b|\bbgm\b")


def words(name):
    """``VO_mom_JackpotIsLit2`` as ``vo mom jackpot is lit``."""
    return " ".join(w.lower() for w in _WORDS.findall(name) if not w.isdigit())


def is_jackpot(name):
    """Whether the sound called *name* plays as a jackpot is scored."""
    w = words(str(name or ""))
    return bool(_JACKPOT.search(w)) and not _NOT_ONE.search(w)


def pick(names):
    """The names among *names* that say a jackpot was scored, sorted, once each."""
    got = {str(n) for n in names or () if n and len(str(n)) <= NAME_MAX and "\n" not in str(n) and is_jackpot(n)}
    return sorted(got)[:MAX]


def lines(names):
    """The machine's lines for the names :func:`pick` gave."""
    return ["jackpot sound " + n for n in names]
