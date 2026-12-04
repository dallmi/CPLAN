#!/usr/bin/env python3
"""Show how the export writes its dates and times, and which clock they are on.

The pipeline reads every date the same way: a value without a zone is taken to
be Zurich time, a value with one is converted to it. Whether that is right is a
property of the export, not of the code, and nothing in the pipeline can see
it. This script reads the values raw, before any parsing, and reports:

  - the formats each list writes, per date field, with one example each;
  - how many dates carry a time, and how many are a date only (00:00);
  - values the pipeline cannot read -- those rows drop out of every report;
  - end dates before their start;
  - which clock the start times are on. The Week Ahead page shows each start
    time in the activity's own time zone, converted from Zurich. If the export
    instead holds the time as it was typed in that zone, the page shifts it.
    The test: activities in far-away zones happen in their working day. Under
    the right reading most of them fall between 07:00 and 20:00 local time;
  - the hours of the system timestamps (Created, Modified). SharePoint sets
    those itself, and most saves happen in Zurich office hours, so their peak
    shows whether the export writes Zurich time or UTC.

All four activity lists are read: Internal, External and both archives.
Rows held back by "hide from public" are left out, as everywhere else.

Usage (from the repo root, or just double-click dates.cmd):
    python -m pipeline.scripts.check_dates
    python -m pipeline.scripts.check_dates --input "C:\\path\\to\\Input"

Read-only. Exit code 0 when every start date can be read.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import pandas as pd  # noqa: E402

from pipeline.scripts.process_cplan import (  # noqa: E402
    HIDE_COLUMN,
    SOURCE_DATE_FORMATS,
    STORED_ZONE,
    _is_noise_col,
    exclude_hidden,
    find_input_dir,
    find_input_files,
    is_hidden_value,
    log,
    map_time_zone,
    match_columns,
    parse_source_date,
    parse_sp_lookup,
    print_banner,
    print_kv,
    print_table,
    read_csv_auto,
)

LISTS = {
    "internal": "Internal",
    "internal_archive": "Internal archive",
    "external": "External",
    "external_archive": "External archive",
}
DATE_FIELDS = (("start_date", "Start date"), ("end_date", "End date"),
               ("created", "Created"), ("modified", "Modified"))
SYSTEM_FIELDS = ("created", "modified")

# Digit shapes, named the way a reader writes them.
SHAPE_NAMES = {
    "99.99.9999 99:99": "DD.MM.YYYY HH:MM",
    "99.99.9999 99:99:99": "DD.MM.YYYY HH:MM:SS",
    "99.99.9999": "DD.MM.YYYY",
    "9999-99-99": "YYYY-MM-DD",
    "9999-99-99 99:99": "YYYY-MM-DD HH:MM",
    "9999-99-99 99:99:99": "YYYY-MM-DD HH:MM:SS",
    "9999-99-99T99:99:99": "YYYY-MM-DDTHH:MM:SS",
    "9999-99-99T99:99:99Z": "YYYY-MM-DDTHH:MM:SSZ (UTC)",
    "9999-99-99 99:99:99+99:99": "YYYY-MM-DD HH:MM:SS+HH:MM",
    "9999-99-99T99:99:99+99:99": "YYYY-MM-DDTHH:MM:SS+HH:MM",
    "9999-99-99 99:99:99-99:99": "YYYY-MM-DD HH:MM:SS-HH:MM",
    "9999-99-99T99:99:99-99:99": "YYYY-MM-DDTHH:MM:SS-HH:MM",
}

# A start time in a zone at least this far from Zurich tells the two readings
# apart; closer, they put the same activity in the same part of the day.
FAR_HOURS = 3
WORKING_DAY = range(7, 20)   # 07:00 to 19:59 local
MIN_FAR_ROWS = 5             # fewer than this, and no verdict is given
CLEAR_MARGIN = 0.2           # one reading must fit this much better


def _text(value) -> str:
    text = str(value).strip() if value is not None else ""
    return "" if text.lower() in {"", "nan", "nat", "none", "null"} else text


def shape(raw: str) -> str:
    """The value's format, by the shape of its digits."""
    digits = re.sub(r"\d", "9", raw)
    digits = re.sub(r"(:99)\.9+", r"\1", digits)   # fractional seconds
    return SHAPE_NAMES.get(digits, digits)


def written_clock(raw: str):
    """The date and time as written, ignoring any zone, or None."""
    for fmt in SOURCE_DATE_FORMATS:
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            continue
    try:
        stamp = pd.Timestamp(raw)
    except Exception:
        return None
    if stamp is pd.NaT:
        return None
    return stamp.tz_localize(None).to_pydatetime() if stamp.tz is not None else stamp.to_pydatetime()


def _zone(name: str):
    if "/" not in name:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None


@dataclass
class FieldStats:
    rows: int = 0
    blank: int = 0
    unreadable: int = 0
    date_only: int = 0
    timed: int = 0
    shapes: Counter = field(default_factory=Counter)
    examples: dict = field(default_factory=dict)
    unreadable_values: list = field(default_factory=list)

    def add(self, raw: str):
        self.rows += 1
        if not raw:
            self.blank += 1
            return
        name = shape(raw)
        self.shapes[name] += 1
        self.examples.setdefault(name, raw)
        parsed = parse_source_date(raw)
        if parsed is pd.NaT:
            self.unreadable += 1
            if raw not in self.unreadable_values and len(self.unreadable_values) < 5:
                self.unreadable_values.append(raw)
            return
        if (parsed.hour, parsed.minute) == (0, 0):
            self.date_only += 1
        else:
            self.timed += 1


@dataclass
class ZoneStats:
    """Start times in one far-away zone, under the two readings."""

    rows: int = 0
    as_zurich: int = 0   # in the local working day if the export is the instant
    as_typed: int = 0    # in the local working day if it is the local time as typed
    # The start on the Zurich clock: what a planner saw in the form, and so
    # what "typed locally" reads as the local time. Not the digits as written
    # -- the export writes UTC, which nobody typed.
    zurich_hours: Counter = field(default_factory=Counter)
    # Starts outside the local working day on the Zurich-clock reading, by
    # channel: an email or an intranet post goes out at 05:00 New York time
    # when the organisation publishes it at 10:00 Zurich; a town hall does not.
    off_hours_channels: Counter = field(default_factory=Counter)
    offset: float = 0.0


def _lean(rows: int, as_zurich: int, as_typed: int) -> str:
    """Which reading fits: "zurich", "typed", or "unclear"."""
    if rows < MIN_FAR_ROWS:
        return "unclear"
    if (as_zurich - as_typed) / rows >= CLEAR_MARGIN:
        return "zurich"
    if (as_typed - as_zurich) / rows >= CLEAR_MARGIN:
        return "typed"
    return "unclear"


LEAN_TEXT = {"zurich": "Zurich clock", "typed": "typed locally", "unclear": "--"}


@dataclass
class Result:
    fields: dict = field(default_factory=dict)            # list -> field -> FieldStats
    end_before_start: Counter = field(default_factory=Counter)
    zones: dict = field(default_factory=dict)             # zone -> ZoneStats
    hours: dict = field(default_factory=lambda: {f: Counter() for f in SYSTEM_FIELDS})
    hidden_excluded: int = 0

    def far_totals(self):
        rows = sum(z.rows for z in self.zones.values())
        return (rows, sum(z.as_zurich for z in self.zones.values()),
                sum(z.as_typed for z in self.zones.values()))

    def verdict(self) -> str:
        """"zurich" (the page reads them right), "typed" (it shifts them), or "unclear"."""
        return _lean(*self.far_totals())


def read_raw(path: Path) -> pd.DataFrame:
    """The date, zone and hide columns, under their output names, as text."""
    frame = read_csv_auto(path)
    frame.columns = [c.strip() for c in frame.columns]
    frame = frame.drop(columns=[c for c in frame.columns if _is_noise_col(c)])
    wanted = {name for name, _ in DATE_FIELDS} | {"time_zone", "channel", HIDE_COLUMN}
    names = {col: out for col, out in match_columns(frame.columns).items() if out in wanted}
    frame = frame[list(names)].rename(columns=names)
    for col in frame.columns:
        frame[col] = frame[col].map(_text)
    if HIDE_COLUMN in frame.columns:
        frame[HIDE_COLUMN] = frame[HIDE_COLUMN].map(is_hidden_value)
    if "time_zone" in frame.columns:
        frame["time_zone"] = frame["time_zone"].map(lambda v: _text(map_time_zone(parse_sp_lookup(v))))
    if "channel" in frame.columns:
        frame["channel"] = frame["channel"].map(lambda v: _text(parse_sp_lookup(v)))
    return frame


def _add_zone(result: Result, raw: str, zone_name: str, channel: str = ""):
    zone = _zone(zone_name)
    instant = parse_source_date(raw)
    if zone is None or instant is pd.NaT:
        return
    if (instant.hour, instant.minute) == (0, 0):
        return
    local = instant.tz_convert(zone)
    offset = (local.utcoffset() - instant.utcoffset()).total_seconds() / 3600
    if abs(offset) < FAR_HOURS:
        return
    stats = result.zones.setdefault(zone.key, ZoneStats(offset=offset))
    stats.rows += 1
    in_day = local.hour in WORKING_DAY
    stats.as_zurich += in_day
    stats.as_typed += instant.hour in WORKING_DAY
    stats.zurich_hours[instant.hour] += 1
    if not in_day:
        stats.off_hours_channels[channel or "(no channel)"] += 1


def collect(files: dict) -> Result:
    result = Result()
    for key in LISTS:
        path = files.get(key)
        if path is None:
            continue
        frame, excluded = exclude_hidden(read_raw(path), path.name)
        result.hidden_excluded += excluded
        per_field = result.fields[key] = {}
        for name, _label in DATE_FIELDS:
            if name not in frame.columns:
                continue
            stats = per_field[name] = FieldStats()
            for raw in frame[name]:
                stats.add(raw)
        for name in SYSTEM_FIELDS:
            for raw in frame.get(name, ()):
                written = written_clock(raw) if raw else None
                if written is not None:
                    result.hours[name][written.hour] += 1
        if {"start_date", "end_date"} <= set(frame.columns):
            starts = frame["start_date"].map(parse_source_date)
            ends = frame["end_date"].map(parse_source_date)
            result.end_before_start[key] = int(sum(
                1 for s, e in zip(starts, ends) if s is not pd.NaT and e is not pd.NaT and e < s))
        if {"start_date", "time_zone"} <= set(frame.columns):
            channels = frame["channel"] if "channel" in frame.columns else [""] * len(frame)
            for raw, zone_name, channel in zip(frame["start_date"], frame["time_zone"], channels):
                if raw:
                    _add_zone(result, raw, zone_name, channel)
    return result


def _pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.0f}%" if whole else "--"


def report_formats(result: Result) -> None:
    rows = []
    for key, per_field in result.fields.items():
        for name, label in DATE_FIELDS:
            stats = per_field.get(name)
            if stats is None:
                rows.append((LISTS[key], label, "--", "no such column", "", "", ""))
                continue
            formats = "; ".join(f"{shape_name} ({n})" for shape_name, n in stats.shapes.most_common())
            rows.append((LISTS[key], label, str(stats.rows), formats or "--",
                         _pct(stats.timed, stats.rows), _pct(stats.date_only, stats.rows),
                         str(stats.blank)))
    print_table("Formats per list and field",
                ["List", "Field", "Rows", "Formats (rows)", "With time", "Date only", "Blank"],
                rows, col_widths=[18, 12, 7, 44, 11, 11, 7])

    examples = {}
    for per_field in result.fields.values():
        for stats in per_field.values():
            for shape_name, raw in stats.examples.items():
                examples.setdefault(shape_name, raw)
    if examples:
        print_table("One example per format", ["Format", "As written"],
                    [(k, v) for k, v in sorted(examples.items())], col_widths=[32, 40])


def report_problems(result: Result) -> bool:
    """Unreadable values and backwards spans. True when every start date reads."""
    ok = True
    for key, per_field in result.fields.items():
        for name, label in DATE_FIELDS:
            stats = per_field.get(name)
            if stats is None or not stats.unreadable:
                continue
            if name == "start_date":
                ok = False
            log(f"{LISTS[key]} / {label}: {stats.unreadable} value(s) the pipeline cannot read"
                + (" -- these rows drop out of every report" if name == "start_date" else "") + ":")
            for raw in stats.unreadable_values:
                print(f"      {raw}")
    for key, n in result.end_before_start.items():
        if n:
            log(f"{LISTS[key]}: {n} activit{'y ends' if n == 1 else 'ies end'} before {'it starts' if n == 1 else 'they start'}"
                " -- the pages treat these as one day.")
    print()
    return ok


def report_clock(result: Result) -> None:
    print_banner("Which clock are the start times on?")
    rows = []
    for name, stats in sorted(result.zones.items(), key=lambda kv: -kv[1].rows):
        hours = ", ".join(f"{h:02d}h ({n})" for h, n in stats.zurich_hours.most_common(3))
        rows.append((name, f"{stats.offset:+.0f}h", str(stats.rows), hours,
                     _pct(stats.as_zurich, stats.rows), _pct(stats.as_typed, stats.rows),
                     LEAN_TEXT[_lean(stats.rows, stats.as_zurich, stats.as_typed)]))
    if rows:
        print_table(f"Start times in zones {FAR_HOURS}h or more from Zurich",
                    ["Zone", "vs Zurich", "Rows", "Zurich hours (top 3)",
                     "Zurich clock", "Typed locally", "Fits"],
                    rows, col_widths=[22, 11, 6, 36, 14, 15, 15])
        print_kv([("Zurich hours", "the start as the planner saw it in the form"),
                  ("Zurich clock", "share in the local working day "
                                   f"({WORKING_DAY.start:02d}:00-{WORKING_DAY.stop:02d}:00) if that is the moment"),
                  ("Typed locally", "share in the local working day if the planner typed local time"),
                  ("Fits", f"the reading that fits at least {CLEAR_MARGIN:.0%} better, "
                           f"from {MIN_FAR_ROWS} rows")])
        print()
    verdict = result.verdict()
    far, as_zurich, as_typed = result.far_totals()
    if verdict == "zurich":
        log(f"Verdict: the times are on the Zurich clock ({_pct(as_zurich, far)} fall in the local "
            f"working day, against {_pct(as_typed, far)} read as typed). "
            "The Week Ahead local times are right.")
    elif verdict == "typed":
        log(f"Verdict: the times look as typed in each activity's own zone ({_pct(as_typed, far)} "
            f"fall in the local working day that way, {_pct(as_zurich, far)} on the Zurich clock). "
            "The Week Ahead page shifts them -- the pipeline's reading has to change.")
    else:
        log(f"Verdict: unclear -- {far} timed start(s) in far-away zones"
            + (f", fewer than {MIN_FAR_ROWS} needed." if far < MIN_FAR_ROWS
               else ", and neither reading fits clearly better."))
    split = sorted(name for name, z in result.zones.items()
                   if _lean(z.rows, z.as_zurich, z.as_typed) not in ("unclear", verdict))
    if verdict != "unclear" and split:
        log(f"But not everywhere: {', '.join(split)} fit the other reading. "
            "The channels below say whether that is an error or a publication time.")
    print()
    off = [(name, z) for name, z in sorted(result.zones.items(), key=lambda kv: -kv[1].rows)
           if z.off_hours_channels]
    if off:
        print_table("Outside the local working day on the Zurich clock, by channel",
                    ["Zone", "Rows", "Channels (top 4)"],
                    [(name, f"{sum(z.off_hours_channels.values())} of {z.rows}",
                      "; ".join(f"{c} ({n})" for c, n in z.off_hours_channels.most_common(4)))
                     for name, z in off],
                    col_widths=[24, 14, 80])
        print_kv([("Read", "an email or intranet post goes out at the hour it is published, "
                           "wherever its zone; a town hall or an event at 04:00 local is a typing error")])
        print()


def report_system_hours(result: Result) -> None:
    peak = max((max(c.values()) for c in result.hours.values() if c), default=0)
    if not peak:
        return
    rows = []
    for hour in range(24):
        created, modified = result.hours["created"][hour], result.hours["modified"][hour]
        if created or modified:
            bar = "#" * max(1, round(30 * modified / peak)) if modified else ""
            rows.append((f"{hour:02d}:00", str(created), str(modified), bar))
    print_table("Created / Modified by hour, as written", ["Hour", "Created", "Modified", ""],
                rows, col_widths=[7, 9, 9, 32])
    print_kv([
        ("Why", "SharePoint sets these on save; most saves happen in Zurich office hours"),
        ("Zurich clock", "the rise starts around 07:00-08:00"),
        ("UTC", "the same rise one hour earlier in winter, two in summer"),
    ])
    print()


def report(result: Result) -> bool:
    report_formats(result)
    ok = report_problems(result)
    report_clock(result)
    report_system_hours(result)
    if result.hidden_excluded:
        log(f"{result.hidden_excluded} row(s) excluded (hide from public) and not measured here.")
    return ok


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", type=Path, default=None,
                        help="read the CSVs from this folder instead of the usual OneDrive/local discovery")
    args = parser.parse_args(argv)

    print_banner("CPLAN date check")
    if args.input is not None:
        if not args.input.is_dir():
            log(f"ERROR: not a folder: {args.input}")
            return 1
        input_dir = args.input
        log(f"Using input: {input_dir}")
    else:
        input_dir = find_input_dir()

    files = find_input_files(input_dir)
    if not any(key in files for key in LISTS):
        log("ERROR: no activity export found.")
        print_kv([("Input dir", str(input_dir))])
        print()
        return 1
    log("Reading: " + ", ".join(LISTS[k] for k in LISTS if k in files))
    print()
    return 0 if report(collect(files)) else 1


if __name__ == "__main__":
    sys.exit(main())
