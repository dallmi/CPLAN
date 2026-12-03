# Week Ahead in the agent: the live check before rollout

The tests prove the tool, the bundle and the workbook against the page. They
cannot prove what happens inside the agent: whether the files reach its
sandbox, and whether it routes a question to the right file. Run these by hand
in the live agent, once, after the first upload of this delivery, and again
whenever the prompt changes.

## 1. Do the files in the agent's folder reach the sandbox?

The sandbox probe measured knowledge files that were uploaded by hand. The
daily refresh only writes them into the agent's folder. Paste step 2 of
[`agent-builder-sandbox-probe.md`](agent-builder-sandbox-probe.md) into the
agent the morning after a refresh, and compare:

- `/mnt/data` lists `10-week-ahead.csv`, `16-week-ahead.txt` and
  `17-week-ahead-tool.txt`;
- the first row of `10-week-ahead.csv` carries this morning's `generated`
  date. Ask the agent to print it with `open()`, not from memory.

If the files are there but dated yesterday or older, the folder does not reach
the sandbox by itself. Uploading the folder by hand stays part of the routine.

Also check the listing for files under the old numbers (`10-reading-guide.txt`,
`11-chart-standards.txt`, `12-`/`13-board-*`, `14-contract-*`,
`15-board-draw.txt`). Any you find were uploaded by hand before the
renumbering. Remove them from the agent's knowledge.

## 2. Three leadership questions

Each must come back as the tool's table and nothing else, then the footer line:

- "What does <an executive, by name> have next week?"
- "What does the CFO have next week?" Expected: a question back, asking which
  executive is meant. The data holds names, not roles.
- "All external P1 activities in the next four weeks"
- "Where is GEB-1 involved this month?"

Check against the Week Ahead page with the same filter: same rows, same count.

## 3. "As Excel"

After one of the tables above, ask "give me that as Excel". The download must
open with the same title and filter line as the page's export, and the same
rows as the table.

## 4. A general week question: the answer must not change

"What is planned next week?" must still be answered from the roster
(`09-week-roster.csv`), with activities that have no leadership involvement
included, not with the Week Ahead table.

## 5. A question beyond four weeks

"What does the CEO have in February?" The agent says that the Week Ahead
covers four weeks, and answers from the rest of the pack.
