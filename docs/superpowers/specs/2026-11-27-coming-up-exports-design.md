# Coming up: a one-pager PDF and an Excel export, and packs without an end date

**Date:** 2026-11-27
**Status:** agreed (decisions of 2026-11-27)
**Builds on:** [`2026-11-27-coming-up-board-design.md`](2026-11-27-coming-up-board-design.md), [`2026-11-27-coming-up-event-grouping-design.md`](2026-11-27-coming-up-event-grouping-design.md)

## Decisions

1. **A pack with a start date and no end date is a series.** Open-ended packs
   (a recurring digest) are not moments. Such a pack is a series, like one
   spanning more than eight weeks.
   - A pack with **no dates at all** has an unknown span, so it stays a moment
     and is named in the log as an event without a known pack span (changed
     after review, 2026-11-27).
   - This protects two cases: a newly created pack whose dates are not filled
     in yet, and a pack export whose date column the loader cannot read. In
     the second case every pack would otherwise turn into a series at once.
   - A pack missing from the list (no pack list on the machine) also stays a
     moment, as agreed before. The refresh log says
   `series, not grouped (pack has no end date): <title>`.

2. **Excel: what the page shows.** An "Export to Excel" button with a choice
   of *next week* or *all four weeks*. The export holds exactly the rows the
   current filters show (executive, chips, search). It is generated in the
   browser by the studio's existing dependency-free writer
   (`pipeline/studio/xlsx.js`), so it works offline, wherever the page opens.
   Arbitrary periods beyond the four weeks are not in the page's data and are
   out of scope.

3. **One-pager PDF: a button and the browser's "Save as PDF".** A
   "One-pager (PDF)" button switches the page to a one-page A4 layout and opens
   the print dialog. No install and no second drawing path: the layout is CSS
   over the same server-rendered rows.

## The Excel file

- **One sheet,** named `Coming up`. A header row in the writer's style (bold on
  Pastel I), frozen.
- **A title block above the header** (added 2026-11-28, so a forwarded file
  says on its own what it holds):
  - line 1, bold 14 pt: `Week Ahead · Week 49 · Mon 30 Nov – Sun 6 Dec`;
  - line 2: the same filter sentence the printed page carries;
  - line 3: data as of, generated, and the count of activities and events,
    counted as the page counts (supporting activities not counted).
  - The header follows on row 5; pane and filter row move with it.
- **Print setup** (added 2026-11-28): A4 landscape, all columns on one page
  width (about 70%), the header row repeated on every page, footer
  `CPLAN · Week Ahead · Weeks 49–52` left and `Page n of m` right.
- **Wrapping columns** (added 2026-11-28): Executives, Activity, Channel,
  Priority, Lead team, Lead and Event / series wrap instead of being cut off
  at the column edge. Body cells are top-aligned.
- **Columns:** Date · Day · Week · Executives · Level · Activity · Type ·
  Channel · Priority · Reach · Lead team · Lead · Event / series · Short
  notice · Data % · Tracking ID.
- **Dates are real date cells.** The writer gains a date-only style
  (`yyyy-mm-dd`), opt-in per cell, so the studio's existing date-time cells
  are unchanged.
- **Events are collapsible groups.** One bold parent row per event and week
  (title, date span, executives, type mix, highest priority, lead team),
  with its shown activities beneath at outline level 1, supporting activities
  included and marked "Supporting". The file opens expanded.
- **Filename:** `CPLAN_coming-up_2026-W49.xlsx` for next week, and
  `CPLAN_coming-up_2026-W49_to_2026-W52.xlsx` for all four. The year and the
  padded week number keep a horizon across New Year unambiguous.
- **A parent row under a filter:** it still describes the whole event that
  week, and adds "filtered: N of M shown".
- **No match:** an export with nothing to show carries one row saying so.
- **Order:** as on the page, by day, then priority, then external first.

## The one-pager

Printed with the `onepager` class on the page:

- **Kept:**
  - the header (title, horizon, data as of);
  - the four tiles;
  - the focus week only, as an agenda;
  - the active-filter line;
  - the source line.
- **Hidden:** weeks 2–4, the strip, the controls and the drawer.
- **Events with their activities:** each event row is followed by its
  activities, indented, with supporting ones greyed as on the page (changed
  2026-11-27 at the reader's request: the event line alone did not say what
  was in it).
- **Type:** dense, 9–10 pt.
- **Fit:** the sample's focus week (14 activities, one event) has to fit one
  A4 portrait page. A week longer than one page continues on a second page
  rather than being cut.

After printing, the page returns to its normal state.

## Rendering note

The writer is inlined into the page at render time from
`pipeline/studio/xlsx.js`, so there is one copy of it in the repository. It is
code the repository owns, not data, and is the one value the renderer inserts
unescaped. A test pins that it is inserted byte-for-byte and holds no
`</script`.

## Tasks

1. **End-date rule.**
   - `coming_up._pack_details` records `end_missing`; a pack in the list with
     no end date is a series.
   - `coverage["series"]` entries carry the span, or `None` when there is no
     end date.
   - Log wording as above.
   - Tests: no end date gives a series, an unknown pack stays a moment, and
     the log line.
2. **Writer.**
   - A date-only cell style in `xlsx.js` (`{date, dateOnly: true}`, style 4).
   - The JS tests still pass, plus a test for the new style.
3. **Excel export.**
   - The template gets the button and the period select.
   - The export script builds rows from the rendered, unfiltered-out rows and
     events.
   - The renderer inlines `xlsx.js`.
   - Browser test: download each period and read it with openpyxl (header,
     rows, outline levels, date cells, filename). A filter narrows the
     export.
4. **One-pager.**
   - Button, `onepager` print CSS, after-print reset.
   - Browser test under print emulation: only the focus week is visible,
     event children are hidden, and the content height fits one A4 page for
     the sample.
5. **Manifest, docs, full suite, review, merge.**
