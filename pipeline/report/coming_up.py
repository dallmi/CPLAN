"""The coming-up page: which leadership activities lie ahead, as a plain dict.

The page reads the report's own scope -- `build_scope` with the leadership
filter and a four-week window -- and never filters the exports a second time.
A second filter would be a second answer to "which activities are there",
which is the one question the workbook, the agent pack and this page must
answer alike. Nothing here writes markup; `coming_up_render` does that from
the dict this module returns.

The horizon is the focus week plus the three calendar weeks after it: the
current week Monday to Thursday, the next one from Friday, always whole from
its Monday (`week_frame` holds the rule). The page is rebuilt every morning by the
daily refresh, so the focus has to make sense on any day of the week.

Activities that share a communication pack form an event: one row per
communication moment. A pack is an event on this page when it has at least two
activities in the horizon and at least one of them involves GEB/GEB-1. Its
other activities -- a media release, a post, an intranet article, with no
executive recorded -- come along as *supporting* activities. They are shown
inside their event and nowhere else, and no figure counts them: every count on
the page still means GEB/GEB-1 activities, so the page and the agent pack keep
agreeing on how many there are.
"""

import re

from dataclasses import replace
from datetime import date, datetime
from zoneinfo import ZoneInfo

from pipeline.report import derive
from pipeline.report import packs as packs_module
from pipeline.report.config import (
    AUDIENCE_BAND_ORDER, EXECUTIVES_BOD, SHORT_NOTICE_DAYS, ReportConfig)
from pipeline.report.derive import split_people
from pipeline.report.packs import RESOLVED_COLUMN, RESOLVED_NAME_COLUMN
# The week rule lives in a stdlib-only module the agent's sandbox can run;
# re-exported here so every existing import keeps working.
from pipeline.report.week_frame import (  # noqa: F401
    FIRST_NEXT_WEEK_WEEKDAY, WEEKS, Horizon, Week, focus_window)

# A pack with more activities than this in the horizon is not drawn as one
# event. Packs have collapsed large parts of the portfolio into one bucket
# before; such a bucket would bury the page under a single row. The first
# real run reports every pack this catches, so the cap can be set from data.
MAX_EVENT_ACTIVITIES = 25
# A pack whose own dates span more than this is a series or a container (a
# year-long digest, one executive's standalone items), not a communication
# moment. Its activities stay single rows, tagged with the pack. A pack with no
# known span is still treated as a moment: without dates there is nothing to
# measure, and the page behaves as it did before the rule (2026-11-27). A pack
# with a start date and no end date is open-ended and so a series (2026-11-27).
SERIES_AFTER_DAYS = 56


def coming_up_config(horizon):
    """The report config for this page: the horizon, nothing else dropped.

    `executives="any"`, not "with": the pack siblings of a leadership activity
    name no executive, and the page shows them inside their event.
    `build_data` makes the leadership cut itself. No priority or objective
    exclusions: a leadership appearance matters whatever it is tagged with.
    Archived rows stay in, because archiving is a boundary of the source, not
    a judgement about the activity.
    """
    return replace(ReportConfig(), date_from=horizon.start, date_to=horizon.end,
                   executives="any", exclude_priorities=(),
                   exclude_objectives=(), audience_bands=None,
                   include_archived=True)


def _day(value):
    """A calendar date. Timestamps -- the pack list's carry a time zone -- are
    cut to their date, so spans count calendar days, not 24-hour periods that
    a clock change or a time of day would shorten."""
    if value is None or value != value:
        return None
    return value.date() if isinstance(value, datetime) else value


def _text(value):
    if value is None or value != value:
        return ""
    return str(value).strip()


# The clock the export's times are in: the ETL reads every start date as, or
# converts it to, Zurich time.
STORED_ZONE = "Europe/Zurich"


# The place a time zone is told by, where the zone's own name would puzzle a
# reader: planners choose Abu Dhabi's or India's time, not Dubai's or Kolkata's.
ZONE_PLACES = {
    "Asia/Dubai": "Abu Dhabi",
    "Asia/Kolkata": "India",
    "Asia/Ho_Chi_Minh": "Vietnam",
    "Pacific/Guadalcanal": "Solomon Islands",
}


def _zone_label(name):
    """"New York time" for a mapped time zone, "" where none was chosen.

    The word "time" is the point: a bare "New York" beside an activity reads
    as the place it is held. A source label the ETL could not map names no
    place, so it shows none.
    """
    name = _text(name)
    if "/" not in name:
        return ""
    place = ZONE_PLACES.get(name) or name.rsplit("/", 1)[-1].replace("_", " ")
    return f"{place} time"


def _start_time(value, zone_name, start, day):
    """The start time as entered, with the time zone chosen beside it:
    08:00 entered with Abu Dhabi's zone is "08:00 Abu Dhabi time".

    The hour is the one the planning form shows (the form is on the Zurich
    clock) and is never converted to the chosen zone. This takes the two
    fields at their word, as a planner filling them in reads them. A planner
    who converted to Zurich time first is therefore shown with the Zurich hour
    under their own zone; `dates.cmd` measures how often that happens.

    Empty where the row has no time to show. A stored 00:00 is a date entered
    without a time, not an activity at midnight. A row placed on a later day
    than it started (it began before the page does) shows none either: a time
    on that row would read as that day's start.
    """
    if not isinstance(value, datetime) or value != value or day != start:
        return ""
    zone = ZoneInfo(STORED_ZONE)
    stored = value.replace(tzinfo=zone) if value.tzinfo is None else value.astimezone(zone)
    if (stored.hour, stored.minute) == (0, 0):
        return ""
    return f"{stored:%H:%M} {_zone_label(zone_name)}".rstrip()


# Board first wherever levels are listed; "" (no list) last.
LEVEL_ORDER = ("BoD", "GEB", "GEB-1", "")


def _people(activity, levels_available):
    if levels_available:
        return ([{"name": n, "level": "BoD"} for n in split_people(activity.get("executives_bod"))]
                + [{"name": n, "level": "GEB"} for n in split_people(activity.get("executives_geb"))]
                + [{"name": n, "level": "GEB-1"}
                   for n in split_people(activity.get("executives_geb1"))])
    return [{"name": n, "level": ""} for n in split_people(activity.get("executives"))]


def executive_index(activities):
    """The executive filter's entries: every person named on a leadership
    activity, with their level and how many such activities name them.

    Ordered by level (board first), then by count, most first, then by name,
    so the people a reader most likely means are at the top of the list.
    """
    counts, levels = {}, {}
    for activity in activities:
        if activity.get("support"):
            continue
        for person in activity["people"]:
            counts[person["name"]] = counts.get(person["name"], 0) + 1
            levels.setdefault(person["name"], person["level"])
    return [{"name": name, "level": levels[name], "count": counts[name]}
            for name in sorted(counts, key=lambda n: (LEVEL_ORDER.index(levels[n]),
                                                      -counts[n], n.casefold()))]


def _priority_label(raw):
    raw = _text(raw)
    number = derive.priority_number(raw)
    if number is None:
        return raw
    _, _, rest = raw.partition(" - ")
    return rest.strip() or raw


def _week_of(day, horizon):
    for week in horizon.weeks:
        if week.first_day <= day <= week.last_day:
            return week.index
    return None


def _band_rank(band):
    return AUDIENCE_BAND_ORDER.index(band) if band in AUDIENCE_BAND_ORDER else -1


def _sort_key(activity):
    priority = activity["priority"]
    return (activity["day"], priority is None, priority or 0,
            activity["type"] != "External", -_band_rank(activity["band"]))


def _event_key(pack_key):
    return "e" + re.sub(r"[^A-Za-z0-9_-]", "_", pack_key)


def _pack_details(scope):
    """The pack list's own lead, team and brief, by comparable pack key."""
    frame = scope.packs
    if frame is None or "cpid" not in getattr(frame, "columns", []):
        return {}
    details = {}
    for _, pack in frame.iterrows():
        key = packs_module.key(pack.get("cpid"))
        if key:
            start, end = _day(pack.get("start_date")), _day(pack.get("end_date"))
            details[key] = {"span_days": (end - start).days if start and end else None,
                            # Open-ended: a start and no end. A pack with no dates
                            # at all is unknown, not open-ended -- a new pack whose
                            # dates are not filled in yet, or a date column the
                            # loader could not read, must not dissolve every event.
                            "end_missing": start is not None and end is None,
                            "title": _text(pack.get("pack_name")),
                            "lead": _text(pack.get("lead")),
                            "lead_team": _text(pack.get("lead_team")),
                            "description": _text(pack.get("short_description"))}
    return details


def build_data(scope, horizon, generated, export_date):
    """The page's data object: leadership activities and their events, placed once."""
    levels_available = scope.membership is not None

    # First pass: what lies in the horizon, and which pack each row belongs to.
    rows = []
    for _, row in scope.frame.iterrows():
        activity = row.to_dict()
        start = _day(activity.get("start_day"))
        end = _day(activity.get("end_day"))
        if end is None or end < start:
            end = start
        day = max(start, horizon.start)
        if day > horizon.end:
            continue
        rows.append((activity, start, end, day,
                     bool(activity.get("has_executives")),
                     packs_module.key(activity.get(RESOLVED_COLUMN))))

    members, leadership, names = {}, {}, {}
    for activity, _, _, _, has_exec, pack in rows:
        if not pack:
            continue
        members[pack] = members.get(pack, 0) + 1
        leadership[pack] = leadership.get(pack, False) or has_exec
        # The first non-empty name wins: one row with a blank pack name must
        # not hide the name another row of the same pack carries.
        name = (_text(activity.get(RESOLVED_NAME_COLUMN))
                or _text(activity.get("communication_pack")))
        if name and pack not in names:
            names[pack] = name
    details = _pack_details(scope)

    def title_of(pack):
        return (details.get(pack, {}).get("title") or names.get(pack) or pack)

    series = {p for p in members
              if p in details and (details[p]["end_missing"]
                                   or (details[p]["span_days"] or 0) > SERIES_AFTER_DAYS)}
    events = {p for p, n in members.items()
              if leadership[p] and p not in series and 2 <= n <= MAX_EVENT_ACTIVITIES}
    # Two pack ids can sanitise to the same key ("CP/1", "CP 1"); a suffix
    # keeps them apart rather than letting one event swallow the other.
    keys = {}
    for pack in sorted(events):
        key, n = _event_key(pack), 2
        while key in keys.values():
            key, n = f"{_event_key(pack)}_{n}", n + 1
        keys[pack] = key
    over_cap = sorted([title_of(p), n] for p, n in members.items()
                      if leadership[p] and p not in series and n > MAX_EVENT_ACTIVITIES)

    activities = []
    left_out = 0
    for activity, start, end, day, has_exec, pack in rows:
        if not has_exec and pack not in events:
            left_out += 1
            continue
        lead_time = activity.get("lead_time_days")
        lead_time = None if lead_time is None or lead_time != lead_time else int(lead_time)
        activities.append({
            "tracking_id": _text(activity.get("tracking_id")),
            "title": _text(activity.get("activity_name")),
            "description": _text(activity.get("activity_description")),
            "day": day.isoformat(),
            "start": start.isoformat(),
            "end": end.isoformat(),
            "since": start.isoformat() if start < horizon.start else "",
            "until": end.isoformat() if end > day else "",
            "time": _start_time(activity.get("start_date"), activity.get("time_zone"),
                                start, day),
            "week": _week_of(day, horizon),
            "people": _people(activity, levels_available),
            "type": _text(activity.get("source_type")).capitalize(),
            "channel": _text(activity.get("channel")),
            "priority": derive.priority_number(activity.get("priority")),
            "priority_label": _priority_label(activity.get("priority")),
            "band": _text(activity.get("audience_band")),
            "target_audience": _text(activity.get("target_audience")),
            "lead": _text(activity.get("lead")),
            "lead_team": _text(activity.get("lead_team")),
            "divisions": _text(activity.get("business_division")),
            "region": _text(activity.get("region_group")),
            "country": _text(activity.get("country")),
            "campaign": _text(activity.get("campaign")),
            # The pack list's title where there is one: what the row's tags and
            # the event rows call it, and what a reader searches for.
            "pack": title_of(pack) if pack else _text(activity.get("communication_pack")),
            "lead_time_days": lead_time,
            "short_notice": lead_time is not None and lead_time < SHORT_NOTICE_DAYS,
            "completeness": int(activity.get("completeness", 100)),
            "missing": list(activity.get("missing_fields") or ()),
            "pack_key": pack,
            # How many activities of this pack lie in the horizon: what the
            # drawer says when the pack is not drawn as an event.
            "pack_count": members.get(pack, 0),
            "support": not has_exec,
            "event": keys.get(pack, ""),
            "series": title_of(pack) if pack in series else "",
        })
    activities.sort(key=_sort_key)
    for index, activity in enumerate(activities):
        activity["key"] = f"a{index}"

    event_objects = {}
    for pack in sorted(events):
        mine = [a for a in activities if a["pack_key"] == pack]
        info = details.get(pack, {})
        event_objects[keys[pack]] = {
            "title": title_of(pack),
            "lead": info.get("lead", ""),
            "lead_team": info.get("lead_team", ""),
            "description": info.get("description", ""),
            "first_day": min(a["day"] for a in mine),
            "last_day": max(a["day"] for a in mine),
            "activity_keys": [a["key"] for a in mine],
        }
    leaders = [a for a in activities if not a["support"]]
    return {
        "generated": generated.strftime("%Y-%m-%dT%H:%M"),
        "export_date": export_date.isoformat(),
        "export_age_days": max(0, (generated.date() - export_date).days),
        "horizon": {"start": horizon.start.isoformat(),
                    "focus_end": horizon.focus_end.isoformat(),
                    "end": horizon.end.isoformat()},
        "weeks": [{"index": w.index, "iso_week": w.iso_week,
                   "first_day": w.first_day.isoformat(),
                   "last_day": w.last_day.isoformat(),
                   "focus": w.focus} for w in horizon.weeks],
        "levels_available": levels_available,
        # The levels this run can tell apart: BoD only where the list names a
        # board member, none at all without a list.
        "levels": ((["BoD"] if EXECUTIVES_BOD in scope.frame.columns else []) + ["GEB", "GEB-1"]
                   if levels_available else []),
        "executives": executive_index(activities),
        "hidden_excluded": int(scope.hidden_excluded or 0),
        "hidden_executives": int(scope.hidden_executives or 0),
        "activities": activities,
        "events": event_objects,
        "coverage": {"geb_total": len(leaders),
                     "geb_in_events": sum(1 for a in leaders if a["event"]),
                     "packs_over_cap": over_cap,
                     # Series that touch the leadership plan, with their span:
                     # what the refresh log names, so the 8-week rule can be
                     # checked against real packs.
                     "series": sorted(([title_of(p), details[p]["span_days"]]
                                       for p in series if leadership.get(p)),
                                      key=lambda s: (s[0], s[1] is not None, s[1] or 0)),
                     # Events drawn without a measurable span: the "no dates
                     # means moment" rule, made visible in the log.
                     "undated_events": sorted(title_of(p) for p in events
                                              if details.get(p, {}).get("span_days") is None),
                     "left_out": left_out},
    }


__all__ = ["Horizon", "LEVEL_ORDER", "MAX_EVENT_ACTIVITIES", "executive_index", "Week", "build_data", "coming_up_config",
           "focus_window", "WEEKS"]
