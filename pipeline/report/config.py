"""The calendar report's configuration and its vocabulary.

Every criterion the report is built around -- start date, GEB/GEB-1 involvement,
audience size, strategic objectives, archived state -- is a hard filter: a row
that fails any of them is absent from every sheet. They live together in one
dataclass so there is a single place to look for "what is this workbook
covering", and they are validated here rather than at use, so a typo stops the
run instead of silently emptying the workbook.

The period is the one criterion that may be left open. Each bound stands alone:
`None` means "no bound on that side", so an unset pair covers every dated
activity and a lone `date_from` covers everything from that day on.
"""

from dataclasses import dataclass
from datetime import date

BAND_UNDER_1K = "< 1000"
BAND_1_10K = "1–10k"
BAND_10_50K = "10–50k"
BAND_50_100K = "50–100k"
BAND_OVER_100K = "> 100k"
BAND_UNKNOWN = "Unknown"

# In ascending order of size. The two largest are what "large audience" means
# on the Executive Summary and the Audience sheet.
AUDIENCE_BANDS = (BAND_UNDER_1K, BAND_1_10K, BAND_10_50K, BAND_50_100K, BAND_OVER_100K)
LARGE_AUDIENCE_BANDS = (BAND_50_100K, BAND_OVER_100K)

# Every band plus Unknown, in reading order. This is a partition of the
# portfolio -- each activity lands in exactly one -- which is what lets the
# calendar's audience block carry a genuine vertical SUM.
AUDIENCE_BAND_ORDER = AUDIENCE_BANDS + (BAND_UNKNOWN,)

EXECUTIVES_CHOICES = frozenset({"any", "with", "without"})

# The two columns a membership list derives from the combined `executives`
# field. Named once here because three modules need to agree on them --
# `calendar_sheet` (which fields skip the "Not specified" catch-all and split
# on semicolons), `data` (which columns it computes), and `report_calendar`
# (which swaps them in for `executives` in `breakdown_fields` once a
# membership is loaded) -- and disagreement between two hardcoded copies would
# silently mislabel a header rather than crash.
EXECUTIVES_SPLIT = ("executives_geb", "executives_geb1")

# The third column, present only when the list names someone as BoD. The source
# field carries the Board of Directors too; without this column a Chairman
# would land in GEB-1 by elimination. Named once, read by every consumer.
EXECUTIVES_BOD = "executives_bod"


def split_fields(membership):
    """The columns a list splits the leadership field into, board first."""
    if membership is not None and membership.has_board:
        return (EXECUTIVES_BOD,) + EXECUTIVES_SPLIT
    return EXECUTIVES_SPLIT

# Reader-facing names for the fields a breakdown or crosstab can group by.
# `calendar_sheet` uses this for its block titles ("BY <TITLE>") and
# `ReportConfig.describe()` uses it for the Executive Summary's "Breakdown
# dimensions" row -- one map, so a field's display name cannot drift between
# the two the way two hardcoded copies would.
FIELD_TITLES = {
    "business_division": "BUSINESS DIVISION",
    "region": "REGION",
    "region_group": "REGION",
    "country": "COUNTRY",
    "executives": "GEB/GEB-1",
    # Present only when a membership list splits the field; the combined
    # title above is what a run without the list still shows.
    "executives_bod": "BoD",
    "executives_geb": "GEB",
    "executives_geb1": "GEB-1",
}

SHORT_NOTICE_DAYS = 7


@dataclass(frozen=True)
class ReportConfig:
    date_from: date = None
    date_to: date = None
    executives: str = "any"
    audience_bands: tuple = None
    include_unknown_audience: bool = True
    exclude_objectives: tuple = ()
    exclude_priorities: tuple = ()
    include_archived: bool = True
    detail_rows: bool = True
    breakdown_fields: tuple = ("business_division", "region_group", "country",
                               "executives")

    def __post_init__(self):
        if (self.date_from is not None and self.date_to is not None
                and self.date_from > self.date_to):
            raise ValueError(
                f"date_from ({self.date_from}) is after date_to ({self.date_to})"
            )
        if self.executives not in EXECUTIVES_CHOICES:
            raise ValueError(
                f"executives must be one of {sorted(EXECUTIVES_CHOICES)}, got {self.executives!r}"
            )
        if self.audience_bands is not None:
            if not self.audience_bands:
                raise ValueError(
                    "audience_bands must name at least one band; use None for all bands"
                )
            unknown = [b for b in self.audience_bands if b not in AUDIENCE_BANDS]
            if unknown:
                raise ValueError(
                    f"unknown audience band(s): {unknown}. Known bands: {list(AUDIENCE_BANDS)}"
                )
        blank = [p for p in self.exclude_objectives if not str(p).strip()]
        if blank:
            raise ValueError(
                "exclude_objectives must not contain a blank prefix -- a blank "
                "matches every objective and would empty the report. Use () to "
                "exclude nothing."
            )
        for value in self.exclude_priorities:
            if not isinstance(value, int) or isinstance(value, bool):
                raise ValueError(
                    f"exclude_priorities takes the leading numbers only, e.g. (4,); "
                    f"got {value!r}"
                )
        if not self.breakdown_fields:
            raise ValueError("breakdown_fields must name at least one field")

    def covers(self, start, end=None):
        """Does an activity's run touch the period? An unset bound excludes nothing.

        Overlap, not containment. An activity that starts in December and ends
        in February is running during both years and belongs in both reports;
        one that runs from before the period to after it is running throughout,
        even though neither of its dates falls inside. Testing the start date
        alone would hide both.

        No end date is treated as a point in time at the start. An end before
        the start is bad data the Data Quality sheet reports separately -- here
        the later of the two is used, so a typo cannot silently drop a row.
        """
        last = start if end is None else max(start, end)
        if self.date_from is not None and last < self.date_from:
            return False
        if self.date_to is not None and start > self.date_to:
            return False
        return True

    def period_label(self):
        """The period in words, for the Executive Summary."""
        if self.date_from is not None and self.date_to is not None:
            return f"{self.date_from.isoformat()} to {self.date_to.isoformat()}"
        if self.date_from is not None:
            return f"from {self.date_from.isoformat()}"
        if self.date_to is not None:
            return f"until {self.date_to.isoformat()}"
        return "all dates"

    def period_slug(self):
        """The period as a filename fragment: short enough to read in Explorer.

        Full calendar years shrink to their year numbers, because that is how a
        planner names them. Anything else spells out the dates rather than
        rounding to a year it does not actually cover.

        Never contains an underscore. The output filename joins name, slug and
        a `%Y_%m_%d` stamp with underscores, so a slug that used them too would
        blur the boundary: "..._2025_2026_08_03" could be a 2025 run stamped
        2026-08-03 or a 2025-2026 run stamped 08-03. Hyphens keep it readable
        both ways.
        """
        if self.date_from is None and self.date_to is None:
            return "all"
        if self.date_from is None:
            return f"until-{self.date_to.isoformat()}"
        if self.date_to is None:
            return f"from-{self.date_from.isoformat()}"
        starts_a_year = (self.date_from.month, self.date_from.day) == (1, 1)
        ends_a_year = (self.date_to.month, self.date_to.day) == (12, 31)
        if starts_a_year and ends_a_year:
            if self.date_from.year == self.date_to.year:
                return str(self.date_from.year)
            return f"{self.date_from.year}-{self.date_to.year}"
        return f"{self.date_from.isoformat()}-{self.date_to.isoformat()}"

    def describe(self):
        """Label/value pairs for the Executive Summary's REPORT section."""
        bands = "all" if self.audience_bands is None else ", ".join(self.audience_bands)
        return [
            ("Period", self.period_label()),
            ("GEB/GEB-1", self.executives),
            ("Audience bands", bands),
            ("Unknown audience band", "included" if self.include_unknown_audience else "excluded"),
            ("Excluded objectives",
             ", ".join(self.exclude_objectives) if self.exclude_objectives else "none"),
            ("Excluded priorities",
             ", ".join(str(p) for p in self.exclude_priorities)
             if self.exclude_priorities else "none"),
            ("Archived activities", "included" if self.include_archived else "excluded"),
            ("Activity detail rows", "on" if self.detail_rows else "off"),
            ("Breakdown dimensions", ", ".join(
                FIELD_TITLES.get(field, field.upper()) for field in self.breakdown_fields)),
        ]
