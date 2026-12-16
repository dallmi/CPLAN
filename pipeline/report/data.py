"""From the loaded CSV dataset to the report's scope.

Filters are applied in a fixed order and each step's removals are counted, so
the Executive Summary can say why a row is not in the file. A row removed by an
earlier filter is not counted again by a later one -- the figures are a
partition of what was read, not overlapping tallies.
"""

from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from pipeline.report.membership import BOARD, GEB
from pipeline.report import derive, regions
from pipeline.report import packs as packs_module
from pipeline.report.config import BAND_UNKNOWN
from pipeline.report.derive import PERSON_SEPARATOR, person_name, split_people, split_people_aligned
from pipeline.report.grid import build_grid

# The fields the studio requires, from analytics.js. Any of them the export did
# not carry is dropped from the denominator and reported as skipped, so a row is
# never capped below 100% by a field nothing could have filled. `time_zone` was
# the standing example -- present in the source but unmapped, so every activity
# looked as if it were missing a time zone; it is mapped now, and this stays
# general rather than naming it, because the next gap will be a different field.
COMPLETENESS_FIELDS_COMMON = (
    "activity_name", "channel", "priority", "strategic_objectives",
    "activity_description", "region", "start_date", "end_date", "time_zone",
    "lead", "lead_team",
)
COMPLETENESS_FIELDS_INTERNAL = COMPLETENESS_FIELDS_COMMON + (
    "target_audience", "audience", "business_division",
)

EXCLUSION_ORDER = (
    "no start date", "date window", "archived", "GEB/GEB-1", "audience band",
    "objectives", "priority",
)


@dataclass
class Scope:
    frame: pd.DataFrame
    grid: object
    rows_read: int
    excluded: dict
    source_files: list = field(default_factory=list)
    completeness_fields: list = field(default_factory=list)
    skipped_completeness_fields: list = field(default_factory=list)
    duplicates_removed: int = 0
    # Rows the source marked as not for general circulation, removed at load.
    # Distinct from `excluded` above, which is this report's own period and
    # region filtering: that one is a question the reader asked, this one is
    # an answer the reader is not entitled to.
    hidden_excluded: int = 0
    # How many of those name a GEB/GEB-1 executive and touch this report's
    # period: the one part of `hidden_excluded` a leadership reader can place.
    hidden_executives: int = 0
    # None when no membership list was supplied -- the state every machine
    # without the file is in, and the one that must render today's workbook.
    membership: object = None
    unmatched_members: int = 0
    # None when no pack export was supplied -- the state every machine that
    # syncs only the activity lists is in, and the one that must still render
    # today's pack.
    packs: object = None
    # How well the pack references resolved, over every row the export
    # carried rather than the rows that survived the filters. That is the
    # denominator `check_pack_link.py` measures on, and the one
    # `MIN_LINK_RATE` was established against; measuring a rate here over a
    # different set of rows and comparing it to that floor is a warning that
    # fires, or stays quiet, for reasons that have nothing to do with the link.
    pack_link: object = None
    # Activities per pack *before* the filters, so a pack showing zero in
    # scope can say whether it has zero overall. Those read very differently
    # to a planner and one number cannot carry both.
    pack_counts_all: object = None


def _is_blank(series):
    return series.isna() | (series.astype(str).str.strip().isin(["", "nan", "NaT"]))


def _column(frame, name, default=""):
    """The named column, or a full-length column of `default` if it is absent.

    A source export missing a column is a real shape, not a hypothetical one:
    `transform()` narrows the frame to the columns the CSV actually carried, so
    anything optional here may simply not exist. `frame.get(name, "")` looks
    like it defaults but returns the bare scalar `""`, which then silently
    misbehaves downstream -- `zip("", series)` yields nothing and the
    assignment raises on the length mismatch, `"" == "internal"` is a plain
    bool with no `.any()`. Always hand the callers a Series of the right
    length instead.
    """
    column = frame.get(name)
    if column is None:
        return pd.Series([default] * len(frame), index=frame.index)
    return column


def _people_with_emails(bod_geb, bod_geb_email):
    """(display name, email) for each person in one row's `bod_geb`, in source
    order.

    Takes the two raw cell values directly rather than a row, so callers reach
    them the same way every other derivation here does -- through `_column`,
    which stands in for a column the source did not carry -- instead of a
    per-row `.get()`.

    The email column is written one slot per person by the ETL. Where the two
    counts disagree -- a hand-edited export, a mixed rich-text and person-picker
    history -- no alignment can be trusted, so every email is dropped and the
    names carry the match alone. Silently guessing an offset would attribute
    one person's address to another.
    """
    names = [person_name(part) for part in split_people(bod_geb)]
    emails = split_people_aligned(bod_geb_email)
    if len(emails) != len(names):
        emails = [""] * len(names)
    return list(zip(names, emails))


def _completeness(frame, fields):
    """Percentage of required fields that carry a value, per row."""
    if not fields:
        return pd.Series([100] * len(frame), index=frame.index)
    filled = pd.Series(0, index=frame.index)
    for name in fields:
        filled += (~_is_blank(frame[name])).astype(int)
    return (filled / len(fields) * 100).round().astype(int)


def _missing(frame, fields):
    """Which of `fields` are blank, per row, as a tuple in field order.

    The other half of `_completeness`, over the same field list: a score below
    100 with no field named would send a reader looking for a gap that the
    page cannot show them.
    """
    blank = {name: _is_blank(frame[name]) for name in fields}
    return pd.Series(
        [tuple(name for name in fields if blank[name].iloc[i])
         for i in range(len(frame))],
        index=frame.index, dtype=object)


def _resolve_window(days, config, ends=()):
    """The first and last day the time axis has to reach.

    A bound the run asked for is kept even when no activity reaches it: asking
    for 2026 means seeing all of 2026, empty weeks included. Only where the run
    named no bound does the axis take its edge from the data. With neither a
    bound nor a dated row there is nothing to span, so the axis falls back to
    the current week and the sheets come out empty rather than column-less.

    `ends` widens the upper edge to the last day anything is still RUNNING, and
    it is not an embellishment: the period is an overlap test, so an activity
    outliving the last start date is running in weeks the axis would otherwise
    not have. Every week-shaped answer is clamped to this axis, so those weeks
    did not merely look empty -- they had no row at all, and the tail of every
    long run was dropped without a trace. Starts alone cannot fix it: the last
    activity to start is regularly not the last one to finish.
    """
    first, last = config.date_from, config.date_to
    if days:
        # The lower edge widens to reach every surviving row. Under the period's
        # overlap rule an activity can start before the window and still be in
        # scope, and the calendar guarantees a column for every activity it
        # lists -- `build_calendar` asserts exactly that.
        first = min(days) if first is None else min(first, min(days))
        last = max(days) if last is None else max(last, max(days))
    if ends:
        # Only the upper edge. An end is never earlier than its own start
        # except as bad data, which `covers` already resolves by taking the
        # later of the two -- so a typo cannot drag the axis backwards here.
        latest = max(ends)
        last = latest if last is None else max(last, latest)
    if first is None and last is None:
        first = last = date.today()
    return first or last, last or first


def _hidden_executives(load, config):
    """Hidden activities with an executive in the period, as a number only."""
    rows = load.hidden_rows
    if rows is None or rows.empty:
        return 0
    starts, ends = (
        pd.to_datetime(_column(rows, name, default=None), errors="coerce").dt.date.astype(object)
        for name in ("start_date", "end_date"))
    return sum(
        1 for start, end, people in zip(starts, ends, _column(rows, "bod_geb"))
        if not pd.isna(start) and derive.has_executives(people)
        and config.covers(start, None if pd.isna(end) else end))


def build_scope(load, config, membership=None, pack_load=None):
    frame = load.frame
    rows_read = len(frame)
    excluded = {key: 0 for key in EXCLUSION_ORDER}
    pack_frame = pack_load.frame if pack_load is not None else None
    # Resolved first, before anything counts or filters: the pack an activity
    # belongs to is the pack field where it names one and the tracking ID's
    # segment where it does not, and every figure below has to be about the
    # same column or the file disagrees with itself.
    frame = packs_module.resolve(frame, pack_frame)
    # Counted on the unfiltered frame, before any filter has run.
    pack_counts_all = (packs_module.activity_counts(
        frame, pack_frame, packs_module.RESOLVED_COLUMN)
        if pack_frame is not None else None)
    # Measured on the unfiltered frame too, and for the same reason the floor
    # it is compared against was: `check_pack_link.py` scores every row the
    # export carries, and `MIN_LINK_RATE` is that measurement's floor. A rate
    # over in-scope rows only would be compared against a floor established
    # over all of them -- silent through a real breakage whenever the filters
    # happen to keep the well-linked rows, and crying wolf whenever they keep
    # the badly-linked ones. Neither failure looks like a filter question from
    # the log line, which is what makes it worth stating here.
    pack_link = (packs_module.link(frame, pack_frame)
                 if pack_frame is not None else None)

    source_files = [
        (key, path.name) for key, path in sorted(load.files.items())
    ]

    if frame.empty:
        return Scope(frame=frame, grid=build_grid(*_resolve_window([], config)),
                     rows_read=0, excluded=excluded,
                     source_files=source_files,
                     duplicates_removed=load.duplicates_removed,
                     hidden_excluded=load.hidden_excluded,
                     hidden_executives=_hidden_executives(load, config),
                     membership=membership,
                     packs=pack_frame,
                     pack_link=pack_link,
                     pack_counts_all=pack_counts_all)

    frame = frame.copy()
    # pandas 3: `.dt.date` on a column that is entirely NaT returns dtype
    # datetime64[s] instead of the usual object dtype of date/NaT values (the
    # element-wise conversion is skipped when there is nothing to convert). If
    # a later filter then empties the frame while that dtype is still
    # datetime64, `.apply()` on the empty slice preserves it, and `.sum()` on
    # an empty DatetimeArray raises TypeError -- it does not support that
    # reduction. Casting to object here keeps the column's dtype stable
    # (and NaT-safe) regardless of how many rows are missing a start date.
    frame["start_day"] = pd.to_datetime(
        frame["start_date"], errors="coerce"
    ).dt.date.astype(object)

    def drop(mask, reason):
        nonlocal frame
        removed = int(mask.sum())
        if removed:
            excluded[reason] += removed
            frame = frame[~mask].copy()

    drop(frame["start_day"].isna(), "no start date")
    # The period is an overlap test, so it needs the end date too. An export
    # without one is a real shape; every row then reads as a point in time.
    frame["end_day"] = pd.to_datetime(
        _column(frame, "end_date", default=None), errors="coerce"
    ).dt.date.astype(object)
    # A plain loop over two columns, not `.apply(axis=1)`: that builds a Series
    # per row, and this runs once per activity on every run.
    covered = pd.Series(
        [config.covers(start, end if end == end else None)
         for start, end in zip(frame["start_day"], frame["end_day"])],
        index=frame.index)
    drop(~covered, "date window")

    # The axis is settled here, on the rows the period let through. The filters
    # below narrow *who* appears, not *when* the report is about; letting them
    # move the time axis would make it shift for surprising reasons.
    grid = build_grid(*_resolve_window(
        list(frame["start_day"]), config,
        [day for day in frame["end_day"] if day is not None and day == day]))

    if not config.include_archived and "is_archived" in frame.columns:
        drop(frame["is_archived"].fillna(False).astype(bool), "archived")

    # One derivation feeds both: the names shown on the sheets and the yes/no
    # the filters and shares count. Deriving the flag from the normalised list
    # rather than from the raw field means the two cannot disagree about a row.
    frame["executives"] = _column(frame, "bod_geb").apply(derive.executive_names)
    frame["has_executives"] = frame["executives"] != ""

    # The other half of the leadership pair: the source's separate "other
    # executives" field. Same derivation, a different source field -- the two
    # never mix, and the `executives` filter above deliberately still means
    # `bod_geb` only.
    frame["senior_executives"] = (
        _column(frame, "other_executives").apply(derive.executive_names))
    if config.executives == "with":
        drop(~frame["has_executives"], "GEB/GEB-1")
    elif config.executives == "without":
        drop(frame["has_executives"], "GEB/GEB-1")

    # `audience` now carries the source's "Estimated audience size", which is
    # what it was always meant to hold; the source's own "Audience" column is a
    # different field and lands in `audience_type` (see process_cplan's
    # COLUMN_MAP). The external export has no size column at all, so external
    # rows band as Unknown -- honestly, rather than by reading the wrong field.
    frame["audience_band"] = _column(frame, "audience").apply(derive.audience_band)
    if config.audience_bands is not None:
        allowed = set(config.audience_bands)
        if config.include_unknown_audience:
            allowed.add(BAND_UNKNOWN)
        drop(~frame["audience_band"].isin(allowed), "audience band")

    if config.exclude_objectives:
        drop(
            _column(frame, "strategic_objectives").apply(
                lambda value: derive.only_excluded_objectives(
                    value, config.exclude_objectives)),
            "objectives",
        )

    if config.exclude_priorities:
        excluded_priorities = set(config.exclude_priorities)
        drop(
            _column(frame, "priority").apply(
                lambda value: derive.priority_number(value) in excluded_priorities),
            "priority",
        )

    # The source column mixes regions, countries and cities; these two resolve
    # it into the levels a planner works at. The raw value stays on the
    # Activities sheet as the audit trail.
    raw_region = _column(frame, "region")
    frame["region_group"] = raw_region.apply(regions.region_group)
    frame["country"] = raw_region.apply(regions.country_names)

    frame["week_index"] = frame["start_day"].apply(grid.week_index)
    frame["_quarter"] = [
        grid.quarter_of(grid.weeks[int(i)]) if i is not None and i == i else None
        for i in frame["week_index"]
    ]
    # No `priority_rank` column here: the one place the ranking is needed is the
    # Mix sheet's PRIORITY BY QUARTER block, which groups by the priority label
    # and so ranks the *label*, not the row (`table_sheets._priority_sort_key`).
    # A per-row column would be computed on every run and read by nothing.
    created = pd.to_datetime(_column(frame, "created", default=None), errors="coerce")
    start = pd.to_datetime(frame["start_date"], errors="coerce")
    frame["lead_time_days"] = (start - created).dt.days

    present = set(frame.columns)
    internal_fields = [f for f in COMPLETENESS_FIELDS_INTERNAL if f in present]
    external_fields = [f for f in COMPLETENESS_FIELDS_COMMON if f in present]
    skipped = sorted(set(COMPLETENESS_FIELDS_INTERNAL) - present)

    is_internal = _column(frame, "source_type") == "internal"
    completeness = pd.Series(0, index=frame.index, dtype=int)
    missing_fields = pd.Series([()] * len(frame), index=frame.index, dtype=object)
    if is_internal.any():
        completeness[is_internal] = _completeness(frame[is_internal], internal_fields)
        missing_fields[is_internal] = _missing(frame[is_internal], internal_fields)
    if (~is_internal).any():
        completeness[~is_internal] = _completeness(frame[~is_internal], external_fields)
        missing_fields[~is_internal] = _missing(frame[~is_internal], external_fields)
    frame["completeness"] = completeness
    frame["missing_fields"] = missing_fields

    # The GEB / GEB-1 split, when a membership list was supplied. Placed after
    # every filter above has run, so the split -- and the unmatched count it
    # feeds -- reflects only the rows the workbook actually shows; a row the
    # audience-band, objectives or priority filter later drops must not have
    # already counted its people as matched. Derived from the same normalised
    # names the blocks render, so a person cannot appear in a block under one
    # spelling and be matched under another.
    unmatched = 0
    if membership is not None:
        pairs = [
            _people_with_emails(bod_geb, bod_geb_email)
            for bod_geb, bod_geb_email in zip(
                _column(frame, "bod_geb"), _column(frame, "bod_geb_email"))
        ]
        # BoD only when the list names a board member: without that column a
        # run reads exactly as it did before the level column existed.
        if membership.has_board:
            frame["executives_bod"] = [
                PERSON_SEPARATOR.join(
                    name for name, email in people
                    if membership.level_of(name, email) == BOARD)
                for people in pairs
            ]
        frame["executives_geb"] = [
            PERSON_SEPARATOR.join(
                name for name, email in people if membership.level_of(name, email) == GEB)
            for people in pairs
        ]
        frame["executives_geb1"] = [
            PERSON_SEPARATOR.join(
                name for name, email in people if not membership.is_member(name, email))
            for people in pairs
        ]
        seen = [pair for people in pairs for pair in people]
        unmatched = membership.unmatched(seen)

    frame = frame.reset_index(drop=True)
    # Marked on the resolved column, not on the field: `pack_known` answers
    # "does the pack this activity belongs to exist", and after the chain that
    # is the resolved value. Left on the field it would report No for a row
    # the chain resolved cleanly through its tracking ID.
    frame = packs_module.mark(frame, pack_frame, packs_module.RESOLVED_COLUMN)
    return Scope(
        frame=frame, grid=grid, rows_read=rows_read, excluded=excluded,
        source_files=source_files,
        completeness_fields=sorted(set(internal_fields) | set(external_fields)),
        skipped_completeness_fields=skipped,
        duplicates_removed=load.duplicates_removed,
        hidden_excluded=load.hidden_excluded,
        hidden_executives=_hidden_executives(load, config),
        membership=membership,
        unmatched_members=unmatched,
        packs=pack_frame,
        pack_link=pack_link,
        pack_counts_all=pack_counts_all,
    )
