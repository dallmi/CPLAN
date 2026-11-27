# Coming up: one row per communication moment

**Date:** 2026-11-27
**Status:** draft — design agreed on the mockup; three values to measure on the first real run (see the end)
**Builds on:** [`2026-11-27-coming-up-board-design.md`](2026-11-27-coming-up-board-design.md), which this changes where it says so
**Visual reference:** [`docs/mockups/coming-up-events.html`](../../mockups/coming-up-events.html), v0.3

## Problem

The coming-up page lists every activity as a row of its own. A large moment
therefore reads as a scatter. An investor day is five leadership rows on three
days, and its media release, LinkedIn post and intranet explainer are not on
the page at all, because nobody from GEB or GEB-1 is recorded on them.

The requirements from the leadership review put this at P0: *group events and
assets sensibly, through the pack or by inference*. The target picture is
*one row per communication moment, with the details underneath to fold out*.
Their own example is a conference with its media activity, internal
communication, social media, leadership communication and further assets
beneath it.

## Decisions

**An event is a communication pack.** Activities that resolve to the same
pack form one event. The resolution is the existing chain in
[`packs.resolve`](../../../pipeline/report/packs.py): the pack field first,
the tracking ID's pack segment second, and only where the pack list answers
to it. The page reads `pack_cpid_used` and invents no grouping of its own. A
second answer to "which pack is this" is the drift that chain exists to
prevent.

**A pack becomes an event only when it is one on this page.** Two
conditions, both counted over the horizon:

- at least **two** activities, because a pack with one activity in the horizon
  is a row, not a moment;
- at least **one** of them with a GEB or GEB-1 member recorded, because the
  page is about leadership.

A pack that fails either test is not drawn as an event. Its GEB activity stays
an ordinary row, and the drawer still names the pack.

**Supporting activities are shown, and only inside their event.** An activity
with no GEB/GEB-1 member recorded is *supporting* when its pack is an event on
this page. It appears among the event's children, greyed and tagged
"Supporting". It never appears as a row of its own, and it is **not counted**
in the tiles, the strip, the week summaries or the filter chips. Those keep
meaning "GEB/GEB-1 activities". This widens the page's scope from "GEB
activities" to "GEB activities plus their pack siblings". The widening is
deliberate (agreed 2026-11-27): the review asked for the "underlying
communications assets", and these are they.

**Inference without a pack comes later, and only as a hint.** Grouping by
similar title, the same day or the same executive was asked for, with the
condition that it must not be presented as certain. It is left out of this
step. First, the first real run measures how many GEB activities a pack
already reaches. If that coverage is high, inference adds little; if it is
low, the next step proposes "possibly related" hints, never merges.

**Events start collapsed.** That is the review's own picture. The event row
carries enough to be read without opening it: the executives involved, the
date span, internal/external mix, highest priority, largest reach, the event
lead and the count of GEB and supporting activities. Print opens every event.
Search opens the events it finds something in, the same rule the weeks
already follow.

## What the event row shows

| Column | Content | Source |
|---|---|---|
| Who | the GEB/GEB-1 executives of its activities this week, two by name then "+n"; levels underneath | the activities |
| What | pack title, bold, with a fold-out caret; underneath, `Event · Wed 9 Dec – Fri 11 Dec · 5 GEB activities + 3 supporting · <lead team>` | pack list `pack_name`, `lead_team`; the activities |
| Type | `External`, `Internal` or `Ext + Int` | the activities |
| Reach | the largest band among them | the activities |
| Priority | the highest among them, red only if P1 | the activities |
| › | opens the event drawer | |

The **event drawer** shows the pack's `short_description` as its text; the
event lead (`lead`, `lead_team`); the executives; the type mix, highest
priority and largest reach; and every activity of the event in the horizon,
each opening its own drawer. An **activity's drawer** gains a "Part of" line
linking to its event, or naming the pack when the pack is not an event here.

Without a pack list (a machine that does not sync `CommunicationPacks*.csv`),
events still form, because the pack field carries the identifier. The title
then comes from the activity's own pack name, and the lead and text read "not
known".

## Placement

- **Day.** An event is placed on the day of its earliest activity in that
  week. Within a day, entries (events and single rows) keep the page's order:
  priority, then external before internal, then reach.
- **Order inside an event.** By date. Within a day, GEB/GEB-1 activities come
  before their supporting activities, then by importance. Each child shows its
  own day, since an event spans several.
- **Across weeks.** An event appears in **every week it has activities in**,
  each time with only that week's activities. From the second week on, its
  row says "continued from week N". The week figures stay honest that way, and
  a moment spanning a weekend is not hidden behind its first half.
- **Top line** of a collapsed week. An event takes one slot, labelled
  `Thu 10 · Investor Day 2026 (event, P1)`, and opens the event drawer.

## Filters and search

Filters and search apply to **activities**, as before. An event is drawn when
at least one of its activities in that week passes, and only the passing
children are listed. A search hit in a supporting activity (`media release`)
therefore shows its event with that one child. The Level chips (GEB, GEB-1)
never match a supporting activity, so filtering by level shows events with
their leadership children only.

The pack title joins the searchable text of every activity in the pack, so
`investor day` finds the moment even where an activity's own title does not
say it.

## Scope change in the data

`coming_up_config()` changes from `executives="with"` to `executives="any"`.
`build_data()` then splits the scope itself:

1. **GEB activities:** `has_executives`, exactly today's set. Every figure is
   still computed from these alone, so the reconciliation test against the
   agent pack keeps its meaning unchanged.
2. **Pack siblings:** rows without executives whose `pack_cpid_used` is the
   pack of at least one GEB activity in the horizon.
3. **Events:** packs with two or more rows from 1 and 2 together, and at
   least one from 1.

Everything else is dropped, as the leadership filter dropped it before. The
hidden-from-public exclusion is unchanged: hidden rows never reach the scope,
so they can be neither a GEB activity nor a supporting one.

**Oversized packs are not merged.** The calendar-report design recorded
packs that collapsed large parts of the portfolio into one bucket. Such a
pack would draw as a single event with dozens of children. A pack with more
than `MAX_EVENT_ACTIVITIES = 25` activities in the horizon is therefore not
grouped: its GEB activities stay rows and its supporting activities are not
shown. The refresh log names each pack this happened to, with its count, so
the cap can be set from the first real run instead of a guess.

### Data object additions

Per activity:

- `pack_key`: the resolved pack, or `""`
- `support`: true for a supporting activity
- `event`: the event's key, or `""`

At the top level:

- `events`: `{key: {title, lead, lead_team, description, first_day, last_day, activity_keys}}`
- `coverage`: `{geb_total, geb_in_events, packs_over_cap: [[title, count]]}`

`validate` additionally checks:

- every `event` key exists in `events`;
- every supporting activity has an event;
- no event has fewer than two activities or no GEB activity.

## Rendering

Same principle as the page itself: **rendered on the server, complete
without JavaScript.**

- New row templates `[event]` (head and children container), `[event_child]`
  (an activity row with its day label) and `[flag_support]`.
- Events are rendered **open**; the script collapses them on load, the way it
  collapses weeks 2–4. A copy opened where scripts are blocked shows every
  event with all its children.
- The event drawer's data travels in `board-data` beside the activities,
  under the `events` key. The activity map moves under `activities`; the
  tests that read `board-data` change with it.
- The footer gains the coverage line ("9 of 31 GEB/GEB-1 activities belong
  to an event. The rest are shown on their own: no pack links them to
  anything else in this horizon.") and the definition of an event and of a
  supporting activity.
- **Drawer focus, carried over from the mockup.** The current page returns
  focus to the element that opened the drawer. When that element has been
  redrawn since (the Top line is rebuilt on every filter change), focus stays
  in the drawer as it hides, and the browser warns. The drawer must release
  focus when it still holds it after the return attempt. The mockup v0.3 has
  the fix.

## Refresh log

The step-4 line gains the coverage, so the number this design waits for is in
front of the operator every morning:

`Wrote …\CPLAN_coming-up.html (week 49, 14 + 19 activities, 9 in 3 events)`

Each oversized pack gets a line of its own:
`  pack not grouped (31 activities in the horizon, cap 25): <title>`.

## Tests

- `tests/test_coming_up.py`:
  - a pack with two GEB activities is an event;
  - a pack with one GEB and one non-GEB activity is an event with one
    supporting activity;
  - a pack with one activity is not;
  - a pack of non-GEB activities only is not, and its activities are absent;
  - a pack over the cap is not grouped, and is reported in `coverage`;
  - an event across two weeks keeps one key, and both weeks' activities carry
    it;
  - the GEB counts are identical to the pre-grouping build on the same
    fixture;
  - a hidden supporting activity is absent.
- `tests/test_report_coming_up.py`:
  - events render open, with children, without script;
  - a supporting activity never renders outside an event;
  - "continued from week" appears from the second week on;
  - figures exclude supporting activities;
  - the golden file is updated from a sample that carries the mockup's three
    events.
- `tests/test_coming_up_browser.py`:
  - events collapse on load;
  - a search hit inside a supporting activity opens its event;
  - the event drawer lists its activities and opens each;
  - closing the drawer opened from a Top-line entry leaves no focus inside it.
- The reconciliation test against the agent pack stays as it is. Its passing
  unchanged is the proof that the figures did not move.

## Out of scope

- Grouping without a pack (see *Decisions*).
- An overall owner of a moment beyond the pack's own lead. The review names
  it as a later C-Plan requirement; the field does not exist cleanly.
- Grouping in the agent. The agent pack already carries each activity's pack,
  and the agent can group by it. Aligning its answers to this page belongs to
  the agent spec.

## To measure on the first real run

1. **Coverage:** how many of the GEB activities in four weeks belong to an
   event. It decides whether inference is worth a next step.
2. **Oversized packs:** whether any pack exceeds the cap in a normal
   four-week horizon, and with how many activities. It sets
   `MAX_EVENT_ACTIVITIES`.
3. **The review's own test cases:** whether the regional conference it
   names, the year-end messages and the Q4 results each resolve to one pack. Those
   are the three cases the requirements name as the acceptance check for
   grouping.

## Addendum 2026-11-27: series, and events only where leadership is

The first real run showed three events, and only one of them was a
communication moment. The other two were a year-long series (a recurring
digest) and a container: one executive's unrelated standalone activities filed
under one pack. Teams use packs for moments, for series and as folders, and
"pack = event" cannot tell them apart. The same run measured coverage: 4 of 38
leadership activities belong to an event.

Two rules follow (agreed 2026-11-27):

1. **A pack whose own dates span more than 8 weeks is a series, not an event.**
   The span is the pack list's `start_date` to `end_date`
   (`SERIES_AFTER_DAYS = 56`, so 56 days is still an event and 57 is a
   series).
   - A series is never drawn as an event, and its supporting activities are
     not shown.
   - Its leadership activities stay single rows, tagged "Series: <title>".
   - A pack with **no known span** (no pack list on the machine, or no dates
     on the pack) is still treated as a moment. Without dates there is
     nothing to measure, and the behaviour agreed before this rule stands.
     The consequence: a container pack without dates still draws as an
     event.
   - The refresh log names every series touching the leadership plan,
     `series, not grouped (pack runs N days): <title>`, so the threshold can
     be checked against real packs.
2. **An event shows in a week only where it has a GEB/GEB-1 activity that
   week.**
   - A week where the event has only supporting activities shows no event
     row. Those activities stay in the event drawer's list.
   - "Continued from week N" names the last week the event was shown, that is,
     with leadership.
3. **Spans count calendar days.** The pack list's timestamps carry a time zone
   and a time of day; both are cut to the date before the span is taken, so a
   57-day pack across the March clock change is a series, as the rule says.
4. **The page says what it did.** The footer names each series with its span,
   the drawer of a series activity says "series; its other activities are not
   shown", and the refresh log names every event drawn without a known pack
   span (`event without a known pack span: <title>`).
