"""The Week Ahead page's data, as one CSV the agent's tool reads.

The agent answers "what is leadership doing in the coming weeks" with the
page's own rows and the page's own workbook, so it is handed the page's data
rather than the rules that make it: events, series and supporting activities
are already resolved here, by the code the page is built with.

The rows come in the order the page's Excel export walks them -- week, day,
then each entry; an event's activities directly after one another -- because
that order is decided by the page's view (`coming_up_render.build_view`) and a
second copy of it in the tool would be a second answer to the same question.
One row per activity occurrence: an activity sits in exactly one week.

Three columns are the same on every row (`export_date`, `generated`,
`levels_available`), so a horizon with nothing in it still writes one row
saying which pack it is.
"""

import csv
import io
import json
from datetime import date, timedelta

from pipeline.report.coming_up_render import BAND_RANK, build_view

CSV_NAME = "week-ahead.csv"

COLUMNS = (
    "order", "week", "iso_week", "iso_year", "week_first_day", "week_last_day", "focus",
    "key", "tracking_id", "title", "description", "day", "start", "end", "people",
    "type", "channel", "priority", "priority_label", "band", "band_rank",
    "lead", "lead_team", "divisions", "region", "campaign", "pack",
    "short_notice", "completeness", "support", "series",
    "event_key", "event_title", "event_lead", "event_lead_team",
    "export_date", "generated", "levels_available",
)


def _ordered_keys(data):
    """Activity keys in the page's export order, with the week each sits in."""
    view = build_view(data)
    for week in view["weeks"]:
        for day in week["days"]:
            for entry in day["entries"]:
                kind, item = entry[0], entry[1]
                if kind == "row":
                    yield int(week["index"]), item["key"]
                elif kind == "event":
                    for row in item["rows"]:
                        yield int(week["index"]), row["key"]


def rows(data):
    """One dict per activity occurrence, keys exactly `COLUMNS`."""
    pack_wide = {
        "export_date": data["export_date"],
        "generated": data["generated"],
        "levels_available": 1 if data["levels_available"] else 0,
    }
    weeks = {w["index"]: w for w in data["weeks"]}
    by_key = {a["key"]: a for a in data["activities"]}
    events = data.get("events") or {}
    out = []
    for order, (index, key) in enumerate(_ordered_keys(data)):
        a = by_key[key]
        week = weeks[index]
        event = events.get(a.get("event") or "", {})
        out.append({
            "order": order, "week": index, "iso_week": week["iso_week"],
            # The ISO year of the week's Monday, as the page's filename uses it.
            "iso_year": _iso_year(week),
            "week_first_day": week["first_day"], "week_last_day": week["last_day"],
            "focus": 1 if week["focus"] else 0,
            "key": key, "tracking_id": a["tracking_id"], "title": a["title"],
            "description": a.get("description", ""),
            "day": a["day"], "start": a["start"], "end": a["end"],
            "people": json.dumps(a["people"], ensure_ascii=False),
            "type": a["type"], "channel": a["channel"],
            "priority": a["priority"] if a["priority"] else "",
            "priority_label": a["priority_label"],
            "band": a["band"], "band_rank": BAND_RANK.get(a["band"], 0),
            "lead": a["lead"], "lead_team": a["lead_team"],
            "divisions": a.get("divisions", ""), "region": a.get("region", ""),
            "campaign": a.get("campaign", ""), "pack": a.get("pack", ""),
            "short_notice": 1 if a["short_notice"] else 0,
            "completeness": int(a["completeness"]),
            "support": 1 if a.get("support") else 0,
            "series": a.get("series", ""),
            "event_key": a.get("event") or "",
            "event_title": event.get("title", ""),
            "event_lead": event.get("lead", ""),
            "event_lead_team": event.get("lead_team", ""),
            **pack_wide,
        })
    return out


def _iso_year(week):
    monday = date.fromisoformat(week["last_day"]) - timedelta(days=6)
    return monday.isocalendar()[0]


def csv_text(data):
    """The CSV as text, and the number of data rows in it.

    Text rather than a file because the agent pack builds every knowledge file
    before it writes any of them; see `agent_pack.pack_files`.
    """
    out = rows(data)
    if not out:
        out = [{**{column: "" for column in COLUMNS},
                "export_date": data["export_date"], "generated": data["generated"],
                "levels_available": 1 if data["levels_available"] else 0}]
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=COLUMNS)
    writer.writeheader()
    writer.writerows(out)
    return buffer.getvalue(), len(out)


def write_csv(data, path):
    """Write the CSV; returns the number of data rows written."""
    text, count = csv_text(data)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        handle.write(text)
    return count
