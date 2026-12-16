# Week Ahead in the agent: a table in the chat, the same Excel on request

> **Changed 2026-12-16:** the focus week is always whole, from its Monday: the
> current week Monday to Thursday, the next one from Friday. "The rest of the
> current week, from today" below no longer holds.

**Date:** 2026-11-30
**Status:** approved 2026-11-30
**Builds on:** [`2026-11-27-coming-up-exports-design.md`](2026-11-27-coming-up-exports-design.md),
[`docs/agent-builder-sandbox-probe.md`](../../agent-builder-sandbox-probe.md)

## Intent

The Week Ahead page answers "what is leadership doing in the next four weeks"
with fixed controls: an executive drop-down, chips for level, type and
priority, and a search box. A communications colleague asked for the same
answer in the CPLAN agent, because in a chat a question can be phrased freely
("everything external over 100k next week", "what does Investor Relations
Communications have with the CFO"), where the page only offers its own filters.

The agent should therefore:

1. answer such a question with a **formatted table in the chat reply**, and
2. on a follow-up such as "give me this as Excel", return **the same workbook
   the page's "Export to Excel" button produces**: same columns, same title
   block, same grouping, same print setup, holding exactly the rows the table
   showed.

The agent serves about forty communications people with different questions.
It cannot tell who is asking, and it must not be tuned to one person. This is a
capability for everyone, triggered by what a question asks, not by who asks it.

## Goals

- A leadership question inside the Week Ahead frame gets a six-column table in
  the chat, with a header that names the weeks, the filter and the data date.
- "As Excel" (or any equivalent wording) returns the page's workbook for the
  same filter, as a download.
- Table and workbook can never disagree: they come from one piece of code over
  one data file.
- Any of the workbook's sixteen columns can be filtered on, not only the
  page's controls.

## Non-goals

- Questions outside the frame: after the four-week horizon, or about
  activities with no GEB/GEB-1 involvement. Those keep today's behaviour.
- A drawn image or PDF of the week. The chat table is the visual answer
  (decided 2026-11-30).
- Per-user behaviour, roles or saved preferences.
- Changing the page, its workbook layout or the studio's exports.

## Anti-goals: a failure even if it works

- **Another user's answer changes.** A general question such as "what is
  planned next week?" must still be answered from the full activity data
  (`09-week-roster.csv`, `05-activities.csv`) as today. The Week Ahead data
  holds only activities with leadership involvement; answering a general
  question from it would silently drop everything else.
- **The agent builds the table or the workbook itself.** Then every file looks
  slightly different and the table's counts can drift from the file's.
- **A workbook that looks like the page's but is not.** The Python writer and
  the browser's writer must be held to each other by a test (below).
- **A stale "next week".** If the data behind the answer is older than the week
  it describes, the answer must say so, as the page's header does.

## Constraints (measured or stated)

- **The sandbox** opens knowledge files as files in `/mnt/data`, runs Python
  and returns files as download links. The board renderer already ships this
  way (`board_bundle`, `15-board-draw.txt`). Returning an `.xlsx` works, which
  the owner confirmed on 2026-11-30. Whether `openpyxl` is importable there
  was never measured, so the design does not depend on it.
- **The prompt is full.** Agent Builder allows 8,000 characters of
  instructions; the current prompt uses 7,845. New behaviour goes into
  knowledge files. The prompt gains only the few lines that route to them,
  and room for those has to be made by tightening existing text without
  changing any rule's meaning.
- **At most 20 knowledge files.** The upload holds up to 15 today.
- **The prompt's answer format** (executive summary, findings, charts,
  implications…) does not fit a table answer, and the prompt has to exempt
  Week Ahead answers from it. The footer line (`Data as of … · Powered by …`)
  still closes every answer.
- **The agent pack is built by hand** (`agentpack.cmd`), not by the daily
  refresh. A Week Ahead answer is only as fresh as the last pack.
- **The repository is public.** No organisation name, no personal names, no
  production figures, in code, tests or docs. Sample data only.

## Approaches considered

1. **Shipped script over a shipped CSV (chosen).** The pipeline writes the
   Week Ahead rows as a CSV into the agent pack. A Python file shipped as a
   knowledge file filters them, prints the chat table and writes the workbook.
   The agent only turns the question into filter arguments and runs it. This is
   the only approach that guarantees "same file, same fields". The price is a
   second implementation of the workbook layout, in Python beside the
   browser's JavaScript, held to it by a parity test.
2. **The agent builds both from written instructions.** This is the cheapest
   approach, but the format drifts between answers, the table and the file can
   disagree, and the prompt has no room for the instructions. Rejected.
3. **A finished workbook ships, and the agent deletes rows.** After the cut,
   the outline groups, the title and filter lines and the event parent rows
   ("filtered: N of M shown") are wrong. It is more fragile than (1) and saves
   little. Rejected.

## Design

### Data: `week-ahead.csv` in the agent pack

- Written by `agentpack` from the same data object the page is rendered from
  (`pipeline/report/coming_up.py`). Events, series and supporting activities
  are already resolved, so the agent never applies the event rules itself.
- **Frame:** exactly the page's data, every activity it holds over its
  four-week horizon, unfiltered.
  - Changed 2026-11-30 while planning. The two extra weeks first proposed
    are dropped.
  - Events are decided by how many of a pack's activities fall inside the
    horizon, so a six-week frame would group some packs differently from the
    page and break parity.
  - With the pack now built daily, a pack is at most a weekend old. Friday's
    focus week is also Saturday's, Sunday's and Monday's, so the horizon still
    matches the question's.
- **One row per activity,** with what the workbook's sixteen columns need plus
  what the script needs to group and order them: the event key and title, the
  supporting flag, the series label, the week index and whether it is the focus
  week, the people with their levels, and the priority rank.
- **One row per event and week, or a separate small table** (builder's call).
  It carries what the parent row shows: title, span, lead, lead team and the
  event's whole activity count, so that "filtered: N of M shown" can be
  computed.
- The data date and generated time travel in the file, so the script can write
  the same third title line as the page.
- **Levels** are filled only when a member list was supplied, as on the page.
  Without one, the level is blank and the table writes no level. This matches
  the prompt's rule never to split GEB from GEB-1 without the list.

### The script: `week-ahead-tool.txt`

Python, shipped as a `.txt` knowledge file like the board bundle, read and
executed by the agent. Two entry points over one filter step:

- `table(**filters)` returns the chat answer as Markdown text.
- `workbook(**filters)` writes the `.xlsx` and returns its path.

**Which week is next week (builder's call).**
- The script reads the day of the question from the sandbox clock and applies
  the page's own rule, `coming_up.focus_window(today)`, which is bundled and
  not re-written.
- Monday to Thursday, the focus is the rest of the current week. Friday to
  Sunday, it is the next calendar week. The three weeks after it follow.
- On any day, the agent and a page built that day therefore show the same
  weeks, however old the pack is.
- If part of that horizon lies beyond the CSV, the header names the weeks the
  data does not reach, instead of showing them empty.
- Every entry point takes an optional `today` argument. The tests pin it to the
  page's sample day.

**Filters.**
- Every filter narrows; they combine with AND, as on the page.
- `period`: the focus week (the default) or all four weeks.
- The page's own controls: `executive`, `level`, `type`, `priority`, and
  `search` over activity, executive, team and channel.
- Any other workbook column: channel, reach, lead team, lead, event or series,
  short notice, data %, tracking ID and date. Text columns match on contains,
  ignoring case. Reach filters on the band order (`"over 100k"` means the
  `> 100k` band and above). Date filters take a day or a range inside the
  horizon.
- An argument the script does not know is an error, not ignored, so a misread
  question fails loudly instead of returning everything.
- **Events filter as on the page.** An event appears when any of its
  activities match. Its parent row still describes the whole event and adds
  "filtered: N of M shown".

**Filter sentence.** The script turns the arguments into one plain-English
line in the page's own wording ("Filtered: executive Group CFO; P1, P2. Not
every activity in the horizon is shown." or "Unfiltered: every GEB/GEB-1
activity in the horizon."). That line heads both the table and the workbook,
so the follow-up request can be read off the previous answer.

**The chat table.**

```
**Week Ahead · Week 49 · Mon 30 Nov – Sun 6 Dec**
Filtered: executive Group CFO … · data as of Fri 27 Nov 2026 · 3 activities

| Day | Executive | Activity | Type | Priority | Reach |
|---|---|---|---|---|---|
| Tue 1 Dec | Group CFO · GEB | Investor conference fireside chat | External | P1 Share price sensitive | < 1000 |
| Wed 9 Dec | Group CFO · GEB | **Investor Day 2026** (event, 5 activities) | External + Internal | P1 Share price sensitive | > 100k |

Ask for "this as Excel" to get the full file with all 16 columns.
```

- Six columns: Day · Executive · Activity · Type · Priority · Reach (agreed
  2026-11-30).
- **An event is one row:** title in bold and its activity count. Its
  executives are the leaders of its activities, its priority is the highest
  and its reach the largest band, as on the page's event row.
- Supporting activities are not rows and are not counted, as on the page.
- **Order is the page's:** by day, then priority, then external first.
- For all four weeks, one table per week under a week heading. Every row is
  shown; nothing is truncated.
- **No match:** the header, the filter line and one sentence saying nothing
  matches. No empty table.
- **Stale data (builder's call: the page's rule):** if the export is older
  than `STALE_EXPORT_DAYS` (3) on the day of the question, the header adds
  "(export N days old)", as the page's header does. The constant is imported,
  not copied.

**The workbook.**
- The page's workbook, cell for cell: the sheet name `Coming up`, the three
  title lines, the spacer row, the header on row 5, the sixteen columns with
  their widths and wrapping, date-only cells, events as bold parent rows with
  their activities at outline level 1, top-aligned body cells, the frozen pane
  and the filter row, A4 landscape at one page width, the repeated header, and
  the footer.
- Filename as on the page: `CPLAN_coming-up_2026-W49.xlsx`, or
  `…_W49_to_2026-W52.xlsx`.
- The rows are exactly the table's rows, with supporting activities beneath
  their event as on the page.
- **Writer (builder's call):** a standard-library Python port of
  `pipeline/studio/xlsx.js` (`zipfile` and XML strings), with no `openpyxl` in
  the sandbox.
  - It removes the one sandbox dependency nobody has measured.
  - Writing the same XML parts as the browser's writer is the shortest road
    to cell-for-cell parity.
  - `openpyxl` is used only in the tests, to read both files back.

### The agent: contract file and prompt lines

- **`week-ahead.txt`, the contract.** When to use it, the exact few lines that
  load and run the script, how to map wording onto arguments (with examples),
  and what to do when the script errors: say so, and never build a table by
  hand.
- **Prompt, about 400 characters of routing:**
  - Leadership questions about the next four weeks go to `week-ahead.txt`.
    Leadership means executives, GEB/GEB-1, the board, or an executive's
    title, or the words "Week Ahead".
  - General questions about the same weeks stay with the roster as today.
  - A Week Ahead answer is the table, not the standard answer format, and
    still ends with the footer.
  - "As Excel" after a Week Ahead table reruns the same filter through
    `workbook()`.
- **Room for those lines** comes from tightening the existing prompt without
  dropping or weakening a rule. The existing prompt tests must still pass.
- **File numbering** follows the delivery's rule that data files come first
  and the board bundle last. The builder renumbers as `agent_builder` and
  `board_bundle.DELIVERED_BUNDLE_NAME` require. The upload stays at 20 files
  or fewer.

### Freshness

- **Decided 2026-11-30:** `agentpack` runs as a fifth, non-fatal step of the
  daily refresh, with its usual mirror into the agent folder. Then "next week"
  in the agent is as fresh as the page.
  - Failing this step never stops the refresh.
  - Like the coming-up step, it has a skip switch (`--skip-agent-pack`,
    `-NoAgentPack`).
- **Side effect for every user:** the whole pack, not only the Week Ahead
  files, then refreshes daily. Accepted.
- **To verify before relying on it:** whether files mirrored into the agent's
  folder reach the sandbox's `/mnt/data` without a manual re-upload. The
  sandbox probe measured uploaded knowledge files; it did not measure a synced
  folder.

## Tests

- **Script, under pytest, on the coming-up sample data:**
  - filters on each column;
  - AND combination;
  - an unknown argument fails;
  - events with "filtered: N of M shown";
  - order and counts as on the page;
  - no-match and stale-data headers;
  - the empty level without a member list.
- **The bundle runs as the sandbox runs it.** It is executed from a copy of
  the knowledge files in a temporary directory, in the same way
  `test_board_bundle` executes the board bundle.
- **Parity with the page.** The existing browser test downloads the page's
  workbook for the sample under a set of filters (none, an executive, a
  priority, a search that cuts an event). The script writes its workbook for
  the same filters. Both are read with `openpyxl` and compared on:
  - every cell value;
  - font weight and size;
  - fill;
  - alignment and wrap;
  - number format;
  - outline level;
  - column widths;
  - the freeze pane;
  - the filter range;
  - the page setup;
  - the print titles and the footer.

  The test skips where Playwright is missing, like the other browser tests.
- **Table against page.** For the same filters, the table's rows and counts
  match the page's visible rows and its activity tile.
- **Agent pack:** the CSV and the two text files are written and numbered,
  the upload stays at 20 files or fewer, and the prompt stays under 8,000
  characters.
- **Routing, by hand in the live agent before rollout:**
  - three leadership questions;
  - one follow-up asking for Excel;
  - one general "next week" question, whose answer must be unchanged;
  - one question outside the horizon.

## Left to the builder

- The CSV's exact columns, and whether events are separate rows or a separate
  file.
- The script's argument names and the reach-band parsing.
- Which prompt sentences to tighten to make room.
- Whether the Python writer lives in `pipeline/report/` and is bundled, or
  ships as one module. It must be assembled from the repository, not
  hand-copied, as `board_bundle` does.
