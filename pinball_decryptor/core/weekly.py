"""The weeks of a "challenge of the week" board (PAD-2604; docs/plans/mode_boards.md).

A week runs Monday to Sunday in local time and has a number: whole weeks since Monday 1969-12-29, so the numbers go up
by one every Monday with no year in them. A set of modes takes turns in its order, starting with its first mode in the
week the board began. ``mb_week_of`` and ``mb_turn`` in ``mode_board.h`` are the machine's copy of this;
``tests/test_pad2604_weekly.py`` holds the two together day by day."""
import datetime

_EPOCH = datetime.date(1970, 1, 1).toordinal()          # a Thursday


def week_of(day):
    """The number of the week *day* (a date) is in."""
    return (day.toordinal() - _EPOCH + 3) // 7


def week_at(seconds):
    """The number of the week it is, local time, at *seconds* (time.time's)."""
    return week_of(datetime.datetime.fromtimestamp(seconds).date())


def monday(week):
    """The date week number *week* begins."""
    return datetime.date.fromordinal(week * 7 - 3 + _EPOCH)


def turn(week, first, n):
    """Which of a set of *n* modes week *week* has, when the board began in week *first*."""
    return (week - first) % n
