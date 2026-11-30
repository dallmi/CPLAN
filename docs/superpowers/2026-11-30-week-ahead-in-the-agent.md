# Week Ahead in the Agent Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The CPLAN agent answers leadership questions about the coming weeks
with a six-column chat table. On request it returns the Week Ahead page's own
Excel workbook for the same filter.

**Architecture:**
- `agentpack` writes the Week Ahead page's data as a CSV, in the page's export
  order, into the agent pack.
- A stdlib-only Python tool, shipped as a knowledge file, filters the CSV. It
  prints the chat table and writes the workbook through a Python port of
  `pipeline/studio/xlsx.js`.
- Tests hold the port byte-identical to the JavaScript writer, and the tool's
  workbook identical to the page's download.
- `agentpack` becomes the fifth step of the daily refresh.

**Tech Stack:** Python 3.13 (stdlib only for anything bundled), pytest,
Playwright (browser parity, skips where absent), node (writer parity, skips
where absent), openpyxl (tests only).

**Spec:** [`docs/superpowers/specs/2026-11-30-week-ahead-in-the-agent-design.md`](specs/2026-11-30-week-ahead-in-the-agent-design.md)

## Global Constraints

- The repository is public. No organisation name, not even as part of a word
  or in commit messages. No personal names, production figures or absolute
  paths. Sample data only. Hooks: `git config core.hooksPath .githooks`.
- Everything that ships to the sandbox is **stdlib only**:
  `week_frame.py`, `xlsx_writer.py` and `week_ahead_tool.py`. No pandas, no
  openpyxl, no `from pipeline...` at runtime once bundled.
- The prompt stays within `INSTRUCTIONS_LIMIT` (8,000) **with at least 200
  characters of headroom** (`tests/test_agent_builder.py`). It is 7,762 today.
- The upload holds **at most 20 files**. Data files are numbered first, the
  board bundle (`board_bundle.DELIVERED_BUNDLE_NAME`) always last.
- The chat table has six columns, in this order: Day · Executive · Activity ·
  Type · Priority · Reach.
- The workbook is the page's: sheet `Coming up`, filename
  `CPLAN_coming-up_<isoyear>-W<ww>.xlsx` or `…_to_<isoyear>-W<ww>.xlsx`,
  three title lines, the header on row 5, A4 landscape at one page width.
- The stale marker reads `(export N days old)` when the age exceeds
  `STALE_EXPORT_DAYS = 3`, measured on the day of the question.
- A failing agent-pack step never stops the daily refresh. It can be skipped
  with `--skip-agent-pack` / `-NoAgentPack`.
- Any file `check.ps1` lists that changes gets a new marker, and the manifest
  version is bumped in the same commit.

## Review Focus

1. **A loose executive name** ("CFO", "cfo"). Expected: a `ValueError` that
   lists the executive names in the pack, so the agent can retry with the
   exact one. Never an empty table. Test in Task 4.
2. **A question asked midweek against a pack built on Monday.** Expected:
   the horizon starts on the question day. Rows that ended before it are
   dropped, and running rows are placed on the question day, as the page
   would. Test in Task 4.
3. **A question whose horizon runs past the pack** (pack a week old).
   Expected: the header names the weeks the pack does not reach, and the
   table never shows them as empty weeks. Test in Task 4.
4. **A pack built without a member list.** Expected: no level text anywhere,
   and a `level=` filter raises a `ValueError` saying the pack has no member
   list. Test in Task 4.
5. **A multi-word or mixed-case search** ("Asia PRESS"). Expected: the page's
   semantics. Every whitespace-separated token must occur, case-insensitively,
   in the row's search text. Test in Task 4.

---

### Task 1: Extract the week frame into a stdlib module

**Files:**
- Create: `pipeline/report/week_frame.py`
- Modify: `pipeline/report/coming_up.py:37-91` (move out, re-import)
- Modify: `pipeline/report/coming_up_render.py:53,94-110` (import
  `STALE_EXPORT_DAYS`, `day_month`, `weekday_day_month` from `week_frame`)
- Test: `tests/test_week_frame.py`

**Interfaces:**
- Produces, in `pipeline.report.week_frame`:
  - the constants `WEEKS = 4`, `FIRST_NEXT_WEEK_WEEKDAY = 4` and
    `STALE_EXPORT_DAYS = 3`;
  - the dataclasses `Week` and `Horizon`, unchanged;
  - `focus_window(today: date) -> Horizon`;
  - `day_month(day: date) -> str` (`"30 Nov"`);
  - `weekday_day_month(day: date) -> str` (`"Mon 30 Nov"`).
- `coming_up` and `coming_up_render` re-export the names they used to define,
  so every existing import keeps working.

- [ ] **Step 1: Write the failing tests**

```python
import ast
from datetime import date
from pathlib import Path
from pipeline.report import week_frame, coming_up

def test_it_imports_only_the_standard_library():
    tree = ast.parse(Path(week_frame.__file__).read_text())
    roots = {n.names[0].name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import)}
    roots |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert roots <= {"dataclasses", "datetime", "__future__"}

def test_the_page_and_the_frame_share_one_rule():
    assert coming_up.focus_window is week_frame.focus_window

def test_friday_looks_at_next_week_and_wednesday_at_the_rest_of_this_one():
    assert week_frame.focus_window(date(2026, 11, 27)).start == date(2026, 11, 30)
    assert week_frame.focus_window(date(2026, 12, 2)).start == date(2026, 12, 2)

def test_labels():
    assert week_frame.weekday_day_month(date(2026, 11, 30)) == "Mon 30 Nov"
    assert week_frame.day_month(date(2026, 12, 6)) == "6 Dec"
```

- [ ] **Step 2: Run** `PYTHONPATH=. .venv/bin/python -m pytest tests/test_week_frame.py -q`.
  Expected: FAIL, because there is no module `week_frame`.
- [ ] **Step 3: Move the definitions** from `coming_up.py` and
  `coming_up_render.py` into `week_frame.py`, and import them back.
- [ ] **Step 4: Run the new tests plus the existing ones:**
  `pytest tests/test_week_frame.py tests/test_coming_up.py tests/test_report_coming_up.py -q`,
  then `python pipeline/scripts/report_dashboard.py --board coming-up --check`.
  Expected: PASS, and the check reports "matches coming-up.golden.html".
- [ ] **Step 5: Commit:** "Give the week frame a module the sandbox can run".

---

### Task 2: A Python port of the workbook writer, byte-identical to `xlsx.js`

**Files:**
- Create: `pipeline/report/xlsx_writer.py`
- Modify: `pipeline/studio/xlsx.js` (header comment only: name the Python
  twin and the parity test). This changes the coming-up golden file, so
  regenerate it with `--update-golden`.
- Test: `tests/test_xlsx_writer.py`

**Interfaces:**
- Produces `build(*, columns, rows, sheet_name="Sheet1", title=None, print=None, collapsed=False) -> bytes`.
  Every argument has the same shape as in `xlsx.js`:
  - a column is a dict with `header`, `width` and optional `wrap`;
  - a row is a dict with `cells` and optional `level` and `bold`;
  - a cell is a primitive, `{"date": str|datetime}`, or
    `{"date": str, "dateOnly": True}`;
  - `print` is a dict with `landscape`, `fitToWidth` and `footer`.
- Also produces `column_name(i) -> str`.

- [ ] **Step 1: Write the failing test.** A parametrised test runs each case
  through node and through Python and compares the archives byte for byte.
  The STORE method and the fixed zip date make that possible.

```python
CASES = [
  dict(columns=[{"header": "A"}], rows=[{"cells": ["x"]}]),
  dict(columns=[{"header": "Date"}, {"header": "Stamp"}],
       rows=[{"cells": [{"date": "2026-11-30", "dateOnly": True}, {"date": "2026-11-30T09:15:00"}]}]),
  dict(sheet_name="Coming up", title=["T", "Unfiltered", "Data as of"],
       columns=[{"header": "Activity", "width": 32, "wrap": True}, {"header": "Data %", "width": 7}],
       rows=[{"cells": ["Investor Day", ""], "bold": True}, {"cells": ["  Keynote", 100], "level": 1}],
       print={"landscape": True, "fitToWidth": True, "footer": "CPLAN & Week Ahead"}),
  dict(columns=[{"header": "A"}], rows=[{"cells": ["p"], "bold": True}, {"cells": ["c"], "level": 1}], collapsed=True),
  dict(columns=[{"header": "A"}], rows=[{"cells": ['Q3 <results> & "review" \x01']}]),
  dict(sheet_name="x" * 60, columns=[{"header": "A"}], rows=[]),
]

@pytest.mark.parametrize("case", CASES)
def test_python_writes_the_bytes_javascript_writes(case):
    assert xlsx_writer.build(**case) == _node_build(case)   # skip when `node` is missing
```

  `_node_build` runs `node -e` with `require('pipeline/studio/xlsx.js')`. It
  maps `sheet_name` to `sheetName` and passes the JSON case. It writes
  `Buffer.from(await blob.arrayBuffer())` to stdout as base64.
- [ ] **Step 2: Run** `pytest tests/test_xlsx_writer.py -q`.
  Expected: FAIL, because there is no module `xlsx_writer`.
- [ ] **Step 3: Implement it.**
  - Translate `xlsx.js` part for part, keeping the same string templates,
    the same STYLES and the same element order.
  - Use `zlib.crc32` and `struct` for the archive.
  - `dateSerial` treats naive datetimes as wall-clock time. `daySerial` uses
    the `YYYY-MM-DD` prefix.
- [ ] **Step 4: Run** the test again. Expected: PASS for all six cases (or
  SKIP without node). Also run `node --test tests/*.test.js`.
- [ ] **Step 5: Commit:** "Port the workbook writer to Python, byte for byte".

---

### Task 3: The Week Ahead CSV, in the page's export order

**Files:**
- Modify: `pipeline/scripts/report_coming_up.py`
  - Split `build()` into `page_data(today=None, input_dir=None, geb_members=None) -> dict | None`
    (scope, generated, export date, `build_data`, validate-log) and the
    writing half.
  - `build()` calls `page_data`.
- Create: `pipeline/report/week_ahead_data.py`
- Test: `tests/test_week_ahead_data.py`

**Interfaces:**
- Consumes `coming_up_render.build_view(data)`. Its
  `view["weeks"][i]["days"][j]["entries"]` is a list of `("row", row)` or
  `("event", ev)`. `row["key"]` is the activity key, and `ev["rows"]` holds
  the event's rows in page order.
- Produces:
  - `CSV_NAME = "week-ahead.csv"`;
  - `COLUMNS: tuple[str, ...]`;
  - `rows(data: dict) -> list[dict]`;
  - `write_csv(data: dict, path: Path) -> int` (the number of rows).
- **One row per activity occurrence in export order**, which is exactly the
  order `exportXlsx` walks the DOM: week, then day, then entry. An event
  entry yields its member rows, each carrying the event's fields.
- **Columns**, in this order:
  - `order` (0…n), `week`, `iso_week`, `iso_year`;
  - `week_first_day`, `week_last_day`, `focus` (`1`/`0`);
  - `key`, `tracking_id`, `title`, `description`;
  - `day`, `start`, `end`;
  - `people`, as JSON `[{"name", "level"}]`;
  - `type`, `channel`, `priority` (blank or 1–4), `priority_label`;
  - `band`, `band_rank`;
  - `lead`, `lead_team`, `divisions`, `region`, `campaign`, `pack`;
  - `short_notice` (`1`/`0`), `completeness`, `support` (`1`/`0`), `series`;
  - `event_key`, `event_title`, `event_lead`, `event_lead_team`;
  - `export_date`, `generated`, `levels_available` (`1`/`0`).

  The last three are the same on every row.
- An empty horizon writes the header and one row, all blank except the three
  pack-wide columns.

- [ ] **Step 1: Write the failing tests** on
  `pipeline/dashboard/coming-up.sample.json`:

```python
def test_rows_follow_the_page_export_order():
    out = week_ahead_data.rows(SAMPLE)
    focus = [r["title"] for r in out if r["week"] == 0]
    assert focus[:2] == ["Global Markets outlook media briefing", "Year-end town hall: strategy update"]
    forum = [r for r in out if r["event_title"] == "Asia client forum 2026" and r["week"] == 0]
    assert [r["support"] for r in forum] == [0, 1, 1]

def test_every_row_carries_the_pack_wide_facts():
    out = week_ahead_data.rows(SAMPLE)
    assert {r["export_date"] for r in out} == {"2026-11-27"}
    assert {r["generated"] for r in out} == {"2026-11-27T07:00"}

def test_written_csv_round_trips(tmp_path):
    n = week_ahead_data.write_csv(SAMPLE, tmp_path / "w.csv")
    with open(tmp_path / "w.csv", newline="", encoding="utf-8") as f:
        back = list(csv.DictReader(f))
    assert len(back) == n and tuple(back[0]) == week_ahead_data.COLUMNS
    assert json.loads(back[0]["people"])[0]["name"] == "President Investment Bank"

def test_page_data_is_what_the_page_is_built_from(tmp_path):
    ...  # via the existing tests/test_report_coming_up_script.py fixture exports:
         # page_data(today=...) == the data build() rendered
```

- [ ] **Step 2: Run** `pytest tests/test_week_ahead_data.py -q`.
  Expected: FAIL.
- [ ] **Step 3: Implement** `rows` by walking `build_view(data)` and looking
  up each key in `{a["key"]: a for a in data["activities"]}`. Then write the
  `page_data` split.
- [ ] **Step 4: Run** the new tests, `tests/test_report_coming_up*.py` and
  `tests/test_daily_refresh.py`. Expected: PASS.
- [ ] **Step 5: Commit:** "Write the Week Ahead data as a CSV in the page's
  export order".

---

### Task 4: The tool, from filters to the chat table

**Files:**
- Create: `pipeline/report/week_ahead_tool.py`. It is stdlib only and imports
  only `week_frame` and `xlsx_writer` from the repository.
- Test: `tests/test_week_ahead_tool.py`

**Interfaces:**
- Consumes `week_frame.focus_window`, `STALE_EXPORT_DAYS`,
  `weekday_day_month` and `day_month`, and `week_ahead_data.COLUMNS`. Tests
  build the CSV with `write_csv` from the sample.
- Produces:
  - `load(path: str | Path | None = None) -> Pack`. With no path it finds the
    single `*week-ahead.csv` in the current directory, else in `/mnt/data`.
    `FileNotFoundError` names both places.
  - `select(pack, *, today=None, period="focus", **filters) -> Selection`.
    `Selection` is a dataclass with these fields:
    - `horizon: Horizon`;
    - `weeks: list[Week]` (the chosen ones);
    - `rows: list[dict]` (workbook rows `{cells, level?, bold?}`, event
      parents included);
    - `entries: list[dict]` (table rows per week);
    - `sentence: str`;
    - `missing_weeks: list[int]` (ISO weeks);
    - `activity_count: int` and `event_count: int`.
  - `table(pack=None, *, today=None, period="focus", **filters) -> str`.
- **Filters.** Unknown keywords raise a `TypeError` naming the accepted ones.
  - `executive: str`: an exact name, case-insensitive. No match raises a
    `ValueError` listing the pack's names.
  - `level`, `type` and `priority`: lists. Values OR within a list; lists AND
    with each other.
  - `search: str`: the page's token AND over the page's haystack fields
    (`hay` in `coming-up.template.html:482`).
  - `activity`, `channel`, `lead_team`, `lead`, `event` (event or series
    title) and `tracking_id`: contains, case-insensitive.
  - `reach_min: str`: a band label. Keeps `band_rank >= rank(label)`, and an
    unknown label raises.
  - `short_notice: bool`.
  - `completeness_below: int`.
  - `day_from` and `day_to`: ISO dates.
  - `iso_weeks: list[int]`.
- **Filter sentence**, exactly as the page writes it for the page's filters:
  - With filters: `Filtered: <parts joined by "; ">. Not every activity in
    the horizon is shown.`
  - Without: `Unfiltered: every GEB/GEB-1 activity in the horizon.`
  - The page's parts come first, in the page's order: `search "<q>"`,
    `executive <name>`, types, `P1, P2`, levels.
  - Extra parts follow in column order: `activity "<v>"`, `channel "<v>"`,
    `reach from <band>`, `lead team "<v>"`, `lead "<v>"`, `event "<v>"`,
    `short notice`, `data below <n>%`, `dates <from> to <to>`,
    `ISO weeks 50, 51` and `tracking ID "<v>"`.
- **Horizon.** `focus_window(today or date.today())`.
  - Rows with `end < horizon.start` are dropped.
  - `day` becomes `max(start, horizon.start)`, and `week` is recomputed.
  - When the horizon start equals the pack's, CSV order is kept. Otherwise
    rows are ordered by `(week, day, order)`.
  - Weeks past the pack's last week go in `Selection.missing_weeks`. The
    header says `Week 53 is not in this pack.` or
    `Weeks 52–53 are not in this pack.`
- **Events** follow `exportXlsx`. Within a week, a parent is emitted when at
  least one of its rows passes, and it describes all of its rows that week,
  plus `filtered: N of M shown`.
- **Table text**, per chosen week:
  - `**Week Ahead · Week 49 · Mon 30 Nov – Sun 6 Dec**`;
  - the filter sentence;
  - `Data as of <Fri 27 Nov 2026>[ (export N days old)] · <n> activities[, <m> events]`;
  - the Markdown table with the six columns.
  - The Day column always shows `weekday_day_month`, as in `Tue 1 Dec`.
  - Executive is `name · level` joined by `, `, with the level only when it
    is known.
  - An event row has `**<title>** (event, <n> activities)`, its mix `External
    + Internal`, the top priority and the biggest band. Its member rows are
    not listed.
  - Priority is `P<n> <label>`.
  - Weeks with no rows say `No activities match the current filters.`
  - The last line is
    `Ask for "this as Excel" to get the full file with all 16 columns.`
- Counts are page counts: supporting activities are not counted.

- [ ] **Step 1: Write the failing tests**, including one per Review Focus
  line:

```python
def test_unfiltered_focus_week_matches_the_page_tile(pack):
    t = tool.table(pack, today=date(2026, 11, 27))
    assert "**Week Ahead · Week 49 · Mon 30 Nov – Sun 6 Dec**" in t
    assert "Unfiltered: every GEB/GEB-1 activity in the horizon." in t
    assert "· 14 activities, 1 event" in t
    # 13 single activities + 1 event row (1 GEB activity, 2 supporting), plus the header line
    assert len([l for l in t.splitlines() if l.startswith("| ")]) == 1 + 14

def test_filters_combine_and_the_sentence_says_so(pack):
    t = tool.table(pack, today=date(2026, 11, 27), executive="Group CFO", priority=[1, 2])
    assert "Filtered: executive Group CFO; P1, P2. Not every activity in the horizon is shown." in t

def test_a_loose_executive_name_fails_with_the_names(pack):
    with pytest.raises(ValueError, match="Group CFO"):
        tool.table(pack, today=date(2026, 11, 27), executive="CFO")

def test_unknown_filter_fails_loudly(pack):
    with pytest.raises(TypeError, match="executive"):
        tool.table(pack, today=date(2026, 11, 27), exec="Group CFO")

def test_search_is_the_pages_token_and(pack):
    t = tool.table(pack, today=date(2026, 11, 27), search="Asia PRESS")
    assert "Asia client forum 2026" in t
    assert 'Filtered: search "Asia PRESS".' in t

def test_a_filtered_event_counts_what_was_shown(pack):
    sel = tool.select(pack, today=date(2026, 11, 27), search="Asia client forum press release")
    parent = next(r for r in sel.rows if r.get("bold"))
    assert "filtered: 1 of 3 shown" in parent["cells"][12]

def test_midweek_question_drops_what_ended_and_moves_what_runs(pack):
    sel = tool.select(pack, today=date(2026, 12, 2))
    assert sel.horizon.start == date(2026, 12, 2)
    t = tool.table(pack, today=date(2026, 12, 2))
    assert "Mon 30 Nov" not in t and "Tue 1 Dec" not in t and "Wed 2 Dec" in t

def test_a_horizon_past_the_pack_names_the_missing_weeks(pack):
    t = tool.table(pack, today=date(2026, 12, 4), period="all")
    assert "Week 53 is not in this pack." in t
    assert "(export 7 days old)" in t

def test_no_member_list_means_no_levels(pack_without_levels):
    assert " · GEB" not in tool.table(pack_without_levels, today=date(2026, 11, 27))
    with pytest.raises(ValueError, match="member list"):
        tool.table(pack_without_levels, today=date(2026, 11, 27), level=["GEB"])

def test_no_match_says_so(pack):
    t = tool.table(pack, today=date(2026, 11, 27), search="no such activity anywhere")
    assert "No activities match the current filters." in t and "| Day |" not in t

def test_reach_and_extra_columns(pack):
    t = tool.table(pack, today=date(2026, 11, 27), type=["External"], reach_min="> 100k")
    assert "reach from > 100k" in t
```

  Fixtures: `pack` comes from `write_csv(SAMPLE)` then `tool.load(path)`.
  `pack_without_levels` is the same with `levels_available=False` and the
  levels blanked in `SAMPLE`.
- [ ] **Step 2: Run** `pytest tests/test_week_ahead_tool.py -q`.
  Expected: FAIL.
- [ ] **Step 3: Implement** `load`, `select` and `table` with the signatures
  above. Port `eventCells`, `activityCells`, `levelText` and `byRank` from
  `coming-up.template.html:872-930` for the parent and child cells. The
  Selection rows are exactly the `{cells, level, bold}` dicts the workbook
  will take.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit:** "Answer Week Ahead questions as a table from the
  pack's CSV".

---

### Task 5: The workbook, identical to the page's download

**Files:**
- Modify: `pipeline/report/week_ahead_tool.py`
- Test: `tests/test_week_ahead_tool.py` (unit) and
  `tests/test_coming_up_browser.py` (parity)

**Interfaces:**
- Consumes `xlsx_writer.build`, and the `Selection` from Task 4.
- Produces
  `workbook(pack=None, *, today=None, period="focus", out_dir=".", **filters) -> str`,
  the path to the written `.xlsx`.
- The columns, widths and wraps are the 16 in `XLSX_COLUMNS` of
  `coming-up.template.html`, copied as a constant `XLSX_COLUMNS`.
- The title is the page's `xlsxTitle`.
- `print` is
  `{"landscape": True, "fitToWidth": True, "footer": "CPLAN · Week Ahead · <Week 49|Weeks 49–52>"}`.
- The sheet is `Coming up`, and the filename follows the page's rule.

- [ ] **Step 1: Write the failing parity test** in
  `tests/test_coming_up_browser.py`:

```python
@pytest.mark.parametrize("period,setup,filters", [
    ("focus", None, {}),
    ("all", None, {}),
    ("all", ("select", "#exec", "Group CFO"), {"executive": "Group CFO"}),
    ("all", ("chip", "pri", "1"), {"priority": [1]}),
    ("focus", ("fill", "#q", "Asia client forum press release"), {"search": "Asia client forum press release"}),
    ("all", ("fill", "#q", "no such activity anywhere"), {"search": "no such activity anywhere"}),
])
def test_the_agent_writes_the_pages_workbook(page, tmp_path, period, setup, filters):
    _open(page); _apply(page, setup)
    name, _ = _download(page, tmp_path, period)
    mine = tool.workbook(tool.load(_csv_from_sample(tmp_path)), today=date(2026, 11, 27),
                         period=period, out_dir=tmp_path / "agent", **filters)
    assert Path(mine).name == name
    assert _parts(tmp_path / name) == _parts(mine)   # every XML part, byte for byte
```

  `_parts` unzips into `{name: bytes}`. `_apply` clicks the chip, selects the
  option or fills the search box, then waits 300 ms.
- [ ] **Step 2: Run** `pytest tests/test_coming_up_browser.py -k agent -q`.
  Expected: FAIL, because `workbook` is not defined.
- [ ] **Step 3: Implement** `workbook`.
- [ ] **Step 4: Run** the browser test, then the whole suite.
  Expected: PASS. Without Playwright, the parity cases SKIP.
- [ ] **Step 5: Commit:** "Write the page's workbook from the agent's tool".

---

### Task 6: The tool as one file the sandbox runs

**Files:**
- Create: `pipeline/report/week_ahead_bundle.py`, modelled on
  `board_bundle.py`.
- Test: `tests/test_week_ahead_bundle.py`

**Interfaces:**
- Produces:
  - `SOURCES = ("week_frame.py", "xlsx_writer.py", "week_ahead_tool.py")`;
  - `BUNDLE_NAME = "week-ahead-tool.txt"`;
  - `build(report_dir=None) -> str`.
- The bundle is the sources concatenated, with `from pipeline...` imports
  stripped. Module-qualified references inside `week_ahead_tool`
  (`week_frame.x`, `xlsx_writer.build`) resolve through two
  `types.SimpleNamespace` shims the bundler appends after the sources. The
  tool's code is not rewritten.
- The bundle exposes `table`, `workbook` and `load` at the top level.

- [ ] **Step 1: Write the failing tests:**
  - `test_the_bundle_carries_no_repository_imports`;
  - `test_it_runs_from_a_bare_directory`: copy the bundle and the sample CSV
    into `tmp_path`, `chdir`, then
    `exec(compile(src, "week-ahead-tool.txt", "exec"), ns)`;
  - `test_the_bundle_and_the_modules_agree`: `ns["table"]()` equals
    `tool.table(...)` for three filter sets, and `ns["workbook"]()` bytes
    equal the module's;
  - `test_the_bundle_imports_only_the_standard_library` (the ast walk from
    Task 1).
- [ ] **Step 2: Run** `pytest tests/test_week_ahead_bundle.py -q`.
  Expected: FAIL.
- [ ] **Step 3: Implement** `build`.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit:** "Bundle the Week Ahead tool for the sandbox".

---

### Task 7: Deliver it to the agent: data, contract, tool and prompt

**Files:**
- Modify: `pipeline/scripts/build_agent_pack.py`. After `write_pack`, call
  `report_coming_up.page_data(today=date.today(), input_dir=args.input_dir, geb_members=args.geb_members)`
  and `week_ahead_data.write_csv(data, pack_dir / WEEK_AHEAD_CSV_NAME)`. Log
  one line with the row count. A `None` result logs why and writes no file.
- Modify: `pipeline/report/agent_pack.py`. Add
  `WEEK_AHEAD_CSV_NAME = "10-week-ahead.csv"`.
- Modify: `pipeline/report/agent_builder.py`:
  - **Data files:** the CSV joins `UPLOAD_DATA_FILES` (after the roster) and
    `OPTIONAL_DATA_FILES`.
  - **Renumbering:** the reading guide becomes 11, the chart standards 12,
    the boards 13–14 and the contract 15.
  - **New files:** `WEEK_AHEAD_CONTRACT_NAME = "16-week-ahead.txt"` and
    `WEEK_AHEAD_TOOL_NAME = "17-week-ahead-tool.txt"`. Both are written by
    `write_builder_pack` on every run.
  - **Bundle:** `board_bundle.DELIVERED_BUNDLE_NAME` becomes
    `"18-board-draw.txt"`.
  - **The contract text:** a module constant `WEEK_AHEAD_CONTRACT_TEXT`. It
    holds:
    - when to use the tool: leadership in the next four weeks, or
      "Week Ahead";
    - when not to: general weeks go to the roster;
    - the four lines that `exec` the tool and call `table(...)` /
      `workbook(...)`;
    - a mapping table from phrasing to arguments, with six examples including
      "this as Excel";
    - that the agent shows the table verbatim and adds nothing to it;
    - that on any exception the agent shows the message, retries once with
      the names it lists, and never builds a table by hand.
  - **Prompt routing:** in `INSTRUCTIONS_TEXT`, update the file list's
    numbers and add these lines:

```
- `10-week-ahead.csv` + `16-week-ahead.txt` + `17-week-ahead-tool.txt` — leadership in the coming four weeks
Questions about executives, GEB/GEB-1 or the board in the coming four weeks, or "Week Ahead": follow `16-week-ahead.txt` and show the tool's table as your whole answer, footer included. "As Excel" reruns the same filter through `workbook()`. Any other week question: the roster, as before.
```

  - **Prompt trim:** free the characters by tightening existing sentences
    without dropping a rule. The existing `test_no_rule_was_lost_in_the_compression`
    markers must all still match.
- Modify: `pipeline/report/board_bundle.py:37`, the constant above.
- Test: `tests/test_agent_builder.py` and `tests/test_agent_pack.py`.

- [ ] **Step 1: Write the failing tests:**
  - `test_the_upload_holds_the_week_ahead_files`: names 10, 16 and 17 are
    present, and the CSV is skipped cleanly when the pack has none;
  - `test_the_upload_stays_within_twenty_files` (worst case: packs and
    roster present);
  - `test_the_board_bundle_is_still_last`;
  - `test_every_file_the_prompt_names_is_delivered`: every `\d\d-[\w-]+\.(txt|csv)`
    in `INSTRUCTIONS_TEXT` and the contracts exists in the upload;
  - `test_the_prompt_routes_week_ahead_and_keeps_its_margin`: it contains
    `16-week-ahead.txt` and `workbook()`, and the headroom is at least 200;
  - `test_the_contract_runs_as_written`: extract the code block from
    `WEEK_AHEAD_CONTRACT_TEXT` and run it in a temp dir holding the three
    files from a sample build. It prints a table.
- [ ] **Step 2: Run** `pytest tests/test_agent_builder.py tests/test_agent_pack.py tests/test_board_bundle.py -q`.
  Expected: the new tests FAIL.
- [ ] **Step 3: Implement** the changes listed above.
- [ ] **Step 4: Run** the three files, then the whole suite.
  Expected: PASS.
- [ ] **Step 5: Commit:** "Deliver the Week Ahead tool to the agent".

---

### Task 8: Build the pack daily, and ship it

**Files:**
- Modify: `pipeline/scripts/daily_refresh.py`. Add
  `run_agent_pack_step() -> bool` as `Step 5/5 - Agent pack (build_agent_pack)`:
  - it calls `build_agent_pack.main([])`, and a non-zero return counts as a
    failure (`MIRROR_MISSING_EXIT` included);
  - any exception is caught and logged with the hint `run agentpack.cmd on
    its own to see the error`, and it returns `False`;
  - the parser gains `--skip-agent-pack`;
  - the banners change from `/4` to `/5`.
- Modify: `refresh.ps1`. Add the `-NoAgentPack` switch, mapped to
  `--skip-agent-pack`, plus a usage line.
- Modify: `check.ps1`:
  - bump `$manifestVersion`;
  - new markers for every listed file changed in Tasks 1–8, at least
    `coming-up.template.html`/`.golden.html` if touched, `xlsx.js`,
    `daily_refresh.py`, `refresh.ps1`, `agent_builder.py`,
    `build_agent_pack.py` and `board_bundle.py`;
  - new entries for `week_frame.py`, `xlsx_writer.py`, `week_ahead_data.py`,
    `week_ahead_tool.py` and `week_ahead_bundle.py`.
- Modify: `README.md`, the daily refresh and agent sections:
  - the fifth step;
  - the three new knowledge files;
  - the renumbering. Re-uploading the whole folder replaces the old numbers.
- Create: `docs/week-ahead-agent-live-check.md`, the manual check before
  rollout:
  1. Does a mirrored file reach `/mnt/data` without a manual upload? Paste
     the probe from `agent-builder-sandbox-probe.md` step 2.
  2. Three leadership questions.
  3. "As Excel".
  4. One general "next week" question, whose answer must not change.
  5. One question beyond four weeks.
- Test: `tests/test_daily_refresh.py`:
  - `test_the_agent_pack_runs_fifth`;
  - `test_a_failing_agent_pack_does_not_stop_the_refresh`;
  - `test_skip_agent_pack`;
  - and `tests/test_check_manifest.py` (existing).

- [ ] **Step 1: Write the failing refresh tests.**
- [ ] **Step 2: Run** `pytest tests/test_daily_refresh.py -q`.
  Expected: FAIL.
- [ ] **Step 3: Implement** the refresh step, the switch, the manifest, the
  README and the live-check doc.
- [ ] **Step 4: Run** the full suite, `node --test tests/*.test.js` and
  `scripts/check_public_safe.sh --tree --history` (if present) or the
  `git grep` brand check from `Arbeit/CLAUDE.md`. Expected: all green, no
  hits.
- [ ] **Step 5: Commit, merge to `main` and push.** Then hand Michael the list
  of changed files with their raw URLs and markers. The work machine cannot
  pull.
