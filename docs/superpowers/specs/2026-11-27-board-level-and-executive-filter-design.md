# Board level in the member list, and a filter by executive

**Date:** 2026-11-27
**Status:** agreed (decisions of 2026-11-27, see *Decisions*)
**Builds on:** [`2026-11-27-coming-up-board-design.md`](2026-11-27-coming-up-board-design.md), [`2026-11-27-coming-up-event-grouping-design.md`](2026-11-27-coming-up-event-grouping-design.md)

## Problem

Two requirements from the leadership review:

1. **Filter by executive.** "Show me everything next week the Group CEO is
   involved in", and the same for the Chairman and for a single GEB member.
   The coming-up page offers a level chip (GEB, GEB-1) and free-text search,
   but no way to pick one person.
2. **The Chairman is filed as GEB-1.** The source field (`BOD*GEB`) names
   people from the Board of Directors as well as GEB and GEB-1, with nothing
   marking which is which. The split is made by a supplied member list, by
   elimination: whoever is on it is GEB, *everyone else* is GEB-1. A Chairman
   recorded on an activity therefore appears as GEB-1 in the calendar
   workbook, in the agent pack and on the page. That is wrong at the top of
   exactly the hierarchy the review starts from: "Chairman, Group CEO and GEB
   members".

## Decisions

**Names, not roles** (agreed 2026-11-27). The executive filter lists people
by name. A `role` column ("Group CEO") was considered and dropped: it is one
more cell to keep current per person, and the reader knows who holds which
role.

**A `level` column in the member list, honoured everywhere** (agreed
2026-11-27). The list (`geb-members.csv` / `.xlsx`, local, never in git) gains
one optional column:

```
email,name,level
…,"Placeholder-01, Anna",BoD
…,"Placeholder-02, Bernd",
…,"Placeholder-03, Clara",GEB
```

- `BoD`: Board of Directors, the Chairman included.
- `GEB` or empty: GEB, as today.
- Anything else is refused with the file, the row and the value. A typo
  ("Bod", "Board") must not quietly file someone under GEB.
- Case and surrounding spaces are ignored; `bod` reads as `BoD`.

A person on the list as BoD is shown as **BoD** in the calendar workbook, in
the agent pack and on the page. The rule stays elimination for whoever the
list does not name (GEB-1), and that is said where the split is explained.

**BoD appears only where the list names someone as BoD.** A list without the
column, or with no BoD row, produces exactly today's workbook, agent pack and
page: no empty BoD block, no empty column, no BoD chip. Two reasons. An empty
BoD column would claim "checked, nobody" where nothing was checked. And
today's files and tests stay unchanged until somebody fills the column in.

**The combined field keeps its name.** "GEB/GEB-1 involvement" stays the label
of the source field and of every figure built on it, although the field also
carries the board. Renaming it everywhere is a separate decision; the split
is where BoD becomes visible.

## The data

`data.build_scope` already derives `executives_geb` and `executives_geb1` from
the list. It adds **`executives_bod`**: the people the list names as BoD.
`executives_geb` keeps only the GEB members, and `executives_geb1` keeps
everyone the list does not name. The three columns partition the combined
field, as the two do today.

`executives_bod` is computed only when the list declares at least one BoD
entry. Its absence is what every consumer reads as "no board level in this
run".

`Membership` gains:

- `level_of(name, email) -> "BoD" | "GEB" | None`, with `is_member` kept as
  `level_of(...) is not None`;
- `has_board` (bool).

## Calendar workbook

- `report_calendar.resolve_scope` swaps the combined `executives` field for the
  split fields: **`executives_bod`** first when `has_board`, then
  `executives_geb` and `executives_geb1`. The workbook therefore gets a "BoD"
  block above "GEB", with the same rules as the other two (people fields,
  split on the semicolon, no "Not specified" catch-all).
- The Executive Summary's "With GEB involvement (a subset …)" row gets a
  sibling "With BoD involvement (a subset …)" when the column exists.
- `config` names the new field once (`EXECUTIVES_BOD`) and gives it a title in
  `FIELD_TITLES`; `calendar_sheet.SPLIT_FIELDS` and `PEOPLE_FIELDS` and
  `check_cardinality` read it from there.

## Agent pack

- `05-activities.csv` gains a **"BoD members"** column before "GEB members"
  when the column exists. The combined column stays, and the three halves
  still partition it.
- The breakdown and period files carry an `executives_bod` block wherever they
  carry `executives_geb`. It is small, a handful of people, so it fits the
  same budget. The calendar file skips it, as it skips the other two.
- The summary gets the BoD line beside the GEB line.
- Every text that explains the split (the reading guide, the agent
  instructions, the skill) names BoD: "BoD and GEB are separated only because
  a member list names them; everyone else in the field is GEB-1".

## Coming-up page

**Levels.** A person's level is `BoD`, `GEB` or `GEB-1`. The Level chips read
**BoD · GEB · GEB-1**, with BoD present only when the data carries the board
level. Wherever several levels are listed, BoD comes first.

**Executive filter.** A dropdown after the chips:

```
Executive: [ All executives ▾ ]
             A. Placeholder · BoD (3)
             B. Placeholder · GEB (9)
             C. Placeholder · GEB (4)
             …
             D. Placeholder · GEB-1 (2)
```

- **What it lists.** Every executive named on a GEB/GEB-1 activity in the
  horizon, ordered by level (BoD, GEB, GEB-1, or no level without a list),
  then by number of activities (most first), then by name. The count is the
  person's activities in the horizon. Supporting activities have no
  executives and never appear.
- **What it filters.** It selects activities naming that person, like a chip,
  and combines with the chips and the search. Tiles, strip, week figures and
  chip counts follow it. An event stays visible when one of its activities
  names the person, and lists only those.
- **One person at a time.** A dropdown, not a multi-select: "show me the CEO's
  week" is the question, and several people at once is what the search box
  already does.
- **Print and reset.** The printed filter line names the person, and "Reset
  filters" clears the dropdown.
- **Without a list.** The dropdown still works by name, with no level.

Each activity row carries its people in a `data-people` attribute (names
joined by `|`, attribute-escaped). The script filters on that attribute, as it
filters on `data-levels`. The data object gains `executives` (the dropdown's
entries: `name`, `level`, `count`) and `levels` (the levels present, in
order).

## Tests

- **Membership:** the `level` column is read from CSV and from XLSX; empty
  means GEB; `bod` and ` BoD ` read as BoD; an unknown value is refused with
  file, row and value; `has_board`; `level_of`; a list without the column
  behaves exactly as today.
- **Scope:** `executives_bod`, `executives_geb` and `executives_geb1`
  partition the combined field; there is no `executives_bod` column without a
  BoD entry.
- **Workbook:** with a BoD entry there is a BoD block above GEB, and the
  Chairman is not in GEB-1. Without one, the workbook is byte-identical to
  before. The existing tests pass unchanged, which proves it.
- **Agent pack:** the "BoD members" column and the `executives_bod` blocks
  appear only with a BoD entry; the texts name BoD.
- **Page:**
  - the BoD chip only with board data;
  - the dropdown's order and counts;
  - choosing a person filters rows, events, tiles and strip (browser test);
  - reset clears it;
  - a name with quotes or markup stays inert in `data-people` and in the
    options.

## Out of scope

- A `role` column (decided against).
- Renaming "GEB/GEB-1 involvement" to include the board.
- A filter by communications lead or lead team. The review asks for it too
  ("verantwortlicher Communications Manager"), but it is a separate step.

## To verify on the real data

Whether board members, the Chairman in particular, are recorded in `BOD*GEB`
at all. The design is right either way. If they never are, the BoD level
simply stays empty.
