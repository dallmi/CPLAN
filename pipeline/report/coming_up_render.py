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
from datetime import date, datetime
from pathlib import Path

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

# An export older than this is called out in the header: a page generated
# today from last week's export is last week's data.
STALE_EXPORT_DAYS = 3
STRIP_MAX_PX = 58
STRIP_MIN_PX = 6
TOP_ITEMS = 3

WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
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


def day_month(day):
    return f"{day.day} {MONTHS[day.month - 1]}"


def weekday_day_month(day):
    return f"{WEEKDAYS[day.weekday()]} {day_month(day)}"


def _plural(n, one, many):
    return f"{n} {one if n == 1 else many}"


def focus_phrase(week, generated):
    """What the focus week is to the reader on the day the page was made."""
    if week["partial"]:
        return "rest of this week"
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
    keys = [a.get("key") for a in data.get("activities", [])]
    if len(keys) != len(set(keys)):
        complaints.append("activity keys are not unique")
    for activity in data.get("activities", []):
        index = activity.get("week")
        if not isinstance(index, int) or not 0 <= index < len(weeks):
            complaints.append(f"{activity.get('key')}: week {index!r} is not in the horizon")
            continue
        week = weeks[index]
        if not week["first_day"] <= activity["day"] <= week["last_day"]:
            complaints.append(f"{activity.get('key')}: day {activity['day']} is outside "
                              f"week {week['iso_week']} ({week['first_day']}..{week['last_day']})")
    return complaints


# ---------------------------------------------------------------------------
# The view: every value the template receives, already escaped
# ---------------------------------------------------------------------------
def _levels(activity):
    return " ".join(sorted({p["level"] for p in activity["people"] if p["level"]}))


def _row(activity, levels_available):
    pri = activity["priority"]
    sub = [activity["channel"], activity["lead_team"]]
    if activity["since"]:
        sub.append(f"since {weekday_day_month(_d(activity['since']))}")
    if activity["until"]:
        sub.append(f"until {weekday_day_month(_d(activity['until']))}")
    flags = []
    if activity["short_notice"]:
        flags.append(("flag_short", {}))
    if activity["completeness"] < 100:
        flags.append(("flag_gap", {
            "completeness": str(int(activity["completeness"])),
            "missing": esc_attr("Missing: " + ", ".join(
                FIELD_LABELS.get(m, m) for m in activity["missing"])),
        }))
    level_label = (" · ".join(sorted({p["level"] for p in activity["people"] if p["level"]}))
                   if levels_available else "GEB/GEB-1")
    return {
        "key": esc_attr(activity["key"]),
        "type": esc(activity["type"]),
        "type_attr": esc_attr(activity["type"]),
        "pri": str(pri) if pri else "",
        "pri_class": str(pri) if pri else "0",
        "pri_text": esc(f"P{pri} {activity['priority_label']}" if pri
                        else activity["priority_label"] or "Not set"),
        "levels": esc_attr(_levels(activity)),
        "week": str(activity["week"]),
        "day": esc_attr(activity["day"]),
        "who": esc(", ".join(p["name"] for p in activity["people"]) or "Not named"),
        "level_label": esc(level_label),
        "title": esc(activity["title"]),
        "flags": flags,
        "sub": esc(" · ".join(part for part in sub if part)),
        "band": esc(activity["band"]),
    }


def _top_label(activity):
    day = _d(activity["day"])
    person = activity["people"][0]["name"] if activity["people"] else ""
    suffix = " (P1)" if activity["priority"] == 1 else ""
    return f"{WEEKDAYS[day.weekday()]} {day.day} · {person} · {activity['title']}{suffix}"


def _top(items):
    return sorted(items, key=lambda a: (a["priority"] or 9, a["type"] != "External",
                                        -BAND_RANK.get(a["band"], 0)))[:TOP_ITEMS]


def _detail(activity):
    keys = ("tracking_id", "title", "description", "day", "start", "end", "since", "until",
            "week", "people", "type", "channel", "priority", "priority_label", "band",
            "target_audience", "lead", "lead_team", "divisions", "region", "country",
            "campaign", "pack", "lead_time_days", "short_notice", "completeness", "missing")
    return {k: activity[k] for k in keys}


def build_view(data):
    generated = datetime.fromisoformat(data["generated"])
    export = _d(data["export_date"])
    weeks = data["weeks"]
    activities = data["activities"]
    levels_available = bool(data["levels_available"])
    phrase = focus_phrase(weeks[0], generated)
    by_week = {w["index"]: [a for a in activities if a["week"] == w["index"]] for w in weeks}

    focus = by_week[weeks[0]["index"]]
    internal = sum(1 for a in focus if a["type"] == "Internal")
    p1 = sum(1 for a in focus if a["priority"] == 1)
    tiles = [
        ("tile_count", {"label": esc("Activities in the rest of this week"
                                     if weeks[0]["partial"] else f"Activities {phrase}"), "value": str(len(focus)),
                        "sub": esc(f"{_plural(len(activities), 'activity', 'activities')} "
                                   "across all four weeks")}),
        ("tile_split", {"internal": str(internal), "external": str(len(focus) - internal)}),
        ("tile_p1", {"value": str(p1), "zero": "" if p1 else " zero"}),
        ("tile_short", {"value": str(sum(1 for a in focus if a["short_notice"])),
                        "days": str(SHORT_NOTICE_DAYS)}),
    ]

    per_day = {}
    p1_days = set()
    for a in activities:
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
            "count": esc(_plural(len(by_week[week["index"]]), "activity", "activities")),
            "phrase": esc(f" · {phrase}") if week["focus"] else "",
            "days": days, "dates": dates,
        })

    week_views = []
    for week in weeks:
        items = by_week[week["index"]]
        ext = sum(1 for a in items if a["type"] == "External")
        wp1 = sum(1 for a in items if a["priority"] == 1)
        first, last = _d(week["first_day"]), _d(week["last_day"])
        day_views = []
        for ordinal in range(first.toordinal(), last.toordinal() + 1):
            day = date.fromordinal(ordinal)
            day_items = [a for a in items if a["day"] == day.isoformat()]
            if not day_items and not (week["focus"] and day.weekday() < 5):
                continue
            day_views.append({
                "day": day.isoformat(), "weekday": WEEKDAYS[day.weekday()],
                "date": day_month(day),
                "rows": [_row(a, levels_available) for a in day_items],
            })
        # A partial focus week says so in its tag; the dates stay bare.
        dates = f"{weekday_day_month(first)} – {weekday_day_month(last)}"
        week_views.append({
            "index": str(week["index"]), "iso_week": str(week["iso_week"]),
            "focus": " focus" if week["focus"] else "",
            "tag": esc(phrase[:1].upper() + phrase[1:]) if week["focus"] else "",
            "dates": esc(dates),
            "summary": esc(f"{_plural(len(items), 'activity', 'activities')} · "
                           f"{len(items) - ext} internal · {ext} external")
            if items else "Nothing entered yet",
            "p1_text": esc(f" · {wp1} share price sensitive") if wp1 else "",
            "top": [esc(_top_label(a)) for a in _top(items)],
            "days": day_views if items else [],
            "empty": not items,
        })

    gaps = sum(1 for a in activities if a["completeness"] < 100)
    footer = []
    if data["hidden_excluded"]:
        # The count is taken on load, across every file, date and activity --
        # before the leadership filter and the horizon. Stating it as a fact
        # about this view would tell a leadership reader that many of *their*
        # activities are hidden, which nothing here can know.
        n = data["hidden_excluded"]
        footer.append(f"{_plural(n, 'row', 'rows')} in the whole export "
                      f"{'is' if n == 1 else 'are'} marked not for general circulation and "
                      f"{'was' if n == 1 else 'were'} removed before filtering; how many of them "
                      "involve GEB/GEB-1 in this horizon cannot be known.")
    if not levels_available:
        footer.append("GEB and GEB-1 cannot be told apart without the member list; "
                      "every entry shows GEB/GEB-1.")
    age = int(data.get("export_age_days") or 0)

    return {
        "scalars": {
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
            "gap_line": esc(
                f"{_plural(gaps, 'activity', 'activities')} in this view "
                f"{'has' if gaps == 1 else 'have'} incomplete planning data (marked "
                "“Data %”). Details are thinner there, not the activity less important."
                if gaps else "Every activity in this view has complete planning data."),
            "detail_json": esc(json.dumps({a["key"]: _detail(a) for a in activities},
                                          ensure_ascii=False, sort_keys=True)),
            "meta_json": esc(json.dumps({"band_rank": BAND_RANK, "field_labels": FIELD_LABELS},
                                        ensure_ascii=False, sort_keys=True)),
            "short_notice_days": str(SHORT_NOTICE_DAYS),
        },
        "tiles": tiles,
        "strip": strip,
        "weeks": week_views,
        "levels_available": levels_available,
        "footer_lines": [esc(line) for line in footer],
    }


# ---------------------------------------------------------------------------
# Rendering: joins rows into their parents, substitutes, nothing else
# ---------------------------------------------------------------------------
def _one(rows, name, values):
    return render_rows(rows, name, [values])


def render(view, *, template_path=None):
    page, rows = load_template(template_path)
    scalars = dict(view["scalars"])
    scalars["tiles"] = "\n".join(_one(rows, name, values) for name, values in view["tiles"])
    scalars["strip"] = render_rows(rows, "strip_week", [
        {**{k: v for k, v in w.items() if k not in ("days", "dates")},
         "days": render_rows(rows, "strip_day", w["days"]),
         "dates": "".join(_one(rows, "strip_date", d) for d in w["dates"])}
        for w in view["strip"]])
    scalars["level_group"] = _one(rows, "level_group", {}) if view["levels_available"] else ""

    rendered_weeks = []
    for week in view["weeks"]:
        if week["empty"]:
            days = _one(rows, "week_empty", {})
        else:
            days = "\n".join(_one(rows, "day", {
                "day": d["day"], "weekday": d["weekday"], "date": d["date"],
                "rows": "\n".join(_one(rows, "row", {
                    **{k: v for k, v in r.items() if k != "flags"},
                    "flags": "".join(_one(rows, name, values) for name, values in r["flags"]),
                }) for r in d["rows"]) or _one(rows, "day_none", {}),
            }) for d in week["days"])
        rendered_weeks.append(_one(rows, "week", {
            "index": week["index"], "iso_week": week["iso_week"], "focus": week["focus"],
            "tag": _one(rows, "week_tag", {"text": week["tag"]}) if week["tag"] else "",
            "dates": week["dates"], "summary": week["summary"], "p1_text": week["p1_text"],
            "top": _one(rows, "week_top", {"items": " · ".join(week["top"])})
            if week["top"] else "",
            "days": days,
        }))
    scalars["weeks"] = "\n".join(rendered_weeks)
    scalars["footer_lines"] = "\n".join(_one(rows, "footer_line", {"text": line})
                                        for line in view["footer_lines"])
    return substitute(page, scalars, where="page")
