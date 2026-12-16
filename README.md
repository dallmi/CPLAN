# CPLAN - Communication Planning Dashboard

Python pipeline that reads communication activity CSVs (exported via Power Automate from SharePoint Lists) and produces a self-contained HTML dashboard.

## Product knowledge

The organisation-neutral domain model, current SharePoint-backed entry forms, tracking-ID logic, implementation status, and known gaps are documented in [`docs/CPLAN_KNOWLEDGE_BASE.md`](docs/CPLAN_KNOWLEDGE_BASE.md).

Source screenshots are local reference material only. The `pictures/` directory is ignored and must never be committed. Repository content must use generic organisation terminology and synthetic examples; do not include company branding, personal names, production identifiers, or confidential source content.

## Planning studio

The planning studio (`pipeline/studio/`) sits alongside the original Parquet-fed dashboard described below. It is backed by a local FastAPI + PostgreSQL/SQLite API instead of a static snapshot — see [`pipeline/api/README.md`](pipeline/api/README.md) for setup. Earlier snapshot studios were superseded and removed; their implementations live in git history.

**Corp quick-start (no admin rights, no external database):**

```bash
PYTHONPATH= .venv/bin/python -m pip install -r pipeline/api/requirements.txt
PYTHONPATH=. .venv/bin/python -m pipeline.api.setup_backend --backend postgres-embedded
PYTHONPATH=. .venv/bin/python -m pipeline.api.ensure_db     # schema only; skip if import_snapshot ran (it creates it too)
PYTHONPATH=. .venv/bin/python -m pipeline.api.import_snapshot
PYTHONPATH=. .venv/bin/python -m pipeline.api.setup_roles   # multi-user only: roles + RLS (see pipeline/api/README.md)
PYTHONPATH=. .venv/bin/python pipeline/scripts/start_cplan.py
```

Multi-user access control (login, viewer/contributor/editor/admin) is documented in [`pipeline/api/README.md`](pipeline/api/README.md#authentication--roles).

A portal (landing page with project tiles, a users list and a user × project access matrix) is available — see [`pipeline/api/README.md`](pipeline/api/README.md#portal). Its project page carries a hand-authored user manual illustrated with real screenshots; after a portal or studio UI change, refresh them with:

```bash
CPLAN_DB_PASSWORD=<password> docker compose up -d db
CPLAN_TEST_DATABASE_URL=postgresql+psycopg://cplan:<password>@127.0.0.1:55432/cplan \
    PYTHONPATH=. .venv/bin/python pipeline/scripts/capture_manual_shots.py
```

`pipeline/scripts/capture_manual_shots.py` provisions a disposable PostgreSQL database (schema, roles, seed data), drives the studio and the portal through Playwright, saves nine PNGs to `pipeline/portal/projects/cplan/assets/`, and drops the database again — repeatable, and safe on a shared server. Playwright is a development-only dependency (`requirements-dev.txt`, `pip install -r requirements-dev.txt` then `playwright install chromium`); it is never imported by the portal itself. The captured PNGs are committed, so a checkout with no Playwright installed still serves a working manual with its existing pictures — only regenerating them needs the dev dependency. Inspect every PNG by hand before committing: the seed data is organisation-neutral by construction, but a screenshot is still a screenshot.

### Pictures a project publishes

Every image a project shows lives in one directory, declared at the top of its `resources.json`:

```json
{
  "assets": "pipeline/portal/projects/cplan/assets",
  "logo": "logo.png"
}
```

`assets` is the store — the manual's nine screenshots are in it, and so is anything added later. `logo` names the file within it that stands for the project: the portal puts it on the project's tile, left of the name. It is a *file name*, not a path, so a picture cannot be declared from somewhere else in the repository, and the whole store stays in one place.

Drop a new picture in, name it in the manifest, and it is served — behind the session, at `/project/{slug}/assets/{name}`, exactly as private as the project itself. Nothing is public: a logo is a hint about what the organisation runs. Declaring a file that is not there yet is not an error; the tile reads as it did before, so the declaration and the picture can land in either order. Sizing is the portal's job (28 px tall, capped at 104 px wide, undistorted), so any reasonable PNG or SVG fits without being prepared first — but check a picture for organisation branding before committing it, the same rule the screenshots follow.

`--backend postgres-embedded` is the recommended corp default: a real PostgreSQL 16, run as an unprivileged local process via [`pgserver`](https://pypi.org/project/pgserver/) — no admin rights, no installer, no external service. SQLite (`--backend sqlite`) remains the zero-dependency fallback when even that is not wanted. See [`pipeline/api/README.md`](pipeline/api/README.md#embedded-postgresql---backend-postgres-embedded) for the data-directory story, `cplan_db.py --status`/`--stop`, and the pg_dump-to-production path.

`GET /api/activities` deliberately returns the full result set with no pagination — the deployment target is local, single-user use. Revisit if the dataset outgrows an unpaginated response.

## MCP server

An optional read-only [MCP](https://modelcontextprotocol.io) server (`pipeline/mcp/`) exposes the planning data to AI agents over stdio — six tools for searching activities, inspecting planning gaps and counting volumes, on a database connection that refuses writes. It needs no running API server. See [`pipeline/mcp/README.md`](pipeline/mcp/README.md).

## Architecture

```
OneDrive sync folder          pipeline/
  (or pipeline/input/)          process_cplan.py   <- ETL script
  *.csv  ──────────────────>    data/cplan.db      <- DuckDB database
                                output/communications.parquet
                                output/communications.json
                                output/reports/*.xlsx  <- calendar reports
                                dashboard/index.html  <- HTML dashboard
```

## Prerequisites

```
pip install pandas duckdb pyarrow openpyxl
```

## Commit guard — do this in every clone

This repository is public. Two things must never reach a commit: the
organisation's name, and an absolute path from the machine you work on — which
on most machines here spells out the organisation in its directory names.
Both have got in before, past a check that ran `git grep` on a file that was
not yet tracked and so matched nothing.

```bash
git config core.hooksPath .githooks
cp forbidden-terms.txt.example forbidden-terms.txt   # then fill in the real terms
```

The hook reads the staged diff — the thing that is actually about to become
history — and refuses the commit with the file and line it objects to. The
path half needs no configuration and runs from the moment `core.hooksPath` is
set. The term half reads `forbidden-terms.txt`, which is gitignored: a
committed list of words that must not appear in the repository would put every
one of them in the repository. Its `.example` carries placeholders, the same
arrangement `geb-members.csv` uses.

`tests/test_commit_guard.py` covers both halves, including that the hook names
no forbidden term itself and that removing a bad line is never blocked by the
line being in the diff.

## Usage

```bash
# Process all input CSVs and generate outputs
python pipeline/scripts/process_cplan.py

# Preview data without writing outputs
python pipeline/scripts/process_cplan.py --preview

# Full refresh (delete DB and reprocess)
python pipeline/scripts/process_cplan.py --full-refresh

# Build the standalone (double-clickable) dashboard from the current outputs
python pipeline/scripts/build_standalone.py
```

### Calendar report

On Windows, double-click `report.cmd` — it resolves the interpreter the same
way the other launchers do (`CPLAN_PYTHON`, then an active venv, then the
repo's `.venv`) and opens the workbook when it is done. `report.cmd -NoOpen`
writes it without opening; `-Out`, `-InputDir` and `-GebMembers` are passed
through.

```bash
# Generate the .xlsx planning report from the CSV exports (no database needed)
python pipeline/scripts/report_calendar.py
```

Edit the `CONFIG` block at the top of
[`pipeline/scripts/report_calendar.py`](pipeline/scripts/report_calendar.py) to
change the period, the senior-executive criterion and the audience-size
criterion. The design is documented in
[`docs/superpowers/specs/2026-07-30-calendar-report-design.md`](docs/superpowers/specs/2026-07-30-calendar-report-design.md).

### Agent pack

The same report in a shape a retrieval agent can read. The workbook cannot be
grounded on: its meaning lives in merged headers, collapsed outlines and
formulas, and a formula written by `openpyxl` carries no cached value at all —
on the Executive Summary the share formula *is* the row label, so an indexer
reads neither the percentage nor what it describes.

```bash
python pipeline/scripts/build_agent_pack.py            # same period flags as the report
```

On Windows, double-click `agentpack.cmd`. It takes the same period flags as
`report.cmd`; running both with the same flags is what makes them two
renderings of one report rather than two reports.

The pack is built in memory and written only where it is read — there is no
folder of copies in between, so there is no second vintage of a figure for
anyone to upload by mistake. Every run writes one copy of each thing:

| Where | What |
|---|---|
| the agent's own folder (`CPLAN/agent` in the synced library) | the knowledge files `01`–`18` — see [The same pack for Agent Builder](#the-same-pack-for-agent-builder) |
| the dashboard folder (`CPLAN/dashboard` in the same library) | written by the refresh, not by the pack: `WeekAhead.html` and `cplan_studio_standalone.html` — see [Week Ahead page](#week-ahead-page) |
| `<out>/agent-builder/` | what is pasted or read: `instructions.md`, `description.txt`, `starter-prompts.md`, `README.txt`, and `checklist.md` — questions with computed answers. **Never uploaded**: an agent that can read the answer key passes without computing anything |
| `<out>/skills/` | only with `--skills` (`agentpack.cmd -Skills`), for a surface that takes skills: `cplan-skill.zip` (the data, `SKILL.md` at the root), `chart-standards-skill.zip` and `cplan-dashboards-skill.zip` (rules and boards, rebuilt identically every run), `agent-instructions.md` (the Studio prompt, one find-and-replace of `<ORGANISATION>`), `evaluation.csv` (safe to import: never grounded on) and `checklist.md` |

`<out>` is `--out-dir` (`-OutDir` on the launchers), else the `CPLAN_OUT_DIR`
environment variable, else OneDrive's `Projekte/CPLAN/Output` — created beside
`Input` only when `Input` exists, which proves the folder really syncs — else
`pipeline/output/` (gitignored: production figures). A named folder must exist;
a mistyped one stops the run before it reads anything. `Input` holds the
exports and nothing else.

**The pack's scope is wider than the workbook's.** The report is a planning
instrument and drops what nobody plans against — priority 4, and rows tagged
with nothing but the catch-all objective. The agent answers questions, and
"which deprioritised activities are coming up" deserves an answer, so
`agent_pack.pack_config` drops those two filters. The period is untouched.

That makes the two disagree about how many activities there are, which is
normally the failure this repository is built to prevent. It is survivable only
because it is visible from both ends: every row in `05-activities.csv` carries
`in_report` and `report_exclusion`, counting `in_report = Yes` reproduces the
workbook exactly, and `01-summary.txt` states how many rows the difference
covers. A silent divergence would be a wrong number that looks right.

On the skill surface the data reaches the agent through the skill, not
through a knowledge source. A `pack/` folder was one until two probes showed it
was never reached for: a needle
question found its row by reading the file — and caught that the tracking ID in
the question was missing a letter — and a counting question answered by
examining all 1,385 rows, which is the one thing chunked retrieval cannot do.
Both still answered with the knowledge source removed.

A second grounding path that is never taken still has to be re-uploaded on
every refresh, and a pack refreshed on one path and not the other hands the
agent two vintages of the same figure. The fallback it bought was also the
wrong one: if the skill fails to load, its rules do not load either, so an
answer grounded on the index alone is an answer without them — which looks
right and is not.

#### "What is on this week" is read, not filtered

A real run answered "all eScreens activities this week" with two of the four.
The agent said afterwards exactly what it had done: it had filtered on the
start date instead of testing the overlap, and it had worked from the rows
retrieval happened to return rather than from every row of
`05-activities.csv`. Both halves were the pack's doing, not the agent's.

Every week-shaped thing in the pack used to label an activity by the week it
STARTS in — one `ISO week` column, and one count per week in `04-calendar.csv`
— so no file could answer which activities were *running* in a week. The
glossary meanwhile carried two rules that did not resolve the question between
them: "scope is an overlap test, not a start-date test" eleven lines above "a
weekly count places each activity once, in the week it starts". Neither wrote
the filter down. And a filter over a portfolio far larger than any retrieval
index returns whole is not a filter at all: it returns a short list that looks
complete.

Four changes, and the first is the one that matters:

- **`09-week-roster.csv`** — one row per week × activity, for every activity
  RUNNING in that week, over a window from four weeks before the data date to
  twelve after. A week is read off it, not calculated. `starts_this_week`
  separates what is new from what is still running. It is skipped where the
  data date falls outside the plan's own weeks, because an empty roster asserts
  "nothing is planned" — the strongest claim in the pack, and one it would not
  have measured; `01-summary.txt` says so in words wherever it is skipped.
- **`Start week`, `End week`, `Active weeks`** in `05-activities.csv`, where
  there used to be `ISO week` alone. The rename is half the fix: a column
  called `ISO week` on a row that also carries `End` reads as "the week this is
  on". `Active weeks` spells out every week the run touches, space-separated so
  each label survives as its own token — while `2026-W34` appeared only on rows
  starting that week, no rule written in prose could make a chunked read return
  an activity that started earlier and was still going.
- **`starting` and `active`** in `04-calendar.csv`, where there used to be one
  column called `activities`. `starting` partitions the portfolio and adds up;
  `active` counts every activity whose run touches the week and does not. A
  week in the middle of a long run now has a row at all — before, "nothing
  starts here" and "nothing is happening here" were the same absence.
- **One rule with the filter in it**, replacing the two that did not resolve:
  `Start <= period end AND End >= period start`, plus where to read the answer
  instead of deriving it. `01-summary.txt` also resolves the data date to an
  ISO week with its Monday and Sunday, so "this week" means something before
  anyone answers it, and states how many activities are running on that date
  beside the three start-based horizon buckets.

The MCP server had the same asymmetry and got the same treatment: `active_from`
/ `active_to` on every filtered tool, and `count_mode="starting"|"active"` on
`calendar_load`. The overlap window was always expressible there — `start_before`
AND `end_after`, in that crossed pairing — which is exactly why it was got
wrong: the obvious reading of "activities in this week" is the two arguments
that share the word `start`, and those answer a different question while
looking like they answered this one.

Every probe question in `checklist.md` was worded "how many activities *start*
in …", which is honest about the data as it was and is why the harness never
caught this: it only ever asked the question the wrong logic answers correctly.
One now asks how many are *running* in a week, and picks the week where the two
logics disagree most, so a start-date filter fails it.

This holds at 1,385 rows. If the plan grows to several thousand the file will
stop fitting in one read, and a knowledge source becomes the only way to find a
single row again. The signal is in the answers: the agent stops writing
"examined all N rows" and starts naming a subset.

`.txt` rather than `.md` because Markdown is not on the crawled-extension list,
and a file that is not crawled is not retrievable. The calendar is long rather
than wide — one row per block × value × week — so a row keeps its meaning
wherever the file is chunked, and every row carries an `overlaps` column
because only `block=TOTAL` sums to the portfolio.

`tests/test_agent_pack.py` holds the pack and the workbook to each other; both
resolve their scope through the same `resolve_scope`.

The combined leadership field can be split into GEB and GEB-1 with
`--geb-members path/to/list.xlsx` (or `report.ps1 -GebMembers ...`,
`agentpack.ps1 -GebMembers ...`). The file names each GEB member by email
and/or display name, in two columns headed `email` and `name`. Either format is
read, chosen by the extension:

- **`geb-members.xlsx`** — the easier one to keep by hand. Excel's own
  encoding, no separator to get wrong, and a `Last, First` name needs no
  quoting.
- **`geb-members.csv`** — must be saved as *CSV UTF-8*, comma-separated. On a
  German locale Excel writes semicolons, which the reader rejects by name.
  `geb-members.csv.example` is the committed template.

An optional third column, `level`, marks the Board of Directors. The source
field carries the board as well as GEB and GEB-1, and without this column a
Chairman recorded on an activity would be filed as GEB-1, because anyone not on
the list counts as GEB-1. Put `BoD` on a board member's row and leave it empty
(or write `GEB`) for a GEB member. Any other value is refused with the row it
sits on, and so is a person listed at two levels. Where the list names at least
one BoD member, the workbook gets a BoD block above GEB, the agent pack a
"BoD members" column and `executives_bod` blocks, and the coming-up page a BoD
level. A list without a BoD row produces exactly what it did before.

Both are gitignored because they name real people. Placed in the repository
root, either is found without passing the flag; holding *both* is an error
rather than a precedence rule, so a stale copy cannot quietly outrank the list
being edited. With no default file present, the two levels stay combined
exactly as before. A `--geb-members` path that does not exist is treated as a
typo, not as "no list": the report aborts with an error instead of silently
falling back to the combined field.

The agent pack takes the same list, through the same `resolve_scope`, and both
deliveries carry the result:

| | Without a list | With one |
|---|---|---|
| `04-calendar.csv`, `06-breakdowns.csv` | `block=executives` | `block=executives_geb` and `block=executives_geb1` (and `block=executives_bod` in the breakdowns when the list names a board member) |
| `01-summary.txt` | `With GEB/GEB-1 involvement` | plus `With GEB involvement`, named as a subset (and `With BoD involvement` with a board member) |
| `02-glossary.txt` | never name a GEB member | the blocks separate the levels, and the list is the source |
| `03-data-quality.txt` | — | `GEB list entries`, `GEB list entries never matched` |
| `05-activities.csv` | `GEB/GEB-1 members` | plus `GEB members` and `GEB-1 members` (and `BoD members` before them with a board member) |

The prose matters as much as the figures here. An agent believes a sentence
about the data over the data — that is what the sentence is for — so a pack
whose blocks separate the levels while its glossary says nothing can is worse
than one that never split them. `02-glossary.txt` therefore follows the run,
and the pasted prompts, which stay put while the pack is rebuilt underneath
them, describe both states rather than assert either.

What does *not* change with a list: no GEB-1 line in the summary (an activity
can name people at both levels, so the two would not partition the combined
figure), and no board label reading "GEB" — every panel on *Leadership
attention* counts the combined field.

#### The same pack for Agent Builder

Publishing through Copilot Studio needs registration and review. Agent Builder
in Microsoft 365 Copilot needs neither — an agent built there is shared with
named people, or exported as a ZIP for an administrator, the day it is
finished. `agentpack.cmd` writes that delivery: the knowledge files into the
agent's own folder, and the files to paste into `<out>/agent-builder/`.
`README.txt` in that folder is the four steps in order.

Both come from one command deliberately. A prompt pasted from one day beside
knowledge from another can name a file the agent does not hold, with nothing
on either folder saying so.

The surface holds 8,000 characters of Instructions and **no skill packages at
all**, so the two skills have nowhere to go: `11-reading-guide.txt` and
`12-chart-standards.txt` ship as knowledge files instead, and `upload/` holds
those two, the board files `13`–`15-*.txt`, the Week Ahead contract and tool
(`16-week-ahead.txt`, `17-week-ahead-tool.txt`), the drawing code
(`18-board-draw.txt`, always last), and the data files — **fifteen** sources
where no optional data file was written, **eighteen** with `07-packs.csv`,
`09-week-roster.csv` and `10-week-ahead.csv`, against a limit of twenty. Every
count is real: those three files are optional, and the folder is grounded on
whole whichever were produced. When the numbering moves, the run removes the
old numbers from the folder it writes.

**Week Ahead in the agent.** A question about what executives, GEB/GEB-1 or
the board are doing in the coming four weeks is answered with the Week Ahead
page's own rows: `10-week-ahead.csv` is the page's data in its export order,
and `17-week-ahead-tool.txt` is a stdlib-only tool (bundled from
`pipeline/report/week_frame.py`, `xlsx_writer.py` and `week_ahead_tool.py`)
that the agent executes. It filters on the page's controls and on every
workbook column, prints a six-column table for the chat, and on "as Excel"
writes the page's workbook for the same filter. The browser test holds that
workbook to the page's download byte for byte. Before relying on it, run the
checks in [`docs/week-ahead-agent-live-check.md`](docs/week-ahead-agent-live-check.md).
Design: [`docs/superpowers/specs/2026-11-30-week-ahead-in-the-agent-design.md`](docs/superpowers/specs/2026-11-30-week-ahead-in-the-agent-design.md).
`checklist.md` stays out because an agent that can read the answer key passes
without computing anything.

##### The knowledge is written where the agent reads it

The knowledge files are written straight into the agent's **own** folder, and
nowhere else. They used to be written to an upload folder and a pack folder
and then copied: three synced copies of one figure, any of which could fall
behind while still looking full.

Everything is built before anything is written, so a run that fails leaves the
agent yesterday's complete set rather than half of today's. Each file is
written under a hidden temporary name and renamed into place, so the sync
never carries half a file, and `01-summary.txt` is written last.

That folder is not named in this repository, because it cannot be. It sits in a
synced document library, under a tenant and a site that differ per machine, per
person and per agent. Its *shape* is what the run looks for: a folder called
`CPLAN/agent`, one or two levels below the user profile. Creating it in
Explorer is the whole instruction. `-AgentDir` names one instead, and so does
`CPLAN_AGENT_DIR`; two candidate folders and none is written to, because the
wrong knowledge in the right place is not visible from either.

Only the numbered knowledge files are written there — never `checklist.md`,
never `instructions.md`: everything in that folder is grounded on. Numbered
files an earlier run left behind are removed, and that half
cannot be skipped: the numbering shifts whenever a file is added — the boards
moved from `09`–`11` to `10`–`12` when the chart rules became a knowledge file,
and to `12`–`13` when the week roster joined the data files — so copying alone
leaves the previous run's board beside this run's, both retrievable and both
looking current. The same sweep removes an optional file this run did not
produce, so a failed Week Ahead step cannot leave yesterday's rows under
today's summary. Anything else in the folder is left alone.

With no such folder anywhere, the knowledge files go to
`<out>/agent-builder/upload/` instead, for a hand upload. A folder that was
named and is not there, or two candidates, write no knowledge at all and end
the run with exit code `3`: the pack was built and the paste-in files written,
and only the agent's folder was not. A machine that used `upload/` before it
had an agent folder is told that the old folder is no longer written.

The prompt is a separate hand-written literal rather than the Studio one with
sections removed: which rules survive a compression to 8,000 characters is an
editorial judgement, and `tests/test_agent_builder.py` holds it to a named list
of the rules whose absence makes an answer *wrong* rather than merely duller.
The palette and the red-to-white ratio move up into it, because a knowledge
file is retrieved rather than loaded — a missed document should cost an ugly
chart, not an off-brand one.

This inverts two decisions made deliberately next door: the rules were moved
*out* of Instructions into skills, and the knowledge source was *removed* after
two probes showed it was never reached for. Both inversions are forced by the
surface rather than chosen. The consequence to watch is the one those probes
found — counting over `05-activities.csv` worked because the agent read the
file whole, and chunked retrieval is the one thing that cannot. `01-summary.txt`
and `06-breakdowns.csv` pre-compute what they can; the signal that it is not
enough is the agent no longer writing "examined all N rows".

The design is in
[`docs/superpowers/specs/2026-08-07-agent-builder-variant-design.md`](docs/superpowers/specs/2026-08-07-agent-builder-variant-design.md).

## Daily workflow

[`docs/DAILY_ROUTINE.md`](docs/DAILY_ROUTINE.md) is the operator's short version: the Windows launchers in the order to run them, and what to do when one refuses to start.

For the database-backed planning studio, `pipeline/scripts/daily_refresh.py` runs the whole daily refresh as one command: the CSV pipeline above, then the database sync (`pipeline/api/sync_snapshot.py`) that mirrors the result into the CPLAN database.

```bash
# Pipeline + sync + standalone export (the normal daily run)
PYTHONPATH=. .venv/bin/python -m pipeline.scripts.daily_refresh

# Sync only — reuse the parquet snapshot already on disk, skip the CSV step
PYTHONPATH=. .venv/bin/python -m pipeline.scripts.daily_refresh --skip-pipeline

# Leave the standalone export out
PYTHONPATH=. .venv/bin/python -m pipeline.scripts.daily_refresh --skip-standalone

# Leave the Week Ahead page out
PYTHONPATH=. .venv/bin/python -m pipeline.scripts.daily_refresh --skip-coming-up

# Leave the agent pack out
PYTHONPATH=. .venv/bin/python -m pipeline.scripts.daily_refresh --skip-agent-pack

# Deliver the agent-builder files under another folder
PYTHONPATH=. .venv/bin/python -m pipeline.scripts.daily_refresh --out-dir /path/to/folder
```

`--out-dir` (`refresh.cmd -OutDir`, or `CPLAN_OUT_DIR` for every command at
once) moves the agent-builder files, and the Week Ahead page on a machine
without a dashboard folder; the folder must exist. It is meant for a scheduler
that wants a run's deliveries somewhere else. The working data of steps 1–3
stays where the pipeline reads it.

Two folders in the synced library are found rather than configured, the same
way: `CPLAN/agent` for the agent's knowledge and `CPLAN/dashboard` for the two
HTML files people open, one or two levels below the user profile. `--out-dir`
moves neither. `CPLAN_AGENT_DIR` and `CPLAN_DASHBOARD_DIR` name them when the
search cannot; two candidates, or a named folder that is missing, and nothing
is written there.

The fourth step writes the Week Ahead page (below). Like the standalone export
it never fails the refresh: it reads the CSV exports, not the database, so the
refresh has done its job before it starts.

The fifth step rebuilds the agent pack (`agentpack.cmd` without arguments:
the period in `CONFIG`, the Week Ahead data, the knowledge written into the
agent's folder), so the agent's "next week" is as fresh as the page's. It never fails
the refresh either; `refresh.cmd -NoAgentPack` skips it.

### Week Ahead page

One HTML page for the head of corporate communications: the activities with a
GEB or GEB-1 member recorded on them, in the focus week and the three calendar
weeks after it. The focus week is this week Monday to Thursday and next week
from Friday on, always whole from its Monday. It reads the same scope as the calendar workbook and the agent
pack, through `report_calendar.resolve_scope`, so the three agree on which
activities exist.

```bash
PYTHONPATH=. .venv/bin/python -m pipeline.scripts.report_coming_up
PYTHONPATH=. .venv/bin/python -m pipeline.scripts.report_coming_up --today 2026-12-02
```

On Windows the daily refresh writes it; `comingup.cmd` writes it on its own
(`-Today`, `-NoOpen`, `-GebMembers`, `-InputDir`, `-Out`, `-DashboardDir`,
`-OutDir` pass through). It is always `WeekAhead.html`, in the dashboard
folder (`CPLAN/dashboard` in the synced library, or `CPLAN_DASHBOARD_DIR`).
On a machine without one it goes to `<out>/coming-up/` — OneDrive's CPLAN
`Output/coming-up/` when the CPLAN `Input` folder exists and
`pipeline/output/coming-up/` otherwise. A copy left under the old name,
`CPLAN_coming-up.html`, is named in the log until it is moved away. The rows are rendered on the server, so a copy opened where scripts
are blocked still shows the complete list. Activities that share a
communication pack collapse into one pack row with their supporting
activities (same pack, no GEB/GEB-1 member) underneath; the figures count
GEB/GEB-1 activities only. A pack running more than 8 weeks is a series rather
than a moment: its activities stay single rows with a "Series" tag, and a pack row
shows only in the weeks where it has a GEB/GEB-1 activity.

A second way builds the same page in Power Automate, with no machine running:
[`pipeline/cloud/README.md`](pipeline/cloud/README.md) (tested locally, not yet
in the real environment).

The filters sit in a bar at the top of the page that stays in view while the
list scrolls: a search box, then Executive, Level, Type and Priority, and under
**Advanced** Division, Region, Lead team and Channel. Each filter is a list of
checkboxes with a count beside every value. Within one filter any ticked value
may match; every filter in use must match. Executive lists the board first,
then GEB, then GEB-1, each by number of activities, and takes more than one
name. The filters in use show as chips under the bar, each removable on its
own, with **Clear all** beside them.

Two exports, both in the browser and offline:

- **Export to Excel** opens a small menu, next week or all four weeks, and
  writes what the page shows for that period, with the current filters applied. Packs are collapsible groups, and
  dates are real date cells. The writer is the studio's own
  `pipeline/studio/xlsx.js`, inlined into the page.
- **One-pager (PDF)** prints the focus week, Monday to Friday (a weekend day
  only when something is planned on it), for an executive on one A4 landscape
  page: four figures, what stands out (share-price-sensitive and high-reach
  external activities), the week by day with one card per activity, and one
  line for each later week. It follows the filters and says so, and a busy week
  is made denser until it fits one page. Only when a day still has to leave
  activities out does the full list follow, by day, and the day on page 1
  points to it. The list takes pages 2 and 3 at most, each with its own head;
  a still fuller week lists each day's most important activities and leaves
  the rest to the Excel export. The button saves the PDF straight to the
  downloads, named after the week, with no print dialog; Alt-click opens the
  print dialog with the same sheet instead.

  **The PDF has no layout of its own.** `pipeline/studio/pdf.js`, inlined into
  the page, draws the laid-out HTML sheet as a vector PDF: every word where the
  browser put it, every border and fill. So a change to the one-pager is made
  in the sheet (`coming-up.template.html`, the `op-` classes and
  `buildOnePager`) and reaches the PDF by itself. The writer draws text, solid
  borders and solid fills, nothing else; a sheet that needs more (an image,
  `::before` content, rounded corners, a shadow) must teach `pdf.js` first.
  `test_the_sheet_uses_only_what_the_pdf_writer_draws` fails until it has, and
  `test_the_pdf_shows_every_word_of_the_sheet_and_nothing_else` holds the PDF
  to the sheet word for word.

Design: [`docs/superpowers/specs/2026-11-27-coming-up-exports-design.md`](docs/superpowers/specs/2026-11-27-coming-up-exports-design.md). Design: [`docs/superpowers/specs/2026-11-27-coming-up-event-grouping-design.md`](docs/superpowers/specs/2026-11-27-coming-up-event-grouping-design.md). The frozen template and its golden
file are checked like every other board:
`python pipeline/scripts/report_dashboard.py --board coming-up --check`.
Design: [`docs/superpowers/specs/2026-11-27-coming-up-board-design.md`](docs/superpowers/specs/2026-11-27-coming-up-board-design.md).

### Time-zone check (before a refresh, when the export changed)

```bash
PYTHONPATH=. .venv/bin/python -m pipeline.scripts.check_time_zones

# ...and which regions and lead teams sit behind each zone
PYTHONPATH=. .venv/bin/python -m pipeline.scripts.check_time_zones --context
```

The source's time-zone column is a lookup into a list the organisation
maintains, so its values are display names — `Hong Kong, China, Taiwan Time -
GMT+8:00` — which the ETL translates to IANA zones via `TIME_ZONE_MAP` in
`process_cplan.py`. The studio's select offers every zone that table maps to;
`tests/test_studio.py` fails if one is missing, because a target with no option
is a synced activity whose drawer reads "Not set" for a field that is filled.

A value the table does not translate is stored as it stands and reported here as
unmapped — nothing is lost, but the select cannot offer it either. And since
`activities.time_zone` is a fixed-width column, an untranslated value longer than
it ends the refresh on the INSERT before a single row is written, and every
activity then reads as missing a time zone. This lists what the export carries,
names anything that will not fit, and exits nonzero when it finds one. On
Windows, `timezones.cmd` (add `-Context` for the breakdown).

`--context` answers a different question. The labels are inherited descriptions
— they are the legacy Java three-letter zone names — not places a planner typed,
so a zone can be picked for its offset or by mistake, and only its own rows say
which. A bucket whose activities all sit in one region means what it says; one
whose rows sit somewhere else is a mis-pick, and mapping it to the place in its
name would carry that mistake into the database.

### Date check (when the export changed, or a time looks wrong)

```bash
PYTHONPATH=. .venv/bin/python -m pipeline.scripts.check_dates
```

Reads the date fields of all four activity lists raw, before the pipeline parses
them: the formats each list writes, how many dates carry a time and how many are
a date only, values the pipeline cannot read (those rows drop out of every
report, so it exits nonzero), and end dates before their start.

Its main question is which clock the start times are on. The pipeline takes a
time without a zone to be Zurich time, and the Week Ahead page converts it to
each activity's own zone. If the export instead holds the time as typed in that
zone, every far-away activity is shifted. The check tells the two apart by the
start times in zones three hours or more from Zurich: under the right reading,
most fall in the local working day. Created and Modified, which SharePoint sets
on save, show the same thing from the other side: a rise from 07:00-08:00 is the
Zurich clock, the same rise an hour or two earlier is UTC. On Windows,
`dates.cmd`.

### Tracking-ID check (are these IDs real?)

```bash
# Which of the IDs in the ids.xlsx lying beside the launcher are in the export
python -m pipeline.scripts.check_tracking_ids

# ...a list somewhere else, a sheet other than the first, the found ones too
python -m pipeline.scripts.check_tracking_ids --ids Q3.xlsx --sheet "Q4" --all

# ...the result somewhere else, as a workbook or a CSV
python -m pipeline.scripts.check_tracking_ids --out result.csv
```

Tracking IDs travel by hand — in a mail, on a slide, pasted out of a planning
sheet — and the question asked of them is whether the activities behind them
exist at all. This takes the list, reads the four activity exports the pipeline
itself reads, and reports the ones it could not find. On Windows,
`trackids.cmd`.

`--ids` is optional. Without it, an `ids.xlsx` — or an `ids.txt` — beside the
launcher is read, the way `geb-members.xlsx` is already found. Both names and an
`ids/` folder are in `.gitignore`: a list names campaigns and carries notes, and
is a working file rather than repository content. A folder holding *both*
defaults is an error rather than a precedence rule — they would only both exist
because one was converted from the other, and reading the one nobody is editing
answers from a list nobody checked.

The list is a workbook or a text file, chosen by the extension. A workbook needs
a `Tracking ID` column — found by name, so the columns may sit in any order, and
the export's own `Tacking ID` typo is accepted because a header pasted out of the
export carries it. Its other columns are the point of the format: a campaign, a
note, whoever asked. They are carried through to the result file, so it goes back
to whoever sent the list with their own columns still beside the answer. Blank
rows below the data are dropped — Excel leaves them behind — but a row that says
something and names no ID is an error, because that one is an ID someone meant to
fill in. A text file is one ID per line; blank lines and `#` lines are ignored.

Every run writes a result file: found and missing rows alike, one sheet, header
frozen and filtered, since narrowing to the missing rows is the one thing the
file is opened for. Without `--out` it lands in `pipeline/output/reports/` named
for the day, the same place and pattern as the calendar report. `--out` picks
somewhere else and its extension picks the format — `.xlsx` or `.csv`, checked
before anything is read so a mistyped extension costs a second rather than a full
indexing run. `--csv` still works; it is the older spelling of `--out`.

An ID whose activity the source marks as not for general circulation reads
`excluded`, never `missing` — it exists, and `missing` means "never created",
which is the one answer here somebody acts on by creating the activity a second
time. Such a row carries its ID and nothing else: no title, no owner, no dates.
Because the result file travels, a run that wrote one says so on the way out, so
the decision to forward it is made by someone who knows what is in it.

A match is exact. The work is in the misses: an unfound ID is reported with the
nearest thing in the export — the same activity on another channel, the pack it
should have belonged to, or an ID one character away — because "never created"
and "spelled wrong" lead somewhere completely different. The reason and that
nearest ID get a column each, since a tracking ID is 32 characters and sharing
one column truncates the part worth reading. The hint is never a verdict; the
row still reads missing.

Only the activity exports are searched, live and archived. The pack, channel
and cluster exports carry their own identifiers, and searching them would let a
pack ID report as a found activity. Exit code 0 only when every listed ID was
found.

### Pack-link check (does the pack export actually join?)

```bash
# Which activity column links to the pack list, and how well
PYTHONPATH=. .venv/bin/python -m pipeline.scripts.check_pack_link

# ...against a folder that is not the usual input, keeping the scores
PYTHONPATH=. .venv/bin/python -m pipeline.scripts.check_pack_link --input <folder> --csv scores.csv

# ...keeping one row per identifier, with the category it fell into
PYTHONPATH=. .venv/bin/python -m pipeline.scripts.check_pack_link --detail identifiers.csv
```

Three activity columns could carry the pack's identifier —
`communication_pack_cpid`, `campaign_ltid`, and the `tracking_pack_id` split out
of the tracking ID — and the exports do not say which one the pack list answers
to. Choosing by reasoning would put an unverified assumption under
`07-packs.csv`, where a wrong join does not look wrong: it looks like a pack
file with plausible numbers in it.

So it is measured. This reads the same exports a refresh reads, read-only, and
reports which columns of the pack export the ETL does not map, and how each
candidate column scores against the pack list. Three sample values are printed
**per side**, because a candidate at 0% is otherwise unreadable — an export
that does not link at all and one whose identifiers are merely spelled
differently (`CP-100` against `100`) produce the same zero, and only the two
sample lines tell them apart. On Windows, `packlink.cmd`.

One candidate is scored twice, and the second reading is the one to act on. A
tracking ID is `<cluster>-<pack number>-<date>-<activity>-<channel>` and is
generated for **every** activity, with generic cluster and pack identifiers
where there is no pack — which is the normal case, since a pack is attached
only to the larger communications and a cluster only where several packs belong
together. Counted as references, those placeholders turn "how many activities
have a pack" into a number sitting where a reader looks for "how many
references resolve": on the export of 2026-08-11 that was `tracking_pack_id` at
10%, which said nothing about the join at all. So the placeholders are measured
by frequency rather than assumed, named in the output, and taken out of the
rate. Every reference then falls into a category — resolved, generic, cluster
prefix differs, zero padding differs, a number two packs share, or no pack —
which separates a repairable join from a dead identifier; `--detail` writes one
row per identifier so the verdict can be checked against the export instead of
believed.

The tracking ID's pack number is scored as a candidate of its own, without the
cluster prefix in front of it. The two are not the same question: the live
export carries the generic cluster over real pack numbers, so a pack whose
prefix drifted is a miss for `tracking_pack_id` and a hit for the number alone.
What that costs is printed beside it — dropping the prefix leaves nothing to
tell two packs with the same number apart, so those references are counted on
their own line instead of being assigned to one of them.

The fallback chain `communication_pack_cpid` then `tracking_pack_id` is scored
beside the real columns and deliberately kept out of the winner selection: it
needs code the ETL does not have, and it resolves at least as well as its first
column by construction, so scoring it as a candidate would report a tie needing
a human on every healthy export. Whether it may be built is decided by the last
figure instead — the activities where **both** columns name a pack and name
different ones. Every other number says how much resolves; only that one can
say it resolves to the wrong pack.

Exit code 0 only when exactly one candidate clears 80% of the activities that
carry any pack reference at all. That floor is `packs.MIN_LINK_RATE` itself —
the check imports it rather than restating it, so the rate this gate passes at
and the rate a report run warns below cannot drift apart — and the winner is
what `packs.PACK_LINK_COLUMN` holds. Run this whenever the pack export changes
shape, and before merging any change to how the two are joined.

### Standalone studio (read-only)

The third step exports the whole planning studio as one double-clickable file
that runs offline: `cplan_studio_standalone.html`, in the dashboard folder
beside `WeekAhead.html` (`pipeline/output/` without one). All four
pages, every analytic, filters, the read-only drawer, CSV and Excel export — no
web server, no internet, no database. Writing, login and per-activity change
history stay in the studio. On Windows, `snapshot.cmd` builds and opens it.

The design is documented in
[`docs/superpowers/specs/2026-08-03-studio-standalone-design.md`](docs/superpowers/specs/2026-08-03-studio-standalone-design.md).
Note what the file is before sending it anywhere: the complete plan in
cleartext, with no access control and no expiry.

**Parallel operation.** This is not a one-shot migration: activities created directly in the studio (no `legacy_sp_id`) and activities mirrored in from the SharePoint source live in the same database at the same time. Each daily sync updates only the mirrored rows — source wins on conflicts, nothing is ever deleted — while studio-created activities are left completely untouched. This lets the studio be used for real planning work before the source system is retired; see [`pipeline/api/README.md`](pipeline/api/README.md#daily-snapshot-sync) for the full sync policy.

## Input

The pipeline looks for CSV files in this order:

1. **OneDrive sync folder**: `<OneDrive>/Projekte/CPLAN/Input/*.csv`
2. **Local fallback**: `pipeline/input/*.csv`

Expected files:
- `InternalCommunicationActivities*.csv`
- `ExternalCommunicationActivities*.csv`
- `CommunicationPacks*.csv` — the communication pack list. Optional, and
  everything downstream of it is inert without it: no `07-packs.csv`, no
  `pack_known` column on the activity rows, and no pack-list figures in
  `03-data-quality.txt`. A machine syncing only the two activity exports
  produces exactly the output it produced before the pack list existed, which
  is why nothing errors when it is absent — run the pack-link check above to
  see whether it is arriving and whether it joins.

## Output

| File | Purpose |
|------|---------|
| `pipeline/data/cplan.db` | DuckDB database |
| `pipeline/output/communications.parquet` | Combined data as Parquet |
| `pipeline/output/communications.json` | JSON for the HTML dashboard |
| `pipeline/dashboard/index.html` | HTML dashboard (loads Parquet via HTTP — needs a local web server) |
| `pipeline/output/reports/` | Calendar reports, the tracking-ID check and the rendered boards; the portal lists the `.xlsx` files |
| `pipeline/output/cplan_dashboard_standalone.html` | Standalone dashboard — Parquet + meta.json embedded as base64, runs from `file://` by double-click (CDN libs still require internet) |
| `<synced library>/CPLAN/dashboard/cplan_studio_standalone.html` | Standalone planning studio — read-only, database-fed, fully offline (no CDN at all); `pipeline/output/` without a dashboard folder |
| `<synced library>/CPLAN/agent/` | Agent Builder knowledge — fifteen to eighteen files, depending on which optional data files were written; the folder the agent is fed from, created by hand once and written by every run. The only copy |
| `<out>/agent-builder/` | Agent Builder Instructions, Description, starter prompts, README and answer key — pasted or read, never uploaded. `upload/` inside it only on a machine with no agent folder |
| `<synced library>/CPLAN/dashboard/WeekAhead.html` | The Week Ahead page; `<out>/coming-up/` without a dashboard folder |
| `<out>/skills/` | Skill archives, Studio prompt and evaluation set — only with `--skills` |

`<out>` is `--out-dir` / `-OutDir`, else `CPLAN_OUT_DIR`, else
`<OneDrive>/Projekte/CPLAN/Output` (when `Input` exists), else
`pipeline/output/`. Nothing is ever written into `Input`.
