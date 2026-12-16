"""Render the coming-up board from its frozen template and a data object.

The data object comes from `coming_up.build_data` (or, for the golden file,
from `coming-up.sample.json`). This module turns it into strings -- counts,
labels, dates, heights -- escapes every one, and hands them to the template.
It writes no markup: every tag and style literal lives in
`pipeline/dashboard/coming-up.template.html`, which is what lets the golden
file describe the whole page.

Every activity row is rendered here, server-side, with all four weeks open.
The page's script only enhances what is already there -- collapsing, filters,
search, the detail drawer -- so a copy opened where scripts are blocked (a
preview pane, a mail attachment) still reads as the complete list rather than
as an empty page that looks deliberate.

The drawer's detail travels as escaped JSON inside a hidden element, not inside
a script block: script text is not entity-decoded, element text is. That keeps
`template_engine`'s rule -- every value is escaped -- without an exception.
"""

import html
import json
from datetime import date, datetime, timedelta
from pathlib import Path

from pipeline.report.coming_up import SERIES_AFTER_DAYS
from pipeline.report.week_frame import (  # noqa: F401
    MONTHS, STALE_EXPORT_DAYS, WEEKDAYS, day_month, weekday_day_month)
from pipeline.report.config import AUDIENCE_BANDS, SHORT_NOTICE_DAYS

from pipeline.report.template_engine import (
    TemplateError,
    esc,
    load_template as _load_template,
    render_rows,
    substitute,
)

PIPELINE_DIR = Path(__file__).resolve().parent.parent
TEMPLATE_PATH = PIPELINE_DIR / "dashboard" / "coming-up.template.html"
# The studio's dependency-free .xlsx writer, inlined into the page so the Excel
# export works offline. One copy in the repository; this is code the
# repository owns, not data, and the one value the page takes unescaped.
XLSX_WRITER_PATH = PIPELINE_DIR / "studio" / "xlsx.js"
# The PDF writer behind the One-pager button: it draws the laid-out one-pager
# sheet as a vector PDF, so the PDF follows every change to the sheet.
PDF_WRITER_PATH = PIPELINE_DIR / "studio" / "pdf.js"


def _inline(path):
    code = path.read_text(encoding="utf-8")
    if "</script" in code.lower():
        raise TemplateError(f"{path} cannot be inlined: it contains </script")
    return code


def xlsx_writer():
    return _inline(XLSX_WRITER_PATH)


def pdf_writer():
    return _inline(PDF_WRITER_PATH)

# An export older than this is called out in the header: a page generated
# today from last week's export is last week's data.
STRIP_MAX_PX = 58
STRIP_MIN_PX = 6
TOP_ITEMS = 3

# Derived, never restated: the page's script receives both tables from here,
# so the Top line and the drawer cannot rank or name things differently from
# the server-rendered rows.
BAND_RANK = {band: rank for rank, band in enumerate(AUDIENCE_BANDS, start=1)}
FIELD_LABELS = {
    "activity_name": "title", "channel": "channel", "priority": "priority",
    "strategic_objectives": "objectives", "activity_description": "description",
    "region": "region", "start_date": "start date", "end_date": "end date",
    "time_zone": "time zone", "lead": "lead", "lead_team": "lead team",
    "target_audience": "target audience", "audience": "audience size",
    "business_division": "division",
}

__all__ = ["BAND_RANK", "FIELD_LABELS", "TEMPLATE_PATH", "TemplateError", "build_view", "esc",
           "esc_attr", "load_template", "render", "validate"]


def esc_attr(text):
    """Escape a value for an attribute slot, quotes included.

    `template_engine.esc` leaves quotes alone because it escapes element text.
    A value that lands inside `attr="..."` needs them escaped too, or the
    first source-derived value with a quote in it ends the attribute early.
    """
    return html.escape(str(text), quote=True)


def load_template(path=None):
    return _load_template(path or TEMPLATE_PATH)


# ---------------------------------------------------------------------------
# Dates and words
# ---------------------------------------------------------------------------
def _d(text):
    return date.fromisoformat(text)


def _plural(n, one, many):
    return f"{n} {one if n == 1 else many}"


def focus_phrase(week, generated):
    """What the focus week is to the reader on the day the page was made."""
    return "next week" if _d(week["first_day"]) > generated.date() else "this week"


# ---------------------------------------------------------------------------
# Validation -- things that are true of the data, not of the design
# ---------------------------------------------------------------------------
def validate(data):
    complaints = []
    weeks = data.get("weeks", [])
    focus = [w for w in weeks if w.get("focus")]
    if len(focus) != 1 or not weeks or not weeks[0].get("focus"):
        complaints.append("exactly one focus week, the first, is expected")
    activities = data.get("activities", [])
    keys = [a.get("key") for a in activities]
    if len(keys) != len(set(keys)):
        complaints.append("activity keys are not unique")
    events = data.get("events", {})
    for activity in activities:
        index = activity.get("week")
        if not isinstance(index, int) or not 0 <= index < len(weeks):
            complaints.append(f"{activity.get('key')}: week {index!r} is not in the horizon")
            continue
        week = weeks[index]
        if not week["first_day"] <= activity["day"] <= week["last_day"]:
            complaints.append(f"{activity.get('key')}: day {activity['day']} is outside "
                              f"week {week['iso_week']} ({week['first_day']}..{week['last_day']})")
        event = activity.get("event", "")
        if event and event not in events:
            complaints.append(f"{activity.get('key')}: event {event} is not in the events list")
        if activity.get("support") and not event:
            complaints.append(f"{activity.get('key')}: a supporting activity without an event")
    for key, event in events.items():
        mine = [a for a in activities if a.get("event") == key]
        if len(mine) < 2 or all(a.get("support") for a in mine):
            complaints.append(f"{key}: an event needs two activities, one of them GEB/GEB-1")
    return complaints


# ---------------------------------------------------------------------------
# The view: every value the template receives, already escaped
# ---------------------------------------------------------------------------
def _levels(activity):
    return " ".join(sorted({p["level"] for p in activity["people"] if p["level"]}))


def _importance(activity):
    return (activity["priority"] or 9, activity["type"] != "External",
            -BAND_RANK.get(activity["band"], 0))


def _pri_values(pri, label):
    return {
        "pri_class": str(pri) if pri else "0",
        "pri_text": esc(f"P{pri} {label}" if pri else label or "Not set"),
    }


def _row(activity, levels_available, in_event=False):
    pri = activity["priority"]
    # The start time first: of everything on the grey line, it is what a
    # reader of the week looks for. Absent from older data objects.
    sub = [activity.get("time", ""), activity["channel"], activity["lead_team"]]
    if activity["since"]:
        sub.append(f"since {weekday_day_month(_d(activity['since']))}")
    if activity["until"]:
        sub.append(f"until {weekday_day_month(_d(activity['until']))}")
    flags = []
    if activity.get("support"):
        flags.append(("flag_support", {}))
    if activity.get("series"):
        flags.append(("flag_series", {"title": esc(activity["series"])}))
    if activity["short_notice"]:
        flags.append(("flag_short", {}))
    if activity["completeness"] < 100:
        flags.append(("flag_gap", {
            "completeness": str(int(activity["completeness"])),
            "missing": esc_attr("Missing: " + ", ".join(
                FIELD_LABELS.get(m, m) for m in activity["missing"])),
        }))
    persons = [] if activity.get("support") else _persons(activity["people"], levels_available)
    day = _d(activity["day"])
    return {
        "key": esc_attr(activity["key"]),
        "type": esc(activity["type"]),
        "type_attr": esc_attr(activity["type"]),
        "pri": str(pri) if pri else "",
        **_pri_values(pri, activity["priority_label"]),
        "levels": esc_attr(_levels(activity)),
        "week": str(activity["week"]),
        "day": esc_attr(activity["day"]),
        "support": "1" if activity.get("support") else "0",
        # JSON, not a joined string: a name may contain any separator.
        "people": esc_attr(json.dumps([p["name"] for p in activity["people"]],
                                      ensure_ascii=False)),
        "event": esc_attr(activity.get("event", "")),
        "support_class": " support" if activity.get("support") else "",
        "when": esc(f"{WEEKDAYS[day.weekday()]} {day.day}") if in_event else "",
        "persons": persons,
        "title": esc(activity["title"]),
        "flags": flags,
        "sub": esc(" · ".join(part for part in sub if part)),
        "band": esc(activity["band"]),
    }


def _persons(people, levels_available):
    """Each person with their own level, so mixed levels can be read off
    directly: who is GEB and who is GEB-1 is the first thing a reader asks."""
    return [{"name": esc(p["name"]),
             "level": esc(p["level"] if levels_available else "GEB/GEB-1")}
            for p in people]


def _event_view(key, event, items, week, weeks, shown_before, levels_available):
    """One event's row for one week: that week's activities only."""
    leaders = [a for a in items if not a["support"]]
    supporting = len(items) - len(leaders)
    # Every executive involved, each once, board first: an event row is where
    # "who is in this" matters most, so nobody is folded into a "+2".
    people, seen = [], set()
    for a in leaders:
        for p in a["people"]:
            if p["name"] not in seen:
                seen.add(p["name"])
                people.append(p)
    people.sort(key=lambda p: ({"BoD": 0, "GEB": 1, "GEB-1": 2}.get(p["level"], 3)))
    days = sorted(a["day"] for a in items)
    first, last = _d(days[0]), _d(days[-1])
    span = (weekday_day_month(first) if first == last
            else f"{weekday_day_month(first)} – {weekday_day_month(last)}")
    sub = [f"Pack · {span}",
           _plural(len(leaders), "GEB activity", "GEB activities")
           + (f" + {supporting} supporting" if supporting else "")]
    if event["lead_team"]:
        sub.append(event["lead_team"])
    if shown_before is not None:
        sub.append(f"continued from week {weeks[shown_before]['iso_week']}")
    types = {a["type"] for a in items}
    top = min(items, key=_importance)
    biggest = max(items, key=lambda a: BAND_RANK.get(a["band"], 0))
    children = sorted(items, key=lambda a: (a["day"], a["support"], _importance(a)))
    return {
        "key": esc_attr(key), "week": str(week["index"]),
        "persons": _persons(people, levels_available),
        "title": esc(event["title"]),
        "sub": esc(" · ".join(sub)),
        "mix": esc("Ext + Int" if len(types) > 1 else next(iter(types))),
        "band": esc(biggest["band"]),
        **_pri_values(top["priority"], top["priority_label"]),
        "rows": [_row(a, levels_available, in_event=True) for a in children],
    }


def _detail(activity):
    keys = ("tracking_id", "title", "description", "day", "start", "end", "since", "until",
            "time", "week", "people", "type", "channel", "priority", "priority_label", "band",
            "target_audience", "lead", "lead_team", "divisions", "region", "country",
            "campaign", "pack", "lead_time_days", "short_notice", "completeness", "missing",
            "support", "event", "pack_count", "series")
    return {k: activity.get(k) for k in keys}


LEVEL_NAMES = {"BoD": "Board of Directors", "GEB": "GEB", "GEB-1": "GEB-1", "": "Executives"}
LEVEL_ORDER = ("BoD", "GEB", "GEB-1", "")


def _calendar_view(data, leaders, weeks, phrase):
    """The calendar: one row per executive, one column per day of the focus week.

    The same activities as the list, drawn by person. An activity naming two
    executives sits in both rows and is counted once in a day's figure. The
    weeks after the focus week are one column: the question there is "is there
    more", not "on which day".
    """
    focus = weeks[0]
    first, last = _d(focus["first_day"]), _d(focus["last_day"])
    focus_leaders = [a for a in leaders if a["week"] == focus["index"]]
    busy = {a["day"] for a in focus_leaders}
    days = [date.fromordinal(o) for o in range(first.toordinal(), last.toordinal() + 1)
            if date.fromordinal(o).weekday() < 5 or date.fromordinal(o).isoformat() in busy]
    levels, names = {}, []
    for a in leaders:
        for p in a["people"]:
            if p["name"] not in levels:
                levels[p["name"]] = p["level"]
                names.append(p["name"])

    def mine(name, items):
        return [a for a in items if any(p["name"] == name for p in a["people"])]

    def attrs(a):
        return {"key": esc_attr(a["key"]), "type_attr": esc_attr(a["type"]),
                "pri": str(a["priority"]) if a["priority"] else "",
                "levels": esc_attr(_levels(a)), "day": esc_attr(a["day"]),
                "people": esc_attr(json.dumps([p["name"] for p in a["people"]],
                                              ensure_ascii=False))}

    def item(a, name):
        others = [p["name"] for p in a["people"] if p["name"] != name]
        sub = [a["channel"]]
        if others:
            sub.append("with " + ", ".join(others))
        if a.get("event"):
            sub.append("part of a pack")
        return {**attrs(a),
                "kind": "int" if a["type"] == "Internal" else "ext",
                "p1": " p1" if a["priority"] == 1 else "",
                "title": esc(a["title"]),
                "sub": esc(" · ".join(part for part in sub if part)),
                "short": a["short_notice"]}

    order = {}
    for name in names:
        wk = mine(name, focus_leaders)
        later = sorted(mine(name, [a for a in leaders if a["week"] > focus["index"]]),
                       key=lambda a: (a["day"], _importance(a)))
        order[name] = (wk, later)
    names.sort(key=lambda n: (LEVEL_ORDER.index(levels[n]) if levels[n] in LEVEL_ORDER
                              else len(LEVEL_ORDER), -len(order[n][0]), -len(order[n][1]), n))

    groups = []
    for name in names:
        label = LEVEL_NAMES.get(levels[name], levels[name])
        if not groups or groups[-1]["label"] != esc(label):
            groups.append({"label": esc(label), "execs": []})
        wk, later = order[name]
        groups[-1]["execs"].append({
            "exec": esc_attr(name), "name": esc(name),
            "cells": [{"day": d.isoformat(),
                       "items": [item(a, name) for a in sorted(
                           (a for a in wk if a["day"] == d.isoformat()), key=_importance)]}
                      for d in days],
            "later": [{**attrs(a), "when": esc(weekday_day_month(_d(a["day"]))),
                       "title": esc(a["title"])} for a in later],
        })
    heads = []
    for d in days:
        n = sum(1 for a in focus_leaders if a["day"] == d.isoformat())
        heads.append({"day": d.isoformat(), "weekday": WEEKDAYS[d.weekday()], "date": day_month(d),
                      "count": esc(_plural(n, "activity", "activities"))})
    return {"heads": heads, "groups": groups,
            "until": esc(day_month(_d(data["horizon"]["end"]))),
            "question": esc(f"Who is on when? Each executive with a planned activity {phrase}, "
                            "and what is entered after it. Click an activity for its detail.")}


def build_view(data):
    generated = datetime.fromisoformat(data["generated"])
    export = _d(data["export_date"])
    weeks = data["weeks"]
    activities = data["activities"]
    events = data.get("events", {})
    levels_available = bool(data["levels_available"])
    phrase = focus_phrase(weeks[0], generated)
    # Every figure counts GEB/GEB-1 activities; supporting ones are context.
    leaders = [a for a in activities if not a.get("support")]
    by_week = {w["index"]: [a for a in activities if a["week"] == w["index"]] for w in weeks}
    leaders_by_week = {i: [a for a in items if not a.get("support")]
                       for i, items in by_week.items()}

    focus = leaders_by_week[weeks[0]["index"]]
    internal = sum(1 for a in focus if a["type"] == "Internal")
    p1 = sum(1 for a in focus if a["priority"] == 1)
    tiles = [
        ("tile_count", {"label": esc(f"Activities {phrase}"),
                        "value": str(len(focus)),
                        "sub": esc(f"{_plural(len(leaders), 'activity', 'activities')} "
                                   "across all four weeks")}),
        ("tile_split", {"internal": str(internal), "external": str(len(focus) - internal)}),
        ("tile_p1", {"value": str(p1), "zero": "" if p1 else " zero"}),
        ("tile_short", {"value": str(sum(1 for a in focus if a["short_notice"])),
                        "days": str(SHORT_NOTICE_DAYS)}),
    ]

    per_day = {}
    p1_days = set()
    for a in leaders:
        per_day[a["day"]] = per_day.get(a["day"], 0) + 1
        if a["priority"] == 1:
            p1_days.add(a["day"])
    peak = max(per_day.values(), default=1)

    strip = []
    for week in weeks:
        monday = _d(week["last_day"]).toordinal() - 6
        days, dates = [], []
        for offset in range(7):
            day = date.fromordinal(monday + offset)
            key = day.isoformat()
            n = per_day.get(key, 0)
            days.append({
                "day": key, "count": str(n or ""),
                "aria": esc_attr(f"{weekday_day_month(day)}: "
                                 f"{_plural(n, 'activity', 'activities')}"),
                "disabled": "" if n else " disabled",
                "dot": "" if key in p1_days else " off",
                "height": str(max(STRIP_MIN_PX, round(STRIP_MAX_PX * n / peak)) if n else 0),
            })
            dates.append({"weekend": "we" if offset >= 5 else "",
                          "initial": WEEKDAYS[offset][0], "number": str(day.day)})
        strip.append({
            "focus": " focus" if week["focus"] else "", "iso_week": str(week["iso_week"]),
            "count": esc(_plural(len(leaders_by_week[week["index"]]), "activity", "activities")),
            "phrase": esc(f" · {phrase}") if week["focus"] else "",
            "days": days, "dates": dates,
        })

    # An event shows in a week only where it has leadership that week: a week
    # whose only activities of the event are supporting ones would put a row
    # with no executive on a leadership page. Those activities stay in the
    # event's drawer list.
    led_weeks = {}
    for a in leaders:
        if a.get("event"):
            led_weeks.setdefault(a["event"], set()).add(a["week"])

    week_views = []
    for week in weeks:
        items = [a for a in by_week[week["index"]]
                 if not a.get("event") or week["index"] in led_weeks.get(a["event"], ())]
        mine = leaders_by_week[week["index"]]
        ext = sum(1 for a in mine if a["type"] == "External")
        wp1 = sum(1 for a in mine if a["priority"] == 1)
        # Entries: single activities, and one per event, on the day of the
        # event's first activity in this week.
        entries = [{"kind": "row", "day": a["day"], "rank": _importance(a), "activity": a,
                    "label": _top_label_row(a)}
                   for a in items if not a.get("event")]
        week_events = []
        for a in items:
            if a.get("event") and a["event"] not in week_events:
                week_events.append(a["event"])
        for key in week_events:
            members = [a for a in items if a["event"] == key]
            best = min(members, key=_importance)
            first_day = min(a["day"] for a in members)
            # The week it was last shown in, not merely the previous week: an
            # event can skip a week, and "continued from" an empty week misleads.
            before = [w for w in led_weeks.get(key, ()) if w < week["index"]]
            entries.append({
                "kind": "event", "day": first_day, "rank": _importance(best),
                "view": _event_view(key, events[key], members, week, weeks,
                                    max(before) if before else None, levels_available),
                "label": _top_label_event(first_day, events[key]["title"], best)})
        first, last = _d(week["first_day"]), _d(week["last_day"])
        day_views = []
        for ordinal in range(first.toordinal(), last.toordinal() + 1):
            day = date.fromordinal(ordinal)
            day_entries = sorted((e for e in entries if e["day"] == day.isoformat()),
                                 key=lambda e: e["rank"])
            # A day whose activities all sit in an event placed on an earlier
            # day still gets its line, pointing there: the strip counts that
            # day and jumps to it, and "Nothing entered" beside a count would
            # be false.
            notes = []
            if not day_entries:
                for key in week_events:
                    if any(a["event"] == key and a["day"] == day.isoformat() for a in items):
                        placed = _d(min(a["day"] for a in items if a["event"] == key))
                        notes.append(("note", {"text": esc(
                            f"Part of {events[key]['title']}, shown on "
                            f"{WEEKDAYS[placed.weekday()]} {placed.day}")}))
            if not day_entries and not notes and not (week["focus"] and day.weekday() < 5):
                continue
            day_views.append({
                "day": day.isoformat(), "weekday": WEEKDAYS[day.weekday()],
                "date": day_month(day),
                "entries": [("row", _row(e["activity"], levels_available)) if e["kind"] == "row"
                            else ("event", e["view"]) for e in day_entries] + notes,
            })
        dates = f"{weekday_day_month(first)} – {weekday_day_month(last)}"
        event_text = f" · {_plural(len(week_events), 'pack', 'packs')}" if week_events else ""
        # Every row shown is a leadership row or sits in an event that has one
        # this week, so a week with items always has leadership activities.
        summary = (f"{_plural(len(mine), 'activity', 'activities')} · "
                   f"{len(mine) - ext} internal · {ext} external" + event_text)
        week_views.append({
            "index": str(week["index"]), "iso_week": str(week["iso_week"]),
            "iso_year": str((_d(week["last_day"]) - timedelta(days=6)).isocalendar()[0]),
            "focus": " focus" if week["focus"] else "",
            "tag": esc(phrase[:1].upper() + phrase[1:]) if week["focus"] else "",
            "dates": esc(dates),
            "summary": esc(summary) if items else "Nothing entered yet",
            "p1_text": esc(f" · {wp1} share price sensitive") if wp1 else "",
            "top": [esc(e["label"]) for e in sorted(entries, key=lambda e: e["rank"])[:TOP_ITEMS]],
            "days": day_views if items else [],
            "empty": not items,
        })

    gaps = sum(1 for a in leaders if a["completeness"] < 100)
    # What the page leaves out, one short line a term -- a reader scans the
    # terms and reads only the line they care about.
    footer = []
    hidden = data.get("hidden_executives", 0)
    if hidden:
        # GEB/GEB-1 activities of these weeks only. The whole export's count
        # says nothing a leadership reader can place, so it is not shown.
        footer.append(("Non-public", f"{_plural(hidden, 'GEB/GEB-1 activity', 'GEB/GEB-1 activities')} "
                       f"in these weeks {'is' if hidden == 1 else 'are'} excluded "
                       "due to confidentiality."))
    elif data["hidden_excluded"]:
        footer.append(("Non-public", "Non-public activities are excluded due to confidentiality."))
    if gaps:
        footer.append(("Incomplete", f"{_plural(gaps, 'activity', 'activities')} "
                       f"{'has' if gaps == 1 else 'have'} incomplete planning data, "
                       "marked “Data %”."))
    if not levels_available:
        footer.append(("Levels", "GEB and GEB-1 cannot be told apart without the member list."))
    # The page calls a grouped pack "Pack"; the data calls it `event`. An
    # activity with its own row can belong to a pack too (a series, or the only
    # one in these weeks), so the sentence counts rows, not membership.
    # How far grouping reaches belongs to the definition of the term, not to
    # what is missing: every one of these activities is on the page. Series and
    # oversized packs are named in the refresh log, not here.
    in_events = sum(1 for a in leaders if a.get("event"))
    single = len(leaders) - in_events
    event_coverage = ""
    if in_events:
        event_coverage = (f" {in_events} of the {len(leaders)} GEB/GEB-1 activities on this page "
                          f"{'is' if in_events == 1 else 'are'} in such a row"
                          + (f"; the other {single} {'has its' if single == 1 else 'have their'} "
                             f"own {'row' if single == 1 else 'rows'}." if single else "."))
    age = int(data.get("export_age_days") or 0)

    calendar = _calendar_view(data, leaders, weeks, phrase)
    return {
        "calendar": calendar,
        "scalars": {
            "cal_question": calendar["question"],
            "cal_until": calendar["until"],
            "horizon_label": esc(f"{day_month(_d(data['horizon']['start']))} – "
                                 f"{day_month(_d(data['horizon']['end']))} "
                                 f"{_d(data['horizon']['end']).year}"),
            "asof_label": esc(f"{weekday_day_month(export)} {export.year}"),
            "asof_class": "stale" if age > STALE_EXPORT_DAYS else "",
            "asof_note": esc(f" (export {age} days old)") if age > STALE_EXPORT_DAYS else "",
            "generated_label": esc(f"{weekday_day_month(generated.date())} "
                                   f"{generated.year}, {generated:%H:%M}"),
            "tiles_caption": esc(f"Focus: {phrase}, {weekday_day_month(_d(weeks[0]['first_day']))}"
                                 f" – {weekday_day_month(_d(weeks[0]['last_day']))}."),
            "detail_json": esc(json.dumps(
                {"activities": {a["key"]: _detail(a) for a in activities}, "events": events},
                ensure_ascii=False, sort_keys=True)),
            "meta_json": esc(json.dumps({"band_rank": BAND_RANK, "field_labels": FIELD_LABELS},
                                        ensure_ascii=False, sort_keys=True)),
            "short_notice_days": str(SHORT_NOTICE_DAYS),
            "event_coverage": esc(event_coverage),
            "left_out_hidden": "" if footer else " hidden",
            "series_weeks": str(SERIES_AFTER_DAYS // 7),
            # Every label that names the focus week takes it from here.
            "focus_phrase": esc(phrase),
            "focus_option": esc(phrase[:1].upper() + phrase[1:]),
            "xlsx_js": xlsx_writer(),
            "pdf_js": pdf_writer(),
        },
        "tiles": tiles,
        "strip": strip,
        "weeks": week_views,
        "levels_available": levels_available,
        "level_chips": [{"value": esc_attr(level), "label": esc(level)}
                        for level in ((data.get("levels") or ["GEB", "GEB-1"])
                                      if levels_available else [])],
        "exec_options": [{"value": esc_attr(e["name"]),
                          "label": esc(f"{e['name']} · {e['level']} ({e['count']})" if e["level"]
                                       else f"{e['name']} ({e['count']})")}
                         for e in data.get("executives", [])],
        "footer_lines": [(esc(term), esc(line)) for term, line in footer],
    }


def _top_label_row(activity):
    day = _d(activity["day"])
    person = activity["people"][0]["name"] if activity["people"] else ""
    suffix = " (P1)" if activity["priority"] == 1 else ""
    return f"{WEEKDAYS[day.weekday()]} {day.day} · {person} · {activity['title']}{suffix}"


def _top_label_event(first_day, title, best):
    day = _d(first_day)
    suffix = ", P1" if best["priority"] == 1 else ""
    return f"{WEEKDAYS[day.weekday()]} {day.day} · {title} (pack{suffix})"


# ---------------------------------------------------------------------------
# Rendering: joins rows into their parents, substitutes, nothing else
# ---------------------------------------------------------------------------
def _one(rows, name, values):
    return render_rows(rows, name, [values])


def _render_who(rows, persons):
    return ("".join(_one(rows, "person", p) for p in persons)
            or _one(rows, "person_none", {}))


def _render_row(rows, row):
    return _one(rows, "row", {
        **{k: v for k, v in row.items() if k not in ("flags", "persons")},
        "who": _render_who(rows, row["persons"]),
        "flags": "".join(_one(rows, name, values) for name, values in row["flags"]),
    })


def _render_entry(rows, kind, values):
    if kind == "row":
        return _render_row(rows, values)
    if kind == "note":
        return _one(rows, "day_note", values)
    return _one(rows, "event", {
        **{k: v for k, v in values.items() if k not in ("rows", "persons")},
        "who": _render_who(rows, values["persons"]),
        "rows": "\n".join(_render_row(rows, r) for r in values["rows"]),
    })


def _render_calendar(rows, calendar):
    columns = len(calendar["heads"]) + 2
    out = []
    for group in calendar["groups"]:
        out.append(_one(rows, "cal_group", {"span": str(columns), "label": group["label"]}))
        for ex in group["execs"]:
            cells = "".join(_one(rows, "cal_cell", {
                "day": cell["day"],
                "items": "".join(_render_cal_item(rows, i) for i in cell["items"])})
                for cell in ex["cells"])
            out.append(_one(rows, "cal_exec", {
                "exec": ex["exec"], "name": ex["name"], "cells": cells,
                "later": "".join(_one(rows, "cal_later", later) for later in ex["later"]),
                "empty_hidden": " hidden" if ex["later"] else ""}))
    return {
        "cal_cols": "".join(_one(rows, "cal_col", {}) for _ in calendar["heads"]),
        "cal_heads": "".join(_one(rows, "cal_head", h) for h in calendar["heads"]),
        "cal_rows": "\n".join(out),
    }


def _render_cal_item(rows, item):
    flags = _one(rows, "flag_short", {}) if item["short"] else ""
    return _one(rows, "cal_item", {**{k: v for k, v in item.items() if k != "short"},
                                   "flags": flags})


def render(view, *, template_path=None):
    page, rows = load_template(template_path)
    scalars = dict(view["scalars"])
    scalars.update(_render_calendar(rows, view["calendar"]))
    scalars["tiles"] = "\n".join(_one(rows, name, values) for name, values in view["tiles"])
    scalars["strip"] = render_rows(rows, "strip_week", [
        {**{k: v for k, v in w.items() if k not in ("days", "dates")},
         "days": render_rows(rows, "strip_day", w["days"]),
         "dates": "".join(_one(rows, "strip_date", d) for d in w["dates"])}
        for w in view["strip"]])
    scalars["level_group"] = (_one(rows, "level_group", {
        "chips": "".join(_one(rows, "level_chip", c) for c in view["level_chips"])})
        if view["level_chips"] else "")
    scalars["exec_group"] = (_one(rows, "exec_group", {
        "options": "".join(_one(rows, "exec_option", o) for o in view["exec_options"])})
        if view["exec_options"] else "")

    rendered_weeks = []
    for week in view["weeks"]:
        if week["empty"]:
            days = _one(rows, "week_empty", {})
        else:
            days = "\n".join(_one(rows, "day", {
                "day": d["day"], "weekday": d["weekday"], "date": d["date"],
                "rows": "\n".join(_render_entry(rows, kind, values)
                                  for kind, values in d["entries"])
                or _one(rows, "day_none", {}),
            }) for d in week["days"])
        rendered_weeks.append(_one(rows, "week", {
            "index": week["index"], "iso_week": week["iso_week"], "focus": week["focus"],
            "iso_year": week["iso_year"],
            "tag": _one(rows, "week_tag", {"text": week["tag"]}) if week["tag"] else "",
            "dates": week["dates"], "summary": week["summary"], "p1_text": week["p1_text"],
            "top": _one(rows, "week_top", {"items": " · ".join(week["top"])})
            if week["top"] else "",
            "days": days,
        }))
    scalars["weeks"] = "\n".join(rendered_weeks)
    scalars["footer_lines"] = "\n".join(_one(rows, "footer_line", {"term": term, "text": line})
                                        for term, line in view["footer_lines"])
    return substitute(page, scalars, where="page")
