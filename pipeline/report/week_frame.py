"""Which weeks the Week Ahead covers, and how its dates are written.

One rule for every surface that shows the coming weeks: the page
(`coming_up`, `coming_up_render`) and the agent's Week Ahead tool. The tool is
bundled into a knowledge file and runs in a sandbox that has nothing but the
standard library, so this module imports nothing else -- a test holds it to
that.

The horizon is the working week ahead plus three calendar weeks. Monday to
Thursday the focus is the rest of the current week, from today; Friday to
Sunday it is the next calendar week.
"""

from dataclasses import dataclass
from datetime import date, timedelta

WEEKS = 4
# Friday is the first day whose focus is the following week (Monday = 0).
FIRST_NEXT_WEEK_WEEKDAY = 4
# An export older than this many days is marked "(export N days old)".
STALE_EXPORT_DAYS = 3

WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


@dataclass(frozen=True)
class Week:
    index: int
    monday: date
    first_day: date
    last_day: date
    iso_week: int
    focus: bool
    partial: bool


@dataclass(frozen=True)
class Horizon:
    start: date
    focus_end: date
    end: date
    weeks: tuple


def focus_window(today):
    """The working week ahead and the three calendar weeks after it."""
    if today.weekday() >= FIRST_NEXT_WEEK_WEEKDAY:
        start = today + timedelta(days=7 - today.weekday())
    else:
        start = today
    first_monday = start - timedelta(days=start.weekday())
    weeks = []
    for index in range(WEEKS):
        monday = first_monday + timedelta(weeks=index)
        first_day = start if index == 0 else monday
        weeks.append(Week(
            index=index, monday=monday, first_day=first_day,
            last_day=monday + timedelta(days=6),
            iso_week=monday.isocalendar()[1],
            focus=index == 0, partial=first_day != monday))
    return Horizon(start=start, focus_end=weeks[0].last_day,
                   end=weeks[-1].last_day, weeks=tuple(weeks))


def day_month(day):
    return f"{day.day} {MONTHS[day.month - 1]}"


def weekday_day_month(day):
    return f"{WEEKDAYS[day.weekday()]} {day_month(day)}"
