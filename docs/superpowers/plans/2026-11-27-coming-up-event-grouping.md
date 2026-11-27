# Coming-up Event Grouping Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Collapse activities that share a communication pack into one event row on the coming-up page, with supporting (non-GEB) pack siblings underneath, while every figure keeps counting GEB/GEB-1 activities only.

**Architecture:** `coming_up_config` widens to `executives="any"`. `build_data` splits the scope into GEB activities, pack siblings and events (by `pack_cpid_used`), and adds `events` and `coverage` to the data object. The renderer draws events on the server, open; the template script collapses them, filters per activity and opens an event drawer. The script's log line reports coverage and oversized packs.

**Tech Stack:** Python 3 (pandas), `template_engine`, vanilla JS in the frozen template, pytest, Playwright (browser test).

**Spec:** [`docs/superpowers/specs/2026-11-27-coming-up-event-grouping-design.md`](../specs/2026-11-27-coming-up-event-grouping-design.md). The visual reference is [`docs/mockups/coming-up-events.html`](../../mockups/coming-up-events.html) v0.3. It builds on [`2026-11-27-coming-up-board-design.md`](../specs/2026-11-27-coming-up-board-design.md).

Run tests with: `PYTHONPATH=. .venv/bin/python -m pytest <path> -v`

## Global Constraints

- Every constraint of the coming-up board plan still holds: no brand name, no personal names, no absolute paths, every style literal in the template, every value escaped, `esc_attr` in attribute slots, red only for P1, no outside requests, complete without JavaScript, `check.ps1` markers and version bumped for every listed file that changes.
- Event = resolved pack (`pack_cpid_used`, compared through `packs.key`), with **≥2 activities in the horizon** and **≥1 GEB/GEB-1 activity**.
- A supporting activity has no executives recorded and a pack that is an event. It is shown only inside its event and **never counted** in the tiles, strip, week summaries or chips.
- `MAX_EVENT_ACTIVITIES = 25`: a pack with more activities than this in the horizon is not grouped; its supporting activities are dropped and the pack is reported.
- GEB figures must equal the pre-grouping build on the same input (the agent-pack reconciliation test stays unchanged and must pass).
- Events render open on the server; the script collapses them on load. Print opens all of them; search opens those with a hit.
- An event appears in every week it has activities in, with that week's activities only, "continued from week N" from its second week on.
- Real event names never go into the repo; samples use synthetic names.

## Review Focus

1. **A pack of only non-GEB activities.** It must not appear at all: no event, no supporting rows. Test in Task 1.
2. **A supporting activity matched by a search** while its event's GEB children don't match. The event shows with that one child, and the figures stay at 0 for that week. Tests in Tasks 2 and 3.
3. **An event across the year boundary or across two weeks.** One key, a row in both weeks, "continued" only in the second. Tests in Tasks 1 and 2.
4. **No pack list on the machine.** Events still form from the pack field; the title falls back to the activity's pack name, and lead and text read "not known". Test in Task 1.
5. **Drawer opened from a redrawn Top-line entry.** Closing it leaves no focus inside the drawer. Test in Task 3.

---

### Task 1: Events in the data object

**Files:**
- Modify: `pipeline/report/coming_up.py`
- Modify: `tests/test_coming_up.py`, `tests/test_report_coming_up_script.py` (the config assertion and the pack reconciliation must keep passing)

**Interfaces:**
- Consumes: the scope frame's `has_executives`, `pack_cpid_used`, `pack_name_used`, `communication_pack`; `scope.packs` (columns `cpid`, `pack_name`, `lead`, `lead_team`, `short_description`, or None); `packs.key`.
- Produces:
  - `MAX_EVENT_ACTIVITIES = 25`
  - `coming_up_config(horizon)` with `executives="any"`
  - `build_data(...)` with these additions:
    - per activity: `pack_key` (str), `support` (bool), `event` (str key or "")
    - top level: `events: {key: {"title", "lead", "lead_team", "description", "first_day", "last_day", "activity_keys": [...]}}`
    - top level: `coverage: {"geb_total": int, "geb_in_events": int, "packs_over_cap": [[title, count], ...]}`
  - The event key is `"e" + <pack key>`, made safe for an attribute with `re.sub(r"[^A-Za-z0-9_-]", "_", ...)`.
  - The `activities` list holds GEB activities plus supporting activities only.

- [ ] **Step 1: Write the failing tests** in `tests/test_coming_up.py`. Extra rows go in through `_extra_rows`, using the fixture's `"Communication pack:C"` column for the pack id:
  - `test_a_pack_with_two_geb_activities_is_an_event`
  - `test_a_geb_and_a_non_geb_activity_make_an_event_with_one_supporting`
  - `test_a_pack_with_one_activity_is_not_an_event`: the GEB row has `event == ""` and `pack_key` set.
  - `test_a_pack_of_only_non_geb_activities_is_absent` *(Review Focus 1)*
  - `test_a_pack_over_the_cap_is_not_grouped_and_is_reported`: monkeypatch `MAX_EVENT_ACTIVITIES` to 2 with 3 rows; `coverage["packs_over_cap"] == [[title, 3]]`, no supporting rows.
  - `test_an_event_across_two_weeks_keeps_one_key` *(Review Focus 3)*
  - `test_geb_figures_do_not_move`: the non-support activities equal the GEB titles of a build with `executives="with"` on the same fixture.
  - `test_a_hidden_supporting_activity_is_absent`
  - `test_without_a_pack_list_events_take_the_activity_pack_name` *(Review Focus 4)*: `title` is the activity's pack name, and `lead == ""`.
  - `test_coverage_counts_geb_activities_in_events`
  - `test_the_config_is_any_leadership_with_nothing_else_excluded`: replaces the old config test, `executives == "any"`.
- [ ] **Step 2: Run** `PYTHONPATH=. .venv/bin/python -m pytest tests/test_coming_up.py -v`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.** Keep only rows with `has_executives`, or rows whose pack is an event. Count per pack over the horizon. Look up pack attributes from `scope.packs` by `packs.key(cpid)`; `description` is the pack's `short_description`, text only. `first_day` and `last_day` are taken over the event's activities in the horizon.
- [ ] **Step 4: Run** `PYTHONPATH=. .venv/bin/python -m pytest tests/test_coming_up.py tests/test_report_coming_up_script.py -v`. Expected: PASS, including `test_the_page_agrees_with_the_agent_pack`, which now counts GEB activities through `support == False`. Adjust `BuildResult` counting in Task 3, not here; for this task the script test counts `focus_count + later_count` over `activities`, so make `build()` count non-support activities now (a one-line change in `report_coming_up.build`).
- [ ] **Step 5: Commit**: `Group the coming-up activities into events by their pack`

---

### Task 2: Server-rendered events

**Files:**
- Modify: `pipeline/report/coming_up_render.py`, `pipeline/dashboard/coming-up.template.html`, `pipeline/dashboard/coming-up.sample.json`, `pipeline/dashboard/coming-up.golden.html`
- Modify: `tests/test_report_coming_up.py`

**Interfaces:**
- Consumes: Task 1's data shape.
- Produces:
  - `board-data` becomes `{"activities": {key: detail}, "events": {key: event}}`.
  - Row templates `[event]`, `[event_child]`, `[flag_support]`.
  - Each `.row` carries `data-support="1"` or `"0"` and `data-event="<key or empty>"`.
  - Each `.event` carries `data-event`, `data-week`, and a `.event-head` button.
  - The footer gets a `coverage` line.

- [ ] **Step 1: Regenerate the sample** from the mockup v0.3 `RAW` and `PACKS`. Use the same scratchpad converter as before, extended with `pack_key`, `support`, `event`, `events` and `coverage`, built with the Task 1 rules. Keep `hidden_excluded: 2`.
- [ ] **Step 2: Write the failing tests** in `tests/test_report_coming_up.py`:
  - `test_events_render_open_with_children_without_script`: 4 `.event` sections (one week-49, one week-50, two for the week-51/52 event); the Investor Day event holds 8 rows.
  - `test_a_supporting_activity_never_renders_outside_an_event`
  - `test_continued_appears_from_the_second_week_on`
  - `test_figures_exclude_supporting_activities`: the focus tile and week summary counts equal the GEB-only counts of the sample.
  - `test_the_event_drawer_data_is_in_board_data`: `json["events"]` has 3 keys and `json["activities"]["a0"]` exists. Update the existing hostile-markup test to read `["activities"]["a0"]`.
  - `test_an_event_title_with_markup_stays_text`
  - `test_the_coverage_line_is_in_the_footer`
- [ ] **Step 3: Run** `PYTHONPATH=. .venv/bin/python -m pytest tests/test_report_coming_up.py -v`. Expected: the new tests FAIL.
- [ ] **Step 4: Implement** the view and the templates. Event placement, ordering and the head content follow the spec's tables. Week summaries add `· N events`. The Top line counts an event as one entry, labelled `Thu 10 · <title> (event[, P1])`, with `data-event`.
- [ ] **Step 5: Regenerate the golden file** with `report_dashboard.py --board coming-up --update-golden`, then run `PYTHONPATH=. .venv/bin/python -m pytest tests/test_report_coming_up.py tests/test_report_dashboard.py -v`. Expected: PASS.
- [ ] **Step 6: Commit**: `Draw the coming-up events on the server, open, with their activities`

---

### Task 3: Script, drawer, log line, manifest

**Files:**
- Modify: `pipeline/dashboard/coming-up.template.html` (the script), `pipeline/scripts/report_coming_up.py`, `check.ps1`, `README.md`, `docs/DAILY_ROUTINE.md`, `pipeline/dashboard/coming-up.golden.html`
- Modify: `tests/test_coming_up_browser.py`, `tests/test_report_coming_up_script.py`, `tests/test_daily_refresh.py` (`BuildResult` fields)

**Interfaces:**
- Consumes: Tasks 1–2.
- Produces: `BuildResult` gains `events: int` and `geb_in_events: int`. The log line reads `Wrote <path> (week <n>, <focus> + <later> activities, <geb_in_events> in <events> events[, without the GEB/GEB-1 split (no member list)])`, plus one line per oversized pack: `  pack not grouped (<count> activities in the horizon, cap <cap>): <title>`.

- [ ] **Step 1: Write the failing tests:**
  - Browser:
    - `test_events_collapse_on_load`
    - `test_a_search_hit_in_a_supporting_activity_opens_its_event` *(Review Focus 2)*: the event is visible with exactly 1 visible row, and the week's tile counts are unchanged by supporting rows.
    - `test_the_event_drawer_lists_and_opens_its_activities`
    - `test_closing_a_drawer_opened_from_the_top_line_leaves_no_focus_inside` *(Review Focus 5)*
    - `test_print_opens_every_event`
  - Script:
    - `test_the_log_line_reports_events_and_coverage`
    - `test_an_oversized_pack_is_named_in_the_log`
- [ ] **Step 2: Run** the browser and script tests. Expected: FAIL.
- [ ] **Step 3: Implement** the script.
  - On load, collapse `.event`.
  - Event-head click toggles open; `.ev-open` opens the event drawer.
  - `apply()` hides events with no visible child, counts only `data-support="0"` rows for figures and chips, and auto-opens events and weeks with a search hit.
  - The Top line is rebuilt from visible entries, with events as one entry.
  - Child drawer: a "Part of" link. Event drawer: description, lead, executives, mix, priority, reach, and the activity list.
  - `closeDrawer` releases focus that is still inside the drawer after the return attempt.
  - Print opens events and restores them afterwards.
  - Then the log line in `report_coming_up.build` and the `BuildResult` fields.
- [ ] **Step 4: Update `check.ps1`:** bump the version, and give every changed listed file (`coming_up.py`, `coming_up_render.py`, the template, `report_coming_up.py`) a marker unique to its new version. Update the docs: one sentence on events in the README "Coming-up page" section and in DAILY_ROUTINE step 4 (the log line now carries `… in N events`).
- [ ] **Step 5: Run** the full suite `PYTHONPATH=. .venv/bin/python -m pytest -q`, `report_dashboard.py --board coming-up --check` and the brand grep. Expected: all pass, `matches`, no hits.
- [ ] **Step 6: Commit**: `Fold, filter and explain the coming-up events in the page`
