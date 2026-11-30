"""The agent's Week Ahead tool: the page's rows, filtered, as a chat table or the page's workbook.

The CPLAN agent answers "what is leadership doing in the coming weeks" with
this module, shipped to its sandbox as a knowledge file. It reads the Week
Ahead CSV the agent pack carries (`week_ahead_data`), applies the page's
filters plus one per workbook column, and either prints a six-column Markdown
table for the chat or writes the page's own workbook.

Everything here mirrors the page's script in
`pipeline/dashboard/coming-up.template.html`: `passes` for the filters, the
filter sentence `apply` writes, `activityCells` / `eventCells` / `xlsxTitle`
for the workbook. The browser test downloads the page's workbook and this
module's for the same filters and compares them byte for byte.

Standard library only: in the sandbox nothing can be installed. The only
repository modules used are `week_frame` and `xlsx_writer`, which the bundle
carries along.
"""

import csv
import glob
import json
import os
from dataclasses import dataclass, field
from datetime import date, datetime

from pipeline.report import week_frame, xlsx_writer

SEARCH_DIRS = (".", "/mnt/data")
CSV_PATTERN = "*week-ahead.csv"
LEVELS = ("BoD", "GEB", "GEB-1")
TYPES = ("Internal", "External")
NO_MATCH = "No activities match the current filters"

# The page's workbook columns, widths and wrapping: `XLSX_COLUMNS` in
# coming-up.template.html. The parity test fails if the two drift apart.
XLSX_COLUMNS = [
    {"header": "Date", "width": 11}, {"header": "Day", "width": 5}, {"header": "Week", "width": 6},
    {"header": "Executives", "width": 22, "wrap": True}, {"header": "Level", "width": 7},
    {"header": "Activity", "width": 32, "wrap": True}, {"header": "Type", "width": 9},
    {"header": "Channel", "width": 16, "wrap": True}, {"header": "Priority", "width": 15, "wrap": True},
    {"header": "Reach", "width": 9}, {"header": "Lead team", "width": 20, "wrap": True},
    {"header": "Lead", "width": 15, "wrap": True}, {"header": "Event / series", "width": 22, "wrap": True},
    {"header": "Short notice", "width": 8}, {"header": "Data %", "width": 7},
    {"header": "Tracking ID", "width": 20}]

FILTERS = ("executive", "level", "type", "priority", "search", "activity", "channel",
           "reach_min", "lead_team", "lead", "event", "short_notice", "completeness_below",
           "day_from", "day_to", "iso_weeks", "tracking_id")


# ---------------------------------------------------------------------------
# The pack
# ---------------------------------------------------------------------------
@dataclass
class Pack:
    rows: list
    export_date: date
    generated: datetime
    levels_available: bool
    path: str = ""

    @property
    def horizon(self):
        """The horizon the page had on the day this pack was built."""
        return week_frame.focus_window(self.generated.date())

    @property
    def executives(self):
        return sorted({p["name"] for r in self.rows for p in r["people"]}, key=str.lower)

    @property
    def bands(self):
        ranks = {}
        for r in self.rows:
            if r["band"]:
                ranks[r["band"]] = r["band_rank"]
        return dict(sorted(ranks.items(), key=lambda kv: kv[1]))


def _int(text):
    return int(text) if str(text).strip() != "" else None


def load(path=None):
    """Read the Week Ahead CSV. Without a path, the one beside the tool."""
    if path is None:
        found = []
        for directory in SEARCH_DIRS:
            found = sorted(glob.glob(os.path.join(directory, CSV_PATTERN)))
            if found:
                break
        if not found:
            raise FileNotFoundError(
                f"No {CSV_PATTERN} in {' or '.join(SEARCH_DIRS)}: this agent's knowledge "
                "holds no Week Ahead data. Say so; do not build the table by hand.")
        path = found[0]
    with open(path, newline="", encoding="utf-8") as handle:
        raw = list(csv.DictReader(handle))
    if not raw:
        raise ValueError(f"{path} is empty")
    rows = []
    for r in raw:
        if not r["key"]:
            continue
        rows.append({
            "order": int(r["order"]), "week": int(r["week"]),
            "key": r["key"], "tracking_id": r["tracking_id"], "title": r["title"],
            "description": r["description"], "start": r["start"], "end": r["end"],
            "day": r["day"], "people": json.loads(r["people"] or "[]"),
            "type": r["type"], "channel": r["channel"], "priority": _int(r["priority"]),
            "priority_label": r["priority_label"], "band": r["band"],
            "band_rank": _int(r["band_rank"]) or 0,
            "lead": r["lead"], "lead_team": r["lead_team"], "divisions": r["divisions"],
            "region": r["region"], "campaign": r["campaign"], "pack": r["pack"],
            "short_notice": r["short_notice"] == "1", "completeness": _int(r["completeness"]),
            "support": r["support"] == "1", "series": r["series"],
            "event": r["event_key"], "event_title": r["event_title"],
            "event_lead": r["event_lead"], "event_lead_team": r["event_lead_team"],
        })
    first = raw[0]
    return Pack(rows=rows, export_date=date.fromisoformat(first["export_date"]),
                generated=datetime.fromisoformat(first["generated"]),
                levels_available=first["levels_available"] == "1", path=str(path))


# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------
def _contains(needle):
    needle = str(needle).lower()
    return lambda text: needle in (text or "").lower()


def _haystack(r):
    # `hay` in the page's script, field for field.
    parts = [r["title"], r["description"], r["channel"], r["lead"], r["lead_team"], r["type"],
             r["region"], r["tracking_id"], r["priority_label"], r["divisions"], r["campaign"],
             r["pack"], r["event_title"] if r["event"] else ""]
    parts += [f"{p['name']} {p['level']}" for p in r["people"]]
    return " ".join(parts).lower()


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return list(value)
    return [value]


def _resolve(pack, filters):
    """Validate the filters; returns (predicate, sentence)."""
    unknown = sorted(set(filters) - set(FILTERS))
    if unknown:
        raise TypeError(f"unknown filter(s) {', '.join(unknown)}; "
                        f"accepted: {', '.join(FILTERS)}")
    tests, parts, extra = [], [], []

    search = (filters.get("search") or "").strip()
    if search:
        tokens = search.lower().split()
        tests.append(lambda r: all(t in _haystack(r) for t in tokens))
        parts.append(f'search "{search}"')

    if filters.get("executive"):
        wanted = str(filters["executive"]).strip().lower()
        names = pack.executives
        match = [n for n in names if n.lower() == wanted]
        if not match:
            raise ValueError(f'No executive called "{filters["executive"]}" in this pack. '
                             f"Use one of: {'; '.join(names)}")
        name = match[0]
        tests.append(lambda r: any(p["name"] == name for p in r["people"]))
        parts.append(f"executive {name}")

    types = []
    for value in _as_list(filters.get("type")):
        hit = [t for t in TYPES if t.lower() == str(value).strip().lower()]
        if not hit:
            raise ValueError(f'Unknown type "{value}"; use {" or ".join(TYPES)}')
        types.append(hit[0])
    if types:
        tests.append(lambda r: r["type"] in types)
        parts.append(", ".join(types))

    priorities = []
    for value in _as_list(filters.get("priority")):
        text = str(value).strip().upper().lstrip("P")
        if text not in ("1", "2", "3", "4"):
            raise ValueError(f'Unknown priority "{value}"; use 1, 2, 3 or 4')
        priorities.append(int(text))
    if priorities:
        tests.append(lambda r: r["priority"] in priorities)
        parts.append(", ".join(f"P{p}" for p in priorities))

    levels = []
    for value in _as_list(filters.get("level")):
        if not pack.levels_available:
            raise ValueError("This pack was built without a member list, so GEB and GEB-1 "
                             "cannot be told apart; a level filter cannot be applied.")
        hit = [lv for lv in LEVELS if lv.lower() == str(value).strip().lower()]
        if not hit:
            raise ValueError(f'Unknown level "{value}"; use {", ".join(LEVELS)}')
        levels.append(hit[0])
    if levels:
        tests.append(lambda r: any(p["level"] in levels for p in r["people"]))
        parts.append(", ".join(levels))

    def text_filter(key, label, field_of):
        value = filters.get(key)
        if value:
            match = _contains(value)
            tests.append(lambda r: match(field_of(r)))
            extra.append(f'{label} "{value}"')

    text_filter("activity", "activity", lambda r: r["title"])
    text_filter("channel", "channel", lambda r: r["channel"])
    if filters.get("reach_min"):
        bands = pack.bands
        label = str(filters["reach_min"]).strip()
        if label not in bands:
            raise ValueError(f'Unknown reach band "{label}"; use one of: {"; ".join(bands)}')
        floor = bands[label]
        tests.append(lambda r: r["band_rank"] >= floor)
        extra.append(f"reach from {label}")
    text_filter("lead_team", "lead team", lambda r: r["lead_team"])
    text_filter("lead", "lead", lambda r: r["lead"])
    text_filter("event", "event", lambda r: f"{r['event_title']} {r['series']}")
    if filters.get("short_notice"):
        tests.append(lambda r: r["short_notice"])
        extra.append("short notice")
    if filters.get("completeness_below") is not None:
        limit = int(filters["completeness_below"])
        tests.append(lambda r: (r["completeness"] or 0) < limit)
        extra.append(f"data below {limit}%")
    day_from, day_to = filters.get("day_from"), filters.get("day_to")
    if day_from or day_to:
        low = date.fromisoformat(str(day_from)).isoformat() if day_from else "0000"
        high = date.fromisoformat(str(day_to)).isoformat() if day_to else "9999"
        tests.append(lambda r: low <= r["day"] <= high)
        extra.append(f"dates {day_from or 'start'} to {day_to or 'end'}")
    iso_weeks = [int(w) for w in _as_list(filters.get("iso_weeks"))]
    if iso_weeks:
        tests.append(lambda r: r["iso_week"] in iso_weeks)
        extra.append("ISO weeks " + ", ".join(str(w) for w in iso_weeks))
    text_filter("tracking_id", "tracking ID", lambda r: r["tracking_id"])

    parts += extra
    sentence = ("Filtered: " + "; ".join(parts) + ". Not every activity in the horizon is shown."
                if parts else "Unfiltered: every GEB/GEB-1 activity in the horizon.")
    return (lambda r: all(test(r) for test in tests)), sentence


# ---------------------------------------------------------------------------
# Selection: the page's rows for one question
# ---------------------------------------------------------------------------
@dataclass
class Selection:
    horizon: object
    weeks: list
    rows: list
    entries: list
    sentence: str
    missing_weeks: list
    activity_count: int
    event_count: int
    export_age: int
    pack: object = field(repr=False, default=None)


def _wdm(iso):
    return week_frame.weekday_day_month(date.fromisoformat(iso))


def _priority_text(a):
    return f"P{a['priority']} {a['priority_label']}" if a["priority"] else a["priority_label"] or ""


def _level_text(items):
    seen = {p["level"] for a in items for p in a["people"] if p["level"]}
    return " · ".join(lv for lv in LEVELS if lv in seen)


def _rank(a):
    return (a["priority"] or 9, 0 if a["type"] == "External" else 1, -a["band_rank"])


def _activity_cells(a, iso):
    if a["support"]:
        tag = "Supporting · " + a["event_title"]
    elif a["event"]:
        tag = a["event_title"]
    elif a["series"]:
        tag = "Series: " + a["series"]
    else:
        tag = ""
    day = date.fromisoformat(a["day"])
    return [{"date": a["day"], "dateOnly": True}, week_frame.WEEKDAYS[day.weekday()], iso,
            ", ".join(p["name"] for p in a["people"]), _level_text([a]), a["title"],
            a["type"], a["channel"], _priority_text(a), a["band"], a["lead_team"], a["lead"],
            tag, "Yes" if a["short_notice"] else "", a["completeness"], a["tracking_id"]]


def _event_facts(everyone):
    leaders = [a for a in everyone if not a["support"]]
    people, seen = [], set()
    for a in leaders:
        for p in a["people"]:
            if p["name"] not in seen:
                seen.add(p["name"])
                people.append(p)
    days = sorted(a["day"] for a in everyone)
    return {
        "leaders": leaders, "people": people, "days": days,
        "types": " + ".join(sorted({a["type"] for a in everyone})),
        "top": sorted(everyone, key=_rank)[0],
        "biggest": sorted(everyone, key=lambda a: -a["band_rank"])[0],
    }


def _event_cells(first, everyone, shown, iso):
    f = _event_facts(everyone)
    days = f["days"]
    span = _wdm(days[0]) if days[0] == days[-1] else f"{_wdm(days[0])} – {_wdm(days[-1])}"
    leaders = f["leaders"]
    note = (f"Event · {span} · {len(leaders)} GEB "
            f"{'activity' if len(leaders) == 1 else 'activities'}"
            + (f" + {len(everyone) - len(leaders)} supporting" if len(everyone) > len(leaders) else "")
            + (f" · filtered: {len(shown)} of {len(everyone)} shown" if len(shown) < len(everyone) else ""))
    day = date.fromisoformat(days[0])
    return [{"date": days[0], "dateOnly": True}, week_frame.WEEKDAYS[day.weekday()], iso,
            ", ".join(p["name"] for p in f["people"]), _level_text(leaders), first["event_title"],
            f["types"], "", _priority_text(f["top"]), f["biggest"]["band"],
            first["event_lead_team"], first["event_lead"], note, "", "", ""]


def _placed(pack, horizon):
    """The pack's rows on the question's horizon, as the page would place them."""
    same = horizon.start == pack.horizon.start
    weeks = horizon.weeks
    out = []
    for r in pack.rows:
        if r["end"] and r["end"] < horizon.start.isoformat():
            continue
        day = max(r["start"], horizon.start.isoformat())
        if day > horizon.end.isoformat():
            continue
        week = next(w for w in weeks if w.first_day.isoformat() <= day <= w.last_day.isoformat())
        out.append(dict(r, day=day, week=week.index, iso_week=week.iso_week))
    if not same:
        out.sort(key=lambda r: (r["week"], r["day"], r["order"]))
    return out


def select(pack=None, *, today=None, period="focus", **filters):
    """The rows one question asks for, in the page's order."""
    pack = pack if pack is not None else load()
    if period not in ("focus", "all"):
        raise ValueError('period is "focus" (the week ahead) or "all" (all four weeks)')
    horizon = week_frame.focus_window(today or date.today())
    passes, sentence = _resolve(pack, filters)
    last = pack.horizon.end
    wanted = [horizon.weeks[0]] if period == "focus" else list(horizon.weeks)
    weeks = [w for w in wanted if w.last_day <= last]
    missing = [w.iso_week for w in wanted if w.last_day > last]
    placed = _placed(pack, horizon)

    rows, entries = [], []
    activities = events = 0
    for week in weeks:
        mine = [r for r in placed if r["week"] == week.index]
        # An event shows in a week only where it has leadership that week.
        led = {r["event"] for r in mine if r["event"] and not r["support"]}
        week_entries, done = [], set()
        for r in mine:
            if r["event"] and r["event"] not in led:
                continue
            if not r["event"]:
                if passes(r):
                    rows.append({"cells": _activity_cells(r, week.iso_week)})
                    week_entries.append({"kind": "row", "activity": r})
                    activities += 0 if r["support"] else 1
                continue
            if r["event"] in done:
                continue
            done.add(r["event"])
            everyone = [x for x in mine if x["event"] == r["event"]]
            shown = [x for x in everyone if passes(x)]
            if not shown:
                continue
            rows.append({"cells": _event_cells(r, everyone, shown, week.iso_week), "bold": True})
            for x in shown:
                rows.append({"cells": _activity_cells(x, week.iso_week), "level": 1})
            week_entries.append({"kind": "event", "first": r, "everyone": everyone, "shown": shown})
            activities += sum(1 for x in shown if not x["support"])
            events += 1
        entries.append({"week": week, "items": week_entries})
    if not rows:
        rows = [{"cells": ["", "", "", "", "", NO_MATCH]}]
    age = max(0, ((today or date.today()) - pack.export_date).days)
    return Selection(horizon=horizon, weeks=weeks, rows=rows, entries=entries,
                     sentence=sentence, missing_weeks=missing, activity_count=activities,
                     event_count=events, export_age=age, pack=pack)


# ---------------------------------------------------------------------------
# The chat table
# ---------------------------------------------------------------------------
def _cell(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def _person(p, levels_available):
    return f"{p['name']} · {p['level']}" if levels_available and p["level"] else p["name"]


def _week_span(weeks):
    first, last = weeks[0].iso_week, weeks[-1].iso_week
    return f"Week {first}" if first == last else f"Weeks {first}–{last}"


def _dates(weeks):
    return (f"{week_frame.weekday_day_month(weeks[0].first_day)} – "
            f"{week_frame.weekday_day_month(weeks[-1].last_day)}")


def _asof(sel):
    pack = sel.pack
    note = (f" (export {sel.export_age} days old)"
            if sel.export_age > week_frame.STALE_EXPORT_DAYS else "")
    return f"{week_frame.weekday_day_month(pack.export_date)} {pack.export_date.year}{note}"


def _counts(sel):
    text = f"{sel.activity_count} {'activity' if sel.activity_count == 1 else 'activities'}"
    if sel.event_count:
        text += f", {sel.event_count} {'event' if sel.event_count == 1 else 'events'}"
    return text


def _missing_line(missing):
    if not missing:
        return ""
    if len(missing) == 1:
        return f"Week {missing[0]} is not in this pack."
    return f"Weeks {missing[0]}–{missing[-1]} are not in this pack."


def table(pack=None, *, today=None, period="focus", **filters):
    """The chat answer: header, filter sentence, data line and the table(s)."""
    sel = select(pack, today=today, period=period, **filters)
    levels = sel.pack.levels_available
    lines = []
    if sel.weeks:
        lines.append(f"**Week Ahead · {_week_span(sel.weeks)} · {_dates(sel.weeks)}**")
    else:
        lines.append("**Week Ahead**")
    lines.append(sel.sentence)
    lines.append(f"Data as of {_asof(sel)} · {_counts(sel)}")
    missing = _missing_line(sel.missing_weeks)
    if missing:
        lines.append(missing)

    for block in sel.entries:
        week = block["week"]
        lines.append("")
        if len(sel.weeks) > 1:
            lines.append(f"**Week {week.iso_week} · {_dates([week])}**")
            lines.append("")
        if not block["items"]:
            lines.append(NO_MATCH + ".")
            continue
        lines.append("| Day | Executive | Activity | Type | Priority | Reach |")
        lines.append("|---|---|---|---|---|---|")
        for item in block["items"]:
            if item["kind"] == "row":
                a = item["activity"]
                who = ", ".join(_person(p, levels) for p in a["people"])
                cells = [_wdm(a["day"]), who, a["title"], a["type"], _priority_text(a), a["band"]]
            else:
                f = _event_facts(item["everyone"])
                total = len(f["leaders"])
                shown = sum(1 for x in item["shown"] if not x["support"])
                noun = "activity" if total == 1 else "activities"
                support_shown = len(item["shown"]) - shown
                if shown == total:
                    count = f"{total} {noun}"
                elif shown == 0:
                    # Only supporting activities matched: say what did, not
                    # "0 of 1 shown" beside a row that plainly matched.
                    count = (f"{support_shown} supporting "
                             f"{'activity matches' if support_shown == 1 else 'activities match'}")
                else:
                    count = f"{shown} of {total} {noun} shown"
                # Board first, as the page's event row lists them.
                ranked = sorted(f["people"], key=lambda p: (LEVELS + ("",)).index(p["level"])
                                if p["level"] in LEVELS else len(LEVELS))
                who = ", ".join(_person(p, levels) for p in ranked)
                cells = [_wdm(f["days"][0]), who,
                         f"**{item['first']['event_title']}** (event, {count})",
                         f["types"], _priority_text(f["top"]), f["biggest"]["band"]]
            lines.append("| " + " | ".join(_cell(c) for c in cells) + " |")
    if sel.weeks:
        lines.append("")
        lines.append('Ask for "this as Excel" to get the full file with all 16 columns.')
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# The workbook
# ---------------------------------------------------------------------------
def _iso_label(week):
    return f"{week.monday.isocalendar()[0]}-W{week.iso_week:02d}"


def _xlsx_title(sel):
    """`xlsxTitle` in the page's script: weeks, filter sentence, freshness."""
    pack = sel.pack
    generated = pack.generated
    stamp = (f"{week_frame.weekday_day_month(generated.date())} {generated.year}, "
             f"{generated:%H:%M}")
    return [f"Week Ahead · {_week_span(sel.weeks)} · {_dates(sel.weeks)}",
            sel.sentence,
            f"Data as of {_asof(sel)} · generated {stamp} · {_counts(sel)}"]


def workbook(pack=None, *, today=None, period="focus", out_dir=".", **filters):
    """Write the page's workbook for these filters; returns its path."""
    sel = select(pack, today=today, period=period, **filters)
    if not sel.weeks:
        raise ValueError(_missing_line(sel.missing_weeks)
                         + " The pack is older than the weeks asked for; say so.")
    name = "CPLAN_coming-up_" + _iso_label(sel.weeks[0]) + (
        "_to_" + _iso_label(sel.weeks[-1]) if len(sel.weeks) > 1 else "") + ".xlsx"
    data = xlsx_writer.build(
        sheet_name="Coming up", columns=XLSX_COLUMNS, rows=sel.rows, title=_xlsx_title(sel),
        print={"landscape": True, "fitToWidth": True,
               "footer": f"CPLAN · Week Ahead · {_week_span(sel.weeks)}"})
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, name)
    with open(path, "wb") as handle:
        handle.write(data)
    return path
