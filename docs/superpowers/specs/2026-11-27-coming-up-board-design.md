# Coming up: a leadership outlook page built from the report's own scope

> **Changed 2026-12-16:** the focus week is always whole, from its Monday: the
> current week Monday to Thursday, the next one from Friday. "The rest of the
> current week, from today" below no longer holds.

**Date:** 2026-11-27
**Status:** draft — design agreed on the mockup, data questions open (see the end)
**Visual reference:** [`docs/mockups/coming-up.html`](../../mockups/coming-up.html), v0.2

## Problem

The head of corporate communications wants to see what leadership
communication is coming up, current every morning, without anybody assembling
it by hand. Today the
answer exists only in pieces: the calendar workbook covers the year, the agent
can be asked about "this week", and the leadership attention board shows
where executive time goes in aggregate. None of them answers the question
on one page: *which activities involve a GEB or GEB-1 member in the next few
weeks, and which of them need my attention?*

What the reader asked for:

- the activities involving GEB and GEB-1 members, and nobody else;
- next week in detail, the following weeks visible but secondary;
- internal against external, and priority, at a glance;
- a click for the detail of any activity;
- simple search and filtering;
- something that can be printed and taken into a meeting.

He does not want a chatbot answer as the product. The agent stays, for
follow-up questions; the page is what gets read.

## What the page answers

In the order a reader meets them:

1. **How busy is next week, and is anything critical in it?** Four tiles:
   activities next week, internal · external, share price sensitive (P1),
   short notice.
2. **Where does it cluster over the next four weeks?** One bar per day,
   grouped by week, a red dot on days with a P1 activity. Clicking a day
   opens its week and scrolls to it.
3. **What exactly is planned, day by day?** Next week as an agenda: who, what,
   internal or external, reach, priority. The three weeks after it are
   collapsed, each showing its counts and a one-line *Top* of its three most
   important activities.
4. **What is behind one entry?** A side drawer with the description and every
   planning field (see *Fields*).
5. **What can this page not see?** A footer naming what is missing from the
   source and how much of the view has incomplete data.

## Decisions

Each one was settled in review of the mockup; the reason is recorded so a later
change has something to argue against.

**One page with focus and horizon, not tabs.** A "7 days | 4 weeks" switch
hides whichever view is not selected. The reader's question is what is coming
that he needs to prepare for, and for that the horizon is context, not a
second report.

**Four calendar weeks, not 30 days.** Weeks are the unit everything collapses
into. Thirty days leaves a two-day stub week at the end that reads as an empty
week. "Next four weeks" is also the requester's own wording.

**The focus week is the working week ahead.** The page is rebuilt every
morning by the daily refresh, so the focus has to make sense on any day.
Monday to Thursday it is the rest of the current week, from today. Friday to
Sunday it is the next calendar week. A Friday run therefore shows exactly the
"what is on next week" snapshot the requester asked for, and a mid-week run
never hides the days still ahead in the current week. Weeks 2–4 are always
the three calendar weeks after the focus week. An earlier draft fixed the
focus on the next calendar week; that only fits a page built once a week on
Friday (2026-11-27).

**All priorities, P1 to P4.** GEB involvement narrows the population enough,
and the requester said not to filter by priority yet. P4 can be switched off
with a chip.

**Red means P1 and nothing else.** Share price sensitive is the one value on
the page that is a criticality. Active filter chips are dark grey, not the
design system's default red, so red keeps its meaning. Short notice uses RAG
amber, the system's colour for "needs attention". Bars and the strip are grey.

**No link into the planning studio.** The page is read on its own by people
who do not use the studio. Removed in review (mockup v0.2).

**Every entry is described as a plan.** Nothing in this source confirms that
an activity took place. The page says "planned" and "entered", never "ran",
and the footer says why weeks further out look emptier: activities are not
entered yet. That is not the same as less activity.

## Scope: which activities

The page reads the **same scope** as the calendar workbook and the agent pack,
built by `build_scope()` in [`pipeline/report/data.py`](../../../pipeline/report/data.py).
It does not filter the exports again. A second filter is a second answer to
"which activities are there", which is the failure this repository is built to
prevent.

| Filter | Setting | Why |
|---|---|---|
| Leadership | `executives="with"` | GEB and GEB-1 are both in the source field `bod_geb`. The separate "other executives" field is **not** counted, the same as everywhere else. The footnote says so. |
| Period | `date_from` = Monday of the focus week, `date_to` = Sunday four weeks later | Overlap rule from `ReportConfig.covers`: an activity running into the horizon is in it, even if it started before. |
| Priority | none excluded | see *Decisions* |
| Objectives | none excluded | The workbook drops catch-all-only rows because nobody plans against them. A leadership appearance is relevant whatever it is tagged with. |
| Archived | included | Archiving is a boundary of the source, not a judgement about the activity. |
| Hidden from public | **excluded, and counted** | The rule in [`2026-08-17-hide-from-public-design.md`](2026-08-17-hide-from-public-design.md) holds here as everywhere. The footer states how many rows it removed. *See open question 1.* |

**The focus week.** Its first day is the run date on Monday to Thursday, and
the following Monday on Friday to Sunday. It always ends on a Sunday.

| Run on | Focus | Horizon |
|---|---|---|
| Fri 27 Nov | Mon 30 Nov – Sun 6 Dec (week 49) | to Sun 27 Dec |
| Mon 30 Nov | Mon 30 Nov – Sun 6 Dec (week 49) | to Sun 27 Dec |
| Wed 2 Dec | Wed 2 Dec – Sun 6 Dec (rest of week 49) | to Sun 27 Dec |
| Sat 5 Dec | Mon 7 Dec – Sun 13 Dec (week 50) | to Sun 3 Jan |

Today is included Monday to Thursday, because a morning page is read before
the day's activities happen. A shortened focus week says so in its header
("rest of this week"), so three days of activity are not read as a quiet
week. `--today 2026-12-02` overrides the run date for re-runs and tests.

**Where a multi-day activity appears.** On its start day if that falls inside
the horizon. If it started earlier, on the first day of the horizon, labelled
"since <date>". It appears once, never once per day it runs. A multi-day
entry carries "until <date>". Each activity is counted once, in the week it
first appears.

**GEB and GEB-1 separately.** The source field holds both levels and cannot
separate them. The split needs the membership list (`--geb-members`), as it
does for the workbook. Without the list the page shows "GEB/GEB-1" on every
row, hides the *Level* filter, and says in the footer that the split is not
available. It never guesses a level from a title.

**Not in the source at all:** social media planned in Sprinklr. Named in the
footer on every run, not only when someone remembers.

## Fields

Everything the page shows already exists on the scope frame. The one new
derivation is the list of *which* completeness fields are blank. The frame
holds only the percentage today.

| Page | Source column on the frame | Notes |
|---|---|---|
| Who | `executives`, or `executives_geb` / `executives_geb1` with a list | Names, not roles. The page is never committed. |
| What | `activity_name` | |
| Sub-line | `channel` · `lead_team` | |
| Date | `start_day`, `end_day` | |
| Type | `source_type` | internal / external |
| Reach | `audience_band` | Planned audience band, never measured reach. External rows band as Unknown, because the external export has no size column. |
| Priority | `priority` → `derive.priority_number` + the source label | |
| Short notice flag | `lead_time_days < SHORT_NOTICE_DAYS` | The constant already exists in `config.py` (7). A blank lead time is not flagged. |
| Data % flag | `completeness < 100` | |
| Drawer: description | `activity_description` | "No description entered." when blank |
| Drawer: target audience | `target_audience` | |
| Drawer: divisions, region | `business_division`, `region_group` (+ `country`) | |
| Drawer: lead | `lead`, `lead_team` | |
| Drawer: campaign, pack | `campaign`, the resolved pack column | "Standalone activity" when none |
| Drawer: tracking ID | the tracking ID column | So an entry can be found in the source or asked about in the agent |
| Drawer: entered | `lead_time_days` | "Entered 26 days before its date" |
| Drawer: missing fields | **new:** blank fields among `COMPLETENESS_FIELDS_*` | Same field lists the percentage is computed from, so the two cannot disagree |

## How it is built

The same shape as the other boards: a frozen template, a renderer that only
substitutes, a golden file, and a script that joins them. One step is new: the
data object comes from the exports rather than from a hand-written JSON file.

```
exports ──> resolve_scope(config)          report_calendar.py, reused
              └─> coming_up.build_data()   NEW  pipeline/report/coming_up.py
                    └─> coming_up_render   NEW  validate · build_view · render
                          └─> template     NEW  pipeline/dashboard/coming-up.template.html
                                └─> CPLAN_coming-up.html   (step 4 of daily_refresh)
```

- **`pipeline/report/coming_up.py`**: `build_data(scope, run_date, focus_monday, export_date)`
  returns a plain dict. It holds no HTML, so it can be unit-tested on the
  report fixtures.
- **`pipeline/report/coming_up_render.py`**: `validate(data)`, `build_view(data)`,
  `render(view)` through [`template_engine`](../../../pipeline/report/template_engine.py).
  Registered as `coming-up` in `BOARDS` in
  [`report_dashboard.py`](../../../pipeline/scripts/report_dashboard.py), so
  `--check` and `--data` work as they do for every board.
- **`pipeline/dashboard/coming-up.template.html`**: the mockup's markup and
  styles, frozen, with row templates in the trailing `<!--ROWS -->` block.
  It comes with `coming-up.sample.json` (the mockup's synthetic data) and
  `coming-up.golden.html`.
- **`pipeline/scripts/report_coming_up.py`**: exports in, page out, with a
  `build(...)` function the daily refresh calls and a `main()` for running it
  alone. Flags: `--today`, `--geb-members`, `--input-dir`, `--out`. It reuses
  `report_calendar.resolve_scope`, so the membership list and the pack
  resolution behave identically.
- **`comingup.cmd` / `comingup.ps1`**: a double-click launcher in the root for
  a run outside the refresh, pure ASCII and PowerShell 5.1-safe like the
  others. `-NoOpen` and `-Today` pass through.
- **Output** is one file with a **fixed name**, `CPLAN_coming-up.html`,
  overwritten on every run, in `<OneDrive>/Projekte/CPLAN/Output/coming-up/`.
  The folder is created only when `Projekte/CPLAN/Input` exists, the rule
  `resolve_builder_output_dir()` in
  [`build_agent_pack.py`](../../../pipeline/scripts/build_agent_pack.py)
  already follows. Without it the page goes to `pipeline/output/reports/`
  (gitignored). *Output*, not *Input*: a page meant to be shared does not
  belong in the folder the exports land in (changed from the first draft,
  2026-11-27). A fixed name means one link that is always current. A dated
  file per run would leave the reader to work out which copy is newest, and
  the header already carries the date.
- **`check.ps1`**: the new script, renderer, template and launcher, and the
  changed `daily_refresh.py` and `refresh.ps1`, join or update the manifest
  with markers in the same commit.

### Built by the daily refresh

The page is **step 4 of 4** in
[`daily_refresh.py`](../../../pipeline/scripts/daily_refresh.py), after the
standalone studio export, so `refresh.cmd` produces it with no extra click.

- **Never fatal, same as step 3.** The refresh has done its job once the
  database is current. A failure here (a missing membership list, an output
  file locked by a sync client) is caught, named in one line with the command
  to rerun it alone, and the refresh still exits zero.
- **It reads the CSV exports, not the database**, like the workbook and the
  pack. So it also runs under `--skip-pipeline`, and a database problem
  cannot stop it. Steps 1 and 4 read the same files on the same run, so they
  cannot differ in vintage.
- **The membership list** is found the way `report.cmd` finds it. Without one
  the page is still written, without the GEB/GEB-1 split (see *Scope*), and
  the step's log line says so.
- **`--skip-coming-up`** on `daily_refresh.py` and **`-NoComingUp`** on
  `refresh.ps1` skip it, mirroring `--skip-standalone`.
- **The log line names the file and the focus week**, e.g.
  `Wrote ...\CPLAN_coming-up.html (week 49, 14 + 19 activities)`, so a run
  that read an old export shows it in the refresh window, not only on the
  page.
- [`docs/DAILY_ROUTINE.md`](../../DAILY_ROUTINE.md) step 4 and the README's
  refresh section say that the refresh now also writes this page, and where.

### The page works without JavaScript

The rows are **rendered on the server** through row templates, all four weeks
expanded. The script only enhances the page: it collapses weeks 2–4, wires the
filters, search, strip and drawer, and recomputes counts.

The reason is where the file is opened. A page opened from a SharePoint or
Teams preview, or as a mail attachment, can arrive with its scripts blocked.
Without the server-rendered rows it would arrive empty, and an empty page that
looks deliberate is a wrong answer. With them it degrades to a complete,
printable list. It also keeps the existing rule that every style literal comes
from the template, and lets the golden file describe the whole page.

### The drawer's data goes through the escaping, not around it

`template_engine` escapes every value, and that rule should get no exception.
So the drawer's per-activity detail is substituted as escaped JSON into a
**hidden element** (`<div id="board-data" hidden>{{ detail_json }}</div>`),
not into a `<script>` block. Text inside a script tag is not entity-decoded,
so escaped JSON there would break. Text in an ordinary element is decoded:
the script reads `textContent` and parses it, and nothing the source contains
can close a tag.

### No outside requests

No CDN, no web font, no image. The page has to open on a work machine from a
synced folder with no network assumptions.

## Agreement with the agent

The page and the agent answer the same question from the same data. If they
disagree, the reader can't tell which one is wrong. So:

- **A reconciliation test:** for a fixture scope, the number of activities in
  `build_data()` equals the number of `05-activities.csv` rows with
  `GEB/GEB-1 involved = Yes` overlapping the same horizon (the pack applies no
  leadership filter and no period, so the test applies both).
- **The same date on both:** the page's header shows the generation time and
  the date of the newest export file. "Data as of" uses the export date,
  because a page generated today from last week's export is last week's data.
  If the export is more than three days older than the run, the header says so
  in amber.
- **Agent changes are a separate spec:** the reader's own questions as
  instructions and evaluation cases, and a pre-computed "coming up for
  GEB/GEB-1" block in the pack. It waits for the requester's answers on
  questions, answer format, sensitivity and refresh time.

## Print

The **Print** button and the browser's own print both give: the header, the
tiles, the strip, the active filters in words ("Filtered: External, P1. Not
every activity in the horizon is shown."), the focus week in full, then weeks
2–4 in a compact form (who, what, type, priority) on A4 portrait. Drawer,
controls and chevrons are not printed. The reader's expanded state is restored
after printing.

## Tests

- `tests/test_coming_up.py` on the report fixtures:
  - focus week for every weekday, including the four rows of the table in
    *Scope* and a run across the year boundary;
  - an activity starting before the horizon appears on its first day,
    labelled "since";
  - an activity is never counted twice;
  - the hidden-from-public count reaches the footer;
  - without a membership list there is no level filter and no level guessed;
  - short notice at 6 and 7 days, and with a blank lead time;
  - the missing-field list agrees with the percentage.
- `tests/test_report_dashboard.py`: the `coming-up` board matches its golden
  file; `validate` catches tile counts that do not add up to the rows.
- `tests/test_daily_refresh.py`: step 4 runs after step 3, a failure in it
  leaves the exit code at zero and prints the rerun command, and
  `--skip-coming-up` skips it.
- The reconciliation test against the pack (above).
- A check that the rendered page contains no `http` URL and no unescaped `<`
  inside the data element.
- A Playwright smoke test for search, auto-open, the drawer and print state,
  skipped where Playwright is not installed, as the manual-screenshot script
  already is.

## Out of scope

- Bringing Sprinklr data in. The page names the gap and does not fill it.
- Running the refresh unattended. The page is as current as the last time
  someone ran `refresh.cmd`, and its header says when that was.
- Changing the agent (separate spec, see above).
- Horizons other than four weeks, or a "this week" view.
- Distribution by mail.

## Open questions

1. **Hidden-from-public activities and a leadership reader.** The rule removes
   them from every output. On this page they may be exactly the activities
   the reader most needs: a confidential announcement involving the CEO. The
   options are keeping the rule (default, as written above), or a separate,
   access-restricted variant that includes them. The second is a decision for
   the requester and the data owner, not a build question.
2. **P1 visibility.** May "share price sensitive" entries appear on a page that
   is stored in a shared folder? Same owner as question 1.
3. **Membership list upkeep.** The GEB/GEB-1 split is only as current as the
   list. Who keeps it, and is it in the OneDrive folder or passed by hand?
4. **Who runs it.** The page is as current as the last refresh. Who is the
   named backup for `refresh.cmd`, and by what time each morning must the page
   be there?
