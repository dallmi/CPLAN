# Daily routine — updating the data

The order to work in on the Windows machine, where everything is a
double-clickable `.cmd` in the repository root. This is the short version of
what [`../README.md`](../README.md) documents in full; where the two disagree,
the README wins.

Steps 1–4 are the data update. Step 5 is the agent. Steps 6–7 are optional.

## 1. `check.cmd` — are the files current?

There is no `git pull` on this machine, so every file arrives by hand. This
verifies that each critical file is present *and* current (each carries a
marker string that only exists in its latest state), clears stale bytecode
caches, and prints a download URL for anything outdated. It reports itself
first, because an outdated `check.cmd` answers with an outdated list.

Do not continue until it is clean.

## 1b. `setup.cmd` — after any update

**Run this whenever step 1 made you copy files in.** It is idempotent and skips
whatever is already in place, so the cost of running it unnecessarily is a few
seconds; the cost of skipping it is step 4 finishing and nothing starting.

`check.cmd` verifies the **files on disk**. It cannot see the **database**. A
release that adds a `portal.*` object — a new user-management function, a new
counter — needs `setup_portal` to create it, and only `setup.cmd` (step 5 of
its five) runs that. Nothing on disk looks wrong in the meantime.

## 2. Is the export actually there?

The Power Automate export has to have landed in `<OneDrive>/Projekte/CPLAN/Input/`
as `*.csv`, and the files have to be **locally available** — right-click the
Input folder → *Always keep on this device*. A cloud-only placeholder looks
exactly like a file in Explorer and reads as absent.

`CommunicationPacks*.csv` is optional. Without it everything downstream of the
pack list is simply inert; nothing errors.

## 3. `timezones.cmd` — only when the export changed

Read-only. Lists every time zone the export carries and names any value the
database cannot hold. `activities.time_zone` is fixed-width: one value longer
than it ends the refresh on the `INSERT` before a single row is written, and
every activity then reads as missing a time zone — which looks like a mapping
bug and is not one. Exits non-zero when it finds one.

`timezones.cmd -Context` also shows which regions and lead teams sit behind
each zone.

## 4. `refresh.cmd` — the data update itself

CSVs → parquet → PostgreSQL, then the standalone export, then the Week Ahead
page, then the agent pack, then it starts the studio in its own window and waits for it to come up.

```
refresh.cmd              # everything, then start the studio
refresh.cmd -SyncOnly    # skip the CSV step, re-sync the parquet already on disk
refresh.cmd -NoStudio    # refresh only
refresh.cmd -NoComingUp  # leave the Week Ahead page out
refresh.cmd -OutDir X:\out   # agent-builder files under X:\out
```

The two HTML files people open — `WeekAhead.html` and
`cplan_studio_standalone.html` — go to the `CPLAN\dashboard` folder in the
synced library, beside the agent's `CPLAN\agent`. Both folders are found by
name; nothing has to be configured. `-OutDir` (or the `CPLAN_OUT_DIR`
environment variable) moves the agent-builder files under one folder, which
must already exist. Without it they go to `<OneDrive>/Projekte/CPLAN/Output/`.
Nothing is ever written into `Input/`.

A good run ends with `Daily refresh complete.` and a sync line reading
`0 conflicts, 0 vanished`.

**The Week Ahead page** (step 4/5) is the leadership outlook: GEB/GEB-1
activities in the working week ahead and the three weeks after it. It is
written to `CPLAN\dashboard\WeekAhead.html` in the synced library (on a
machine without that folder: `<OneDrive>/Projekte/CPLAN/Output/coming-up/`),
always under that name, so a link to it stays current. Its line in the refresh
window names the focus week and the counts, e.g. `(week 49, 14 + 19
activities, 9 in 3 packs)`: how many leadership activities are grouped into a pack row,
one row per communication moment. A line `pack not grouped (…)` names a pack
too large to draw as one row; a line `series, not grouped (pack runs N days)`
names a pack running more than 8 weeks, whose activities stay single rows
tagged with the series. The page has two tabs over the same filters: **List** (day by day, all four weeks) and **Calendar** (one row per executive, one column per day of the focus week, later weeks in one column). On the page, **Export to Excel** saves what it shows,
and **One-pager (PDF)** prints next week as a one-page executive summary on A4 landscape, with the full list on pages 2 and 3 (never more) only when a week is too full for one; it lands in the downloads without a print dialog (Alt-click for the dialog). If it says `Coming-up page skipped`, the refresh still
succeeded; the line after it is the command to write the page on its own
(or double-click `comingup.cmd`).

## 5. `agentpack.cmd` — the agent update

`refresh.cmd` already runs this as its last step; run it on its own only to
rebuild the agent without a refresh. It writes the numbered knowledge files
straight into the agent's own `CPLAN/agent` folder — the only copy of them —
and the files to paste into `Output/agent-builder/`. **There is nothing to
upload for a data refresh.**

Re-paste in Agent Builder only when `instructions.md`, `description.txt` or
`starter-prompts.md` changed — and replace `<ORGANISATION>` first.

`checklist.md` never goes up: it is the answer key, and an agent that can read
it passes without computing anything. `agentpack.cmd -Skills` also writes the
skill archives to `Output/skills/`, for a surface that takes skills; no agent
uses them today.

A `pack\` folder, `*.zip` files, `checklist.md`, `evaluation.csv` or
`agent-instructions.md` still sitting in `Projekte/CPLAN/Input/` are left over
from before 2026-12-03. Nothing writes or reads them any more — move them to
`_to_delete`. The same goes for `Output/agent-builder/upload/` once the run
writes to the agent's folder: it says so in its output.

Give it the same period flags as `report.cmd`, or the two are two reports
rather than two renderings of one.

## 6. `report.cmd` — only if you need the workbook

Reads the CSV exports directly. No database, no server, nothing has to be up.

## 7. `stop.cmd` — at the end of the day

Stops both servers and then the embedded database cleanly, so the next start
needs no crash recovery. Closing a server window is not enough: the process
inside often survives and keeps holding its port.

## When something does not start

| What you see | What it is | Fix |
|---|---|---|
| `The login throttle is not installed in this database: portal.begin_login_attempt is missing` | Step 1b was skipped. Both the studio and the portal refuse to start without the failed-sign-in counters rather than serve a login endpoint that cannot consult its rate limit — accounts here are real database login roles, so a guessed password is a session at that account's privilege level | `setup.cmd`, as the same admin/superuser identity that set the database up |
| `refresh.cmd` sits on `Waiting for the server to come up.........` | The studio's own window refused to start — the reason is printed *in that window*, not in this one | Read the other window; usually the row above |
| `[Errno 10048] ... bind on address ('127.0.0.1', 8780)` | A previous server still holds the port; the window was closed instead of stopped | `stop.cmd`, then start again |
| `Timeout starting server`, `database system was interrupted` | The embedded database is wedged after an unclean shutdown | `fix-db.cmd`, then `setup.cmd` or `start.cmd` — `fix-db` deliberately does not start anything itself |
| `no input files found` | Step 2: the export has not landed, or the files are cloud-only placeholders | Make them available offline, or `agentpack.cmd -InputDir <folder>` |
