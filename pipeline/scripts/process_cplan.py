#!/usr/bin/env python3
"""
CPLAN Data Pipeline — CSV → DuckDB + Parquet → HTML Dashboard

Reads communication activity CSVs exported by Power Automate from SharePoint
Lists into a OneDrive sync folder, transforms and joins them, and writes a
DuckDB database plus Parquet files for the HTML dashboard.

Input priority:
  1. OneDrive sync folder: <OneDrive>/Projekte/CPLAN/Input/*.csv
  2. Local fallback:       pipeline/input/*.csv

Known input files:
  - InternalCommunicationActivities*.csv
  - ExternalCommunicationActivities*.csv

Usage:
    python pipeline/scripts/process_cplan.py                # process all input files
    python pipeline/scripts/process_cplan.py --preview      # read and print without saving
    python pipeline/scripts/process_cplan.py --full-refresh # delete DB and reprocess everything

Output:
    - data/cplan.db                        (DuckDB database)
    - output/communications.parquet        (combined + transformed data)

Prerequisites:
    pip install pandas duckdb pyarrow
"""

import csv
import html
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

import duckdb
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
PIPELINE_DIR = SCRIPT_DIR.parent          # scripts/ lives inside pipeline/
LOCAL_INPUT_DIR = PIPELINE_DIR / "input"
OUTPUT_DIR = PIPELINE_DIR / "output"
DB_PATH = PIPELINE_DIR / "data" / "cplan.db"

# Relative path inside OneDrive to the Power Automate output folder
ONEDRIVE_INPUT_DIR = Path("Projekte") / "CPLAN" / "Input"

# What the pipeline delivers is not an input to anything and is never read
# back, so none of it belongs beside the export. `Input` is the folder the
# pipeline reads from and holds the exports alone; everything a person opens,
# pastes or uploads lands under this one -- see `resolve_output_root`.
ONEDRIVE_OUTPUT_DIR = Path("Projekte") / "CPLAN" / "Output"

# Where the deliveries go when the operator says so: by `--out-dir` on the
# command that writes them, or by this variable for every command at once --
# which is how a scheduler points a whole job somewhere else with one setting.
OUTPUT_ROOT_ENV = "CPLAN_OUT_DIR"

# Known input files and their glob patterns
INPUT_FILES = {
    "internal": "InternalCommunicationActivities*.csv",
    "external": "ExternalCommunicationActivities*.csv",
    "internal_archive": "InternalCommunicationActivitiesArchive*.csv",
    "external_archive": "ExternalCommunicationActivitiesArchive*.csv",
    "packs": "CommunicationPacks*.csv",
    "internal_channels": "InternalChannels*.csv",
    "external_channels": "ExternalChannels*.csv",
    "clusters": "TrackingCluster*.csv",
}


def log(message):
    """Print timestamped log message."""
    timestamp = datetime.now().strftime("%H:%M:%S")
    print(f"  {timestamp}  {message}")


# ---------------------------------------------------------------------------
# Pretty-print helpers
# ---------------------------------------------------------------------------

def _box_top(width):
    return "┌" + "─" * width + "┐"

def _box_mid(width):
    return "├" + "─" * width + "┤"

def _box_bot(width):
    return "└" + "─" * width + "┘"

def _box_row(text, width):
    return "│" + text.ljust(width) + "│"

def _box_sep(widths, left="├", mid="┬", right="┤", fill="─"):
    return left + mid.join(fill * w for w in widths) + right

def print_banner(title):
    """Print a boxed banner."""
    w = 60
    print()
    print(_box_top(w))
    print(_box_row(f"  {title}", w))
    print(_box_bot(w))
    print()

def print_table(title, headers, rows, col_widths=None):
    """Print a clean formatted table with box-drawing characters."""
    if not rows:
        print(f"  {title}: (empty)")
        return

    # Auto-calculate widths
    if col_widths is None:
        col_widths = []
        for i, h in enumerate(headers):
            max_w = len(str(h))
            for row in rows:
                if i < len(row):
                    max_w = max(max_w, len(str(row[i])))
            col_widths.append(min(max_w + 2, 42))

    total_w = sum(col_widths) + len(col_widths) - 1

    print(f"  {title}")
    print("  " + _box_sep(col_widths, "┌", "┬", "┐"))

    # Header
    header_str = ""
    for i, h in enumerate(headers):
        header_str += str(h).center(col_widths[i])
        if i < len(headers) - 1:
            header_str += "│"
    print("  │" + header_str + "│")
    print("  " + _box_sep(col_widths, "├", "┼", "┤"))

    # Rows
    for row in rows:
        row_str = ""
        for i, val in enumerate(row):
            s = str(val)
            w = col_widths[i] if i < len(col_widths) else 20
            if len(s) > w - 2:
                s = s[:w - 3] + "…"
            row_str += f" {s}".ljust(w)
            if i < len(row) - 1:
                row_str += "│"
        print("  │" + row_str + "│")

    print("  " + _box_sep(col_widths, "└", "┴", "┘"))
    print()

def print_kv(pairs, indent=2):
    """Print key-value pairs aligned."""
    if not pairs:
        return
    max_k = max(len(str(k)) for k, v in pairs)
    for k, v in pairs:
        print(" " * indent + f"  {str(k).ljust(max_k)}  {v}")


# ---------------------------------------------------------------------------
# OneDrive discovery (reused from CampaignWe)
# ---------------------------------------------------------------------------

def find_onedrive_root():
    """Auto-detect the corporate OneDrive sync folder."""
    if sys.platform == "win32":
        home = Path.home()
        candidates = sorted(home.glob("OneDrive - *"), key=lambda p: p.name)
        if candidates:
            return candidates[0]
    else:
        # macOS / Linux: ~/Library/CloudStorage/OneDrive-*
        cloud = Path.home() / "Library" / "CloudStorage"
        if cloud.exists():
            candidates = sorted(cloud.glob("OneDrive-*"), key=lambda p: p.name)
            corp = [c for c in candidates if "person" not in c.name.lower()
                    and "persönlich" not in c.name.lower()]
            if corp:
                return corp[0]
            if candidates:
                return candidates[0]

    env_path = os.environ.get("OneDriveCommercial") or os.environ.get("OneDrive")
    if env_path:
        p = Path(env_path)
        if p.exists():
            return p

    return None


def find_input_dir():
    """Return the input directory: OneDrive first, then local fallback."""
    onedrive_root = find_onedrive_root()
    if onedrive_root:
        onedrive_dir = onedrive_root / ONEDRIVE_INPUT_DIR
        if onedrive_dir.exists():
            log(f"Using OneDrive input: {onedrive_dir}")
            return onedrive_dir
        else:
            log(f"OneDrive root found ({onedrive_root}) but {ONEDRIVE_INPUT_DIR} does not exist")

    LOCAL_INPUT_DIR.mkdir(parents=True, exist_ok=True)
    log(f"Using local fallback: {LOCAL_INPUT_DIR}")
    return LOCAL_INPUT_DIR


class OutputRootError(Exception):
    """A named output folder that is not there."""


def resolve_output_root(explicit=None, create=True):
    """The folder every delivery is written under, each in its own subfolder.

    Named first -- `explicit`, then `CPLAN_OUT_DIR` -- and a named folder must
    already exist. A typo would otherwise conjure a folder nobody looks in and
    report the run as clean; a scheduler that names one has created it.

    Unnamed, it is OneDrive's CPLAN `Output` when the CPLAN `Input` folder
    exists: Input is the evidence that the folder really syncs, so a sibling
    of it is safe to create. Without that evidence nothing is conjured and
    the checkout's `pipeline/output` is used. `create=False` is for a reader
    that only wants to know where a delivery would be.
    """
    named = explicit or os.environ.get(OUTPUT_ROOT_ENV, "").strip() or None
    if named:
        root = Path(named).expanduser()
        if not root.is_dir():
            raise OutputRootError(
                f"The output folder {root} does not exist. Create it, or name another "
                f"one (--out-dir / {OUTPUT_ROOT_ENV}).")
        return root
    onedrive_root = find_onedrive_root()
    if onedrive_root:
        if (onedrive_root / ONEDRIVE_INPUT_DIR).exists():
            target = onedrive_root / ONEDRIVE_OUTPUT_DIR
            if create:
                target.mkdir(parents=True, exist_ok=True)
            return target
        log(f"OneDrive root found ({onedrive_root}) but {ONEDRIVE_INPUT_DIR} does not exist, "
            f"so {ONEDRIVE_OUTPUT_DIR} is not created either")
    return OUTPUT_DIR


def find_input_files(input_dir):
    """Find all known input CSVs in the input directory.

    Returns dict: { "internal": Path, "external": Path, ... }
    Only includes files that actually exist. Picks the newest match per pattern.
    """
    found = {}
    table_rows = []
    for key, pattern in INPUT_FILES.items():
        matches = list(input_dir.glob(pattern))
        matches = [f for f in matches if not f.name.startswith("~$")]
        # Active patterns ("internal"/"external") would otherwise also match
        # the Archive files because of the trailing wildcard. Exclude them.
        if key in ("internal", "external"):
            matches = [f for f in matches if "Archive" not in f.name]
        if matches:
            newest = max(matches, key=lambda f: f.stat().st_mtime)
            found[key] = newest
            size_kb = newest.stat().st_size / 1024
            table_rows.append((key, newest.name, f"{size_kb:.0f} KB", "found"))
        else:
            table_rows.append((key, pattern, "—", "missing"))

    print_table("Input Files",
                ["Source", "File", "Size", "Status"],
                table_rows,
                col_widths=[22, 42, 10, 10])
    return found


# ---------------------------------------------------------------------------
# CSV reading
# ---------------------------------------------------------------------------

def read_csv_auto(path):
    """Read a CSV file, auto-detecting the delimiter."""
    with open(path, "r", newline="", encoding="utf-8-sig") as f:
        sample = f.read(8192)
    sniffer = csv.Sniffer()
    try:
        dialect = sniffer.sniff(sample, delimiters=",;\t|")
        sep = dialect.delimiter
    except csv.Error:
        sep = ","
    log(f"  Reading {path.name} (delimiter={repr(sep)})")
    return pd.read_csv(path, sep=sep)


# ---------------------------------------------------------------------------
# SharePoint field parsing
# ---------------------------------------------------------------------------

def decode_sp_column_name(name):
    """Decode SharePoint-encoded column names.

    SharePoint encodes special characters in internal column names:
      _x0020_ = space, _x0028_ = (, _x0029_ = ), _x0021_ = !,
      _x002f_ = /, _x002e_ = .
    """
    import re
    def _replace(m):
        return chr(int(m.group(1), 16))
    return re.sub(r"_x([0-9a-fA-F]{4})_", _replace, name)


# The characters no .xlsx may contain: the C0 control codes, minus tab, newline
# and carriage return. openpyxl refuses them outright rather than escaping them,
# so one stray byte anywhere in the source kills a whole report run and leaves
# no file behind at all.
ILLEGAL_XLSX_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


HIDE_COLUMN = "hide_from_public"

# What the export writes when the box was never ticked. Both forms occur in the
# real exports -- some rows carry FALSE, others are left empty -- and a parser
# handling only one of them would work on most rows and pass the rest straight
# through, which is the failure mode this whole field exists to prevent.
_NOT_HIDDEN = {"", "false", "0", "no", "n", "nan", "none", "nat"}


def is_hidden_value(val):
    """True when this cell means "hide from public".

    Anything unrecognised counts as hidden. The alternative fails open: a value
    nobody anticipated -- a renamed choice, a localised Yes, a note somebody
    typed into the column -- would publish the row it was meant to hold back,
    and that is the one error here that cannot be taken back once an export has
    left the machine.
    """
    if val is None:
        return False
    if isinstance(val, bool):
        return val
    # pd.isna raises on anything array-like, and a cell can be one after a
    # malformed row: a NaN check must not be the thing that kills the run.
    try:
        if pd.isna(val):
            return False
    except (TypeError, ValueError):
        pass
    return str(val).strip().lower() not in _NOT_HIDDEN


def strip_control_chars(val):
    """Remove control characters a spreadsheet cannot hold.

    They arrive from the source system as paste artefacts -- a vertical tab at
    the end of a title, a unit separator inside a name. Removed rather than
    replaced with a space: they carry no meaning worth preserving, and turning
    one into a space would silently alter values that are matched on elsewhere.
    """
    if not isinstance(val, str):
        return val
    return ILLEGAL_XLSX_CHARS.sub("", val)


def _strip_html(val):
    """Strip HTML tags and decode entities, returning plain text."""
    if not isinstance(val, str):
        return val
    text = re.sub(r"</p>", "\n", val)     # paragraph breaks → newline
    text = re.sub(r"<br\s*/?>", "\n", text)  # <br> → newline
    text = re.sub(r"<[^>]+>", "", text)  # strip remaining tags
    text = html.unescape(text)           # decode &amp; &nbsp; etc.
    text = re.sub(r"\s+", " ", text).strip()
    return text


# Person fields are joined with a semicolon, not a comma. A person picker's
# display names arrive as "Last, First", so a comma-joined pair of them is
# indistinguishable from four fragments -- and that ambiguity cannot be undone
# further downstream. A display name never contains a semicolon, which is also
# what the source itself uses when it writes several people into one cell.
PERSON_JOIN = "; "
SP_MULTI_PERSON_COLUMNS = {"bod_geb", "other_executives"}


def parse_sp_lookup(val, separator=", "):
    """Extract the Value from a SharePoint lookup/taxonomy JSON field.

    SharePoint Power Automate exports lookup columns as JSON:
      {"@odata.type": "...", "Id": 2, "Value": "Global Wealth"}
    or arrays of lookups:
      [{"Id": 1, "Value": "Email"}, {"Id": 2, "Value": "Intranet"}]
    or person fields with Claims identity:
      {"Claims": "i:0#.f|membership|john@corp.com", "DisplayName": "John"}

    Returns the extracted value(s) as a string, or the original value if
    not a JSON lookup.
    """
    if pd.isna(val) or val == "":
        return ""
    if not isinstance(val, str):
        return str(val)

    # Quick check — skip if it doesn't look like JSON
    stripped = val.strip()
    if not (stripped.startswith("{") or stripped.startswith("[")):
        return _strip_taxonomy_guid(stripped)

    try:
        parsed = json.loads(stripped)
    except (json.JSONDecodeError, TypeError):
        return val

    if isinstance(parsed, list):
        values = []
        for item in parsed:
            if isinstance(item, dict):
                values.append(_extract_sp_value(item))
            elif isinstance(item, str) and item.strip():
                values.append(item.strip())
        return separator.join(v for v in values if v)

    if isinstance(parsed, dict):
        return _extract_sp_value(parsed)

    return val


def _strip_taxonomy_guid(val):
    """Remove pipe-delimited GUIDs from SharePoint taxonomy values.

    Taxonomy fields often return "Label|<GUID>" e.g.:
      "FFEM - GWM EMEA|a686bf48-e358-4756-b907-..."
      "All|98cdf24c-ab69-472e-ada6-166e99a93a8d"
    """
    if "|" not in val:
        return val
    # GUID pattern: 8-4-4-4-12 hex chars
    parts = val.rsplit("|", 1)
    if len(parts) == 2 and re.match(
        r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$",
        parts[1].strip()
    ):
        return parts[0].strip()
    return val


def _extract_sp_value(obj):
    """Extract the most useful value from a single SP lookup object."""
    raw = ""
    # Person field
    if "DisplayName" in obj:
        raw = obj["DisplayName"]
    # Standard lookup / taxonomy
    elif "Value" in obj:
        raw = str(obj["Value"])
    # Fallback to Label (taxonomy)
    elif "Label" in obj:
        raw = obj["Label"]
    return _strip_taxonomy_guid(raw) if raw else ""


def _claims_email(obj):
    """The address inside one SharePoint person object, or ""."""
    if not isinstance(obj, dict):
        return ""
    if obj.get("Email"):
        return str(obj["Email"])
    claims = obj.get("Claims", "") or ""
    if "|membership|" in claims:
        return claims.split("|membership|")[-1]
    return ""


def parse_sp_person_email(val):
    """Extract the email from a single SharePoint person/Claims field.

    Claims format: "i:0#.f|membership|john@corp.com"

    Single-person fields only (`lead`, `author`). For a multi-person field use
    `parse_sp_person_emails`, which keeps one slot per person.
    """
    parsed = _parse_person_json(val)
    return _claims_email(parsed) if isinstance(parsed, dict) else ""


def parse_sp_person_emails(val, separator=PERSON_JOIN):
    """One email slot per person, aligned with the display names that
    `parse_sp_lookup` produces for the same field.

    `parse_sp_lookup`'s list branch drops any element whose display name comes
    back empty -- a person object with no DisplayName/Value/Label, or a bare
    string that turns out blank -- before joining the rest. Walking the list
    independently and emitting one slot per *element* would not track that: an
    element `parse_sp_lookup` drops leaves this one slot ahead, and the next
    person's address lands under the previous person's name.

    So this mirrors `parse_sp_lookup`'s element handling exactly -- same dict
    and bare-string branches -- pairing each element's display name with the
    email pulled from that same element, and only keeps the pairs whose name
    survived. Position N here is position N in `parse_sp_lookup`'s output
    because both apply the same filter to the same elements, not because both
    walk the same list length.

    Returns "" for a plain-text column: a rich-text source field is a real
    shape, and the caller falls back to matching on the name. Also returns ""
    when no surviving element carried an address, so "no emails at all" is one
    case rather than a string of empty separators.
    """
    parsed = _parse_person_json(val)
    if isinstance(parsed, dict):
        return _claims_email(parsed)
    if isinstance(parsed, list):
        pairs = []
        for item in parsed:
            if isinstance(item, dict):
                pairs.append((_extract_sp_value(item), _claims_email(item)))
            elif isinstance(item, str) and item.strip():
                pairs.append((item.strip(), ""))
        emails = [email for name, email in pairs if name]
        return "" if not any(emails) else separator.join(emails)
    return ""


def _parse_person_json(val):
    """The parsed JSON of a person field, or None when it is not JSON."""
    if pd.isna(val) or val == "":
        return None
    if not isinstance(val, str):
        return None
    stripped = val.strip()
    if not (stripped.startswith("{") or stripped.startswith("[")):
        return None
    try:
        return json.loads(stripped)
    except (json.JSONDecodeError, TypeError):
        return None


# ---------------------------------------------------------------------------
# Column mapping: SharePoint internal name -> clean output name
# ---------------------------------------------------------------------------

# Maps raw (SP-encoded) column names to clean output names.
# The values will be extracted via parse_sp_lookup where appropriate.
# Maps a decoded (human-readable) column label to a clean output name.
# Matching logic (in transform()):
#   1. Exact match on raw CSV column name
#   2. Exact match on decoded (SP hex → readable) column name
#   3. Decoded name starts with the label (handles SP suffixes like
#      "Business Division (some extra text)")
# Each CSV column maps to at most one output (first match wins,
# longest labels are tried first to keep it 1:1).
COLUMN_MAP = {
    "ID":                       "sp_id",
    "Tracking ID":              "tracking_id",
    "Tacking ID":               "tracking_id",
    "Title":                    "activity_name",
    "Activity":                 "activity_description",
    "Target audience":          "target_audience",
    "Extended audience":        "extended_audience",
    "Business Division":        "business_division",
    "Business Area":            "business_area",
    "Region":                   "region",
    "Channel":                  "channel",
    "Partner Team":             "partner_team",
    "Lead Team":                "lead_team",
    "Lead":                     "lead",
    "Start date":               "start_date",
    "End date":                 "end_date",
    "News digest":              "news_digest",
    "Time*zone":                "time_zone",
    "Priority":                 "priority",
    "Strategic Objectives":     "strategic_objectives",
    "Campaign":                 "campaign",
    "Campaign*LTID":            "campaign_ltid",
    "Communication pack:C":     "communication_pack_cpid",
    # The source's own "do not circulate" flag, and the only thing in the
    # export that says an activity is not for general circulation. Matched on
    # the prefix rather than in full: the encoded header reads
    # `Hide_x0020_from_x0020_public_x00...` and decodes to "Hide from public"
    # followed by a SharePoint suffix, so the exact internal name is neither
    # known here nor needed -- rule 4 of the matcher is `decoded.startswith`.
    "Hide from public":         "hide_from_public",
    # Despite the label, this column carries GEB *and* GEB-1 level people with
    # no marker saying which. Everything downstream must say "GEB/GEB-1".
    "BOD*GEB":                  "bod_geb",
    # The source's separate "other executives" list. It misspells "senior",
    # and the two lists carry it under names that differ by a trailing digit
    # (internal vs external), so this matches on "Other ... execut" rather than
    # on either spelling. Each export is transformed on its own, so one label
    # claiming one column per file is enough -- there is no cross-file clash.
    "Other*execut":             "other_executives",
    # The size goes to `audience`, which is the field the studio labels
    # "Estimated audience size" and the database has always had a column for.
    # It used to be fed from the source's own "Audience" column, which is a
    # different field entirely -- it reads "external" on every external row --
    # so every activity carried a size that was not one.
    #
    # A wildcard, not an exact label: exact matching is case-sensitive and the
    # source writes whatever case the column was created with. It sorts before
    # "Audience" (longest label first) so it claims its own column, and it
    # cannot steal "Extended audience", which does not start with "Estimated".
    "Estimated*audience":       "audience",
    "Communication pack":       "communication_pack",
    "Communication":            "communication_ref",
    "Created":                  "created",
    "Modified":                 "modified",
    "Author":                   "author",
    # Not a size. Kept under a name that says so, and deliberately absent
    # from the snapshot import's allowlist, so it stays out of the database
    # rather than overwriting the field above.
    "Audience":                 "audience_type",
}

# The source's time-zone list, translated to IANA zones.
#
# The labels are the legacy Java three-letter zone descriptions -- which is why
# the list reads "Pakistan Lahore Time" and "Near East Time" -- so most of this
# table is Java's own `ZoneId.SHORT_IDS`, read off rather than guessed. Three
# entries are not, because the activities using them say otherwise, and the
# rows outrank the label when they contradict it unambiguously:
#
#   - "Middle East Time - GMT+3:30" is Java's Tehran. All seven activities
#     using it sit in Abu Dhabi, which is GMT+4: the label was picked by its
#     name, not its offset. Tehran would have written that mistake down as
#     fact, so it maps where its rows are, alongside "Near East Time".
#   - "Puerto Rico and US Virgin Islands Time" is used twice, by New York.
#   - "Hong Kong, China, Taiwan Time" leads with Hong Kong, but its rows are
#     China first (1219) and the two zones are the same clock anyway.
#
# Everything else is translated literally, including "Eastern European Time",
# whose rows are Swiss-led but global ("All"): a lead team is not a place, and
# re-labelling 67 activities as Zurich would erase a distinction the source
# made. `pipeline/scripts/check_time_zones.py --context` is what these counts
# come from, and is how the next disagreement gets found.
#
# An unknown value passes through unchanged: nothing is lost, completeness
# still counts it as filled, and it shows up unmapped in that same check.
TIME_ZONE_MAP = {
    "European Central Time - GMT+1:00":                 "Europe/Zurich",
    "Greenwich Mean Time - GMT":                        "Europe/London",
    "Eastern European Time - GMT+2:00":                 "Europe/Athens",
    "Eastern Standard Time (America) - GMT-5:00":       "America/New_York",
    "Indiana Eastern Standard Time - GMT-5:00":         "America/Indiana/Indianapolis",
    "Central Standard Time (America) - GMT-6:00":       "America/Chicago",
    "Pacific Standard Time - GMT-8:00":                 "America/Los_Angeles",
    "Puerto Rico and US Virgin Islands Time - GMT-4:00": "America/New_York",
    "Brazil Eastern Time - GMT-3:00":                   "America/Sao_Paulo",
    "(Arabic) Egypt Standard Time - GMT+2:00":          "Africa/Cairo",
    "Eastern African Time - GMT+3:00":                  "Africa/Nairobi",
    "Middle East Time - GMT+3:30":                      "Asia/Dubai",
    "Near East Time - GMT+4:00":                        "Asia/Dubai",
    "Pakistan Lahore Time - GMT+5:00":                  "Asia/Karachi",
    "India Standard Time - GMT+5:30":                   "Asia/Kolkata",
    "Bangladesh Standard Time - GMT+6:00":              "Asia/Dhaka",
    "Vietnam Standard Time - GMT+7:00":                 "Asia/Ho_Chi_Minh",
    "Hong Kong, China, Taiwan Time - GMT+8:00":         "Asia/Shanghai",
    "Japan Standard Time - GMT+9:00":                   "Asia/Tokyo",
    "Australia Central Time - GMT+9:30":                "Australia/Darwin",
    "Australia Eastern Time - GMT+10:00":               "Australia/Sydney",
    "Solomon Standard Time - GMT+11:00":                "Pacific/Guadalcanal",
    "New Zealand Standard Time - GMT+12:00":            "Pacific/Auckland",
}


def _time_zone_key(value):
    """Case- and spacing-insensitive lookup key.

    The source writes the label whatever way the list entry was created, and a
    double space or a changed capital must not silently cost a translation --
    the value would pass through as a display name and look like a new zone.
    """
    return " ".join(str(value).split()).casefold()


_TIME_ZONE_BY_KEY = {_time_zone_key(label): zone for label, zone in TIME_ZONE_MAP.items()}


def map_time_zone(value):
    """The IANA zone for a source display name; the value unchanged when unknown."""
    if pd.isna(value):
        return value
    text = str(value).strip()
    if not text:
        return text
    return _TIME_ZONE_BY_KEY.get(_time_zone_key(text), text)


# Columns that contain SP lookup JSON and need Value extraction
#
# `time_zone` belongs here for the same reason as every other entry -- the
# source column is a lookup into a time-zone list, so it arrives as the
# expanded-reference JSON, not as the bare zone. Mapping it without listing it
# here was worse than leaving it unmapped: the ~130-character blob was handed
# to a `varchar(64)` column and PostgreSQL refused the INSERT, which ended the
# daily refresh before a single row was written. `parse_sp_lookup` passes a
# non-JSON value through untouched, so a plain "Europe/Zurich" still survives.
SP_LOOKUP_COLUMNS = {
    "target_audience", "extended_audience", "business_division",
    "business_area", "region", "channel", "lead", "lead_team",
    "partner_team", "priority", "strategic_objectives",
    "campaign", "campaign_ltid", "communication_pack_cpid", "bod_geb",
    "communication_ref", "communication_pack", "author", "audience",
    "audience_type", "other_executives", "time_zone",
}

# Columns where we also want to extract the email from Claims
SP_PERSON_COLUMNS = {"lead", "author"}

# Date columns (DD.MM.YYYY HH:MM format from SharePoint)
DATE_COLUMNS = {"start_date", "end_date", "created", "modified"}


# ---------------------------------------------------------------------------
# Transform
# ---------------------------------------------------------------------------

def match_columns(columns):
    """Which CSV column becomes which output field: {csv column: output name}.

    Each CSV column maps to at most one output. Longest labels are tried first
    so "Lead Team" matches before "Lead", "Communication pack" before
    "Communication", etc. Expects the noise columns to be dropped already.
    Shared by `transform()` and the checks that must read a column raw.
    """
    labels_sorted = sorted(COLUMN_MAP.keys(), key=len, reverse=True)
    rename_map = {}
    claimed_labels = set()  # labels already matched

    for col in columns:
        decoded = decode_sp_column_name(col).strip()
        for label in labels_sorted:
            if label in claimed_labels:
                continue
            # 1) Wildcard label "PREFIX*SUFFIX" — decoded must start with PREFIX
            #    and contain SUFFIX (e.g. "BOD*GEB")
            # 2) Exact match on raw name
            # 3) Exact match on decoded name
            # 4) Decoded name starts with label (handles SP suffixes)
            if "*" in label:
                prefix, suffix = label.split("*", 1)
                decoded_upper = decoded.upper()
                if decoded_upper.startswith(prefix.upper()) and suffix.upper() in decoded_upper:
                    rename_map[col] = COLUMN_MAP[label]
                    claimed_labels.add(label)
                    break
                continue
            if col == label or decoded == label or decoded.startswith(label):
                rename_map[col] = COLUMN_MAP[label]
                claimed_labels.add(label)
                break

    return rename_map


# The source's date formats, tried in this order before pandas may infer one.
SOURCE_DATE_FORMATS = ("%d.%m.%Y %H:%M", "%d.%m.%Y %H:%M:%S", "%d.%m.%Y")
STORED_ZONE = "Europe/Zurich"


def parse_source_date(val):
    """A source date as a Zurich timestamp, or NaT where it cannot be read.

    Formats seen: "DD.MM.YYYY HH:MM", ISO 8601 with tz
    ("2025-05-06 08:00:00+00:00"). A value without a zone is taken to be
    Zurich time already; one with a zone is converted to it.
    """
    if pd.isna(val) or not isinstance(val, str) or not val.strip():
        return pd.NaT
    s = val.strip()
    for fmt in SOURCE_DATE_FORMATS:
        try:
            dt = pd.Timestamp(datetime.strptime(s, fmt))
            # Naive → assume CET
            return dt.tz_localize(STORED_ZONE)
        except ValueError:
            continue
    # Fallback: let pandas infer (ISO 8601 etc.)
    try:
        dt = pd.Timestamp(s)
        if dt.tz is not None:
            return dt.tz_convert(STORED_ZONE)
        else:
            return dt.tz_localize(STORED_ZONE)
    except Exception:
        return pd.NaT


def transform(df, source_type):
    """Apply transformations to a raw DataFrame.

    1. Exact-match column names against COLUMN_MAP (raw + decoded variants)
    2. Extract values from SP lookup JSON fields
    3. Parse dates
    4. Tag with source type
    """
    # Strip whitespace from column names
    df.columns = [c.strip() for c in df.columns]

    # Drop noise columns before matching to reduce false positives
    drop_cols = [c for c in df.columns if _is_noise_col(c)]
    if drop_cols:
        df = df.drop(columns=drop_cols)
        log(f"  Dropped {len(drop_cols)} noise columns")

    log(f"  {len(df.columns)} columns after cleanup")

    rename_map = match_columns(df.columns)
    df = df.rename(columns=rename_map)

    # Keep only mapped columns + source_type, drop everything else
    keep = [c for c in rename_map.values() if c in df.columns]
    df = df[keep]

    log(f"  {len(df.columns)} columns mapped to output schema")

    # Before anything else touches the text: no control character survives into
    # a consumer. The report writes these values straight into cells and
    # openpyxl refuses such characters outright, killing a whole run over one
    # stray byte.
    #
    # First, not last, because `_strip_html` collapses `\s+` to a single space
    # and Python counts several of these codes as whitespace -- run afterwards,
    # it would find nothing to remove and leave "Name<VT>, Ada" reading as
    # "Name , Ada". The dtype test covers both object and pandas 3's dedicated
    # string dtype: a CSV read with `dtype=str` lands in the latter, so an
    # `== object` check silently matches nothing.
    for col in df.columns:
        if pd.api.types.is_object_dtype(df[col]) or pd.api.types.is_string_dtype(df[col]):
            df[col] = df[col].map(strip_control_chars)

    # To a real boolean before anything reads it, so no consumer has to know
    # what the export writes for "no" -- and so `exclude_hidden` can be a plain
    # mask rather than a second parser that might disagree with this one.
    if HIDE_COLUMN in df.columns:
        df[HIDE_COLUMN] = df[HIDE_COLUMN].map(is_hidden_value)

    # Strip HTML from rich text fields
    for col in ("activity_description", "bod_geb", "other_executives"):
        if col in df.columns:
            df[col] = df[col].apply(_strip_html)

    # Extract person emails BEFORE lookup parsing (which replaces JSON with
    # display names). Multi-person columns need the aligned variant: the
    # single-object parser returns "" for an array, which would leave the
    # leadership columns silently email-less.
    for col in SP_PERSON_COLUMNS:
        if col in df.columns:
            df[f"{col}_email"] = df[col].apply(parse_sp_person_email)
    for col in SP_MULTI_PERSON_COLUMNS:
        if col in df.columns:
            df[f"{col}_email"] = df[col].apply(parse_sp_person_emails)

    # Parse SP lookup JSON fields -> extract Value / DisplayName
    for col in SP_LOOKUP_COLUMNS:
        if col in df.columns:
            sep = PERSON_JOIN if col in SP_MULTI_PERSON_COLUMNS else ", "
            df[col] = df[col].apply(lambda v, s=sep: parse_sp_lookup(v, s))

    # Display name -> IANA zone. After the lookup parsing, which is what turns
    # the expanded reference into the display name this translates.
    if "time_zone" in df.columns:
        df["time_zone"] = df["time_zone"].apply(map_time_zone)

    # Parse dates — keep full datetime (date + time), convert to CET
    # Formats seen: "DD.MM.YYYY HH:MM", ISO 8601 with tz ("2025-05-06 08:00:00+00:00")
    CET = STORED_ZONE
    for col in DATE_COLUMNS:
        if col in df.columns:
            raw = df[col].copy()

            parsed = raw.apply(parse_source_date)
            if parsed.empty:
                # On zero rows, .apply() has nothing to infer a dtype from
                # and leaves the column as `object`, which breaks every
                # later `.dt` accessor use. Force the same tz-aware
                # datetime dtype a populated column would have gotten.
                parsed = pd.Series(
                    pd.DatetimeIndex([], tz=CET), index=parsed.index, name=col
                )
            df[col] = parsed

    # Boolean columns
    if "news_digest" in df.columns:
        df["news_digest"] = df["news_digest"].astype(str).str.upper().map(
            {"TRUE": True, "FALSE": False, "1": True, "0": False}
        )

    # Tag source
    df["source_type"] = source_type

    # Parse tracking_id into components
    # Format: CLUSTER-PACKNUM-YYMMDD-ACTNUM-CHANNEL
    # e.g.    QRREP-0000058-240709-0000060-EMI
    if "tracking_id" in df.columns:
        parts = df["tracking_id"].str.split("-", expand=True)
        if parts.shape[1] >= 5:
            df["tracking_cluster_id"] = parts[0]
            df["tracking_pack_number"] = parts[1]
            df["tracking_pub_date"] = parts[2]
            df["tracking_activity_number"] = parts[3]
            df["tracking_channel_abbr"] = parts[4]
            # Communication pack ID = cluster + pack number
            df["tracking_pack_id"] = parts[0] + "-" + parts[1]
        elif parts.shape[1] >= 1:
            # Partial tracking IDs — extract what we can
            df["tracking_cluster_id"] = parts[0]
            if parts.shape[1] >= 2:
                df["tracking_pack_number"] = parts[1]
                df["tracking_pack_id"] = parts[0] + "-" + parts[1]
            if parts.shape[1] >= 5:
                df["tracking_channel_abbr"] = parts[4]

    # Computed columns for executive dashboard
    if "start_date" in df.columns and "created" in df.columns:
        df["planning_lead_days"] = (
            df["start_date"] - df["created"]
        ).dt.total_seconds() / 86400
        df["planning_lead_days"] = df["planning_lead_days"].round(0).astype("Int64")

    if "start_date" in df.columns and "end_date" in df.columns:
        df["activity_duration_days"] = (
            df["end_date"] - df["start_date"]
        ).dt.total_seconds() / 86400
        df["activity_duration_days"] = df["activity_duration_days"].round(0).astype("Int64")

    if "start_date" in df.columns:
        valid = df["start_date"].notna()
        df.loc[valid, "quarter"] = (
            df.loc[valid, "start_date"].dt.year.astype(str)
            + "-Q"
            + df.loc[valid, "start_date"].dt.quarter.astype(str)
        )
        df.loc[valid, "year_month"] = df.loc[valid, "start_date"].dt.strftime("%Y-%m")

    return df


# ---------------------------------------------------------------------------
# DuckDB + Parquet output
# ---------------------------------------------------------------------------

def write_table(df, table_name, parquet_name, full_refresh=False):
    """Write a DataFrame to Parquet, DuckDB table, and JSON."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    # Parquet — delete stale file first to avoid "bad file descriptor" on Windows
    # (DuckDB or OneDrive sync can hold the old file open)
    parquet_path = OUTPUT_DIR / f"{parquet_name}.parquet"
    if parquet_path.exists():
        try:
            parquet_path.unlink()
        except OSError:
            import time, gc
            gc.collect()
            time.sleep(0.5)
            parquet_path.unlink()
    df.to_parquet(parquet_path, index=False)

    # DuckDB
    if full_refresh and DB_PATH.exists():
        pass

    con = duckdb.connect(str(DB_PATH))
    try:
        # Always recreate: positional INSERT against a stale schema breaks
        # when the CSV column order shifts between exports (channel landing
        # in start_date slot etc.).
        con.execute(f"CREATE OR REPLACE TABLE {table_name} AS SELECT * FROM read_parquet(?)",
                    [str(parquet_path)])

        row_count = con.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0]
        schema = con.execute(f"DESCRIBE {table_name}").fetchall()
    finally:
        con.close()

    # JSON for HTML dashboard
    json_path = OUTPUT_DIR / f"{parquet_name}.json"
    json_df = df.copy()
    for col in json_df.select_dtypes(include=["datetime64", "datetimetz"]).columns:
        json_df[col] = json_df[col].astype(str)
    payload = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "row_count": len(json_df),
        "columns": list(json_df.columns),
        "rows": json_df.to_dict(orient="records"),
    }
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, default=str)

    # Summary output
    parquet_kb = parquet_path.stat().st_size / 1024
    json_kb = json_path.stat().st_size / 1024

    print_table(
        f"Output: {table_name} ({row_count} rows, {len(schema)} columns)",
        ["Column", "Type", "Non-Null", "Sample"],
        [
            (
                col_name,
                col_type,
                str(df[col_name].notna().sum()) if col_name in df.columns else "—",
                str(df[col_name].dropna().iloc[0])[:30]
                    if col_name in df.columns and df[col_name].notna().any() else "—",
            )
            for col_name, col_type, *_ in schema
        ],
        col_widths=[30, 16, 10, 32],
    )
    print_kv([
        ("Parquet", f"{parquet_path.name}  ({parquet_kb:.0f} KB)"),
        ("JSON", f"{json_path.name}  ({json_kb:.0f} KB)"),
        ("DuckDB", f"{DB_PATH.name} → {table_name}"),
    ])


PACKS_COLUMN_MAP = {
    "LTID":                     "cpid",
    "Business Division":        "business_division",
    "Region":                   "region",
    "Campaing":                 "lead",
    "Campaign":                 "lead",
    "Lead Team":                "lead_team",
    "Lead team":                "lead_team",
    "Objective":                "strategic_objective",
    "Start date":               "start_date",
    "Date of launch":           "launch_date",
    "Long Term":                "communication_pack_lookup",
    "Brief":                    "short_description",
    "Partner team":             "partner_team",
    "Partner Team":             "partner_team",
    "Created":                  "created",
    "Modified":                 "modified",
    # The pack's own identity. Absent from this map until the pack list was
    # sourced as an entity rather than counted through the activities, which
    # is why a pack could be sized but never named.
    #
    # These two names come from a real export, not from the form's field
    # labels. The first attempt used the labels -- `Name of communication
    # pack` and `Tracking cluster` -- and neither matched anything, so
    # `pack_name` and `tracking_cluster` stayed empty in every row of
    # `07-packs.csv` while every test passed against a fixture built from the
    # same guess. `check_pack_link.py` is what surfaced it.
    #
    # `Title` is the pack's name, the same label the activity lists use for
    # theirs. `cluser` is the source's own typo, kept verbatim for the reason
    # `Tacking ID` and `Other seinor executives` are kept above: a map entry
    # is a quotation of the export, not a correction of it.
    "Title":                    "pack_name",
    "Tracking cluser":          "tracking_cluster",
    "End date":                 "end_date",
}

PACKS_LOOKUP_COLUMNS = {
    "business_division", "region", "lead", "lead_team",
    "strategic_objective", "communication_pack_lookup",
    "partner_team", "tracking_cluster",
}

PACKS_PERSON_COLUMNS = {"lead"}

PACKS_DATE_COLUMNS = {"start_date", "end_date", "launch_date", "created", "modified"}

PACKS_HTML_COLUMNS = {"short_description"}


def resolve_pack_columns(columns):
    """Match pack-export columns against `PACKS_COLUMN_MAP`: decode, then
    longest-label-first, one label claimed by at most one column.

    Returns `{raw_column: output_label}` for every column that matched; a
    column absent from the result matched no label. `columns` is expected to
    already have noise companions (`#Id`, `#WssId`, `#Claims`, `@odata.type`)
    removed -- `transform_packs` drops those before calling this, and expects
    this to name only the columns that survive that step.

    Factored out of `transform_packs` so `check_pack_link.unmapped_columns`
    can call the exact rule the ETL renames by, instead of keeping a second
    copy that can silently drift from it. It once did: a column reported here
    as unmapped is now exactly a column the harmonised frame will not have.
    """
    labels_sorted = sorted(PACKS_COLUMN_MAP.keys(), key=len, reverse=True)
    claimed_labels = set()
    rename_map = {}

    for col in columns:
        decoded = decode_sp_column_name(col).strip()
        for label in labels_sorted:
            if label in claimed_labels:
                continue
            if col == label or decoded == label or decoded.startswith(label):
                rename_map[col] = PACKS_COLUMN_MAP[label]
                claimed_labels.add(label)
                break

    return rename_map


def transform_packs(df):
    """Transform CommunicationPacks CSV with explicit column mapping."""
    df.columns = [c.strip() for c in df.columns]

    # Drop noise columns
    drop_cols = [c for c in df.columns if _is_noise_col(c)]
    if drop_cols:
        df = df.drop(columns=drop_cols)
        log(f"  Dropped {len(drop_cols)} noise columns")

    log(f"  {len(df.columns)} columns after cleanup")

    rename_map = resolve_pack_columns(df.columns)
    df = df.rename(columns=rename_map)

    # Keep only mapped columns
    keep = [c for c in rename_map.values() if c in df.columns]
    df = df[keep]

    log(f"  {len(df.columns)} columns mapped to output schema")

    # Extract person emails before lookup parsing
    for col in PACKS_PERSON_COLUMNS:
        if col in df.columns:
            df[f"{col}_email"] = df[col].apply(parse_sp_person_email)

    # Parse SP lookup JSON fields
    for col in PACKS_LOOKUP_COLUMNS:
        if col in df.columns:
            df[col] = df[col].apply(parse_sp_lookup)

    # Strip HTML from rich text fields
    for col in PACKS_HTML_COLUMNS:
        if col in df.columns:
            df[col] = df[col].apply(_strip_html)

    # Parse dates with CET conversion
    CET = "Europe/Zurich"
    for col in PACKS_DATE_COLUMNS:
        if col in df.columns:
            raw = df[col].copy()

            def _parse_date(val):
                if pd.isna(val) or not isinstance(val, str) or not val.strip():
                    return pd.NaT
                s = val.strip()
                for fmt in ("%d.%m.%Y %H:%M", "%d.%m.%Y %H:%M:%S", "%d.%m.%Y"):
                    try:
                        dt = pd.Timestamp(datetime.strptime(s, fmt))
                        return dt.tz_localize(CET)
                    except ValueError:
                        continue
                try:
                    dt = pd.Timestamp(s)
                    if dt.tz is not None:
                        return dt.tz_convert(CET)
                    else:
                        return dt.tz_localize(CET)
                except Exception:
                    return pd.NaT

            df[col] = raw.apply(_parse_date)

    return df


def transform_channels(df):
    """Transform InternalChannels CSV.

    Keeps: ID -> channel_id, Title -> channel_name, field_1 -> channel_abbr.
    The channel_abbr matches the suffix after the last '-' in tracking_id.
    """
    df.columns = [c.strip() for c in df.columns]

    rename = {}
    for col in df.columns:
        lower = col.lower().strip()
        if lower == "id":
            rename[col] = "channel_id"
        elif lower == "title":
            rename[col] = "channel_name"
        elif lower == "field_1" or lower == "field 1":
            rename[col] = "channel_abbr"

    df = df.rename(columns=rename)
    keep = [c for c in ("channel_id", "channel_name", "channel_abbr") if c in df.columns]
    df = df[keep]

    log(f"  Channels: {len(df)} rows, columns: {list(df.columns)}")
    return df


def transform_clusters(df):
    """Transform TrackingCluster CSV.

    Keeps: ID -> cluster_id, Title -> cluster_name, Abbreviation -> cluster_abbr.
    The cluster_abbr matches tracking_cluster_id (e.g. QRREP).
    """
    df.columns = [c.strip() for c in df.columns]

    rename = {}
    for col in df.columns:
        lower = col.lower().strip()
        if lower == "id":
            rename[col] = "cluster_id"
        elif lower == "title":
            rename[col] = "cluster_name"
        elif lower == "abbreviation":
            rename[col] = "cluster_abbreviation"

    df = df.rename(columns=rename)
    keep = [c for c in ("cluster_id", "cluster_name", "cluster_abbreviation") if c in df.columns]
    df = df[keep]

    log(f"  Clusters: {len(df)} rows, columns: {list(df.columns)}")
    return df


# ---------------------------------------------------------------------------
# Pretty-print helpers for --preview
# ---------------------------------------------------------------------------

def _is_noise_col(col):
    """Check if a column should be dropped as noise (used by both transform and comparison)."""
    decoded = decode_sp_column_name(col).strip()
    return (
        "@odata.type" in col or "@odata.type" in decoded
        or col.endswith("#WssId") or decoded.endswith("#WssId")
        or col.endswith("#Id") or decoded.endswith("#Id")
        or col.endswith("#Claims") or decoded.endswith("#Claims")
    )


def print_column_comparison(raw_columns, files):
    """Print a comparison table of raw columns across input files."""
    sources = list(raw_columns.keys())

    # Filter noise columns (same logic as transform)
    clean_columns = {
        src: [c for c in cols if not _is_noise_col(c)]
        for src, cols in raw_columns.items()
    }

    # Match columns per source (same logic as transform)
    labels_sorted = sorted(COLUMN_MAP.keys(), key=len, reverse=True)
    # src -> { raw_col: clean_name or None }
    col_mapping = {}
    for src, cols in clean_columns.items():
        col_mapping[src] = {}
        claimed = set()
        for col in cols:
            decoded = decode_sp_column_name(col).strip()
            matched = None
            for label in labels_sorted:
                if label in claimed:
                    continue
                if "*" in label:
                    prefix, suffix = label.split("*", 1)
                    decoded_upper = decoded.upper()
                    if decoded_upper.startswith(prefix.upper()) and suffix.upper() in decoded_upper:
                        matched = COLUMN_MAP[label]
                        claimed.add(label)
                        break
                    continue
                if col == label or decoded == label or decoded.startswith(label):
                    matched = COLUMN_MAP[label]
                    claimed.add(label)
                    break
            col_mapping[src][col] = matched

    # Build display rows grouped by output name (mapped) or decoded name (unmapped).
    # This merges typo variants (e.g. "Tracking ID" / "Tacking ID") into one row.
    all_rows = {}  # display_key -> { "clean": str|None, sources: {src: raw_col} }
    for src, mappings in col_mapping.items():
        for col, clean in mappings.items():
            decoded = decode_sp_column_name(col).strip()
            key = clean if clean else decoded  # group by output name if mapped
            if key not in all_rows:
                all_rows[key] = {"clean": clean, "sources": {}}
            all_rows[key]["sources"][src] = col
            if clean:
                all_rows[key]["clean"] = clean

    # Sort: mapped columns first, then unmapped
    def sort_key(key):
        mapped = all_rows[key]["clean"] is not None
        return (0 if mapped else 1, key.lower())

    sorted_cols = sorted(all_rows.keys(), key=sort_key)

    # Build table rows
    table_rows = []
    mapped_count = 0
    unmapped_count = 0

    for key in sorted_cols:
        row = all_rows[key]
        clean = row["clean"] or ""

        presence = []
        for src in sources:
            presence.append("\u2713" if src in row["sources"] else "\u2014")

        if clean:
            mapped_count += 1
        else:
            unmapped_count += 1

        table_rows.append((key, clean, *presence))

    # Shorter display labels for readability
    display_labels = {
        "internal":         "INT",
        "external":         "EXT",
        "internal_archive": "INT arch",
        "external_archive": "EXT arch",
    }
    headers = ["Column", "Mapped To"] + [display_labels.get(s, s) for s in sources]
    col_widths = [28, 24] + [10] * len(sources)
    print_table("Column Comparison", headers, table_rows, col_widths)

    # Summary
    in_both = sum(1 for k in sorted_cols if len(all_rows[k]["sources"]) == len(sources))
    summary_pairs = [
        ("Total columns", str(len(sorted_cols))),
        ("In all files", str(in_both)),
    ]
    for src in sources:
        only = sum(1 for k in sorted_cols if set(all_rows[k]["sources"].keys()) == {src})
        total = sum(1 for k in sorted_cols if src in all_rows[k]["sources"])
        summary_pairs.append((f"{src} only", f"{only}  (total: {total})"))
    summary_pairs.append(("Mapped", str(mapped_count)))
    summary_pairs.append(("Unmapped (dropped)", str(unmapped_count)))
    print_kv(summary_pairs)
    print()


def print_data_preview(df, max_rows=20, title="DATA"):
    """Print a pretty preview of the transformed data."""
    # Per-column width overrides for schema sample values
    SAMPLE_WIDTHS = {
        "lead": 42, "lead_team": 42, "lead_email": 42,
        "activity_name": 42, "channel": 32,
        "start_date": 22, "end_date": 22, "launch_date": 22,
        "short_description": 42,
    }

    # Schema table
    schema_rows = []
    for col in df.columns:
        dtype = str(df[col].dtype)
        non_null = df[col].notna().sum()
        sample_w = SAMPLE_WIDTHS.get(col, 30)
        sample = ""
        first_valid = df[col].dropna().head(1)
        if not first_valid.empty:
            sample = str(first_valid.iloc[0])[:sample_w]
        schema_rows.append((col, dtype, str(non_null), sample))

    max_sample = max(len(r[3]) for r in schema_rows) + 2 if schema_rows else 32
    print_table(
        f"{title} Schema ({len(df)} rows, {len(df.columns)} columns)",
        ["Column", "Type", "Non-Null", "Sample"],
        schema_rows,
        col_widths=[30, 16, 10, max(32, min(max_sample, 44))],
    )

    # Per-column width overrides for data sample
    DATA_COL_WIDTHS = {
        "activity_name": 30, "channel": 22,
        "start_date": 22, "end_date": 22,
        "lead": 28, "lead_team": 28,
    }

    # Sample rows table
    display_cols = [c for c in df.columns if c != "source_type"][:6]
    if "source_type" in df.columns:
        display_cols.append("source_type")

    sample_rows = []
    col_widths = []
    for c in display_cols:
        w = DATA_COL_WIDTHS.get(c, min(20, max(len(c) + 2, 10)))
        col_widths.append(w)

    for _, row in df.head(max_rows).iterrows():
        sample_rows.append(tuple(
            str(row.get(c, ""))[:col_widths[i] - 2]
            for i, c in enumerate(display_cols)
        ))

    if sample_rows:
        print_table(
            f"{title} Sample (first {min(max_rows, len(df))} rows)",
            display_cols,
            sample_rows,
            col_widths=col_widths,
        )
    if len(df) > max_rows:
        log(f"  ... and {len(df) - max_rows} more rows")


# ---------------------------------------------------------------------------
# Activity loading (shared by the ETL and the calendar report)
# ---------------------------------------------------------------------------

# Which activity CSVs exist and what each one means: (source_type, is_archived).
# The archive lists are a SharePoint view-size workaround, not a different kind
# of record, so they are merged into the same dataset and only flagged.
ACTIVITY_KEYS = {
    "internal":         ("internal", False),
    "external":         ("external", False),
    "internal_archive": ("internal", True),
    "external_archive": ("external", True),
}


class HiddenColumnMissing(ValueError):
    """An activity export arrived without the hide-from-public column.

    Neither silent answer is acceptable. Treating every row as public leaks
    exactly what this exists to prevent; treating every row as hidden produces
    an empty result that reads like a real one. All four exports carry the
    column today, so this fires only when an export changes shape -- which is
    precisely the moment someone needs to be told rather than guessed at.
    """


def exclude_hidden(frame, source_name):
    """The frame without its hidden rows, and how many there were.

    The marker column leaves with the rows it marked: a `hide_from_public`
    column in any artefact would be a map of the interesting rows, which is
    worse than never having filtered at all.

    Separate from `transform()` on purpose. `transform()` has three callers,
    and the tracking-ID check is one of them -- it has to keep hidden rows in
    order to answer "does this ID exist" with something other than "never
    created". Excluding here rather than there means every caller states its
    own choice, and the callers that do not exclude are found by looking
    rather than by remembering.
    """
    if HIDE_COLUMN not in frame.columns:
        raise HiddenColumnMissing(
            f"{source_name}: no '{HIDE_COLUMN}' column -- the export changed shape. "
            f"Refusing to guess whether these rows may be published."
        )
    hidden = frame[HIDE_COLUMN].fillna(False).astype(bool)
    kept = frame.loc[~hidden].drop(columns=[HIDE_COLUMN]).reset_index(drop=True)
    return kept, int(hidden.sum())


class ActivityLoad(NamedTuple):
    """The merged activity dataset plus what it took to build it.

    `raw_columns` and `files` exist for the ETL's --preview column comparison;
    the calendar report uses `frame` and `duplicates_removed`.

    `hidden_excluded` is not bookkeeping. Excluding rows makes every count in
    every consumer smaller than reality, and the only thing separating that
    from a wrong answer is a number saying how much smaller and why. It travels
    with the frame because no consumer can recompute it from data that no
    longer contains the rows.
    """

    frame: "pd.DataFrame"
    raw_columns: dict
    files: dict
    duplicates_removed: int = 0
    hidden_excluded: int = 0
    hidden_by_file: tuple = ()
    # What `build_scope` needs to count the hidden leadership activities of its
    # own period: dates and executives, no title. None when nothing was hidden.
    # It must be reduced to a number there and never reach an artefact.
    hidden_rows: object = None


HIDDEN_ROW_COLUMNS = ("tracking_id", "start_date", "end_date", "bod_geb")


def _hidden_rows(parts, visible):
    """The hidden activities, each once, in the few columns a count needs.

    The active and the archive list can both carry an activity; one that is
    still visible through its other copy is not missing from the page.
    """
    if not parts:
        return None
    rows = pd.concat(parts, ignore_index=True)
    if "tracking_id" not in rows.columns:
        return rows
    known = rows["tracking_id"].notna() & (rows["tracking_id"].astype(str).str.strip() != "")
    repeated = known & rows.duplicated(subset=["tracking_id"], keep="first")
    if "tracking_id" in visible.columns:
        repeated |= known & rows["tracking_id"].isin(visible["tracking_id"])
    return rows[~repeated].reset_index(drop=True)


def load_activities(files):
    """Read, transform, merge and de-duplicate the four activity CSVs.

    Shared by the ETL and the calendar report so the two can never disagree
    about how many activities exist.
    """
    activity_files = {k: v for k, v in files.items() if k in ACTIVITY_KEYS}
    frames = []
    raw_columns = {}
    hidden_by_file = []
    hidden_parts = []
    for key, path in activity_files.items():
        source_type, is_archived = ACTIVITY_KEYS[key]
        log(f"Reading {path.name}...")
        df = read_csv_auto(path)
        log(f"  {key}: {len(df)} rows, {len(df.columns)} columns")
        raw_columns[key] = [c.strip() for c in df.columns]
        df = transform(df, source_type=source_type)
        # Here rather than in transform(): this is the function the ETL and the
        # calendar report share so the two can never disagree about how many
        # activities exist, which makes it the one place that guarantee also
        # holds for the rows deliberately left out.
        marked = df
        df, excluded = exclude_hidden(df, path.name)
        if excluded:
            hidden_parts.append(marked.loc[
                marked[HIDE_COLUMN].fillna(False).astype(bool),
                [c for c in HIDDEN_ROW_COLUMNS if c in marked.columns]])
            log(f"  {key}: {excluded} row(s) excluded (hide from public)")
            hidden_by_file.append((key, excluded))
        df["is_archived"] = is_archived
        frames.append(df)

    if not frames:
        return ActivityLoad(pd.DataFrame(), raw_columns, activity_files, 0,
                            hidden_excluded=0, hidden_by_file=())

    combined = pd.concat(frames, ignore_index=True)
    log(f"Combined activities: {len(combined)} rows")

    # Deduplicate: active + archive lists can overlap.
    # Keep the most recently modified row per tracking_id.
    dupes = 0
    if "tracking_id" in combined.columns:
        before = len(combined)
        sort_col = "modified" if "modified" in combined.columns else None
        if sort_col:
            # Stable: rows changed at the same moment keep the order of the export.
            # The default leaves it to the machine, and the pages' order with it.
            combined = combined.sort_values(sort_col, ascending=False, na_position="last",
                                            kind="stable")
        combined = combined.drop_duplicates(subset=["tracking_id"], keep="first")
        combined = combined.reset_index(drop=True)
        dupes = before - len(combined)
        if dupes:
            log(f"  Removed {dupes} duplicate rows (by tracking_id)")

    hidden_total = sum(count for _key, count in hidden_by_file)
    if hidden_total:
        log(f"Excluded {hidden_total} hidden activity row(s) "
            f"across {len(hidden_by_file)} file(s) (hide from public)")

    return ActivityLoad(combined, raw_columns, activity_files, dupes,
                        hidden_excluded=hidden_total,
                        hidden_by_file=tuple(hidden_by_file),
                        hidden_rows=_hidden_rows(hidden_parts, combined))


PACK_KEY = "packs"


class PackLoad(NamedTuple):
    """The harmonised pack list plus what it took to build it.

    `raw_columns` exists for `check_pack_link.py`, which reports which of them
    the map does not cover; the report path uses `frame` alone.
    """

    frame: "pd.DataFrame"
    raw_columns: list
    path: object
    duplicates_removed: int = 0


def load_packs(files):
    """Read and harmonise the pack export, or return None when there is none.

    None rather than an empty frame, and never an exception: a machine that
    syncs only the activity lists has no pack export, and that is a normal
    state rather than a fault. Every caller treats None as "no pack list" --
    the same rule the GEB member list follows, for the same reason.
    """
    path = files.get(PACK_KEY)
    if path is None:
        return None

    log(f"Reading {path.name}...")
    df = read_csv_auto(path)
    log(f"  packs: {len(df)} rows, {len(df.columns)} columns")
    raw_columns = [c.strip() for c in df.columns]
    df = transform_packs(df)

    # Same rule as the activity de-dup: the most recently modified row wins,
    # and the number dropped is reported rather than swallowed.
    dupes = 0
    if "cpid" in df.columns:
        before = len(df)
        if "modified" in df.columns:
            df = df.sort_values("modified", ascending=False, na_position="last", kind="stable")
        df = df.drop_duplicates(subset=["cpid"], keep="first").reset_index(drop=True)
        dupes = before - len(df)
        if dupes:
            log(f"  Removed {dupes} duplicate pack rows (by cpid)")

    return PackLoad(df, raw_columns, path, dupes)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def build_meta(load, now, full_refresh, row_counts):
    """The contents of meta.json.

    A function rather than a dict literal buried in the summary block, because
    `index.html` parses this file and the exclusion count is now part of what
    it has to be able to say. The zero is written explicitly: a consumer that
    finds no key cannot tell "nothing was hidden" from "written by a pipeline
    that did not yet know about hiding", and those are different facts.
    """
    return {
        "generated_at": now.strftime("%Y-%m-%d %H:%M"),
        "generated_at_iso": now.isoformat(timespec="seconds"),
        "mode": "full" if full_refresh else "incremental",
        "row_counts": row_counts,
        # Beside row_counts on purpose: a consumer reading one without the
        # other reports a total it has no way to explain.
        "excluded_total": int(load.hidden_excluded),
        "excluded_counts": dict(load.hidden_by_file),
    }


def main():
    preview = "--preview" in sys.argv
    full_refresh = "--full-refresh" in sys.argv

    print_banner("CPLAN Data Pipeline")

    mode = "preview" if preview else ("full refresh" if full_refresh else "incremental")
    log(f"Mode: {mode}")

    # Find input
    input_dir = find_input_dir()
    files = find_input_files(input_dir)

    if not files:
        print()
        log("ERROR: No input files found.")
        print_kv([
            ("Input dir", str(input_dir)),
            ("Expected", ", ".join(INPUT_FILES.values())),
        ])
        print()
        sys.exit(1)

    if full_refresh and DB_PATH.exists():
        DB_PATH.unlink()
        wal_path = DB_PATH.with_suffix(".db.wal")
        if wal_path.exists():
            wal_path.unlink()
        log("Deleted existing database (full refresh)")

    # --- Communication activities (internal + external, active + archive) ---
    load = load_activities(files)
    combined = load.frame

    if load.files:
        if preview:
            print_column_comparison(load.raw_columns, load.files)
            print_data_preview(combined)
        else:
            write_table(combined, "communications", "communications", full_refresh=full_refresh)

    # --- Communication packs ---
    if "packs" in files:
        log(f"Reading {files['packs'].name}...")
        packs_df = read_csv_auto(files["packs"])
        log(f"  packs: {len(packs_df)} rows, {len(packs_df.columns)} columns")
        packs_df = transform_packs(packs_df)

        if preview:
            print_data_preview(packs_df, title="PACKS")
        else:
            write_table(packs_df, "packs", "packs", full_refresh=full_refresh)

    # --- Channels lookup (internal + external) ---
    channel_frames = []
    for key in ("internal_channels", "external_channels"):
        if key in files:
            source = key.replace("_channels", "")
            log(f"Reading {files[key].name}...")
            ch_df = read_csv_auto(files[key])
            log(f"  {key}: {len(ch_df)} rows, {len(ch_df.columns)} columns")
            ch_df = transform_channels(ch_df)
            ch_df["source_type"] = source
            channel_frames.append(ch_df)

    if channel_frames:
        channels_df = pd.concat(channel_frames, ignore_index=True)
        log(f"Combined channels: {len(channels_df)} rows")

        if preview:
            print_data_preview(channels_df, title="CHANNELS")
        else:
            write_table(channels_df, "channels", "channels", full_refresh=full_refresh)

    # --- Tracking clusters lookup ---
    if "clusters" in files:
        log(f"Reading {files['clusters'].name}...")
        clusters_df = read_csv_auto(files["clusters"])
        log(f"  clusters: {len(clusters_df)} rows, {len(clusters_df.columns)} columns")
        clusters_df = transform_clusters(clusters_df)

        if preview:
            print_data_preview(clusters_df, title="CLUSTERS")
        else:
            write_table(clusters_df, "clusters", "clusters", full_refresh=full_refresh)

    # --- Final summary ---
    if not preview:
        outputs = []
        row_counts = {}
        for name in ("communications", "packs", "channels", "clusters"):
            p = OUTPUT_DIR / f"{name}.parquet"
            if p.exists():
                kb = p.stat().st_size / 1024
                outputs.append((name, f"{kb:.0f} KB"))
                try:
                    row_counts[name] = int(pd.read_parquet(p, columns=[]).shape[0])
                except Exception:
                    pass
        db_kb = DB_PATH.stat().st_size / 1024 if DB_PATH.exists() else 0

        # meta.json — authoritative refresh timestamp for the dashboard
        # (HTTP Last-Modified is unreliable due to browser cache and OneDrive sync)
        meta_path = OUTPUT_DIR / "meta.json"
        now = datetime.now()
        meta = build_meta(load, now, full_refresh, row_counts)
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)

        print()
        print_table("Pipeline Complete",
                    ["Output", "Size"],
                    outputs + [("cplan.db", f"{db_kb:.0f} KB")],
                    col_widths=[24, 14])
        # Last thing before "Done", where a reader is looking, because every
        # size and count above is a count of what may circulate rather than of
        # what is planned.
        if load.hidden_excluded:
            log(f"{load.hidden_excluded} activity row(s) excluded (hide from public) "
                f"and absent from every output above.")
        log("Done.")


if __name__ == "__main__":
    main()
